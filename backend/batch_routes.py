"""Batch routes: upload several files as one batch, read and cancel it, export it, and delete it.

create_app registers these routes with BatchDeps, which carries the request checks and the job runner
from app.py. This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile

from backend import exporters
from backend.downloads import download_response
from backend.request_checks import LIVE_CAPTION_BUSY, _use_batched, _use_mark_unsure, live_caption_running
from backend.uploads import delete_unkept

MAX_OFFSET = 2**53  # larger values do not fit a database integer


@dataclass(frozen=True)
class BatchDeps:
    """What the batch routes need from app.py: its job type, its checks, and its job runner."""
    job_type: type
    find_job: Callable[[str], Any]
    start_job: Callable[[Any, Path], None]
    cancel_queued: Callable[[Any], None]
    store_upload: Callable[[UploadFile], Awaitable[Path]]
    normalize_task: Callable[[str, str, str], str]
    require_audio: Callable[..., None]
    validate_model_settings: Callable[..., tuple[str, str]]
    normalize_language: Callable[[str | None], str | None]
    require_model_language: Callable[[str, str, str | None], None]
    check_initial_prompt: Callable[[str | None], None]
    require_diarization: Callable[[bool, str], None]
    accept_controls: Callable[..., Any]
    max_active_jobs: int
    default_model: str
    max_batch_files: int
    terminal_statuses: frozenset[str]


def register_batch_routes(api: FastAPI, deps: BatchDeps) -> None:
    def batch_view(batch: dict[str, Any], *, transcripts: bool = True) -> dict[str, Any]:
        """A stored batch with its files' current state. The caller must hold jobs_lock.

        Without transcripts the stored text is not read at all, which keeps lists and polling cheap.
        """
        if transcripts:
            found = [deps.find_job(job_id) for job_id in batch["job_ids"]]
        else:
            stored = api.state.store.batch_jobs(batch["id"])
            found = [api.state.jobs.get(job_id) or stored.get(job_id) for job_id in batch["job_ids"]]
        jobs = [job.as_dict() for job in found if job is not None]
        if not transcripts:
            for job in jobs:
                del job["segments"], job["ai_results"]
        counts = {status: 0 for status in ("queued", "running", "completed", "failed", "cancelled")}
        for job in jobs:
            counts[job["status"]] = counts.get(job["status"], 0) + 1
        return {"id": batch["id"], "created_at": batch["created_at"], "total": len(jobs), "counts": counts,
                "done": all(job["status"] in deps.terminal_statuses for job in jobs), "jobs": jobs}

    def batch_summary(batch_id: str, *, transcripts: bool = True) -> dict[str, Any]:
        with api.state.jobs_lock:
            batch = api.state.store.load_batch(batch_id)
            if batch is None:
                raise HTTPException(404, "Batch not found")
            return batch_view(batch, transcripts=transcripts)

    @api.post("/api/batches", status_code=202)
    async def create_batch(files: list[UploadFile] = File(...),
                           model: str = Form(deps.default_model), compute_type: str = Form("int8"),
                           runtime: str | None = Form(None), language: str | None = Form(None),
                           beam_size: int = Form(5), vad_filter: bool = Form(True),
                           initial_prompt: str | None = Form(None), diarize: bool = Form(False),
                         task: str = Form("transcribe"), keep_audio: bool = Form(False),
                           mark_unsure: bool = Form(False), batched: bool = Form(False)):
        if not files:
            raise HTTPException(422, "Choose at least one audio file")
        if len(files) > deps.max_batch_files:
            raise HTTPException(422, f"A batch may contain at most {deps.max_batch_files} files")
        runtimes = set(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        runtime, compute_type = deps.validate_model_settings(model, compute_type, beam_size, runtime,
                                                             available_runtimes=runtimes)
        language = deps.normalize_language(language)
        deps.require_model_language(model, runtime, language)
        task = deps.normalize_task(task, model, runtime)
        deps.check_initial_prompt(initial_prompt)
        deps.require_diarization(diarize, runtime)

        def refuse_if_no_room(new_jobs: int) -> None:
            """Queued behind other work, a batch needs room for all its files under the active-job cap. An idle engine
            takes any batch within the file limit: the cap bounds the queue, not the size of one batch."""
            if live_caption_running(api):
                raise HTTPException(429, LIVE_CAPTION_BUSY)
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
            if active and active + new_jobs > deps.max_active_jobs:
                raise HTTPException(429, f"At most {deps.max_active_jobs} transcription job(s) may be active")

        with api.state.jobs_lock:
            refuse_if_no_room(len(files))
        stored: list[tuple[str, Path]] = []
        try:
            for upload in files:
                stored.append((Path(upload.filename or "audio").name[:255], await deps.store_upload(upload)))
        except Exception:
            for _, stored_path in stored:
                stored_path.unlink(missing_ok=True)
            raise
        await asyncio.to_thread(deps.require_audio, [stored_path for _, stored_path in stored],
                                [name for name, _ in stored] if len(stored) > 1 else None)
        batch_id = str(uuid.uuid4())
        accepted = deps.accept_controls(model, runtime, beam_size, vad_filter, initial_prompt, language)
        jobs = [deps.job_type(id=str(uuid.uuid4()), model=model, runtime=runtime, compute_type=compute_type,
                              language=accepted.language, beam_size=accepted.beam_size, vad_filter=accepted.vad_filter,
                              initial_prompt=accepted.initial_prompt, ignored_controls=accepted.ignored,
                              filename=name, batch_id=batch_id, diarize=diarize, task=task, keep_audio=keep_audio) for name, _ in stored]
        for job in jobs:
            _use_mark_unsure(job, mark_unsure)
            _use_batched(job, batched)
            if job.control.batched:
                job.info = {"batched": True}  # read back if the job is run after a restart
        try:
            with api.state.jobs_lock:
                refuse_if_no_room(len(jobs))
                api.state.store.create_batch(batch_id, time.time(), jobs)
                for job in jobs:
                    api.state.jobs[job.id] = job
        except BaseException:
            for _, stored_path in stored:
                stored_path.unlink(missing_ok=True)
            raise
        # One worker runs the batch in submission order; each file keeps its own job status.
        for job, (_, stored_path) in zip(jobs, stored):
            await asyncio.to_thread(deps.start_job, job, stored_path)  # keeping the recording can copy a large file
        return batch_summary(batch_id)

    @api.get("/api/batches")
    def list_batches(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0, le=MAX_OFFSET)):
        """Stored batches, newest first, each with its files' metadata but no segments. Read GET /api/batches/{id} for transcripts."""
        with api.state.jobs_lock:
            stored, total = api.state.store.list_batches(limit, offset)
            summaries = [batch_view(batch, transcripts=False) for batch in stored]
        return {"batches": summaries, "total": total, "limit": limit, "offset": offset}

    @api.get("/api/batches/{batch_id}")
    def get_batch(batch_id: str, segments: bool = Query(True)):
        """Counts and per-file state. Poll with ?segments=false, then read the transcripts once."""
        return batch_summary(batch_id, transcripts=segments)

    @api.post("/api/batches/{batch_id}/cancel")
    def cancel_batch(batch_id: str):
        with api.state.jobs_lock:
            batch = api.state.store.load_batch(batch_id)
            if batch is None:
                raise HTTPException(404, "Batch not found")
            for job_id in batch["job_ids"]:
                job = deps.find_job(job_id)
                if job is None:
                    continue
                if job.status == "queued":
                    deps.cancel_queued(job)
                elif job.status == "running" and not job.cancel_requested:
                    job.cancel_requested = True
                    job.control.cancel()
        return batch_summary(batch_id)

    @api.delete("/api/batches/{batch_id}")
    def delete_batch(batch_id: str):
        """Remove a finished batch and all of its jobs."""
        with api.state.jobs_lock:
            batch = api.state.store.load_batch(batch_id)
            if batch is None:
                raise HTTPException(404, "Batch not found")
            found = [deps.find_job(job_id) for job_id in batch["job_ids"]]
            if any(job is not None and job.status not in deps.terminal_statuses for job in found):
                raise HTTPException(409, "A file in this batch is queued or running; cancel the batch and wait before deleting it")
            kept = api.state.store.delete_batch(batch_id)
            for job_id in batch["job_ids"]:
                api.state.jobs.pop(job_id, None)
        api.state.audio.delete(*kept)
        delete_unkept(*batch["job_ids"])
        api.state.store.reclaim()
        return {"id": batch_id, "deleted": True, "jobs_deleted": len(batch["job_ids"])}

    @api.get("/api/batches/{batch_id}/export")
    def export_batch(batch_id: str, format: str = Query("json")):
        fmt = format.lower()
        if fmt not in exporters.BATCH_EXPORT_FORMATS:
            raise HTTPException(422, f"format must be one of: {', '.join(exporters.BATCH_EXPORT_FORMATS)}")
        summary = batch_summary(batch_id)
        if not summary["done"]:
            raise HTTPException(409, "The batch is still running; export once every file has finished")
        body = exporters.render_batch(summary["jobs"], fmt, batch_id=batch_id,
                                      exported_at=datetime.now(timezone.utc).isoformat())
        return download_response(body, exporters.MEDIA_TYPES[fmt], f"batch-results-{batch_id[:8]}", fmt)
