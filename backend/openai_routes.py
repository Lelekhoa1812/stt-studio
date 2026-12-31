"""OpenAI-compatible routes, so other apps can use this engine: /v1/audio/transcriptions, /v1/audio/translations
and /v1/models.

A request waits for its transcript. It runs on the same single worker and job limit as every other transcription,
but nothing is saved to History and the upload is deleted when the work ends. Only models that can run now are used:
downloaded ones, and hosted ones once a FreeRouter key is set.
This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

import asyncio
import logging
import math
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import audio_timeline, cloud_speech, exporters, transcript_checks, vocabulary
from backend.job_store import JobCancelled, StorageError
from backend.model_catalog import MLX_LANGUAGE_NAMES, MODEL_ALIASES, MODEL_CATALOG_BY_ID, accepts_prompt
from backend.request_checks import LIVE_CAPTION_BUSY, live_caption_running

logger = logging.getLogger("backend.app")

TRANSCRIPTIONS_PATH = "/v1/audio/transcriptions"
TRANSLATIONS_PATH = "/v1/audio/translations"
RESPONSE_FORMATS = ("json", "text", "srt", "vtt", "verbose_json")
GRANULARITY_FIELDS = ("timestamp_granularities[]", "timestamp_granularities")
BEAM_SIZE = 5
# OpenAI answers a bad request with 400 where this app's own routes use 422.
_ERROR_TYPES = {403: "permission_error", 404: "not_found_error", 429: "rate_limit_error",
                500: "server_error", 503: "server_error"}


def error_body(status: int, message: str, param: str | None = None, code: str | None = None) -> dict[str, Any]:
    return {"error": {"message": message, "type": _ERROR_TYPES.get(status, "invalid_request_error"),
                      "param": param, "code": code}}


class ApiError(HTTPException):
    def __init__(self, status: int, message: str, param: str | None = None, code: str | None = None):
        super().__init__(status, message)
        self.param, self.code = param, code


class _OpenAIRoute(APIRoute):
    """Give every refusal from these routes OpenAI's error shape, including those of the shared checks."""

    def get_route_handler(self):
        handle = super().get_route_handler()

        async def shaped(request: Request) -> Response:
            try:
                return await handle(request)
            except StarletteHTTPException as exc:  # the form parser raises the base class
                status = 400 if exc.status_code == 422 else exc.status_code
                body = error_body(status, str(exc.detail), getattr(exc, "param", None), getattr(exc, "code", None))
                return JSONResponse(body, status_code=status)
            except StorageError as exc:
                return JSONResponse(error_body(503, str(exc)), status_code=503)
            except Exception:
                logger.exception("An OpenAI-compatible request failed")
                return JSONResponse(error_body(500, "The request failed; see the server log"), status_code=500)

        return shaped


@dataclass(frozen=True)
class OpenAIDeps:
    """What these routes need from app.py."""
    job_type: type
    uploads: dict[str, Path]  # recordings the server removes if it stops while they are in use
    ensure_job_slot: Callable[[], None]
    store_upload: Callable[..., Awaitable[Path]]
    track_upload: Callable[[Path], None]
    untrack_upload: Callable[[Path], None]
    require_audio: Callable[[list[Path]], None]
    validate_model_settings: Callable[..., tuple[str, str]]
    normalize_language: Callable[[str | None], str | None]
    require_model_language: Callable[[str, str, str | None], None]
    normalize_task: Callable[[str, str, str], str]
    check_initial_prompt: Callable[[str | None], None]
    accept_controls: Callable[..., Any]
    spoken_language: Callable[[str, str | None], str | None]
    public_error: Callable[[Exception], str]
    model_is_cached: Callable[[str], bool]
    catalog: tuple[dict[str, Any], ...]
    default_model: str
    max_active_jobs: int
    max_prompt_chars: int


