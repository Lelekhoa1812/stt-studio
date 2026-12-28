"""CLI commands for tags, rerun, retention, backup, restore, vocabulary and translation."""
import io
import json
import zipfile

import pytest

from test_stt_cli import _make_media, cli, server  # noqa: F401  (server is a fixture)
from test_stt_cli_commands import api  # noqa: F401  (api is a fixture)


class Reply(io.BytesIO):
    def __init__(self, body: bytes, length: int | None = None):
        super().__init__(body)
        self.headers = {"Content-Length": str(len(body) if length is None else length)}


@pytest.fixture()
def wire(monkeypatch):
    """Answer at the urlopen level, so the real request building is exercised. No request leaves the process."""
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    sent, replies = [], []

    def answer(request, timeout=None):
        body = request.data.read() if request.data is not None else b""
        sent.append((request.get_method(), request.full_url, body))
        return replies.pop(0)

    monkeypatch.setattr(cli.urllib.request, "urlopen", answer)
    return sent, replies


def _zip() -> bytes:
    buffer = io.BytesIO()
    info = zipfile.ZipInfo("history.json", date_time=(2026, 1, 1, 0, 0, 0))
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(info, "{}")
    return buffer.getvalue()


def test_rerun_sends_only_the_settings_that_were_given(wire, capsys):
    sent, replies = wire
    replies.append(Reply(b'{"id": "new", "status": "queued"}'))
    assert cli.main(["job", "rerun", "old", "--model", "medium", "--no-vad", "--language", "auto"]) == 0
    method, url, body = sent[0]
    assert (method, url) == ("POST", "http://127.0.0.1:8765/api/jobs/old/rerun")
    assert body.count(b"Content-Disposition") == 3
    for part in (b'name="model"\r\n\r\nmedium', b'name="vad_filter"\r\n\r\nfalse', b'name="language"\r\n\r\nauto'):
        assert part in body
    assert json.loads(capsys.readouterr().out)["id"] == "new"


def test_retention_off_sends_null(wire, capsys):
    sent, replies = wire
    replies.append(Reply(b'{"audio_retention_days": null, "deleted_audio": 0}'))
    assert cli.main(["retention", "set", "off"]) == 0
    assert len(sent) == 1 and json.loads(sent[0][2]) == {"audio_retention_days": None}
    assert "stay until you delete them" in capsys.readouterr().out


def test_retention_that_would_delete_recordings_needs_yes(api, capsys):  # noqa: F811
    routes, sent = api
    routes[("GET", "/api/settings")] = {"audio_retention_days": None, "would_delete": 3}
    assert cli.main(["retention", "set", "7"]) == 2
    assert "delete 3 kept recording(s)" in capsys.readouterr().err
    assert [row["method"] for row in sent] == ["GET"] and sent[0]["params"] == {"preview_days": 7}
    routes[("PUT", "/api/settings")] = {"audio_retention_days": 7, "deleted_audio": 3}
    assert cli.main(["retention", "set", "7", "--yes"]) == 0
    assert "Deleted 3 recording(s)." in capsys.readouterr().out


def test_retention_that_deletes_nothing_needs_no_yes(api, capsys):  # noqa: F811
    routes, sent = api
    routes[("GET", "/api/settings")] = {"audio_retention_days": None, "would_delete": 0}
    routes[("PUT", "/api/settings")] = {"audio_retention_days": 30, "deleted_audio": 0}
    assert cli.main(["retention", "set", "30"]) == 0
    assert sent[-1]["json"] == {"audio_retention_days": 30}


def test_backup_is_written_privately_and_never_overwrites(wire, tmp_path, capsys):
    sent, replies = wire
    target = tmp_path / "history.zip"
    replies.append(Reply(_zip()))
    assert cli.main(["backup", "-o", str(target), "--include-audio"]) == 0
    assert sent[0][1].endswith("/api/backup?include_audio=true")
    assert target.read_bytes() == _zip() and target.stat().st_mode & 0o077 == 0
    target.write_bytes(b"mine")
    assert cli.main(["backup", "-o", str(target)]) == 1
    assert target.read_bytes() == b"mine" and len(sent) == 1  # refused before asking the server
    replies.append(Reply(_zip()))
    assert cli.main(["backup", "-o", str(target), "--force"]) == 0
    assert target.read_bytes() == _zip()
    assert list(tmp_path.glob(".stt-backup-*")) == []


