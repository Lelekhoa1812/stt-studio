"""Poor-result warnings, batched mode and English-only models."""
import io
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import transcript_checks
from backend.app import ModelManager, create_app
from backend.runtimes import FasterWhisperAdapter
from backend.job_store import JobControl
from backend.tests.test_model_controls import _finished, _media_tools

DISTIL = "distil-whisper/distil-large-v3.5-ct2"


def _rows(*spans):
    return [{"start": start, "end": end, "text": text} for start, end, text in spans]


def test_warning_vad_matches_whisper_transcription_defaults(monkeypatch):
    seen = {}

    def fake_timestamps(audio, options):
        seen["silence"] = options.min_silence_duration_ms
        seen["pad"] = options.speech_pad_ms
        return []

    monkeypatch.setattr("faster_whisper.vad.get_speech_timestamps", fake_timestamps)
    transcript_checks._speech_spans(np.zeros(16000, dtype=np.float32))
    assert seen == {"silence": 2000, "pad": 400}


def test_batched_warning_vad_matches_the_batched_pipeline(monkeypatch):
    seen = {}

    def fake_timestamps(audio, options):
        seen["silence"] = options.min_silence_duration_ms
        seen["max_speech"] = options.max_speech_duration_s
        return []

    monkeypatch.setattr("faster_whisper.vad.get_speech_timestamps", fake_timestamps)
    transcript_checks._speech_spans(np.zeros(16000, dtype=np.float32), batched=True)
    assert seen["silence"] == 160
    assert seen["max_speech"] == 30


def test_whisper_adapter_passes_the_same_vad_the_warnings_use():
    captured = {}

    class Instance:
        def transcribe(self, audio, **kwargs):
            captured.update(kwargs)
            return iter(()), SimpleNamespace(language="en", language_probability=1.0, duration=1.0)

    FasterWhisperAdapter(lambda *_: Instance()).transcribe(
        Instance(), np.zeros(16000), language="en", beam_size=1, vad_filter=True, initial_prompt=None)
    options = captured["vad_parameters"]
    assert options.min_silence_duration_ms == 2000
    assert options.speech_pad_ms == 400


def test_batched_adapter_passes_the_batched_vad_options(monkeypatch):
    import faster_whisper

    captured = {}

    class Pipeline:
        def __init__(self, model):
            pass

        def transcribe(self, audio, **kwargs):
            captured.update(kwargs)
            return iter(()), SimpleNamespace(language="en", language_probability=1.0, duration=1.0)

    monkeypatch.setattr(faster_whisper, "BatchedInferencePipeline", Pipeline)
    control = JobControl()
    control.batched = True
    FasterWhisperAdapter(lambda *_: None).transcribe(
        None, np.zeros(16000), language="en", beam_size=1, vad_filter=True, initial_prompt=None, control=control)
    options = captured["vad_parameters"]
    assert options.min_silence_duration_ms == 160
    assert options.max_speech_duration_s == 30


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
    monkeypatch.setattr(transcript_checks, "_speech_spans", lambda audio, **_kwargs: [(0.0, 30.0)])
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


def _lines(*texts, **signals):
    return [{"start": float(i * 2), "end": float(i * 2 + 2), "text": text, **signals} for i, text in enumerate(texts)]


@pytest.mark.parametrize("texts", [
    ["Yes? Yes? No. No. Thank you. Thank you."],
    ["Yes, yes, yes, yes, yes, yes, yes."],
    ["Yes."] * 5,
    ["No, no, no, no, no, no, that is not what I meant at all. Go, go, go, go."],
    ["Let it be. Let it be. Let it be. Let it be. Whisper words of wisdom. Let it be."],
    ["Row, Row, Row your boat.", "Gently down the stream.", "Marily, Marily, Marily, Marily.", "Life is better dream.",
     "Row, Row, Row your boat.", "Row, Row, Row your boat."],
    ["We need apples, we need bananas, we need cherries, we need bread, we need butter, we need milk, we need eggs."],
    ["1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12."],
])
def test_ordinary_repetition_is_not_called_a_loop(texts):
    assert transcript_checks.invented_text(_lines(*texts, avg_logprob=-0.34, no_speech_prob=0.3)) == []


@pytest.mark.parametrize("texts", [
    ["A"] * 27,                                             # tiny model on clicks
    ["B-" * 200],                                           # the same, as one line
    ["Fine so far.", *["I'm going to go to the next one."] * 6],
    ["ご視聴ありがとうございました" * 12],
])
def test_a_loop_is_reported_as_a_hint(texts):
    [warning] = transcript_checks.invented_text(_lines(*texts))
    assert warning["code"] == "repeated_text" and "only a hint" in warning["message"]
    assert warning["end"] == len(texts) * 2


