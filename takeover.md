# Takeover: STT-Studio next steps

_Written: 2026-12-29, after the defect clean-up pass. Read `handoff.md` first for the state and the reasons._

The goal is **active and not complete**. Do not mark it complete until every item in section 3 is either done with its evidence or the user has explicitly dropped it. Items are ordered by risk. Each has a start point, the work, and a done test.

## 0. Before you start

1. Run `git status` and `git log -3`. Expect a clean tree on `main`, with the commit that added this file on top.
2. Run the gates from the repo root, one at a time, in the foreground (commands in `docs/TODO.md`). Expected: backend 969 passed / 20 skipped; Playwright 307 passed; tsc exit 0 for both configs; `vite build` exit 0; evaluation 21 OK; pyflakes 34 findings (all fixture re-exports).
3. The four decisions in section 2 are answered (ADR 0067). Do not ask them again.
4. Check services: `scripts/login-service.sh status` (port 8765), FreeRouter on 3301. Do not restart 8765 without a reason; it runs against the real `data/`.

Rules that still apply: TDD (failing test first), ADR for each decision (`docs/adr/`, next number 0066), journal each loop stage (`.goal-loop/quality-2026-12-29-budget13.jsonl`, iteration 2 is due at Investigate), no attribution trailers on commits, never force-push, push to `origin/main` only once gates are green.

## 1. Credentials (user action, blocks hosted work)

- **S0. Rotate the FreeRouter sign-in password and revoke the API key.** Both were printed in plain text in chat on 2026-12-29. The user rotates them in the FreeRouter dashboard, then puts the new key in `.env` as `FREEROUTER_API_KEY`. Done when: the user confirms; the old key returns 401 from `/v1/audio/transcriptions`. Never print either value again.

## 2. Decisions (answered 2026-12-29, recorded in ADR 0067)

- **D1. Piece length for hosted speech: keep 100-second WAV pieces** (ADR 0064). The user had chosen "~3-minute compressed pieces" earlier, then confirmed the built behaviour. Revisit only if the gateway's size limit changes.
- **D2. MCP folder access: no restriction** (`any_readable`). The MCP server may read any absolute path the user can read. This is an accepted risk, not a defect. See S2.
- **D3. Access token: a token in the data folder, pasted once in the browser** (ADR 0066). The token is generated once, stored in `api-token` in the data folder (mode 0600), shown in the Settings panel, and read by the CLI and MCP server from `STT_STUDIO_TOKEN` or that file.
- **D4. Pyannote community-1: deferred.** The current 3.1 pipeline is pinned now. The migration stays open in S3.

## 3. Open work, by priority

### P0: security (from `.goal-loop/reports/Local transcription app gaps.md`, still open in code)

