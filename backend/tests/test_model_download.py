"""A model that is still downloading must not hold up work with models already on disk."""
import subprocess
import threading
import time

import pytest

from backend.app import ModelManager
from backend.job_store import JobCancelled, JobControl


class SlowDownloadAdapter:
    runtime_id = "fake"

    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()
        self.downloads: list[str] = []
        self.on_disk = {"ready"}
        self.error: Exception | None = None

    def download(self, model):
        if model in self.on_disk:
            return
        self.downloads.append(model)
        self.started.set()
        assert self.release.wait(10)
        if self.error:
            raise self.error
        self.on_disk.add(model)

    def load(self, model, compute_type):
        assert model in self.on_disk, "files must be fetched before the load"
        return model

    def warmup(self, instance):
        pass

    def transcribe(self, instance, audio, **options):
        return [{"start": 0.0, "end": 1.0, "text": instance}], {"language": "en", "duration": 1.0}


@pytest.fixture
def sound(tmp_path):
    path = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(path)], check=True)
    return path


def _run(manager, sound, model, control=None):
    rows, _ = manager.transcribe(sound, model=model, compute_type="int8", language=None, beam_size=1,
                                 vad_filter=False, initial_prompt=None, runtime="fake", control=control)
    return rows[0]["text"]


def _background(function, *args):
    outcome: dict = {}

    def run():
        try:
            outcome["value"] = function(*args)
        except BaseException as exc:
            outcome["error"] = exc

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, outcome


def test_a_download_does_not_block_a_loaded_model_and_happens_once(sound):
    adapter = SlowDownloadAdapter()
    manager = ModelManager(adapters={"fake": adapter})
    manager.load("ready", "int8", "fake")
    first, one = _background(_run, manager, sound, "new")
    assert adapter.started.wait(5)
    second, two = _background(manager.load, "new", "int8", "fake")

    started = time.monotonic()
    assert _run(manager, sound, "ready") == "ready"
    assert time.monotonic() - started < 5
    assert manager.downloading("new") and not manager.downloading("ready")
    # Nothing is evicted until the new files are there.
    assert [entry["model"] for entry in manager.snapshot()] == ["ready"]
    with manager.exclusive():
        pass

    adapter.release.set()
    first.join(5)
    second.join(5)
    assert one == {"value": "new"} and two["value"]["warmup"] == "complete"
    assert adapter.downloads == ["new"]
    assert [entry["model"] for entry in manager.snapshot()] == ["new"]
    assert not manager.downloading("new")


def test_a_cancelled_job_stops_waiting_for_the_download(sound):
    adapter = SlowDownloadAdapter()
    manager = ModelManager(adapters={"fake": adapter})
    control = JobControl()
    thread, outcome = _background(_run, manager, sound, "new", control)
    assert adapter.started.wait(5)
    control.cancel()
    thread.join(5)
    assert isinstance(outcome["error"], JobCancelled)
    assert manager.downloading("new")
    adapter.release.set()
    assert _run(manager, sound, "new") == "new"
    assert adapter.downloads == ["new"]


def test_a_failed_download_is_reported_and_can_be_retried(sound):
    adapter = SlowDownloadAdapter()
    adapter.release.set()
    adapter.error = OSError("no network")
    manager = ModelManager(adapters={"fake": adapter})
    with pytest.raises(OSError, match="no network"):
        _run(manager, sound, "new")
    adapter.error = None
    assert _run(manager, sound, "new") == "new"
    assert adapter.downloads == ["new", "new"]


def _silent_wav() -> bytes:
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * 16000)
    return buffer.getvalue()


def test_a_queued_job_with_a_model_on_disk_does_not_wait_for_another_download(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import app as engine

    release = threading.Event()

    class Models(engine.ModelManager):
        def needs_download(self, model, runtime="faster-whisper"):
            return model == "base" and not release.is_set()

        def fetch(self, model, compute_type, runtime, control=None):
            release.wait(10)

        def transcribe(self, path, **kwargs):
            return [{"start": 0.0, "end": 1.0, "text": kwargs["model"]}], {"duration": 1.0, "language": "en"}

    monkeypatch.setenv("WHISPER_UI_DIR", "")
    monkeypatch.setattr(engine, "MAX_ACTIVE_JOBS", 2)
    with TestClient(engine.create_app(Models()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        def submit(model):
            reply = client.post("/api/jobs", files={"file": ("a.wav", _silent_wav())}, data={"model": model})
            assert reply.status_code in (200, 201, 202), reply.text
            return reply.json()["id"]

        def status(job_id, wait=0):
            return client.get(f"/api/jobs/{job_id}", params={"wait": wait}).json()["status"]

        waiting, ready = submit("base"), submit("tiny")
        assert status(ready, 10) == "completed"
        assert status(waiting) == "queued"
        release.set()
        assert status(waiting, 10) == "completed"


def test_a_job_cancelled_during_its_download_is_not_transcribed_when_the_download_finishes(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import app as engine

    release = threading.Event()
    transcribed: list[str] = []

    class Models(engine.ModelManager):
        def needs_download(self, model, runtime="faster-whisper"):
            return model == "base" and not release.is_set()

        def fetch(self, model, compute_type, runtime, control=None):
            release.wait(10)  # the download keeps running after the job is cancelled

        def transcribe(self, path, **kwargs):
            transcribed.append(kwargs["model"])
            return [{"start": 0.0, "end": 1.0, "text": kwargs["model"]}], {"duration": 1.0, "language": "en"}

    monkeypatch.setenv("WHISPER_UI_DIR", "")
    with TestClient(engine.create_app(Models()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        reply = client.post("/api/jobs", files={"file": ("a.wav", _silent_wav())}, data={"model": "base"})
        assert reply.status_code in (200, 201, 202), reply.text
        job_id = reply.json()["id"]
        cancelled = client.post(f"/api/jobs/{job_id}/cancel")
        assert cancelled.status_code == 200, cancelled.text

        release.set()  # the download now finishes in the background
        time.sleep(0.5)  # give a queued run a chance to start if it were going to
        assert transcribed == []
        assert client.get(f"/api/jobs/{job_id}").json()["status"] == "cancelled"
