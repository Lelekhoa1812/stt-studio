# STT-Studio: remaining work and handover

Last reviewed: 2026-12-30. Decisions are in `docs/adr/`. This file lists what is done, what is open, and who
owns the next step. An item moves to Done only when the evidence named in its line has been run.

## Done and verified

| Item | Evidence |
| --- | --- |
| FreeRouter as an opt-in AI provider, NVIDIA NIM stays the default (ADR 0061–0063) | `backend/tests/test_freerouter_provider.py`, Playwright `ai.spec.ts` |
| Hosted speech adapter: 100-second pieces, approximate times, key refusal (ADR 0064) | `backend/tests/test_freerouter_speech.py` (12 tests) |
| Hosted models listed, no download, key checked at submit, refused for live captions, offered on `/v1` once keyed (ADR 0065) | same file, Playwright `workflow.spec.ts` ("FreeRouter-hosted speech model") |
| Live check of both hosted models through the gateway: speech text correct, language honoured by ElevenLabs only | ADR 0065, "Language" consequence |
| API route docs match served routes (regression test `test_every_api_and_v1_route_is_documented_and_no_documented_route_is_missing`); privacy statements now say hosted speech sends audio | `backend/tests/test_agent_api.py`, `docs/TODO.md` |
| Real-audio WER: 9 local tests pass; 2 opt-in hosted tests (`STT_STUDIO_REAL_HOSTED=1`) score 0.0 on the test sentence | `backend/tests/test_real_wer.py` |
| Dead imports removed from `backend/app.py`; tests import moved names from their source modules; unused `app_module` imports removed from the test files | `pyflakes backend/app.py` clean; full backend suite 933 passed, 20 skipped |
| Hosted speech test file: imports at the top, no `noqa` mid-file imports, docstring no longer asserts an unverified cause | `backend/tests/test_freerouter_speech.py` (12 passed; pyflakes clean) |
| Fingerprint wording and logs: opt-in copy says "stored on this Mac without encryption"; log guard test keeps vector values out of the log | `frontend/tests/known-speakers.spec.ts`, `backend/tests/test_known_speakers.py` (log guard) |
| Speech set of ten synthetic clips, numbers normalised, five local models (ADR 0072): Qwen clearly weakest; small, large and Parakeet not separable at 237 words | `evaluation/tests/test_speech_set.py` (15 tests), `docs/reports/speech-set-2026-12-30.md`, raw `docs/reports/speech-set-2026-12-30-raw.json` |
| Vocabulary hint on the speech set (ADR 0073): small and large-v3 fall to 2.1% from 5.5-6.3%; Qwen net -10 errors with new differences; Parakeet gets no prompt; unhinted runs repeat exactly | `evaluation/tests/test_speech_set.py::HintTests`, `docs/reports/speech-set-hint-2026-12-30.md`, `docs/reports/speech-set-2026-12-30-repeat-raw.json` |
| Long-form decoding on two joined recordings (ADR 0074): both batched and sequential drop a sentence in some arrangement; previous-text conditioning off is mixed; no default changed | `evaluation/speech_set.py --long`, `--long --reverse`, `--conditioning`; `docs/reports/speech-set-long*-2026-12-30.md`, `speech-set-conditioning-2026-12-30.md` |
| Second decode and batched choice on two long recordings (ADR 0075): small 54 to 35 errors with second decode at about 1.6x time; turbo unchanged; batched total better for all three models but flips on one recording | `evaluation/speech_set.py --second`; `docs/reports/speech-set-second-decode-2026-12-30*` |
| Real 20-minute Quotient recording vs AWS transcript (ADR 0076): sequential best; batched 5-7 points worse from deletions; VAD setting not the cause; timestamps off narrows the batched gap (small 22.7 to 19.5, turbo 18.2 to 13.5) but is not a usable fix; about 6.5% of small's errors are fillers (um/uh, a verbatim-vs-clean choice); content loss about 5.0% for small and 1.4% for turbo (user chose clean output: fillers not counted as errors; report split is a follow-up); fillers-ignored WER: small 11.5%, turbo 8.3% sequential; conditioning off better on both on one recording (10.4%, 7.6%), not yet a default change (ADR 0076 correction) | `evaluation/speech_set.py --real`, `--batched-default-vad`; outputs kept private in `.local/speech-set/private/` |
| Submissions queue behind the running job; cap default 10 (ADR 0077, R3) | `backend/tests/test_job_queue.py`; `backend/app.py` `MAX_ACTIVE_JOBS`; `backend/batch_routes.py` |
| Large Whisper models measured through the product path (ADR 0071): large-v3 and the product's turbo, plus small, Parakeet and Qwen, all 0.000 short and 0.041 long; the clips cannot separate them | `backend/tests/test_real_wer.py` (`STT_STUDIO_REAL_WHISPER_LARGE=1`, 4 pass), `docs/adr/0071-large-whisper-models-measured.md` |
| AI modes audited on six synthetic transcripts and translation (ADR 0070): default NIM model is one that answers every key; a timed-out two-model chain reports 'took too long'; plain prompts follow the cited owner and identity rules | `evaluation/tests/test_chat_audit.py` (21 tests), `backend/tests/test_ai_modes.py`, `backend/tests/test_grounded_live.py` (opt-in, all 3 pass), `docs/reports/chat-audit-2026-12-29.md` (0 flags) |
| Local API token on `/api` and `/v1` (ADR 0066): token in `api-token` (0600), Bearer or HttpOnly cookie, paste-once in the browser, shown in Settings; CLI and MCP read it | `backend/tests/test_api_token.py` (13 tests), `frontend/tests/api-token.spec.ts` (2 tests) |
| Diarizer pinned to `pyannote/speaker-diarization-3.1@84fd25912480287da0247647c3d2b4853cb3ee5d`, with the segmentation and embedding sub-models pinned in a vendored config (ADR 0067, ADR 0069) | `backend/tests/test_diarizer_pin.py` (8 tests); real load and real diarization on this Mac give the old output |
| Startup refuses an FFmpeg below 8.1.2 (or missing or unreadable), and refuses when installed packages differ from `backend/requirements.lock` (ADR 0068) | `backend/tests/test_ffmpeg_check.py` (12 tests), `backend/tests/test_dependency_lock.py` (8 tests); real start with a fake 8.1.1 `ffmpeg` exits with the message |
| User decisions D1 to D4 recorded (ADR 0067): 100-second pieces kept, MCP reads any readable path (accepted risk), token pasted once, community-1 deferred | ADR 0067, `takeover.md` section 2 |

