"""Local FastAPI wrapper around faster-whisper."""

import asyncio
import logging
import os
import shutil
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

# Unused here, but tests patch these standard modules through backend.app.

from backend import api_token, audio_timeline, dependency_lock, diarization, exporters, ffmpeg_check, instance_lock, nim, transcript_checks, vocabulary
# The moved names are imported here so that callers and tests keep finding them on backend.app.
from backend.history_routes import register_history_routes, retention_loop
from backend.web_ui import register_web_ui
from backend.assist_routes import AssistDeps, register_assist_routes
from backend.job_store import REPO_ROOT
from backend.audio_store import AudioStore
from backend.worker import SerialWorker
from backend.job_store import (DEFAULT_MODEL, INTERRUPTED_MESSAGE, TERMINAL_STATUSES, Job, JobCancelled, JobStore,
                               StorageError, _data_dir, _data_dir_label)
from backend.model_catalog import (MLX_LANGUAGE_NAMES, model_capabilities, accepts_prompt, MODEL_CATALOG,
                                   MODEL_CATALOG_BY_ID, COMPUTE_TYPES, WHISPER_LANGUAGE_CODES, _model_is_cached,
                                   _cache_folder, _folder_bytes, _remove_model_folder)
from backend.media import _ffprobe_media
from backend.runtimes import (ModelBusy, ModelManager)
from backend.request_checks import (LIVE_CAPTION_BUSY, MAX_INITIAL_PROMPT_CHARS, _public_error, _require_audio,
                                    _normalize_language, _require_model_language, _normalize_task,
                                    _check_initial_prompt, _accept_controls, _require_diarization, _run_diarization,
                                    _spoken_language, _validate_model_settings, live_caption_running)
from backend.uploads import (_store_upload, _LIVE_UPLOADS, _LIVE_UPLOADS_LOCK, _track_upload, _untrack_upload,
                             _sweep_stale_temp_files)
from backend.middleware import LocalAndBoundedUploadMiddleware
from backend.transcription_routes import TranscriptionDeps, register_transcription_routes  # noqa: F401
from backend.model_routes import ModelDeps, register_model_routes  # noqa: F401
from backend.batch_routes import BatchDeps, register_batch_routes  # noqa: F401
from backend.job_routes import register_job_routes
from backend.known_speakers import register_known_speaker_routes
from backend.transcript_routes import register_transcript_routes
from backend.library_routes import register_library_routes
from backend.openai_routes import OpenAIDeps, register_openai_routes

logger = logging.getLogger(__name__)


def _env_int(name: str, default: str) -> int:
    """Read a count or byte limit from the environment. A bad value stops startup with the variable's name."""
    raw = os.environ.get(name, default)
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1; got {raw!r}")
    return value


def _env_seconds(name: str, default: str) -> float:
    raw = os.environ.get(name, default)
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not (value > 0 and value != float("inf")):
        raise ValueError(f"{name} must be a positive number of seconds; got {raw!r}")
    return value


MAX_UPLOAD_BYTES = _env_int("WHISPER_MAX_UPLOAD_BYTES", str(2 * 1024**3))
MAX_MULTIPART_OVERHEAD_BYTES = _env_int("WHISPER_MULTIPART_OVERHEAD_BYTES", str(1024 * 1024))
MAX_ACTIVE_JOBS = _env_int("WHISPER_MAX_ACTIVE_JOBS", "10")  # running plus queued; each queued upload is kept on disk until it runs
MAX_BATCH_FILES = _env_int("WHISPER_MAX_BATCH_FILES", "25")
MAX_BATCH_UPLOAD_BYTES = _env_int("WHISPER_MAX_BATCH_UPLOAD_BYTES", str(8 * 1024**3))
MAX_AUDIO_SECONDS = _env_seconds("WHISPER_MAX_AUDIO_SECONDS", "7200")
MODEL_CACHE = Path(os.environ.get("WHISPER_MODEL_CACHE", str(Path(__file__).parent.parent / "models")))


