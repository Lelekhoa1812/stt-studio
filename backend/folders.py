"""Names of the folders History files transcripts in: "/" between levels. Shared with the command line, so stdlib only.

A folder is only a value on a transcript, so there are no empty folders: it exists while something is in it.
"""
from __future__ import annotations

import unicodedata
from collections.abc import Iterable

MAX_DEPTH, MAX_PART_LENGTH = 5, 60
MAX_FOLDER_LENGTH = MAX_DEPTH * MAX_PART_LENGTH + MAX_DEPTH - 1


def clean_folder(value: str) -> str:
    """The folder name as it is stored. Raises ValueError with a message that can be shown to the person."""
    value = unicodedata.normalize("NFC", value)  # two names that look the same are the same
    if any(unicodedata.category(ch) in ("Cc", "Cs", "Zl", "Zp") for ch in value):
        raise ValueError("A folder name cannot hold control characters or line breaks")
    value = value.strip()
    if value.startswith("/") or value.endswith("/"):
        raise ValueError("A folder name cannot start or end with /")
    parts = [" ".join(part.split()) for part in value.split("/")]
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Each level of a folder needs a name, and it cannot be . or ..")
    if len(parts) > MAX_DEPTH or any(len(part) > MAX_PART_LENGTH for part in parts):
        raise ValueError(f"Use at most {MAX_DEPTH} levels of up to {MAX_PART_LENGTH} characters each")
    return "/".join(parts)


def within(folder: str | None, parent: str) -> bool:
    """Whether a transcript filed in `folder` is inside `parent`, directly or in a subfolder."""
    return bool(folder) and (folder == parent or folder.startswith(parent + "/"))


def keep_spelling(folder: str, existing: Iterable[str]) -> str:
    """Each level takes the spelling it already has, so "work" and "Work" cannot become two folders."""
    spelling: dict[str, str] = {}
    for known in existing:
        parts = known.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            spelling.setdefault(prefix.casefold(), prefix)
    result = ""
    for part in folder.split("/"):
        joined = f"{result}/{part}" if result else part
        result = spelling.get(joined.casefold(), joined)
    return result


def tree_counts(direct: Iterable[tuple[str, int]]) -> list[dict]:
    """[{"folder", "count"}] for every folder and each level above it, counting what is in its subfolders."""
    totals: dict[str, int] = {}
    for folder, count in direct:
        parts = folder.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            totals[prefix] = totals.get(prefix, 0) + count
    # By level, so a folder is followed by its own subfolders.
    ordered = sorted(totals, key=lambda name: [(part.casefold(), part) for part in name.split("/")])
    return [{"folder": name, "count": totals[name]} for name in ordered]
