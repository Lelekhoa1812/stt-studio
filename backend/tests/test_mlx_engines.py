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
    assert "chunk_duration" not in kwargs and "overlap_duration" not in kwargs


def test_parakeet_keeps_a_sentence_the_later_window_heard():
    class Windows(FakeModel):
        def generate(self, audio, **kwargs):
            self.calls.append((len(audio), kwargs))
            seconds = len(audio) / RATE
            if seconds > 120:
                return SimpleNamespace(text="merged", sentences=[
                    SimpleNamespace(start=117.84, end=125.48, text=" Sentence number thirty-two is about the river and the old mill near town."),
                    SimpleNamespace(start=125.72, end=129.64, text=" Sentence number 34 is about the river and the old mill near town."),
                ])
            if seconds > 30:
                return SimpleNamespace(text="first", sentences=[
                    SimpleNamespace(start=117.84, end=119.76, text=" Sentence number thirty-two is about the river."),
                ])
            return SimpleNamespace(text="later", sentences=[
                SimpleNamespace(start=12.88, end=16.80, text=" Sentence number 32 is about the river and the old mill near town."),
                SimpleNamespace(start=16.80, end=20.72, text=" Sentence number 33 is about the river and the old mill near town."),
                SimpleNamespace(start=20.72, end=24.64, text=" Sentence number 34 is about the river and the old mill near town."),
            ])

    control = JobControl()
    reported = []
    control.on_segment = lambda row, duration: reported.append(row["text"])
    rows, _meta = run(adapter_for(Windows()), PARAKEET, 133.4479375, control=control)
    texts = " ".join(row["text"] for row in rows)
    assert "thirty-three" in texts or "number 33" in texts
    assert "thirty-two is about the river." not in texts
    assert reported == [row["text"] for row in rows]


def test_parakeet_replaces_a_sentence_cut_off_at_the_window_end():
    class Windows(FakeModel):
        def generate(self, audio, **kwargs):
            self.calls.append((len(audio), kwargs))
            seconds = len(audio) / RATE
            if seconds > 30:
                return SimpleNamespace(text="first", sentences=[
                    SimpleNamespace(start=110.24, end=114.0, text=" Sentence number thirty is about the river and the old mill near town."),
                    SimpleNamespace(start=114.0, end=119.9, text=" A long sentence cut off at the window."),
                ])
            return SimpleNamespace(text="later", sentences=[
                SimpleNamespace(start=9.0, end=16.4, text=" A long sentence kept in full from the later window."),
            ])

    rows, _meta = run(adapter_for(Windows()), PARAKEET, 133.4479375)
    texts = [row["text"] for row in rows]
    assert "A long sentence kept in full from the later window." in texts
    assert "A long sentence cut off at the window." not in texts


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
    # Padding never reaches into the neighbouring speech. A real pause is at least 0.5 s.
    chunks = [(0.0, 4.0), (4.5, 8.0)]
    assert mlx_chunks.padded_samples(chunks, 0, 9 * RATE) == slice(0, int(4.2 * RATE))
    assert mlx_chunks.padded_samples(chunks, 1, 8 * RATE) == slice(int(4.3 * RATE), 8 * RATE)


def test_a_later_qwen_hard_cut_includes_audio_from_before_the_cut():
    chunks = [(0.0, 30.0), (30.0, 60.0)]
    later = mlx_chunks.padded_samples(chunks, 1, 60 * RATE)
    assert later.start < 30 * RATE
    assert later.stop == 60 * RATE


def test_a_qwen_vad_max_duration_split_still_overlaps_the_later_piece():
    # Live Silero splits of continuous speech leave about 0.22 s, not an exact abut.
    chunks = [(0.0, 29.6), (29.824, 59.392)]
    later = mlx_chunks.padded_samples(chunks, 1, 60 * RATE)
    assert later.start < 29.6 * RATE
    assert later.stop == int(59.592 * RATE)


def test_qwen_sends_the_hard_cut_overlap_to_the_later_piece():
    model = FakeModel(SimpleNamespace(text="first", language=["English"]),
                      SimpleNamespace(text="second", language=["English"]))
    rows, _ = run(adapter_for(model, [(0.0, 30.0), (30.0, 60.0)]), QWEN, 60)
    assert [(row["start"], row["end"], row["text"]) for row in rows] == [
        (0.0, 30.0, "first"), (30.0, 60.0, "second")]
    assert [samples for samples, _ in model.calls] == [30 * RATE, 32 * RATE]


def test_qwen_drops_a_hard_cut_prefix_that_repeats_the_previous_caption():
    model = FakeModel(
        SimpleNamespace(text="Sentence number eight is about the river and the old mill near town.",
                        language=["English"]),
        SimpleNamespace(text="River and the old mill near town. Sentence number nine is about the river.",
                        language=["English"]))
    rows, _ = run(adapter_for(model, [(0.0, 29.6), (29.824, 59.392)]), QWEN, 60)
    assert [row["text"] for row in rows] == [
        "Sentence number eight is about the river and the old mill near town.",
        "Sentence number nine is about the river.",
    ]


def test_qwen_keeps_a_repeated_phrase_when_a_pause_separates_the_captions():
    model = FakeModel(
        SimpleNamespace(text="the river and the old mill near town", language=["English"]),
        SimpleNamespace(text="the river and the old mill near town again", language=["English"]))
    rows, _ = run(adapter_for(model, [(0.0, 4.0), (4.6, 8.0)]), QWEN, 9)
    assert [row["text"] for row in rows] == [
        "the river and the old mill near town",
        "the river and the old mill near town again",
    ]


def test_qwen_hard_cut_does_not_invent_a_sentence_end_when_the_next_caption_continues():
    model = FakeModel(
        SimpleNamespace(text="starts with travel, hiring.", language=["English"]),
        SimpleNamespace(text="and the support rota for next month.", language=["English"]))
    rows, _ = run(adapter_for(model, [(0.0, 29.6), (29.824, 59.392)]), QWEN, 60)
    assert [row["text"] for row in rows] == [
        "starts with travel, hiring",
        "and the support rota for next month.",
    ]


def test_qwen_keeps_a_sentence_end_when_a_pause_separates_the_captions():
    model = FakeModel(
        SimpleNamespace(text="starts with travel, hiring.", language=["English"]),
        SimpleNamespace(text="and then we left.", language=["English"]))
    rows, _ = run(adapter_for(model, [(0.0, 4.0), (4.6, 8.0)]), QWEN, 9)
    assert [row["text"] for row in rows] == [
        "starts with travel, hiring.",
        "and then we left.",
    ]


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
