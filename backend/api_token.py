"""The local API token: created once in the data folder, owner-only, and checked on every /api and /v1 request.

A browser proves it knows the token once (POST /api/session) and then holds an HttpOnly cookie, so downloads work.
The CLI, MCP server and folder watcher read the file directly, since they run as the same user.
"""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

TOKEN_FILE = "api-token"
COOKIE = "stt_token"
TOKEN_BYTES = 32  # 256 bits, shown as about 43 URL-safe characters


def load_or_create(data_dir: Path) -> str:
    """Return the token in `data_dir`, creating it (mode 0600) the first time."""
    data_dir = Path(data_dir)
    path = data_dir / TOKEN_FILE
    data_dir.mkdir(parents=True, exist_ok=True)
    for _attempt in range(3):
        if path.is_file():
            existing = path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
            path.unlink()  # an empty leftover is not a token
        token = secrets.token_urlsafe(TOKEN_BYTES)
        # O_EXCL: if another process created the file first, read its token on the next pass instead of replacing it.
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        try:
            os.write(fd, (token + "\n").encode("utf-8"))
        finally:
            os.close(fd)
        return token
    raise RuntimeError(f"could not create the API token in {data_dir}")


def matches(candidate: str | None, expected: str) -> bool:
    """Compare in constant time, so a wrong guess reveals nothing about the right token."""
    return bool(candidate) and hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))
