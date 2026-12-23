"""History folders and importing transcript files."""
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import folders, transcript_import


class Manager:
    adapters = {"faster-whisper": None}

    def snapshot(self):
        return []


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("WHISPER_UI_DIR", "")
    with TestClient(app_module.create_app(Manager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000)) as value:
        yield value


def add(client, name="notes.txt", content=b"hello there", **data):
    response = client.post("/api/import", files={"file": (name, content)}, data=data)
    assert response.status_code == 201, response.text
    return response.json()


def listed(client, **params):
    return [job["id"] for job in client.get("/api/jobs", params=params).json()["jobs"]]


@pytest.mark.parametrize("bad", ["/a", "a/", "a//b", "a/ /b", "a\tb", "a\nb", "..", "a/" * 5 + "a", "x" * 61, "  "])
def test_bad_folder_names_are_refused(bad):
    with pytest.raises(ValueError):
        folders.clean_folder(bad)


def test_folders_move_count_filter_and_rename(client):
    one, two, three = (add(client, content=text)["id"] for text in (b"alpha", b"beta", b"gamma"))
    moved = client.post("/api/jobs/folder", json={"ids": [one, "missing"], "folder": " Clients / Acme "}).json()
    assert moved == {"folder": "Clients/Acme", "moved": [one], "skipped": [{"id": "missing", "reason": "not found"}]}
    assert client.post("/api/jobs/folder", json={"ids": [two], "folder": "clients"}).json()["folder"] == "Clients"
    client.post("/api/jobs/folder", json={"ids": [three], "folder": "Clientsx"})
    assert client.get("/api/folders").json()["folders"] == [
        {"folder": "Clients", "count": 2}, {"folder": "Clients/Acme", "count": 1}, {"folder": "Clientsx", "count": 1}]
    assert set(listed(client, folder="Clients")) == {one, two}
    assert listed(client, folder="Clients", q="alpha") == [one]
    client.put(f"/api/jobs/{two}/tags", json={"tags": ["x"]})
    assert listed(client, folder="Clients", tag="x") == [two]
    assert listed(client, folder="Clients", tag="x", q="alpha") == []

    for payload, status in (({"folder": "Clients", "to": "Clients/Old"}, 422), ({"folder": "Nope", "to": "a"}, 404),
                            ({"folder": "Clients", "to": "a/b/c/d/e"}, 422), ({"folder": "Clients", "to": "a//b"}, 422)):
        assert client.post("/api/folders/rename", json=payload).status_code == status, payload
    assert client.post("/api/folders/rename", json={"folder": "Clients", "to": "CLIENTS"}).json()["moved"] == 2
    assert client.get(f"/api/jobs/{one}").json()["folder"] == "CLIENTS/Acme"
    merged = client.post("/api/folders/rename", json={"folder": "CLIENTS", "to": "clientsx"}).json()
    assert merged == {"folder": "Clientsx", "moved": 2}
    assert set(listed(client, folder="Clientsx")) == {one, two, three}
    client.post("/api/jobs/folder", json={"ids": [one, two, three], "folder": None})
    assert client.get("/api/folders").json()["folders"] == []


def test_backup_and_restore_keep_the_folder(client):
    job = add(client, folder="Work/2026")
    backup = client.get("/api/backup").content
    client.delete(f"/api/jobs/{job['id']}")
    assert client.post("/api/restore", files={"file": ("b.zip", backup)}).json()["restored"] == 1
    assert client.get(f"/api/jobs/{job['id']}").json()["folder"] == "Work/2026"

    changed = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(backup)) as source, zipfile.ZipFile(changed, "w") as target:
        data = json.loads(source.read("history.json"))
        data["jobs"][0]["folder"] = "/etc"
        target.writestr("history.json", json.dumps(data))
    client.delete(f"/api/jobs/{job['id']}")
    assert client.post("/api/restore", files={"file": ("b.zip", changed.getvalue())}).status_code == 422


SRT = ("\ufeff1\r\n00:00:01,000 --> 00:00:02,500\r\n<i>Alice: Fish &amp; chips</i>\r\n\r\nstill the first\r\n\r\n"
       "2\r\n00:00:03,000 --> 00:00:04,000 X1:0 Y1:0\r\n{\\an8}Bob: <font color=\"red\">&lt;b&gt; no</font>\r\n"
       "3\r\n00:01:00,000 --> 00:00:59,000\r\nAlice: bye\r\n").encode()
VTT = (b"WEBVTT - title\nKind: captions\n\nNOTE\na comment\n\nSTYLE\n::cue { color: red }\n\nintro\n"
       b"01:02.500 --> 01:04.000 align:start position:10%\n<v.loud Carol Ng>Hi <00:01:03.000><c>all</c></v>\n")


def test_srt_is_read_with_tags_entities_and_speakers():
    rows, fmt, timed = transcript_import.parse("a.SRT", SRT)
    assert (fmt, timed) == ("srt", True)
    assert rows == [{"start": 1.0, "end": 2.5, "text": "Fish & chips still the first", "speaker": "Alice"},
                    {"start": 3.0, "end": 4.0, "text": "<b> no", "speaker": "Bob"},
                    {"start": 60.0, "end": 60.0, "text": "bye", "speaker": "Alice"}]


def test_vtt_voices_and_blocks():
    assert transcript_import.parse("a.vtt", VTT)[0] == [{"start": 62.5, "end": 64.0, "text": "Hi all", "speaker": "Carol Ng"}]


