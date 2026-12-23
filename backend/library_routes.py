"""Routes that file transcripts into folders and bring outside transcripts into History.

Registered on the app by create_app, so the handlers use its job store and lock through the app state.
"""
from __future__ import annotations

import uuid
import unicodedata
from pathlib import PurePath
from typing import Annotated, Any, Callable

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, StringConstraints, field_validator

from backend import exporters, folders, transcript_import
from backend.history_routes import MAX_BULK

FolderName = Annotated[str, StringConstraints(max_length=1000)]


def _checked(value: str) -> str:
    try:
        return folders.clean_folder(value)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


class MoveRequest(BaseModel):
    ids: list[Annotated[str, StringConstraints(max_length=64)]] = Field(min_length=1, max_length=MAX_BULK)
    folder: FolderName | None  # null or "" takes the transcripts out of their folder

    @field_validator("folder")
    @classmethod
    def tidy(cls, value):
        return folders.clean_folder(value) if value else None


class RenameRequest(BaseModel):
    folder: FolderName
    to: FolderName

    @field_validator("folder")
    @classmethod
    def composed(cls, value):
        return unicodedata.normalize("NFC", value)  # match the stored spelling, however it was typed


def register_library_routes(api: FastAPI, find_job: Callable[[str], Any], job_type: type) -> None:
    """Attach the folder and import routes to `api`. `find_job` must be called with the jobs lock held."""

    def direct_folders() -> list[tuple[str, int]]:
        return api.state.store.folder_counts()

    @api.get("/api/folders")
    def list_folders():
        return {"folders": folders.tree_counts(direct_folders())}

    @api.post("/api/jobs/folder")
    def move_jobs(request: MoveRequest):
        """File one or many transcripts. An unknown id is skipped and reported."""
        moved, skipped = [], []
        with api.state.jobs_lock:
            target = request.folder
            if target:
                target = folders.keep_spelling(target, [name for name, _ in direct_folders()])
            for job_id in dict.fromkeys(request.ids):
                job = find_job(job_id)
                if job is None:
                    skipped.append({"id": job_id, "reason": "not found"})
                    continue
                job.folder = target
                api.state.store.save_job(job)
                moved.append(job_id)
        return {"folder": target, "moved": moved, "skipped": skipped}

    @api.post("/api/folders/rename", responses={404: {"description": "No transcript is in that folder"}})
    def rename_folder(request: RenameRequest):
        """Rename a folder, with everything under it. Renaming onto an existing folder merges the two."""
        source, target = request.folder, _checked(request.to)
        with api.state.jobs_lock:
            names = [name for name, _ in direct_folders()]
            inside = [name for name in names if folders.within(name, source)]
            if not inside:
                raise HTTPException(404, "No transcript is in that folder")
            if folders.within(target, source) and target != source:
                raise HTTPException(422, "A folder cannot be moved inside itself")
            target = folders.keep_spelling(target, [name for name in names if name not in inside])
            renamed = {name: _checked(target + name[len(source):]) for name in inside}  # the depth limit still holds
            running = [(job, job.folder) for job in api.state.jobs.values() if job.folder in renamed]
            for job, old in running:  # what is saved next must carry the new name
                job.folder = renamed[old]
            try:
                moved = api.state.store.rename_folders(renamed)
            except Exception:
                for job, old in running:
                    job.folder = old
                raise
        return {"folder": target, "moved": moved}

    @api.post("/api/import", status_code=201, responses={
        413: {"description": "The file is too large"}, 422: {"description": "The file could not be read as a transcript"}})
    def import_transcript(file: UploadFile = File(...), folder: str | None = Form(None, max_length=1000)):
        """Add an SRT, VTT or text file to History as a finished transcript without audio."""
        data = file.file.read(transcript_import.MAX_IMPORT_BYTES + 1)
        if len(data) > transcript_import.MAX_IMPORT_BYTES:
            raise HTTPException(413, f"The file is larger than {transcript_import.MAX_IMPORT_BYTES // (1024 * 1024)} MB")
        name = exporters.clean_name(PurePath((file.filename or "").replace("\\", "/")).name)[-255:]
        try:
            rows, fmt, timed = transcript_import.parse(name, data)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        filed = _checked(folder) if folder else None
        info: dict[str, Any] = {"imported": fmt, "timed": timed}
        if timed:
            info["duration"] = max(row["end"] for row in rows)
        with api.state.jobs_lock:
            if filed:
                filed = folders.keep_spelling(filed, [known for known, _ in direct_folders()])
            job = job_type(id=str(uuid.uuid4()), status="completed", model="imported", runtime="import",
                           compute_type="none", beam_size=None, vad_filter=None, segments=rows, info=info,
                           filename=name, folder=filed)
            api.state.store.save_job(job)
        return job.as_dict()
