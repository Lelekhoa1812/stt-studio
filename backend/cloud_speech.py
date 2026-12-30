"""Speech-to-text hosted by FreeRouter (Fish Audio and ElevenLabs), opt-in and never the default.

The gateway returns plain text and accepts 4 MiB per upload, so long audio is cut into pieces of about
100 seconds. Each piece is sent as 16-bit mono WAV (3.2 MB) and the text is joined in order. The times
are therefore approximate: one row per piece, the same way the Qwen runtime labels its times.
"""
from __future__ import annotations

import io
import json
import uuid
import wave
from typing import Any, Callable

import numpy as np

from backend import nim

RUNTIME_ID = "freerouter-cloud"
HOSTED_FAMILY = "FreeRouter hosted speech"
HOSTED_NOTE = "Sent through the FreeRouter gateway; nothing is downloaded. Audio leaves this Mac for the provider."
# The gateway's explicit model IDs. The publisher is the company that runs the model.
HOSTED_MODELS = (
    {"id": "fish/transcribe-2-pro", "label": "Fish Transcribe 2 Pro", "publisher": "Fish Audio",
     "publisher_url": "https://fish.audio"},
    {"id": "elevenlabs/scribe_v2", "label": "ElevenLabs Scribe v2", "publisher": "ElevenLabs",
     "publisher_url": "https://elevenlabs.io", "capabilities": {"languageHint": "codes"}},  # honours the language field
)
MODELS = tuple(hosted["id"] for hosted in HOSTED_MODELS)
SAMPLE_RATE = 16000
PIECE_SECONDS = 100.0  # 16 kHz 16-bit mono is 3.2 MB per piece, under the gateway's 4 MiB limit
TIMEOUT_SECONDS = 300
CUT_SEARCH_SECONDS = 30.0  # how far before the limit a pause is looked for
CUT_QUIET_SECONDS = 0.2  # about the length of a pause between words or sentences in fluent speech
KEY_VARIABLE = "FREEROUTER_API_KEY"
NO_KEY_REASON = "Cloud transcription needs a FreeRouter key. Add FREEROUTER_API_KEY to .env or the environment to use it."


class CloudSpeechError(RuntimeError):
    """A readable failure. It names the status and the key variable at most, never the key or the reply body."""

    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status


def _wav(samples: np.ndarray) -> bytes:
    clipped = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2").tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(pcm)
    return buffer.getvalue()


def _multipart(fields: dict[str, str], filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n".encode())
    parts.append(data)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def post_transcription(model: str, body: bytes, language: str | None, key: str) -> dict[str, Any]:
    """One upload to the gateway's /v1/audio/transcriptions. The only function that touches the network."""
    import urllib.error
    import urllib.request

    fields = {"model": model}
    if language:
        fields["language"] = language
    payload, content_type = _multipart(fields, "piece.wav", body)
    request = urllib.request.Request(nim.freerouter_base() + "/audio/transcriptions", data=payload, method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": content_type,
                                              "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(4 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise CloudSpeechError(exc.code, f"FreeRouter refused the transcription (HTTP {exc.code})") from None
    except (urllib.error.URLError, OSError) as exc:
        raise CloudSpeechError(None, "Could not reach FreeRouter. Check that the gateway is running.") from exc
    try:
        reply = json.loads(raw)
    except ValueError:
        raise CloudSpeechError(None, "FreeRouter returned a reply that could not be read") from None
    if not isinstance(reply, dict):
        raise CloudSpeechError(None, "FreeRouter returned a reply that could not be read")
    return reply


def _default_key() -> str | None:
    keys = nim.configured_keys(nim.FREEROUTER)
    return keys[0][1] if keys else None


def _quietest_cut(audio: Any, limit: int) -> int:
    """The sample to end a piece at: the middle of the quietest short stretch shortly before `limit`, so a word is not
    split across two uploads. `limit` itself when it is as quiet as anywhere."""
    width, step = int(CUT_QUIET_SECONDS * SAMPLE_RATE), SAMPLE_RATE // 50
    starts = range(limit - width, max(0, limit - int(CUT_SEARCH_SECONDS * SAMPLE_RATE)), -step)  # latest first
    best = min(starts, key=lambda start: float(np.square(audio[start:start + width]).mean()))
    loudness = float(np.square(audio[best:best + width]).mean())
    return limit if float(np.square(audio[limit - width:limit]).mean()) <= loudness else best + width // 2


def _pieces(audio: Any) -> list[tuple[int, int]]:
    """(first, past-last) samples of each upload, none longer than PIECE_SECONDS."""
    total, limit = len(audio), int(PIECE_SECONDS * SAMPLE_RATE)
    pieces, begin = [], 0
    while total - begin > limit:
        end = _quietest_cut(audio, begin + limit)
        pieces.append((begin, end))
        begin = end
    return [*pieces, (begin, total)]


class _Hosted:
    """What the manager caches for a hosted model: nothing local to load."""

    approximate_times = True
    long_audio_windows = False
    uses_prompt = False
    language_hint = "auto"

    def __init__(self, model: str):
        self.model = model
        self.repository = model


def configured() -> bool:
    """True when a FreeRouter key is available. The app refuses hosted models without one, before any upload."""
    return bool(_default_key())


class FreeRouterSpeechAdapter:
    runtime_id = RUNTIME_ID
    device = "cloud"

    def __init__(self, post: Callable[[str, bytes, str | None, str], dict[str, Any]] = post_transcription,
                 key: Callable[[], str | None] = _default_key):
        self.post = post
        self.key = key

    def download(self, model: str) -> None:
        del model  # hosted models have nothing to download

    def warmup(self, instance: _Hosted) -> None:
        del instance  # nothing to warm: the provider is already running

    def missing(self, model: str) -> bool:
        del model
        return False

    def load(self, model: str, compute_type: str) -> _Hosted:
        del compute_type  # the gateway chooses the precision
        if model not in MODELS:
            raise ValueError(f"Not a FreeRouter speech model: {model}")
        return _Hosted(model)

    def transcribe(self, instance: _Hosted, audio: Any, *, language: str | None, beam_size: int,
                   vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   control: Any = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        del beam_size, vad_filter, initial_prompt, task  # local decoding controls do not apply to hosted models
        key = self.key()
        if not key:
            raise CloudSpeechError(None, NO_KEY_REASON)
        total = len(audio) / SAMPLE_RATE
        rows: list[dict[str, Any]] = []
        reported = None
        for begin, past in _pieces(audio):
            if control is not None:
                control.check()
            start = begin / SAMPLE_RATE
            end = past / SAMPLE_RATE
            reply = self.post(instance.model, _wav(audio[begin:past]), language, key)
            reported = reply.get("language") or reported
            text = str(reply.get("text") or "").strip()
            if text:
                row = {"start": round(start, 3), "end": round(end, 3), "text": text}
                rows.append(row)
                if control is not None:
                    control.report(row, total)  # kept on the job now, so a later failure or cancel keeps it
            if control is not None:
                control.finish_part()
        if control is not None:
            control.check()
        metadata = {"language": language or reported, "language_probability": None, "duration": total,
                    "approximate_times": True}
        return rows, metadata
