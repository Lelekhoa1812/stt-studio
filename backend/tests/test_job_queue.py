import os
import socket
import tempfile
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from fastapi.testclient import TestClient

from backend import api_token, audio_timeline, job_store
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


def _downloaded_small(monkeypatch):
    """/v1 picks only downloaded models. Say `small` is one, so the test does not depend on this Mac's model folder."""
    monkeypatch.setattr(engine, "_model_is_cached", lambda repository: repository == "Systran/faster-whisper-small")


def _files(count):
    return [("files", (f"{index}.wav", b"sound")) for index in range(count)]


@pytest.mark.parametrize("cap, size", [(10, 25), (1, 2)])
def test_an_idle_engine_takes_a_batch_larger_than_the_active_job_cap(monkeypatch, cap, size):
    mock_audio_tools(monkeypatch)
    model = GatedModel()
    model.release.set()
    monkeypatch.setattr(engine, "MAX_ACTIVE_JOBS", cap)
    with _client(monkeypatch, model) as client:
        accepted = client.post("/api/batches", files=_files(size))
        assert accepted.status_code == 202, accepted.text
        assert client.post("/api/jobs", files={"file": ("x.wav", b"sound")}).status_code in (202, 429)


def test_cancelling_a_queued_job_removes_its_upload_at_once(monkeypatch, tmp_path):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    model = GatedModel()
    with _client(monkeypatch, model) as client:
        assert client.post("/api/jobs", files={"file": ("a.wav", b"sound")}).status_code == 202
        assert model.started.wait(5)
        queued = client.post("/api/jobs", files={"file": ("b.wav", b"sound")}).json()["id"]
        assert len(list(tmp_path.glob("whisper-upload-*"))) == 2
        assert client.post(f"/api/jobs/{queued}/cancel").status_code == 200
        assert len(list(tmp_path.glob("whisper-upload-*"))) == 1
        model.release.set()


