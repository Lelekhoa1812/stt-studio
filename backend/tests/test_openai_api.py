"""The OpenAI-compatible routes under /v1."""
import io
import threading
import wave

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import audio_timeline
from backend.runtimes import FasterWhisperAdapter, _with_offset

URL, TRANSLATE = "/v1/audio/transcriptions", "/v1/audio/translations"


class Manager:
    adapters = {"faster-whisper": None}

    def __init__(self):
        self.calls, self.paths, self.error = [], [], None
        self.started, self.release = threading.Event(), None
        self.text = "Hello there."

    def snapshot(self):
        return []

    def transcribe(self, path, **options):
        assert path.is_file()
        self.paths.append(path)
        self.calls.append(options)
        self.started.set()
        if self.release:
            assert self.release.wait(10)
        if self.error:
            raise self.error
        control = options.get("control")
        row = {"start": 0.0, "end": 1.5, "text": self.text, "avg_logprob": -0.1, "no_speech_prob": 0.01}
        if control is not None and control.word_timestamps:
            row["words"] = [{"word": "Hello", "start": 0.0, "end": 0.5}, {"word": "there.", "start": 0.5, "end": 1.5}]
        return [row], {"language": "en", "duration": 1.5}


@pytest.fixture
def cached(monkeypatch):
    names = {"Systran/faster-whisper-small"}
    monkeypatch.setattr(app_module, "_model_is_cached", lambda repository: repository in names)
    return names


