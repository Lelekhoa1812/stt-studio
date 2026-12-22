"""Attachment responses for exported transcripts."""
from __future__ import annotations

import re

from fastapi.responses import Response


def download_response(body: str | bytes, media_type: str, stem: str, fmt: str) -> Response:
    """Send an export as a file attachment whose name is safe on every platform."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._")[:120] or "transcript"
    return Response(body, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{safe}.{fmt}"'})