def test_exported_files_come_back(client):
    rows = [{"start": 0.0, "end": 2.0, "text": "one <two> & three", "speaker": "Speaker 1"},
            {"start": 2.0, "end": 3.0, "text": "four", "speaker": "Speaker 2"}]
    for fmt in ("srt", "vtt", "txt"):
        body = app_module.exporters.render(rows, fmt)
        back = transcript_import.parse(f"x.{fmt}", body.encode())[0]
        assert [(row["speaker"], row["text"]) for row in back] == [(row["speaker"], row["text"]) for row in rows], fmt


@pytest.mark.parametrize("text", ["Date: today\nSubject: budget\nAttendees: all", "He said: no\nthen left\nand: more",
                                  "Note: one\nNote: two", "see https://x.y: here\nsee https://x.y: there"])
def test_ambiguous_prefixes_stay_in_the_text(text):
    assert [row["text"] for row in transcript_import.parse("a.txt", text.encode())[0]] == text.split("\n")


def test_plain_text_has_no_times_and_no_subtitles(client):
    job = add(client, "C:\\x\\minutes.txt", "Café <script>alert(1)</script>\n\nsecond line\n".encode("cp1252"))
    assert job["filename"] == "minutes.txt" and job["status"] == "completed" and job["has_audio"] is False
    assert job["info"] == {"imported": "txt", "timed": False}
    assert job["segments"][0] == {"start": 0.0, "end": 0.0, "text": "Café <script>alert(1)</script>"}
    assert client.get(f"/api/jobs/{job['id']}/export", params={"format": "srt"}).status_code == 422
    assert client.post("/api/render", json={"format": "vtt", "segments": job["segments"]}).status_code == 422
    md = client.get(f"/api/jobs/{job['id']}/export", params={"format": "md"}).text
    assert "0:00" not in md and "second line" in md
    assert client.get(f"/api/jobs/{job['id']}/export", params={"format": "docx"}).status_code == 200
    assert listed(client, q="second") == [job["id"]]
    saved = client.put(f"/api/jobs/{job['id']}/segments", json={"segments": job["segments"][:1]})
    assert saved.status_code == 200


@pytest.mark.parametrize("name,content,status,reason", [
    ("a.pdf", b"x", 422, "Only .srt"), ("a.txt", b" \n\n", 422, "no text"), ("a.srt", b"just words", 422, "No captions"),
    ("a.txt", b"PK\x00\x01", 422, "not a text file"), ("a.srt", b"1\n00:00:99,0 --> 00:01:00,0\nx", 422, "Line 2"),
    ("a.txt", b"x\n" * 15_001, 422, "15,000"), ("a.txt", b"x" * (transcript_import.MAX_IMPORT_BYTES + 1), 413, "larger"),
], ids=["type", "empty", "no-cues", "binary", "bad-time", "many", "large"])
def test_refused_imports_say_why(client, name, content, status, reason):
    response = client.post("/api/import", files={"file": (name, content)})
    assert response.status_code == status and reason in response.json()["detail"], response.text
    assert listed(client) == []


def test_hostile_input_parses_quickly():
    started = time.monotonic()
    transcript_import.parse("a.srt", b"00:01.000 --> 00:02.000\n" + b"<a" * 500_000)
    transcript_import.parse("a.txt", b"A " * 500_000 + b":")
    transcript_import.parse("a.srt", b"00:01.000 --> 00:02.000\nx\n" + b"\n" * 500_000 + b"y")
    assert time.monotonic() - started < 5


@pytest.fixture
def cli(client, monkeypatch):
    """The command line against a real server on a free port, with a proxy that must not be used."""
    import importlib
    import threading

    import uvicorn

    monkeypatch.syspath_prepend(str(app_module.REPO_ROOT / "scripts"))
    stt_cli = importlib.import_module("stt_cli")
    server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=0, log_level="critical", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    monkeypatch.setenv("STT_STUDIO_URL", f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}")
    for name in ("HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    yield stt_cli.main
    server.should_exit = True
    thread.join(5)


def test_cli_imports_and_files(client, cli, tmp_path, capsys):
    good, bad = tmp_path / "talk.srt", tmp_path / "bad.srt"
    good.write_bytes(SRT)
    bad.write_text("nothing")
    assert cli(["import", str(good), str(bad), "--folder", "Inbox/New", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    job_id = result["imported"][0]["id"]
    assert result["imported"][0]["folder"] == "Inbox/New" and len(result["failed"]) == 1
    assert cli(["folders", "rename", "Inbox", "Archive"]) == 0
    assert cli(["folders", "list"]) == 0 and "Archive/New  (1 job(s))" in capsys.readouterr().out
    assert cli(["jobs", "list", "--folder", "Archive"]) == 0 and "folder: Archive/New" in capsys.readouterr().out
    assert cli(["folders", "clear", job_id]) == 0
    assert client.get(f"/api/jobs/{job_id}").json()["folder"] is None
    assert cli(["folders", "set", "Done", job_id, "missing"]) == 1


def test_a_folder_is_found_however_its_accents_are_encoded(client):
    import unicodedata
    add(client, folder="Caf\u00e9")
    decomposed = unicodedata.normalize("NFD", "Caf\u00e9")
    assert len(listed(client, folder=decomposed)) == 1
    reply = client.post("/api/folders/rename", json={"folder": decomposed, "to": "Coffee"})
    assert reply.status_code == 200, reply.text
