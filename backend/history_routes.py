"""Routes that look after History as a whole: labels, bulk delete, how long recordings are kept, backup and restore.

Registered on the app by create_app, so the handlers use its job store, audio store and lock through the app state.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Annotated, Any, Callable, Literal

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator
from starlette.background import BackgroundTask

from backend import exporters, folders, vocabulary
from backend.audio_store import MEDIA_TYPES, STORED_NAME
from backend.uploads import delete_unkept

logger = logging.getLogger(__name__)

MAX_TAGS, MAX_TAG_LENGTH, MAX_BULK = 20, 40, 500
RETENTION_KEY = "audio_retention_days"
MAX_RETENTION_DAYS = 3650
BACKUP_FORMAT, BACKUP_VERSION = "stt-studio-backup", 1
MANIFEST = "history.json"
MAX_RESTORE_BYTES = 8 * 1024 ** 3  # a backup with recordings; also the most it may unpack to
MAX_MANIFEST_BYTES = 256 * 1024 ** 2
# Every stored field of a job except the two that only mean something while it runs.
BACKUP_FIELDS = ("id", "status", "created_at", "model", "runtime", "compute_type", "language", "beam_size", "vad_filter",
                 "segments", "info", "error", "progress", "cancel_requested", "filename", "batch_id", "diarize",
                 "ai_results", "ignored_controls", "speaker_names", "task", "original_segments", "edited_at",
                 "audio_file", "tags", "initial_prompt", "mark_unsure", "folder")


def clean_tags(values: list[str]) -> list[str]:
    """Trimmed labels without repeats, ignoring case; the first spelling wins."""
    seen: dict[str, str] = {}
    for value in values:
        spaced = " ".join(value.split())
        # One form for accented letters, so two tags that look the same are the same; no control characters.
        tag = unicodedata.normalize("NFC", "".join(ch for ch in spaced if unicodedata.category(ch) not in ("Cc", "Cs")))
        if tag:
            seen.setdefault(tag.casefold(), tag)
    tags = list(seen.values())
    if len(tags) > MAX_TAGS or any(len(tag) > MAX_TAG_LENGTH for tag in tags):
        raise ValueError(f"Use at most {MAX_TAGS} tags of up to {MAX_TAG_LENGTH} characters each")
    return tags


class TagsRequest(BaseModel):
    tags: list[str] = Field(max_length=100)

    @field_validator("tags")
    @classmethod
    def tidy(cls, values: list[str]) -> list[str]:
        return clean_tags(values)


class DeleteRequest(BaseModel):
    ids: list[Annotated[str, StringConstraints(max_length=64)]] = Field(min_length=1, max_length=MAX_BULK)


class SettingsRequest(BaseModel):
    # Strict: this setting deletes recordings, so true, "7" or 2.0 must not be read as a number of days.
    audio_retention_days: Annotated[int, Field(strict=True, ge=1, le=MAX_RETENTION_DAYS)] | None


Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Short = Annotated[str, StringConstraints(max_length=200)]


class StoredJob(BaseModel):
    """One job as a backup holds it. A backup is a file a person can edit, so every field is checked."""
    id: Identifier
    status: Literal["completed", "failed", "cancelled"]
    created_at: float = Field(ge=0, allow_inf_nan=False)
    model: Short
    runtime: Short
    compute_type: Short
    language: Short | None = None
    beam_size: int | None = Field(default=None, ge=1, le=20)
    vad_filter: bool | None = None
    segments: list[dict[str, Any]] = Field(default_factory=list, max_length=50_000)
    info: dict[str, Any] | None = None
    error: str | None = None
    progress: float | None = Field(default=None, allow_inf_nan=False)
    cancel_requested: bool = False
    filename: Annotated[str, StringConstraints(max_length=255)] | None = None
    batch_id: Identifier | None = None
    diarize: bool = False
    ai_results: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    ignored_controls: list[Short] = Field(default_factory=list, max_length=20)
    speaker_names: dict[Short, Short] = Field(default_factory=dict)
    task: Literal["transcribe", "translate"] = "transcribe"
    original_segments: list[dict[str, Any]] | None = Field(default=None, max_length=50_000)
    edited_at: float | None = Field(default=None, allow_inf_nan=False)
    audio_file: Short | None = None
    tags: list[str] = Field(default_factory=list, max_length=100)
    initial_prompt: Annotated[str, StringConstraints(max_length=4000)] | None = None
    mark_unsure: bool = False
    folder: Annotated[str, StringConstraints(max_length=1000)] | None = None

    @field_validator("folder")
    @classmethod
    def valid_folder(cls, value):
        return folders.clean_folder(value) if value else None

    @field_validator("segments", "original_segments")
    @classmethod
    def rows_have_times_and_text(cls, rows):
        for row in rows or []:
            times = (row.get("start"), row.get("end"))
            unsure = row.get("unsure", [])
            if not isinstance(row.get("text"), str) or not isinstance(row.get("speaker") or "", str) \
                    or not (isinstance(unsure, list) and all(isinstance(word, str) for word in unsure)) \
                    or not all(isinstance(t, (int, float)) and math.isfinite(t) for t in times):
                raise ValueError("every segment needs a start, an end and text")
            if row.get("speaker"):
                row["speaker"] = exporters.clean_name(row["speaker"])
        return rows

    @field_validator("speaker_names")
    @classmethod
    def names_without_control_characters(cls, names):
        return {label: exporters.clean_name(name) for label, name in names.items() if exporters.clean_name(name)}

    @field_validator("tags")
    @classmethod
    def tidy(cls, values: list[str]) -> list[str]:
        return clean_tags(values)


class StoredBatch(BaseModel):
    id: Identifier
    created_at: float = Field(ge=0, allow_inf_nan=False)
    job_ids: list[Identifier] = Field(max_length=1000)


def apply_retention(api: FastAPI, find_job: Callable[[str], Any]) -> int:
    """Delete kept recordings older than the chosen number of days. Transcripts stay. Returns how many went."""
    days = api.state.store.get_setting(RETENTION_KEY)
    if not days:
        return 0
    deleted = 0
    for job_id in api.state.store.audio_older_than(time.time() - days * 86400):
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None or not job.audio_file or job_id in api.state.jobs:
                continue
            name, job.audio_file = job.audio_file, None
            api.state.store.save_job(job)
        api.state.audio.delete(name)
        deleted += 1
    return deleted


def register_history_routes(api: FastAPI, find_job: Callable[[str], Any],
                            store_upload: Callable[..., Any], job_type: type) -> None:
    """Attach the History routes to `api`. `find_job` must be called with the jobs lock held."""

    @api.get("/api/tags")
    def list_tags():
        return {"tags": api.state.store.tag_counts()}

    @api.put("/api/jobs/{job_id}/tags", responses={404: {"description": "Job not found"}})
    def set_tags(job_id: str, request: TagsRequest):
        """Replace a job's labels."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            # A tag keeps the spelling it already has elsewhere, so "work" and "Work" cannot become two tags.
            spelling = {row["tag"].casefold(): row["tag"] for row in api.state.store.tag_counts()
                        if not (row["count"] == 1 and row["tag"] in job.tags)}
            job.tags = [spelling.get(tag.casefold(), tag) for tag in request.tags]
            api.state.store.save_job(job)
            return {"id": job_id, "tags": job.tags}

    @api.post("/api/jobs/delete")
    def delete_jobs(request: DeleteRequest):
        """Delete several finished jobs. One that is missing or still running is skipped and reported."""
        deleted, skipped, recordings = [], [], []
        for job_id in dict.fromkeys(request.ids):
            with api.state.jobs_lock:
                job = find_job(job_id)
                if job is None or job_id in api.state.jobs and job.status in ("queued", "running"):
                    skipped.append({"id": job_id, "reason": "not found" if job is None else "still running"})
                    continue
                recordings.append(api.state.store.delete_job(job_id))
                api.state.jobs.pop(job_id, None)
                deleted.append(job_id)
        api.state.audio.delete(*recordings)
        delete_unkept(*deleted)
        api.state.store.reclaim()
        return {"deleted": deleted, "skipped": skipped}

    @api.get("/api/settings")
    def read_settings(preview_days: int | None = Query(None, ge=1, le=MAX_RETENTION_DAYS)):
        """The stored settings. With ?preview_days=N, also how many recordings that limit would delete now."""
        result: dict[str, Any] = {RETENTION_KEY: api.state.store.get_setting(RETENTION_KEY)}
        if preview_days:
            result["would_delete"] = len(api.state.store.audio_older_than(time.time() - preview_days * 86400))
        return result

    @api.put("/api/settings")
    def write_settings(request: SettingsRequest):
        """Choose how long kept recordings last (null keeps them). Older ones are deleted at once, then hourly."""
        api.state.store.set_setting(RETENTION_KEY, request.audio_retention_days)
        return {RETENTION_KEY: request.audio_retention_days, "deleted_audio": apply_retention(api, find_job)}

    def temporary(suffix: str) -> Path:
        handle, name = tempfile.mkstemp(prefix=f"whisper-upload-{os.getpid()}-", suffix=suffix)
        os.close(handle)
        return Path(name)

    def write_backup(target: Path, include_audio: bool) -> None:
        recordings: list[str] = []
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            with archive.open(MANIFEST, "w", force_zip64=True) as manifest:
                head = {"format": BACKUP_FORMAT, "version": BACKUP_VERSION, "exported_at": time.time()}
                manifest.write(json.dumps(head)[:-1].encode() + b', "jobs": [')
                first = True
                for job_id in api.state.store.all_ids():
                    with api.state.jobs_lock:
                        job = find_job(job_id)
                        if job is None or job.status not in ("completed", "failed", "cancelled"):
                            continue
                        row = {key: getattr(job, key) for key in BACKUP_FIELDS}
                        text = json.dumps(row if include_audio else {**row, "audio_file": None})
                    if include_audio and row["audio_file"]:
                        recordings.append(row["audio_file"])
                    manifest.write((("" if first else ",") + text).encode())
                    first = False
                manifest.write(b'], "batches": ' + json.dumps(api.state.store.all_batches()).encode())
                manifest.write(b', "vocabulary": ' + json.dumps(vocabulary.load(api.state.store).stored()).encode() + b"}")
            for name in recordings:
                path = api.state.audio.locate(name)
                if path is not None:
                    archive.write(path, f"audio/{name}", compress_type=zipfile.ZIP_STORED)

    @api.get("/api/backup", response_class=FileResponse)
    def backup(include_audio: bool = Query(False)):
        """All of History as one zip file, with the kept recordings when asked. Running jobs are left out."""
        target = temporary(".zip")
        try:
            write_backup(target, include_audio)
        except OSError:
            target.unlink(missing_ok=True)
            raise HTTPException(503, "The backup could not be written; check disk space") from None
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        name = f"stt-studio-backup-{time.strftime('%Y-%m-%d')}.zip"
        return FileResponse(target, media_type="application/zip", filename=name, headers={"Cache-Control": "no-store"},
                            background=BackgroundTask(target.unlink, missing_ok=True))

    def copy_capped(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, sink, limit: int) -> int:
        """Unpack one entry, counting what really comes out: the sizes in a zip's headers are only claims."""
        if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise HTTPException(422, "This is not an STT Studio backup")  # others can unpack without bound
        total = 0
        with archive.open(entry) as source:
            while piece := source.read(65_536):
                total += len(piece)
                if total > limit:
                    raise HTTPException(413, "The backup unpacks to more than can be restored at once")
                sink.write(piece)
        return total

    def read_backup(path: Path) -> dict[str, Any]:
        with zipfile.ZipFile(path) as archive:
            entries = {entry.filename: entry for entry in archive.infolist()}
            manifest = entries.get(MANIFEST)
            if manifest is None or manifest.file_size > MAX_MANIFEST_BYTES:
                raise HTTPException(422, "This is not an STT Studio backup")
            if sum(entry.file_size for entry in entries.values()) > MAX_RESTORE_BYTES:
                raise HTTPException(413, "The backup unpacks to more than can be restored at once")
            text = io.BytesIO()
            unpacked = copy_capped(archive, manifest, text, MAX_MANIFEST_BYTES)
            data = json.loads(text.getvalue())
            # NaN, Infinity and half an emoji are accepted by the parser but could never be sent back to the app.
            json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if not isinstance(data, dict) or data.get("format") != BACKUP_FORMAT \
                    or type(data.get("version")) is not int or data["version"] != BACKUP_VERSION \
                    or not isinstance(data.get("jobs", []), list) or not isinstance(data.get("batches", []), list):
                raise HTTPException(422, "This is not an STT Studio backup, or it was made by a newer version")
            jobs = [StoredJob.model_validate(row) for row in data.get("jobs", [])]
            batches = [StoredBatch.model_validate(row) for row in data.get("batches", [])]
            words = vocabulary.Vocabulary.model_validate(data.get("vocabulary") or {})
            known = set(api.state.store.all_ids())
            with api.state.jobs_lock:
                known |= set(api.state.jobs)
            fresh = list({job.id: job for job in jobs if job.id not in known}.values())
            restored, recordings = [], 0
            written: list[str] = []
            try:
                for stored in fresh:
                    fields = stored.model_dump()
                    name, entry = stored.audio_file, None
                    # Only a name this app gives a recording of this very job is ever written.
                    if name and STORED_NAME.fullmatch(name) and name == f"{stored.id}{Path(name).suffix}" \
                            and (Path(name).suffix in MEDIA_TYPES or Path(name).suffix == ".bin"):
                        entry = entries.get(f"audio/{name}")
                    fields["audio_file"] = None
                    if entry is not None:
                        api.state.audio.root.mkdir(parents=True, exist_ok=True, mode=0o700)
                        target = api.state.audio.root / name
                        # Unpacked beside its place and moved in whole, so a file already there is never half written.
                        handle, part = tempfile.mkstemp(dir=target.parent, prefix=".restore-", suffix=".tmp")
                        try:
                            with os.fdopen(handle, "wb") as out:
                                unpacked += copy_capped(archive, entry, out, MAX_RESTORE_BYTES - unpacked)
                            existed = os.path.lexists(target)
                            os.replace(part, target)
                        finally:
                            Path(part).unlink(missing_ok=True)
                        if not existed:  # a recording that was already here is not ours to delete on failure
                            written.append(name)
                        fields["audio_file"], recordings = name, recordings + 1
                    restored.append(job_type(**fields))
                taken = {batch["id"] for batch in api.state.store.all_batches()}
                api.state.store.restore(restored, [b.model_dump() for b in batches if b.id not in taken])
            except BaseException:
                api.state.audio.delete(*written)
                raise
            result = {"restored": len(restored), "already_present": len({job.id for job in jobs}) - len(restored),
                      "recordings": recordings}
            # The jobs are saved from here on, so a failure must not undo their recordings.
            try:
                current = vocabulary.load(api.state.store)
                if not (current.terms or current.replacements):  # never replace words already saved here
                    api.state.store.set_setting(vocabulary.SETTING, words.stored())
            except Exception:
                logger.exception("The backup's vocabulary could not be saved")
                result["vocabulary_restored"] = False
        return result

    @api.post("/api/restore", responses={422: {"description": "Not a readable STT Studio backup"}})
    async def restore(file: UploadFile = File(...)):
        """Add the jobs of a backup to History. Jobs already there are left as they are."""
        path = await store_upload(file, MAX_RESTORE_BYTES)
        try:
            return await asyncio.to_thread(read_backup, path)
        except (zipfile.BadZipFile, ValueError, RecursionError, EOFError, NotImplementedError, RuntimeError) as exc:
            logger.warning("A backup was refused: %s", exc.__class__.__name__)
            raise HTTPException(422, "This backup is damaged or was changed, so nothing was restored") from None
        except OSError:
            raise HTTPException(503, "The backup could not be restored; check disk space") from None
        finally:
            path.unlink(missing_ok=True)


async def retention_loop(api: FastAPI, find_job: Callable[[str], Any], every: float = 3600) -> None:
    """Apply the recording limit while the server runs."""
    while True:
        try:
            await asyncio.to_thread(apply_retention, api, find_job)
        except Exception:
            logger.exception("Could not remove expired recordings")
        await asyncio.sleep(every)
