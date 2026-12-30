import threading
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend import app as engine
from backend.app import ModelManager, create_app
from test_api import mock_audio_tools


class GatedModel:
    """The first decode waits until the test releases it; later decodes run at once."""

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()
        self.calls = 0

    def transcribe(self, source, **kwargs):
        self.calls += 1
        self.started.set()
        if self.calls == 1:
            self.release.wait(10)
        sample = SimpleNamespace(start=0.25, end=1.5, text=" hello ", avg_logprob=-0.2, no_speech_prob=0.03)
        return iter([sample]), SimpleNamespace(language="en", language_probability=0.98, duration=1.5)


def _client(monkeypatch, model):
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    return TestClient(create_app(ModelManager(lambda *_: model)), base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


def test_a_second_submission_queues_behind_a_running_job_and_both_finish(monkeypatch):
    mock_audio_tools(monkeypatch)
    model = GatedModel()
    with _client(monkeypatch, model) as client:
        first = client.post("/api/jobs", files={"file": ("a.wav", b"sound")})
        assert first.status_code == 202, first.text
        assert model.started.wait(5)
        second = client.post("/api/jobs", files={"file": ("b.wav", b"sound")})
        assert second.status_code == 202, second.text
        second_id = second.json()["id"]
        assert client.get(f"/api/jobs/{second_id}").json()["status"] == "queued"
        model.release.set()
        assert client.get(f"/api/jobs/{first.json()['id']}", params={"wait": 10}).json()["status"] == "completed"
        assert client.get(f"/api/jobs/{second_id}", params={"wait": 10}).json()["status"] == "completed"
    assert model.calls == 2


def test_submissions_are_refused_only_past_the_active_job_cap(monkeypatch):
    mock_audio_tools(monkeypatch)
    model = GatedModel()
    monkeypatch.setattr(engine, "MAX_ACTIVE_JOBS", 2)
    with _client(monkeypatch, model) as client:
        assert client.post("/api/jobs", files={"file": ("a.wav", b"sound")}).status_code == 202
        assert model.started.wait(5)
        assert client.post("/api/jobs", files={"file": ("b.wav", b"sound")}).status_code == 202
        refused = client.post("/api/jobs", files={"file": ("c.wav", b"sound")})
        assert refused.status_code == 429, refused.text
        assert refused.json()["detail"] == "At most 2 transcription job(s) may be active"
        model.release.set()


def test_a_batch_waits_in_the_queue_when_it_has_room_and_is_refused_when_it_does_not(monkeypatch):
    mock_audio_tools(monkeypatch)
    model = GatedModel()
    monkeypatch.setattr(engine, "MAX_ACTIVE_JOBS", 3)
    with _client(monkeypatch, model) as client:
        assert client.post("/api/jobs", files={"file": ("a.wav", b"sound")}).status_code == 202
        assert model.started.wait(5)
        fits = client.post("/api/batches", files=[("files", ("b.wav", b"sound")), ("files", ("c.wav", b"sound"))])
        assert fits.status_code == 202, fits.text
        too_many = client.post("/api/batches", files=[("files", ("d.wav", b"sound")), ("files", ("e.wav", b"sound"))])
        assert too_many.status_code == 429, too_many.text
        assert too_many.json()["detail"] == "At most 3 transcription job(s) may be active"
        model.release.set()
