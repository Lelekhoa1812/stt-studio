"""Plain-text matching for saved transcripts: case-insensitive, and accents may be left out of the search."""
from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

# Letters that carry a stroke rather than a combining mark, so NFD does not split them.
_STROKES = str.maketrans({"đ": "d", "ð": "d", "ø": "o", "ł": "l"})


def fold(text: str) -> str:
    """Lower case, no accents, single spaces: "Được  rồi" and "duoc roi" fold to the same text."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).translate(_STROKES)
    return " ".join(plain.split())


def search_document(filename: str | None, segments: Iterable[Mapping[str, Any]], names: Mapping[str, str]) -> str:
    """Everything a person would search a saved transcript by. One line per part, so a match never spans two."""
    parts = [filename or "", *names.values(), *(str(row.get("text") or "") for row in segments)]
    return "\n".join(folded for folded in map(fold, parts) if folded)


def first_match(segments: Iterable[Mapping[str, Any]], query: str) -> dict[str, Any] | None:
    """The first segment holding the search text, for a preview line in the list."""
    wanted = fold(query)
    for row in segments:
        text = str(row.get("text") or "")
        if wanted and wanted in fold(text):
            return {"start": row.get("start"), "text": text[:300]}
    return None