@pytest.fixture
def client(tmp_path, monkeypatch, cached):
    monkeypatch.setattr(app_module, "_require_audio", lambda *a, **k: None)
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    monkeypatch.setattr(app_module, "MAX_ACTIVE_JOBS", 1)  # the limit these tests check is one job
    api = app_module.create_app(Manager())
    with TestClient(api, base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as value:
        yield value


def post(client, url=URL, headers=None, **data):
    return client.post(url, files={"file": ("talk.wav", b"sound")}, data={"model": "whisper-1", **data},
                       headers=headers)


def test_saved_vocabulary_is_hinted_and_fixed_on_the_openai_route(client):
    assert client.put("/api/vocabulary", json={"terms": ["Kubernetes"],
                                               "replacements": [{"from": "cube ernetes", "to": "Kubernetes"}]}).status_code == 200
    client.app.state.models.text = "We use cube ernetes daily."
    response = post(client, prompt="A meeting.")
    assert response.status_code == 200, response.text
    assert response.json() == {"text": "We use Kubernetes daily."}
    assert client.app.state.models.calls[-1]["initial_prompt"] == "A meeting., Kubernetes"


def test_the_answer_is_returned_and_nothing_is_kept(client):
    response = post(client, prompt="A meeting.", temperature="0.4", language="en")
    assert response.status_code == 200, response.text
    assert response.json() == {"text": "Hello there."}
    models = client.app.state.models
    call = models.calls[0]
    assert (call["model"], call["task"], call["language"], call["initial_prompt"]) == (
        "small", "transcribe", "en", "A meeting.")
    assert call["control"].temperature == 0.4
    assert not models.paths[0].exists()
    assert client.get("/api/jobs").json()["total"] == 0 and client.app.state.jobs == {}


def test_every_response_format(client):
    assert post(client, response_format="text").text == "Hello there.\n"
    assert post(client, response_format="srt").text == "1\n00:00:00,000 --> 00:00:01,500\nHello there.\n"
    assert post(client, response_format="vtt").text.startswith("WEBVTT\n\n00:00:00.000 --> 00:00:01.500")
    body = post(client, response_format="verbose_json").json()
    assert (body["task"], body["language"], body["duration"], body["text"]) == ("transcribe", "english", 1.5,
                                                                              "Hello there.")
    assert body["segments"][0]["id"] == 0 and body["segments"][0]["avg_logprob"] == -0.1 and "words" not in body


def test_word_times_in_the_spelling_the_official_client_sends(client):
    body = post(client, response_format="verbose_json", **{"timestamp_granularities[]": ["word"]}).json()
    assert [word["word"] for word in body["words"]] == ["Hello", "there."] and "segments" not in body
    both = post(client, response_format="verbose_json", timestamp_granularities=["word", "segment"]).json()
    assert both["words"] and both["segments"]


def test_translation(client):
    response = post(client, TRANSLATE, response_format="verbose_json")
    assert response.json()["task"] == "translate" and response.json()["language"] == "english"
    assert client.app.state.models.calls[0]["task"] == "translate"


@pytest.mark.parametrize("url, data, param", [
    (URL, {"stream": "true"}, "stream"),
    (URL, {"include[]": "logprobs"}, "include[]"),
    (URL, {"chunking_strategy": "auto"}, "chunking_strategy"),
    (TRANSLATE, {"timestamp_granularities[]": "word"}, "timestamp_granularities[]"),
    (URL, {"response_format": "diarized_json"}, "response_format"),
    (URL, {"timestamp_granularities[]": "word"}, "timestamp_granularities"),
    (URL, {"temperature": "2"}, "temperature"),
    (URL, {"temperature": "nan"}, "temperature"),
    (URL, {"model": ""}, "model"),
    (URL, {"language": "xx"}, None),
    (URL, {"prompt": "x" * 1001}, None),
])
def test_refusals_have_openai_shape(client, url, data, param):
    response = post(client, url, **data)
    assert response.status_code == 400, response.text
    error = response.json()["error"]
    assert error["type"] == "invalid_request_error" and error["param"] == param and error["message"]
    assert client.app.state.models.calls == []


def test_a_missing_file_is_refused(client):
    assert client.post(URL, data={"model": "whisper-1"}).json()["error"]["param"] == "file"


def test_models_and_names_never_start_a_download(client, cached):
    assert [m["id"] for m in client.get("/v1/models").json()["data"]] == ["whisper-1", "small"]
    assert post(client, model="gpt-4o-transcribe").status_code == 200
    refused = post(client, model="large-v3")
    assert refused.status_code == 404 and refused.json()["error"]["code"] == "model_not_found"
    assert post(client, model="someone/unknown-model").status_code == 200
    assert {call["model"] for call in client.app.state.models.calls} == {"small"}
    cached.clear()
    assert post(client).status_code == 503
    assert client.get("/v1/models").json()["data"] == []


def test_an_english_only_model_is_not_given_another_language(client, cached):
    cached.clear()
    cached.add("Systran/faster-whisper-base.en")
    assert post(client, language="fr").status_code == 503
    assert post(client, TRANSLATE).status_code == 503
    assert post(client).status_code == 200


def test_it_shares_the_job_limit(client):
    models = client.app.state.models
    models.release = threading.Event()
    first = []
    thread = threading.Thread(target=lambda: first.append(post(client)))
    thread.start()
    assert models.started.wait(10)
    busy = post(client)
    assert busy.status_code == 429 and busy.json()["error"]["type"] == "rate_limit_error"
    assert client.post("/api/jobs", files={"file": ("talk.wav", b"sound")}).status_code == 429
    models.release.set()
    thread.join(10)
    assert first[0].status_code == 200


def _wav(seconds=2):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


def test_it_refuses_a_transcription_while_a_live_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    assert models.started.wait(5)
    busy = post(client)
    assert busy.status_code == 429, busy.text
    assert busy.json()["error"]["type"] == "rate_limit_error"
    assert busy.json()["error"]["message"] == (
        "A live caption is running; wait for it to finish before starting a transcription")
    models.release.set()
    worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    assert post(client).status_code == 200


def test_a_failure_is_reported_and_cleans_up(client):
    client.app.state.models.error = RuntimeError("boom")
    response = post(client)
    assert response.status_code == 500 and "boom" in response.json()["error"]["message"]
    assert not client.app.state.models.paths[0].exists() and client.app.state.jobs == {}


def test_the_loopback_and_origin_rules_cover_these_routes(client, monkeypatch):
    foreign = post(client, headers={"Origin": "https://example.com"})
    assert foreign.status_code == 403 and foreign.json()["error"]["type"] == "permission_error"
    assert "access-control-allow-origin" not in foreign.headers
    assert client.get("/v1/models", headers={"Host": "example.com"}).status_code == 403
    remote = TestClient(client.app, base_url="http://127.0.0.1", client=("10.0.0.2", 5000))
    assert remote.get("/v1/models").status_code == 403
    assert client.app.state.models.calls == []
    monkeypatch.setattr(app_module, "MAX_UPLOAD_BYTES", 4)
    large = post(client)
    assert large.status_code == 413 and large.json()["error"]["message"]


def test_uploads_larger_than_a_json_body_are_accepted(client):
    response = client.post(URL, files={"file": ("talk.wav", b"s" * (2 * 1024 * 1024))}, data={"model": "whisper-1"})
    assert response.status_code == 200, response.text


class _Segment:
    start, end, text, avg_logprob, no_speech_prob = 0.0, 1.0, " hi", -0.2, 0.1
    seek, tokens, temperature, compression_ratio = 0, [1], 0.4, 1.1
    words = [type("Word", (), {"word": " hi", "start": 0.0, "end": 1.0, "probability": 0.9})()]


def test_the_adapter_passes_temperature_and_returns_word_times():
    from backend.job_store import JobControl

    asked = {}

    class Model:
        def transcribe(self, audio, **options):
            asked.update(options)
            return [_Segment()], type("Info", (), {"language": "en", "duration": 1.0})()

    control = JobControl()
    control.temperature, control.word_timestamps, control.segment_detail = 0.4, True, True
    rows, _ = FasterWhisperAdapter().transcribe(Model(), None, language="en", beam_size=5, vad_filter=True,
                                                initial_prompt=None, control=control)
    assert asked["temperature"] == 0.4 and asked["word_timestamps"] is True
    assert rows[0]["tokens"] == [1] and rows[0]["words"] == [{"word": "hi", "start": 0.0, "end": 1.0}]
    assert _with_offset(rows, 10)[0]["words"][0]["start"] == 10


def test_a_broken_multipart_body_is_the_callers_error_in_openai_shape(client):
    response = client.post(URL, content=b"nonsense", headers={"Content-Type": "multipart/form-data"})
    assert response.status_code == 400 and response.json()["error"]["type"] == "invalid_request_error"


def test_one_listed_model_can_be_retrieved_by_name_and_an_unlisted_one_cannot(client):
    listed = client.get("/v1/models").json()["data"]
    for model in listed:
        assert client.get(f"/v1/models/{model['id']}").json() == model
    missing = client.get("/v1/models/org/not-here")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "model_not_found"


def test_the_openai_answer_says_when_the_recording_was_cut_at_fixed_times(client):
    manager: Manager = client.app.state.models
    plain = manager.transcribe

    def transcribe(path, **options):
        options["control"].silence_fallback = True
        return plain(path, **options)

    manager.transcribe = transcribe
    response = post(client, URL, response_format="verbose_json")
    assert response.status_code == 200, response.text
    assert {"code": "silence_fallback", "message": audio_timeline.SILENCE_FALLBACK_MESSAGE} in response.json()["warnings"]
