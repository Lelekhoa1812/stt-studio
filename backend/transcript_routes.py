"""Routes that change or present one saved transcript: edits, restoring the original, kept audio, and rendering.

Registered on the app by create_app, so the handlers use its job store and lock through the app state.
"""
from __future__ import annotations

import time
from typing import Annotated, Any, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from backend import exporters
from backend.downloads import download_response

MAX_SEGMENTS = 50_000
MAX_SECONDS = 10_000_000  # about 115 days, past any recording; far larger times cannot be written as a clock
EDITABLE_STATUSES = ("completed", "cancelled")


class Segment(BaseModel):
    """One transcript row. The scores come from the engine and are kept when a client sends them back."""
    start: float = Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)
    end: float = Field(ge=0, le=MAX_SECONDS, allow_inf_nan=False)
    text: str  # no limit of its own: an untimed model returns a whole recording as one segment, and the body size is capped
    speaker: str | None = Field(default=None, max_length=200)
    overlap: bool | None = None
    avg_logprob: float | None = Field(default=None, allow_inf_nan=False)
    no_speech_prob: float | None = Field(default=None, allow_inf_nan=False)
    unsure: list[Annotated[str, StringConstraints(max_length=200)]] | None = Field(default=None, max_length=500)

    @field_validator("speaker")
    @classmethod
    def without_control_characters(cls, value):
        return value if value is None else exporters.clean_name(value)

    @model_validator(mode="after")
    def ends_after_it_starts(self):
        if self.end < self.start:
            raise ValueError("end must not be before start")
        return self


class SegmentsRequest(BaseModel):
    segments: list[Segment] = Field(max_length=MAX_SEGMENTS)
    # The edited_at the client last read. When it differs from the stored one, another window saved first.
    base_edited_at: float | None = None


class RenderRequest(BaseModel):
    format: str = "txt"
    title: Annotated[str, StringConstraints(max_length=255)] = "transcript"
    segments: list[Segment] = Field(max_length=MAX_SEGMENTS)
    cancelled: bool = False  # the transcript came from a cancelled job; md and docx then say so


def _known_format(value: str) -> str:
    fmt = value.lower()
    if fmt not in exporters.EXPORT_FORMATS:
        raise HTTPException(422, f"format must be one of: {', '.join(exporters.EXPORT_FORMATS)}")
    return fmt


def register_transcript_routes(api: FastAPI, find_job: Callable[[str], Any]) -> None:
    """Attach the transcript routes to `api`. `find_job` must be called with the jobs lock held."""

    def finished_job(job_id: str) -> Any:
        job = find_job(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        if job.status not in EDITABLE_STATUSES:
            raise HTTPException(409, f"The job is {job.status}; its transcript can be edited once it completes or is cancelled")
        return job

    @api.put("/api/jobs/{job_id}/segments", responses={
        404: {"description": "Job not found"},
        409: {"description": "The job has not finished, or a newer edit is already saved"}})
    def save_segments(job_id: str, request: SegmentsRequest):
        """Save an edited transcript. The engine's own version is kept from the first save, for restoring."""
        rows = [segment.model_dump(exclude_none=True) for segment in request.segments]
        with api.state.jobs_lock:
            job = finished_job(job_id)
            if "base_edited_at" in request.model_fields_set and request.base_edited_at != job.edited_at:
                raise HTTPException(409, "This transcript was edited somewhere else since you opened it")
            if job.original_segments is None:
                job.original_segments = list(job.segments or [])
            job.segments, job.edited_at = rows, time.time()
            api.state.store.save_job(job)
            return job.as_dict()

    @api.post("/api/jobs/{job_id}/restore", responses={
        404: {"description": "Job not found"}, 409: {"description": "The job has no saved edits"}})
    def restore_segments(job_id: str):
        """Discard the saved edits. Speaker names and AI results stay."""
        with api.state.jobs_lock:
            job = finished_job(job_id)
            if job.original_segments is None:
                raise HTTPException(409, "This transcript has no saved edits to undo")
            job.segments, job.original_segments, job.edited_at = job.original_segments, None, None
            api.state.store.save_job(job)
            return job.as_dict()

    @api.get("/api/jobs/{job_id}/audio", response_class=FileResponse, responses={
        404: {"description": "Job not found, or its recording was not kept"}})
    def read_audio(job_id: str):
        """The kept recording. Supports Range requests, so a player can seek."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            name = job.audio_file if job is not None else None
        path = api.state.audio.locate(name) if name else None
        if path is None:
            raise HTTPException(404, "No recording is kept for this job")
        return FileResponse(path, media_type=api.state.audio.media_type(path), headers={
            "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "no-store"})

    @api.delete("/api/jobs/{job_id}/audio", responses={
        409: {"description": "The job is still running"},
        404: {"description": "Job not found, or its recording was not kept"}})
    def delete_audio(job_id: str):
        """Delete the kept recording. The transcript stays."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None or not job.audio_file:
                raise HTTPException(404, "No recording is kept for this job")
            if job_id in api.state.jobs:
                raise HTTPException(409, "This job is still using the recording; cancel it or wait for it to finish")
            name, job.audio_file = job.audio_file, None
            api.state.store.save_job(job)
        api.state.audio.delete(name)
        return {"id": job_id, "audio_deleted": True}

    @api.post("/api/render")
    def render_transcript(request: RenderRequest):
        """Render the segments in the request, so an unsaved edit can be exported. Nothing is stored."""
        fmt = _known_format(request.format)
        rows = [segment.model_dump(exclude_none=True) for segment in request.segments]
        try:
            body = exporters.render(rows, fmt, title=request.title, cancelled=request.cancelled)
        except ValueError as exc:  # subtitles of a transcript without times
            raise HTTPException(422, str(exc)) from None
        return download_response(body, exporters.MEDIA_TYPES[fmt], request.title, fmt)
