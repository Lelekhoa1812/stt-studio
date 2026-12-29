# Takeover: STT-Studio next steps

_Written: 2026-12-29, after the defect clean-up pass. Read `handoff.md` first for the state and the reasons._

The goal is **active and not complete**. Do not mark it complete until every item in section 3 is either done with its evidence or the user has explicitly dropped it. Items are ordered by risk. Each has a start point, the work, and a done test.

## 0. Before you start

1. Run `git status` and `git log -3`. Expect a clean tree on `main`, with the commit that added this file on top.
2. Run the gates from the repo root, one at a time, in the foreground (commands in `docs/TODO.md`). Expected: backend 933 passed / 20 skipped; Playwright 305 passed; tsc exit 0 for both configs; `vite build` exit 0; evaluation 21 OK; pyflakes 34 findings (all fixture re-exports).
3. Ask the user the decisions in section 2 with `AskQuestion` before you write code for them.
4. Check services: `scripts/login-service.sh status` (port 8765), FreeRouter on 3301. Do not restart 8765 without a reason; it runs against the real `data/`.

Rules that still apply: TDD (failing test first), ADR for each decision (`docs/adr/`, next number 0066), journal each loop stage (`.goal-loop/quality-2026-12-29-budget13.jsonl`, iteration 2 is due at Investigate), no attribution trailers on commits, never force-push, push to `origin/main` only once gates are green.

## 1. Credentials (user action, blocks hosted work)

- **S0. Rotate the FreeRouter sign-in password and revoke the API key.** Both were printed in plain text in chat on 2026-12-29. The user rotates them in the FreeRouter dashboard, then puts the new key in `.env` as `FREEROUTER_API_KEY`. Done when: the user confirms; the old key returns 401 from `/v1/audio/transcriptions`. Never print either value again.

## 2. Decisions the user must make first

- **D1. Piece length for hosted speech.** The user chose "~3-minute compressed pieces". The build uses 100-second uncompressed WAV pieces, which fit the gateway's 4 MiB limit without ffmpeg (`backend/cloud_speech.py`, `PIECE_SECONDS = 100.0`). Options: keep 100 s WAV (what is built); move to ~3-minute compressed pieces (needs an ffmpeg encode step, and must still stay under 4 MiB, so it needs a check). Done when: ADR 0064 is updated or superseded with the choice.
- **D2. Which folders the MCP server may read.** Needed for S2. Ask for the list of approved folders (or "none, refuse all but the watch folder").
- **D3. Access token behaviour.** Needed for S1. Ask: token in `.env` (`STT_STUDIO_TOKEN`) shared by the web app, CLI and MCP, or a token shown once in Settings?
- **D4. Pyannote community-1.** Needed for S3. It is gated on Hugging Face and recalibrating voice matching is needed. Ask whether to proceed now or defer after S3's torch and model-pin fixes.

## 3. Open work, by priority

### P0: security (from `.goal-loop/reports/Local transcription app gaps.md`, still open in code)

