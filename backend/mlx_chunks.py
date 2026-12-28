"""Cut a recording at its pauses for MLX models that return text without timestamps (Qwen3-ASR).

Each piece is transcribed on its own and takes the times of the speech inside it, so the times are approximate:
right to the piece, not to the sentence or word. Audio where no speech is heard is not transcribed.
"""
from __future__ import annotations

import re
from typing import Any

SAMPLE_RATE = 16000
MAX_CHUNK_SECONDS = 30.0  # no caption covers more speech than this, even without a pause
MIN_CHUNK_SECONDS = 3.0   # a shorter piece joins the next one, which gives the model more context
MAX_JOINED_PAUSE_SECONDS = 1.5
PADDING_SECONDS = 0.2     # audio kept around the speech so first and last sounds are not clipped
HARD_CUT_OVERLAP_SECONDS = 2.0  # later piece of a 30 s hard cut hears this much of the previous piece
MIN_SILENCE_SECONDS = 0.5  # same as VadOptions min_silence_duration_ms; a shorter gap is a max-duration split


def speech_spans(audio: Any) -> list[tuple[float, float]]:
    """(start, end) seconds of speech, from the voice detector that ships with faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(min_silence_duration_ms=int(MIN_SILENCE_SECONDS * 1000), speech_pad_ms=0,
                         max_speech_duration_s=MAX_CHUNK_SECONDS)
    return [(s["start"] / SAMPLE_RATE, s["end"] / SAMPLE_RATE) for s in get_speech_timestamps(audio, options)]


def plan_chunks(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Join short stretches of speech with their neighbours. Returns the (start, end) of each piece."""
    chunks: list[tuple[float, float]] = []
    for start, end in spans:
        if chunks:
            first, last = chunks[-1]
            if (last - first < MIN_CHUNK_SECONDS and start - last <= MAX_JOINED_PAUSE_SECONDS
                    and end - first <= MAX_CHUNK_SECONDS):
                chunks[-1] = (first, end)
                continue
        chunks.append((start, end))
    return chunks


def padded_samples(chunks: list[tuple[float, float]], index: int, total_samples: int) -> slice:
    """The samples to transcribe for one piece: its speech and a little around it.

    Pause-separated pieces never take a neighbour's speech. A later piece after a gap shorter
    than a pause, as a 30 s VAD split does, starts up to two seconds early so a boundary word
    is heard twice.
    """
    start, end = chunks[index]
    if index and start - chunks[index - 1][1] < MIN_SILENCE_SECONDS:
        low = max(chunks[index - 1][0], start - HARD_CUT_OVERLAP_SECONDS)
    else:
        low = max(start - PADDING_SECONDS, chunks[index - 1][1] if index else 0.0)
    high = min(end + PADDING_SECONDS, chunks[index + 1][0] if index + 1 < len(chunks) else end + PADDING_SECONDS)
    return slice(int(low * SAMPLE_RATE), min(total_samples, int(high * SAMPLE_RATE)))


_WORD = re.compile(r"\S+")
MIN_REPEAT_WORDS = 3  # a shorter match is too easy to hit by chance


def drop_overlap_prefix(previous: str, later: str) -> str:
    """Drop a later caption's opening words when they repeat the previous caption's ending."""
    previous_words = _WORD.findall(previous)
    later_words = list(_WORD.finditer(later))
    limit = min(len(previous_words), max(0, len(later_words) - 1))
    matched = 0
    for count in range(MIN_REPEAT_WORDS, limit + 1):
        left = [word.strip(".,!?;:\"'").lower() for word in previous_words[-count:]]
        right = [later[m.start():m.end()].strip(".,!?;:\"'").lower() for m in later_words[:count]]
        if left == right:
            matched = count
    if not matched:
        return later
    return later[later_words[matched].start():].strip()


def drop_hard_cut_period(previous: str, later: str) -> str:
    """Drop a period the model added because a hard cut ended the audio mid-sentence."""
    if not previous.endswith(".") or previous.endswith(".."):
        return previous
    continued = later.lstrip()
    if continued and continued[0].islower():
        return previous[:-1].rstrip()
    return previous
