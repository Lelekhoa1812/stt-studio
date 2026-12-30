"""Transcript exporters shared by the HTTP API and the agent CLI.

SRT times use HH:MM:SS,mmm and VTT uses HH:MM:SS.mmm. Milliseconds are rounded the same way
as the browser export so a file downloaded in the UI matches one produced by the API.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from typing import Any, Iterable, Mapping

from backend.docx_writer import Paragraph, build_docx

EXPORT_FORMATS = ("txt", "srt", "vtt", "json", "md", "docx")
BATCH_EXPORT_FORMATS = ("txt", "json", "md", "docx")

MEDIA_TYPES = {
    "txt": "text/plain; charset=utf-8",
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "json": "application/json; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

BATCH_FORMAT_NAME = "stt-studio-batch-results"


_LINE_BREAK = re.compile(r"\s*[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+\s*")


def _cue_text(value: str) -> str:
    """Keep a cue on one line, and keep '-->' out of it so the timing line is the only one that has it."""
    text = _LINE_BREAK.sub(" ", value)
    while "-->" in text:
        text = text.replace("-->", "->")
    return text


def clean_name(value: str) -> str:
    """A speaker name without control characters; a tab or line break becomes a space."""
    kept = "".join(" " if ch.isspace() else ch for ch in value if ch.isspace() or unicodedata.category(ch) != "Cc")
    return kept.strip()


def _vtt_escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Common subtitle limits: two lines of 42 characters. Scripts written without spaces use full-width characters and fit half.
LINE_CHARS, WIDE_LINE_CHARS, CUE_LINES = 42, 21, 2
_UNSPACED = re.compile(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")


def _wrap(text: str, width: int = 0) -> list[str]:
    """The text as subtitle lines. A word is cut only in an unspaced script; a long link or number stays whole."""
    unspaced = _UNSPACED.search(text) is not None
    limit = width or (WIDE_LINE_CHARS if unspaced else LINE_CHARS)
    if len(text) <= limit:
        return [text]
    lines: list[str] = []
    for word in text.split():
        cut = unspaced and len(word) > limit and _UNSPACED.search(word) is not None
        for piece in (word[i:i + limit] for i in range(0, len(word), limit)) if cut else (word,):
            if lines and len(lines[-1]) + 1 + len(piece) <= limit:
                lines[-1] += f" {piece}"
            else:
                lines.append(piece)
    return lines


MIN_CUE_SECONDS = 0.3


def _even(text: str, lines: list[str]) -> list[str]:
    """When the last cue would hold only a few words, the narrowest lines that give the same number of lines."""
    limit = WIDE_LINE_CHARS if _UNSPACED.search(text) else LINE_CHARS
    if len(lines) <= CUE_LINES or len(lines) % CUE_LINES != 1 or len(lines[-1]) >= limit // 2:
        return lines
    for width in range(-(-sum(map(len, lines)) // len(lines)), limit):
        narrower = _wrap(text, width)
        if len(narrower) == len(lines):
            return narrower
    return lines


def _cues(text: str, start: float, end: float, prefix: str = "", share_time: bool = True) -> list[tuple[float, float, list[str]]]:
    """(start, end, lines) for one segment. A segment too long for one cue becomes several, and its time is shared out
    by the length of each part. No cue is shorter than MIN_CUE_SECONDS (a short segment gets fuller cues instead), and
    a speaker `prefix` is never a cue on its own. `text` is what follows the prefix.
    When `share_time` is false, the piece keeps one cue and its own start and end."""
    whole = f"{prefix} {text}" if prefix else text
    lines = _wrap(whole)
    if prefix and len("".join("".join(lines[:CUE_LINES]).split())) <= len("".join(prefix.split())):
        lines = [prefix, *_wrap(text)]  # a long name stays on one line, with the first words under it
    else:
        lines = _even(whole, lines)
    if not share_time:
        return [(start, end, lines)]
    groups = [lines[i:i + CUE_LINES] for i in range(0, len(lines), CUE_LINES)]
    if len(groups) < 2 or end <= start:  # no time to share: every part keeps the segment's own times
        return [(start, end, group) for group in groups]
    count = max(1, int((end - start) / MIN_CUE_SECONDS + 1e-9))
    if count < len(groups):
        groups = [lines[len(lines) * i // count:len(lines) * (i + 1) // count] for i in range(count)]
    total = sum(len(line) for group in groups for line in group)
    cues, done, begins = [], 0, start
    for index, group in enumerate(groups):
        done += sum(len(line) for line in group)
        until = end
        if done != total:
            share = start + (end - start) * done / total
            until = min(max(share, begins + MIN_CUE_SECONDS), end - MIN_CUE_SECONDS * (len(groups) - 1 - index))
        cues.append((begins, until, group))
        begins = until
    return cues


def _clock(seconds: float, separator: str) -> str:
    total_ms = round(max(0.0, float(seconds or 0)) * 1000)
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def _one_line(value: Any) -> str:
    """Replace line breaks so a header or an error stays on one line."""
    return _LINE_BREAK.sub(" ", str(value)).strip()


def _finite_time(value: Any) -> float | None:
    """A usable cue time, or None when the value is missing a finite number."""
    if value is None or value == "":
        value = 0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number * 1000):  # cues are written in milliseconds
        return None
    return number


def _clean_rows(segments: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for row in segments:
        text = str(row.get("text", "")).strip()
        if not text:
            continue
        start = _finite_time(row.get("start", 0))
        end = _finite_time(row.get("end", 0))
        if start is None or end is None:
            continue
        cleaned = {"start": start, "end": max(start, end), "text": text}
        if row.get("speaker"):
            cleaned["speaker"] = str(row["speaker"])
        rows.append(cleaned)
    return rows


def to_txt(segments: Iterable[dict[str, Any]]) -> str:
    lines = [f"{row['speaker']}: {row['text']}" if "speaker" in row else row["text"] for row in _clean_rows(segments)]
    return "\n".join(lines) + "\n" if lines else ""


def to_srt(segments: Iterable[dict[str, Any]], approximate_times: bool = False) -> str:
    blocks = []
    for row in _clean_rows(segments):
        prefix = _cue_text(f"{row['speaker']}:") if "speaker" in row else ""
        for start, end, lines in _cues(_cue_text(row["text"]), row["start"], row["end"], prefix, not approximate_times):
            body = "\n".join(lines)
            blocks.append(f"{len(blocks) + 1}\n{_clock(start, ',')} --> {_clock(end, ',')}\n{body}\n")
    return "\n".join(blocks)


def to_vtt(segments: Iterable[dict[str, Any]], approximate_times: bool = False) -> str:
    blocks = ["WEBVTT\n"]
    for row in _clean_rows(segments):
        voice = f"<v {_vtt_escape(_cue_text(row['speaker']))}>" if "speaker" in row else ""
        for start, end, lines in _cues(_cue_text(row["text"]), row["start"], row["end"], share_time=not approximate_times):
            body = "\n".join(_vtt_escape(line) for line in lines)
            if voice:
                body = f"{voice}{body}</v>"
            blocks.append(f"{_clock(start, '.')} --> {_clock(end, '.')}\n{body}\n")
    return "\n".join(blocks)


def _json_row(row: dict[str, Any]) -> dict[str, Any]:
    out = {"start": row["start"], "end": row["end"], "text": row["text"]}
    if "speaker" in row:
        out["speaker"] = row["speaker"]
    return out


def to_json(segments: Iterable[dict[str, Any]]) -> str:
    rows = [_json_row(row) for row in _clean_rows(segments)]
    return json.dumps(rows, indent=2, ensure_ascii=False) + "\n"


def with_speaker_names(segments: Iterable[dict[str, Any]], names: Mapping[str, str]) -> list[dict[str, Any]]:
    """The segments with the names a person gave to the speaker labels."""
    return [{**row, "speaker": names[row["speaker"]]} if names.get(row.get("speaker") or "") else dict(row)
            for row in segments]


# A reading document joins a speaker's consecutive segments, with a new paragraph and time at least this often.
PARAGRAPH_SECONDS = 60.0


def _paragraphs(segments: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """{"start", "speaker", "text"} blocks for Markdown and Word."""
    blocks: list[dict[str, Any]] = []
    for row in _clean_rows(segments):
        text, speaker = _one_line(row["text"]), _one_line(row.get("speaker") or "")
        last = blocks[-1] if blocks else None
        start = row["start"] if row["end"] else None  # None: a transcript without times keeps its own lines
        if start is not None and last and last["speaker"] == speaker and last["start"] is not None \
                and start - last["start"] < PARAGRAPH_SECONDS:
            last["text"] += f" {text}"
        else:
            blocks.append({"start": start, "speaker": speaker, "text": text})
    return blocks


def short_clock(seconds: float) -> str:
    return _clock(seconds, ".").split(".")[0]


_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~&])")
_MD_LINE_START = re.compile(r"^(\d+)([.)])|^([-+=])")


def _md(value: str) -> str:
    """Escape Markdown and HTML so spoken text is shown as it was said."""
    text = _MD_SPECIAL.sub(r"\\\1", value)
    return _MD_LINE_START.sub(lambda m: f"{m[1]}\\{m[2]}" if m[1] else f"\\{m[3]}", text)


def _document_blocks(title: str, files: list[tuple[str | None, list[dict[str, Any]], str | None]]) -> list[tuple[str, Any]]:
    """The one outline both document formats write: ("title" | "heading" | "note" | "speech", content)."""
    blocks: list[tuple[str, Any]] = [("title", _one_line(title) or "Transcript")]
    for heading, segments, note in files:
        if heading:
            blocks.append(("heading", heading))
        paragraphs = _paragraphs(segments)
        if note or not paragraphs:
            blocks.append(("note", note or "No speech was detected."))
        blocks.extend(("speech", paragraph) for paragraph in paragraphs)
    return blocks


def _markdown(blocks: list[tuple[str, Any]]) -> str:
    out = []
    for kind, content in blocks:
        if kind == "speech":
            head = [f"**{_md(content['speaker'])}**"] if content["speaker"] else []
            if content["start"] is not None:
                head.append(f"`{short_clock(content['start'])}`")
            out.append("\n\n".join(filter(None, [" ".join(head), _md(content["text"])])))
        else:
            out.append({"title": "# {}", "heading": "## {}", "note": "*{}*"}[kind].format(_md(content)))
    return "\n\n".join(out) + "\n"


def _word(blocks: list[tuple[str, Any]]) -> bytes:
    paragraphs = []
    for kind, content in blocks:
        if kind == "speech":
            label = [(content["speaker"] + "  ", "SpeakerName")] if content["speaker"] else []
            if content["start"] is not None:
                label.append((short_clock(content["start"]), "Timestamp"))
            if label:
                paragraphs.append(Paragraph("SpeakerLine", label))
            paragraphs.append(Paragraph("Normal", [(content["text"], None)]))
        else:
            style = {"title": "Title", "heading": "Heading1", "note": "Note"}[kind]
            paragraphs.append(Paragraph(style, [(content, None)]))
    return build_docx(paragraphs, title=blocks[0][1])


_DOCUMENTS = {"md": _markdown, "docx": _word}
_RENDERERS = {"txt": to_txt, "srt": to_srt, "vtt": to_vtt, "json": to_json}


CANCELLED_NOTE = "The transcription was cancelled, so this transcript may be incomplete."


def audio_note(info: Mapping[str, Any] | None) -> str | None:
    """The notes about the audio that a Word or Markdown export carries: damage, and fixed-time cuts."""
    info = info or {}
    return " ".join(note for note in (info.get("audio_damaged"), info.get("silence_fallback")) if note) or None


def render(segments: Iterable[dict[str, Any]], fmt: str, *, title: str = "Transcript", cancelled: bool = False,
           approximate_times: bool = False, damaged: str | None = None) -> str | bytes:
    """Render one transcript: text, or bytes for docx. md and docx carry the title, and say when the job was cancelled
    or, with `damaged`, that part of the recording could not be read.
    Raises ValueError for an unknown format."""
    if fmt in _DOCUMENTS:
        note = " ".join(filter(None, [damaged, CANCELLED_NOTE if cancelled else None])) or None
        return _DOCUMENTS[fmt](_document_blocks(title, [(None, list(segments), note)]))
    if fmt not in _RENDERERS:
        raise ValueError(f"format must be one of: {', '.join(EXPORT_FORMATS)}")
    rows = list(segments)
    if fmt in ("srt", "vtt") and untimed(rows):
        raise ValueError("This transcript has no timestamps, so it cannot be saved as subtitles. Use txt, md, docx or json.")
    if fmt in ("srt", "vtt"):
        return _RENDERERS[fmt](rows, approximate_times)
    return _RENDERERS[fmt](rows)


def untimed(segments: Iterable[dict[str, Any]]) -> bool:
    """A transcript imported from plain text: no row has a time."""
    rows = _clean_rows(segments)
    return bool(rows) and not any(row["end"] for row in rows)


def render_bytes(segments: Iterable[dict[str, Any]], fmt: str, *, title: str = "Transcript",
                 approximate_times: bool = False, damaged: str | None = None) -> bytes:
    """render(), as the bytes of the file to write."""
    body = render(segments, fmt, title=title, approximate_times=approximate_times, damaged=damaged)
    return body if isinstance(body, bytes) else body.encode("utf-8")


def render_batch(files: list[dict[str, Any]], fmt: str, *, batch_id: str, exported_at: str) -> str | bytes:
    """Render a batch's job dictionaries, with the saved speaker names of each file applied."""
    files = [{**item, "segments": with_speaker_names(item.get("segments") or [], item.get("speaker_names") or {})}
             for item in files]
    if fmt == "txt":
        return batch_text(files)
    if fmt == "json":
        return batch_json(batch_id, exported_at, files)
    if fmt not in _DOCUMENTS:
        raise ValueError(f"format must be one of: {', '.join(BATCH_EXPORT_FORMATS)}")
    sections = [(_one_line(item.get("filename") or "audio") or "audio", item["segments"],
                 f"Error: {_one_line(item['error'])}" if item.get("error") else
                 audio_note(item.get("info")) if item.get("status") == "completed"
                 else _one_line(item.get("status")).capitalize())
                for item in files]
    return _DOCUMENTS[fmt](_document_blocks("Batch transcripts", sections))


def batch_text(files: list[dict[str, Any]]) -> str:
    """Plain text for a batch: one headed section per file, in submission order."""
    sections = []
    for item in files:
        name = _one_line(item.get("filename") or "audio") or "audio"
        header = f"== {name} ({_one_line(item.get('status'))}) =="
        body = to_txt(item.get("segments") or []).rstrip("\n")
        if item.get("error"):
            body = f"Error: {_one_line(item['error'])}"
        sections.append(f"{header}\n{body}\n")
    return "\n".join(sections)


def batch_json(batch_id: str, exported_at: str, files: list[dict[str, Any]]) -> str:
    payload = {
        "format": BATCH_FORMAT_NAME,
        "version": 1,
        "batch_id": batch_id,
        "exported_at": exported_at,
        "files": [
            {"filename": item.get("filename"), "status": item.get("status"), "error": item.get("error"),
             "info": item.get("info"),
             "segments": [_json_row(r) for r in _clean_rows(item.get("segments") or [])]}
            for item in files
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