- **S1. No authentication on the local API.** Confirmed in code this pass: no access token in `backend/`, `scripts/` or `frontend/src`. The API rejects non-loopback peers and foreign Host headers (`backend/middleware.py`), but any local process, including another account on the Mac, can call it and download a full backup. A page on another localhost port also passes the origin check. Start: write a failing test in `backend/tests/test_api.py` that a request without the token is refused on `/api` and `/v1`. Work: per-install token (D3), used by the web app, `scripts/stt_cli.py` and `scripts/stt_mcp.py`. Done: failing test passes; the Playwright suite and the CLI tests still pass with the token.
- **S2. MCP server can read any media file the user can read.** `scripts/stt_mcp.py` takes absolute paths and has no folder allowlist (grep found none). A recording with spoken instructions could steer an agent to move private content out. Start: failing test that a path outside the approved folders is refused. Work: allowlist (D2), keep the outbound-action advice in the README. Done: refusals tested; existing MCP tests pass after the allowlist is set in the test fixture.
- **S3. Diarizer uses `pyannote/speaker-diarization-3.1` with no revision pin.** Model id: `backend/diarization.py:25` and `backend/diarize_cli.py:76`. Torch in the diarizer environment is 2.11.0 (fixes GHSA-63cw-57p8-fm3p; see `scripts/setup-diarizer.sh`), pyannote.audio is 3.4.0. The code loads the repository without pinning a revision. Start: pin the revision in both files and add a test that the pin is used. Work: decide D4. Done: pinned revision tested; `scripts/setup-diarizer.sh` reproduces the environment.
- **S4. Voice fingerprints are stored unencrypted.** Mentioned in `backend/README.md`; no encryption in the code. Fingerprints are biometric and are off by default, excluded from backups and erasable. Start: state the plaintext storage in the UI where a user opts in, and in `SECURITY.md`. Done: copy reviewed in the browser (Playwright test added) and in `SECURITY.md`.
- **S5. No FFmpeg or package version check at startup, and no resource limits.** Confirmed: no startup check found. The installed FFmpeg is 8.1.2, the patched version. Start: a test that startup logs the FFmpeg version and refuses below 8.1.2 (or warns; ask). Done: test passes.

### P1: quality (the goal's core)

- **Q1. Chat-level audit of AI modes and translation output. Not started.** Files: `backend/assist_routes.py`, the prompts in `backend/nim.py`, `backend/tests/test_ai_modes.py`. Start: pick a fixed set of cached transcripts, run each mode (summary, action items, quote-checked modes) and translation, and record the outputs. Check that quotes exist in the transcript and that action items name an owner or say none. Done: an audit record in `docs/reports/` (create it), defects fixed with tests, evidence in the journal.
- **Q2. Accuracy: larger clip set, thresholds not tightened.** `backend/tests/test_real_wer.py`: `MAX_WER = 0.10` (line 44), `HINTED_MAX_WER = 0.03` (line 56). Nine local tests and two hosted tests pass, but only a few clips are used. Start: add clips, measure each model, and only then tighten thresholds (to the measured value plus a margin, with the margin written down). Done: an ADR records the numbers and the new thresholds.
- **Q3. Whisper decoding choices are unmeasured.** The report asks whether batched mode costs accuracy and whether turning off previous-text conditioning reduces invented or looping text. Start: measure both on the Q2 set with `evaluation/`. Done: results in an ADR; default changed only if the measure supports it.
- **Q4. Models not measured:** `large-v3` and `large-v3-turbo` are cached but untested; Parakeet's load was reported working on 2026-12-24 but not re-run in this pass. Start: run the opt-in WER test for each. Done: measured numbers in the ADR from Q2.
- **Q5. Hosted models measured on one sentence only.** Both return the test sentence (WER 0.0). Start: add clips to the opt-in hosted WER test (`STT_STUDIO_REAL_HOSTED=1`, which uses the key). Done: numbers recorded. Requires S0 first.

### P1: reliability

- **R1. Hosted-job test flake.** Failed once in about 20 runs with a 5-second wait. Not reproduced in this pass (15 isolated runs of `backend/tests/test_freerouter_speech.py` passed; full suite passed). Start: loop the file 20 times; if it fails, capture the assertion and the job's `status` and `info`. Done: root cause found, or 50 consecutive passes recorded.
- **R2. No dependency lock file.** `backend/requirements.txt` has floors (`fastapi>=0.168.3,<1`, `python-multipart>=0.0.37`) but no lock or hashes. The login service runs the existing environment without reinstalling, so it can drift. Start: generate a lock with hashes. Done: lock file committed; a startup check compares installed versions with the lock and refuses to start on a mismatch (or warns; ask).
- **R3. Jobs and restarts.** The engine runs one transcription at a time and marks jobs interrupted by a restart as failed (`README.md`). That will queue badly once agents and the watch folder submit alongside the web page. Start: a test that two submissions are queued, not refused, if the design allows it. Done: decided in an ADR.
- **R4. Cancelled job, download still running.** A cancelled job stops waiting for a download, but the download finishes in the background. Start: a test that the download is cancelled or its completion is ignored. Done: test passes.
- **R5. Lint: 34 pyflakes findings, all pytest fixture re-exports.** Start: move the shared fixtures (`client`, `server`, `api`, `serve`) into `backend/tests/conftest.py`. Done: pyflakes gives 0 findings for `backend/tests/*.py` and the full suite passes.
- **R6. Commit trailers.** The last eight commits carry `Co-authored-by: Grok Build <cursoragent@cursor.com>` added by tooling. They are pushed; rewriting them would need a force-push, which is not allowed. Start: check `git log -1 --format=%B` before every push and remove any trailer on unpushed commits (amend is safe only before the push). Done: no new trailers.

