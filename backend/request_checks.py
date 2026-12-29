"""Check a request's model, language and options before work starts, and word failures for users."""
from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend import cloud_speech, diarization, known_speakers
from backend.job_store import DEFAULT_BEAM_SIZE, Job
from backend.live_config import live
from backend.model_catalog import (COMPUTE_TYPES, KNOWN_MODELS, MLX_LANGUAGE_NAMES, MODEL_ALIASES, MODEL_CATALOG_BY_ID,
                                   RUNTIME_CAPABILITIES, WHISPER_LANGUAGE_CODES, model_capabilities)
from backend.runtimes import FasterWhisperAdapter

# The name stays backend.app, so log filters written for it still match.
logger = logging.getLogger("backend.app")

MAX_INITIAL_PROMPT_CHARS = 1000
LIVE_CAPTION_BUSY = "A live caption is running; wait for it to finish before starting a transcription"


def live_caption_running(api) -> bool:
    lock = getattr(api.state, "captioning", None)
    return lock is not None and lock.locked()


def _download_error(exc: BaseException) -> str | None:
    """Say what to do when Hugging Face could not supply a model. Its own messages talk about snapshots and settings."""
    names, seen = set(), set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        names.update(kind.__name__ for kind in type(cause).__mro__)
        cause = cause.__cause__ or cause.__context__
    # Checked first: the loader answers a missing repository by looking for a local copy, which then fails too.
    if "GatedRepoError" in names:
        return "This model needs its licence accepted on Hugging Face before it can be downloaded. Choose another model."
    if "RepositoryNotFoundError" in names:
        return "Hugging Face has no public model with this name. Check the spelling, or choose another model."
    if "LocalEntryNotFoundError" in names:
        return ("This model is not downloaded yet and could not be downloaded now. Check the internet connection and try "
                "again, or choose a model that is already downloaded.")
    return None


def _public_error(exc: Exception) -> str:
    """Keep useful diagnostics without returning local server paths."""
    if explained := _download_error(exc):
        return explained
    message = str(exc).replace(str(live().MODEL_CACHE), "<model cache>")
    # The temporary directory is whatever TMPDIR says (on macOS, a per-user folder), so redact it too.
    temp_roots = {tempfile.gettempdir(), str(Path(tempfile.gettempdir()).resolve()), "/tmp", "/private/tmp"}
    alternatives = "|".join(re.escape(root.rstrip("/")) for root in sorted(temp_roots, key=len, reverse=True))
    message = re.sub(rf"(?:{alternatives})/whisper-upload-[^\s:'\"]+", "<uploaded audio>", message)
    message = re.sub(rf"(?:{alternatives})/(?:stt-pcm|stt-diarize)-[^\s:'\"]+", "<path>", message)
    # Any other absolute path, including ones outside the temp roots.
    message = diarization.redact_paths(message)
    return message[:1000] or exc.__class__.__name__


def _require_audio(paths: list[Path], names: list[str] | None = None) -> None:
    """Refuse uploads with no audio track before they are queued, so the failure is immediate and clear.
    `names` are the files' own names, given when there are several, so the message says which one to remove."""
    labels = dict(zip(paths, names or []))
    for path in paths:
        label = f"{labels[path]}: " if path in labels else ""
        try:
            info = live()._ffprobe_media(path)
        except RuntimeError as exc:
            for other in paths:
                other.unlink(missing_ok=True)
            raise HTTPException(422, label + _public_error(exc)) from exc
        if not info["has_audio"]:
            for other in paths:
                other.unlink(missing_ok=True)
            raise HTTPException(422, f"{label}The file has no audio track to transcribe.")


def _normalize_language(language: str | None) -> str | None:
    """Return a Whisper language code, or None for auto-detection. Unknown codes are refused before any upload is stored."""
    if language is None:
        return None
    if len(language) > 20:
        raise HTTPException(422, "language must be at most 20 characters")
    code = language.strip().lower()
    if code in ("", "auto"):
        return None
    if code not in WHISPER_LANGUAGE_CODES:
        raise HTTPException(422, f"Unknown language code '{code}'. Use a code such as en or vi, or auto to detect it.")
    return code


