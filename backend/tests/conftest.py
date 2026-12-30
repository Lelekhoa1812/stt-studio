import os
import tempfile

import pytest

# The app opens its job store when backend.app is imported, so point it away from the repository first.
_import_data_dir = tempfile.TemporaryDirectory(prefix="stt-studio-test-")
os.environ["WHISPER_DATA_DIR"] = _import_data_dir.name

from pathlib import Path  # noqa: E402

from starlette.testclient import TestClient as _StarletteTestClient  # noqa: E402

from backend import api_token  # noqa: E402

# Shared fixtures live in the test modules that define them; registering those modules as plugins makes the
# fixtures available to every test without importing fixture names (pyflakes flags that).
pytest_plugins = ("test_history_features", "test_stt_cli", "test_stt_cli_commands", "test_watch_folder")

_original_client_init = _StarletteTestClient.__init__


def _client_init_with_token(self, *args, **kwargs):
    """Every test client behaves as a browser that has pasted the token, so the existing tests exercise the API as
    before. test_api_token.py clears the cookie to check the refusals."""
    _original_client_init(self, *args, **kwargs)
    self.cookies.set(api_token.COOKIE, api_token.load_or_create(Path(os.environ["WHISPER_DATA_DIR"])))


_StarletteTestClient.__init__ = _client_init_with_token


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    path = tmp_path / "persist-store"
    monkeypatch.setenv("WHISPER_DATA_DIR", str(path))
    # The CLI, watcher and MCP tests read the token from this folder, as they do on a real Mac.
    api_token.load_or_create(path)
    return path


def pytest_configure(config):
    config.addinivalue_line("markers", "real_startup_checks: run the FFmpeg and package-lock startup checks for real")


@pytest.fixture(autouse=True)
def startup_checks_pass(request, monkeypatch):
    """Most tests start the app many times and fake `subprocess` or the packages; they should not depend on the
    FFmpeg on this Mac or its package versions. The modules that test those two checks opt out with
    `pytestmark = pytest.mark.real_startup_checks`."""
    if request.node.get_closest_marker("real_startup_checks"):
        return
    from backend import dependency_lock, ffmpeg_check
    monkeypatch.setattr(ffmpeg_check, "check", lambda *args, **kwargs: "8.1.2")
    monkeypatch.setattr(dependency_lock, "check", lambda *args, **kwargs: 0)


@pytest.fixture(autouse=True)
def fresh_nim_cooldowns():
    from backend import nim
    nim._COOLDOWN.clear()
    yield
    nim._COOLDOWN.clear()
