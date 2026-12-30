"""Signs that a transcript may be wrong: an unsure language guess, a long stretch of speech with hardly any text,
words repeating in a loop, or lines Whisper probably made up from silence or noise.

The thresholds were set from real tiny-model output on synthetic speech, silence, noise and tones (see
backend/README.md). The warnings are hints to check by ear, and stay quiet rather than guess.
"""
from __future__ import annotations

import re
import zlib
from typing import Any

from backend.model_catalog import MLX_LANGUAGE_NAMES

# Whisper gave clear speech 0.8 or more in testing. Below this the guess is close to a coin toss between languages.
UNSURE_LANGUAGE_PROBABILITY = 0.6
WINDOW_SECONDS = 20.0      # measured in speech, so silence and pauses never count against the text
MIN_SPEECH_SECONDS = 15.0  # shorter recordings are not judged
MIN_CHARS_PER_SECOND = 2.0  # ordinary speech is 10 to 17; slow speech and singing were still above 4
MAX_STRETCHES = 5
_SAMPLE_RATE = 16000
# Loops. Speech ("no no no no"), refrains and lists stay well under these; Whisper's loops run far past them.
MIN_WORD_REPEATS = 12        # one word over and over
MIN_PHRASE_REPEATS = 5       # a phrase or whole line over and over...
MIN_PHRASE_WORDS = 18        # ...covering at least this many words
MAX_PHRASE_WORDS = 30
LOOP_BYTES, LOOP_COMPRESSION = 150, 3.0  # for loops without spaces between words; ordinary text compresses under 2.5
# On silence and noise the tiny model gave no_speech_prob 0.94 or more, or avg_logprob below -2.7. Speech, including
# speech under heavy noise, stayed at 0.30 or less and -0.6 or more.
NO_SPEECH_PROBABILITY, NO_SPEECH_LOGPROB = 0.85, -0.5
VERY_LOW_LOGPROB = -1.5


def _characters(text: str) -> int:
    """Letters and digits. One Chinese, Japanese or Thai character carries about as much as three Latin letters."""
    return sum(3 if "\u0e00" <= c <= "\u0e7f" or "\u3040" <= c <= "\u9fff" else 1 for c in text if c.isalnum())


WHISPER_CHUNK_SECONDS = 30.0  # faster-whisper's default window; batched VAD uses it as max speech


def whisper_vad_options(*, batched: bool = False):
    """The same Silero settings faster-whisper uses for this job, so warnings count the speech the model heard."""
    from faster_whisper.vad import VadOptions

    if batched:
        return VadOptions(max_speech_duration_s=WHISPER_CHUNK_SECONDS, min_silence_duration_ms=160)
    return VadOptions()


def _speech_spans(audio: Any, *, batched: bool = False) -> list[tuple[float, float]]:
    from faster_whisper.vad import get_speech_timestamps

    options = whisper_vad_options(batched=batched)
    return [(s["start"] / _SAMPLE_RATE, s["end"] / _SAMPLE_RATE) for s in get_speech_timestamps(audio, options)]


def sparse_stretches(audio: Any, rows: list[dict[str, Any]], spans: list[tuple[float, float]] | None = None) -> list[tuple[float, float]]:
    """(start, end) of stretches where the speech heard has far fewer characters than speech should give."""
    spans = _speech_spans(audio) if spans is None else spans
    total = sum(end - start for start, end in spans)
    if total < MIN_SPEECH_SECONDS:
        return []

    def spoken_before(moment: float) -> float:
        return sum(max(0.0, min(moment, end) - start) for start, end in spans)

    def moment_of(spoken: float, *, closing: bool = False) -> float:
        for start, end in spans:
            if spoken < end - start or (closing and spoken <= end - start):
                return start + spoken
            spoken -= end - start
        return spans[-1][1]

    # Each line's characters are spread evenly over the speech between its start and end.
    lines = []
    for row in rows:
        first, last = spoken_before(float(row["start"])), spoken_before(float(row["end"]))
        lines.append((first, max(last, first + 0.001), _characters(str(row.get("text") or ""))))
    window = min(WINDOW_SECONDS, total)
    starts = [float(step) for step in range(0, int(total - window) + 1, 2)] + [total - window]
    found: list[tuple[float, float]] = []
    for low in starts:
        high = low + window
        count = sum(chars * max(0.0, min(high, last) - max(low, first)) / (last - first) for first, last, chars in lines)
        if count < MIN_CHARS_PER_SECOND * window:
            if found and low <= found[-1][1]:
                found[-1] = (found[-1][0], high)
            else:
                found.append((low, high))
    return [(round(moment_of(low), 1), round(moment_of(high, closing=True), 1)) for low, high in found][:MAX_STRETCHES]


