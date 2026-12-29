"""Saved vocabulary, live caption previews, translation and re-run settings."""
import io
import json
import re
import threading
import wave

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import nim, vocabulary
from backend.job_store import StorageError


class Manager:
    adapters = {"faster-whisper": None}

    def __init__(self):
        self.calls, self.text = [], "We use cube ernetes and Cube Ernetes daily"
        self.started, self.release = threading.Event(), None

    def snapshot(self):
        return []

    def unload(self):
        return {"unloaded": [], "loaded_models": []}

    def load(self, model, compute_type, runtime="faster-whisper"):
        return {"model": model, "compute_type": compute_type, "loaded": True, "runtime": runtime,
                "warmup": "complete", "device": "cpu"}

    def transcribe(self, path, **options):
        self.calls.append(options)
        self.started.set()
        if self.release:
            assert self.release.wait(10)
        return [{"start": 0.0, "end": 1.0, "text": self.text}], {"language": "en", "duration": 1.0}


def make(tmp_path, monkeypatch, name="data"):
    monkeypatch.setenv("WHISPER_DATA_DIR", str(tmp_path / name))
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    return TestClient(app_module.create_app(Manager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "_require_audio", lambda *a, **k: None)
    with make(tmp_path, monkeypatch) as value:
        yield value


def submit(client, **data):
    response = client.post("/api/jobs", files={"file": ("talk.wav", b"sound")}, data=data)
    assert response.status_code == 202, response.text
    return client.get(f"/api/jobs/{response.json()['id']}", params={"wait": 10}).json()


FIX = {"from": "cube ernetes", "to": "Kubernetes"}


def test_saved_words_are_hinted_and_fixed_and_the_raw_text_can_be_restored(client):
    saved = client.put("/api/vocabulary", json={"terms": [" Kubernetes ", "kubernetes", ""], "replacements": [FIX]})
    assert saved.json() == {"terms": ["Kubernetes"], "replacements": [FIX]}
    job = submit(client, initial_prompt="A meeting.")
    assert client.app.state.models.calls[-1]["initial_prompt"] == "A meeting., Kubernetes"
    assert job["segments"][0]["text"] == "We use Kubernetes and Kubernetes daily"
    assert job["info"]["vocabulary_fixes"] == 2 and job["edited_at"]
    assert job["info"]["vocabulary_edited_at"] == job["edited_at"]  # so the app can tell fixes from a person's edit
    restored = client.post(f"/api/jobs/{job['id']}/restore").json()
    assert restored["segments"][0]["text"] == "We use cube ernetes and Cube Ernetes daily"


def test_without_fixes_a_transcript_is_not_marked_as_edited(client):
    job = submit(client)
    assert job["edited_at"] is None and "vocabulary_fixes" not in job["info"]
    assert client.app.state.models.calls[-1]["initial_prompt"] is None


def test_fixes_match_whole_words_do_not_chain_and_work_without_spaces():
    words = vocabulary.Vocabulary(replacements=[{"from": "cat", "to": "dog"}, {"from": "dog", "to": "eel"},
                                                {"from": "東京", "to": "京都"}, {"from": "C++", "to": "Rust"}])
    rows, count = vocabulary.apply(words, [{"text": "Cat category dog. C++ 東京都 (cat)"}])
    assert rows[0]["text"] == "dog category eel. Rust 京都都 (dog)" and count == 5
    assert vocabulary.apply(vocabulary.Vocabulary(), rows) == (rows, 0)


def test_korean_fixes_match_whole_words():
    words = vocabulary.Vocabulary(replacements=[{"from": "서울", "to": "부산"}])
    rows, count = vocabulary.apply(words, [{"text": "서울시 회의에서 서울 이야기를 했다"}])
    assert rows[0]["text"] == "서울시 회의에서 부산 이야기를 했다" and count == 1


def test_korean_fixes_keep_attached_particles():
    words = vocabulary.Vocabulary(replacements=[{"from": "서울", "to": "부산"}])
    rows, count = vocabulary.apply(words, [{"text": "서울에서 회의를 했다. 서울은 크다. 서울시도 서울이야기도 서울역"}])
    assert rows[0]["text"] == "부산에서 회의를 했다. 부산은 크다. 서울시도 서울이야기도 서울역" and count == 2
    stacked, stacked_count = vocabulary.apply(words, [{"text": "서울에서도 만났다"}])
    assert stacked[0]["text"] == "부산에서도 만났다" and stacked_count == 1


def test_a_korean_job_fix_does_not_rewrite_a_longer_word(client):
    client.app.state.models.text = "서울시 회의에서 서울 이야기를 했다"
    assert client.put("/api/vocabulary", json={"replacements": [{"from": "서울", "to": "부산"}]}).status_code == 200
    job = submit(client)
    assert job["segments"][0]["text"] == "서울시 회의에서 부산 이야기를 했다"
    assert job["info"]["vocabulary_fixes"] == 1


def test_a_korean_job_fix_rewrites_a_word_with_a_particle(client):
    client.app.state.models.text = "서울에서 서울시 회의를 했다"
    assert client.put("/api/vocabulary", json={"replacements": [{"from": "서울", "to": "부산"}]}).status_code == 200
    job = submit(client)
    assert job["segments"][0]["text"] == "부산에서 서울시 회의를 했다"
    assert job["info"]["vocabulary_fixes"] == 1


def test_bad_vocabulary_is_refused_and_a_backup_carries_it(client, tmp_path, monkeypatch):
    assert client.put("/api/vocabulary", json={"terms": ["x" * 81]}).status_code == 422
    assert client.put("/api/vocabulary", json={"replacements": [{"from": "", "to": "a"}]}).status_code == 422
    client.put("/api/vocabulary", json={"terms": ["Ada"]})
    backup = client.get("/api/backup").content
    with make(tmp_path, monkeypatch, "other") as other:
        assert other.post("/api/restore", files={"file": ("b.zip", backup)}).status_code == 200
        assert other.get("/api/vocabulary").json()["terms"] == ["Ada"]


def test_a_rerun_uses_the_first_settings_unless_told_otherwise(client):
    first = submit(client, keep_audio="true", language="fr", beam_size="7", vad_filter="false", model="tiny")

    def rerun(**data):
        response = client.post(f"/api/jobs/{first['id']}/rerun", data=data)
        assert response.status_code == 202, response.text
        return client.get(f"/api/jobs/{response.json()['id']}", params={"wait": 10}).json()

    marked = submit(client, keep_audio="true", mark_unsure="true", initial_prompt="Names: Ada")
    repeat = client.post(f"/api/jobs/{marked['id']}/rerun").json()["id"]
    client.get(f"/api/jobs/{repeat}", params={"wait": 10})
    assert client.app.state.models.calls[-1]["initial_prompt"] == "Names: Ada"
    assert client.app.state.models.calls[-1]["control"].mark_unsure
    stored = client.app.state.store.load_job(repeat)
    assert (stored.initial_prompt, stored.mark_unsure) == ("Names: Ada", True)

    again = rerun()
    assert (again["model"], again["language"], again["beam_size"], again["vad_filter"]) == ("tiny", "fr", 7, False)
    changed = rerun(language="auto", beam_size="3", model="base")
    assert (changed["model"], changed["language"], changed["beam_size"], changed["compute_type"]) == (
        "base", None, 3, "int8")


def test_a_rerun_hints_saved_vocabulary_terms(client):
    kept = submit(client, keep_audio="true")
    assert client.put("/api/vocabulary", json={"terms": ["Kubernetes"]}).status_code == 200
    response = client.post(f"/api/jobs/{kept['id']}/rerun")
    assert response.status_code == 202, response.text
    job = client.get(f"/api/jobs/{response.json()['id']}", params={"wait": 10}).json()
    assert job["status"] == "completed"
    assert client.app.state.models.calls[-1]["initial_prompt"] == "Kubernetes"


def test_a_rerun_applies_saved_vocabulary_fixes(client):
    kept = submit(client, keep_audio="true")
    assert client.put("/api/vocabulary", json={"replacements": [FIX]}).status_code == 200
    response = client.post(f"/api/jobs/{kept['id']}/rerun")
    assert response.status_code == 202, response.text
    job = client.get(f"/api/jobs/{response.json()['id']}", params={"wait": 10}).json()
    assert job["status"] == "completed"
    assert job["segments"][0]["text"] == "We use Kubernetes and Kubernetes daily"
    assert job["info"]["vocabulary_fixes"] == 2


def _wav(seconds):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


def test_a_live_caption_returns_words_and_saves_nothing(client):
    client.put("/api/vocabulary", json={"replacements": [FIX]})
    response = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert response.status_code == 200, response.text
    assert response.json()["segments"][0]["text"] == "We use Kubernetes and Kubernetes daily"
    assert client.get("/api/jobs").json()["total"] == 0


def test_a_live_caption_hints_saved_vocabulary_terms(client):
    assert client.put("/api/vocabulary", json={"terms": ["Kubernetes"]}).status_code == 200
    response = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert response.status_code == 200, response.text
    assert client.app.state.models.calls[-1]["initial_prompt"] == "Kubernetes"


def test_a_live_caption_refuses_a_long_clip_unknown_model_and_oversize_upload(client):
    assert client.post("/api/live", files={"file": ("live.wav", _wav(61))}).status_code == 422
    assert client.post("/api/live", files={"file": ("live.wav", _wav(1))}, data={"model": "nope"}).status_code == 422
    assert client.post("/api/live", files={"file": ("live.wav", b"x" * (5 * 1024 * 1024))}).status_code == 413


def test_a_live_caption_is_refused_while_a_job_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    job_id = client.post("/api/jobs", files={"file": ("talk.wav", b"sound")}).json()["id"]
    assert models.started.wait(5)
    busy = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert busy.status_code == 429, busy.text
    assert busy.json()["detail"] == "Live captions pause while something else is being transcribed"
    models.release.set()
    assert client.get(f"/api/jobs/{job_id}", params={"wait": 10}).json()["status"] == "completed"
    models.release = None
    models.started.clear()
    done = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert done.status_code == 200, done.text


def test_a_live_caption_is_refused_while_another_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    assert models.started.wait(5)
    busy = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert busy.status_code == 429, busy.text
    assert busy.json()["detail"] == "Live captions pause while something else is being transcribed"
    models.release.set()
    worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    done = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})
    assert done.status_code == 200, done.text