def _spoken_language(model: str, language: str | None) -> str | None:
    """An English-only model must be told so: some can still guess another language and write nonsense."""
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    return "en" if language is None and catalog_model and catalog_model.get("languages") == "English" else language


def _require_model_language(model: str, runtime: str, language: str | None) -> None:
    """Refuse a language this model cannot accept, before any upload is stored."""
    if language is None:
        return
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    if catalog_model and catalog_model.get("languages") == "English" and language != "en":
        raise HTTPException(422, "This model accepts only English. Use en, or auto to detect the language.")
    if runtime == "mlx-audio" and language not in MLX_LANGUAGE_NAMES:
        raise HTTPException(422, f"Language '{language}' is not supported by this model. "
                                  "Use a supported code, or auto to detect the language.")


def _normalize_task(task: str, model: str, runtime: str) -> str:
    """"transcribe", or "translate" for English text. Refused for a model that would ignore it and return the original."""
    if task not in ("transcribe", "translate"):
        raise HTTPException(422, "task must be transcribe or translate")
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    known = (catalog_model.get("controls") or {}).get("translation", False) if catalog_model else True
    if task == "translate" and (runtime != "faster-whisper" or not known):
        raise HTTPException(422, "This model cannot translate. Use a multilingual Whisper model such as small, "
                                 "medium or large-v3.")
    return task


def _check_initial_prompt(initial_prompt: str | None) -> None:
    if initial_prompt is not None and len(initial_prompt) > MAX_INITIAL_PROMPT_CHARS:
        raise HTTPException(422, f"initial_prompt must be at most {MAX_INITIAL_PROMPT_CHARS} characters")


@dataclass(frozen=True)
class AcceptedControls:
    beam_size: int | None
    vad_filter: bool | None
    initial_prompt: str | None
    ignored: list[str]
    language: str | None = None


def _accept_controls(model: str, runtime: str, beam_size: int, vad_filter: bool,
                     initial_prompt: str | None, language: str | None = None) -> AcceptedControls:
    """Accept controls the runtime cannot apply. They are stored as NULL and reported by name."""
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    capabilities = model_capabilities(runtime, catalog_model.get("capabilities") if catalog_model else None)
    ignored: list[str] = []
    if not capabilities["beamSize"]:
        if beam_size != DEFAULT_BEAM_SIZE:
            ignored.append("beam_size")
        beam_size = None
    if not capabilities["vad"]:
        if vad_filter:
            ignored.append("vad_filter")
        vad_filter = None
    if not capabilities["initialPrompt"]:
        if initial_prompt:
            ignored.append("initial_prompt")
        initial_prompt = None
    if capabilities.get("languageHint") == "auto" and language:
        ignored.append("language")
        language = None
    return AcceptedControls(beam_size, vad_filter, initial_prompt, ignored, language)


def _use_batched(job: Job, batched: bool) -> None:
    """Turn on the batched pipeline for a faster-whisper job; other runtimes report it as ignored."""
    if not batched:
        return
    if job.runtime != FasterWhisperAdapter.runtime_id:
        job.ignored_controls = [*job.ignored_controls, "batched"]
        return
    job.control.batched = True
    job.vad_filter = True  # the pipeline cuts the audio at pauses, so voice detection is always on


def _use_mark_unsure(job: Job, mark_unsure: bool) -> None:
    """Ask faster-whisper for doubted words; other runtimes report the request as ignored."""
    if not mark_unsure:
        job.mark_unsure = job.control.mark_unsure = False
        return
    if job.runtime != FasterWhisperAdapter.runtime_id:
        job.ignored_controls = [*job.ignored_controls, "mark_unsure"]
        job.mark_unsure = job.control.mark_unsure = False
        return
    job.mark_unsure = job.control.mark_unsure = True


def _require_diarization(requested: bool, runtime: str) -> None:
    if not requested:
        return
    if not RUNTIME_CAPABILITIES.get(runtime, {}).get("timedSegments", False):
        # Labels are matched to segment times, which this runtime does not give reliably for every model.
        raise HTTPException(422, f"Speaker labels are not offered on the {runtime} runtime. Use a faster-whisper model.")
    state = diarization.availability()
    if not state["available"]:
        raise HTTPException(422, state["reason"])


