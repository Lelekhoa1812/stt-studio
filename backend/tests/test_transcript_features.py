"""Edited transcripts, search, translation, kept audio, documents, light batch views and server shutdown."""
import io
import json
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import audio_timeline, exporters, job_store, nim
from backend.app import ModelManager, create_app
from backend.job_store import Job, JobStore
from backend.tests.test_api import mock_audio_tools
from backend import media as _media

ROWS = [{"start": 0.0, "end": 2.0, "text": "Xin chào, được rồi", "speaker": "Speaker 1"},
        {"start": 2.0, "end": 4.0, "text": "The budget is ready", "speaker": "Speaker 2"}]


class Model:
    def __init__(self):
        self.calls = []

    def transcribe(self, source, **kwargs):
        self.calls.append(kwargs)
        return iter([SimpleNamespace(start=0.0, end=1.0, text="hello", avg_logprob=-0.1, no_speech_prob=0.0)]), \
            SimpleNamespace(language="en", language_probability=1.0, duration=1.0)


def make(model=None):
    model = model or Model()
    client = TestClient(create_app(ModelManager(lambda *_: model)), base_url="http://127.0.0.1",
                        client=("127.0.0.1", 12345))
    return client, model


def seed(client, job_id="job-1", **changes):
    client.app.state.store.save_job(Job(**{"id": job_id, "status": "completed", "filename": "Họp tuần.wav",
                                           "segments": [dict(row) for row in ROWS], "info": {}, **changes}))


def wait_done(client, job_id):
    return client.get(f"/api/jobs/{job_id}", params={"wait": 5}).json()


def upload(client, **data):
    return client.post("/api/jobs", files={"file": ("talk.wav", io.BytesIO(b"RIFF-audio"), "audio/wav")},
                       data={"model": "tiny", **data})


# ---- edits

def test_edits_are_saved_survive_a_restart_and_can_be_undone(data_dir):
    client, _ = make()
    seed(client)
    edited = [{**ROWS[0], "text": "Hello, all good"}]
    saved = client.put("/api/jobs/job-1/segments", json={"segments": edited, "base_edited_at": None})
    assert saved.status_code == 200 and saved.json()["edited_at"]
    client.put("/api/jobs/job-1/segments", json={"segments": [{**edited[0], "text": "Second edit"}]})

    again, _ = make()
    assert again.get("/api/jobs/job-1").json()["segments"][0]["text"] == "Second edit"
    assert again.get("/api/jobs/job-1/export").text == "Speaker 1: Second edit\n"
    restored = again.post("/api/jobs/job-1/restore").json()
    assert restored["segments"] == ROWS and restored["edited_at"] is None
    assert again.post("/api/jobs/job-1/restore").status_code == 409


def test_a_stale_edit_is_refused_instead_of_overwriting_a_newer_one(data_dir):
    client, _ = make()
    seed(client)
    first = client.put("/api/jobs/job-1/segments", json={"segments": ROWS, "base_edited_at": None}).json()
    stale = client.put("/api/jobs/job-1/segments", json={"segments": [], "base_edited_at": None})
    assert stale.status_code == 409
    assert len(client.get("/api/jobs/job-1").json()["segments"]) == 2
    assert client.put("/api/jobs/job-1/segments",
                      json={"segments": ROWS, "base_edited_at": first["edited_at"]}).status_code == 200


@pytest.mark.parametrize("row", [{"start": 2, "end": 1, "text": "x"}, {"start": -1, "end": 1, "text": "x"},
                                 {"start": 0, "end": 1}])
def test_bad_segments_are_refused(data_dir, row):
    client, _ = make()
    seed(client)
    assert client.put("/api/jobs/job-1/segments", json={"segments": [row]}).status_code == 422
    assert client.get("/api/jobs/job-1").json()["edited_at"] is None


