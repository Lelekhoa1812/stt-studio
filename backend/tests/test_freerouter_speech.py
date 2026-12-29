"""FreeRouter cloud speech-to-text: long audio goes up in pieces, times are approximate, and no key leaks."""
import io
import wave

import numpy as np
import pytest

from backend import runtimes
from backend.runtimes import FreeRouterSpeechAdapter

SAMPLE_RATE = 16000
KEY = "sk-fr-speech-test-key"


def _audio(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)


def _wav_pieces(calls):
    return [wave.open(io.BytesIO(body), "rb") for _, body, _ in calls]


class Gateway:
    """Replaces the HTTP call. Each reply is the text for the next piece, in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []  # (model, wav bytes, language)

    def __call__(self, model, body, language, key):
        assert key == KEY
        self.calls.append((model, body, language))
        return {"text": self.replies.pop(0), "language": "en", "duration": 0}


def test_long_audio_goes_up_in_pieces_and_the_text_is_joined_in_order():
    gateway = Gateway(["first part.", "second part.", "last bit."])
    adapter = FreeRouterSpeechAdapter(post=gateway, key=lambda: KEY)
    instance = adapter.load("fish/transcribe-2-pro", "int8")
    rows, meta = adapter.transcribe(instance, _audio(250.0), language="en", beam_size=1, vad_filter=False,
                                    initial_prompt=None)

    assert [(row["start"], row["end"], row["text"]) for row in rows] == [
        (0.0, 100.0, "first part."), (100.0, 200.0, "second part."), (200.0, 250.0, "last bit.")]
    assert [model for model, _, _ in gateway.calls] == ["fish/transcribe-2-pro"] * 3
    assert all(len(body) <= 4 * 1024 * 1024 for _, body, _ in gateway.calls)
    assert [piece.getnframes() for piece in _wav_pieces(gateway.calls)] == [1600000, 1600000, 800000]
    assert meta["approximate_times"] is True and meta["duration"] == pytest.approx(250.0)


def test_a_silent_piece_is_skipped_and_empty_text_is_not_a_row():
    gateway = Gateway(["hello.", "", "bye."])
    adapter = FreeRouterSpeechAdapter(post=gateway, key=lambda: KEY)
    rows, _ = adapter.transcribe(adapter.load("elevenlabs/scribe_v2", "int8"), _audio(250.0), language=None,
                                 beam_size=1, vad_filter=False, initial_prompt=None)
    assert [row["text"] for row in rows] == ["hello.", "bye."]


def test_cancelling_between_pieces_stops_before_the_next_upload():
    gateway = Gateway(["one.", "two.", "three."])
    adapter = FreeRouterSpeechAdapter(post=gateway, key=lambda: KEY)

    class Stop(Exception):
        pass

    class Control:
        def check(self):
            if len(gateway.calls) >= 1:
                raise Stop

    with pytest.raises(Stop):
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(250.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None, control=Control())
    assert len(gateway.calls) == 1


def test_no_key_is_a_clear_refusal_that_names_the_variable_only():
    adapter = FreeRouterSpeechAdapter(post=lambda *a: pytest.fail("no call without a key"), key=lambda: None)
    with pytest.raises(runtimes.CloudSpeechError) as info:
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(5.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None)
    assert "FREEROUTER_API_KEY" in str(info.value) and KEY not in str(info.value)


def test_a_refused_key_is_reported_without_the_key_or_the_body():
    def refused(model, body, language, key):
        raise runtimes.CloudSpeechError(401, f"FreeRouter refused the key (HTTP 401)")

    adapter = FreeRouterSpeechAdapter(post=refused, key=lambda: KEY)
    with pytest.raises(runtimes.CloudSpeechError) as info:
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(5.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None)
    assert "HTTP 401" in str(info.value) and KEY not in str(info.value)


def test_nothing_is_downloaded_for_a_hosted_model():
    adapter = FreeRouterSpeechAdapter(post=Gateway([]), key=lambda: KEY)
    assert adapter.missing("fish/transcribe-2-pro") is False
    adapter.download("fish/transcribe-2-pro")  # must not raise or fetch anything
