"""Refuse to start with an FFmpeg older than the patched release, and say how to fix it.

The app runs `ffmpeg` from the PATH to decode every upload, so an old build is an old decoder. The check reads
`ffmpeg -version` once at startup, logs the version it accepted, and raises `FFmpegTooOld` with a plain message
otherwise. Uvicorn prints that message in the startup log, and the app does not serve requests.
"""
import re
import subprocess

MINIMUM = (8, 1, 2)
MINIMUM_TEXT = "8.1.2"
_VERSION = re.compile(r"ffmpeg version n?(\d+)\.(\d+)(?:\.(\d+))?")
_FIX = "Upgrade it with `brew upgrade ffmpeg` (or `brew install ffmpeg` if it is missing), then restart the app with ./scripts/start.sh."


class FFmpegTooOld(RuntimeError):
    """The installed FFmpeg is missing, unreadable, or older than MINIMUM_TEXT."""


def parse_version(first_line: str) -> tuple[int, int, int] | None:
    """The numeric version in the first line of `ffmpeg -version`, or None when it is not a release number."""
    match = _VERSION.search(first_line)
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch or 0)


def check(binary: str = "ffmpeg") -> str:
    """Return the accepted version text, or raise FFmpegTooOld with the message to show the user."""
    try:
        completed = subprocess.run([binary, "-version"], capture_output=True, text=True, timeout=20, check=False)
    except FileNotFoundError as exc:
        raise FFmpegTooOld(f"FFmpeg was not found, but STT Studio needs FFmpeg {MINIMUM_TEXT} or newer. "
                           "Install it with `brew install ffmpeg`, then restart the app with ./scripts/start.sh.") from exc
    except (OSError, subprocess.SubprocessError) as exc:
        raise FFmpegTooOld(f"FFmpeg could not be started ({exc}). STT Studio needs FFmpeg {MINIMUM_TEXT} or newer. "
                           f"{_FIX}") from exc
    first_line = (completed.stdout or "").splitlines()[0] if (completed.stdout or "").strip() else ""
    version = parse_version(first_line)
    if version is None:
        raise FFmpegTooOld(f"STT Studio could not read the FFmpeg version (the first line was {first_line!r}). "
                           f"It needs a release of FFmpeg {MINIMUM_TEXT} or newer. {_FIX}")
    if version < MINIMUM:
        found = ".".join(str(part) for part in version)
        raise FFmpegTooOld(f"FFmpeg {found} is installed, but STT Studio needs FFmpeg {MINIMUM_TEXT} or newer "
                           f"(the patched release). {_FIX}")
    return ".".join(str(part) for part in version)
