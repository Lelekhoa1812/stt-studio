"""Routes that help with the words themselves: saved vocabulary, live caption previews and translation."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend import exporters, nim, vocabulary
from backend.job_store import StorageError
from backend.transcript_digest import transcript_digest
from backend import cloud_speech
from backend.model_catalog import MLX_LANGUAGE_NAMES, MODEL_ALIASES, MODEL_CATALOG_BY_ID, accepts_prompt
from backend.request_checks import _spoken_language

logger = logging.getLogger("backend.app")

MAX_LIVE_BYTES = 4 * 1024 * 1024  # about two minutes of 16 kHz mono sound
MAX_LIVE_SECONDS = 60
NOT_SAVED_MESSAGE = ("The translation could not be saved on this computer. Copy or download it now: "
                     "it will be gone when you reload.")


@dataclass(frozen=True)
class AssistDeps:
    find_job: Callable[[str], Any]
    store_upload: Callable[..., Awaitable[Path]]
    require_audio: Callable[[list[Path]], None]
    validate_model_settings: Callable[..., tuple[str, str]]
    normalize_language: Callable[[str | None], str | None]
    require_model_language: Callable[[str, str, str | None], None]
    accept_controls: Callable[..., Any]
    probe: Callable[[Path], dict[str, Any]]
    public_error: Callable[[Exception], str]
    default_model: str
    max_prompt_chars: int


class TranslationRequest(BaseModel):
    language: str = Field(max_length=12)


class AiProviderRequest(BaseModel):
    provider: Literal["nvidia", "freerouter"]


class TranslationCancelRequest(BaseModel):
    language: str = Field(max_length=12)


def register_assist_routes(api: FastAPI, deps: AssistDeps) -> None:
    captioning = api.state.captioning

    @api.put("/api/ai/provider")
    def write_ai_provider(request: AiProviderRequest):
        """Choose where AI summaries and translations are sent: NVIDIA NIM (default) or the local FreeRouter gateway."""
        api.state.store.set_setting(nim.AI_PROVIDER_KEY, request.provider)
        return nim.availability(nim.PROVIDERS[request.provider])

    @api.get("/api/vocabulary")
    def read_vocabulary():
        return vocabulary.load(api.state.store).stored()

    @api.put("/api/vocabulary")
    def write_vocabulary(request: vocabulary.Vocabulary):
        """Replace the saved terms (a hint for every new transcription) and fixes (applied to its text)."""
        api.state.store.set_setting(vocabulary.SETTING, request.stored())
        return request.stored()

    @api.post("/api/live", responses={429: {"description": "A transcription or another caption is running"}})
    async def live_caption(file: UploadFile = File(...), model: str = Form(deps.default_model),
                           compute_type: str = Form("int8"), runtime: str | None = Form(None),
                           language: str | None = Form(None)):
        """Words in a short piece of a recording still being made. Nothing is saved."""
        runtimes = set(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        runtime, compute_type = deps.validate_model_settings(model, compute_type, 1, runtime,
                                                             available_runtimes=runtimes)
        if runtime == cloud_speech.RUNTIME_ID:
            # A caption repeats every few seconds, so a hosted model would upload the recording again and again.
            raise HTTPException(422, "Live captions run on a local model. Choose a local model to caption while recording.")
        language = deps.normalize_language(language)
        deps.require_model_language(model, runtime, language)
        language = _spoken_language(model, language)
        accepted = deps.accept_controls(model, runtime, 1, True, None, language)
        language = accepted.language
        with api.state.jobs_lock:
            busy = any(job.status in ("queued", "running") for job in api.state.jobs.values())
        if busy or not captioning.acquire(blocking=False):
            raise HTTPException(429, "Live captions pause while something else is being transcribed")
        path = None
        try:
            with api.state.jobs_lock:
                if any(job.status in ("queued", "running") for job in api.state.jobs.values()):
                    raise HTTPException(429, "Live captions pause while something else is being transcribed")
            path = await deps.store_upload(file, MAX_LIVE_BYTES)
            await asyncio.to_thread(deps.require_audio, [path])
            duration = (await asyncio.to_thread(deps.probe, path)).get("duration_seconds") or 0
            if duration > MAX_LIVE_SECONDS:
                raise HTTPException(422, f"A live caption covers at most {MAX_LIVE_SECONDS} seconds")
            saved = vocabulary.load(api.state.store)
            rows, info = await asyncio.to_thread(
                api.state.models.transcribe, path, model=model, compute_type=compute_type, language=language,
                beam_size=accepted.beam_size, vad_filter=accepted.vad_filter, task="transcribe", runtime=runtime,
                initial_prompt=vocabulary.hint(saved, None, deps.max_prompt_chars) if accepts_prompt(model, runtime) else None,
                control=None)
        except HTTPException:
            raise
        except Exception as exc:
            logger.exception("Live caption failed")
            raise HTTPException(422, deps.public_error(exc)) from None
        finally:
            captioning.release()
            if path is not None:
                path.unlink(missing_ok=True)
        rows, _ = vocabulary.apply(saved, rows)
        answer = {"segments": [{key: row[key] for key in ("start", "end", "text")} for row in rows],
                  "language": info.get("language")}
        catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
        if rows and (catalog_model or {}).get("capabilities", {}).get("approximateTimes"):
            answer["approximate_times"] = True
        return answer

    @api.post("/api/jobs/{job_id}/translation", responses={
        404: {"description": "Job not found"}, 409: {"description": "Not finished, or already translating"},
        502: {"description": "NVIDIA NIM refused, timed out or returned an unusable reply"},
        503: {"description": "No NVIDIA NIM key is configured"}})
    def translate(job_id: str, request: TranslationRequest):
        """Translate a finished transcript line by line. Only transcript text goes to NVIDIA NIM."""
        language = MLX_LANGUAGE_NAMES.get(request.language.strip().lower())
        if language is None:
            raise HTTPException(422, "language must be one of: " + ", ".join(sorted(MLX_LANGUAGE_NAMES)))
        code = request.language.strip().lower()
        with api.state.jobs_lock:
            job = deps.find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            status, rows, names = job.status, list(job.segments or []), dict(job.speaker_names)
            spoken_in = "en" if job.task == "translate" else (job.info or {}).get("language")
        if status not in ("completed", "cancelled"):
            raise HTTPException(409, f"The job is {status}; it can be translated once it completes or is cancelled")
        rows = exporters.with_speaker_names(rows, names)
        spoken = [row for row in rows if (row.get("text") or "").strip()]
        if not spoken:
            raise HTTPException(422, "The transcript is empty, so there is nothing to translate")
        if sum(len(row["text"]) for row in spoken) > nim.MAX_TRANSCRIPT_CHARS:
            raise HTTPException(422, f"Translation accepts at most {nim.MAX_TRANSCRIPT_CHARS:,} characters")
        provider = nim.selected_provider(api.state.store)
        keys = nim.configured_keys(provider)
        if not keys:
            raise HTTPException(503, provider.no_key_reason)
        flight = (job_id, f"translation:{code}")
        with api.state.jobs_lock:
            if flight in api.state.ai_in_flight:
                raise HTTPException(409, "This translation is already running")
            api.state.ai_in_flight.add(flight)
            api.state.ai_cancelled.discard(flight)
        try:
            texts, model, usage = nim.translate([row["text"] for row in spoken], language, keys,
                                                source=MLX_LANGUAGE_NAMES.get(spoken_in or ""),
                                                cancelled=lambda: flight in api.state.ai_cancelled, provider=provider)
        except nim.NimCancelled:
            raise HTTPException(409, "This translation was cancelled") from None
        except nim.NimRequestError as exc:
            raise HTTPException(502, str(exc)) from None
        finally:
            with api.state.jobs_lock:
                api.state.ai_in_flight.discard(flight)
        with api.state.jobs_lock:
            cancelled = flight in api.state.ai_cancelled
            api.state.ai_cancelled.discard(flight)
        if cancelled:
            raise HTTPException(409, "This translation was cancelled")
        items = [{**{key: row[key] for key in ("start", "end", "speaker") if row.get(key) is not None}, "text": text}
                 for row, text in zip(spoken, texts)]
        result = {"mode": "translation", "language": code, "text": "\n".join(texts), "items": items, "model": model,
                  "created_at": time.time(), "source_digest": transcript_digest(rows)}
        if usage:
            result["usage"] = usage
        with api.state.jobs_lock:
            job = previous = None
            try:
                job = deps.find_job(job_id)
                if job is None:
                    raise HTTPException(404, "Job not found")
                previous = job.ai_results
                job.ai_results = [item for item in previous
                                  if (item.get("mode"), item.get("language")) != ("translation", code)] + [result]
                api.state.store.save_job(job)
            except StorageError:
                # The translation took minutes to make, so hand it over even though it could not be kept.
                logger.exception("Could not save the translation of job %s", job_id)
                if previous is not None:
                    job.ai_results = previous  # memory must not hold what the database does not
                return {**result, "saved": False, "warning": NOT_SAVED_MESSAGE}
        return result

    @api.post("/api/jobs/{job_id}/translation/cancel", responses={
        404: {"description": "Job not found"},
        409: {"description": "This translation is not running"}})
    def cancel_translation(job_id: str, request: TranslationCancelRequest):
        """Ask a running translation to stop. A result that arrives after cancel is discarded."""
        code = request.language.strip().lower()
        flight = (job_id, f"translation:{code}")
        with api.state.jobs_lock:
            job = deps.find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            if flight not in api.state.ai_in_flight:
                raise HTTPException(409, "This translation is not running")
            api.state.ai_cancelled.add(flight)
        return {"id": job_id, "language": code, "cancelled": True}