def register_openai_routes(api: FastAPI, deps: OpenAIDeps) -> None:
    def route(method: str, path: str):
        # Added to the app's own router, so the routes are listed with the others.
        def add(handler):
            api.router.add_api_route(path, handler, methods=[method], route_class_override=_OpenAIRoute)
            return handler
        return add

    def runtimes() -> set[str]:
        return set(getattr(api.state.models, "adapters", {"faster-whisper": None}))

    def downloaded() -> list[dict[str, Any]]:
        """Catalog models that can run now: downloaded here, or hosted and given a key. The default comes first."""
        available = runtimes()
        found = [model for model in deps.catalog if model["supported"] and model["runtime"] in available
                 and (deps.model_is_cached(model["repository"])
                      or (model["capabilities"].get("hosted") and cloud_speech.configured()))]
        return sorted(found, key=lambda model: model["id"] != deps.default_model)

    def choose_model(requested: str, task: str, language: str | None) -> str:
        """The downloaded model that answers for `requested`.

        A model of this app is used as named, and refused if it is not downloaded. Any other name, such as whisper-1,
        gets a downloaded Whisper model that can do the work, so a request never starts a download.
        """
        entry = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(requested, requested))
        ready = downloaded()
        if entry is not None:
            if entry not in ready:
                raise ApiError(404, f"The model '{requested}' is not downloaded here. Download it in STT Studio, or "
                                    "use whisper-1 for a model that is.", "model", "model_not_found")
            return requested
        usable = [model for model in ready if model["runtime"] == "faster-whisper"]
        if task == "translate":
            usable = [model for model in usable if (model.get("controls") or {}).get("translation")]
        if language != "en":
            # An English-only model is the last resort for automatic detection and never used for another language.
            usable = sorted((m for m in usable if language is None or m.get("languages") != "English"),
                            key=lambda m: m.get("languages") == "English")
        if not usable:
            raise ApiError(503, "No downloaded model can handle this request. Download a multilingual Whisper model, "
                                "such as small, in STT Studio.", "model", "model_not_found")
        return usable[0]["id"]

    def read_fields(form, allowed: set[str]) -> tuple[UploadFile, dict[str, str], list[str]]:
        fields: dict[str, str] = {}
        granularities: list[str] = []
        files = []
        for name, value in form.multi_items():
            if name not in allowed:
                raise ApiError(400, f"The parameter '{name[:60]}' is not supported by this server.", name[:60],
                               "unsupported_parameter")
            if name == "file":
                files.append(value)
            elif not isinstance(value, str):
                raise ApiError(400, f"'{name}' must be a text value", name)
            elif name in GRANULARITY_FIELDS:
                granularities.append(value)
            else:
                fields[name] = value
        if len(files) != 1 or not isinstance(files[0], UploadFile):
            raise ApiError(400, "Send exactly one audio file in the 'file' field", "file")
        return files[0], fields, granularities

    async def answer(request: Request, task: str) -> Response:
        allowed = {"file", "model", "language", "prompt", "temperature", "response_format", "stream"}
        if task == "transcribe":
            allowed.update(GRANULARITY_FIELDS)
        async with request.form() as form:
            file, fields, granularities = read_fields(form, allowed)
            if fields.get("stream", "false").lower() not in ("false", "0", ""):
                raise ApiError(400, "Streaming is not supported by this server. Leave out 'stream'.", "stream",
                               "unsupported_parameter")
            requested = fields.get("model", "").strip()
            if not requested:
                raise ApiError(400, "'model' is required, for example whisper-1", "model")
            fmt = fields.get("response_format") or "json"
            if fmt not in RESPONSE_FORMATS:
                raise ApiError(400, "response_format must be one of: " + ", ".join(RESPONSE_FORMATS),
                               "response_format")
            if set(granularities) - {"word", "segment"}:
                raise ApiError(400, "timestamp_granularities takes word and segment", "timestamp_granularities")
            if granularities and fmt != "verbose_json":
                raise ApiError(400, "timestamp_granularities needs response_format=verbose_json",
                               "timestamp_granularities")
            try:
                temperature = float(fields.get("temperature") or 0)
            except ValueError:
                temperature = math.nan
            if not 0 <= temperature <= 1:
                raise ApiError(400, "temperature must be a number from 0 to 1", "temperature")
            language = deps.normalize_language(fields.get("language"))
            prompt = fields.get("prompt") or None
            deps.check_initial_prompt(prompt)

            model = choose_model(requested, task, language)
            runtime, compute_type = deps.validate_model_settings(model, "int8", BEAM_SIZE, None,
                                                                 available_runtimes=runtimes())
            deps.require_model_language(model, runtime, language)
            deps.normalize_task(task, model, runtime)
            if prompt and not accepts_prompt(model, runtime):
                raise ApiError(400, f"The model '{model}' does not support prompt", "prompt",
                               "unsupported_parameter")
            if runtime != "faster-whisper":
                for name, asked in (("temperature", temperature),
                                    ("timestamp_granularities", "word" in granularities)):
                    if asked:
                        raise ApiError(400, f"The model '{model}' does not support {name}", name,
                                       "unsupported_parameter")
            accepted = deps.accept_controls(model, runtime, BEAM_SIZE, True, prompt, language)

            deps.ensure_job_slot()  # refuse before the upload is written to disk
            path = await deps.store_upload(file)
        try:
            await asyncio.to_thread(deps.require_audio, [path])
        except BaseException:
            path.unlink(missing_ok=True)
            raise

        job = deps.job_type(id=str(uuid.uuid4()), ephemeral=True, model=model, runtime=runtime,
                            compute_type=compute_type, language=accepted.language, beam_size=accepted.beam_size,
                            vad_filter=accepted.vad_filter, initial_prompt=accepted.initial_prompt, task=task)
        job.control.temperature = temperature
        job.control.word_timestamps = "word" in granularities
        job.control.segment_detail = fmt == "verbose_json"
        rows, info = await run(request, job, path)
        return respond(rows, info, task, fmt, accepted.language, granularities or ["segment"])

    async def run(request: Request, job: Any, path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Queue the work on the shared worker and wait for it. A client that goes away cancels it."""
        done = threading.Event()
        outcome: dict[str, Any] = {}

        def release() -> None:
            path.unlink(missing_ok=True)
            deps.untrack_upload(path)
            deps.uploads.pop(job.id, None)
            with api.state.jobs_lock:
                api.state.jobs.pop(job.id, None)

        def work() -> None:
            try:
                with api.state.jobs_lock:
                    if api.state.stopping:
                        raise JobCancelled()
                    job.control.check()
                    job.status = "running"
                saved = vocabulary.load(api.state.store)
                prompt = job.initial_prompt
                if accepts_prompt(job.model, job.runtime):
                    prompt = vocabulary.hint(saved, prompt, deps.max_prompt_chars)
                rows, info = api.state.models.transcribe(
                    path, model=job.model, compute_type=job.compute_type,
                    language=deps.spoken_language(job.model, job.language), beam_size=job.beam_size,
                    vad_filter=job.vad_filter, initial_prompt=prompt, task=job.task, runtime=job.runtime,
                    control=job.control)
                rows = vocabulary.apply(saved, rows)[0]
                catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(job.model, job.model))
                warnings = transcript_checks.quality_warnings(
                    deps.spoken_language(job.model, job.language), info, job.control, rows,
                    bool((catalog_model or {}).get("capabilities", {}).get("approximateTimes")))
                if job.control.audio_damaged:
                    warnings = [*warnings, {"code": "audio_damaged", "message": audio_timeline.DAMAGED_MESSAGE}]
                if job.control.silence_fallback:
                    warnings = [*warnings, {"code": "silence_fallback",
                                            "message": audio_timeline.SILENCE_FALLBACK_MESSAGE}]
                if warnings:
                    info = {**info, "warnings": warnings}
                outcome["result"] = rows, info
            except BaseException as exc:
                outcome["error"] = exc
            finally:
                release()  # before the answer, so the next request finds the worker free
                done.set()

        with api.state.jobs_lock:
            if live_caption_running(api):
                path.unlink(missing_ok=True)
                raise ApiError(429, LIVE_CAPTION_BUSY, code="rate_limit_exceeded")
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
            if active >= deps.max_active_jobs:
                path.unlink(missing_ok=True)
                raise ApiError(429, f"At most {deps.max_active_jobs} transcription job(s) may be active",
                               code="rate_limit_exceeded")
            api.state.jobs[job.id] = job
        try:
            deps.track_upload(path)
            deps.uploads[job.id] = path
            api.state.executor.submit(work)
        except RuntimeError:
            release()
            raise ApiError(503, "The server is shutting down") from None
        def abandon() -> None:
            """The caller has gone. A request still waiting gives up its place and its upload now, not at its turn."""
            job.control.cancel()
            with api.state.jobs_lock:
                waiting = job.status == "queued"  # cancelled first, so it can no longer start
            if waiting:
                outcome["error"] = JobCancelled()
                release()
                done.set()

        try:
            while not await asyncio.to_thread(done.wait, 0.25):
                if await request.is_disconnected():
                    abandon()
        except asyncio.CancelledError:
            abandon()
            raise
        if error := outcome.get("error"):
            if isinstance(error, JobCancelled):
                raise ApiError(503, "The transcription was cancelled before it finished")
            logger.error("An OpenAI-compatible transcription failed", exc_info=error)
            raise ApiError(500, f"Transcription failed: {deps.public_error(error)}")
        return outcome["result"]

    def respond(rows, info, task: str, fmt: str, language: str | None, granularities: list[str]) -> Response:
        text = " ".join(filter(None, (str(row.get("text") or "").strip() for row in rows)))
        if fmt == "json":
            return JSONResponse({"text": text})
        if fmt == "text":
            return Response(text + "\n", media_type=exporters.MEDIA_TYPES["txt"])
        if fmt in ("srt", "vtt"):
            approximate = any(item.get("code") == "approximate_times" for item in (info.get("warnings") or []))
            return Response(exporters.render(rows, fmt, approximate_times=approximate), media_type=exporters.MEDIA_TYPES[fmt])
        code = "en" if task == "translate" else info.get("language") or language
        names = {key: name.lower() for key, name in MLX_LANGUAGE_NAMES.items()}
        body: dict[str, Any] = {"task": task, "language": names.get(code, code or ""),
                                "duration": float(info.get("duration") or 0), "text": text}
        if info.get("warnings"):
            body["warnings"] = info["warnings"]
        if "segment" in granularities:
            body["segments"] = [
                {"id": index, "seek": row.get("seek", 0), "start": row["start"], "end": row["end"],
                 "text": row["text"], "tokens": row.get("tokens", []), "temperature": row.get("temperature", 0.0),
                 "avg_logprob": row.get("avg_logprob", 0.0), "compression_ratio": row.get("compression_ratio", 0.0),
                 "no_speech_prob": row.get("no_speech_prob", 0.0)}
                for index, row in enumerate(rows)]
        if "word" in granularities:
            body["words"] = [word for row in rows for word in row.get("words", [])]
        return JSONResponse(body)

    @route("POST", TRANSCRIPTIONS_PATH)
    async def create_transcription(request: Request):
        return await answer(request, "transcribe")

    @route("POST", TRANSLATIONS_PATH)
    async def create_translation(request: Request):
        return await answer(request, "translate")

    def listed_models() -> list[dict[str, Any]]:
        ready = downloaded()
        ids = [model["id"] for model in ready]
        if any(model["runtime"] == "faster-whisper" for model in ready):
            ids.insert(0, "whisper-1")
        return [{"id": name, "object": "model", "created": 0, "owned_by": "stt-studio"} for name in ids]

    @route("GET", "/v1/models")
    def list_models():
        return {"object": "list", "data": listed_models()}

    @route("GET", "/v1/models/{model_id:path}")  # MLX ids contain a slash
    def retrieve_model(model_id: str):
        found = next((model for model in listed_models() if model["id"] == model_id), None)
        if found is None:
            raise ApiError(404, f"The model '{model_id}' is not available here", "model", "model_not_found")
        return found
