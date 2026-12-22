"""Job lifecycle routes: start a transcription from one upload, read and cancel a job, list, delete and export it.

create_app registers these routes with TranscriptionDeps, which carries the request checks and the job
runner from app.py. This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile

from backend import exporters
from backend.downloads import download_response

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
                         task: str = Form("transcribe"), keep_audio: bool = Form(False)):
        runtimes = set(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        runtime, compute_type = deps.validate_model_settings(model, compute_type, beam_size, runtime,
                                                             available_runtimes=runtimes)
        language = deps.normalize_language(language)
        deps.require_model_language(model, runtime, language)
        task = deps.normalize_task(task, model, runtime)
        deps.check_initial_prompt(initial_prompt)
        deps.require_diarization(diarize, runtime)
        deps.ensure_job_slot()  # refuse before the upload is written to disk
        path = await deps.store_upload(file)
        await asyncio.to_thread(deps.require_audio, [path])
        accepted = deps.accept_controls(model, runtime, beam_size, vad_filter, initial_prompt)
        job = deps.job_type(id=str(uuid.uuid4()), model=model, runtime=runtime, compute_type=compute_type,
                            language=language, beam_size=accepted.beam_size, vad_filter=accepted.vad_filter,
                            initial_prompt=accepted.initial_prompt, ignored_controls=accepted.ignored,
                            filename=Path(file.filename or "audio").name[:255], diarize=diarize, task=task, keep_audio=keep_audio)
        try:
            with api.state.jobs_lock:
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
                  q: str = Query("", max_length=200)):
        """Stored jobs, newest first, without segments. Read GET /api/jobs/{id} for a transcript.

        `q` keeps jobs whose file name, speaker names or text contain it, ignoring case and accents. Each then has
        `match`: the first segment that contains it, or null when only the file name or a speaker name does.
        """
        with api.state.jobs_lock:
            stored, total = api.state.store.list_jobs(limit, offset, q)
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
    def get_job(job_id: str, wait: float = Query(0, ge=0, le=60)):
        """Return the job. With ?wait=N, hold the request until the job finishes or N seconds pass."""
        deadline = time.monotonic() + wait
        while True:
            with api.state.jobs_lock:
                job = deps.find_job(job_id)
                if job is None:
                    raise HTTPException(404, "Job not found")
                snapshot = job.as_dict()
            remaining = deadline - time.monotonic()
            if snapshot["status"] in deps.terminal_statuses or remaining <= 0:
                return snapshot
            time.sleep(min(0.25, remaining))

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
        if status == "failed":
            raise HTTPException(409, "The job failed, so there is no transcript to export")
        if status not in ("completed", "cancelled"):
            raise HTTPException(409, f"The job is {status}; export is available once it completes or is cancelled")
        stem = Path(filename or "transcript").stem
        body = exporters.render(exporters.with_speaker_names(segments, names), fmt, title=stem,
                                cancelled=status == "cancelled")
        return download_response(body, exporters.MEDIA_TYPES[fmt], stem, fmt)
