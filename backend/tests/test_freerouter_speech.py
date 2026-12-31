"""FreeRouter cloud speech-to-text: long audio goes up in pieces, times are approximate, and no key leaks."""
import io
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import cloud_speech
from backend.app import create_app
from backend.cloud_speech import CloudSpeechError, FreeRouterSpeechAdapter
from backend.job_store import JobCancelled, JobControl
from backend.runtimes import ModelManager
from backend.tests.test_model_controls import _media_tools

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


def _piece_times(audio):
    adapter = FreeRouterSpeechAdapter(post=lambda *_: {"text": "word"}, key=lambda: "k")
    rows, _ = adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), audio, language=None,
                                 beam_size=1, vad_filter=False, initial_prompt=None)
    return [(row["start"], row["end"]) for row in rows]


def _talking(seconds: float, *pauses: tuple[float, float]) -> np.ndarray:
    """A loud tone standing in for speech, silent during each (start, length) pause."""
    audio = (0.5 * np.sin(2 * np.pi * 220 * np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE)).astype(np.float32)
    for start, length in pauses:
        audio[int(start * SAMPLE_RATE):int((start + length) * SAMPLE_RATE)] = 0
    return audio


def test_a_piece_ends_in_a_short_pause_before_the_limit_not_in_the_middle_of_a_word():
    rows = _piece_times(_talking(130, (96.0, 0.2), (110.0, 0.2)))
    assert len(rows) == 2 and 96.0 < rows[0][1] < 96.2, rows
    assert rows[1] == (rows[0][1], 130.0)


def test_no_piece_is_ever_longer_than_the_limit_and_nothing_is_left_out():
    rows = _piece_times(_talking(430, (75.0, 0.2), (171.0, 0.2), (399.0, 0.2)))
    assert rows[0][0] == 0.0 and rows[-1][1] == 430.0
    assert all(round(end - start, 3) <= cloud_speech.PIECE_SECONDS for start, end in rows)
    assert all(before[1] == after[0] for before, after in zip(rows, rows[1:]))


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

        def report(self, row, duration):
            pass

        def finish_part(self):
            pass

    with pytest.raises(Stop):
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(250.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None, control=Control())
    assert len(gateway.calls) == 1


def test_no_key_is_a_clear_refusal_that_names_the_variable_only():
    adapter = FreeRouterSpeechAdapter(post=lambda *a: pytest.fail("no call without a key"), key=lambda: None)
    with pytest.raises(CloudSpeechError) as info:
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(5.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None)
    assert "FREEROUTER_API_KEY" in str(info.value) and KEY not in str(info.value)


def test_a_refused_key_is_reported_without_the_key_or_the_body():
    def refused(model, body, language, key):
        raise CloudSpeechError(401, "FreeRouter refused the key (HTTP 401)")

    adapter = FreeRouterSpeechAdapter(post=refused, key=lambda: KEY)
    with pytest.raises(CloudSpeechError) as info:
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(5.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None)
    assert "HTTP 401" in str(info.value) and KEY not in str(info.value)


def test_nothing_is_downloaded_for_a_hosted_model():
    adapter = FreeRouterSpeechAdapter(post=Gateway([]), key=lambda: KEY)
    assert adapter.missing("fish/transcribe-2-pro") is False
    adapter.download("fish/transcribe-2-pro")  # must not raise or fetch anything


# Through the app: hosted models are listed like any other model, need no download, and refuse a missing key.
FISH = "fish/transcribe-2-pro"