def test_a_job_is_refused_while_a_live_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    assert models.started.wait(5)
    busy = client.post("/api/jobs", files={"file": ("talk.wav", b"sound")})
    assert busy.status_code == 429, busy.text
    assert busy.json()["detail"] == "A live caption is running; wait for it to finish before starting a transcription"
    models.release.set()
    worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    job = client.post("/api/jobs", files={"file": ("talk.wav", b"sound")})
    assert job.status_code == 202, job.text
    assert client.get(f"/api/jobs/{job.json()['id']}", params={"wait": 10}).json()["status"] == "completed"


def test_a_batch_is_refused_while_a_live_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    assert models.started.wait(5)
    busy = client.post("/api/batches", files=[("files", ("talk.wav", b"sound"))])
    assert busy.status_code == 429, busy.text
    assert busy.json()["detail"] == "A live caption is running; wait for it to finish before starting a transcription"
    models.release.set()
    worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    batch = client.post("/api/batches", files=[("files", ("talk.wav", b"sound"))])
    assert batch.status_code == 202, batch.text
    job_id = batch.json()["jobs"][0]["id"]
    assert client.get(f"/api/jobs/{job_id}", params={"wait": 10}).json()["status"] == "completed"


def test_a_rerun_is_refused_while_a_live_caption_is_running(client):
    kept = submit(client, keep_audio="true")
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    assert models.started.wait(5)
    busy = client.post(f"/api/jobs/{kept['id']}/rerun")
    assert busy.status_code == 429, busy.text
    assert busy.json()["detail"] == "A live caption is running; wait for it to finish before starting a transcription"
    models.release.set()
    worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    rerun = client.post(f"/api/jobs/{kept['id']}/rerun")
    assert rerun.status_code == 202, rerun.text
    assert client.get(f"/api/jobs/{rerun.json()['id']}", params={"wait": 10}).json()["status"] == "completed"