- **S1. No authentication on the local API. DONE in the working tree (2026-12-29, ADR 0066), not yet committed.** Every `/api` and `/v1` request now needs the token (Bearer header or the HttpOnly `stt_token` cookie), except `GET`/`POST /api/session`. Evidence: `backend/tests/test_api_token.py` (13 tests), the full backend suite (949 passed, 20 skipped), the Playwright suite (307 passed, including `frontend/tests/api-token.spec.ts`), and the CLI and MCP tests with the token. Known limits, recorded in ADR 0066: a local process running as the same user can read the token file; rotation is manual (delete `api-token` and restart). Open follow-up: the Settings panel sits in the "Vocabulary and models" column, because the app has no separate Settings page.
- **S2. MCP server can read any media file the user can read. ACCEPTED RISK (D2, ADR 0067).** No folder allowlist, by the user's choice. Kept mitigations: transcripts are labelled untrusted for the agent (`scripts/stt_mcp.py`), the MCP server cannot delete, and the agent host must keep a human approval on outbound actions. Open: reconsider if the user later asks for an allowlist.
- **S3. Diarizer model revisions: DONE (ADR 0067, ADR 0069); pyannote community-1 migration still deferred (D4).** The pipeline is loaded from `backend/diarizer_pipeline.yaml`, a vendored copy of the upstream config at `84fd2591…` in which the segmentation and embedding models are pinned: `pyannote/segmentation-3.0@e66f3d3b…` and `pyannote/wespeaker-voxceleb-resnet34-LM@837717dd…`. Removing the two suffixes gives back the upstream sha256 `04ad9cd5…`. Evidence: `backend/tests/test_diarizer_pin.py` (8 tests); on this Mac a real load and a real two-voice diarization give the same output as the old path. Open (deferred, D4): the community-1 migration, which needs Hugging Face gating and voice-threshold recalibration. Torch in the diarizer environment is 2.11.0 (GHSA-63cw-57p8-fm3p fix); pyannote.audio is 3.4.0. Done when `scripts/setup-diarizer.sh` reproduces that environment.
- **S4. Voice fingerprints are stored unencrypted. DONE (2026-12-29).** The opt-in copy in `frontend/src/components/KnownSpeakers.tsx` now says "stored on this Mac without encryption (FileVault encrypts the disk)". Evidence: `frontend/tests/known-speakers.spec.ts` asserts the sentence (red before the copy change, green after); `SECURITY.md` lines 16 and 20 state the plaintext storage. Responses, exports and backups are tested in `backend/tests/test_known_speakers.py:80`. Logs: `test_fingerprint_values_never_reach_the_log` (in `backend/tests/test_known_speakers.py`) runs the whole remember-and-recognise flow at DEBUG and asserts the fingerprint values are absent from the captured log. It is a guard: today the pipeline logs nothing there, so it would catch a future log line that printed a vector.
- **S5. Startup version check: DONE (ADR 0068).** The user chose "refuse to start" with a plain message. `backend/ffmpeg_check.py` refuses below FFmpeg 8.1.2 (or when it is missing or unreadable), and logs the version it accepted. Evidence: `backend/tests/test_ffmpeg_check.py` (12 tests); a real start with a fake 8.1.1 `ffmpeg` exits with the message, and a start with the real 8.1.2 logs `FFmpeg 8.1.2 accepted`. Resource limits: the user chose **no new limit** (the existing disk check before decoding is enough). Closed for now; revisit only if the user asks.

### P1: quality (the goal's core)

- **Q1. Chat-level audit of AI modes and translation output: DONE (ADR 0070).** `evaluation/chat_audit.py` runs every mode and a translation on six fixed synthetic transcripts and checks each output deterministically (numbers, names, owners, due dates, quotes, translation numbers and labels). Found and fixed: the default NIM model returned HTTP 404 on all seven keys, so every AI call fell back after a wasted request (default is now `qwen/qwen4-35b-a3b`, `tests/test_grounded_live.py` probes every model with a completion); a two-model chain reported a model error where the call had timed out; plain prompts wrote 'Owner not named' for stated commitments, asserted identities from addressed names, and wrote filler bullets for 'no action items'. Evidence: `docs/reports/chat-audit-2026-12-29*.md` (the final run has 0 flags; the checks are a floor, and identity attribution is read by a person). Remaining: the checks are not a measure of accuracy, and the default model has no benchmark against the retired one.
- **Q2. Accuracy: measured (ADR 0072, ADR 0073); thresholds not tightened.** `evaluation/speech_set.py` runs five local models on ten synthetic clips (six voices, two fast, names, terms, numbers). Numbers normalised, no prompt: small 6.3%, large-v3 and turbo 5.5%, Parakeet 6.8%, Qwen 10.1% (237 words). With the product's vocabulary hint (names listed as an upper bound): small 2.1%, large-v3 2.1%, turbo 4.6%, Qwen 5.9%; Parakeet gets no prompt. The hint also introduces new differences on Qwen. Unhinted runs repeat exactly on this Mac. Remaining: human voices (F2), and a hint list that a user would write without seeing the answers.
- **Q3. Whisper decoding: measured (ADR 0073 to ADR 0076). No default changed.** On real speech (first 20 minutes of a Quotient recording, machine reference), sequential decoding is best: small 17.7% WER, turbo 11.1%. Batched is worse: 22.7% and 18.2%, from deletions (490 and 390). The library's default VAD and batch size 1 give the same output, so neither VAD nor batch size is the cause; the timestamp setting explains about a third of the batched deletions (ADR 0076 addendum), but switching it off is not a usable product change and 2 to 3 points of the gap remain; the batched cause is otherwise open. Second decode does not beat sequential. The synthetic gains in ADR 0075 did not hold on real speech. Sequential: the 12% figure for small is mostly um/uh omission (6.5% of the reference). Content loss is about 5.0% for small and 1.4% for turbo. With fillers ignored (the user's chosen metric), conditioning off is better on both models on this one recording (small 10.4% vs 11.5%, turbo 7.6% vs 8.3%); the synthetic result was mixed, so it is not a default change yet (ADR 0076 correction). The user chose clean output (fillers not counted as errors). Open decision for the user: whether to change the previous-text conditioning default after a second labelled recording.
- **Q4. Large models measured: DONE (ADR 0071), but the clips cannot separate the models.** The earlier note that both large models were cached was wrong: `large-v3` was not on disk, and the product's turbo alias (`dropbox-dash/faster-whisper-large-v3-turbo`) was not either. Both were downloaded to `models/` (git-ignored) and measured through the product path with `STT_STUDIO_REAL_WHISPER_LARGE=1`. Every local model (small, large-v3, large-v3-turbo, Parakeet, Qwen) scores 0.000 on the short clip and 0.041 on the long clip: the same four words, one rare name and one spelling variant. Parakeet's load is verified again (passing test). Remaining: speed and memory not measured; the discriminating evidence is Q2.
- **Q5. Hosted models measured on one sentence only.** Both return the test sentence (WER 0.0). Start: add clips to the opt-in hosted WER test (`STT_STUDIO_REAL_HOSTED=1`, which uses the key). Done: numbers recorded. Requires S0 first.