def test_an_abandoned_openai_request_leaves_the_queue_while_another_job_is_still_running(monkeypatch, tmp_path):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    model = GatedModel()
    _downloaded_small(monkeypatch)
    api = create_app(ModelManager(lambda *_: model))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    def wait_for(predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            time.sleep(0.05)
        return predicate()

    try:
        assert wait_for(lambda: server.started)
        api.state.executor.submit(model.release.wait, 30)  # something long holds the worker
        body = (b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n\r\nsound\r\n'
                b'--b\r\nContent-Disposition: form-data; name="model"\r\n\r\nwhisper-1\r\n--b--\r\n')
        head = (f"POST /v1/audio/transcriptions HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"Authorization: Bearer {api_token.load_or_create(job_store._data_dir())}\r\n"
                "Content-Type: multipart/form-data; boundary=b\r\n"
                f"Content-Length: {len(body)}\r\n\r\n").encode()
        caller = socket.create_connection(("127.0.0.1", port))
        caller.sendall(head + body)
        assert wait_for(lambda: len(api.state.jobs) == 1)
        caller.close()
        assert wait_for(lambda: not api.state.jobs)
        assert not list(tmp_path.glob("whisper-upload-*"))
    finally:
        model.release.set()
        server.should_exit = True
        thread.join(timeout=10)
    assert model.calls == 0


def test_the_openai_route_says_when_a_recording_is_damaged_or_has_little_text(monkeypatch):
    mock_audio_tools(monkeypatch)
    _downloaded_small(monkeypatch)
    with _client(monkeypatch, GatedModel()) as client:
        def damaged(source, **kwargs):
            kwargs["control"].audio_damaged = True
            kwargs["control"].sparse = [(10.0, 40.0)]
            return [{"start": 0.0, "end": 1.0, "text": "hello"}], {"language": "en", "duration": 600.0}

        monkeypatch.setattr(client.app.state.models, "transcribe", damaged)
        answer = client.post("/v1/audio/transcriptions", files={"file": ("a.wav", b"sound")},
                             data={"model": "whisper-1", "response_format": "verbose_json"})
        assert answer.status_code == 200, answer.text
        messages = [item["message"] for item in answer.json().get("warnings", [])]
        assert audio_timeline.DAMAGED_MESSAGE in messages
        assert len(messages) > 1, messages


def test_startup_sweep_leaves_the_queued_upload_of_another_running_server(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    waiting = tmp_path / f"whisper-upload-{os.getppid()}-waiting.wav"  # its owner is alive
    forgotten = tmp_path / f"whisper-upload-{os.getppid()}-forgotten.wav"
    for path, hours in ((waiting, 2), (forgotten, 25)):
        path.write_bytes(b"sound")
        then = time.time() - hours * 3600
        os.utime(path, (then, then))
    engine._sweep_stale_temp_files()
    assert waiting.exists() and not forgotten.exists()


def test_many_long_polls_do_not_stall_other_requests(monkeypatch):
    mock_audio_tools(monkeypatch)
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    model = GatedModel()
    api = create_app(ModelManager(lambda *_: model))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    auth = {"Authorization": f"Bearer {api_token.load_or_create(job_store._data_dir())}"}
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        job_id = httpx.post(f"{base}/api/jobs", files={"file": ("a.wav", b"sound")}, headers=auth).json()["id"]
        assert model.started.wait(5)
        waiters = [threading.Thread(target=lambda: httpx.get(f"{base}/api/jobs/{job_id}?wait=8", headers=auth, timeout=30),
                                    daemon=True) for _ in range(60)]  # more than the server's 40 worker threads
        for waiter in waiters:
            waiter.start()
        time.sleep(1)
        began = time.monotonic()
        assert httpx.get(f"{base}/api/jobs", headers=auth, timeout=30).status_code == 200
        assert time.monotonic() - began < 3
    finally:
        model.release.set()
        server.should_exit = True
        thread.join(timeout=10)


@pytest.mark.parametrize("delete_meanwhile", [False, True])
def test_keeping_a_large_recording_does_not_hold_up_the_rest_of_the_api(monkeypatch, delete_meanwhile):
    mock_audio_tools(monkeypatch)
    model = GatedModel()
    with _client(monkeypatch, model) as client:
        assert client.post("/api/jobs", files={"file": ("a.wav", b"sound")}).status_code == 202
        assert model.started.wait(5)
        audio = client.app.state.audio
        real_keep, moving, finish = audio.keep, threading.Event(), threading.Event()

        def slow_keep(job_id, source):
            moving.set()
            assert finish.wait(10)
            return real_keep(job_id, source)

        monkeypatch.setattr(audio, "keep", slow_keep)
        submitted = threading.Thread(target=client.post, args=("/api/jobs",),
                                     kwargs={"files": {"file": ("b.wav", b"sound")}, "data": {"keep_audio": "true"}})
        submitted.start()
        try:
            assert moving.wait(5)
            listed = []
            reader = threading.Thread(target=lambda: listed.append(client.get("/api/jobs").json()["jobs"]), daemon=True)
            reader.start()
            reader.join(3)
            assert listed, "the job list waited for the recording to be moved"
            waiting = next(job["id"] for job in listed[0] if job["filename"] == "b.wav")
            if delete_meanwhile:
                assert client.post(f"/api/jobs/{waiting}/cancel").status_code == 200
                assert client.delete(f"/api/jobs/{waiting}").status_code in (200, 204)
        finally:
            finish.set()
            submitted.join(10)
        if delete_meanwhile:
            assert not list(audio.root.glob(f"{waiting}*"))
        else:
            assert client.app.state.store.load_job(waiting).audio_file
            assert list(audio.root.glob(f"{waiting}*"))
        model.release.set()


def test_a_caller_who_leaves_during_a_running_v1_request_stops_the_decode(monkeypatch):
    mock_audio_tools(monkeypatch)
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    decoded = []

    def endless():
        while len(decoded) < 600:  # 30 seconds if nothing stops it
            decoded.append(None)
            time.sleep(0.05)
            yield SimpleNamespace(start=len(decoded) * 0.1, end=len(decoded) * 0.1 + 0.05, text=" more ",
                                  avg_logprob=-0.2, no_speech_prob=0.03)

    class Endless:
        def transcribe(self, source, **kwargs):
            return endless(), SimpleNamespace(language="en", language_probability=0.98, duration=600.0)

    # Before create_app, which hands this check to the /v1 routes. CI has no downloaded model.
    monkeypatch.setattr(engine, "_model_is_cached", lambda repository: repository == "Systran/faster-whisper-small")
    api = create_app(ModelManager(lambda *_: Endless()))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    auth = {"Authorization": f"Bearer {api_token.load_or_create(job_store._data_dir())}"}
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.05)
        with pytest.raises(httpx.ReadTimeout):
            httpx.post(f"http://127.0.0.1:{port}/v1/audio/transcriptions", headers=auth, data={"model": "whisper-1"},
                       files={"file": ("a.wav", b"sound")}, timeout=1.5)
        assert decoded, "the decode should have been running when the caller left"
        deadline = time.monotonic() + 5
        while api.state.jobs and time.monotonic() < deadline:
            time.sleep(0.05)
        assert api.state.jobs == {}
        stopped_at = len(decoded)
        time.sleep(0.3)
        assert len(decoded) == stopped_at < 600
    finally:
        server.should_exit = True
        thread.join(timeout=10)