def test_only_finished_transcripts_can_be_edited_and_a_long_one_fits(data_dir):
    client, _ = make()
    seed(client, "bad", status="failed")
    assert client.put("/api/jobs/bad/segments", json={"segments": ROWS}).status_code == 409
    assert client.put("/api/jobs/none/segments", json={"segments": ROWS}).status_code == 404
    seed(client)
    long = [{"start": i, "end": i + 1, "text": "word " * 60} for i in range(6000)]  # about 2 MB of JSON
    assert client.put("/api/jobs/job-1/segments", json={"segments": long}).status_code == 200


# ---- search

def test_search_covers_file_names_speaker_names_and_text_without_accents(data_dir):
    client, _ = make()
    seed(client, speaker_names={"Speaker 2": "Priya"})
    seed(client, "job-2", filename="other.wav", segments=[{"start": 5.0, "end": 6.0, "text": "nothing here"}])

    def found(q):
        return client.get("/api/jobs", params={"q": q}).json()

    assert [job["id"] for job in found("duoc roi")["jobs"]] == ["job-1"]
    assert found("duoc roi")["jobs"][0]["match"] == {"start": 0.0, "text": "Xin chào, được rồi"}
    assert found("BUDGET")["total"] == 1 and found("hop tuan")["jobs"][0]["match"] is None
    assert found("priya")["total"] == 1 and found("100%")["total"] == 0 and found("_")["total"] == 0
    assert found("  ")["total"] == 2 and "match" not in found("  ")["jobs"][0]


def test_search_follows_edits(data_dir):
    client, _ = make()
    seed(client)
    client.put("/api/jobs/job-1/segments", json={"segments": [{"start": 0, "end": 1, "text": "invoice"}]})
    assert client.get("/api/jobs", params={"q": "budget"}).json()["total"] == 0
    assert client.get("/api/jobs", params={"q": "invoice"}).json()["total"] == 1


def test_a_version_four_database_is_upgraded_and_becomes_searchable(data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(data_dir / job_store.DATABASE_NAME)
    db.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for statement in job_store.SCHEMA_STATEMENTS:
        db.execute(statement)
    for version in (2, 3, 4):
        for statement in job_store.SCHEMA_MIGRATIONS[version]:
            db.execute(statement)
    db.execute("INSERT INTO schema_version VALUES (4)")
    db.execute("INSERT INTO jobs (id, status, created_at, model, runtime, compute_type, segments, info, cancel_requested, "
               "filename, diarize) VALUES ('old', 'completed', 1, 'tiny', 'faster-whisper', 'int8', ?, '{}', 0, 'a.wav', 0)",
               (json.dumps(ROWS),))
    db.commit()
    db.close()
    client, _ = make()
    assert client.get("/api/jobs", params={"q": "budget"}).json()["jobs"][0]["id"] == "old"
    assert client.get("/api/jobs/old").json()["task"] == "transcribe"


def test_partial_text_of_an_interrupted_job_is_searchable(data_dir):
    store = JobStore(data_dir)
    store.save_job(Job(id="cut", status="running", filename="x.wav", segments=ROWS))
    assert store.list_jobs(10, 0, "budget")[1] == 0
    store.mark_interrupted()
    assert store.list_jobs(10, 0, "budget")[1] == 1


# ---- saved names

def test_exports_and_ai_use_the_saved_speaker_names(data_dir, monkeypatch):
    client, _ = make()
    seed(client, speaker_names={"Speaker 2": "Priya"})
    assert client.get("/api/jobs/job-1/export").text.splitlines()[1] == "Priya: The budget is ready"
    raw = client.get("/api/jobs/job-1/export", params={"speaker_names": "false"}).text
    assert raw.splitlines()[1] == "Speaker 2: The budget is ready"

    seen = []
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "x")])
    monkeypatch.setattr(nim, "send_chat", lambda key, messages, **kw: seen.append(messages[1]["content"]) or "ok")
    client.post("/api/jobs/job-1/ai", json={"mode": "summary"})
    assert "Priya: The budget is ready" in seen[0]


