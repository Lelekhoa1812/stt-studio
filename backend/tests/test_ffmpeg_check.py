"""The app refuses to start with an FFmpeg older than the patched 8.1.2, and says what to do about it."""
import logging
import stat

import pytest
from fastapi.testclient import TestClient

from backend import dependency_lock, ffmpeg_check
from backend.app import create_app
from backend.runtimes import ModelManager

pytestmark = pytest.mark.real_startup_checks


@pytest.fixture
def startup_lines():
    """Lines the app logs on uvicorn.error at startup. Read directly: other tests may have changed propagation."""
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


def _fake_ffmpeg(tmp_path, first_line: str):
    """A stand-in `ffmpeg` binary that prints one version line, as the real one does."""
    script = tmp_path / "ffmpeg"
    script.write_text(f"#!/bin/sh\necho '{first_line}'\necho 'built with clang'\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.mark.parametrize("line, expected", [
    ("ffmpeg version 8.1.2 Copyright (c) 2000-2026 the FFmpeg developers", (8, 1, 2)),
    ("ffmpeg version 8.1.1 Copyright (c) 2000-2026 the FFmpeg developers", (8, 1, 1)),
    ("ffmpeg version 6.1.1-tessus Copyright (c) 2000-2023", (6, 1, 1)),
    ("ffmpeg version n8.2 Copyright (c) 2000-2026", (8, 2, 0)),
    ("ffmpeg version N-120345-gabc123 Copyright (c) 2000-2026", None),
    ("something else entirely", None),
])
def test_version_line_is_read_or_marked_unknown(line, expected):
    assert ffmpeg_check.parse_version(line) == expected


def test_a_patched_ffmpeg_is_accepted_and_its_version_returned(tmp_path):
    binary = _fake_ffmpeg(tmp_path, "ffmpeg version 8.1.2 Copyright (c) 2000-2026 the FFmpeg developers")
    assert ffmpeg_check.check(binary) == "8.1.2"


def test_an_older_ffmpeg_is_refused_with_the_fix(tmp_path):
    binary = _fake_ffmpeg(tmp_path, "ffmpeg version 8.1.1 Copyright (c) 2000-2026")
    with pytest.raises(ffmpeg_check.FFmpegTooOld) as refused:
        ffmpeg_check.check(binary)
    message = str(refused.value)
    assert "8.1.1" in message and "8.1.2" in message
    assert "brew upgrade ffmpeg" in message
    assert "start.sh" in message


def test_an_unreadable_version_is_refused_not_guessed(tmp_path):
    binary = _fake_ffmpeg(tmp_path, "ffmpeg version N-120345-gabc123 Copyright (c) 2000-2026")
    with pytest.raises(ffmpeg_check.FFmpegTooOld) as refused:
        ffmpeg_check.check(binary)
    assert "could not read" in str(refused.value).lower()
    assert "brew upgrade ffmpeg" in str(refused.value)


def test_a_missing_ffmpeg_is_refused_with_the_install_command(tmp_path):
    with pytest.raises(ffmpeg_check.FFmpegTooOld) as refused:
        ffmpeg_check.check(str(tmp_path / "no-such-ffmpeg"))
    assert "brew install ffmpeg" in str(refused.value)


def test_startup_logs_the_version_it_accepted(monkeypatch, data_dir, startup_lines):
    monkeypatch.setattr(ffmpeg_check, "check", lambda *args, **kwargs: "8.1.2")
    monkeypatch.setattr(dependency_lock, "check", lambda *args, **kwargs: 0)  # the lock has its own tests
    with TestClient(create_app(ModelManager())):
        pass
    assert any(line.startswith("FFmpeg 8.1.2 accepted") for line in startup_lines)


def test_the_app_does_not_start_with_an_old_ffmpeg(monkeypatch, data_dir):
    def refuse(*args, **kwargs):
        raise ffmpeg_check.FFmpegTooOld("FFmpeg 8.1.1 is installed, but 8.1.2 or newer is needed.")

    monkeypatch.setattr(ffmpeg_check, "check", refuse)
    with pytest.raises(ffmpeg_check.FFmpegTooOld, match="8.1.2 or newer"):
        with TestClient(create_app(ModelManager())):
            pass
