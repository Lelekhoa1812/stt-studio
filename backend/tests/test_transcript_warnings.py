"""Poor-result warnings, batched mode and English-only models."""
import io
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from backend import transcript_checks
from backend.app import FasterWhisperAdapter, ModelManager, create_app
from backend.job_store import JobControl
from backend.tests.test_model_controls import _finished, _media_tools

DISTIL = "distil-whisper/distil-large-v3.5-ct2"


def _rows(*spans):
    return [{"start": start, "end": end, "text": text} for start, end, text in spans]


def test_speech_with_hardly_any_text_is_reported():
    rows = _rows((0.0, 27.0, "for votre aide."))
    assert transcript_checks.sparse_stretches(None, rows, [(0.0, 27.0)]) == [(0.0, 27.0)]


def test_a_gap_in_the_middle_is_found_and_pauses_are_not_counted():
    line = "x" * 100
    rows = _rows(*[(t, t + 10, line) for t in (0, 10, 20)], *[(t, t + 10, line) for t in (70, 80)])
    found = transcript_checks.sparse_stretches(None, rows, [(0.0, 90.0)])
    assert len(found) == 1 and 25 <= found[0][0] <= 32 and 68 <= found[0][1] <= 75
    # The same gap with nobody speaking is just a pause.
    assert transcript_checks.sparse_stretches(None, rows, [(0.0, 30.0), (70.0, 90.0)]) == []


def test_slow_speech_short_clips_and_silence_are_quiet():
    slow = _rows(*[(t, t + 5, "a slow line of words.") for t in range(0, 60, 5)])  # about 3 characters a second
    assert transcript_checks.sparse_stretches(None, slow, [(0.0, 60.0)]) == []
    assert transcript_checks.sparse_stretches(None, [], [(0.0, 14.0)]) == []
    assert transcript_checks.sparse_stretches(None, [], []) == []
    chinese = _rows((0.0, 20.0, "委員會週二開會審查年度預算"))  # 13 characters count as 39, about 2 a second
    assert transcript_checks.sparse_stretches(None, chinese, [(0.0, 19.0)]) == []


def test_language_warning_only_for_an_unsure_automatic_guess_with_speech():
    info = {"language": "hu", "language_probability": 0.27}
    [warning] = transcript_checks.warnings_for(None, info, [])
    assert warning["code"] == "uncertain_language" and "Hungarian (27%)" in warning["message"]
    assert transcript_checks.warnings_for("hu", info, []) == []
    assert transcript_checks.warnings_for(None, info, [], heard_speech=False) == []
    assert transcript_checks.warnings_for(None, {"language": "vi", "language_probability": 0.82}, []) == []
    [sparse] = transcript_checks.warnings_for("en", {}, [(65.0, 92.4)])
    assert "between 1:05 and 1:32" in sparse["message"]


class Fake:
    def __init__(self, probability=0.3):
        self.calls, self.probability = [], probability

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        row = SimpleNamespace(start=0.0, end=1.0, text=" hi ", avg_logprob=-0.1, no_speech_prob=0.0)
        return iter([row]), SimpleNamespace(language="nn", language_probability=self.probability, duration=1.0)


def _client(fake):
    adapters = {"faster-whisper": FasterWhisperAdapter(lambda *_: fake)}
    return TestClient(create_app(ModelManager(adapters=adapters)), base_url="http://127.0.0.1",
                      client=("127.0.0.1", 12345))


def _post(client, path="/api/jobs", **data):
    field = "files" if path == "/api/batches" else "file"
    response = client.post(path, files={field: ("clip.wav", io.BytesIO(b"audio"), "audio/wav")}, data=data)
    assert response.status_code == 202, response.text
    return response.json()


def test_warnings_are_stored_with_the_job(monkeypatch, data_dir):
    _media_tools(monkeypatch)
    monkeypatch.setattr(transcript_checks, "_speech_spans", lambda audio: [(0.0, 30.0)])
    client = _client(Fake())
    job_id = _post(client, model="tiny", keep_audio="true")["id"]
    info = _finished(client, job_id)["info"]
    assert [w["code"] for w in info["warnings"]] == ["uncertain_language", "sparse_text"]
    # A later visit reads the same thing from the database.
    assert _client(Fake()).get(f"/api/jobs/{job_id}").json()["info"]["warnings"] == info["warnings"]


def test_english_only_model_is_told_the_language(monkeypatch, data_dir):
    _media_tools(monkeypatch)
    fake = Fake()
    client = _client(fake)
    job = _finished(client, _post(client, model=DISTIL)["id"])
    assert fake.calls[0]["language"] == "en"
    assert "warnings" not in job["info"]
    assert client.post("/api/jobs", files={"file": ("clip.wav", io.BytesIO(b"audio"), "audio/wav")},
                       data={"model": DISTIL, "language": "fr"}).status_code == 422


def test_batched_mode_is_opt_in_and_kept_for_a_rerun(monkeypatch, data_dir):
    import faster_whisper

    _media_tools(monkeypatch)
    fake, piped = Fake(0.99), []

    class Pipeline:
        def __init__(self, model):
            self.model = model

        def transcribe(self, audio, **kwargs):
            piped.append(kwargs)
            return self.model.transcribe(audio, **kwargs)

    monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", Pipeline)
    client = _client(fake)
    plain = _finished(client, _post(client, model="tiny")["id"])
    assert piped == [] and "batched" not in plain["info"]
    job_id = _post(client, model="tiny", batched="true", vad_filter="false", keep_audio="true")["id"]
    assert _finished(client, job_id)["info"]["batched"] is True
    assert piped[0]["vad_filter"] is True and piped[0]["without_timestamps"] is False and piped[0]["batch_size"] == 8
    again = client.post(f"/api/jobs/{job_id}/rerun", data={}).json()["id"]
    assert _finished(client, again)["info"]["batched"] is True and len(piped) == 2
    batch = _post(client, "/api/batches", model="tiny", batched="true")
    assert _finished(client, batch["jobs"][0]["id"])["info"]["batched"] is True


def test_a_runtime_without_batches_says_it_ignored_the_setting(monkeypatch, data_dir):
    from backend.tests.test_model_controls import _mlx_client, _post_job

    _media_tools(monkeypatch)
    client, _ = _mlx_client()
    assert _post_job(client, batched="true").json()["ignored_controls"] == ["vad_filter", "batched"]


def test_cancelling_stops_a_batched_job_between_lines(monkeypatch):
    import faster_whisper

    control = JobControl()
    control.batched = True
    control.on_segment = lambda row, duration: control.cancel()
    row = SimpleNamespace(start=0.0, end=1.0, text="hi", avg_logprob=0.0, no_speech_prob=0.0)
    monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", lambda model: SimpleNamespace(
        transcribe=lambda audio, **kw: (iter([row, row]), SimpleNamespace(duration=2.0))))
    try:
        FasterWhisperAdapter(lambda *_: None).transcribe(
            None, np.zeros(16000), language="en", beam_size=1, vad_filter=True, initial_prompt=None, control=control)
    except Exception as exc:
        assert type(exc).__name__ == "JobCancelled"
    else:
        raise AssertionError("the job was not cancelled")
