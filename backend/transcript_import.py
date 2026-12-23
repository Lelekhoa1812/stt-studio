"""Read a subtitle or text file someone brings into History. The content is only ever text: tags are removed from
subtitles and nothing is interpreted.

A plain text file has no times, so every row starts and ends at 0 and the job says "timed": false. Times are never
made up; md and docx leave them out and srt and vtt are refused.
"""
from __future__ import annotations

import html
import re
import unicodedata
from typing import Any

from backend import exporters

MAX_IMPORT_BYTES = 2 * 1024 * 1024  # far more than a day of speech, and small enough to edit afterwards
MAX_IMPORT_SEGMENTS = 15_000
MAX_SECONDS = 10_000_000
EXTENSIONS = ("srt", "vtt", "txt")

_TIME = r"(?:(\d{1,4}):)?(\d{1,3}):([0-5]\d)(?:[.,](\d{1,3}))?"
_TIMING = re.compile(rf"^\s*{_TIME}[ \t]*-->[ \t]*{_TIME}(?:[ \t].*)?$")
_LOOKS_LIKE_TIMING = re.compile(r"^\s*[\d:.,]*\d[ \t]*-->")
# Each of these runs in linear time: no repeated part can match the character that ends it.
_VOICE = re.compile(r"<v(?:\.[^\s<>]*)?[ \t]([^<>]*)>")
# Only the tags subtitle files use: other text in angle brackets was said, or typed.
_TAG = re.compile(r"</?(?:i|b|u|s|c|v|lang|ruby|rt|font|span|em|strong|br)(?![A-Za-z0-9])[^<>]*>|<\d[\d:.]*>|\{\\[^{}]*\}",
                  re.IGNORECASE)
# "Name: text". The name is a few words that each start with a capital, a digit, or a letter without case.
_PREFIX = re.compile(r"^([^\W_][\w.'’-]*(?: [^\W_][\w.'’-]*){0,3}):[ \t]+(\S.*)$")
_NOT_NAMES = frozenset("note agenda todo action summary date time subject re from to title warning tip example "
                       "question answer q a chapter part section http https topic location attendees".split())
_NUMBERED = re.compile(r"^(speaker|participant|guest|host) ?\d+$", re.IGNORECASE)


def _decode(data: bytes) -> str:
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("cp1252")  # older Windows subtitle files
    except UnicodeDecodeError:
        raise ValueError("This file's text encoding cannot be read. Save it as UTF-8 and try again.") from None
    if "\x00" in text:
        raise ValueError("This is not a text file")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _printable(text: str) -> str:
    """One line without control characters."""
    return " ".join("".join(ch for ch in text if ch.isspace() or unicodedata.category(ch) not in ("Cc", "Cs")).split())


def _seconds(hours: str | None, minutes: str, seconds: str, millis: str | None) -> float:
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int((millis or "0").ljust(3, "0")) / 1000


def _cue_rows(lines: list[str], vtt: bool) -> list[dict[str, Any]]:
    cues: list[tuple[float, float, list[str]]] = []
    body: list[str] | None = None  # the text of the open cue
    for number, line in enumerate(lines, 1):
        timing = _TIMING.match(line)
        if timing:
            if body and body[-1].strip().isdigit():  # the next cue's number, with no blank line before it
                body.pop()
            parts = timing.groups()
            start, end = _seconds(*parts[:4]), _seconds(*parts[4:])
            if max(start, end) > MAX_SECONDS:
                raise ValueError(f"Line {number}: this timestamp is too large")
            body = []
            cues.append((start, max(start, end), body))
        elif _LOOKS_LIKE_TIMING.match(line):
            raise ValueError(f"Line {number}: this timestamp could not be read")
        elif body is not None:
            if line.strip():
                body.append(line)
            elif vtt:  # a blank line ends a cue, so NOTE and STYLE blocks after it are skipped
                body = None
            elif body and not body[-1].strip():
                continue
            else:
                body.append("")  # srt files in the wild have blank lines inside a cue
    rows = []
    for index, (start, end, body) in enumerate(cues):
        while body and not body[-1].strip():
            body.pop()
        # In srt the number of the next cue follows a blank line.
        if not vtt and index + 1 < len(cues) and len(body) > 1 and body[-1].strip().isdigit() and not body[-2].strip():
            body.pop()
        raw = " ".join(body)
        voice = _VOICE.search(raw)
        speaker = _printable(html.unescape(voice[1])) if voice else ""
        text = _printable(html.unescape(_TAG.sub("", raw)))
        if text:
            rows.append({"start": start, "end": end, "text": text, **({"speaker": speaker[:200]} if speaker else {})})
    return rows


def _name_prefix(text: str) -> tuple[str, str] | None:
    found = _PREFIX.match(text)
    if not found or len(found[1]) > 40:
        return None
    words = found[1].split()
    if words[0].casefold() in _NOT_NAMES or any(word[0].islower() for word in words):
        return None
    return found[1], found[2]


def _take_speakers(rows: list[dict[str, Any]]) -> None:
    """Move "Name: " into the speaker, only when the file clearly is a conversation: at least half of the lines
    start with a name, and a name comes back (or is "Speaker 1" and the like)."""
    if any("speaker" in row for row in rows):
        return
    found = [_name_prefix(row["text"]) for row in rows]
    names = [match[0] for match in found if match]
    if len(names) < 2 or len(names) * 2 < len(rows) or len(set(names)) > 50:
        return
    if len(set(names)) == len(names) and not all(_NUMBERED.match(name) for name in names):
        return
    for row, match in zip(rows, found):
        if match:
            row["speaker"], row["text"] = match


def parse(filename: str, data: bytes) -> tuple[list[dict[str, Any]], str, bool]:
    """(segments, format, timed). Raises ValueError with a message that can be shown to the person."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in EXTENSIONS:
        raise ValueError("Only .srt, .vtt and .txt files can be imported")
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError(f"The file is larger than {MAX_IMPORT_BYTES // (1024 * 1024)} MB")
    lines = _decode(data).split("\n")
    first = next((line.strip() for line in lines if line.strip()), "")
    vtt = first == "WEBVTT" or first.startswith(("WEBVTT ", "WEBVTT\t"))
    timed = vtt or extension != "txt" or any(_TIMING.match(line) for line in lines)
    if timed:
        fmt = "vtt" if vtt or extension == "vtt" else "srt"
        rows = _cue_rows(lines, fmt == "vtt")
        if not rows:
            raise ValueError("No captions with timestamps were found in this file")
    else:
        fmt = "txt"
        rows = [{"start": 0.0, "end": 0.0, "text": text} for text in map(_printable, lines) if text]
        if not rows:
            raise ValueError("This file has no text")
    if len(rows) > MAX_IMPORT_SEGMENTS:
        raise ValueError(f"The file has more than {MAX_IMPORT_SEGMENTS:,} captions or lines; split it into smaller files")
    _take_speakers(rows)
    for row in rows:
        if "speaker" in row:
            row["speaker"] = exporters.clean_name(row["speaker"])
    return rows, fmt, timed
