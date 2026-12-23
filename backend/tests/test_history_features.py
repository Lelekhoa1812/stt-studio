"""Tags, bulk delete, recording expiry, backup and restore, re-run, unsure words, and the served web app."""
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import audio_timeline


class Manager:
    adapters = {"faster-whisper": None}

    def __init__(self):
        self.calls = []

    def snapshot(self):
        return []

    def transcribe(self, path, *, control=None, **options):
        self.calls.append({**options, "mark_unsure": control.mark_unsure, "bytes": path.read_bytes()})
        row = {"start": 0.0, "end": 1.0, "text": "hello there"}
        if control.mark_unsure:
            row["unsure"] = ["there"]
        return [row], {"language": "en", "duration": 1.0}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WHISPER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    monkeypatch.setattr(app_module, "_require_audio", lambda *a, **k: None)
    monkeypatch.setattr(audio_timeline, "DAMAGED_MESSAGE", "damaged")
    with TestClient(app_module.create_app(Manager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as value:
        yield value


def submit(client, name="talk.wav", **data):
    response = client.post("/api/jobs", files={"file": (name, b"audio bytes " + name.encode())}, data=data)
    assert response.status_code == 202, response.text
    return finished(client, response.json()["id"])


def finished(client, job_id):
    return client.get(f"/api/jobs/{job_id}", params={"wait": 10}).json()


def test_tags_are_tidied_counted_and_filter_history(client):
    one, two = submit(client)["id"], submit(client, "other.wav")["id"]
    saved = client.put(f"/api/jobs/{one}/tags", json={"tags": ["  Client   work ", "client work", "", "Urgent"]})
    assert saved.json()["tags"] == ["Client work", "Urgent"]
    client.put(f"/api/jobs/{two}/tags", json={"tags": ["Urgent"]})
    assert client.get("/api/tags").json()["tags"] == [{"tag": "Client work", "count": 1}, {"tag": "Urgent", "count": 2}]
    assert [job["id"] for job in client.get("/api/jobs", params={"tag": "Client work"}).json()["jobs"]] == [one]
    assert client.get("/api/jobs", params={"tag": "Client"}).json()["total"] == 0
    other = submit(client, "third.wav")["id"]
    respelled = client.put(f"/api/jobs/{other}/tags", json={"tags": ["urgent", "Cafe\u0301\u0000"]}).json()["tags"]
    assert respelled == ["Urgent", "Caf\u00e9"]
    assert client.put(f"/api/jobs/{other}/tags", json={"tags": ["caf\u00e9"]}).json()["tags"] == ["caf\u00e9"]  # its only use
    assert client.put(f"/api/jobs/{one}/tags", json={"tags": ["x" * 41]}).status_code == 422
    assert client.put("/api/jobs/missing/tags", json={"tags": []}).status_code == 404


def test_several_jobs_are_deleted_at_once_and_unknown_ids_reported(client):
    one, two, three = (submit(client, f"{n}.wav", keep_audio="true")["id"] for n in range(3))
    result = client.post("/api/jobs/delete", json={"ids": [one, two, "nope", one]}).json()
    assert result == {"deleted": [one, two], "skipped": [{"id": "nope", "reason": "not found"}]}
    assert [job["id"] for job in client.get("/api/jobs").json()["jobs"]] == [three]
    assert client.get("/api/storage").json()["audio_files"] == 1
    assert client.post("/api/jobs/delete", json={"ids": []}).status_code == 422


def test_old_recordings_expire_only_once_a_limit_is_set(client):
    old, new = submit(client, "old.wav", keep_audio="true")["id"], submit(client, "new.wav", keep_audio="true")["id"]
    store = client.app.state.store
    job = store.load_job(old)
    job.created_at = time.time() - 40 * 86400
    store.save_job(job)
    assert client.get("/api/settings").json() == {"audio_retention_days": None}
    assert client.get("/api/settings", params={"preview_days": 30}).json()["would_delete"] == 1
    assert client.get(f"/api/jobs/{old}/audio").status_code == 200
    assert client.put("/api/settings", json={"audio_retention_days": 30}).json()["deleted_audio"] == 1
    assert client.get(f"/api/jobs/{old}/audio").status_code == 404
    assert client.get(f"/api/jobs/{old}").json()["segments"]  # the transcript stays
    assert client.get(f"/api/jobs/{new}/audio").status_code == 200
    assert client.put("/api/settings", json={"audio_retention_days": 0}).status_code == 422
    assert client.put("/api/settings", json={}).status_code == 422


def test_a_backup_restores_transcripts_tags_edits_and_recordings_elsewhere(client, tmp_path, monkeypatch):
    kept = submit(client, "kept.wav", keep_audio="true")
    plain = submit(client, "plain.wav")
    client.put(f"/api/jobs/{kept['id']}/tags", json={"tags": ["Clients"]})
    client.put(f"/api/jobs/{plain['id']}/segments", json={"segments": [{"start": 0, "end": 1, "text": "edited"}]})
    without = client.get("/api/backup").content
    with_audio = client.get("/api/backup", params={"include_audio": True}).content
    assert not [n for n in zipfile.ZipFile(io.BytesIO(without)).namelist() if n.startswith("audio/")]
    monkeypatch.setenv("WHISPER_DATA_DIR", str(tmp_path / "other"))
    with TestClient(app_module.create_app(Manager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as other:
        result = other.post("/api/restore", files={"file": ("b.zip", with_audio)}).json()
        assert result == {"restored": 2, "already_present": 0, "recordings": 1}
        assert other.get(f"/api/jobs/{kept['id']}").json()["tags"] == ["Clients"]
        assert other.get(f"/api/jobs/{kept['id']}/audio").content == b"audio bytes kept.wav"
        edited = other.get(f"/api/jobs/{plain['id']}").json()
        assert edited["segments"][0]["text"] == "edited" and edited["edited_at"]
        assert other.post(f"/api/jobs/{plain['id']}/restore").json()["segments"][0]["text"] == "hello there"
        assert other.get("/api/jobs", params={"q": "edited"}).status_code == 200
        again = other.post("/api/restore", files={"file": ("b.zip", with_audio)}).json()
        assert again == {"restored": 0, "already_present": 2, "recordings": 0}


def _zip(manifest, extra=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("history.json", manifest if isinstance(manifest, str) else json.dumps(manifest))
        for name, body in extra:
            archive.writestr(name, body)
    return buffer.getvalue()


def test_a_changed_or_foreign_backup_restores_nothing_and_writes_nowhere_else(client, tmp_path):
    row = {"id": "11111111-1111-1111-1111-111111111111", "status": "completed", "created_at": 1, "model": "tiny",
           "runtime": "faster-whisper", "compute_type": "int8", "segments": [], "audio_file": "../../escape.wav"}
    head = {"format": "stt-studio-backup", "version": 1}
    bad = [b"not a zip", _zip("{"), _zip({"format": "other"}), _zip({**head, "jobs": [{**row, "status": "running"}]}),
           _zip({**head, "jobs": [{**row, "segments": [{"text": 1}]}]}), _zip({**head, "jobs": [{**row, "id": "../x"}]})]
    ok = {**row, "audio_file": None}
    bad += [_zip({**head, "jobs": None}), _zip({**head, "batches": 5}), _zip({**head, "version": True, "jobs": [ok]}),
            _zip({**head, "jobs": [{**ok, "info": {"duration": float("nan")}}]}),
            _zip(json.dumps({**head, "jobs": [{**ok, "info": {"duration": 1}}]}).replace('"duration": 1', '"duration": 1e999')),
            _zip({**head, "jobs": [{**ok, "info": {"note": "\ud800"}}]}),
            _zip({**head, "jobs": [{**ok, "segments": [{"start": 0, "end": 1, "text": "x", "speaker": 4}]}]})]
    for body in bad:
        assert client.post("/api/restore", files={"file": ("b.zip", body)}).status_code == 422
    assert client.get("/api/jobs").json()["total"] == 0
    sneaky = _zip({**head, "jobs": [row]}, [("audio/../../escape.wav", b"x")])
    assert client.post("/api/restore", files={"file": ("b.zip", sneaky)}).json()["recordings"] == 0
    assert not list(tmp_path.rglob("escape.wav"))


def test_a_kept_recording_can_be_transcribed_again_without_touching_the_first(client):
    first = submit(client, "talk.wav", keep_audio="true")
    client.put(f"/api/jobs/{first['id']}/tags", json={"tags": ["Weekly"]})
    response = client.post(f"/api/jobs/{first['id']}/rerun", data={"model": "tiny", "language": "fr"})
    assert response.status_code == 202, response.text
    second = finished(client, response.json()["id"])
    assert (second["status"], second["model"], second["language"], second["filename"], second["tags"]) == (
        "completed", "tiny", "fr", "talk.wav", ["Weekly"])
    assert client.app.state.models.calls[-1]["bytes"] == b"audio bytes talk.wav"
    assert client.get("/api/storage").json()["audio_bytes"] == len(b"audio bytes talk.wav")  # one copy, shared
    client.delete(f"/api/jobs/{first['id']}")
    assert client.get(f"/api/jobs/{second['id']}/audio").content == b"audio bytes talk.wav"
    assert client.post(f"/api/jobs/{submit(client, 'plain.wav')['id']}/rerun").status_code == 404
    assert client.post(f"/api/jobs/{second['id']}/rerun", data={"beam_size": 99}).status_code == 422


def test_unsure_words_are_asked_for_only_when_wanted_and_survive_an_edit(client):
    assert "unsure" not in submit(client)["segments"][0]
    job = submit(client, "other.wav", mark_unsure="true")
    assert job["segments"][0]["unsure"] == ["there"]
    saved = client.put(f"/api/jobs/{job['id']}/segments", json={"segments": job["segments"]}).json()
    assert saved["segments"][0]["unsure"] == ["there"]


def test_the_built_web_app_is_served_and_cannot_be_framed(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>STT Studio</title>")
    (dist / "assets" / "app.js").write_text("1")
    monkeypatch.setenv("WHISPER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("WHISPER_UI_DIR", str(dist))
    with TestClient(app_module.create_app(Manager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as client:
        page = client.get("/")
        assert "STT Studio" in page.text and page.headers["x-frame-options"] == "DENY"
        assert client.get("/assets/app.js").text == "1"
        assert client.get("/assets/../../data/stt-studio.sqlite").status_code == 404
        assert client.get("/api/health").json()["status"] == "ok"
        assert client.get("/", headers={"host": "evil.example"}).status_code == 403
