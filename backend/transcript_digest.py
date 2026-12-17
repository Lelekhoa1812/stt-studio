"""A short fingerprint of the transcript an AI result was written from.

The frontend computes the same value (frontend/src/lib/transcriptDigest.ts) from the transcript the
person sees, so a result can be flagged as stale after a reload. It covers each segment's speaker and
text, which is what the AI modes read. Timestamps are left out because the UI never edits them.

FNV-1a, 32 bits, over UTF-8 bytes, plus the byte length. It is a staleness hint, not a security control.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_FNV_OFFSET = 0x811C9DC5
_FNV_PRIME = 0x01000193
_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def transcript_digest(rows: Iterable[Mapping[str, Any]]) -> str:
    text = "\x1e".join(f"{row.get('speaker') or ''}\x1f{row.get('text') or ''}" for row in rows)
    # Match TextEncoder, which writes a lone surrogate as U+FFFD.
    data = _LONE_SURROGATE.sub("�", text).encode("utf-8")
    h = _FNV_OFFSET
    for byte in data:
        h = ((h ^ byte) * _FNV_PRIME) & 0xFFFFFFFF
    return f"{h:08x}-{len(data)}"
