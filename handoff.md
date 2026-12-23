# Handoff: STT Studio close-out (paused)

_Written: 2026-12-23. Focus for next session: finish the close-out when the user says CONTINUE._

**Start here:** the job is paused at the user's request to save AI credit. Do nothing until they say CONTINUE, then start at section 5. All approved build work is committed (`085954c`) and pushed to `origin/main`.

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

- **Real AI client check failed:** headless `claude -p` answered "OAuth session expired". The user must sign in again first.
- **Login service check not run.** `scripts/login-service.sh install` runs the real app on the real `data/`, which would upgrade the database. Test it with `WHISPER_DATA_DIR` added to the plist's `EnvironmentVariables`, pointing at a throwaway folder, on a free port (8765 is used by an unrelated server of the user's). Then uninstall.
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

1. Confirm CI is green on the latest `main`: `gh run list --limit 3`.
2. Login service: install, point at a throwaway data folder, start, check the address answers, uninstall. The user approved this on 2026-12-23. The project is inside `Downloads`, so macOS may block it; check `~/Library/Logs/stt-studio/server.log`.
3. Real AI client, after the user signs in to the `claude` CLI: connect `scripts/stt_mcp.py` to a throwaway engine with `STT_STUDIO_URL`, then transcribe, read, list and export one made-up recording. To add it for real use: `claude mcp add stt-studio -- <repo>/.venv/bin/python <repo>/scripts/stt_mcp.py`.
4. Give the final report and close. Say that AXION SharePoint was not consulted (personal repo).

Definition of done: steps 1 to 3 reported as passed or failed, and the final report given.

## 6. Relevant Files & Skills

- Inspect first: `scripts/login-service.sh`, `scripts/stt_mcp.py`.
- Research report (local, not in git): `.goal-loop/reports/Local transcription app gaps.md`. Written before this round, so some gaps it lists are now closed.
- Skills/tools to load: None needed.
