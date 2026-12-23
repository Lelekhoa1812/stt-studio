"""Cut a recording at its pauses for MLX models that return text without timestamps (Qwen3-ASR).

Each piece is transcribed on its own and takes the times of the speech inside it, so the times are approximate:
right to the piece, not to the sentence or word. Audio where no speech is heard is not transcribed.
"""
from __future__ import annotations

from typing import Any

SAMPLE_RATE = 16000
MAX_CHUNK_SECONDS = 30.0  # no caption covers more speech than this, even without a pause
MIN_CHUNK_SECONDS = 3.0   # a shorter piece joins the next one, which gives the model more context
MAX_JOINED_PAUSE_SECONDS = 1.5
PADDING_SECONDS = 0.2     # audio kept around the speech so first and last sounds are not clipped


def speech_spans(audio: Any) -> list[tuple[float, float]]:
    """(start, end) seconds of speech, from the voice detector that ships with faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(min_silence_duration_ms=500, speech_pad_ms=0, max_speech_duration_s=MAX_CHUNK_SECONDS)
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
    """The samples to transcribe for one piece: its speech and a little around it, never a neighbour's speech."""
    start, end = chunks[index]
    low = max(start - PADDING_SECONDS, chunks[index - 1][1] if index else 0.0)
    high = min(end + PADDING_SECONDS, chunks[index + 1][0] if index + 1 < len(chunks) else end + PADDING_SECONDS)
    return slice(int(low * SAMPLE_RATE), min(total_samples, int(high * SAMPLE_RATE)))
