"""Queued jobs whose recording was kept carry on after a restart (ADR 0086); a recording that cannot be kept is not
deleted (ADR 0087)."""
import io
import tempfile
import threading
from pathlib import Path

import pytest

from backend import app as app_module
from backend.audio_store import AudioStore
from test_api import mock_audio_tools
from test_persistence import _client, _finish, _upload


def _seed(data_dir, job_id, *, status="queued", kept=True, info=None):
    name = f"{job_id}.wav" if kept else None
    if kept:
        (data_dir / "audio").mkdir(parents=True, exist_ok=True)
        (data_dir / "audio" / name).write_bytes(b"sound")
    store = app_module.JobStore(data_dir)
    store.save_job(app_module.Job(id=job_id, status=status, model="tiny", audio_file=name, info=info))


def test_a_queued_job_with_a_kept_recording_runs_after_a_crash(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    _seed(data_dir, "waiting")
    _seed(data_dir, "no-recording", kept=False)
    _seed(data_dir, "half-done", status="running")

    with _client() as client:
        assert _finish(client, "waiting")["status"] == "completed"
        assert (data_dir / "audio" / "waiting.wav").read_bytes() == b"sound"
        for lost in ("no-recording", "half-done"):
            job = client.get(f"/api/jobs/{lost}").json()
            assert job["status"] == "failed" and job["error"] == "Interrupted by a server restart"


def test_the_batched_and_doubted_word_choices_survive_the_restart(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    _seed(data_dir, "choices", info={"batched": True})
    seen = []
    client = _client()

    def transcribe(source, **kwargs):
        seen.append((kwargs["control"].batched, kwargs["control"].mark_unsure))
        return [], {"language": "en", "duration": 1.5}

    client.app.state.models.transcribe = transcribe
    with client:
        assert _finish(client, "choices")["status"] == "completed"
    assert seen == [(True, False)]


def test_a_clean_stop_leaves_a_queued_kept_job_waiting_for_the_next_start(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    release, started = threading.Event(), threading.Event()
    first = _client()

    def held(source, **kwargs):
        started.set()
        release.wait(10)
        kwargs["control"].check()
        return [], {"language": "en", "duration": 1.5}

    first.app.state.models.transcribe = held
    with first:
        _upload(first, name="one.wav")
        assert started.wait(5)
        waiting = first.post("/api/jobs", files={"file": ("two.wav", io.BytesIO(b"later"), "audio/wav")},
                             data={"model": "tiny", "keep_audio": "true"}).json()["id"]
        threading.Timer(0.3, release.set).start()  # let the running decode end once the stop has begun
    assert app_module.JobStore(data_dir).load_job(waiting).status == "queued"

    with _client() as second:
        assert _finish(second, waiting)["status"] == "completed"
        assert second.get(f"/api/jobs/{waiting}/audio").content == b"later"


def test_an_upload_that_could_not_be_kept_is_left_on_disk(monkeypatch, data_dir, tmp_path):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def full(self, job_id, source):
        raise OSError("No space left on device")

    monkeypatch.setattr(AudioStore, "keep", full)
    with _client() as client:
        job_id = client.post("/api/jobs", files={"file": ("talk.wav", io.BytesIO(b"precious"), "audio/wav")},
                             data={"model": "tiny", "keep_audio": "true"}).json()["id"]
        job = _finish(client, job_id)
    left = Path(tmp_path) / f"stt-unkept-{job_id}.wav"
    assert left.read_bytes() == b"precious"
    assert job["info"]["audio"]["kept"] is False and left.name in job["info"]["audio"]["reason"]


@pytest.mark.parametrize("delete", [
    lambda client, job_id, batch_id: client.delete(f"/api/jobs/{job_id}"),
    lambda client, job_id, batch_id: client.post("/api/jobs/delete", json={"ids": [job_id]}),
    lambda client, job_id, batch_id: client.delete(f"/api/batches/{batch_id}"),
], ids=["one job", "several jobs", "batch"])
def test_deleting_a_job_also_deletes_the_copy_that_could_not_be_kept(monkeypatch, data_dir, tmp_path, delete):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def full(self, job_id, source):
        raise OSError("No space left on device")

    monkeypatch.setattr(AudioStore, "keep", full)
    with _client() as client:
        batch = client.post("/api/batches", files=[("files", ("talk.wav", io.BytesIO(b"precious"), "audio/wav"))],
                            data={"model": "tiny", "keep_audio": "true"}).json()
        job_id = batch["job_ids"][0] if "job_ids" in batch else batch["jobs"][0]["id"]
        _finish(client, job_id)
        left = Path(tmp_path) / f"stt-unkept-{job_id}.wav"
        assert left.exists()
        response = delete(client, job_id, batch["id"])
        assert response.status_code == 200, response.text
    assert not left.exists()
