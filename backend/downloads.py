"""Attachment responses for exported transcripts."""
from __future__ import annotations

import re
from urllib.parse import quote

from fastapi.responses import Response


def download_response(body: str | bytes, media_type: str, stem: str, fmt: str) -> Response:
    """Send an export as a file attachment. `filename*` carries the real name; `filename` is for clients that only read ASCII."""
    plain = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:120] or "transcript"
    full = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|\ud800-\udfff]+', "_", stem).strip(" .")[:120] or "transcript"
    return Response(body, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename=\"{plain}.{fmt}\"; filename*=UTF-8''{quote(f'{full}.{fmt}', safe='')}"})