@pytest.mark.parametrize("reply", [Reply(_zip()[:10], length=len(_zip())), Reply(b"<html>no</html>")])
def test_a_broken_backup_download_leaves_nothing_behind(wire, tmp_path, capsys, reply):
    wire[1].append(reply)
    assert cli.main(["backup", "-o", str(tmp_path / "history.zip")]) == 1
    assert not list(tmp_path.glob("*.zip")) and not list(tmp_path.glob(".stt-backup-*"))


def test_vocabulary_edits_keep_the_other_entries(api, capsys):  # noqa: F811
    routes, sent = api
    routes[("GET", "/api/vocabulary")] = {"terms": ["Priya"], "replacements": [{"from": "Cube", "to": "Kube"}]}
    routes[("PUT", "/api/vocabulary")] = {"terms": [], "replacements": []}
    assert cli.main(["vocabulary", "add-term", "priya", "Leichhardt"]) == 0
    assert sent[-1]["json"]["terms"] == ["priya", "Leichhardt"]
    assert cli.main(["vocabulary", "add-fix", "cube", "kube"]) == 0
    assert sent[-1]["json"]["replacements"] == [{"from": "cube", "to": "kube"}]
    assert cli.main(["vocabulary", "remove", "CUBE"]) == 0
    assert sent[-1]["json"] == {"terms": ["Priya"], "replacements": []}
    before = len(sent)
    assert cli.main(["vocabulary", "remove", "absent"]) == 1
    assert [row["method"] for row in sent[before:]] == ["GET"]
    assert cli.main(["vocabulary", "clear"]) == 2
    assert cli.main(["vocabulary", "clear", "--yes"]) == 0
    assert sent[-1]["json"] == {"terms": [], "replacements": []}


def test_translate_posts_the_language_and_reports_a_missing_key(api, capsys):  # noqa: F811
    routes, sent = api
    routes[("POST", "/api/jobs/j1/translation")] = {"text": "bonjour", "language": "fr"}
    assert cli.main(["translate", "j1", "fr"]) == 0
    assert sent[-1]["json"] == {"language": "fr"} and capsys.readouterr().out == "bonjour\n"
    routes[("POST", "/api/jobs/j1/translation")] = {
        "text": "bonjour", "language": "fr",
        "usage": {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}}
    assert cli.main(["translate", "j1", "fr"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "bonjour\n"
    assert captured.err == "NVIDIA NIM used 11 prompt tokens and 4 completion tokens (15 total).\n"
    routes[("POST", "/api/jobs/j1/translation")] = cli.CliError("no key", status=503)
    assert cli.main(["translate", "j1", "fr", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {"error": "no key", "status": 503}


def test_history_commands_against_a_real_server(server, tmp_path, capsys):  # noqa: F811
    media = _make_media(tmp_path / "talk.mp4", seconds=2)
    assert cli.main(["transcribe", str(media), "--json", "--keep-audio"]) == 0
    job_id = json.loads(capsys.readouterr().out)["files"][0]["job_ids"][0]

    assert cli.main(["tags", "set", job_id, "Meetings", "Q3"]) == 0
    assert cli.main(["tags", "list", "--json"]) == 0
    assert cli.main(["jobs", "list", "--tag", "meetings"]) == 0
    assert job_id in capsys.readouterr().out

    assert cli.main(["job", "rerun", job_id]) == 0
    second = json.loads(capsys.readouterr().out)["id"]
    assert cli.main(["job", "status", second, "--wait", "30"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "completed"

    archive = tmp_path / "history.zip"
    assert cli.main(["backup", "-o", str(archive), "--include-audio"]) == 0
    assert cli.main(["jobs", "delete", job_id, second, "missing"]) == 1
    captured = capsys.readouterr()
    assert "Deleted 2 job(s)." in captured.out and "missing was not deleted: not found" in captured.err
    assert cli.main(["restore", str(archive), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["restored"] == 2
    assert cli.main(["retention", "show", "--preview-days", "1"]) == 0
    assert "would delete 0 recording(s)" in capsys.readouterr().out
