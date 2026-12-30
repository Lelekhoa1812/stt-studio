"""Jobs and batches on disk: the Job record, cooperative cancellation, and the SQLite store.

app.py builds one JobStore per server. This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from backend.text_search import first_match, fold, search_document

logger = logging.getLogger(__name__)
DEFAULT_MODEL = "small"
DEFAULT_BEAM_SIZE = 5
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = REPO_ROOT / "data"
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


class JobCancelled(Exception):
    """Raised inside a running transcription when the user cancels the job."""


class JobControl:
    """Cooperative cancellation and segment reporting for one job.

    Adapters call check() between units of work and report() for each finished segment.
    Cancellation takes effect at the next check, so a segment already being decoded finishes first.
    finish_part() runs after each transcribed part so the partial transcript can be saved.
    """

    def __init__(self) -> None:
        self._cancelled = threading.Event()
        self.audio_damaged = False  # set when part of the recording could not be decoded
        self.silence_fallback = False  # set when pauses could not be found, so parts were cut at fixed times
        self.mark_unsure = False  # the request asks for the words the model doubted
        self.batched = False  # the request asks for faster-whisper's batched pipeline
        self.sparse: list[tuple[float, float]] = []  # stretches of speech with suspiciously little text
        self.heard_speech = False
        # Asked for by the OpenAI-compatible routes.
        self.temperature = 0.0  # 0 keeps the model's own fallback schedule
        self.word_timestamps = False
        self.segment_detail = False
        self.on_segment: Callable[[dict[str, Any], float], None] | None = None
        self.on_part: Callable[[], None] | None = None

    def cancel(self) -> None:
        self._cancelled.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def check(self) -> None:
        if self._cancelled.is_set():
            raise JobCancelled("Transcription was cancelled")

    def report(self, row: dict[str, Any], duration: float) -> None:
        if self.on_segment is not None:
            self.on_segment(row, duration)

    def finish_part(self) -> None:
        if self.on_part is not None:
            self.on_part()


@dataclass
class Job:
    id: str
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    model: str = DEFAULT_MODEL
    runtime: str = "faster-whisper"
    compute_type: str = "int8"
    language: str | None = None
    # None when the runtime ignores the control; the job row stores NULL in that case.
    beam_size: int | None = DEFAULT_BEAM_SIZE
    vad_filter: bool | None = True
    initial_prompt: str | None = None
    # Whisper-only controls the runtime accepted but ignored, by request field name.
    ignored_controls: list[str] = field(default_factory=list)
    segments: list[dict[str, Any]] | None = None
    info: dict[str, Any] | None = None
    error: str | None = None
    # Measured percent (0-100) when the runtime reports segment timings; None means indeterminate.
    progress: float | None = None
    cancel_requested: bool = False
    filename: str | None = None
    batch_id: str | None = None
    diarize: bool = False
    ai_results: list[dict[str, Any]] = field(default_factory=list)
    # Display names the user gave to speaker labels, e.g. {"Speaker 1": "Priya"}. Merging two voices maps both to one name.
    speaker_names: dict[str, str] = field(default_factory=dict)
    # "translate" asks Whisper for English text whatever the spoken language is.
    task: str = "transcribe"
    # The engine's own transcript, set the first time a person saves an edit, so the edit can be undone later.
    original_segments: list[dict[str, Any]] | None = None
    edited_at: float | None = None
    # File name inside the kept-audio folder, only when the person asked for the recording to be kept.
    audio_file: str | None = None
    keep_audio: bool = False  # the request's choice; only needed while the job runs, so it is not stored
    # Labels a person gave this transcript, to filter History by.
    tags: list[str] = field(default_factory=list)
    mark_unsure: bool = False  # words the model doubted were asked for
    folder: str | None = None  # where the person filed this transcript in History, "/" between levels
    # A voice fingerprint per speaker label. Biometric data: kept in the database only, never sent to a client or a backup.
    speaker_embeddings: dict[str, list[float]] = field(default_factory=dict)
    control: JobControl = field(default_factory=JobControl, repr=False)
    ephemeral: bool = False  # answered directly and never written to the database

    def as_dict(self) -> dict[str, Any]:
        keys = ("id", "status", "created_at", "model", "runtime", "compute_type", "language", "beam_size",
                "vad_filter", "segments", "info", "error", "progress", "cancel_requested", "filename", "batch_id",
                "diarize", "ai_results", "ignored_controls", "speaker_names", "task", "edited_at", "tags",
                "folder")
        data = {k: getattr(self, k) for k in keys}
        # Copy partial segments so the response never shares a list the worker is still appending to.
        data["segments"] = list(data["segments"] or [])
        data["ai_results"] = list(data["ai_results"] or [])
        data["ignored_controls"] = list(data["ignored_controls"] or [])
        data["speaker_names"] = dict(data["speaker_names"] or {})
        data["tags"] = list(data["tags"] or [])
        data["has_audio"] = bool(self.audio_file)
        return data


STORAGE_UNAVAILABLE = "Local job storage is unavailable; check disk space and file permissions"
INTERRUPTED_MESSAGE = "Interrupted by a server restart"
DATABASE_NAME = "stt-studio.sqlite"
SCHEMA_VERSION = 8
SCHEMA_STATEMENTS = (
    "CREATE TABLE batches (id TEXT PRIMARY KEY, created_at REAL NOT NULL, job_ids TEXT NOT NULL)",
    "CREATE TABLE jobs (id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at REAL NOT NULL, model TEXT NOT NULL, "
    "runtime TEXT NOT NULL, compute_type TEXT NOT NULL, language TEXT, beam_size INTEGER NOT NULL, "
    "vad_filter INTEGER NOT NULL, segments TEXT NOT NULL, info TEXT NOT NULL, error TEXT, progress REAL, "
    "cancel_requested INTEGER NOT NULL, filename TEXT, batch_id TEXT, diarize INTEGER NOT NULL)",
    "CREATE INDEX jobs_created_at ON jobs (created_at)",
)
# Version 1 is SCHEMA_STATEMENTS. Each later version lists the statements that move the previous version forward.
SCHEMA_MIGRATIONS = {
    2: ("ALTER TABLE jobs ADD COLUMN ai_results TEXT NOT NULL DEFAULT '[]'",),
    # Runtimes that ignore beam size or VAD store NULL there, which the version 1 NOT NULL columns refuse.
    # SQLite cannot drop NOT NULL in place, so the table is rebuilt and its rows copied across.
    3: (
        "CREATE TABLE jobs_v3 (id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at REAL NOT NULL, "
        "model TEXT NOT NULL, runtime TEXT NOT NULL, compute_type TEXT NOT NULL, language TEXT, "
        "beam_size INTEGER, vad_filter INTEGER, segments TEXT NOT NULL, info TEXT NOT NULL, error TEXT, "
        "progress REAL, cancel_requested INTEGER NOT NULL, filename TEXT, batch_id TEXT, diarize INTEGER NOT NULL, "
        "ai_results TEXT NOT NULL DEFAULT '[]', ignored_controls TEXT NOT NULL DEFAULT '[]')",
        "INSERT INTO jobs_v3 (id, status, created_at, model, runtime, compute_type, language, beam_size, vad_filter, "
        "segments, info, error, progress, cancel_requested, filename, batch_id, diarize, ai_results) "
        "SELECT id, status, created_at, model, runtime, compute_type, language, beam_size, vad_filter, "
        "segments, info, error, progress, cancel_requested, filename, batch_id, diarize, ai_results FROM jobs",
        "DROP TABLE jobs",
        "ALTER TABLE jobs_v3 RENAME TO jobs",
        "CREATE INDEX jobs_created_at ON jobs (created_at)",
    ),
    4: ("ALTER TABLE jobs ADD COLUMN speaker_names TEXT NOT NULL DEFAULT '{}'",),
    # search_text is the folded file name, names and text. _migrate fills it for the rows that already exist.
    5: ("ALTER TABLE jobs ADD COLUMN task TEXT NOT NULL DEFAULT 'transcribe'",
        "ALTER TABLE jobs ADD COLUMN original_segments TEXT",
        "ALTER TABLE jobs ADD COLUMN edited_at REAL",
        "ALTER TABLE jobs ADD COLUMN audio_file TEXT",
        "ALTER TABLE jobs ADD COLUMN search_text TEXT NOT NULL DEFAULT ''",
        "CREATE INDEX jobs_batch_id ON jobs (batch_id)"),
    6: ("ALTER TABLE jobs ADD COLUMN tags TEXT NOT NULL DEFAULT '[]'",
        "CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"),
    # Kept so that transcribing a recording again can use the same settings.
    7: ("ALTER TABLE jobs ADD COLUMN initial_prompt TEXT",
        "ALTER TABLE jobs ADD COLUMN mark_unsure INTEGER NOT NULL DEFAULT 0"),
    8: ("ALTER TABLE jobs ADD COLUMN folder TEXT",
        "ALTER TABLE jobs ADD COLUMN speaker_embeddings TEXT NOT NULL DEFAULT '{}'"),
}
JOB_UPSERT = ("INSERT OR REPLACE INTO jobs (id, status, created_at, model, runtime, compute_type, language, "
              "beam_size, vad_filter, segments, info, error, progress, cancel_requested, filename, batch_id, diarize, "
              "ai_results, ignored_controls, speaker_names, task, original_segments, edited_at, audio_file, search_text, tags, initial_prompt, mark_unsure, folder, speaker_embeddings) "
              f"VALUES ({', '.join('?' * 30)})")
SUMMARY_SELECT = ("SELECT id, status, created_at, model, runtime, compute_type, language, beam_size, vad_filter, "
                  "'[]' AS segments, info, error, progress, cancel_requested, filename, batch_id, diarize, "
                  "'[]' AS ai_results, ignored_controls, speaker_names, task, NULL AS original_segments, edited_at, "
                  "audio_file, tags, initial_prompt, mark_unsure, folder, '{}' AS speaker_embeddings FROM jobs")


class StorageError(Exception):
    """Local job storage failed. The message never includes a filesystem path."""


def _data_dir() -> Path:
    return Path(os.environ.get("WHISPER_DATA_DIR") or DEFAULT_DATA_DIR).expanduser().resolve()


def _data_dir_label(data_dir: Path) -> str:
    try:
        return data_dir.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return data_dir.name


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _job_row(job: Job) -> tuple:
    # A running job is saved about once a second, so its text is indexed only when it has finished.
    finished = job.status in TERMINAL_STATUSES
    search_text = search_document(job.filename, (job.segments or []) if finished else [], job.speaker_names or {})
    return (job.id, job.status, job.created_at, job.model, job.runtime, job.compute_type, job.language,
            job.beam_size, None if job.vad_filter is None else int(job.vad_filter),
            json.dumps(list(job.segments or [])), json.dumps(job.info),
            job.error, job.progress, int(job.cancel_requested), job.filename, job.batch_id, int(job.diarize),
            json.dumps(list(job.ai_results or [])), json.dumps(list(job.ignored_controls or [])),
            json.dumps(dict(job.speaker_names or {})), job.task,
            None if job.original_segments is None else json.dumps(job.original_segments), job.edited_at,
            job.audio_file, search_text, json.dumps(list(job.tags or [])), job.initial_prompt, int(job.mark_unsure), job.folder,
            json.dumps(dict(job.speaker_embeddings or {})))


def _batch_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {"id": row["id"], "created_at": row["created_at"], "job_ids": json.loads(row["job_ids"])}


def _job_from_row(row: sqlite3.Row) -> Job:
    vad_filter = row["vad_filter"]
    return Job(id=row["id"], status=row["status"], created_at=row["created_at"], model=row["model"],
               runtime=row["runtime"], compute_type=row["compute_type"], language=row["language"],
               beam_size=row["beam_size"], vad_filter=None if vad_filter is None else bool(vad_filter),
               segments=json.loads(row["segments"]), info=json.loads(row["info"]), error=row["error"],
               progress=row["progress"], cancel_requested=bool(row["cancel_requested"]),
               filename=row["filename"], batch_id=row["batch_id"], diarize=bool(row["diarize"]),
               ai_results=json.loads(row["ai_results"]), ignored_controls=json.loads(row["ignored_controls"]),
               speaker_names=json.loads(row["speaker_names"]), task=row["task"],
               original_segments=json.loads(row["original_segments"]) if row["original_segments"] else None,
               edited_at=row["edited_at"], audio_file=row["audio_file"], tags=json.loads(row["tags"]),
               initial_prompt=row["initial_prompt"], mark_unsure=bool(row["mark_unsure"]),
               folder=row["folder"], speaker_embeddings=json.loads(row["speaker_embeddings"]))


class JobStore:
    """SQLite record of jobs and batches in the data directory. Audio is never written to the database."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / DATABASE_NAME
        self._lock = threading.Lock()
        try:
            data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            self._conn = sqlite3.connect(self.path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            # Incremental auto-vacuum lets deletions return space to the filesystem; it only applies to new files.
            self._conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            self._conn.execute("PRAGMA journal_mode = WAL")
            # Deleted rows are overwritten, so a forgotten voice fingerprint does not linger in free pages.
            self._conn.execute("PRAGMA secure_delete = ON")
            try:
                self._migrate()
            except BaseException:
                self._conn.close()  # undoes a half-made upgrade and lets go of the database
                raise
            self._restrict_files()
        except (OSError, sqlite3.Error):
            raise StorageError(STORAGE_UNAVAILABLE) from None

    def _restrict_files(self) -> None:
        """Keep the database and its WAL and shared-memory files readable only by this user."""
        for path in (self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")):
            try:
                path.chmod(0o600)
            except FileNotFoundError:
                continue

    def _migrate(self) -> None:
        conn = self._conn
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
        # Read inside the write lock, so two servers starting together cannot both upgrade the database.
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            conn.execute("ROLLBACK")
            raise StorageError("The local job database was written by a newer STT Studio; upgrade the server")
        if version < SCHEMA_VERSION:
            if version == 0:
                for statement in SCHEMA_STATEMENTS:
                    conn.execute(statement)
            for target in range(max(version, 1) + 1, SCHEMA_VERSION + 1):
                for statement in SCHEMA_MIGRATIONS[target]:
                    conn.execute(statement)
                if target == 5:
                    self._fill_search_text(conn)
            conn.execute("DELETE FROM schema_version")
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        conn.execute("COMMIT")

    @staticmethod
    def _fill_search_text(conn: sqlite3.Connection, where: str = "", values: tuple = ()) -> None:
        for (job_id,) in conn.execute(f"SELECT id FROM jobs {where}", values).fetchall():  # one transcript in memory at a time
            row = conn.execute("SELECT filename, segments, speaker_names FROM jobs WHERE id = ?", (job_id,)).fetchone()
            text = search_document(row["filename"], json.loads(row["segments"]), json.loads(row["speaker_names"]))
            conn.execute("UPDATE jobs SET search_text = ? WHERE id = ?", (text, job_id))

    @contextmanager
    def _db(self):
        with self._lock:
            try:
                yield self._conn
            except sqlite3.Error:
                raise StorageError(STORAGE_UNAVAILABLE) from None
            finally:
                # SQLite creates -wal and -shm with the process umask, so tighten them after each use.
                try:
                    self._restrict_files()
                except OSError:
                    logger.warning("Could not restrict the permissions of the local job database")

    def _reclaim(self) -> None:
        with self._db() as conn:
            conn.execute("PRAGMA incremental_vacuum").fetchall()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()

    def queued_with_recording(self) -> list[Job]:
        """Jobs that were still waiting when the server stopped and whose recording was kept, oldest first."""
        with self._db() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE status = 'queued' AND audio_file IS NOT NULL "
                                "ORDER BY created_at").fetchall()
        return [_job_from_row(row) for row in rows]

    def mark_interrupted(self, keep: Iterable[str] = ()) -> int:
        """Fail every job that was queued or running when the previous server process stopped, except those in `keep`,
        which the caller runs again.

        Segments already stored for the job stay in the row.
        """
        kept = list(keep)
        skip = f" AND id NOT IN ({', '.join('?' * len(kept))})" if kept else ""
        with self._db() as conn, conn:
            cursor = conn.execute(f"UPDATE jobs SET status = 'failed', error = ? WHERE status IN ('queued', 'running'){skip}",
                                  (INTERRUPTED_MESSAGE, *kept))
            if cursor.rowcount:  # their partial text was not indexed while they ran
                self._fill_search_text(conn, "WHERE error = ?", (INTERRUPTED_MESSAGE,))
            return cursor.rowcount

    def save_job(self, job: Job) -> None:
        with self._db() as conn, conn:
            conn.execute(JOB_UPSERT, _job_row(job))

    def create_batch(self, batch_id: str, created_at: float, jobs: list[Job]) -> None:
        with self._db() as conn, conn:
            conn.execute("INSERT INTO batches (id, created_at, job_ids) VALUES (?, ?, ?)",
                         (batch_id, created_at, json.dumps([job.id for job in jobs])))
            conn.executemany(JOB_UPSERT, [_job_row(job) for job in jobs])

    def load_job(self, job_id: str) -> Job | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_from_row(row) if row is not None else None

    def list_jobs(self, limit: int, offset: int, query: str = "", tag: str = "",
                  folder: str = "") -> tuple[list[Job], int]:
        """Jobs without segments, newest first. `query` keeps those whose file name, speaker names or text hold it,
        `tag` those carrying exactly that label, and `folder` those filed in it or under it."""
        wanted = fold(query)
        clauses, values = [], []
        if wanted:
            clauses.append("instr(search_text, ?) > 0")
            values.append(wanted)
        if tag:
            clauses.append("EXISTS (SELECT 1 FROM json_each(jobs.tags) WHERE json_each.value = ?)")
            values.append(tag)
        if folder:
            clauses.append("(folder = ? OR substr(folder, 1, ?) = ?)")
            values.extend((folder, len(folder) + 1, folder + "/"))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._db() as conn:
            total = conn.execute(f"SELECT COUNT(*) FROM jobs{where}", values).fetchone()[0]
            rows = conn.execute(f"{SUMMARY_SELECT}{where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
                                (*values, limit, offset)).fetchall()
        return [_job_from_row(row) for row in rows], total

    def tag_counts(self) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute("SELECT json_each.value AS tag, COUNT(*) AS count FROM jobs, json_each(jobs.tags) "
                                "GROUP BY tag ORDER BY tag COLLATE NOCASE").fetchall()
        return [{"tag": row["tag"], "count": row["count"]} for row in rows]

    def folder_counts(self) -> list[tuple[str, int]]:
        """Each folder that has a transcript directly in it, with how many."""
        with self._db() as conn:
            return [(row[0], row[1]) for row in conn.execute(
                "SELECT folder, COUNT(*) FROM jobs WHERE folder IS NOT NULL GROUP BY folder")]

    def rename_folders(self, renamed: dict[str, str]) -> int:
        """Move the transcripts of each folder to its new name in one transaction. Returns how many moved."""
        cases = " ".join("WHEN ? THEN ?" for _ in renamed)
        marks = ", ".join("?" * len(renamed))
        with self._db() as conn, conn:  # one statement, so a swap of names cannot move a row twice
            return conn.execute(f"UPDATE jobs SET folder = CASE folder {cases} END WHERE folder IN ({marks})",
                                [value for pair in renamed.items() for value in pair] + list(renamed)).rowcount

    def get_setting(self, key: str) -> Any:
        with self._db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row is not None else None

    def set_setting(self, key: str, value: Any) -> None:
        with self._db() as conn, conn:
            conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, json.dumps(value)))

    def filter_voiceprints(self, keep: Callable[[dict, dict], dict]) -> None:
        """Replace each job's voice fingerprints with `keep(fingerprints, speaker_names)` and purge the removed ones."""
        with self._db() as conn, conn:
            rows = conn.execute("SELECT id, speaker_embeddings, speaker_names FROM jobs "
                                "WHERE speaker_embeddings != '{}'").fetchall()
            for row in rows:
                voices = json.loads(row["speaker_embeddings"])
                kept = keep(voices, json.loads(row["speaker_names"]))
                if len(kept) != len(voices):
                    conn.execute("UPDATE jobs SET speaker_embeddings = ? WHERE id = ?", (json.dumps(kept), row["id"]))
        self._reclaim()  # empties the write-ahead log, which still holds the old values

    def audio_older_than(self, cutoff: float) -> list[str]:
        """Ids of finished jobs created before `cutoff` that still have a kept recording."""
        with self._db() as conn:
            return [row[0] for row in conn.execute(
                "SELECT id FROM jobs WHERE audio_file IS NOT NULL AND created_at < ? "
                "AND status IN ('completed', 'failed', 'cancelled')", (cutoff,))]

    def all_ids(self) -> list[str]:
        with self._db() as conn:
            return [row[0] for row in conn.execute("SELECT id FROM jobs ORDER BY created_at, rowid")]

    def all_batches(self) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute("SELECT id, created_at, job_ids FROM batches ORDER BY created_at, rowid").fetchall()
        return [_batch_from_row(row) for row in rows]

    def restore(self, jobs: list[Job], batches: list[dict[str, Any]]) -> None:
        """Add rows from a backup, all or none. Callers pass only jobs and batches that are not stored yet."""
        with self._db() as conn, conn:
            conn.executemany(JOB_UPSERT, [_job_row(job) for job in jobs])
            conn.executemany("INSERT OR IGNORE INTO batches (id, created_at, job_ids) VALUES (?, ?, ?)",
                             [(b["id"], b["created_at"], json.dumps(b["job_ids"])) for b in batches])

    def find_in_transcript(self, job_id: str, query: str) -> dict[str, Any] | None:
        """The first segment of one job that holds the search text."""
        with self._db() as conn:
            row = conn.execute("SELECT segments FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return first_match(json.loads(row["segments"]), query) if row is not None else None

    def batch_jobs(self, batch_id: str) -> dict[str, Job]:
        """A batch's jobs by id, without segments, so a list of batches does not read every transcript."""
        with self._db() as conn:
            rows = conn.execute(f"{SUMMARY_SELECT} WHERE batch_id = ?", (batch_id,)).fetchall()
        return {row["id"]: _job_from_row(row) for row in rows}

    def audio_files(self) -> set[str]:
        with self._db() as conn:
            return {row[0] for row in conn.execute("SELECT audio_file FROM jobs WHERE audio_file IS NOT NULL")}

    def load_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT id, created_at, job_ids FROM batches WHERE id = ?", (batch_id,)).fetchone()
        if row is None:
            return None
        return _batch_from_row(row)

    def list_batches(self, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        with self._db() as conn:
            total = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
            rows = conn.execute("SELECT id, created_at, job_ids FROM batches ORDER BY created_at DESC, rowid DESC "
                                "LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        return [_batch_from_row(row) for row in rows], total

    def delete_job(self, job_id: str) -> str | None:
        """Delete one job. Returns the name of its kept recording, for the caller to delete."""
        with self._db() as conn:
            with conn:
                row = conn.execute("SELECT batch_id, audio_file FROM jobs WHERE id = ?", (job_id,)).fetchone()
                conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
                if row is not None and row["batch_id"]:
                    batch = conn.execute("SELECT job_ids FROM batches WHERE id = ?", (row["batch_id"],)).fetchone()
                    if batch is not None:
                        remaining = [item for item in json.loads(batch["job_ids"]) if item != job_id]
                        conn.execute("UPDATE batches SET job_ids = ? WHERE id = ?",
                                     (json.dumps(remaining), row["batch_id"]))
        return row["audio_file"] if row is not None else None

    def delete_batch(self, batch_id: str) -> list[str]:
        """Delete a batch with its jobs. Returns the names of their kept recordings."""
        with self._db() as conn:
            with conn:
                kept = conn.execute("SELECT audio_file FROM jobs WHERE batch_id = ? AND audio_file IS NOT NULL",
                                    (batch_id,)).fetchall()
                conn.execute("DELETE FROM jobs WHERE batch_id = ?", (batch_id,))
                conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
        return [row[0] for row in kept]

    def reclaim(self) -> None:
        """Return freed pages to the disk after a delete. Failing here only wastes space, so it is logged, not raised."""
        try:
            self._reclaim()
        except (OSError, sqlite3.Error, StorageError):
            logger.exception("Could not reclaim disk space after deleting from the job database")

    def stats(self) -> dict[str, int]:
        with self._db() as conn:
            jobs = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            batches = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
        files = (self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm"))
        return {"jobs": jobs, "batches": batches, "bytes": sum(_file_size(path) for path in files)}
