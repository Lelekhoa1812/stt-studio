"""Recordings the person asked to keep, one file per job in the data directory.

Nothing is written here unless a request sets keep_audio. A file goes when its job, its batch or the audio itself is
deleted, and a file no job refers to is removed at startup.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path

# <job id>.<extension>: the only names keep() writes. The data folder may hold the person's own files.
STORED_NAME = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\.[a-z0-9]+")
logger = logging.getLogger(__name__)

# Only these types are served, so a stored upload can never be opened by the browser as a page or script.
MEDIA_TYPES = {
    ".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac",
    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".wma": "audio/x-ms-wma", ".mp4": "video/mp4", ".m4v": "video/mp4",
    ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm",
}


class AudioStore:
    def __init__(self, data_dir: Path):
        self.root = data_dir / "audio"

    def keep(self, job_id: str, source: Path) -> str:
        """Move an upload into the store and return its name. Raises OSError; a partial copy is removed."""
        suffix = source.suffix.lower()
        name = f"{job_id}{suffix if suffix in MEDIA_TYPES else '.bin'}"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = self.root / name
        try:
            shutil.move(source, target)
            target.chmod(0o600)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return name

    def share(self, source: Path, target: Path) -> None:
        """Give a second job the same recording: a hard link, so it takes no extra space, or a copy where links fail."""
        target.unlink(missing_ok=True)
        try:
            os.link(source, target)
        except OSError:
            shutil.copyfile(source, target)

    def locate(self, name: str) -> Path | None:
        """The stored file, or None when it is missing. A name that points outside the folder is treated as missing."""
        path = self.root / name
        return path if Path(name).name == name and path.is_file() else None

    @staticmethod
    def media_type(path: Path) -> str:
        return MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")

    def delete(self, *names: str | None) -> None:
        """Remove files whose rows are already gone. A failure is logged: the next startup sweep tries again."""
        for name in names:
            if not name or Path(name).name != name:
                continue
            try:
                (self.root / name).unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not delete a kept recording")

    def sweep(self, known: set[str]) -> None:
        """Remove recordings whose job is gone. Files this store did not write are left alone."""
        if self.root.is_dir():
            self.delete(*(path.name for path in self.root.iterdir() if path.is_file() and path.name not in known and STORED_NAME.fullmatch(path.name)))

    def free_bytes(self) -> int | None:
        """Free space on the disk that holds the data folder, or None when the system does not say."""
        try:
            return shutil.disk_usage(self.root.parent).free
        except OSError:
            return None

    def total_bytes(self) -> int:
        if not self.root.is_dir():
            return 0
        sizes = {}  # by file, not by name: a re-run shares its recording with the job it came from
        for path in self.root.iterdir():
            try:
                info = path.stat()
                sizes[(info.st_dev, info.st_ino)] = info.st_size
            except OSError:
                continue
        return sum(sizes.values())