def test_batch_export_uses_each_files_saved_names(data_dir):
    client, _ = make()
    client.app.state.store.create_batch("b1", 1.0, [Job(
        id="one", status="completed", filename="one.wav", batch_id="b1", segments=ROWS, info={},
        speaker_names={"Speaker 1": "Lan"})])
    assert "Lan: Xin chào" in client.get("/api/batches/b1/export", params={"format": "txt"}).text
    for fmt in ("md", "docx", "json"):
        assert "Lan" in _text(client.get("/api/batches/b1/export", params={"format": fmt}))


# ---- documents

def _text(response):
    assert response.status_code == 200, response.text
    if not response.headers["content-type"].startswith("application/vnd"):
        return response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for name in archive.namelist():
            ElementTree.fromstring(archive.read(name))  # every part is well-formed XML
        return "\n".join(ElementTree.fromstring(archive.read("word/document.xml")).itertext())


def test_word_and_markdown_carry_names_times_and_literal_text(data_dir):
    client, _ = make()
    rows = [{"start": 65, "end": 70, "text": "# *Not* <b>bold</b> & \x00 done", "speaker": "Priya"}]
    word = client.post("/api/render", json={"format": "docx", "title": "Họp <1>", "segments": rows})
    assert "wordprocessingml" in word.headers["content-type"]
    assert all(part in _text(word) for part in ("Họp <1>", "Priya", "00:01:05", "# *Not* <b>bold</b> &"))
    markdown = _text(client.post("/api/render", json={"format": "md", "title": "T", "segments": rows}))
    assert "**Priya** `00:01:05`" in markdown and r"\# \*Not\* \<b\>" in markdown
    assert client.post("/api/render", json={"format": "pdf", "segments": rows}).status_code == 422


def test_document_paragraphs_break_on_speaker_and_time():
    rows = [{"start": t, "end": t + 1, "text": f"t{t}", "speaker": who} for t, who in
            ((0, "A"), (10, "A"), (20, "B"), (30, "A"), (95, "A"))]
    assert [block["text"] for block in exporters._paragraphs(rows)] == ["t0 t10", "t20", "t30", "t95"]
    assert "No speech was detected" in exporters.render([], "md")


# ---- translate

