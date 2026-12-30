"""The app refuses to start when the installed packages differ from backend/requirements.lock."""
import logging
import platform
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import dependency_lock, ffmpeg_check
from backend.app import create_app
from backend.runtimes import ModelManager

pytestmark = pytest.mark.real_startup_checks
LOCK = Path(__file__).resolve().parents[1] / "requirements.lock"
SAMPLE = """\
fastapi==0.168.4 \\
    --hash=sha256:aaaa
# via -r requirements.txt
Python_Multipart==0.0.37 \\
    --hash=sha256:bbbb
uvicorn==0.58.0 \\
    --hash=sha256:cccc
"""


def test_the_lock_pins_every_package_with_hashes():
    text = LOCK.read_text(encoding="utf-8")
    pins = dependency_lock.locked_versions(text)
    assert "uvicorn" in pins and "fastapi" in pins
    # Every pinned requirement carries at least one hash, so a changed download fails the install.
    blocks = re.split(r"\n(?=[A-Za-z0-9])", text)
    pinned_blocks = [block for block in blocks if re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*==", block)]
    assert len(pinned_blocks) == len(pins)
    assert all("--hash=sha256:" in block for block in pinned_blocks)


def test_names_are_compared_the_way_pip_normalises_them():
    assert dependency_lock.locked_versions(SAMPLE) == {
        "fastapi": "0.168.4", "python-multipart": "0.0.37", "uvicorn": "0.58.0"}


def test_a_matching_environment_passes():
    installed = {"fastapi": "0.168.4", "python-multipart": "0.0.37", "uvicorn": "0.58.0"}
    checked = dependency_lock.check(lock_text=SAMPLE, installed=installed.get)
    assert checked == 3


def test_a_drifted_package_is_refused_with_the_fix():
    installed = {"fastapi": "0.168.4", "python-multipart": "0.0.37", "uvicorn": "0.54.0"}
    with pytest.raises(dependency_lock.LockMismatch) as refused:
        dependency_lock.check(lock_text=SAMPLE, installed=installed.get)
    message = str(refused.value)
    assert "uvicorn is 0.54.0, the lock says 0.58.0" in message
    assert "pip install --require-hashes -r backend/requirements.lock" in message


def test_a_missing_package_is_refused():
    installed = {"fastapi": "0.168.4", "uvicorn": "0.58.0"}
    with pytest.raises(dependency_lock.LockMismatch) as refused:
        dependency_lock.check(lock_text=SAMPLE, installed=installed.get)
    assert "python-multipart is not installed" in str(refused.value)


@pytest.mark.skipif((sys.platform, platform.machine()) != ("darwin", "arm64"),
                    reason="the lock is generated for Apple Silicon macOS (ADR 0068)")
def test_the_repository_lock_matches_this_environment():
    # The guard the app itself runs at startup: if this fails, the app will refuse to start too.
    assert dependency_lock.check() == len(dependency_lock.locked_versions(LOCK.read_text(encoding="utf-8")))


@pytest.fixture
def startup_lines():
    """Lines the app logs on uvicorn.error at startup, read directly rather than through caplog."""
    lines = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())

    logger = logging.getLogger("uvicorn.error")
    handler = Collect(level=logging.INFO)
    previous = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield lines
    logger.removeHandler(handler)
    logger.setLevel(previous)


def test_startup_logs_how_many_packages_were_checked(monkeypatch, data_dir, startup_lines):
    monkeypatch.setattr(dependency_lock, "check", lambda *args, **kwargs: 123)
    monkeypatch.setattr(ffmpeg_check, "check", lambda *args, **kwargs: "8.1.2")
    with TestClient(create_app(ModelManager())):
        pass
    assert any(line == "123 locked packages match backend/requirements.lock" for line in startup_lines)


def test_the_app_does_not_start_when_packages_drift(monkeypatch, data_dir):
    def refuse(*args, **kwargs):
        raise dependency_lock.LockMismatch("uvicorn is 0.54.0, the lock says 0.58.0.")

    monkeypatch.setattr(dependency_lock, "check", refuse)
    monkeypatch.setattr(ffmpeg_check, "check", lambda *args, **kwargs: "8.1.2")
    with pytest.raises(dependency_lock.LockMismatch, match="0.58.0"):
        with TestClient(create_app(ModelManager())):
            pass
