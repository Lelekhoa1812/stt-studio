# STT-Studio: remaining work and handover

Last reviewed: 2026-12-29. Decisions are in `docs/adr/`. This file lists what is done, what is open, and who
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

## Open

| # | Item | Why it is open | Owner / next step |
| --- | --- | --- | --- |
| 1 | Rotate the sign-in password and revoke the FreeRouter key printed in chat on 2026-12-29 | Both were shown in plain text in the conversation | User: rotate in the FreeRouter dashboard, then set the new key in `.env` |
| 2 | Hosted-job test flake: failed once in about 20 runs | Unknown cause. Not reproduced in 15 isolated runs of `test_freerouter_speech.py` or in the full suite. The wait is 30 s, a mitigation and not a root-cause fix | Agent: if it recurs, capture the assertion and the job's `status`/`info` |
| 3 | Forecasting purpose and architecture | Dropped by the user on 2026-12-29 ("not needed"). Removed from the goal's scope; no forecasting work is planned | None |
| 4 | STT pipeline accuracy audit | Partly done. Opt-in real-audio WER passes: 9 local tests (Whisper small, Parakeet, Qwen, with and without vocabulary hints) and 2 hosted tests (Fish, ElevenLabs), all under their thresholds. Not done: a larger clip set; the thresholds (10 % and 3 %) have not been tightened; large-v3 and turbo are cached but untested | Agent: add clips, then measure before tightening |
| 5 | API and chat audits | Partly done. Route-to-docs drift: 0 served-but-undocumented `/api` and `/v1` routes after adding `PUT /api/ai/provider` to the endpoint list and API reference; a regression test now fails on drift. Privacy wording corrected where hosted speech made it false (app footer, README, backend README, PRODUCT.md, SKILL.md, API reference). Not done: a chat-level audit of the AI modes and translation output quality | Agent: chat audit of AI modes |
| 6 | Continuous-refine-loop journal (budget13) | Recorded through Revalidate (acceptance fail, 3 open findings); iteration 2 would start the broader audit | Agent, once item 3 is defined |
| 7 | Hosted timestamps | The gateway returns text only, so rows are one per 100-second piece | Open until the gateway adds segments, which the contract does not promise |

## Verification gates (last run)

Run every command from the repository root unless noted. Run the backend suite alone, not in a background chain.

- Backend: `backend/.venv/bin/python -m pytest -q` (933 passed, 20 skipped)
- Lint: `PYTHONPATH=/tmp/pyflakes-lib python3 -m pyflakes backend/*.py backend/tests/*.py scripts/*.py $(git ls-files 'evaluation/*.py')` (34 findings left: all pytest fixture re-exports, a deliberate idiom; `# noqa` does not silence pyflakes)
- Frontend typecheck: `cd frontend && ./node_modules/.bin/tsc --noEmit -p .` and `./node_modules/.bin/tsc -p tsconfig.tests.json --noEmit`
- Frontend build: `cd frontend && ./node_modules/.bin/tsc -b && ./node_modules/.bin/vite build`
- Browser: `cd frontend && ./node_modules/.bin/playwright test -c playwright.config.ts --workers=4` (run alone; a dropped dev server on 4173 gives `ERR_CONNECTION_REFUSED`)
- Evaluation: `backend/.venv/bin/python -m unittest discover -s evaluation/tests` (21 OK)
- Opt-in real-audio WER: `STT_STUDIO_REAL_WHISPER=1 backend/.venv/bin/python -m pytest -q backend/tests/test_real_wer.py` (add `STT_STUDIO_REAL_HOSTED=1` for the hosted pair, which uses the FreeRouter key)
- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`, section "Audio speech and transcription"