### P2: features and coverage

- **F1. Live meeting transcription.** `backend/meeting_bot.py` joins a Meet, Teams or Zoom link as a browser guest and logs who is speaking. The name-suggestion route is `backend/job_routes.py` (lines 78–87). It is tested only against a mock page. Start: verify the join and speaker selectors against a real meeting, with the user present. Done: a recorded manual check in `docs/TODO.md`.
- **F2. Speaker recognition on real voices.** Tested only on synthetic macOS `say` voices. Some pairs merge (Karen and Moira, with both torch versions). Start: record two or three real speakers and measure. Done: the threshold and the merge limits recorded in an ADR.
- **F3. Overlapping speech.** The code flags a second speaker with 30% of the winner's overlap as `overlap: True` (`backend/diarization.py`, around line 430). Not measured on real meetings. Start: measure with F2's recordings. Done: number recorded.
- **F4. Speaker labels on MLX engines.** Refused on MLX engines per the 2026-12-24 handoff. Not re-checked. Start: confirm the refusal message and decide if it stays. Done: decision in an ADR.
- **F5. Browsers and hardware not tested:** Safari, Firefox, a physical microphone, the official `openai` Python client against `/v1`, and client-disconnect cancellation on `/v1`. Start: each as a Playwright or pytest case where possible; otherwise a manual check recorded in `docs/TODO.md`. Done: each marked tested or explicitly dropped.

### P2: hosted speech (feature follow-ups)

- **H1. Timestamps are coarse.** The gateway returns text only, so there is one row per 100-second piece (or per piece length chosen in D1). Open until the gateway adds segments; do not promise it.
- **H2. Hosted cost and consent.** Each hosted job uploads all of its audio, and each piece is billed to the account. The UI says so (`frontend/src/components/ConfigPanel.tsx`). Start: check whether a job can be large enough to surprise the user, and whether a cost line is needed. Unverified in this pass.
- **H3. Language is not offered for hosted models.** ADR 0065 records that ElevenLabs Scribe v2 honours the `language` field and Fish Transcribe 2 Pro ignores it. Start: decide whether a language choice should be offered for ElevenLabs only. Done: decision in ADR 0065 (or a new ADR), and the UI matches it, with a Playwright check.

### Process

- **L1. Refine-loop journal.** Iteration 1 is recorded through Revalidate with acceptance "fail", 3 open findings, signature "forecast-definition-audits-not-started". This pass is recorded as iteration 2 (see `handoff.md`). Next: iteration 3 starts at Investigate, from the top of this list.
- **L2. Pending task from the earlier to-do list:** "Budget12 iteration 3: find next measurable quality gap". Superseded by this list; close it in the journal when you start.

## 4. Known facts and where they live

- Hosted speech design: ADR 0064 (adapter) and ADR 0065 (models, language, approximate times).
- FreeRouter provider: ADR 0061 to 0063.
- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`.
- Dropped: forecasting (user, 2026-12-29). Do not reopen without the user.
- Earlier close-out and environment notes: `handoff-2026-12-24.md`.

## 5. Definition of done for the whole list

- Every P0 and P1 item is done with evidence, or dropped by the user in writing.
- Gates in section 0 are green on the final commit.
- Journal shows the stages and an acceptance pass.
- The user confirms the goal is complete. Until then, the goal stays active.