API_ENDPOINTS = (
    {"method": "GET", "path": "/api/capabilities", "purpose": "Limits, accepted formats, runtimes and this endpoint list"},
    {"method": "GET", "path": "/api/health", "purpose": "Service status, active jobs, loaded models"},
    {"method": "GET", "path": "/api/session", "purpose": "Whether this browser holds the API token. Open to every local caller"},
    {"method": "POST", "path": "/api/session", "purpose": "Paste the API token once; sets the HttpOnly cookie the web app uses"},
    {"method": "GET", "path": "/api/session/token", "purpose": "The API token, for Settings. Needs the token"},
    {"method": "GET", "path": "/api/models", "purpose": "Runnable models, cache state, runtimes"},
    {"method": "POST", "path": "/api/models/load", "purpose": "Download (if needed), load and warm a model"},
    {"method": "POST", "path": "/api/models/unload", "purpose": "Release resident models and accelerator memory"},
    {"method": "GET", "path": "/api/models/cache", "purpose": "Every catalog model with its cached flag and bytes on disk"},
    {"method": "DELETE", "path": "/api/models/cache/{model_id:path}", "purpose": "Delete one model's cached files (404 unknown id, 409 while in use)"},
    {"method": "POST", "path": "/api/probe", "purpose": "Inspect a media file's streams and duration (no transcription)"},
    {"method": "POST", "path": "/api/jobs", "purpose": "Queue one transcription from an uploaded file"},
    {"method": "GET", "path": "/api/jobs", "purpose": "Stored jobs, newest first, metadata only without segments (?limit=&offset=&q=); q searches file names, speaker names and transcript text and adds a match preview"},
    {"method": "GET", "path": "/api/jobs/{job_id}", "purpose": "Job state, progress and segments; ?wait=SECONDS long-polls until finished"},
    {"method": "DELETE", "path": "/api/jobs/{job_id}", "purpose": "Delete a finished job, its transcript and any kept audio (409 while queued or running)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/cancel", "purpose": "Cancel a queued or running job (partial text is kept)"},
    {"method": "PUT", "path": "/api/ai/provider", "purpose": "Choose the AI provider for summaries, action items and translation: nvidia (NVIDIA NIM, default) or freerouter (needs FREEROUTER_API_KEY). Saved, so it survives a restart"},
    {"method": "POST", "path": "/api/jobs/{job_id}/ai", "purpose": "Summary or action items for a finished job via the selected AI provider (NVIDIA NIM by default); sends transcript text only (503 without a key). Modes summary, action_items, and the quote-checked summary_cited, action_items_cited and speaker_names (items carry a quote, start time and segment_id; unverifiable items are dropped and counted)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/ai/cancel", "purpose": "Stop a running AI mode for this job and do not save its result"},
    {"method": "POST", "path": "/api/jobs/{job_id}/speaker-log", "purpose": "Suggest speaker names from a meeting bot speaking log, e.g. {\"events\": [{\"t\": 1.5, \"name\": \"Priya\", \"active\": true}]}; returns {\"suggestions\": {\"Speaker 1\": \"Priya\"}} and saves nothing"},
    {"method": "GET", "path": "/api/known-speakers", "purpose": "Whether known speakers are recognised (off by default) and the saved names; voice fingerprints are never returned"},
    {"method": "PUT", "path": "/api/known-speakers/enabled", "purpose": "Set {\"enabled\": true|false}; fingerprints are biometric data kept only on this computer, and turning it off deletes them all"},
    {"method": "POST", "path": "/api/known-speakers", "purpose": "Remember a voice: {\"job_id\", \"label\", \"name\"} of a job transcribed with speaker labels while recognition was on"},
    {"method": "PATCH", "path": "/api/known-speakers/{speaker_id}", "purpose": "Rename a saved voice"},
    {"method": "DELETE", "path": "/api/known-speakers/{speaker_id}", "purpose": "Forget one saved voice and its fingerprints"},
    {"method": "DELETE", "path": "/api/known-speakers", "purpose": "Forget every saved voice and fingerprint"},
    {"method": "GET", "path": "/api/jobs/{job_id}/voices", "purpose": "Speaker labels of a job that can be remembered"},
    {"method": "PUT", "path": "/api/jobs/{job_id}/speaker-names", "purpose": "Save the names given to speaker labels, e.g. {\"names\": {\"Speaker 1\": \"Priya\"}}; History and the job JSON then carry speaker_names. Replaces every name"},
    {"method": "PATCH", "path": "/api/jobs/{job_id}/speaker-names", "purpose": "Change only the speaker names sent and keep the others; an empty name removes one"},
    {"method": "GET", "path": "/api/jobs/{job_id}/export", "purpose": "Download a finished job as txt, srt, vtt, json, md or docx (?format=). Saved speaker names replace the labels; ?speaker_names=false keeps Speaker 1, Speaker 2"},
    {"method": "PUT", "path": "/api/jobs/{job_id}/segments", "purpose": "Save an edited transcript, e.g. {\"segments\": [{\"start\": 0, \"end\": 2, \"text\": \"Hello\"}]}. The first save keeps the original; send base_edited_at to get 409 instead of overwriting a newer edit"},
    {"method": "POST", "path": "/api/jobs/{job_id}/restore", "purpose": "Discard saved edits and return to the original transcript (409 when there are none)"},
    {"method": "GET", "path": "/api/jobs/{job_id}/audio", "purpose": "The recording, only for a job started with keep_audio=true (404 otherwise)"},
    {"method": "DELETE", "path": "/api/jobs/{job_id}/audio", "purpose": "Delete the kept recording and leave the transcript"},
    {"method": "POST", "path": "/api/render", "purpose": "Render segments sent in the request as txt, srt, vtt, json, md or docx; saves nothing"},
    {"method": "POST", "path": "/api/batches", "purpose": "Queue up to N files that run one after another"},
    {"method": "GET", "path": "/api/batches", "purpose": "Stored batches, newest first, paginated like GET /api/jobs (limit, offset)"},
    {"method": "GET", "path": "/api/batches/{batch_id}", "purpose": "Batch counts, per-file status and transcripts; ?segments=false leaves the transcripts out, for polling"},
    {"method": "DELETE", "path": "/api/batches/{batch_id}", "purpose": "Delete a finished batch, its jobs and any kept audio (409 while any file is queued or running)"},
    {"method": "POST", "path": "/api/batches/{batch_id}/cancel", "purpose": "Cancel remaining files in a batch"},
    {"method": "GET", "path": "/api/batches/{batch_id}/export", "purpose": "Download a finished batch as txt, json, md or docx (?format=)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/rerun", "purpose": "Transcribe a kept recording again as a new job, with the settings sent; the old transcript stays"},
    {"method": "GET", "path": "/api/tags", "purpose": "Every tag in use with its job count; GET /api/jobs?tag= filters by one"},
    {"method": "PUT", "path": "/api/jobs/{job_id}/tags", "purpose": "Replace a job's tags, e.g. {\"tags\": [\"Clients\"]}"},
    {"method": "POST", "path": "/api/jobs/delete", "purpose": "Delete several finished jobs, e.g. {\"ids\": [\"…\"]}; running or unknown ids are skipped"},
    {"method": "GET", "path": "/api/folders", "purpose": "Every History folder with its count, subfolders included; GET /api/jobs?folder= filters by one"},
    {"method": "POST", "path": "/api/jobs/folder", "purpose": "File transcripts, e.g. {\"ids\": [\"…\"], \"folder\": \"Clients/Acme\"}; null takes them out"},
    {"method": "POST", "path": "/api/folders/rename", "purpose": "Rename a folder and everything under it, e.g. {\"folder\": \"Clients\", \"to\": \"Customers\"}"},
    {"method": "POST", "path": "/api/import", "purpose": "Add an .srt, .vtt or .txt file (multipart field file, optional folder) to History as a finished transcript"},
    {"method": "GET", "path": "/api/settings", "purpose": "Stored settings; ?preview_days=N counts the recordings that limit would delete"},
    {"method": "PUT", "path": "/api/settings", "purpose": "Set {\"audio_retention_days\": N or null}; older kept recordings are deleted, transcripts stay"},
    {"method": "GET", "path": "/api/backup", "purpose": "All of History as a zip; ?include_audio=true adds the kept recordings"},
    {"method": "POST", "path": "/api/restore", "purpose": "Add the jobs of a backup zip to History; existing ones are left as they are"},
    {"method": "GET", "path": "/api/vocabulary", "purpose": "Saved terms (a hint for every new transcription) and fixes (applied to its text)"},
    {"method": "PUT", "path": "/api/vocabulary", "purpose": "Replace them, e.g. {\"terms\": [\"Kubernetes\"], \"replacements\": [{\"from\": \"cube ernetes\", \"to\": \"Kubernetes\"}]}"},
    {"method": "POST", "path": "/api/live", "purpose": "Words in a short piece (up to 60 s) of a recording still being made; nothing is saved (429 while a job runs)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/translation", "purpose": "Translate a finished transcript, e.g. {\"language\": \"fr\"}, via the selected AI provider (NVIDIA NIM by default); sends transcript text only (503 without a key)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/translation/cancel", "purpose": "Stop a running translation for this job and do not save its result"},
    {"method": "POST", "path": "/v1/audio/transcriptions", "purpose": "OpenAI-compatible transcription: waits for the result and saves nothing; downloaded models only"},
    {"method": "POST", "path": "/v1/audio/translations", "purpose": "OpenAI-compatible translation into English"},
    {"method": "GET", "path": "/v1/models", "purpose": "OpenAI-compatible list of downloaded models"},
    {"method": "GET", "path": "/v1/models/{model_id:path}", "purpose": "OpenAI-compatible details of one listed model (404 otherwise)"},
    {"method": "GET", "path": "/api/storage", "purpose": "Where jobs, transcripts and kept recordings are stored, with counts and bytes"},
)
ACCEPTED_EXTENSIONS = ("wav", "mp3", "m4a", "aac", "flac", "ogg", "opus", "wma", "mp4", "m4v", "mov", "mkv", "webm")


