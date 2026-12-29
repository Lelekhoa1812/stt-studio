"""Job-scoped routes: speaker names, the meeting bot's speaking log, and AI modes for one transcript.

Registered on the app by create_app, so the handlers use its job store and lock through the app state.
"""
from __future__ import annotations

import time
from typing import Annotated, Any, Callable, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from backend import exporters, nim
from backend.transcript_digest import transcript_digest


class AiSegment(BaseModel):
    speaker: str | None = Field(default=None, max_length=200)
    text: str
    start: float | None = None  # seconds; lets grounded modes show a timestamp


class SpeakerNamesRequest(BaseModel):
    names: dict[Annotated[str, StringConstraints(min_length=1, max_length=200)],
                Annotated[str, StringConstraints(max_length=200)]] = Field(max_length=200)


class SpeakerEvent(BaseModel):
    t: float = Field(ge=0, le=86400)
    name: str = Field(min_length=1, max_length=100)
    active: bool = False


class SpeakerLogRequest(BaseModel):
    events: list[SpeakerEvent] = Field(max_length=100_000)


class AiRequest(BaseModel):
    mode: Literal["summary", "action_items", "summary_cited", "action_items_cited", "speaker_names"]
    # The transcript as the user sees it (edits and speaker names included). Omitted: the stored segments.
    segments: list[AiSegment] | None = Field(default=None, max_length=50_000)


class AiCancelRequest(BaseModel):
    mode: Literal["summary", "action_items", "summary_cited", "action_items_cited", "speaker_names"]


