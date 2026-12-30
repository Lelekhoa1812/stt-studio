# ADR 0068: Refuse to start with an old FFmpeg or with packages that differ from the lock

Status: Accepted (2026-12-29)

## Context
The app runs `ffmpeg` from the PATH to decode every upload, so an old build means an old decoder. The
Dec 23 gap report (takeover S5) asked for a version check at startup. The backend's dependencies were
installed from floors (`backend/requirements.txt`) with no lock, so the environment could drift without
anyone noticing. Checking the live venv found the drift at once: `uvicorn` was 0.54.0, below the floor
0.58.0 the file already required.

## Decision
The user chose, for both checks: **refuse to start**, with a plain message that says what to do.

- **FFmpeg (`backend/ffmpeg_check.py`).** The app reads `ffmpeg -version` and requires 8.1.2 or newer
  (the patched release). It refuses when FFmpeg is missing, when the version cannot be read (a git build
  such as `N-…`), or when it is older. Each message names the fix: `brew upgrade ffmpeg` or
  `brew install ffmpeg`, then restart with `./scripts/start.sh`.
- **Locked packages (`backend/dependency_lock.py`, `backend/requirements.lock`).** The lock pins the
  Whisper runtime and, on Apple Silicon, the MLX-Audio runtime, with the hashes of every wheel. The app
  compares each locked name with the installed version. It refuses on any difference or missing package,
  and the message gives `python -m pip install --require-hashes -r backend/requirements.lock`.
  Dev and bot tools (`requirements-dev.txt`, `requirements-bot.txt`) are not in the lock.
- Both checks run in the app's startup hook before the instance lock is taken, so a refused start does
  not hold the lock. The accepted version and the number of matched packages are logged on
  `uvicorn.error`, which uvicorn shows in its startup output.
- `scripts/dev.sh` and the README install from the lock, so a fresh install passes the check.

## Consequences
- The lock was generated for this Mac (`uv pip compile … --generate-hashes --python-version 3.12`, host
  platform, macOS 14 or newer because `onnxruntime` ships no macOS 13 wheel). It is not portable to
  other platforms. Regenerate it on the target platform when the target changes.
- Upgrading a locked package by hand now stops the next start until the lock is regenerated or the
  pinned version is restored. That is the intent.
- The installed venv was upgraded in place: `uvicorn` 0.54.0 to 0.58.0, with a hash-checked install
  of the lock. With the user's approval (no jobs running), the engines on 8765 and 8766 were restarted
  and both logs show the two checks passing.
- `httpx` and `pytest` (dev tools) are not in the lock. The check does not cover them.
- Resource limits (S5, second half): the user chose no new limit. The disk check before decoding stays
  the only one.

## Tests
- `backend/tests/test_ffmpeg_check.py` (12 tests): version parsing, accepted, older, unreadable, missing,
  startup log line, and refusal through the real startup hook.
- `backend/tests/test_dependency_lock.py` (8 tests): every pin has hashes, name normalisation, matching
  passes, drift and missing packages are refused with the fix, the repository lock matches the
  environment, startup log, and refusal through startup.
- `backend/tests/conftest.py`: an autouse fixture stubs both checks for other tests (they fake
  `subprocess` and should not depend on this Mac's FFmpeg); the two modules above opt out with the
  `real_startup_checks` marker.
- Manual: `python -m uvicorn` with a fake `ffmpeg` reporting 8.1.1 exits with the message; with the real
  8.1.2 it logs `FFmpeg 8.1.2 accepted` and `N locked packages match`.

Addendum 2026-12-30: CI runs on Linux and had failed on every push since this ADR, because three tests ran the real lock
check (and one the real FFmpeg check) there. The test that compares the lock with the running machine is now skipped off
Apple Silicon macOS, and the other two stub the checks they are not testing. Local gates alone did not show this; check the
CI run after every push.

Later (2026-12-31, chosen by the user): the development tools in `requirements-dev.txt` are pinned to exact
versions. They stay out of the runtime lock, and the startup check does not cover them.