SHUTDOWN_GRACE_SECONDS = 5.0


def find_job_in(api: FastAPI) -> Callable[[str], Job | None]:
    def find_job(job_id: str) -> Job | None:
        # Caller holds jobs_lock.
        job = api.state.jobs.get(job_id)
        return job if job is not None else api.state.store.load_job(job_id)
    return find_job


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else None


def create_app(manager: ModelManager | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # An old FFmpeg or drifted packages refuse the start, before the instance lock is taken; the message says how to fix it.
        # uvicorn sets its own loggers to INFO, so these lines show in the server's startup output.
        startup_log = logging.getLogger("uvicorn.error")
        startup_log.info("FFmpeg %s accepted (needs %s or newer)", ffmpeg_check.check(), ffmpeg_check.MINIMUM_TEXT)
        startup_log.info("%d locked packages match backend/requirements.lock", dependency_lock.check())
        # Restart recovery and temp cleanup run when the server starts, never when this module is imported.
        owner, lock = instance_lock.claim(api.state.store.data_dir)
        expiry = None
        if owner:
            waiting = [job for job in api.state.store.queued_with_recording() if api.state.audio.locate(job.audio_file)]
            api.state.store.mark_interrupted(keep=[job.id for job in waiting])
            _sweep_stale_temp_files()
            if api.state.store.list_jobs(limit=1, offset=0)[1]:  # an empty history may be a replaced database, so nothing is swept
                api.state.audio.sweep(api.state.store.audio_files())
            expiry = asyncio.create_task(retention_loop(api, find_job_in(api)))
            for job in waiting:
                resume_job(job)
        yield
        if expiry is not None:
            expiry.cancel()
        await asyncio.to_thread(stop_work)
        if lock is not None:
            lock.close()

    api = FastAPI(title="STT Studio Local API", version="1.0.0", lifespan=lifespan)
    token = api_token.load_or_create(_data_dir())
    api.add_middleware(LocalAndBoundedUploadMiddleware, api_token=token)
    api.state.models = manager or ModelManager()
    # Jobs still queued or running live here; finished jobs are read back from the store.
    api.state.jobs = {}
    api.state.store = JobStore(_data_dir())
    api.state.audio = AudioStore(api.state.store.data_dir)
    api.state.jobs_lock = threading.Lock()
    api.state.captioning = threading.Lock()  # held while a live caption is transcribing
    api.state.ai_in_flight = set()  # (job id, mode) pairs with a NIM call running
    api.state.ai_cancelled = set()  # (job id, mode) pairs the caller asked to stop
    api.state.executor = SerialWorker("whisper-job")
    api.state.downloader = SerialWorker("model-wait")  # jobs whose model is still to be downloaded wait here
    api.state.stopping = False
    uploads: dict[str, Path] = {}  # temporary recording of each queued or running job
    data_label = _data_dir_label(api.state.store.data_dir)

    @api.exception_handler(RequestValidationError)
    def invalid_request(_request, exc: RequestValidationError):
        errors = exc.errors()
        try:
            return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errors)})
        except (ValueError, RecursionError):
            # The refused value itself (NaN, half a surrogate pair, very deep nesting) cannot be sent back as JSON.
            safe = [{"type": e["type"], "loc": [ascii(p) if isinstance(p, str) and not p.isascii() else p for p in e["loc"]],
                     "msg": e["msg"]} for e in errors]
            return JSONResponse(status_code=422, content={"detail": safe})

    @api.exception_handler(UnicodeEncodeError)
    def unwritable_text(_request, _exc: UnicodeEncodeError):
        # JSON can carry half of a surrogate pair (a broken emoji), which no file or database can hold.
        return JSONResponse(status_code=422, content={"detail": "The text contains a broken character that cannot be saved. "
                                                                "Remove it and try again."})

    @api.exception_handler(StorageError)
    def storage_unavailable(_request, exc: StorageError):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    find_job = find_job_in(api)

    def save_with_retry(job: Job) -> bool:
        # Caller holds jobs_lock. One retry covers a transient failure; a second failure means no durable row.
        for attempt in (1, 2):
            try:
                api.state.store.save_job(job)
                return True
            except StorageError:
                logger.warning("Could not save the state of job %s (attempt %d)", job.id, attempt)
        return False

    # Last time a partial transcript was written, per job. Saves stay about a second apart.
    _segment_checkpoint_at: dict[str, float] = {}
    # A save that is due for lines that came too soon after the last one. Speech models return lines in bursts, and the
    # next burst can be a minute away.
    _segment_save_due: dict[str, threading.Timer] = {}

    def save_later(job: Job, delay: float) -> None:
        def save() -> None:
            with api.state.jobs_lock:
                if _segment_save_due.pop(job.id, None) is None or job.status != "running":
                    return
                if save_with_retry(job):
                    _segment_checkpoint_at[job.id] = time.monotonic()

        with api.state.jobs_lock:
            if job.id not in _segment_save_due:
                timer = _segment_save_due[job.id] = threading.Timer(delay, save)
                timer.daemon = True
                timer.start()

    def checkpoint_segments(job: Job, *, force: bool = False) -> None:
        """Write the segments produced so far. A crash then leaves those rows in SQLite.

        Tiny segments do not each write a row. A part end always writes.
        """
        now = time.monotonic()
        previous = _segment_checkpoint_at.get(job.id)
        if not force and previous is not None and now - previous < 1.0:
            save_later(job, 1.0 - (now - previous))
            return
        with api.state.jobs_lock:
            if not save_with_retry(job):
                return
        _segment_checkpoint_at[job.id] = now

    def finish(job: Job, status: str, error: str | None = None, progress: float | None = None) -> None:
        """Persist the final state, then apply it in memory. Readers hold jobs_lock, so they never see a
        status the database does not hold."""
        _segment_checkpoint_at.pop(job.id, None)
        changes: dict[str, Any] = {"status": status, "error": error}
        if progress is not None:
            changes["progress"] = progress
        with api.state.jobs_lock:
            if (timer := _segment_save_due.pop(job.id, None)) is not None:
                timer.cancel()
            if save_with_retry(replace(job, **changes)):
                job.status, job.error = status, error
                if progress is not None:
                    job.progress = progress
                api.state.jobs.pop(job.id, None)
                return
            # Never report a job as completed without a durable row.
            failure = "Transcript could not be saved"
            saved = save_with_retry(replace(job, status="failed", error=failure))
            job.status, job.error = "failed", failure
            if saved:
                api.state.jobs.pop(job.id, None)
            else:
                # Kept in memory so readers see the failure instead of a stale status.
                logger.error("Job %s stays in memory as failed because its row could not be saved", job.id)

    def cancel_queued(job: Job) -> None:
        # Caller holds jobs_lock. The row is saved before memory changes, so a failed save leaves both as they were.
        api.state.store.save_job(replace(job, cancel_requested=True, status="cancelled"))
        job.cancel_requested = True
        job.status = "cancelled"
        job.control.cancel()  # stops a wait for a download
        api.state.jobs.pop(job.id, None)
        # It no longer counts against the cap, so its upload must not wait for its turn to be deleted.
        if not job.keep_audio and (path := uploads.pop(job.id, None)) is not None:
            path.unlink(missing_ok=True)
            _untrack_upload(path)

    def start_job(job: Job, path: Path) -> None:
        _track_upload(path)
        uploads[job.id] = path
        if job.keep_audio:
            keep_unstarted(job.id, path)  # while it waits, too: a crash must not cost the recording
        try:
            submit_job(job, path)
        except RuntimeError:  # the server began to stop after the upload was accepted
            if job.keep_audio and job.audio_file:
                return  # stays queued; the next start runs it
            discard_upload(job, path)
            _untrack_upload(path)
            uploads.pop(job.id, None)
            finish(job, "failed", INTERRUPTED_MESSAGE)
            raise HTTPException(503, "The server is shutting down") from None

    def submit_job(job: Job, path: Path) -> None:
        if getattr(api.state.models, "needs_download", lambda *_: False)(job.model, job.runtime):
            api.state.downloader.submit(queue_when_downloaded, job, path)  # jobs with a model on disk go ahead
        else:
            api.state.executor.submit(run_job, job, path)

    def resume_job(job: Job) -> None:
        """Queue a job again that was still waiting when the server stopped. Its recording is already kept, so it is
        not an upload that may be deleted."""
        job.keep_audio = True
        job.control.mark_unsure = job.mark_unsure
        job.control.batched = bool((job.info or {}).get("batched"))
        job.segments = []
        with api.state.jobs_lock:
            api.state.jobs[job.id] = job
        submit_job(job, api.state.audio.locate(job.audio_file))

    def discard_upload(job: Job, path: Path) -> None:
        """Delete the temporary upload once the job is done with it. A recording the person asked to keep and that
        could not be kept stays on disk under another name, out of reach of the temp-file sweep."""
        if job.audio_file and path == api.state.audio.locate(job.audio_file):
            return  # this is the kept recording itself
        if job.keep_audio and not job.audio_file and path.is_file():
            left = path.with_name(unkept_name(job, path))
            try:
                path.rename(left)
                logger.warning("The recording of job %s could not be kept; the upload is at %s", job.id, left)
            except OSError:
                logger.exception("Could not set aside the upload of job %s; it is at %s", job.id, path)
            return
        path.unlink(missing_ok=True)

    def unkept_name(job: Job, path: Path) -> str:
        return f"stt-unkept-{job.id}{path.suffix}"

    def queue_when_downloaded(job: Job, path: Path) -> None:
        try:
            api.state.models.fetch(job.model, job.compute_type, job.runtime, job.control)
        except Exception:
            pass  # cancelled, or the download failed: run_job settles the job and reports why
        api.state.executor.submit(run_job, job, path)

    def stop_work() -> None:
        """Server shutdown: ask the running job to stop, wait briefly, and leave no recording behind.

        A model that is still decoding cannot be interrupted. Its thread is a daemon, so the process exits anyway and
        the next start marks the job as interrupted.
        """
        api.state.stopping = True
        with api.state.jobs_lock:
            for job in api.state.jobs.values():
                job.control.cancel()
                if job.status == "running" and not job.ephemeral:
                    save_with_retry(job)  # the lines shown so far; the process may end before the job's own thread does
        diarization.stop_for_shutdown()
        api.state.downloader.shutdown(timeout=SHUTDOWN_GRACE_SECONDS)  # cancelled above, so these settle at once
        if not api.state.executor.shutdown(timeout=SHUTDOWN_GRACE_SECONDS):
            for job_id, path in list(uploads.items()):
                job = api.state.jobs.get(job_id)
                if job is not None and job.keep_audio and not job.audio_file:
                    keep_unstarted(job_id, path)
                if job is not None:
                    discard_upload(job, path)
                else:
                    path.unlink(missing_ok=True)
            # The job's thread will not get to clean up, so remove the audio it had decoded.
            with _LIVE_UPLOADS_LOCK:
                decoded = [item for item in _LIVE_UPLOADS if Path(item).name.startswith("stt-pcm-")]
            for item in decoded:
                shutil.rmtree(item, ignore_errors=True)

    @api.get("/api/capabilities")
    def capabilities():
        """Everything an agent needs to plan a call: limits, formats, runtimes and endpoints."""
        runtimes = sorted(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        return {
            "service": "stt-studio",
            "api_version": api.version,
            "default_model": DEFAULT_MODEL,
            "compute_types": sorted(COMPUTE_TYPES),
            "runtimes": runtimes,
            "runtime_capabilities": {name: model_capabilities(name) for name in runtimes},
            "diarization": diarization.availability(),
            "ai": nim.availability(nim.selected_provider(api.state.store)),
            "translation_languages": MLX_LANGUAGE_NAMES,
            "languages": sorted(WHISPER_LANGUAGE_CODES),
            "tasks": ["transcribe", "translate"],
            "accepted_extensions": list(ACCEPTED_EXTENSIONS),
            "accepts_any_ffmpeg_decodable_media": True,
            "export_formats": list(exporters.EXPORT_FORMATS),
            "batch_export_formats": list(exporters.BATCH_EXPORT_FORMATS),
            "limits": {
                "max_upload_bytes": MAX_UPLOAD_BYTES,
                "max_batch_files": MAX_BATCH_FILES,
                "max_batch_upload_bytes": MAX_BATCH_UPLOAD_BYTES,
                "max_audio_seconds": MAX_AUDIO_SECONDS,
                "max_active_jobs": MAX_ACTIVE_JOBS,
                "max_language_length": 20,
                "beam_size": [1, 20],
            },
            "notes": [
                "The server processes a long recording in parts when it is longer than max_audio_seconds. Later parts overlap the previous cut.",
                "task=translate returns English text from a multilingual Whisper model, on this machine. The turbo, distil "
                "and English-only models cannot translate and are refused.",
                "Video files are accepted directly; ffmpeg extracts the audio track.",
                "On the mlx-audio runtime, Parakeet times each sentence. Qwen3-ASR gives no times, so it is cut at "
                "pauses and its times are approximate (info.warnings says so). Neither offers speaker labels. "
                "Qwen3-ASR accepts a vocabulary hint; Parakeet does not.",
                "diarize=true adds speaker labels (pyannote, local). It needs HF_TOKEN and the diarizer "
                "environment, runs after transcription, and a failure keeps the transcript with a reason in "
                "info.diarization. Speaker numbering is per job, so do not split a file when diarizing.",
                "Jobs, batches and transcripts persist in the local data directory until they are deleted, and ids "
                "stay valid across restarts. Audio is deleted after transcription unless the request sets "
                "keep_audio=true, which stores the file in the data directory until the job is deleted, even if the job fails. A damaged recording is transcribed as far as it can be read, and info.audio_damaged says so. A job still waiting at a restart is run again "
                "when its recording was kept; a running job, or one without a kept recording, is marked failed with "
                "'Interrupted by a server restart'.",
                "POST /api/jobs/{id}/ai (summary, action_items, summary_cited, action_items_cited or speaker_names) sends transcript text to NVIDIA NIM, never audio, "
                "and only when called. It needs NVIDIA_NIM_API_KEY_1 to _9 in .env or the environment; see capabilities.ai.",
            ],
            "endpoints": list(API_ENDPOINTS),
        }

    @api.get("/api/health")
    def health():
        with api.state.jobs_lock:
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
        return {"status": "ok", "active_jobs": active, "loaded_models": len(api.state.models.snapshot())}

    register_model_routes(api, ModelDeps(
        catalog=MODEL_CATALOG, catalog_by_id=MODEL_CATALOG_BY_ID, compute_types=COMPUTE_TYPES,
        default_model=DEFAULT_MODEL, cache_root=lambda: MODEL_CACHE, model_is_cached=_model_is_cached,
        cache_folder=_cache_folder, folder_bytes=_folder_bytes, remove_model_folder=_remove_model_folder,
        validate_model_settings=_validate_model_settings, model_capabilities=model_capabilities,
        public_error=_public_error, model_busy=ModelBusy))

    @api.post("/api/probe")
    async def probe(file: UploadFile = File(...)):
        path = await _store_upload(file)
        try:
            info = await asyncio.to_thread(_ffprobe_media, path)
        except RuntimeError as exc:
            raise HTTPException(422, _public_error(exc)) from exc
        finally:
            path.unlink(missing_ok=True)
        duration = info["duration_seconds"]
        info["filename"] = Path(file.filename or "media").name[:255]
        info["max_audio_seconds"] = MAX_AUDIO_SECONDS
        info["exceeds_audio_limit"] = bool(duration and duration > MAX_AUDIO_SECONDS)
        info["transcribable"] = bool(info["has_audio"])
        if not info["has_audio"]:
            info["reason"] = "The file has no audio track to transcribe."
        elif info["exceeds_audio_limit"]:
            info["reason"] = ("This file is longer than max_audio_seconds. "
                              "The server will process it in parts.")
        return info

    def record_segment(job: Job, row: dict[str, Any], duration: float) -> None:
        # Append in place; as_dict copies the list for readers.
        job.segments.append(row)
        if duration > 0:
            job.progress = round(min(99.9, 100.0 * float(row["end"]) / duration), 1)
        checkpoint_segments(job)

    def keep_recording(job: Job, path: Path) -> Path:
        """Move the upload into the audio folder before the work starts, so a failure or a stop cannot lose it.
        Returns where the recording is now."""
        try:
            job.audio_file = api.state.audio.keep(job.id, path)
        except OSError:
            # The transcript matters more than the copy, so the job still runs and says what happened.
            logger.exception("Could not keep the recording of job %s", job.id)
            return path
        return api.state.audio.locate(job.audio_file) or path

    def keep_unstarted(job_id: str, path: Path) -> None:
        """Keep the recording of a job that has not had its turn yet."""
        with api.state.jobs_lock:
            job = find_job(job_id)
        if job is None or not path.is_file():  # it may have been deleted since
            return
        # Moved outside the lock: onto another disk this is a long copy, and every request and save needs the lock.
        keep_recording(job, path)
        with api.state.jobs_lock:
            current = find_job(job_id)
            if current is None:  # deleted while the file was moving
                api.state.audio.delete(job.audio_file)
                return
            current.audio_file = job.audio_file
            save_with_retry(current)

    def run_job(job: Job, path: Path):
        outcome: tuple[str, str | None, float | None] = ("failed", "Transcription did not finish", None)
        cancelled_in_queue = deferred = False
        try:
            with api.state.jobs_lock:
                if job.cancel_requested:
                    cancelled_in_queue = True  # cancel_queued already saved the cancelled state
                elif api.state.stopping:
                    deferred = job.keep_audio  # with its recording kept, the next start runs it
                    raise JobCancelled()
                else:
                    api.state.store.save_job(replace(job, status="running"))
                    job.status = "running"
            if job.keep_audio and cancelled_in_queue:
                keep_unstarted(job.id, path)
            if not cancelled_in_queue:
                source = path
                if job.keep_audio:
                    source = (api.state.audio.locate(job.audio_file) or path) if job.audio_file else keep_recording(job, path)
                    checkpoint_segments(job, force=True)  # the row now names the recording
                job.segments = []
                job.control.on_segment = lambda row, duration: record_segment(job, row, duration)
                job.control.on_part = lambda: checkpoint_segments(job, force=True)
                saved = vocabulary.load(api.state.store)
                prompt = job.initial_prompt
                if accepts_prompt(job.model, job.runtime):
                    prompt = vocabulary.hint(saved, prompt, MAX_INITIAL_PROMPT_CHARS)
                rows, info = api.state.models.transcribe(
                    source, model=job.model, compute_type=job.compute_type, language=_spoken_language(job.model, job.language),
                    beam_size=job.beam_size, vad_filter=job.vad_filter, initial_prompt=prompt,
                    task=job.task, runtime=job.runtime, control=job.control)
                # Returned rows are the transcript of record. Earlier checkpoints already saved segments.
                if job.keep_audio and not job.audio_file:
                    info = {**info, "audio": {"kept": False, "reason": (
                        "The recording could not be saved; check disk space. The upload is still in the system "
                        f"temporary folder as {unkept_name(job, path)}; copy it somewhere safe soon.")}}
                if job.runtime == "faster-whisper" and job.control.batched:
                    info = {**info, "batched": True}
                warnings = transcript_checks.quality_warnings(
                    _spoken_language(job.model, job.language), info, job.control, rows,
                    bool((MODEL_CATALOG_BY_ID.get(job.model) or {}).get("capabilities", {}).get("approximateTimes")))
                if warnings:
                    info = {**info, "warnings": warnings}
                if job.control.audio_damaged:
                    info = {**info, "audio_damaged": audio_timeline.DAMAGED_MESSAGE}
                if job.control.silence_fallback:
                    info = {**info, "silence_fallback": audio_timeline.SILENCE_FALLBACK_MESSAGE}
                job.segments, job.info = rows, info
                if job.diarize:
                    job.info = {**info, "diarization": _run_diarization(job, source, info.get("duration"),
                                                                        api.state.store, api.state.jobs_lock)}
                fixed, fixes = vocabulary.apply(saved, job.segments)
                if fixes:  # the unfixed text stays restorable, like the text behind any other edit
                    job.original_segments, job.segments, job.edited_at = job.segments, fixed, time.time()
                    job.info = {**job.info, "vocabulary_fixes": fixes, "vocabulary_edited_at": job.edited_at}
                outcome = ("cancelled" if job.cancel_requested else "completed", None, 100.0)
        except JobCancelled:
            # Keep whatever was transcribed so far so the user can review or copy it.
            outcome = ("failed", INTERRUPTED_MESSAGE, None) if api.state.stopping else ("cancelled", None, None)
        except Exception as exc:
            logger.exception("Transcription failed for job %s", job.id)
            outcome = ("failed", f"Transcription failed: {_public_error(exc)}", None)
        finally:
            if job.keep_audio and not job.audio_file and not cancelled_in_queue and api.state.stopping:
                keep_recording(job, path)  # stopped before its turn
            discard_upload(job, path)
            _untrack_upload(path)
            uploads.pop(job.id, None)
            if deferred and job.audio_file:
                with api.state.jobs_lock:
                    save_with_retry(job)  # still queued, and now naming its recording
            elif not cancelled_in_queue:
                finish(job, *outcome)

    def ensure_job_slot() -> None:
        if live_caption_running(api):
            raise HTTPException(429, LIVE_CAPTION_BUSY)
        with api.state.jobs_lock:
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
        if active >= MAX_ACTIVE_JOBS:
            raise HTTPException(429, f"At most {MAX_ACTIVE_JOBS} transcription job(s) may be active")

    register_transcription_routes(api, TranscriptionDeps(
        job_type=Job, find_job=find_job, start_job=start_job, cancel_queued=cancel_queued,
        ensure_job_slot=ensure_job_slot, store_upload=_store_upload, normalize_task=_normalize_task,
        require_audio=_require_audio, validate_model_settings=_validate_model_settings,
        normalize_language=_normalize_language, require_model_language=_require_model_language,
        check_initial_prompt=_check_initial_prompt, require_diarization=_require_diarization,
        accept_controls=_accept_controls, default_model=DEFAULT_MODEL, max_active_jobs=MAX_ACTIVE_JOBS,
        terminal_statuses=TERMINAL_STATUSES))
    register_job_routes(api, find_job)
    register_known_speaker_routes(api, find_job)
    register_transcript_routes(api, find_job)
    register_history_routes(api, find_job, _store_upload, Job)
    register_library_routes(api, find_job, Job)
    register_assist_routes(api, AssistDeps(
        find_job=find_job, store_upload=_store_upload, require_audio=_require_audio,
        validate_model_settings=_validate_model_settings, normalize_language=_normalize_language,
        require_model_language=_require_model_language, accept_controls=_accept_controls, probe=_ffprobe_media,
        public_error=_public_error, default_model=DEFAULT_MODEL, max_prompt_chars=MAX_INITIAL_PROMPT_CHARS))

    register_batch_routes(api, BatchDeps(
        job_type=Job, find_job=find_job, start_job=start_job, cancel_queued=cancel_queued,
        store_upload=_store_upload, normalize_task=_normalize_task, require_audio=_require_audio,
        validate_model_settings=_validate_model_settings, normalize_language=_normalize_language,
        require_model_language=_require_model_language, check_initial_prompt=_check_initial_prompt,
        require_diarization=_require_diarization, accept_controls=_accept_controls,
        default_model=DEFAULT_MODEL, max_batch_files=MAX_BATCH_FILES, max_active_jobs=MAX_ACTIVE_JOBS,
        terminal_statuses=TERMINAL_STATUSES))

    register_openai_routes(api, OpenAIDeps(
        job_type=Job, uploads=uploads, ensure_job_slot=ensure_job_slot, store_upload=_store_upload,
        track_upload=_track_upload, untrack_upload=_untrack_upload, require_audio=_require_audio,
        validate_model_settings=_validate_model_settings, normalize_language=_normalize_language,
        require_model_language=_require_model_language, normalize_task=_normalize_task,
        check_initial_prompt=_check_initial_prompt, accept_controls=_accept_controls,
        spoken_language=_spoken_language, public_error=_public_error, model_is_cached=_model_is_cached,
        catalog=MODEL_CATALOG, default_model=DEFAULT_MODEL, max_active_jobs=MAX_ACTIVE_JOBS,
        max_prompt_chars=MAX_INITIAL_PROMPT_CHARS))

    @api.get("/api/session")
    def session_status(request: Request):
        """Whether this browser holds the token. Open, because the web app asks before it shows anything."""
        return {"authorised": api_token.matches(request.cookies.get(api_token.COOKIE), token)
                or api_token.matches(_bearer(request), token)}

    @api.post("/api/session")
    def session_paste(body: dict, response: Response):
        """Paste the token once. The HttpOnly cookie that follows is what the page uses from then on."""
        candidate = body.get("token") if isinstance(body, dict) else None
        if not api_token.matches(candidate if isinstance(candidate, str) else None, token):
            raise HTTPException(401, "That is not the API token. Copy it from the launcher terminal or Settings.")
        response.set_cookie(api_token.COOKIE, token, httponly=True, samesite="strict", path="/")
        return {"authorised": True}

    @api.get("/api/session/token")
    def session_token():
        """The token itself, for Settings. The middleware only lets an authorised browser or client reach this."""
        return {"token": token}

    @api.get("/api/storage")
    def storage():
        """Where results are kept and how much space they use. The path is reported as a name, never absolute."""
        return {"data_dir": data_label, **api.state.store.stats(), "audio_files": len(api.state.store.audio_files()),
                "audio_bytes": api.state.audio.total_bytes(), "free_bytes": api.state.audio.free_bytes()}

    ui = os.environ.get("WHISPER_UI_DIR", str(REPO_ROOT / "frontend" / "dist"))
    if ui:
        register_web_ui(api, Path(ui))

    return api


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    # `uvicorn backend.app:app` looks this up, so the app is built when a server asks for it, never on import.
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