def test_unload_is_refused_while_a_live_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert models.started.wait(5)
        busy = client.post("/api/models/unload")
        assert busy.status_code == 409, busy.text
        assert "transcription is running" in busy.json()["detail"]
    finally:
        models.release.set()
        worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    assert client.post("/api/models/unload").status_code == 200


def test_load_is_refused_while_a_live_caption_is_running(client):
    models = client.app.state.models
    models.release = threading.Event()
    first: dict[str, object] = {}

    def run():
        first["response"] = client.post("/api/live", files={"file": ("live.wav", _wav(2))}, data={"model": "tiny"})

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert models.started.wait(5)
        busy = client.post("/api/models/load", json={"model": "tiny", "compute_type": "int8"})
        assert busy.status_code == 409, busy.text
        assert "transcription is running" in busy.json()["detail"]
    finally:
        models.release.set()
        worker.join(5)
    assert first["response"].status_code == 200
    models.release = None
    models.started.clear()
    assert client.post("/api/models/load", json={"model": "tiny", "compute_type": "int8"}).status_code == 200


def test_a_transcript_is_translated_line_by_line_and_saved_per_language(client, monkeypatch):
    client.app.state.models.text = "hello\nthere <<9>>"
    job = submit(client)
    sent = []

    def fake(key, messages, **_):
        sent.append(messages)
        numbers = re.findall(r"^<<(\d+)>>", messages[1]["content"], re.MULTILINE)
        return "\n".join(f"<<{n}>> bonjour" for n in numbers)

    monkeypatch.setattr(nim, "send_chat", fake)
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    result = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "FR"}).json()
    assert result["items"] == [{"start": 0.0, "end": 1.0, "text": "bonjour"}] and result["language"] == "fr"
    assert sent[0][1]["content"] == "<<1>> hello there < <9>>" and "French" in sent[0][0]["content"]
    client.post(f"/api/jobs/{job['id']}/translation", json={"language": "de"})
    client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"})
    saved = client.get(f"/api/jobs/{job['id']}").json()["ai_results"]
    assert sorted(item["language"] for item in saved) == ["de", "fr"]
    assert client.post(f"/api/jobs/{job['id']}/translation", json={"language": "xx"}).status_code == 422
    assert json.dumps(saved)