def test_translate_reaches_the_model_and_is_stored(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, model = make()
    job = wait_done(client, upload(client, task="translate").json()["id"])
    assert job["status"] == "completed" and job["task"] == "translate" and model.calls[0]["task"] == "translate"


@pytest.mark.parametrize("data", [{"model": "tiny.en"}, {"model": "large-v3-turbo"}, {"model": "Systran/faster-distil-whisper-large-v3"}])
def test_models_that_cannot_translate_are_refused_before_the_upload(monkeypatch, data_dir, data):
    client, _ = make()
    refused = upload(client, task="translate", **data)
    assert refused.status_code == 422 and "cannot translate" in refused.json()["detail"]
    assert upload(client, task="summarise").status_code == 422


# ---- kept audio

def test_audio_is_deleted_unless_it_was_asked_for(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make()
    job = wait_done(client, upload(client).json()["id"])
    assert job["has_audio"] is False and client.get(f"/api/jobs/{job['id']}/audio").status_code == 404
    assert not (data_dir / "audio").exists()


def test_kept_audio_can_be_played_and_goes_with_its_job(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make()
    job = wait_done(client, upload(client, keep_audio="true").json()["id"])
    assert job["has_audio"] is True
    stored = data_dir / "audio" / f"{job['id']}.wav"
    assert stored.stat().st_mode & 0o077 == 0
    path = f"/api/jobs/{job['id']}/audio"
    whole = client.get(path)
    assert whole.content == b"RIFF-audio" and whole.headers["content-type"] == "audio/wav"
    assert whole.headers["x-content-type-options"] == "nosniff"
    part = client.get(path, headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"RIFF"
    assert client.get("/api/storage").json()["audio_files"] == 1
    assert client.get("/api/storage").json()["free_bytes"] > 0

    assert client.delete(path).status_code == 200 and not stored.exists()
    assert client.get(f"/api/jobs/{job['id']}").json()["segments"] and client.get(path).status_code == 404

    second = wait_done(client, upload(client, keep_audio="true").json()["id"])["id"]
    client.delete(f"/api/jobs/{second}")
    assert list((data_dir / "audio").iterdir()) == []


def test_deleting_a_batch_deletes_its_audio_and_startup_removes_orphans(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make()
    batch = client.post("/api/batches", data={"model": "tiny", "keep_audio": "true"}, files=[
        ("files", (name, io.BytesIO(b"x"), "audio/wav")) for name in ("a.wav", "b.wav")]).json()
    for job in batch["jobs"]:
        wait_done(client, job["id"])
    folder = data_dir / "audio"
    assert len(list(folder.iterdir())) == 2
    (folder / "3ac69a80-3b6e-4e39-a223-2b1f77ebfae5.wav").write_bytes(b"left by a crash")
    with make()[0]:
        assert sorted(p.name for p in folder.iterdir()) == sorted(f"{j['id']}.wav" for j in batch["jobs"])
    assert client.delete(f"/api/batches/{batch['id']}").status_code == 200
    assert list(folder.iterdir()) == []


def test_a_failed_copy_keeps_the_transcript_and_says_so(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make()
    monkeypatch.setattr(client.app.state.audio, "keep", lambda *_: (_ for _ in ()).throw(OSError("full")))
    job = wait_done(client, upload(client, keep_audio="true").json()["id"])
    assert job["status"] == "completed" and job["has_audio"] is False and job["info"]["audio"]["kept"] is False


def test_an_uploaded_page_is_never_served_as_a_page(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make()
    job_id = client.post("/api/jobs", files={"file": ("x.html", io.BytesIO(b"<script>"), "text/html")},
                         data={"model": "tiny", "keep_audio": "true"}).json()["id"]
    wait_done(client, job_id)
    assert client.get(f"/api/jobs/{job_id}/audio").headers["content-type"] == "application/octet-stream"


# ---- batches

def test_batch_lists_and_light_polls_never_read_transcripts(data_dir, monkeypatch):
    client, _ = make()
    client.app.state.store.create_batch("b1", 1.0, [
        Job(id=f"j{n}", status="completed", batch_id="b1", segments=ROWS, info={}) for n in range(3)])
    full = client.get("/api/batches/b1").json()
    assert full["jobs"][0]["segments"] == ROWS
    monkeypatch.setattr(client.app.state.store, "load_job", lambda _id: pytest.fail("read a whole transcript"))
    light = client.get("/api/batches/b1", params={"segments": "false"}).json()
    assert light["counts"] == full["counts"] and [j["id"] for j in light["jobs"]] == ["j0", "j1", "j2"]
    assert "segments" not in light["jobs"][0]
    assert client.get("/api/batches").json()["batches"][0]["total"] == 3


# ---- AI

def test_a_retired_model_falls_back_and_the_result_names_the_model_that_answered(monkeypatch, data_dir):
    client, _ = make()
    seed(client)
    monkeypatch.setattr(nim, "configured_keys", lambda *a, **k: [("K", "x")])

    def send(key, messages, model=None, **kw):
        if model == nim.MODEL_ID:
            raise nim.NimRequestError(410, "gone")
        return "Overview."

    monkeypatch.setattr(nim, "send_chat", send)
    body = client.post("/api/jobs/job-1/ai", json={"mode": "summary"}).json()
    assert body["text"] == "Overview." and body["model"] == nim.FALLBACK_MODEL_IDS[0]
    assert client.get("/api/jobs/job-1").json()["ai_results"][0]["model"] == nim.FALLBACK_MODEL_IDS[0]


def test_a_slow_model_falls_back_and_the_whole_call_has_a_deadline(monkeypatch):
    clock = {"now": 100.0}
    monkeypatch.setattr(nim.time, "monotonic", lambda: clock["now"])
    budgets = []

    def send(key, messages, model=None, timeout=0, **kw):
        budgets.append(timeout)
        clock["now"] += timeout
        raise nim.NimRequestError(None, "slow", model_fault=True)

    monkeypatch.setattr(nim, "send_chat", send)
    with pytest.raises(nim.NimRequestError, match="took too long"):
        nim.generate("summary", "text", [("K", "x")])
    assert budgets == [nim.TIMEOUT_SECONDS, nim.PLAIN_DEADLINE_SECONDS - nim.TIMEOUT_SECONDS]


def test_an_owner_must_be_named_in_the_evidence_or_be_speaking():
    rows, _ = nim.cited_transcript([{"text": "Daniel, please send the report", "speaker": "Speaker 1"},
                                    {"text": "I will send the budget", "speaker": "Speaker 2"}])
    item = {"task": "Send", "segment_ids": [1], "quote": "I will send the budget"}

    def owner(name, **changes):
        return nim.verify_item({**item, "owner": name, **changes}, rows, "action_items_cited").get("owner")

    assert owner("Daniel") is None and owner("Speaker 2") == "Speaker 2"
    assert owner("Daniel", segment_ids=[0], quote="please send the report") == "Daniel"


# ---- cancel and shutdown

def test_silence_output_is_read_without_waiting_for_a_full_buffer():
    with subprocess.Popen([sys.executable, "-c", "import sys,time; sys.stderr.write('line'); sys.stderr.flush(); time.sleep(20)"],
                          stderr=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 10
            data = b""
            while not data and time.monotonic() < deadline:
                began = time.monotonic()
                data = _media._read_available_silence_stderr(process.stderr)
                assert time.monotonic() - began < 2
            assert data == b"line"
        finally:
            process.kill()


def test_a_recording_without_a_duration_header_is_measured(tmp_path):
    clip = tmp_path / "recorded.webm"
    # Matroska written to a pipe has no duration, like a browser recording.
    made = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "libopus", "-f", "webm", "-"],
                          capture_output=True)
    if made.returncode:
        pytest.skip("this ffmpeg cannot write Opus")
    clip.write_bytes(made.stdout)
    assert _media._probe_audio_duration(clip) == pytest.approx(2.0, abs=0.1)
    assert app_module._ffprobe_media(clip)["duration_seconds"] == pytest.approx(2.0, abs=0.1)


def test_shutdown_marks_unfinished_jobs_interrupted_and_leaves_no_upload(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(app_module, "SHUTDOWN_GRACE_SECONDS", 0.2)
    started, release, kept = threading.Event(), threading.Event(), []
    real_store = app_module._store_upload

    async def remember(file):
        kept.append(await real_store(file))
        return kept[-1]

    monkeypatch.setattr(app_module, "_store_upload", remember)

    class Stuck:
        def transcribe(self, source, **kwargs):
            def rows():
                started.set()
                release.wait(20)
                yield SimpleNamespace(start=0.0, end=1.0, text="late", avg_logprob=0.0, no_speech_prob=0.0)
            return rows(), SimpleNamespace(language="en", language_probability=1.0, duration=1.0)

    client, _ = make(Stuck())
    with client:
        ids = [job["id"] for job in client.post("/api/batches", data={"model": "tiny"}, files=[
            ("files", (n, io.BytesIO(b"x"), "audio/wav")) for n in ("a.wav", "b.wav")]).json()["jobs"]]
        assert started.wait(5)
        began = time.monotonic()
    assert time.monotonic() - began < 5 and not any(path.exists() for path in kept)
    release.set()
    assert client.app.state.executor.shutdown(timeout=5)
    store = JobStore(data_dir)
    assert [store.load_job(i).error for i in ids] == [job_store.INTERRUPTED_MESSAGE] * 2


def test_ctrl_c_ends_the_process_while_a_model_is_decoding(tmp_path):
    """The real server in its own process: a model that never yields must not keep it alive."""
    script = tmp_path / "server.py"
    script.write_text(
        "import sys, time, uvicorn\n"
        "from backend import app as a\n"
        "a.SHUTDOWN_GRACE_SECONDS = 0.5\n"
        # Its own process, so the suite's stubs for the startup checks (conftest.py) have to be repeated here.
        "a.ffmpeg_check.check = lambda *args, **kwargs: '8.1.2'\n"
        "a.dependency_lock.check = lambda *args, **kwargs: 0\n"
        "api = a.create_app(a.ModelManager(lambda *_: None))\n"
        "@api.get('/hang')\n"
        "def hang():\n"
        "    api.state.executor.submit(time.sleep, 60)\n"
        "    return {}\n"
        "uvicorn.run(api, host='127.0.0.1', port=int(sys.argv[1]), log_level='error')\n", encoding="utf-8")
    import os
    import socket
    import urllib.request
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "PYTHONPATH": str(job_store.REPO_ROOT), "WHISPER_DATA_DIR": str(tmp_path / "data")}
    process = subprocess.Popen([sys.executable, str(script), str(port)], env=env)
    try:
        for _ in range(200):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/hang", timeout=2).close()
                break
            except OSError:
                time.sleep(0.05)
        else:
            pytest.fail("the server did not start")
        process.send_signal(signal.SIGINT)
        process.wait(timeout=10)
    finally:
        process.kill()
        process.wait()


# ---- found in review

def test_a_whole_recording_in_one_segment_can_be_saved_and_exported(data_dir):
    client, _ = make()
    long = [{"start": 0.0, "end": 1500.0, "text": "word " * 5000}]
    seed(client, segments=long)
    assert client.put("/api/jobs/job-1/segments", json={"segments": long}).status_code == 200
    assert client.post("/api/render", json={"format": "docx", "title": "t", "segments": long}).status_code == 200


def test_startup_leaves_files_it_did_not_write_and_audio_without_a_history(data_dir):
    folder = data_dir / "audio"
    folder.mkdir(parents=True)
    own, recording = folder / "family-interview.wav", folder / "3ac69a80-3b6e-4e39-a223-2b1f77ebfae5.wav"
    own.write_bytes(b"mine")
    recording.write_bytes(b"kept")
    client, _ = make()
    with client:  # a new or replaced database: nothing says this recording was deleted on purpose
        assert own.exists() and recording.exists()
        seed(client)
    client, _ = make()
    with client:
        assert own.exists() and not recording.exists()


# ---- cancelled jobs, playlists, database versions

def test_documents_from_a_cancelled_job_say_they_may_be_incomplete(data_dir):
    client, _ = make()
    seed(client, "part", status="cancelled")
    seed(client, "none", status="cancelled", segments=[])
    seed(client)
    export = lambda job_id, fmt: client.get(f"/api/jobs/{job_id}/export", params={"format": fmt})  # noqa: E731
    for job_id in ("part", "none"):
        body = export(job_id, "md").text
        assert "cancelled" in body and "No speech was detected" not in body
        document = zipfile.ZipFile(io.BytesIO(export(job_id, "docx").content)).read("word/document.xml").decode()
        assert exporters.CANCELLED_NOTE in document
    assert "cancelled" not in export("job-1", "md").text
    assert "cancelled" not in export("part", "srt").text  # caption files hold speech only
    rendered = client.post("/api/render", json={"format": "md", "segments": ROWS, "cancelled": True}).text
    assert exporters.CANCELLED_NOTE in rendered


@pytest.mark.parametrize("head", [b"#EXTM3U\n#EXTINF:5,\n/private/talk.ts\n", b"\xef\xbb\xbf \n#extm3u\n", b"ffconcat version 1.0\n",
                                  b"<?xml version='1.0'?><MPD/>"])
@pytest.mark.parametrize("name", ["list.m3u8", "talk.mp3"])
def test_a_playlist_is_refused_whatever_it_is_called(data_dir, head, name):
    client, model = make()
    for path, field in (("/api/jobs", "file"), ("/api/batches", "files")):
        reply = client.post(path, files={field: (name, io.BytesIO(head), "audio/mpeg")}, data={"model": "tiny"})
        assert reply.status_code == 422 and "playlist" in reply.text
    assert client.get("/api/jobs").json()["total"] == 0


def test_a_database_from_a_newer_version_is_left_alone(tmp_path):
    store = job_store.JobStore(tmp_path)
    store._conn.execute("UPDATE schema_version SET version = ?", (job_store.SCHEMA_VERSION + 1,))
    store._conn.commit()
    store._conn.close()
    with pytest.raises(job_store.StorageError, match="newer STT Studio"):
        job_store.JobStore(tmp_path)
    with sqlite3.connect(tmp_path / job_store.DATABASE_NAME) as conn:
        assert conn.execute("SELECT version FROM schema_version").fetchone()[0] == job_store.SCHEMA_VERSION + 1


def test_right_to_left_speech_is_marked_so_in_word_and_only_there():
    rows = [{"start": 0, "end": 2, "text": "الميزانية 2026.", "speaker": "ليلى"}, {"start": 2, "end": 4, "text": "The budget.", "speaker": "Tom"}]
    document = zipfile.ZipFile(io.BytesIO(exporters.render(rows, "docx", title="2026 اجتماع"))).read("word/document.xml").decode()
    paragraphs = {text: part for part in document.split("<w:p>")[1:] for text in ("اجتماع", "ليلى", "الميزانية", "Tom", "The budget.") if text in part}
    assert {text for text, part in paragraphs.items() if "<w:bidi/>" in part and "<w:rtl/>" in part} == {"اجتماع", "ليلى", "الميزانية"}
    ElementTree.fromstring(document)


def test_word_and_markdown_exports_say_when_the_recording_was_damaged(data_dir):
    client, _ = make()
    rows = [{"start": 0.0, "end": 1.0, "text": "hello"}]
    damaged = "Part of this recording is damaged."
    seed(client, segments=rows, info={"audio_damaged": damaged}, batch_id="batch-1")
    client.app.state.store.create_batch("batch-1", 1.0, [])
    assert damaged in client.get("/api/jobs/job-1/export?format=md").text
    with zipfile.ZipFile(io.BytesIO(client.get("/api/jobs/job-1/export?format=docx").content)) as document:
        assert damaged in document.read("word/document.xml").decode()
    for plain in ("txt", "srt"):
        assert damaged not in client.get(f"/api/jobs/job-1/export?format={plain}").text
    batch = exporters.render_batch([{"filename": "a.wav", "status": "completed", "segments": rows,
                                     "info": {"audio_damaged": damaged}}], "md", batch_id="b", exported_at="now")
    assert damaged in batch


def test_exports_say_when_the_recording_was_cut_at_fixed_times(data_dir):
    client, _ = make()
    rows = [{"start": 0.0, "end": 1.0, "text": "hello"}]
    note = audio_timeline.SILENCE_FALLBACK_MESSAGE
    seed(client, segments=rows, info={"silence_fallback": note}, batch_id="batch-1")
    client.app.state.store.create_batch("batch-1", 1.0, [])
    assert note in client.get("/api/jobs/job-1/export?format=md").text
    with zipfile.ZipFile(io.BytesIO(client.get("/api/jobs/job-1/export?format=docx").content)) as document:
        assert note in document.read("word/document.xml").decode()
    for plain in ("txt", "srt"):
        assert note not in client.get(f"/api/jobs/job-1/export?format={plain}").text
    batch = exporters.render_batch([{"filename": "a.wav", "status": "completed", "segments": rows,
                                     "info": {"silence_fallback": note}}], "md", batch_id="b", exported_at="now")
    assert note in batch