@pytest.mark.parametrize(("text", "logprob", "silence", "doubted"), [
    ("you", -0.62, 0.94, True),          # tiny model on silence
    ("You", -0.93, 0.98, True),          # on noise
    ("massive time bump", -4.74, 0.47, True),  # on a beeping tone
    ("We ship the new build.", -0.58, 0.25, False),  # speech under heavy noise
    ("Thank you.", -0.2, 0.9, False),
    (".........", -2.78, 0.47, False),
    ("Imported line", None, None, False),
])
def test_lines_the_model_doubted_are_reported(text, logprob, silence, doubted):
    info = {"language": "en"}
    found = transcript_checks.warnings_for("en", info, [], heard_speech=False,
                                           rows=_lines(text, avg_logprob=logprob, no_speech_prob=silence))
    assert [w["code"] for w in found] == (["doubtful_text"] if doubted else [])


QWEN = "mlx-community/Qwen3-ASR-0.6B-8bit"
PARAKEET = "mlx-community/parakeet-tdt-0.6b-v3"
LOOP = "I'm going to go to the next one. " * 6


class _MlxResult:
    def __init__(self, text, sentences=None):
        self.text = text
        self.language = ["English"]
        self.sentences = sentences or []


def _mlx_job(monkeypatch, model_id, result, spans, seconds=30.0):
    from backend.runtimes import MlxAudioAdapter

    _media_tools(monkeypatch, duration=seconds)

    class Fake:
        def generate(self, audio, **kwargs):
            return result

    adapter = MlxAudioAdapter(snapshot=lambda repo: repo, loader=lambda path: Fake(),
                              to_array=lambda audio: audio, speech=lambda audio: list(spans))
    client = TestClient(create_app(ModelManager(adapters={"mlx-audio": adapter})),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
    job_id = client.post("/api/jobs", files={"file": ("clip.wav", io.BytesIO(b"audio"), "audio/wav")},
                         data={"model": model_id}).json()["id"]
    return _finished(client, job_id)


def test_qwen_looping_text_is_warned_with_approximate_times(monkeypatch, data_dir):
    job = _mlx_job(monkeypatch, QWEN, _MlxResult(LOOP), [(0.0, 4.0)], seconds=4.0)
    codes = [warning["code"] for warning in job["info"]["warnings"]]
    assert "repeated_text" in codes
    assert "approximate_times" in codes
    assert all("Whisper" not in warning["message"] for warning in job["info"]["warnings"]
               if warning["code"] == "repeated_text")


def test_parakeet_sparse_speech_is_warned(monkeypatch, data_dir):
    monkeypatch.setattr(transcript_checks, "_speech_spans", lambda audio, **_kwargs: [(0.0, 30.0)])
    sentence = SimpleNamespace(start=0.0, end=1.0, text=" hi ")
    job = _mlx_job(monkeypatch, PARAKEET, _MlxResult("hi", [sentence]), [(0.0, 30.0)])
    assert [warning["code"] for warning in job["info"]["warnings"]] == ["sparse_text"]


def test_parakeet_sparse_warnings_use_whisper_speech_defaults(monkeypatch, data_dir):
    seen = {"mlx": 0}

    def mlx_spans(audio):
        seen["mlx"] += 1
        return []

    monkeypatch.setattr(transcript_checks, "_speech_spans", lambda audio, **_kwargs: [(0.0, 30.0)])
    from backend.runtimes import MlxAudioAdapter

    _media_tools(monkeypatch, duration=30.0)

    class Fake:
        def generate(self, audio, **kwargs):
            return _MlxResult("hi", [SimpleNamespace(start=0.0, end=1.0, text=" hi ")])

    adapter = MlxAudioAdapter(snapshot=lambda repo: repo, loader=lambda path: Fake(),
                              to_array=lambda audio: audio, speech=mlx_spans)
    client = TestClient(create_app(ModelManager(adapters={"mlx-audio": adapter})),
                        base_url="http://127.0.0.1", client=("127.0.0.1", 12345))
    job_id = client.post("/api/jobs", files={"file": ("clip.wav", io.BytesIO(b"audio"), "audio/wav")},
                         data={"model": PARAKEET}).json()["id"]
    job = _finished(client, job_id)
    assert seen["mlx"] == 0
    assert [warning["code"] for warning in job["info"]["warnings"]] == ["sparse_text"]


def test_qwen_sparse_warnings_use_the_pause_cuts_the_model_heard(monkeypatch, data_dir):
    seen = {"whisper": 0}

    def whisper_spans(audio, **_kwargs):
        seen["whisper"] += 1
        return []

    monkeypatch.setattr(transcript_checks, "_speech_spans", whisper_spans)
    job = _mlx_job(monkeypatch, QWEN, _MlxResult("hi"), [(0.0, 30.0)])
    assert seen["whisper"] == 0
    assert "sparse_text" in [warning["code"] for warning in job["info"]["warnings"]]
