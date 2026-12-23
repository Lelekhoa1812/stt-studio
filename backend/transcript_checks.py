"""Signs that a transcript may be wrong: an unsure language guess, or a long stretch of speech with hardly any text.

The thresholds were set from real tiny-model output on synthetic speech, silence, noise and tones (see
backend/README.md). The warnings are hints to check by ear, and stay quiet rather than guess.
"""
from __future__ import annotations

from typing import Any

from backend.model_catalog import MLX_LANGUAGE_NAMES

# Whisper gave clear speech 0.8 or more in testing. Below this the guess is close to a coin toss between languages.
UNSURE_LANGUAGE_PROBABILITY = 0.6
WINDOW_SECONDS = 20.0      # measured in speech, so silence and pauses never count against the text
MIN_SPEECH_SECONDS = 15.0  # shorter recordings are not judged
MIN_CHARS_PER_SECOND = 2.0  # ordinary speech is 10 to 17; slow speech and singing were still above 4
MAX_STRETCHES = 5
_SAMPLE_RATE = 16000


def _characters(text: str) -> int:
    """Letters and digits. One Chinese, Japanese or Thai character carries about as much as three Latin letters."""
    return sum(3 if "\u0e00" <= c <= "\u0e7f" or "\u3040" <= c <= "\u9fff" else 1 for c in text if c.isalnum())


def _speech_spans(audio: Any) -> list[tuple[float, float]]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(min_silence_duration_ms=500, speech_pad_ms=0)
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


def _clock(seconds: float) -> str:
    seconds = int(seconds)
    hours, minutes = seconds // 3600, seconds // 60 % 60
    return f"{hours}:{minutes:02d}:{seconds % 60:02d}" if hours else f"{minutes}:{seconds % 60:02d}"


def warnings_for(requested_language: str | None, info: dict[str, Any], sparse: list[tuple[float, float]],
                 heard_speech: bool = True) -> list[dict[str, Any]]:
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
    return warnings
