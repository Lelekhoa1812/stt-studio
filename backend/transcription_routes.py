"""Job lifecycle routes: start a transcription from one upload, read and cancel a job, list, delete and export it.

create_app registers these routes with TranscriptionDeps, which carries the request checks and the job
runner from app.py. This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unicodedata
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile

from backend import exporters
from backend.downloads import download_response
from backend.request_checks import LIVE_CAPTION_BUSY, _use_batched, _use_mark_unsure, live_caption_running
from backend.uploads import delete_unkept

MAX_OFFSET = 2**53  # larger values do not fit a database integer


@dataclass(frozen=True)
class TranscriptionDeps:
    """What the job lifecycle routes need from app.py: its job type, its checks, and its job runner."""
    job_type: type
    find_job: Callable[[str], Any]
    start_job: Callable[[Any, Path], None]
    cancel_queued: Callable[[Any], None]
    ensure_job_slot: Callable[[], None]
    store_upload: Callable[[UploadFile], Awaitable[Path]]
    normalize_task: Callable[[str, str, str], str]
    require_audio: Callable[[list[Path]], None]
    validate_model_settings: Callable[..., tuple[str, str]]
    normalize_language: Callable[[str | None], str | None]
    require_model_language: Callable[[str, str, str | None], None]
    check_initial_prompt: Callable[[str | None], None]
    require_diarization: Callable[[bool, str], None]
    accept_controls: Callable[..., Any]
    default_model: str
    max_active_jobs: int
    terminal_statuses: frozenset[str]


def register_transcription_routes(api: FastAPI, deps: TranscriptionDeps) -> None:
    @api.post("/api/jobs", status_code=202)
    async def create_job(file: UploadFile = File(...),
                         model: str = Form(deps.default_model), compute_type: str = Form("int8"),
                         runtime: str | None = Form(None),
                         language: str | None = Form(None), beam_size: int = Form(5),
                         vad_filter: bool = Form(True), initial_prompt: str | None = Form(None),
                         diarize: bool = Form(False),
                         task: str = Form("transcribe"), keep_audio: bool = Form(False),
                         mark_unsure: bool = Form(False), batched: bool = Form(False)):
        options = check_options(model=model, compute_type=compute_type, runtime=runtime, language=language,
                                beam_size=beam_size, vad_filter=vad_filter, initial_prompt=initial_prompt,
                                diarize=diarize, task=task)
        deps.ensure_job_slot()  # refuse before the upload is written to disk
        path = await deps.store_upload(file)
        await asyncio.to_thread(deps.require_audio, [path])
        return await enqueue(options, path, filename=Path(file.filename or "audio").name[:255], keep_audio=keep_audio,
                             mark_unsure=mark_unsure, batched=batched)

    def check_options(*, model, compute_type, runtime, language, beam_size, vad_filter, initial_prompt, diarize, task):
        """Refuse settings the model or runtime cannot take; return the job fields they stand for."""
        runtimes = set(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        runtime, compute_type = deps.validate_model_settings(model, compute_type, beam_size, runtime,
                                                             available_runtimes=runtimes)
        language = deps.normalize_language(language)
        deps.require_model_language(model, runtime, language)
        task = deps.normalize_task(task, model, runtime)
        deps.check_initial_prompt(initial_prompt)
        deps.require_diarization(diarize, runtime)
        accepted = deps.accept_controls(model, runtime, beam_size, vad_filter, initial_prompt, language)
        return dict(model=model, runtime=runtime, compute_type=compute_type, language=accepted.language,
                    beam_size=accepted.beam_size, vad_filter=accepted.vad_filter, initial_prompt=accepted.initial_prompt,
                    ignored_controls=accepted.ignored, diarize=diarize, task=task)

    async def enqueue(options, path: Path, *, filename: str | None, keep_audio: bool, mark_unsure: bool,
                      batched: bool = False, tags: list[str] | None = None, folder: str | None = None):
        job = deps.job_type(id=str(uuid.uuid4()), **options, filename=filename, keep_audio=keep_audio, tags=tags or [], folder=folder)
        _use_mark_unsure(job, mark_unsure)
        _use_batched(job, batched)
        if job.control.batched:
            job.info = {"batched": True}  # read back if the job is run after a restart
        try:
            with api.state.jobs_lock:
                if live_caption_running(api):
                    raise HTTPException(429, LIVE_CAPTION_BUSY)
                active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
                if active >= deps.max_active_jobs:
                    raise HTTPException(429, f"At most {deps.max_active_jobs} transcription job(s) may be active")
                api.state.store.save_job(job)
                api.state.jobs[job.id] = job
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        await asyncio.to_thread(deps.start_job, job, path)  # keeping the recording can copy a large file
        return {"id": job.id, "status": "queued", "ignored_controls": list(job.ignored_controls)}

    @api.post("/api/jobs/{job_id}/rerun", status_code=202, responses={
        404: {"description": "Job not found, or its recording was not kept"}})
    async def rerun_job(job_id: str,
                        model: str | None = Form(None), compute_type: str | None = Form(None),
                        runtime: str | None = Form(None),
                        language: str | None = Form(None), beam_size: int | None = Form(None),
                        vad_filter: bool | None = Form(None), initial_prompt: str | None = Form(None),
                        diarize: bool | None = Form(None), task: str | None = Form(None),
                        mark_unsure: bool | None = Form(None), batched: bool | None = Form(None)):
        """Transcribe a kept recording again as a new job. The old transcript stays, and both share the recording.

        A setting that is not sent is the one the first transcription used; language=auto asks for detection.
        """
        with api.state.jobs_lock:
            source = deps.find_job(job_id)
            if source is None or not source.audio_file:
                raise HTTPException(404, "No recording is kept for this job")
            name, filename, tags = source.audio_file, source.filename, list(source.tags)
            folder = source.folder
            if model is None or model == source.model:  # another model brings its own runtime and precision
                model, runtime = source.model, runtime or source.runtime
                compute_type = compute_type or source.compute_type
            compute_type = compute_type or "int8"
            language = source.language if language is None else language
            beam_size = beam_size if beam_size is not None else source.beam_size or 5
            vad_filter = vad_filter if vad_filter is not None else source.vad_filter is not False
            diarize = source.diarize if diarize is None else diarize
            task = task or source.task
            initial_prompt = source.initial_prompt if initial_prompt is None else initial_prompt
            mark_unsure = source.mark_unsure if mark_unsure is None else mark_unsure
            batched = bool((source.info or {}).get("batched")) if batched is None else batched
        options = check_options(model=model, compute_type=compute_type, runtime=runtime, language=language,
                                beam_size=beam_size, vad_filter=vad_filter, initial_prompt=initial_prompt,
                                diarize=diarize, task=task)
        deps.ensure_job_slot()
        path = await asyncio.to_thread(share_recording, name)
        return await enqueue(options, path, filename=filename, keep_audio=True, mark_unsure=mark_unsure, batched=batched,
                             tags=tags, folder=folder)

    def share_recording(name: str) -> Path:
        """A temporary name for a kept recording, which the new job then owns like an upload."""
        source = api.state.audio.locate(name)
        if source is None:
            raise HTTPException(404, "No recording is kept for this job")
        handle, temporary = tempfile.mkstemp(prefix=f"whisper-upload-{os.getpid()}-", suffix=source.suffix)
        os.close(handle)
        try:
            api.state.audio.share(source, Path(temporary))
        except OSError:
            Path(temporary).unlink(missing_ok=True)
            raise HTTPException(503, "The recording could not be read; check disk space") from None
        return Path(temporary)

    @api.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        with api.state.jobs_lock:
            job = deps.find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            if job.status == "queued":
                deps.cancel_queued(job)
            elif job.status == "running":
                if not job.cancel_requested:
                    job.cancel_requested = True
                    job.control.cancel()
            else:
                raise HTTPException(409, f"The job has already finished; its status is {job.status}")
            return job.as_dict()

    @api.get("/api/jobs")
    def list_jobs(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=MAX_OFFSET),
                  q: str = Query("", max_length=200), tag: str = Query("", max_length=40),
                  folder: str = Query("", max_length=304)):
        """Stored jobs, newest first, without segments. Read GET /api/jobs/{id} for a transcript.

        `folder` keeps the jobs filed in that folder or in one under it.
        `q` keeps jobs whose file name, speaker names or text contain it, ignoring case and accents. Each then has
        `match`: the first segment that contains it, or null when only the file name or a speaker name does.
        """
        with api.state.jobs_lock:
            stored, total = api.state.store.list_jobs(limit, offset, q, tag, unicodedata.normalize("NFC", folder))
            items = [api.state.jobs.get(job.id, job) for job in stored]
            summaries = []
            for job in items:
                summary = job.as_dict()
                del summary["segments"], summary["ai_results"]
                if q.strip():
                    summary["match"] = api.state.store.find_in_transcript(job.id, q)
                summaries.append(summary)
        return {"jobs": summaries, "total": total, "limit": limit, "offset": offset}

    @api.get("/api/jobs/{job_id}")
    async def get_job(job_id: str, wait: float = Query(0, ge=0, le=60)):
        """Return the job. With ?wait=N, hold the request until the job finishes or N seconds pass."""

        def read() -> dict:
            with api.state.jobs_lock:
                job = deps.find_job(job_id)
                if job is None:
                    raise HTTPException(404, "Job not found")
                snapshot = job.as_dict()
                snapshot["ai_running"] = sorted(mode for flight_id, mode in api.state.ai_in_flight if flight_id == job_id)
            return snapshot

        # The wait happens on the event loop. Sleeping in a worker thread let enough waiters stall every other request.
        deadline = time.monotonic() + wait
        while True:
            snapshot = await asyncio.to_thread(read)
            remaining = deadline - time.monotonic()
            if snapshot["status"] in deps.terminal_statuses or remaining <= 0:
                return snapshot
            await asyncio.sleep(min(0.25, remaining))

    @api.delete("/api/jobs/{job_id}")
    def delete_job(job_id: str):
        """Remove a finished job and its transcript. A batch keeps its record without this file."""
        with api.state.jobs_lock:
            job = deps.find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            if job.status not in deps.terminal_statuses:
                raise HTTPException(409, f"The job is {job.status}; cancel it and wait for it to finish before deleting it")
            kept = api.state.store.delete_job(job_id)
            api.state.jobs.pop(job_id, None)
        api.state.audio.delete(kept)
        delete_unkept(job_id)
        api.state.store.reclaim()
        return {"id": job_id, "deleted": True}

    @api.get("/api/jobs/{job_id}/export")
    def export_job(job_id: str, format: str = Query("txt"), speaker_names: bool = Query(True)):
        fmt = format.lower()
        if fmt not in exporters.EXPORT_FORMATS:
            raise HTTPException(422, f"format must be one of: {', '.join(exporters.EXPORT_FORMATS)}")
        with api.state.jobs_lock:
            job = deps.find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            status, segments, filename = job.status, list(job.segments or []), job.filename
            names = dict(job.speaker_names) if speaker_names else {}
            damaged = exporters.audio_note(job.info)
            approximate = any(item.get("code") == "approximate_times"
                              for item in ((job.info or {}).get("warnings") or []) if isinstance(item, dict))
        if status == "failed":
            raise HTTPException(409, "The job failed, so there is no transcript to export")
        if status not in ("completed", "cancelled"):
            raise HTTPException(409, f"The job is {status}; export is available once it completes or is cancelled")
        stem = Path(filename or "transcript").stem
        try:
            body = exporters.render(exporters.with_speaker_names(segments, names), fmt, title=stem,
                                    cancelled=status == "cancelled", approximate_times=approximate, damaged=damaged)
        except ValueError as exc:  # subtitles of a transcript without times
            raise HTTPException(422, str(exc)) from None
        return download_response(body, exporters.MEDIA_TYPES[fmt], stem, fmt)
