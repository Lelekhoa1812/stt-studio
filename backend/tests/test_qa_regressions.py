"""Defects found by QA against the real engine: damaged audio, kept recordings, shared model weights, odd input."""
import io
import json
import os
import shutil
import subprocess
import threading
from types import SimpleNamespace

import pytest

from backend import app as app_module
from backend.tests.test_api import mock_audio_tools
from backend.tests.test_transcript_features import Model, make, seed, upload, wait_done

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


@pytest.fixture()
def damaged_mp3(tmp_path):
    path = tmp_path / "damaged.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "30",
                    "-b:a", "64k", "-y", str(path)], check=True)
    data = bytearray(path.read_bytes())
    middle = len(data) // 2
    data[middle:middle + 600] = b"\x55" * 600
    path.write_bytes(data)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("part_seconds", [7200, 10])
def test_one_damaged_spot_does_not_cost_the_recording(monkeypatch, damaged_mp3, part_seconds):
    monkeypatch.setattr(app_module, "MAX_AUDIO_SECONDS", part_seconds)
    client, _ = make()
    job_id = client.post("/api/jobs", files={"file": ("talk.mp3", damaged_mp3.read_bytes(), "audio/mpeg")},
                         data={"model": "tiny"}).json()["id"]
    job = wait_done(client, job_id)
    assert job["status"] == "completed" and job["segments"]
    assert job["info"]["audio_damaged"] == app_module.DAMAGED_AUDIO_MESSAGE


@needs_ffmpeg
def test_a_sound_recording_carries_no_damage_warning(tmp_path):
    path = tmp_path / "ok.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine", "-t", "1", "-y", str(path)], check=True)
    client, _ = make()
    job = wait_done(client, client.post("/api/jobs", files={"file": ("ok.wav", path.read_bytes(), "audio/wav")},
                                        data={"model": "tiny"}).json()["id"])
    assert job["status"] == "completed" and "audio_damaged" not in job["info"]


class Failing(Model):
    def transcribe(self, source, **kwargs):
        raise RuntimeError("the model broke")


class Paused(Model):
    """Reports lines, then waits, so a job can be cancelled or the server stopped while it runs."""

    def __init__(self, lines=1):
        super().__init__()
        self.lines, self.waiting, self.go = lines, threading.Event(), threading.Event()

    def transcribe(self, source, **kwargs):
        def rows():
            for n in range(self.lines):
                yield SimpleNamespace(start=n / 10, end=(n + 1) / 10, text=f"line {n}", avg_logprob=-0.1, no_speech_prob=0.0)
            self.waiting.set()
            self.go.wait(10)
            yield SimpleNamespace(start=0.9, end=1.0, text="last", avg_logprob=-0.1, no_speech_prob=0.0)
        return rows(), SimpleNamespace(language="en", language_probability=1.0, duration=1.0)