def test_a_translation_with_missing_lines_fails_and_nothing_is_saved(client, monkeypatch):
    job = submit(client)
    monkeypatch.setattr(nim, "send_chat", lambda *a, **k: "sure, here you go")
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    assert client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).status_code == 502
    assert client.get(f"/api/jobs/{job['id']}").json()["ai_results"] == []
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [])
    assert client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).status_code == 503


def test_cancelling_a_translation_stops_the_server_and_does_not_save_the_result(client, monkeypatch):
    job = submit(client)
    started = threading.Event()
    release = threading.Event()

    def send(_api_key, messages, **_options):
        started.set()
        assert release.wait(5)
        numbers = re.findall(r"^<<(\d+)>>", messages[1]["content"], re.MULTILINE)
        return "\n".join(f"<<{n}>> bonjour" for n in numbers)

    monkeypatch.setattr(nim, "send_chat", send)
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    outcome: dict[str, object] = {}

    def run():
        outcome["response"] = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"})

    worker = threading.Thread(target=run)
    worker.start()
    assert started.wait(5)
    cancel = client.post(f"/api/jobs/{job['id']}/translation/cancel", json={"language": "fr"})
    release.set()
    worker.join(5)
    assert cancel.status_code == 200
    assert outcome["response"].status_code == 409
    assert client.get(f"/api/jobs/{job['id']}").json()["ai_results"] == []


