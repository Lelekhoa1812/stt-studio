"""Parakeet loading and timing, and Qwen3-ASR's approximate times. Fakes only: no model or mlx-audio needed."""
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest

from backend import app as app_module
from backend import mlx_chunks, runtimes
from backend.job_store import JobCancelled, JobControl

PARAKEET = "mlx-community/parakeet-tdt-0.6b-v3"
QWEN = "mlx-community/Qwen3-ASR-0.6B-8bit"
RATE = mlx_chunks.SAMPLE_RATE


class FakeModel:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def generate(self, audio, **kwargs):
        self.calls.append((len(audio), kwargs))
        if callback := kwargs.get("chunk_callback"):
            callback(1, 2)
        return self.results.pop(0)


def adapter_for(model, spans=()):
    return runtimes.MlxAudioAdapter(snapshot=lambda repo: repo, loader=lambda path: model,
                                    to_array=lambda audio: audio, speech=lambda audio: list(spans))


def run(adapter, repository, seconds, control=None, language=None):
    return adapter.transcribe(adapter.load(repository, "native"), np.zeros(int(seconds * RATE), dtype=np.float32),
                              language=language, beam_size=5, vad_filter=True, initial_prompt=None, control=control)


def test_loader_names_the_model_after_its_repository_not_the_snapshot_commit(monkeypatch):
    seen = {}
    modules = {name: ModuleType(name) for name in ("mlx_audio", "mlx_audio.stt", "mlx_audio.utils")}
    modules["mlx_audio.stt"].load = lambda path, **kwargs: seen.update(path=path, **kwargs)
    modules["mlx_audio.utils"].get_model_name_parts = lambda name: name.lower().split("-")
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    path = "/cache/models--mlx-community--parakeet-tdt-0.6b-v3/snapshots/ed2b7e8c15f9"
    runtimes._mlx_loader(path)
    assert seen["path"] == path and seen["model_name_parts"][0] == "parakeet"


def test_parakeet_is_offered_reads_in_windows_and_keeps_its_sentence_times():
    assert app_module.MODEL_CATALOG_BY_ID[PARAKEET]["supported"]
    model = FakeModel(SimpleNamespace(text="One. Two.", sentences=[SimpleNamespace(start=0.0, end=1.0, text=" One."),
                                                                  SimpleNamespace(start=1.5, end=2.0, text=" Two.")]))
    control = JobControl()
    rows, meta = run(adapter_for(model), PARAKEET, 3, control=control)
    assert [(row["start"], row["end"], row["text"]) for row in rows] == [(0.0, 1.0, "One."), (1.5, 2.0, "Two.")]
    assert meta["duration"] == 3.0
    kwargs = model.calls[0][1]
    assert kwargs["chunk_duration"] == 120.0 and kwargs["overlap_duration"] == 15.0


def test_parakeet_cancels_between_windows():
    control = JobControl()

    class Cancelling(FakeModel):
        def generate(self, audio, **kwargs):
            control._cancelled.set()
            return super().generate(audio, **kwargs)

    with pytest.raises(JobCancelled):
        run(adapter_for(Cancelling(None)), PARAKEET, 1, control=control)


def test_qwen_gives_one_line_per_stretch_of_speech_with_that_stretchs_times():
    model = FakeModel(SimpleNamespace(text=" first ", language=["English"]),
                      SimpleNamespace(text="", language=["None"]),
                      SimpleNamespace(text="troisième", language=["French"]))
    control = JobControl()
    reported = []
    control.on_segment = lambda row, duration: reported.append((row["text"], duration))
    rows, meta = run(adapter_for(model, [(1.0, 9.0), (12.0, 16.0), (20.0, 24.0)]), QWEN, 25, control=control)
    assert [(row["start"], row["end"], row["text"]) for row in rows] == [(1.0, 9.0, "first"), (20.0, 24.0, "troisième")]
    assert meta == {"language": "en", "language_probability": None, "duration": 25.0}
    assert reported == [("first", 25.0), ("troisième", 25.0)]
    # Only the speech and a little around it reaches the model.
    assert [samples for samples, _ in model.calls] == [int(8.4 * RATE), int(4.4 * RATE), int(4.4 * RATE)]


def test_qwen_passes_the_language_name_and_stops_between_pieces():
    control = JobControl()
    control.on_segment = lambda row, duration: control._cancelled.set()
    model = FakeModel(SimpleNamespace(text="un", language="French"), SimpleNamespace(text="deux", language="French"))
    with pytest.raises(JobCancelled):
        run(adapter_for(model, [(0.0, 5.0), (8.0, 12.0)]), QWEN, 12, control=control, language="fr")
    assert [kwargs for _, kwargs in model.calls] == [{"language": "French"}]


def test_qwen_with_no_speech_is_not_asked_to_guess():
    model = FakeModel()
    assert run(adapter_for(model), QWEN, 5)[0] == [] and model.calls == []


def test_short_stretches_join_and_long_pauses_and_long_lines_stay_apart():
    assert mlx_chunks.plan_chunks([(0.0, 1.0), (1.5, 2.0), (2.6, 7.0), (7.6, 9.0)]) == [(0.0, 7.0), (7.6, 9.0)]
    assert mlx_chunks.plan_chunks([(0.0, 1.0), (4.0, 5.0)]) == [(0.0, 1.0), (4.0, 5.0)]
    assert mlx_chunks.plan_chunks([(0.0, 2.0), (2.5, 31.0)]) == [(0.0, 2.0), (2.5, 31.0)]
    # Padding never reaches into the neighbouring speech.
    chunks = [(0.0, 4.0), (4.1, 8.0)]
    assert mlx_chunks.padded_samples(chunks, 0, 9 * RATE) == slice(0, int(4.1 * RATE))
    assert mlx_chunks.padded_samples(chunks, 1, 8 * RATE) == slice(4 * RATE, 8 * RATE)


def test_approximate_times_are_labelled_on_the_job(tmp_path):
    from fastapi.testclient import TestClient

    from backend.tests.test_api import ModelManager, _wait_for, create_app, mock_audio_tools

    model = FakeModel(SimpleNamespace(text="hello", language=["English"]))
    with pytest.MonkeyPatch.context() as patch:
        mock_audio_tools(patch)
        client = TestClient(create_app(ModelManager(adapters={"mlx-audio": adapter_for(model, [(0.0, 0.5)])})),
                            base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
        job_id = client.post("/api/jobs", files={"file": ("clip.wav", b"audio", "audio/wav")},
                             data={"model": QWEN}).json()["id"]
        assert _wait_for(lambda: client.get(f"/api/jobs/{job_id}").json()["status"] == "completed")
        job = client.get(f"/api/jobs/{job_id}").json()
    assert [warning["code"] for warning in job["info"]["warnings"]] == ["approximate_times"]
