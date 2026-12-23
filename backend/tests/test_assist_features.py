"""Saved vocabulary, live caption previews, translation and re-run settings."""
import io
import json
import re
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

    def snapshot(self):
        return []

    def transcribe(self, path, **options):
        self.calls.append(options)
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
    assert client.post("/api/live", files={"file": ("live.wav", _wav(61))}).status_code == 422
    assert client.post("/api/live", files={"file": ("live.wav", _wav(1))}, data={"model": "nope"}).status_code == 422
    assert client.post("/api/live", files={"file": ("live.wav", b"x" * (5 * 1024 * 1024))}).status_code == 413


def test_a_transcript_is_translated_line_by_line_and_saved_per_language(client, monkeypatch):
    client.app.state.models.text = "hello\nthere <<9>>"
    job = submit(client)
    sent = []

    def fake(key, messages, **_):
        sent.append(messages)
        numbers = re.findall(r"^<<(\d+)>>", messages[1]["content"], re.MULTILINE)
        return "\n".join(f"<<{n}>> bonjour" for n in numbers)

    monkeypatch.setattr(nim, "send_chat", fake)
    monkeypatch.setattr(nim, "configured_keys", lambda: [("K", "test-key")])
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
    monkeypatch.setattr(nim, "configured_keys", lambda: [("K", "test-key")])
    assert client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).status_code == 502
    assert client.get(f"/api/jobs/{job['id']}").json()["ai_results"] == []
    monkeypatch.setattr(nim, "configured_keys", lambda: [])
    assert client.post(f"/api/jobs/{job['id']}/translation", json={"language": "fr"}).status_code == 503


def test_a_translation_that_cannot_be_saved_is_still_returned(client, monkeypatch):
    job = submit(client)
    monkeypatch.setattr(nim, "send_chat", lambda *a, **k: "<<1>> bonjour")
    monkeypatch.setattr(nim, "configured_keys", lambda: [("K", "test-key")])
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


def test_long_transcripts_are_translated_in_batches(monkeypatch):
    calls = []

    def fake(key, messages, **_):
        numbers = re.findall(r"^<<(\d+)>>", messages[1]["content"], re.MULTILINE)
        calls.append(len(numbers))
        return "\n".join(f"<<{n}>> ok{n}" for n in numbers)

    monkeypatch.setattr(nim, "send_chat", fake)
    texts, _ = nim.translate(["word " * 200] * 12, "French", [("K", "test-key")])
    assert len(texts) == 12 and len(calls) > 1 and sum(calls) == 12


def test_a_second_engine_on_the_same_data_leaves_the_first_ones_jobs_alone(client, tmp_path, monkeypatch):
    client.app.state.store.save_job(app_module.Job(id="running-elsewhere", status="running"))
    with make(tmp_path, monkeypatch) as second:  # started while `client` still runs
        assert second.get("/api/jobs/running-elsewhere").json()["status"] == "running"
    client.__exit__(None, None, None)
    with make(tmp_path, monkeypatch) as later:  # the first engine has stopped, so this one recovers
        assert later.get("/api/jobs/running-elsewhere").json()["status"] == "failed"
    client.__enter__()
