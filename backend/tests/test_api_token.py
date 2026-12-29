"""The local API needs a token: another account or another page on this Mac cannot use it without one."""
import importlib.util
import io
import stat
import sys
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import api_token
from backend.app import create_app
from backend.runtimes import ModelManager

ROOT = Path(__file__).resolve().parents[2]


def _stt_cli():
    spec = importlib.util.spec_from_file_location("stt_cli", ROOT / "scripts" / "stt_cli.py")
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve annotations through sys.modules, so register before exec.
    sys.modules["stt_cli"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def unauthenticated(data_dir):
    """A client with no token at all: what another local account would send."""
    client = TestClient(create_app(ModelManager()), base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    client.cookies.clear()
    return client


def _token(data_dir) -> str:
    return (data_dir / api_token.TOKEN_FILE).read_text(encoding="utf-8").strip()


def test_a_token_file_is_created_owner_only_and_long_enough(data_dir):
    create_app(ModelManager())
    path = data_dir / api_token.TOKEN_FILE
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert len(path.read_text(encoding="utf-8").strip()) >= 40


def test_the_same_token_is_kept_across_restarts(data_dir):
    first = api_token.load_or_create(data_dir)
    assert api_token.load_or_create(data_dir) == first


def test_requests_without_a_token_are_refused_on_api_and_v1(unauthenticated):
    response = unauthenticated.get("/api/health")
    assert response.status_code == 401
    assert "token" in response.json()["detail"].lower()
    openai = unauthenticated.get("/v1/models")
    assert openai.status_code == 401
    assert "error" in openai.json()


def test_a_wrong_bearer_token_is_refused(unauthenticated):
    response = unauthenticated.get("/api/health", headers={"Authorization": "Bearer not-the-token"})
    assert response.status_code == 401


def test_the_right_bearer_token_is_accepted(unauthenticated, data_dir):
    response = unauthenticated.get("/api/health", headers={"Authorization": f"Bearer {_token(data_dir)}"})
    assert response.status_code == 200


def test_the_session_endpoint_is_open_and_reports_whether_this_browser_is_authorised(unauthenticated):
    response = unauthenticated.get("/api/session")
    assert response.status_code == 200
    assert response.json() == {"authorised": False}


def test_pasting_the_token_sets_an_httponly_cookie_that_unlocks_the_api(unauthenticated, data_dir):
    wrong = unauthenticated.post("/api/session", json={"token": "guess"})
    assert wrong.status_code == 401
    assert unauthenticated.get("/api/health").status_code == 401

    response = unauthenticated.post("/api/session", json={"token": _token(data_dir)})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert unauthenticated.get("/api/session").json() == {"authorised": True}
    assert unauthenticated.get("/api/health").status_code == 200


def test_the_token_is_shown_only_to_an_authorised_browser(unauthenticated, data_dir):
    assert unauthenticated.get("/api/session/token").status_code == 401
    unauthenticated.post("/api/session", json={"token": _token(data_dir)})
    response = unauthenticated.get("/api/session/token")
    assert response.status_code == 200
    assert response.json() == {"token": _token(data_dir)}


def test_a_download_link_works_once_the_browser_is_authorised(unauthenticated, data_dir):
    # Plain navigation (an <a download> link) cannot send a header, so the cookie must carry the token.
    unauthenticated.post("/api/session", json={"token": _token(data_dir)})
    assert unauthenticated.get("/api/backup").status_code == 200


def test_the_cli_and_the_token_file_agree_on_the_name(data_dir):
    assert _stt_cli().TOKEN_FILE == api_token.TOKEN_FILE


def test_the_cli_sends_the_token_from_the_data_directory(data_dir, monkeypatch):
    token = api_token.load_or_create(data_dir)
    monkeypatch.setenv("WHISPER_DATA_DIR", str(data_dir))
    monkeypatch.delenv("STT_STUDIO_TOKEN", raising=False)
    seen = {}

    class Reply(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None):
        seen["auth"] = request.get_header("Authorization")
        return Reply(b"{}")

    cli = _stt_cli()
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    cli.call("GET", "/api/health")
    assert seen["auth"] == f"Bearer {token}"


def test_the_cli_prefers_an_explicit_token_variable(data_dir, monkeypatch):
    api_token.load_or_create(data_dir)
    monkeypatch.setenv("WHISPER_DATA_DIR", str(data_dir))
    monkeypatch.setenv("STT_STUDIO_TOKEN", "from-the-environment")
    assert _stt_cli().api_token() == "from-the-environment"


def test_the_cli_says_how_to_fix_a_missing_token(data_dir, monkeypatch):
    monkeypatch.setenv("WHISPER_DATA_DIR", str(data_dir / "empty"))
    monkeypatch.delenv("STT_STUDIO_TOKEN", raising=False)
    cli = _stt_cli()
    with pytest.raises(cli.CliError) as info:
        cli.api_token()
    assert "start.sh" in str(info.value) and "STT_STUDIO_TOKEN" in str(info.value)