def register_job_routes(api: FastAPI, find_job: Callable[[str], Any]) -> None:
    """Attach the job-scoped routes to `api`. `find_job` must be called with the jobs lock held."""

    @api.put("/api/jobs/{job_id}/speaker-names", responses={404: {"description": "Job not found"}})
    def set_speaker_names(job_id: str, request: SpeakerNamesRequest):
        """Replace all the names given to speaker labels. Empty names are dropped."""
        return save_names(job_id, lambda _current: request.names)

    @api.patch("/api/jobs/{job_id}/speaker-names", responses={404: {"description": "Job not found"}})
    def change_speaker_names(job_id: str, request: SpeakerNamesRequest):
        """Change only the labels sent, so clients naming different speakers keep each other's work. "" removes a name."""
        return save_names(job_id, lambda current: {**current, **{exporters.clean_name(label): name for label, name in request.names.items()}})

    def save_names(job_id: str, change: Callable[[dict[str, str]], dict[str, str]]) -> dict[str, Any]:
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            clean = exporters.clean_name
            job.speaker_names = {clean(label): clean(name) for label, name in change(dict(job.speaker_names)).items()
                                 if clean(label) and clean(name)}
            api.state.store.save_job(job)
            return {"speaker_names": dict(job.speaker_names)}

    @api.post("/api/jobs/{job_id}/speaker-log", responses={404: {"description": "Job not found"}})
    def suggest_speaker_names(job_id: str, request: SpeakerLogRequest):
        """Names for the job's speaker labels from a meeting bot's speaking log (events: t seconds, name, active).

        Suggestions only: nothing is saved. A label gets a name only when one participant clearly dominates it.
        """
        from backend import meeting_bot
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            rows = [dict(row) for row in (job.segments or [])]
        events = [event.model_dump() for event in request.events]
        end = max((float(row.get("end") or 0) for row in rows), default=0.0)
        intervals = meeting_bot.events_to_intervals(events, end=end)
        return {"suggestions": meeting_bot.suggest_names(rows, intervals)}

    @api.post("/api/jobs/{job_id}/ai", responses={
        404: {"description": "Job not found"},
        409: {"description": "The job has not finished, or this mode is already running for it"},
        422: {"description": "Empty or too long a transcript for the mode"},
        502: {"description": "NVIDIA NIM refused, timed out or returned an unusable reply"},
        503: {"description": "No NVIDIA NIM key is configured"}})
    def run_ai_mode(job_id: str, request: AiRequest):
        """Summary or action items for a finished transcript. Only transcript text goes to NVIDIA NIM."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            status = job.status
            stored_rows = list(job.segments or [])
            names = dict(job.speaker_names)
        if status not in ("completed", "cancelled"):
            raise HTTPException(409, f"The job is {status}; AI modes are available once it completes or is cancelled")
        if request.segments is not None and any(len(segment.text) > nim.MAX_TRANSCRIPT_CHARS for segment in request.segments):
            # Checked here, not in the schema, so the refusal keeps the same reason text as the whole-transcript limit.
            raise HTTPException(422, f"A transcript segment is longer than {nim.MAX_TRANSCRIPT_CHARS:,} characters; "
                                     f"AI modes accept at most {nim.MAX_TRANSCRIPT_CHARS:,} characters per segment")
        rows = [segment.model_dump() for segment in request.segments] if request.segments is not None else stored_rows
        if request.segments is None and request.mode != "speaker_names":  # that mode names the labels themselves
            rows = exporters.with_speaker_names(rows, names)
        transcript = nim.transcript_text(rows)
        if not transcript:
            raise HTTPException(422, "The transcript is empty, so there is nothing to summarise")
        grounded = request.mode in nim.GROUNDED_MODES
        if not grounded and len(transcript) > nim.MAX_TRANSCRIPT_CHARS:
            raise HTTPException(422, f"The transcript is {len(transcript):,} characters; AI modes accept at most "
                                     f"{nim.MAX_TRANSCRIPT_CHARS:,} characters")
        if grounded and nim.window_count(rows) > nim.MAX_WINDOWS:
            raise HTTPException(422, "The transcript is too long for this mode; use Summary or Action items instead")
        provider = nim.selected_provider(api.state.store)
        keys = nim.configured_keys(provider)
        if not keys:
            raise HTTPException(503, provider.no_key_reason)
        flight = (job_id, request.mode)
        with api.state.jobs_lock:
            if flight in api.state.ai_in_flight:
                raise HTTPException(409, "This AI mode is already running for this job")
            api.state.ai_in_flight.add(flight)
            api.state.ai_cancelled.discard(flight)
        try:
            stopped = lambda: flight in api.state.ai_cancelled
            if grounded:
                found = nim.generate_grounded(request.mode, rows, keys, cancelled=stopped, provider=provider)
                model = found["model"]
                text = "\n".join(
                    "- " + (f"{item['label']} is {item['name']}" if request.mode == "speaker_names"
                            else item.get("statement") or item.get("task") or "")
                    for item in found["items"]) or "Nothing could be confirmed from the transcript."
            else:
                reply = nim.generate(request.mode, transcript, keys, cancelled=stopped, provider=provider)
                text, model = reply.text, reply.model
        except nim.NimCancelled:
            raise HTTPException(409, "This AI mode was cancelled") from None
        except nim.NimRequestError as exc:
            raise HTTPException(502, str(exc)) from None
        finally:
            with api.state.jobs_lock:
                api.state.ai_in_flight.discard(flight)
        with api.state.jobs_lock:
            cancelled = flight in api.state.ai_cancelled
            api.state.ai_cancelled.discard(flight)
        if cancelled:
            raise HTTPException(409, "This AI mode was cancelled")
        result = {"mode": request.mode, "text": text, "model": model, "created_at": time.time()}
        # Lets History flag this result when the transcript it was written from no longer matches.
        result["source_digest"] = transcript_digest(rows)
        if grounded:
            result.update(items=found["items"], dropped=found["dropped"], windows_failed=found["windows_failed"])
            if found.get("usage"):
                result["usage"] = found["usage"]
        elif reply.usage:
            result["usage"] = reply.usage
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            job.ai_results = [item for item in job.ai_results if item["mode"] != request.mode] + [result]
            api.state.store.save_job(job)
        return result

    @api.post("/api/jobs/{job_id}/ai/cancel", responses={
        404: {"description": "Job not found"},
        409: {"description": "This AI mode is not running"}})
    def cancel_ai_mode(job_id: str, request: AiCancelRequest):
        """Ask a running AI mode to stop. A result that arrives after cancel is discarded."""
        flight = (job_id, request.mode)
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            if flight not in api.state.ai_in_flight:
                raise HTTPException(409, "This AI mode is not running")
            api.state.ai_cancelled.add(flight)
        return {"id": job_id, "mode": request.mode, "cancelled": True}
