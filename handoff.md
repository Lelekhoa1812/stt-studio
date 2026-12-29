# Handoff: STT-Studio, hosted speech and defect clean-up

_Written: 2026-12-29. Focus for next session: general continuation. The detailed next steps are in `takeover.md`._

**Start here:** the goal ("continuously audit and refine STT-Studio to excellent quality, zero measurable gaps") is still **active and not complete**. The defects that could be cleared in this pass are cleared, and every gate is green. Read `takeover.md` first, then ask the user the decisions it lists before you change code.

## 1. Goal & Scope
- Objective: keep auditing and refining STT-Studio (local macOS speech-to-text: FastAPI backend in `backend/`, React/Vite frontend in `frontend/`). Record decisions as ADRs and progress in `docs/TODO.md` and the loop journal.
- Done in the session: FreeRouter as an opt-in AI provider (ADRs 0061–0063), and FreeRouter-hosted cloud speech (ADRs 0064–0065).
- In scope next: the open items in `takeover.md`.
- Out of scope: forecasting (the user dropped it on 2026-12-29). Fast mode is never to be enabled.
- User constraints that still apply:
  - Integrate a FreeRouter model only after the user confirms the key and the model.
  - Commit and push to `origin/main` once work is verified, as authorised.
  - Never mark the goal complete without verified evidence.

## 2. Current State & Changes Made
- Git: branch `main`, tracks `origin/main`. The last commit before this pass was `acacd34`, already pushed. The commit for this pass is the one that adds `handoff.md` and `takeover.md` (`git log -1`).
- Defect fixes in this pass:
  - `backend/tests/test_freerouter_speech.py`: imports moved to the top of the file (no mid-file `noqa` imports). `_media_tools` now comes from `backend.tests.test_model_controls`, as `test_transcript_warnings.py` already does. The `_await_job` docstring no longer asserts a cause that was never verified.
  - `backend/tests/test_agent_api.py`, `backend/tests/test_api.py`, `backend/tests/test_media_scan.py`: 11 unused `from backend import app as app_module` imports removed. They were left over from the earlier app cleanup.
  - `docs/TODO.md`: the backend count was 932 and is now 933 passed, 20 skipped. The flake status and the gate commands are corrected (they now run from the repo root).
  - The previous `handoff.md` (dated 2026-12-24, a closed round) was moved to `handoff-2026-12-24.md`. It was not deleted.
  - `takeover.md`: new, the detailed next-step list.
- Gate results from this pass, all run after the defect fixes:
  - Backend: `backend/.venv/bin/python -m pytest -q` gives 933 passed, 20 skipped, from the repo root.
  - Browser: Playwright gives 305 passed (run alone, `--workers=4`).
  - Frontend: `tsc --noEmit -p .` exit 0; `tsc -p tsconfig.tests.json --noEmit` exit 0; `tsc -b && vite build` exit 0.
  - Evaluation: 21 OK.
  - Lint: pyflakes gives 34 findings, all pytest fixture re-exports (deliberate idiom, see section 4).
- Services listening on this Mac (checked at the end of this pass):
  - FreeRouter gateway on `127.0.0.1:3301` (Node). Source: `/Users/liamle/Downloads/projects/free-router`.
  - Python on `127.0.0.1:8765` (the login service, against the real `data/`; see `handoff-2026-12-24.md`). Run `scripts/login-service.sh status` before touching it.
  - Python on `127.0.0.1:8766` (a verification engine).
  - Nothing on 4173 (Playwright starts its own dev server).
- Working tree: clean apart from this pass's files. `.goal-loop/` and `dist/` are ignored by git.