def _run_diarization(job: Job, path: Path, duration: float | None, store: Any = None,
                     lock: Any = None) -> dict[str, Any]:
    """Attach speaker labels to a finished transcript. A failure keeps the transcript and records the reason."""
    report: dict[str, Any] = {"model": diarization.MODEL_ID, "license": diarization.MODEL_LICENSE}
    try:
        # Fingerprints are only asked for while the person has recognition turned on.
        voices: dict[str, list[float]] | None = {} if store is not None and known_speakers.enabled(store) else None
        extra = {} if voices is None else {"voices": voices}
        turns = diarization.diarize_file(path, seconds=duration, should_stop=lambda: job.cancel_requested,
                                         cache_dir=live().MODEL_CACHE, **extra)
    except Exception as exc:
        if job.cancel_requested:
            return {**report, "status": "cancelled", "speakers": 0}
        logger.exception("Speaker labelling failed for job %s; keeping the transcript", job.id)
        reason = diarization.redact_paths(_public_error(exc))
        return {**report, "status": "failed", "speakers": 0, "reason": reason}
    labels: dict[str, str] = {}
    speakers = diarization.attach_speakers(job.segments, turns, labels)
    if voices:
        try:
            with lock:
                recognised = known_speakers.record(
                    store, job, {labels[raw]: vector for raw, vector in voices.items() if raw in labels})
            if recognised:
                report["recognised"] = recognised
        except Exception:  # the labels are good without names
            logger.warning("Could not check job %s against the saved voices", job.id)
    if not speakers and job.segments:
        report["reason"] = "No voices could be told apart in this recording, so its lines have no speaker labels."
    return {**report, "status": "completed", "speakers": speakers}


def _validate_model_settings(model: str, compute_type: str, beam_size: int, runtime: str | None = None,
                             available_runtimes: set[str] | None = None) -> tuple[str, str]:
    """Return the (runtime, compute_type) pair the runtime will actually use."""
    if not model.strip() or len(model) > 200:
        raise HTTPException(422, "model must be a non-empty model name (max 200 characters)")
    if model not in KNOWN_MODELS and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", model):
        raise HTTPException(422, "model must be a supported model name or Hugging Face owner/model identifier")
    if any(part in {".", ".."} for part in model.split("/")):
        raise HTTPException(422, "model identifier is invalid")
    if not 1 <= beam_size <= 20:
        raise HTTPException(422, "beam_size must be between 1 and 20")
    catalog_id = MODEL_ALIASES.get(model, model)
    catalog_model = MODEL_CATALOG_BY_ID.get(catalog_id)
    if catalog_model and not catalog_model["supported"]:
        raise HTTPException(422, f"Model family is catalogued but not supported yet: {catalog_model['family']}")
    expected_runtime = catalog_model.get("runtime") if catalog_model else None
    runtime = runtime or expected_runtime or "faster-whisper"
    if expected_runtime and runtime != expected_runtime:
        raise HTTPException(422, f"Model {model} requires the {expected_runtime} runtime")
    if available_runtimes is None:
        available_runtimes = {FasterWhisperAdapter.runtime_id}
    if runtime not in available_runtimes:
        raise HTTPException(422, f"Inference runtime is not installed: {runtime}")
    if runtime == cloud_speech.RUNTIME_ID and not cloud_speech.configured():
        raise HTTPException(422, cloud_speech.NO_KEY_REASON)
    capabilities = model_capabilities(runtime, catalog_model.get("capabilities") if catalog_model else None)
    if capabilities["computeTypes"]:
        if compute_type not in COMPUTE_TYPES:
            raise HTTPException(422, f"compute_type must be one of: {', '.join(sorted(COMPUTE_TYPES))}")
    else:
        # CTranslate2 quantization does not apply; keep a stable sentinel for job and cache keys.
        compute_type = "native"
    return runtime, compute_type