def _merged(found: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Overlapping or touching (first, last) line numbers joined."""
    joined: list[tuple[int, int]] = []
    for first, last in sorted(found):
        if joined and first <= joined[-1][1] + 1:
            joined[-1] = (joined[-1][0], max(joined[-1][1], last))
        else:
            joined.append((first, last))
    return joined


def _repeated_lines(texts: list[str]) -> list[tuple[int, int]]:
    """(first, last) line numbers of each loop, whether it repeats inside one line or across many."""
    words: list[str] = []
    lines: list[int] = []
    found: list[tuple[int, int]] = []
    for number, text in enumerate(texts):
        for word in re.findall(r"\w+", text.lower()):
            words.append(word)
            lines.append(number)
        raw = text.encode("utf-8", "replace")
        if len(raw) >= LOOP_BYTES and len(raw) / len(zlib.compress(raw)) > LOOP_COMPRESSION:
            found.append((number, number))
    for size in range(1, MAX_PHRASE_WORDS + 1):
        run = 0  # words in a row equal to the word one phrase earlier
        for position in range(size, len(words) + 1):
            if position < len(words) and words[position] == words[position - size]:
                run += 1
                continue
            span = run + size
            enough = (span >= MIN_WORD_REPEATS if size == 1
                      else span // size >= MIN_PHRASE_REPEATS and span >= MIN_PHRASE_WORDS)
            if run and enough:
                found.append((lines[position - span], lines[position - 1]))
            run = 0
    return _merged(found)


def _doubtful(row: dict[str, Any]) -> bool:
    logprob, silence = row.get("avg_logprob"), row.get("no_speech_prob")
    if not isinstance(logprob, (int, float)) or not any(c.isalnum() for c in str(row.get("text") or "")):
        return False
    if logprob < VERY_LOW_LOGPROB:
        return True
    return isinstance(silence, (int, float)) and silence >= NO_SPEECH_PROBABILITY and logprob < NO_SPEECH_LOGPROB


def invented_text(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Warnings for text that may not have been said: loops first, then lines the model itself doubted."""
    loops = _repeated_lines([str(row.get("text") or "") for row in rows])
    looped = {number for first, last in loops for number in range(first, last + 1)}
    doubts = _merged([(n, n) for n, row in enumerate(rows) if n not in looped and _doubtful(row)])
    warnings = []
    for code, groups, what in (
            ("repeated_text", loops, "The same words repeat over and over"),
            ("doubtful_text", doubts, "There may be text nobody said (silence or noise)")):
        for first, last in groups[:MAX_STRETCHES]:
            start, end = float(rows[first]["start"]), float(rows[last]["end"])
            warnings.append({"code": code, "start": start, "end": end,
                             "message": f"{what} between {_clock(start)} and {_clock(end)}. The model can make up or "
                                        "loop text; this is only a hint, so listen to that part to check."})
    return warnings


def _clock(seconds: float) -> str:
    seconds = int(seconds)
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f"{hours}:{minutes:02d}:{seconds % 60:02d}" if hours else f"{minutes}:{seconds % 60:02d}"


APPROXIMATE_TIMES_WARNING = {
    "code": "approximate_times",
    "message": "Times are approximate: this model gives none, so each line takes the times of the speech between "
               "pauses that it was made from. Check them by ear before using them as subtitles.",
}


def warnings_for(requested_language: str | None, info: dict[str, Any], sparse: list[tuple[float, float]],
                 heard_speech: bool = True, rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The warnings stored in a job's info. Each carries the message the web app and the command line show."""
    warnings: list[dict[str, Any]] = []
    language, probability = info.get("language"), info.get("language_probability")
    # Without speech (silence, music) a low probability says nothing, so it is not reported.
    if (requested_language is None and heard_speech and language and isinstance(probability, (int, float))
            and probability < UNSURE_LANGUAGE_PROBABILITY):
        name = MLX_LANGUAGE_NAMES.get(language, language)
        warnings.append({"code": "uncertain_language", "language": language, "probability": round(probability, 2),
                         "message": f"The language is uncertain: the best guess was {name} ({probability:.0%}). "
                                    "Choose the language and transcribe again if the text looks wrong."})
    for start, end in sparse:
        warnings.append({"code": "sparse_text", "start": start, "end": end,
                         "message": f"Very little text for the speech between {_clock(start)} and {_clock(end)}. "
                                    "Words may be missing: listen to that part, or try a larger model."})
    return warnings + invented_text(rows or [])


def quality_warnings(spoken_language: str | None, info: dict[str, Any], control: Any, rows: list[dict[str, Any]],
                     approximate_times: bool) -> list[dict[str, Any]]:
    """Every doubt about one finished transcript, for saved jobs and for the OpenAI-compatible routes alike."""
    heard = control.heard_speech and any(row.get("text") for row in rows)
    warnings = warnings_for(spoken_language, info, control.sparse, heard, rows)
    if rows and approximate_times:
        warnings = [*warnings, APPROXIMATE_TIMES_WARNING]
    return warnings