## 3. Key Decisions & Rationale
- **Hosted speech is opt-in and separate from local models.** Models: `fish/transcribe-2-pro` and `elevenlabs/scribe_v2`, both through FreeRouter. Source: ADR 0064, ADR 0065.
- **Audio is cut into 100-second WAV pieces, not the ~3-minute compressed pieces the user chose.** Reason: each piece must fit the gateway's 4 MiB limit, and no ffmpeg step is needed. Times are labelled approximate, as Qwen times are. Source: ADR 0064, and `backend/cloud_speech.py` (`PIECE_SECONDS = 100.0`). **Unconfirmed:** the user has not agreed to this deviation. See `takeover.md`, decision D1.
- **A missing key is refused before any upload.** The error names `FREEROUTER_API_KEY` and never shows the key. Source: `backend/request_checks.py`, `backend/cloud_speech.py`.
- **Live captions refuse hosted models.** Each caption piece would be a paid upload. Source: `backend/assist_routes.py` (`/api/live`).
- **The default AI provider stays NVIDIA NIM.** FreeRouter is opt-in via `PUT /api/ai/provider`. Source: ADR 0061–0063.
- **Privacy statements were corrected.** Once hosted speech existed, the footer, README, backend README, PRODUCT.md, the skill file and the API reference were false. They now say hosted models send audio to the provider.
- **No attribution trailers on new commits.** The user's skills rule forbids `Co-authored-by` and "Generated with" lines. Eight recent commits already carry `Co-authored-by: Grok Build` from tooling. Those are pushed. Do not rewrite them and do not force-push.

## 4. Failed Attempts & Gotchas
- Running pytest from inside `backend/` gives 38 collection errors. Run it from the repo root.
- Running gates in a background `( ... ) &` chain killed them after a few tests. Run the gates in the foreground, one at a time.
- pyflakes over the whole repo walks `backend/.venv`. Pass explicit paths (the command is in `docs/TODO.md`).
- Removing an import found by grep broke `test_ffmpeg_cancel.py`, because `from backend.app import X` lines were missed. Always confirm with pyflakes and the full suite.
- pyflakes ignores `# noqa`. The fixture re-exports (e.g. `from test_api import ...`, `client`, `server`) still show up as findings. Moving them into `conftest.py` would clear them.
- **Hosted-job flake (open):** it failed once in about 20 runs with the old 5-second wait. Not reproduced in this pass: 15 isolated runs of `test_freerouter_speech.py` passed, and so did the full suite. The wait is now 30 s. The cause is unknown; the longer wait is a mitigation, not a fix.
- **Credentials printed in chat (open, user action):** a FreeRouter sign-in password and an API key were shown in plain text earlier. They must be rotated. Do not print them again. The key lives in `.env` as `FREEROUTER_API_KEY` (gitignored).
- Playwright gives `ERR_CONNECTION_REFUSED` at `127.0.0.1:4173` if the dev server drops. Rerun it alone.
- Unverified: the hosted models were checked live with one sentence only (WER 0.0). They have not been measured on a clip set.

## 5. Next Steps
1. Read `takeover.md`. Ask the user the decisions it lists (D1 to D4) before changing code.
2. The user rotates the FreeRouter password and key (item S0 in `takeover.md`).
3. Start the next loop iteration at Investigate, per `.goal-loop/quality-2026-12-29-budget13.jsonl`.

Definition of done: every item in `takeover.md` is either done with its evidence, or the user has explicitly dropped it. The gates in section 2 are green on the commit that closes it. The goal is marked complete only when the user confirms that.

## 6. Relevant Files & Skills
- Inspect first: `takeover.md`, `docs/TODO.md`, `backend/cloud_speech.py`, `backend/nim.py`, `backend/tests/test_freerouter_speech.py`.
- Decisions: `docs/adr/0061-freerouter-ai-provider.md` through `docs/adr/0065-freerouter-hosted-speech-models.md`.
- Earlier close-out: `handoff-2026-12-24.md`.
- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`, section "Audio speech and transcription".
- Loop journal: `.goal-loop/quality-2026-12-29-budget13.jsonl`. Script: the `continuous-refine-loop` skill's `scripts/loop_state.py`.
- Skills to load: `continuous-refine-loop` (the loop and its journal), `test-driven-development` (new behaviour), `decision-records` (ADRs), `verification-before-completion` (before any claim of done).