### P1: reliability

- **R1. Hosted-job test flake. DONE (2026-12-30): 50 consecutive passes of `backend/tests/test_freerouter_speech.py` (20 + 30 runs, 12 tests each), no failure reproduced; the one earlier failure is not explained.** Failed once in about 20 runs with a 5-second wait. Not reproduced in this pass (15 isolated runs of `backend/tests/test_freerouter_speech.py` passed; full suite passed). Start: loop the file 20 times; if it fails, capture the assertion and the job's `status` and `info`. Done: root cause found, or 50 consecutive passes recorded.
- **R2. Dependency lock: DONE (ADR 0068).** `backend/requirements.lock` pins 62 runtime packages (Whisper and, on Apple Silicon, MLX-Audio) with hashes. Startup refuses on any mismatch (user's choice). The live venv was out of date: `uvicorn` was 0.54.0 under the 0.58.0 floor, so it was upgraded in place with a hash-checked install. Evidence: `backend/tests/test_dependency_lock.py` (8 tests); the full backend suite passes; `scripts/dev.sh` and the READMEs install from the lock. Both engines were restarted with the user's approval (no jobs running): the login service on 8765 with `launchctl kickstart -k`, and 8766 by hand. Both logs show `FFmpeg 8.1.2 accepted` and `62 locked packages match`, and both now return 401 without the token. Open: the lock is host-specific (macOS 14 or newer, arm64); the dev tools and `httpx` are not locked.
- **R3. Jobs and restarts. DONE (ADR 0077, 2026-12-30): the user chose queueing.** Submissions queue behind the running job; the cap (`WHISPER_MAX_ACTIVE_JOBS`) now defaults to 10 and counts queued plus running jobs; batches need room for all their files. Evidence: `backend/tests/test_job_queue.py` (3 tests; the queueing test failed before the change). Restarts still mark interrupted jobs as failed (unchanged). Previously:  The engine runs one transcription at a time and marks jobs interrupted by a restart as failed (`README.md`). That will queue badly once agents and the watch folder submit alongside the web page. Start: a test that two submissions are queued, not refused, if the design allows it. Done: decided in an ADR.
- **R4. Cancelled job, download still running. DONE (2026-12-30).** The download keeps running after cancel, by design, so the model is cached for the next job. The new app-level test `test_a_job_cancelled_during_its_download_is_not_transcribed_when_the_download_finishes` (`backend/tests/test_model_download.py`) cancels a job during its download and asserts it is never transcribed and stays cancelled. Mutation check: disabling the cancel guard in `run_job` makes it fail. Previously:  A cancelled job stops waiting for a download, but the download finishes in the background. Start: a test that the download is cancelled or its completion is ignored. Done: test passes.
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

- **L1. Refine-loop journal.** Journal: `.goal-loop/quality-2026-12-29-budget13.jsonl`. Iteration 2 ended at Revalidate with acceptance "fail". Iteration 3 (the P0 security round) is recorded from Investigate through Revalidate; check `loop_state.py next` for the stage that is due. Next: uncommitted work is committed and pushed (section 0 rules), then the P0 list continues with S5, then R2.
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