def test_cancelling_a_translation_stops_waiting_for_the_nim_http_call(client, monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer

    job = submit(client)
    started = threading.Event()
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            started.set()
            release.wait(8)
            body = b'{"choices":[{"message":{"content":"<<1>> bonjour"}}]}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(nim, "ENDPOINT", f"http://127.0.0.1:{server.server_port}/v1/chat/completions")
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    outcome: dict[str, object] = {}

    def run():
        outcome["response"] = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"})

    worker = threading.Thread(target=run)
    worker.start()
    try:
        assert started.wait(5)
        cancel = client.post(f"/api/jobs/{job['id']}/translation/cancel", json={"language": "fr"})
        worker.join(2)
        assert cancel.status_code == 200
        assert not worker.is_alive()
        assert outcome["response"].status_code == 409
        assert client.get(f"/api/jobs/{job['id']}").json()["ai_results"] == []
    finally:
        release.set()
        worker.join(5)
        server.shutdown()
        server.server_close()


def test_a_translation_that_cannot_be_saved_is_still_returned(client, monkeypatch):
    job = submit(client)
    monkeypatch.setattr(nim, "send_chat", lambda *a, **k: "<<1>> bonjour")
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    kept = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).json()

    def refuse(_job):
        raise StorageError("disk full")

    with monkeypatch.context() as broken:
        broken.setattr(client.app.state.store, "save_job", refuse)
        reply = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "de"})
    assert reply.status_code == 200
    assert reply.json()["text"] == "bonjour" and reply.json()["saved"] is False and reply.json()["warning"]
    # Only what reached the database is reported.
    assert client.get(f"/api/jobs/{job['id']}").json()["ai_results"] == [kept]


def test_a_translation_keeps_the_token_counts_nim_returned(client, monkeypatch):
    client.app.state.models.text = "hello there"

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            return json.dumps({
                "choices": [{"message": {"content": "<<1>> bonjour"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15},
            }).encode()

    monkeypatch.setattr(nim.urllib.request, "urlopen", lambda request, timeout: Reply())
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "test-key")])
    job = submit(client)
    result = client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).json()
    assert result["usage"] == {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}


def test_long_transcripts_are_translated_in_batches(monkeypatch):
    calls = []

    def fake(key, messages, **_):
        numbers = re.findall(r"^<<(\d+)>>", messages[1]["content"], re.MULTILINE)
        calls.append(len(numbers))
        return "\n".join(f"<<{n}>> ok{n}" for n in numbers)

    monkeypatch.setattr(nim, "send_chat", fake)
    texts, _, _usage = nim.translate(["word " * 200] * 12, "French", [("K", "test-key")])
    assert len(texts) == 12 and len(calls) > 1 and sum(calls) == 12


def test_a_second_engine_on_the_same_data_leaves_the_first_ones_jobs_alone(client, tmp_path, monkeypatch):
    client.app.state.store.save_job(app_module.Job(id="running-elsewhere", status="running"))
    with make(tmp_path, monkeypatch) as second:  # started while `client` still runs
        assert second.get("/api/jobs/running-elsewhere").json()["status"] == "running"
    client.__exit__(None, None, None)
    with make(tmp_path, monkeypatch) as later:  # the first engine has stopped, so this one recovers
        assert later.get("/api/jobs/running-elsewhere").json()["status"] == "failed"
    client.__enter__()
