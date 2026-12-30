"""The MCP server as a subprocess, against a real loopback engine with a fake model."""
import json
import os
import shutil
import subprocess
import sys
import urllib.request

import pytest

from backend import diarization
from test_stt_cli import REPO, _make_media

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is required")
MODERN = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
          "io.modelcontextprotocol/clientCapabilities": {}}


def _api_auth() -> dict:
    """The API token, as the CLI and the browser send it. These tests call the server directly."""
    from pathlib import Path
    from backend import api_token
    return {"Authorization": f"Bearer {api_token.load_or_create(Path(os.environ['WHISPER_DATA_DIR']))}"}


@pytest.fixture(autouse=True)


def no_env_file(monkeypatch):
    monkeypatch.setattr(diarization, "_read_env_file", lambda name: None)


class Client:
    def __init__(self):
        self.process = subprocess.Popen([sys.executable, str(REPO / "scripts" / "stt_mcp.py")],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=dict(os.environ))
        self.count = 0

    def raw(self, line: bytes) -> dict:
        self.process.stdin.write(line + b"\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def send(self, method, params=None):
        self.count += 1
        message = {"jsonrpc": "2.0", "id": self.count, "method": method, "params": params or {}}
        reply = self.raw(json.dumps(message).encode())
        assert reply["id"] == self.count
        return reply

    def tool(self, tool_name, **arguments):
        result = self.send("tools/call", {"name": tool_name, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        return (True, text) if result["isError"] else (False, json.loads(text))

    def close(self) -> bytes:
        rest, _ = self.process.communicate(timeout=10)
        return rest


@pytest.fixture()
def client():
    made = Client()
    yield made
    if made.process.poll() is None:
        made.process.kill()
        made.process.wait()


def test_handshake_tool_list_and_protocol_errors(client):
    assert client.send("tools/list")["error"]["code"] == -32602  # before initialize
    result = client.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})["result"]
    assert result["protocolVersion"] == "2025-06-18" and result["capabilities"] == {"tools": {}}
    client.process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n\n')
    assert client.send("ping")["result"] == {}
    tools = client.send("tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == ["list_transcripts", "get_transcript", "transcribe_file",
                                          "get_job_status", "export_transcript"]
    for tool in tools:
        assert tool["inputSchema"]["additionalProperties"] is False
        assert tool["annotations"]["destructiveHint"] is False
        assert tool["annotations"]["readOnlyHint"] is (tool["name"] != "transcribe_file")
    assert client.send("tools/call", {"name": "delete"})["error"]["code"] == -32602
    assert client.send("resources/list")["error"]["code"] == -32601
    assert client.raw(b"not json")["error"]["code"] == -32700
    assert client.raw(b"[]")["error"]["code"] == -32600
    assert client.raw(b"x" * (3 * 1024 * 1024))["error"]["code"] == -32700
    assert client.send("ping")["result"] == {}
    assert client.close() == b""


def test_per_request_protocol(client):
    found = client.send("server/discover", {"_meta": MODERN})["result"]
    assert found["supportedVersions"] == ["2026-07-28"] and found["resultType"] == "complete"
    assert client.send("tools/list", {"_meta": MODERN})["result"]["ttlMs"] > 0
    old = {**MODERN, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}
    assert client.send("tools/list", {"_meta": old})["error"]["code"] == -32022
    bare = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
    assert client.send("tools/list", {"_meta": bare})["error"]["code"] == -32602


def test_transcribe_search_read_and_export(server, client, tmp_path):  # noqa: F811
    client.send("initialize", {"protocolVersion": "2025-11-25"})
    video = _make_media(tmp_path / "talk.mp4", seconds=1)
    failed, queued = client.tool("transcribe_file", path=str(video))
    assert not failed, queued
    job_id = queued["id"]
    status = client.tool("get_job_status", job_id=job_id, wait_seconds=30)[1]
    assert status["status"] == "completed" and "segments" not in status
    assert [j["id"] for j in client.tool("list_transcripts", query="hello")[1]["jobs"]] == [job_id]
    assert client.tool("list_transcripts", query="absent words")[1]["jobs"] == []
    read = client.tool("get_transcript", job_id=job_id)[1]
    assert read["text"] == "[0:00:00] hello" and read["next_offset"] is None
    srt = client.tool("export_transcript", job_id=job_id, format="srt")[1]
    assert "-->" in srt["text"]
    assert client.tool("get_transcript", job_id=job_id, offset=10)[1]["text"] == "hello"
    assert client.tool("get_job_status", job_id="missing") == (True, "Job not found")


def test_mcp_transcribe_applies_saved_vocabulary_fixes(server, client, tmp_path):  # noqa: F811
    client.send("initialize", {"protocolVersion": "2025-11-25"})
    body = json.dumps({"replacements": [{"from": "hello", "to": "HELLO"}]}).encode()
    request = urllib.request.Request(f"{server}/api/vocabulary", data=body, method="PUT",
                                     headers={"Content-Type": "application/json", **_api_auth()})
    with urllib.request.urlopen(request) as reply:
        assert reply.status == 200
    video = _make_media(tmp_path / "talk.mp4", seconds=1)
    failed, queued = client.tool("transcribe_file", path=str(video))
    assert not failed, queued
    job_id = queued["id"]
    status = client.tool("get_job_status", job_id=job_id, wait_seconds=30)[1]
    assert status["status"] == "completed"
    read = client.tool("get_transcript", job_id=job_id)[1]
    assert read["text"] == "[0:00:00] HELLO"


def test_mcp_transcribe_hints_saved_vocabulary_terms(serve, tmp_path):  # noqa: F811
    live = serve()
    client = Client()
    try:
        client.send("initialize", {"protocolVersion": "2025-11-25"})
        body = json.dumps({"terms": ["Kubernetes"]}).encode()
        request = urllib.request.Request(live.url + "/api/vocabulary", data=body, method="PUT",
                                         headers={"Content-Type": "application/json", **_api_auth()})
        with urllib.request.urlopen(request) as reply:
            assert reply.status == 200
        video = _make_media(tmp_path / "talk.mp4", seconds=1)
        failed, queued = client.tool("transcribe_file", path=str(video))
        assert not failed, queued
        status = client.tool("get_job_status", job_id=queued["id"], wait_seconds=30)[1]
        assert status["status"] == "completed"
        job_calls = [kwargs for _, kwargs in live.model.calls if "initial_prompt" in kwargs]
        assert job_calls
        assert all("Kubernetes" in (call.get("initial_prompt") or "") for call in job_calls)
    finally:
        if client.process.poll() is None:
            client.process.kill()
            client.process.wait()


@pytest.mark.parametrize("name,arguments", [
    ("get_transcript", {}),
    ("get_transcript", {"job_id": "../../api/storage"}),
    ("get_transcript", {"job_id": "a", "max_chars": 10**7}),
    ("list_transcripts", {"limit": True}),
    ("list_transcripts", {"extra": 1}),
    ("export_transcript", {"job_id": "a", "format": "docx"}),
    ("transcribe_file", {"path": "relative.wav"}),
    ("transcribe_file", {"path": "/no/such/file.wav"}),
    ("transcribe_file", {"path": "/etc/hosts"}),
])
def test_bad_arguments_are_refused_before_any_request(client, monkeypatch, name, arguments):
    client.send("initialize")
    failed, message = client.tool(name, **arguments)
    assert failed and "Cannot reach" not in message


@pytest.mark.parametrize("url,expected", [("http://127.0.0.1:9", "Cannot reach"),
                                          ("http://example.com", "loopback")])
def test_engine_address_problems_are_tool_errors(monkeypatch, url, expected):
    monkeypatch.setenv("STT_STUDIO_URL", url)
    made = Client()
    made.send("initialize")
    failed, message = made.tool("list_transcripts")
    assert failed and expected in message
    made.close()


def test_get_transcript_says_when_the_recording_was_damaged(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "scripts"))
    import stt_mcp

    job = {"id": "j", "status": "completed", "segments": [], "info": {"audio_damaged": "Part of this recording is damaged."}}
    monkeypatch.setattr(stt_mcp.stt_cli, "get_json", lambda *_: job)
    read = stt_mcp.get_transcript({"job_id": "j", "offset": 0, "max_chars": 1000})
    assert read["warnings"] == ["Part of this recording is damaged."]
