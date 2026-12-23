# Handoff: STT Studio close-out (closed)

_Written: 2026-12-24. Focus for next session: general continuation._

**Start here:** the close-out is finished. The only item left is one the user has to unblock: a real AI client run (section 5).

## 1. Goal & Scope

- Close out the gap-filling mission: fix the chosen defects, add the chosen extras, run the approved checks, push, leave a handover.
- The user chose "Finish and close": no further audit rounds.
- Not chosen, so out of scope: limiting which files AI agents can access, a manual-test checklist, pyannote community-1, any change to the API's security rules.
- No deployment.

## 2. Current State & Changes Made

Done in this round, all in `085954c`:

- Model downloads no longer hold the engine lock, and jobs with a model on disk pass one that is waiting for a download (`backend/runtimes.py`, `backend/app.py`).
- A translation that cannot be saved is still returned, marked `saved: false` (`backend/assist_routes.py`).
- New `repeated_text` and `doubtful_text` warnings (`backend/transcript_checks.py`).
- Parakeet loads; Qwen3-ASR gets approximate times (`backend/mlx_chunks.py`, `backend/runtimes.py`).
- OpenAI-compatible `/v1/audio/transcriptions`, `/v1/audio/translations`, `/v1/models` (`backend/openai_routes.py`).
- Speaker environment rebuilt with torch 2.11.0, pyannote.audio still 3.4.0 (`scripts/setup-diarizer.sh`, `backend/diarize_cli.py`).

Done locally, nothing to commit:

- `backend/.venv` now has FastAPI 0.168.4 and python-multipart 0.0.37.
- `.local/diarizer-venv` is rebuilt; the old one is deleted.

Checks on the committed tree: ruff clean; backend 810 passed, 6 skipped; evaluation OK; `tsc` and build clean; Playwright 278 passed, 1 skipped.

Live NVIDIA translation re-check: 4 of 4 runs passed, including the mostly-Japanese case that had been rejected.

Git: branch `main`. No servers of ours are left running.

## 3. Key Decisions & Rationale

- Database stays at schema version 8. It upgrades on first run and older versions cannot open it; copy `data/` first.
- torch 2.11.0, not 2.10.0: the upgrade worker reported an OSV entry (CVE-2026-4538) against 2.10.0. Not re-checked.
- `.local/diarizer-venv` pins `setuptools` below 82 because torch requires it.

## 4. Failed Attempts & Gotchas

- **Real AI client:** on 2026-12-24 Claude Code connected to `scripts/stt_mcp.py` and listed its five tools, but the model call failed with "OAuth session expired". Transcribe, status, read, list and export passed over the same protocol, driven by a script against a real engine. Jobs are asynchronous: check status before reading.
- **Login service (passed 2026-12-24, then removed):** started with `launchctl bootstrap`, served the app, transcribed, and wrote its database inside `Downloads`. The log's two `getcwd ... Operation not permitted` lines are harmless. An actual log-out and log-in was not tried. To test again, add `WHISPER_DATA_DIR` to the plist's `EnvironmentVariables` so the real `data/` is not upgraded, and use a free port.
- Never start the engine or import `backend.app` without `WHISPER_DATA_DIR` outside the repo.
- Never print or commit values from `.env`.
- The session scratch folder is wiped by a restart. Cached models are in `models/`; copy with `cp -cRL` (snapshot files are links into `models/blobs`).
- Commits carry no attribution trailers (user's skills rule).
- Speaker recognition has only been tested on synthetic `say` voices. Some voice pairs merge (Karen and Moira), with both torch versions.
- `/v1` output for Qwen3-ASR does not say its times are approximate. Speaker labels stay refused on MLX engines.
- A cancelled job stops waiting for a download, but the download itself finishes in the background.
- Untested: physical microphone, Safari, Firefox, a real meeting join, the official `openai` Python client, client-disconnect cancellation on `/v1`.
- One worker had a two-test pytest command blocked by auto mode and ran the suite through a test runner script instead.

## 5. Next Steps

1. Only if wanted: the user signs in with the `claude` CLI, then `claude mcp add stt-studio -- <repo>/.venv/bin/python <repo>/scripts/stt_mcp.py` with the engine running, and asks it to transcribe a recording.

Definition of done: that run reported as passed or failed. Everything else is done.

## 6. Relevant Files & Skills

- Inspect first: `scripts/login-service.sh`, `scripts/stt_mcp.py`.
- Research report (local, not in git): `.goal-loop/reports/Local transcription app gaps.md`. Written before this round, so some gaps it lists are now closed.
- Skills/tools to load: None needed.
