"""Low-severity defects from the 2026-12-31 architecture audit."""
import io
import threading

from backend import audio_timeline
from backend.worker import SerialWorker
from test_api import mock_audio_tools
from test_openai_api import URL, Manager, cached, post  # noqa: F401  (cached is a fixture)
from test_openai_api import client as openai_client  # noqa: F401  (a fixture)
from test_persistence import _client


def test_the_worker_keeps_going_after_a_task_that_is_not_an_exception():
    worker, ran = SerialWorker("test"), threading.Event()

    def stop_the_thread():
        raise SystemExit(1)

    worker.submit(stop_the_thread)
    worker.submit(ran.set)
    assert ran.wait(5)
    assert worker.shutdown(timeout=5)


def test_an_upload_that_arrives_as_the_worker_closes_is_refused_and_not_left_waiting(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    with _client() as api:
        api.app.state.executor.shutdown(timeout=5)
        response = api.post("/api/jobs", files={"file": ("late.wav", io.BytesIO(b"sound"), "audio/wav")},
                            data={"model": "tiny"})
        assert response.status_code == 503, response.text
        assert not [job for job in api.app.state.jobs.values() if job.status == "queued"]


def test_the_openai_answer_says_when_the_recording_was_cut_at_fixed_times(openai_client):
    manager: Manager = openai_client.app.state.models
    plain = manager.transcribe

    def transcribe(path, **options):
        options["control"].silence_fallback = True
        return plain(path, **options)

    manager.transcribe = transcribe
    response = post(openai_client, URL, response_format="verbose_json")
    assert response.status_code == 200, response.text
    assert {"code": "silence_fallback", "message": audio_timeline.SILENCE_FALLBACK_MESSAGE} in response.json()["warnings"]