## Open

| # | Item | Why it is open | Owner / next step |
| --- | --- | --- | --- |
| 1 | Rotate the sign-in password and revoke the FreeRouter key printed in chat on 2026-12-29 | Both were shown in plain text in the conversation | User: rotate in the FreeRouter dashboard, then set the new key in `.env` |
| 3 | Forecasting purpose and architecture | Dropped by the user on 2026-12-29 ("not needed"). Removed from the goal's scope; no forecasting work is planned | None |
| 4 | STT pipeline accuracy | Measured (ADR 0072 to 0076). Open: batched deletions on real speech; sequential content loss (about 5.0% small, 1.4% turbo); one labelled recording only; thresholds not tightened | See `takeover.md` N8 and Q3 |
| 5 | API and chat audits | Route-to-docs drift test passes; chat-level AI audit done (ADR 0070). No fresh architecture audit on record | See `takeover.md` N9 |
| 6 | Continuous-refine-loop | `budget14` is spent and `budget15` stopped for a user decision | Open a new journal with the user's approval |
| 7 | Hosted timestamps | The gateway returns text only, so rows are one per 100-second piece | Open until the gateway adds segments, which the contract does not promise |
| 10 | Resource limits at startup (S5, second half) | Decided by the user: no new limit; the existing disk check before decoding stays. Closed unless the user reopens it | None |
| 11 | Engine tokens and age | 8765 uses `data/api-token`; 8766 used `/tmp/stt-studio-verify/api-token`. Both engines restarted and `frontend/dist` rebuilt on 2026-12-30 at 21:44 | None |
| 12 | Token limits (S1 follow-up) | A local process as the same user can read `api-token`; rotation is manual; the token panel sits in the "Vocabulary and models" column | Agent or user: decide if a Settings page is wanted |

## Verification gates (last run)

Run every command from the repository root unless noted. Run the backend suite alone, not in a background chain.

- Backend: `backend/.venv/bin/python -m pytest -q` (979 passed, 24 skipped on 2026-12-30 after damaged-recording export notes; the skips are opt-in real-audio tests)
- Lint: `PYTHONPATH=/tmp/pyflakes-lib python3 -m pyflakes backend/*.py backend/tests/*.py scripts/*.py $(git ls-files 'evaluation/*.py')` (0 findings on 2026-12-30: shared fixtures are registered as pytest plugins in `backend/tests/conftest.py`)
- Frontend typecheck: `cd frontend && ./node_modules/.bin/tsc --noEmit -p .` and `./node_modules/.bin/tsc -p tsconfig.tests.json --noEmit`
- Frontend build: `cd frontend && ./node_modules/.bin/tsc -b && ./node_modules/.bin/vite build`
- Browser: `cd frontend && ./node_modules/.bin/playwright test -c playwright.config.ts --workers=4` (308 passed, 0 skipped on 2026-12-30; run alone; a dropped dev server on 4173 gives `ERR_CONNECTION_REFUSED`. The live-engine history test reads `data/api-token`, so it needs the engine on 8765 with that token; it fails, not skips, if the engine refuses the token)
- Evaluation: `backend/.venv/bin/python -m unittest discover -s evaluation/tests` (87 OK)
- Opt-in real-audio WER: `STT_STUDIO_REAL_WHISPER=1 backend/.venv/bin/python -m pytest -q backend/tests/test_real_wer.py` (add `STT_STUDIO_REAL_HOSTED=1` for the hosted pair, which uses the FreeRouter key)
- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`, section "Audio speech and transcription"