def _await_job(client, job_id, timeout=30.0):
    """Poll until the job finishes. The fake gateway returns at once, so 30 seconds is a generous ceiling.

    The shared helper gives up after 5 seconds; that was too tight once in about 20 runs (root cause not found)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish within {timeout} seconds")


@pytest.fixture
def real_client(data_dir, monkeypatch):
    """The app with its default runtimes, so the hosted adapter is registered exactly as in production."""
    monkeypatch.setattr(app_module, "_require_audio", lambda *a, **k: None)
    return TestClient(create_app(ModelManager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


def test_hosted_models_are_listed_as_freerouter_speech_and_never_as_downloads(real_client):
    client = real_client
    body = client.get("/api/models").json()
    rows = {row["id"]: row for row in body["models"]}
    assert rows[FISH]["runtime"] == "freerouter-cloud" and rows[FISH]["cached"] is False
    assert rows[FISH]["capabilities"]["hosted"] is True and rows[FISH]["capabilities"]["approximateTimes"] is True
    assert rows[FISH]["size"] is None and rows[FISH]["license"] is None
    assert "elevenlabs/scribe_v2" in rows and "freerouter-cloud" in body["runtimes"]
    cache_ids = [entry["id"] for entry in client.get("/api/models/cache").json()["models"]]
    assert FISH not in cache_ids and "elevenlabs/scribe_v2" not in cache_ids


def test_a_hosted_model_is_refused_before_any_upload_when_no_key_is_set(real_client, monkeypatch):
    monkeypatch.setattr(cloud_speech, "_default_key", lambda: None)
    response = real_client.post("/api/jobs", files={"file": ("talk.wav", b"sound")}, data={"model": FISH})
    assert response.status_code == 422
    assert "FREEROUTER_API_KEY" in response.json()["detail"]


def test_a_hosted_job_sends_each_piece_and_labels_the_times_as_approximate(monkeypatch, data_dir):
    sent = []

    def post(model, body, language, key):
        sent.append((model, key))
        return {"text": f"piece {len(sent)}"}

    monkeypatch.setattr(cloud_speech, "_default_key", lambda: "sk-fr-test")
    _media_tools(monkeypatch, duration=250.0)
    adapter = FreeRouterSpeechAdapter(post=post, key=lambda: "sk-fr-test")
    app_client = TestClient(create_app(ModelManager(adapters={"freerouter-cloud": adapter})),
                            base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
    job_id = app_client.post("/api/jobs", files={"file": ("clip.wav", io.BytesIO(b"audio"), "audio/wav")},
                             data={"model": FISH}).json()["id"]
    job = _await_job(app_client, job_id)

    assert job["status"] == "completed" and job["model"] == FISH
    assert sent == [(FISH, "sk-fr-test")] * 3
    assert [segment["text"] for segment in job["segments"]] == ["piece 1", "piece 2", "piece 3"]
    assert "approximate_times" in [warning["code"] for warning in job["info"]["warnings"]]


def test_live_captions_refuse_a_hosted_model_so_no_piece_is_uploaded(real_client, monkeypatch):
    monkeypatch.setattr(cloud_speech, "_default_key", lambda: "sk-fr-test")
    response = real_client.post("/api/live", files={"file": ("piece.wav", b"sound")}, data={"model": FISH})
    assert response.status_code == 422
    assert "local model" in response.json()["detail"]


def test_the_openai_routes_offer_hosted_models_only_once_a_key_is_set(real_client, monkeypatch):
    monkeypatch.setattr(cloud_speech, "_default_key", lambda: None)
    ids = [model["id"] for model in real_client.get("/v1/models").json()["data"]]
    assert FISH not in ids and "elevenlabs/scribe_v2" not in ids
    monkeypatch.setattr(cloud_speech, "_default_key", lambda: "sk-fr-test")
    ids = [model["id"] for model in real_client.get("/v1/models").json()["data"]]
    assert FISH in ids and "elevenlabs/scribe_v2" in ids


def test_an_openai_transcription_with_a_hosted_model_returns_the_joined_text(monkeypatch, data_dir):
    sent = []

    def post(model, body, language, key):
        sent.append(model)
        return {"text": f"part {len(sent)}"}

    monkeypatch.setattr(cloud_speech, "_default_key", lambda: "sk-fr-test")
    _media_tools(monkeypatch, duration=250.0)
    adapter = FreeRouterSpeechAdapter(post=post, key=lambda: "sk-fr-test")
    app_client = TestClient(create_app(ModelManager(adapters={"freerouter-cloud": adapter})),
                            base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
    response = app_client.post("/v1/audio/transcriptions", files={"file": ("clip.wav", b"audio", "audio/wav")},
                               data={"model": FISH, "response_format": "json"})
    assert response.status_code == 200, response.text
    assert response.json()["text"] == "part 1 part 2 part 3"
    assert sent == [FISH] * 3


def test_a_failure_at_piece_three_keeps_the_text_of_the_pieces_already_sent(monkeypatch, data_dir):
    calls = []

    def post(model, body, language, key):
        calls.append(model)
        if len(calls) == 3:
            raise CloudSpeechError(500, "FreeRouter refused the transcription (HTTP 500)")
        return {"text": f"piece {len(calls)}"}

    monkeypatch.setattr(cloud_speech, "_default_key", lambda: "sk-fr-test")
    _media_tools(monkeypatch, duration=500.0)
    adapter = FreeRouterSpeechAdapter(post=post, key=lambda: "sk-fr-test")
    app_client = TestClient(create_app(ModelManager(adapters={"freerouter-cloud": adapter})),
                            base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
    job_id = app_client.post("/api/jobs", files={"file": ("clip.wav", io.BytesIO(b"audio"), "audio/wav")},
                             data={"model": FISH}).json()["id"]
    job = _await_job(app_client, job_id)

    assert len(calls) == 3
    assert job["status"] == "failed"
    assert [segment["text"] for segment in job["segments"]] == ["piece 1", "piece 2"]


def test_cancelling_after_a_piece_keeps_that_piece_and_marks_its_part_finished():
    gateway = Gateway(["one.", "two.", "three."])
    control = JobControl()
    reported, parts = [], []
    control.on_segment = lambda row, duration: reported.append(row)
    control.on_part = lambda: parts.append(True)

    def post_then_cancel(model, body, language, key):
        reply = gateway(model, body, language, key)
        control.cancel()  # the user cancels while the next piece is still to be sent
        return reply

    adapter = FreeRouterSpeechAdapter(post=post_then_cancel, key=lambda: KEY)
    with pytest.raises(JobCancelled):
        adapter.transcribe(adapter.load("fish/transcribe-2-pro", "int8"), _audio(250.0), language=None,
                           beam_size=1, vad_filter=False, initial_prompt=None, control=control)
    assert len(gateway.calls) == 1
    assert [row["text"] for row in reported] == ["one."]
    assert parts == [True]


def test_a_hosted_adapter_works_on_one_part_of_a_long_recording():
    import numpy as np

    from backend.cloud_speech import MODELS, FreeRouterSpeechAdapter
    from backend.job_store import JobControl
    from backend.runtimes import _TimelineControl

    control, saved = JobControl(), []
    control.on_part = lambda: saved.append("part")
    adapter = FreeRouterSpeechAdapter(post=lambda *a: {"text": "hello there"}, key=lambda: "k")
    rows, _meta = adapter.transcribe(adapter.load(MODELS[0], "int8"), np.zeros(32000, dtype=np.float32), language=None,
                                     beam_size=5, vad_filter=True, initial_prompt=None,
                                     control=_TimelineControl(control, 100.0, 200.0))
    assert [row["text"] for row in rows] == ["hello there"]
    assert saved == ["part"]