def test_a_failed_job_keeps_the_recording_it_was_asked_to_keep(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make(Failing())
    job = wait_done(client, upload(client, keep_audio="true").json()["id"])
    assert job["status"] == "failed" and job["has_audio"] is True
    assert client.get(f"/api/jobs/{job['id']}/audio").content == b"RIFF-audio"


def test_a_file_cancelled_while_queued_keeps_its_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    model = Paused()
    client, _ = make(model)
    batch = client.post("/api/batches", data={"model": "tiny", "keep_audio": "true"}, files=[
        ("files", (name, io.BytesIO(b"RIFF-audio"), "audio/wav")) for name in ("a.wav", "b.wav")]).json()
    assert model.waiting.wait(5)
    client.post(f"/api/batches/{batch['id']}/cancel")
    model.go.set()
    client.app.state.executor.shutdown(timeout=5)
    for job in batch["jobs"]:
        stored = client.get(f"/api/jobs/{job['id']}").json()
        assert stored["status"] == "cancelled" and stored["has_audio"] is True


def test_a_running_job_does_not_let_go_of_its_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    model = Paused()
    client, _ = make(model)
    job_id = upload(client, keep_audio="true").json()["id"]
    assert model.waiting.wait(5)
    assert client.delete(f"/api/jobs/{job_id}/audio").status_code == 409
    model.go.set()
    assert wait_done(client, job_id)["has_audio"] is True
    assert client.delete(f"/api/jobs/{job_id}/audio").status_code == 200


def test_stopping_the_server_keeps_every_line_already_shown_and_the_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(app_module, "SHUTDOWN_GRACE_SECONDS", 0.2)
    model = Paused(lines=6)
    with make(model)[0] as client:
        job_id = upload(client, keep_audio="true").json()["id"]
        assert model.waiting.wait(5)
        assert len(client.get(f"/api/jobs/{job_id}").json()["segments"]) == 6
    # The model never returned, as when a long part is being decoded, so only the shutdown itself could save these.
    with make()[0] as client:
        job = client.get(f"/api/jobs/{job_id}").json()
        assert job["status"] == "failed" and [row["text"] for row in job["segments"]] == [f"line {n}" for n in range(6)]
        assert client.get(f"/api/jobs/{job_id}/audio").content == b"RIFF-audio"
    model.go.set()


def _shared_model(cache, repository, blob, size):
    """The layout newer huggingface_hub versions write: weights once in blobs/, linked from each repository."""
    store = cache / "blobs" / blob[:2]
    store.mkdir(parents=True, exist_ok=True)
    (store / blob).write_bytes(b"x" * size)
    (store / f"{blob}.refs").write_text("")
    folder = cache / f"models--{repository.replace('/', '--')}"
    (folder / "blobs").mkdir(parents=True)
    (folder / "blobs" / "small").write_bytes(b"y" * 5)
    os.symlink(f"../../blobs/{blob[:2]}/{blob}", folder / "blobs" / "weights")
    snapshot = folder / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    os.symlink("../../blobs/weights", snapshot / "model.bin")
    return store / blob


def test_shared_weights_are_counted_and_deleted_once_nothing_uses_them(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "MODEL_CACHE", tmp_path)
    weights = _shared_model(tmp_path, "Systran/faster-whisper-tiny", "ab" * 32, 1000)
    _shared_model(tmp_path, "Systran/faster-whisper-small", "ab" * 32, 1000)
    client, _ = make()
    sizes = {m["id"]: m["sizeBytes"] for m in client.get("/api/models/cache").json()["models"]}
    assert sizes["tiny"] == sizes["small"] == 1005
    assert client.delete("/api/models/cache/tiny").json()["freedBytes"] == 5
    assert weights.exists()  # small still uses it
    assert client.delete("/api/models/cache/small").json()["freedBytes"] == 1005
    assert not weights.exists() and not weights.with_name(f"{weights.name}.refs").exists()


def test_a_link_out_of_the_cache_is_never_counted_or_deleted(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"mine")
    blobs = cache / "models--Systran--faster-whisper-tiny" / "blobs"
    blobs.mkdir(parents=True)
    os.symlink(outside, blobs / "weights")
    monkeypatch.setattr(app_module, "MODEL_CACHE", cache)
    client, _ = make()
    assert client.delete("/api/models/cache/tiny").json()["freedBytes"] == 0
    assert outside.read_bytes() == b"mine"


@pytest.mark.parametrize("body", ['{"segments": [{"start": NaN, "end": 1, "text": "x"}]}',
                                  '{"segments": [{"start": 0, "end": 1, "text": "\\ud800"}]}'])
def test_values_json_cannot_hold_are_refused_not_a_crash(data_dir, body):
    client, _ = make()
    seed(client)
    for method, path in (("PUT", "/api/jobs/job-1/segments"), ("POST", "/api/render")):
        reply = client.request(method, path, content=body if method == "PUT" else body[:-1] + ', "format": "txt"}',
                               headers={"Content-Type": "application/json"})
        assert reply.status_code == 422, reply.text
        assert json.loads(reply.text)["detail"]


def test_an_offset_too_large_for_the_database_is_refused(data_dir):
    client, _ = make()
    for path in ("/api/jobs", "/api/batches"):
        assert client.get(path, params={"offset": 2**63 - 1 + 1}).status_code == 422
        assert client.get(path, params={"offset": 2**63 - 1}).status_code == 422


def test_an_export_keeps_a_name_in_any_script(data_dir):
    client, _ = make()
    seed(client, filename="会議 Họp.wav")
    header = client.get("/api/jobs/job-1/export", params={"format": "srt"}).headers["content-disposition"]
    assert "filename*=UTF-8''%E4%BC%9A%E8%AD%B0%20H%E1%BB%8Dp.srt" in header
    assert header.isascii() and 'filename="' in header
