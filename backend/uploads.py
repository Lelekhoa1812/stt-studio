"""Store uploaded files and clear the temporary recordings a crash leaves behind."""
from __future__ import annotations

import errno
import fcntl
import glob
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

from fastapi import HTTPException, UploadFile

from backend.live_config import live

logger = logging.getLogger(__name__)


# Text files that tell ffmpeg to open other files. Decoding one could read any recording on this Mac.
_PLAYLIST_STARTS = (b"#extm3u", b"ffconcat", b"<?xml", b"<mpd", b"<smil", b"v=0")


def _unpadded(head: bytes) -> bytes:
    """`head` without the whitespace and byte order marks in front, which ffmpeg skips when it reads a playlist."""
    head = head.lstrip()
    while head.startswith(b"\xef\xbb\xbf"):
        head = head[3:].lstrip()
    return head


def _is_playlist(head: bytes) -> bool:
    return _unpadded(head).lower().startswith(_PLAYLIST_STARTS)


def _refuse_playlist(head: bytes) -> None:
    if _is_playlist(head):
        raise HTTPException(422, "This file is a playlist, not a recording. Choose the audio or video file itself")


async def _store_upload(file: UploadFile, limit: int | None = None) -> Path:
    """Stream one uploaded file to a temporary path, enforcing the per-file size limit, or `limit` when given."""
    suffix = Path(file.filename or "audio").suffix[:16] or ".audio"
    fd, filename = tempfile.mkstemp(prefix=f"whisper-upload-{os.getpid()}-", suffix=suffix)
    path = Path(filename)
    total = 0
    head: bytes | None = b""  # the start of the file past any padding; None once it has been checked
    try:
        with os.fdopen(fd, "wb") as target:
            while chunk := await file.read(1024 * 1024):
                if head is not None:
                    head = _unpadded(head + chunk)[:64]
                    if len(head) >= 16:
                        _refuse_playlist(head)
                        head = None
                total += len(chunk)
                if total > (limit or live().MAX_UPLOAD_BYTES):
                    raise HTTPException(413, f"Upload exceeds {limit or live().MAX_UPLOAD_BYTES} byte limit")
                target.write(chunk)
        if head:
            _refuse_playlist(head)
    except OSError as exc:
        path.unlink(missing_ok=True)
        if exc.errno == errno.ENOSPC:
            # The message names no path: the temporary location is a server detail.
            raise HTTPException(503, "Not enough disk space") from None
        raise
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    if total == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(422, "Uploaded audio file is empty")
    return path


# Uploads and decode directories that queued or running jobs still need.
# The startup sweep must never delete these.
_LIVE_UPLOADS: set[str] = set()
_LIVE_UPLOADS_LOCK = threading.Lock()


def _track_upload(path: Path) -> None:
    with _LIVE_UPLOADS_LOCK:
        _LIVE_UPLOADS.add(str(path))


def _untrack_upload(path: Path) -> None:
    with _LIVE_UPLOADS_LOCK:
        _LIVE_UPLOADS.discard(str(path))


def _descriptor_path(fd: int) -> str | None:
    """The path this process has open on one descriptor, when the platform can say."""
    getpath = getattr(fcntl, "F_GETPATH", None)
    if getpath is not None:
        try:
            # macOS F_GETPATH accepts at most PATH_MAX (1024) bytes.
            raw = fcntl.fcntl(fd, getpath, bytes(1024))
        except (OSError, ValueError):
            raw = b""
        if isinstance(raw, bytes):
            text = raw.split(b"\x00", 1)[0].decode("utf-8", "surrogateescape")
            if text:
                return text
    for root in ("/proc/self/fd", "/dev/fd"):
        try:
            return os.readlink(f"{root}/{fd}")
        except OSError:
            continue
    return None


def _process_has_open(path: Path) -> bool:
    """True when this process has the directory, or a file inside it, open."""
    try:
        target = str(path.resolve())
    except OSError:
        return True
    prefix = target + os.sep
    try:
        names = os.listdir("/dev/fd")
    except OSError:
        names = []
    if not names:
        try:
            names = os.listdir("/proc/self/fd")
        except OSError:
            return False
    for name in names:
        try:
            fd = int(name)
        except ValueError:
            continue
        opened = _descriptor_path(fd)
        if not opened:
            continue
        if opened == target or opened.startswith(prefix):
            return True
        try:
            resolved = str(Path(opened).resolve())
        except OSError:
            continue
        if resolved == target or resolved.startswith(prefix):
            return True
    return False


# A queued upload can wait for hours, so a file another running server owns is left for this long.
LIVE_OWNER_MAX_AGE_SECONDS = 24 * 3600


def _owner(path: Path) -> int | None:
    """The process number in a temporary file's name."""
    found = re.match(r"(?:whisper-upload|stt-diarize|stt-pcm)-(\d+)-", path.name)
    return int(found.group(1)) if found and os.name == "posix" else None


def _owner_is_gone(path: Path) -> bool:
    """Whether the process whose number is in a temporary file's name has ended, so nothing can still need the file."""
    owner = _owner(path)
    if owner is None:
        return False
    try:
        os.kill(owner, 0)  # signal 0 only asks whether the process exists
    except (ProcessLookupError, OverflowError):
        return True
    except OSError:
        return False
    return False


def unkept_name(job_id: str, suffix: str) -> str:
    """The temporary-folder name of an upload that could not be kept (ADR 0087). The startup sweep does not match it."""
    return f"stt-unkept-{job_id}{suffix}"


def delete_unkept(*job_ids: str) -> None:
    """Remove the set-aside uploads of deleted jobs, so deleting a job deletes its recording."""
    root = Path(tempfile.gettempdir())
    for job_id in job_ids:
        for path in root.glob(unkept_name(glob.escape(job_id), ".*")):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not delete %s", path, exc_info=True)


def _sweep_stale_temp_files(max_age_seconds: float = 3600) -> None:
    """Remove uploads, diarization copies and decoded audio left by a crash, so a recording does not linger in /tmp.
    Files of a process that has ended go at once. Another running process keeps its files for up to
    LIVE_OWNER_MAX_AGE_SECONDS (process numbers get reused, so not for ever). Any other file goes once it is older than
    `max_age_seconds`."""
    cutoff = time.time() - max_age_seconds
    with _LIVE_UPLOADS_LOCK:
        live = set(_LIVE_UPLOADS)
    root = Path(tempfile.gettempdir())
    for pattern in ("whisper-upload-*", "stt-diarize-*", "stt-pcm-*"):
        for path in root.glob(pattern):
            if str(path) in live:
                continue
            try:
                if str(path.resolve()) in live:
                    continue
                if not _owner_is_gone(path):
                    other = _owner(path) not in (None, os.getpid())
                    limit = time.time() - LIVE_OWNER_MAX_AGE_SECONDS if other else cutoff
                    if path.stat().st_mtime > min(cutoff, limit):
                        continue
                # A directory this process still has open belongs to a running decode.
                if path.is_dir() and _process_has_open(path):
                    continue
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError:
                continue
