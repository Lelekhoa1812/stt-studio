"""Recognise known speakers: off by default, matching, deletion, and fingerprints never leaving the database."""
import io
import logging
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import diarization, known_speakers
from backend.job_store import Job

ALICE = [1.0, 0.0, 0.0]
ALICE_AGAIN = [0.98, 0.2, 0.0]
BOB = [0.0, 1.0, 0.0]


def person(name, vector):
    return {"id": name, "name": name, "embedding": known_speakers.unit(vector), "created_at": 0, "samples": 1}


def test_match_is_conservative_and_one_to_one():
    known = [person("Alice", ALICE), person("Bob", BOB)]
    unit = known_speakers.unit
    assert known_speakers.match({"Speaker 1": unit(ALICE_AGAIN), "Speaker 2": unit([0, 0, 1])}, known) == {"Speaker 1": "Alice"}
    # Two voices close to Alice: only the closer one gets the name.
    assert known_speakers.match({"Speaker 1": unit(ALICE_AGAIN), "Speaker 2": unit(ALICE)}, known) == {"Speaker 2": "Alice"}
    # About as close to two saved people: left unnamed.
    twins = [person("Alice", ALICE), person("Alicia", ALICE_AGAIN)]
    assert known_speakers.match({"Speaker 1": unit(ALICE)}, twins) == {}
    for bad in ([], [0, 0], [float("nan")], ["1"], [1.0] * (known_speakers.MAX_DIMENSIONS + 1)):
        assert known_speakers.unit(bad) is None


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    with TestClient(app_module.create_app(), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as value:
        yield value


def diarized_job(client, job_id, vectors, monkeypatch):
    def fake(path, **kwargs):
        if "voices" in kwargs:
            kwargs["voices"].update({f"spk_{n}": vector for n, vector in enumerate(vectors)})
        return [(float(n), n + 1.0, f"spk_{n}") for n in range(len(vectors))]

    monkeypatch.setattr(diarization, "diarize_file", fake)
    job = Job(id=job_id, status="running", created_at=1.0, model="base", runtime="faster-whisper",
              compute_type="int8", language="en", beam_size=5, vad_filter=True, diarize=True)
    job.segments = [{"start": float(n), "end": n + 1.0, "text": f"line {n}"} for n in range(len(vectors))]
    state = client.app.state
    report = app_module._run_diarization(job, "unused", 2.0, state.store, state.jobs_lock)
    job.status, job.info = "completed", {"diarization": report}
    state.store.save_job(job)
    return job


def stored(client, job_id):
    return client.app.state.store.load_job(job_id).speaker_embeddings


def test_off_by_default_then_remember_recognise_and_forget(client, monkeypatch):
    store = client.app.state.store
    assert client.get("/api/known-speakers").json()["enabled"] is False
    diarized_job(client, "off", [ALICE, BOB], monkeypatch)
    assert stored(client, "off") == {}
    assert client.post("/api/known-speakers", json={"job_id": "off", "label": "Speaker 1", "name": "A"}).status_code == 409

    assert client.put("/api/known-speakers/enabled", json={"enabled": True}).status_code == 200
    diarized_job(client, "first", [ALICE, BOB], monkeypatch)
    assert client.get("/api/jobs/first/voices").json() == {"enabled": True, "labels": ["Speaker 1", "Speaker 2"]}
    reply = client.post("/api/known-speakers", json={"job_id": "first", "label": "Speaker 1", "name": " Alice "})
    assert reply.status_code == 200, reply.text
    assert [p["name"] for p in reply.json()["speakers"]] == ["Alice"]

    later = diarized_job(client, "later", [BOB, ALICE_AGAIN], monkeypatch)
    assert later.speaker_names == {"Speaker 2": "Alice"}
    assert later.info["diarization"]["recognised"] == {"Speaker 2": "Alice"}

    # Fingerprints stay in the database: not in responses, exports or backups.
    backup = zipfile.ZipFile(io.BytesIO(client.get("/api/backup").content))
    manifest = backup.read(backup.namelist()[0]).decode()
    for text in (reply.text, client.get("/api/jobs/later").text, manifest,
                 client.get("/api/jobs/later/export?format=json").text, client.get("/api/settings").text):
        assert "embedding" not in text and "known_speakers" not in text

    speaker_id = reply.json()["speakers"][0]["id"]
    renamed = client.patch(f"/api/known-speakers/{speaker_id}", json={"name": "Alicia"})
    assert renamed.json()["speakers"][0]["name"] == "Alicia"
    assert client.delete(f"/api/known-speakers/{speaker_id}").json()["speakers"] == []
    # Her fingerprints go from every job, matched by voice; other people's stay until everything is deleted.
    assert list(stored(client, "first")) == ["Speaker 2"] and list(stored(client, "later")) == ["Speaker 1"]

    client.post("/api/known-speakers", json={"job_id": "first", "label": "Speaker 2", "name": "Bob"})
    off = client.put("/api/known-speakers/enabled", json={"enabled": False}).json()
    assert off == {"enabled": False, "limit": known_speakers.MAX_KNOWN, "speakers": []}
    assert stored(client, "first") == {} and stored(client, "later") == {}
    assert store.get_setting(known_speakers.SPEAKERS_KEY) == []


def test_a_name_already_given_is_not_replaced_and_the_list_is_capped(client, monkeypatch):
    store = client.app.state.store
    store.set_setting(known_speakers.ENABLED_KEY, True)
    store.set_setting(known_speakers.SPEAKERS_KEY, [person("Alice", ALICE)])
    job = Job(id="j", status="running", created_at=1.0, model="base", runtime="faster-whisper", compute_type="int8",
              language="en", beam_size=5, vad_filter=True, speaker_names={"Speaker 1": "Carol"})
    assert known_speakers.record(store, job, {"Speaker 1": ALICE}) == {}
    assert job.speaker_names == {"Speaker 1": "Carol"}
    store.set_setting(known_speakers.SPEAKERS_KEY,
                      [person(str(n), BOB) for n in range(known_speakers.MAX_KNOWN)])
    job.status = "completed"
    store.save_job(job)
    full = client.post("/api/known-speakers", json={"job_id": "j", "label": "Speaker 1", "name": "New"})
    assert full.status_code == 409 and "at most" in full.json()["detail"].lower()
    assert client.delete("/api/known-speakers").json()["speakers"] == [] and stored(client, "j") == {}


def test_fingerprint_values_never_reach_the_log(client, monkeypatch, caplog):
    """The fingerprint is biometric data: not in responses, exports, backups (above) and not in any log line."""
    caplog.set_level(logging.DEBUG)
    client.app.state.store.set_setting(known_speakers.ENABLED_KEY, True)
    secret = [0.31415926535, 0.27182818284, 0.14142135623]
    diarized_job(client, "log1", [secret], monkeypatch)
    assert client.post("/api/known-speakers", json={"job_id": "log1", "label": "Speaker 1", "name": "Dana"}).status_code == 200
    diarized_job(client, "log2", [secret], monkeypatch)  # recognition runs here and logs whatever it logs
    assert stored(client, "log2")
    for value in ("0.31415926535", "0.27182818284", "0.14142135623"):
        assert value not in caplog.text
