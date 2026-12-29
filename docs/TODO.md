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
| Dead imports removed from `backend/app.py` (70 → 23 lint warnings; the 23 left are names tests import from `app`) | `pyflakes backend/app.py`, full backend suite |

## Open

| # | Item | Why it is open | Owner / next step |
| --- | --- | --- | --- |
| 1 | Rotate the sign-in password and revoke the FreeRouter key printed in chat on 2026-12-29 | Both were shown in plain text in the conversation | User: rotate in the FreeRouter dashboard, then set the new key in `.env` |
| 2 | Hosted-job test flake: failed once in about 20 runs, not reproduced since | Unknown cause; the wait was raised from 5 s to 30 s as a mitigation, not a root-cause fix | Agent: rerun the loop and capture the assertion if it returns |
| 3 | 23 lint warnings in `backend/app.py` | Tests import these names from `app`; removing them needs the tests to import from the source modules | Agent: move the test imports, then delete the re-exports |
| 4 | Forecasting purpose and architecture | The objective asks for an architecture that "supports forecasting purposes flexibly", but the app has no forecasting feature and the term is undefined | User: define what forecasting means here (e.g. speech-based forecasting of a transcript, or a different use) |
| 5 | STT pipeline accuracy audit | Not started in this pass; the existing evaluation suite passes but has not been checked against new defects | Agent after item 4 is defined, or now with the evaluation suite as the scope |
| 6 | API and chat audits | Not started in this pass | Agent |
| 7 | Continuous-refine-loop journal (budget13) | The loop state was not updated after the FreeRouter key existed | Agent |
| 8 | Hosted timestamps | The gateway returns text only, so rows are one per 100-second piece | Open until the gateway adds segments, which the contract does not promise |

## Verification gates (last run)

- Backend: `backend/.venv/bin/python -m pytest -q`
- Frontend: `frontend/node_modules/.bin/tsc --noEmit -p frontend` and `frontend/node_modules/.bin/playwright test -c frontend/playwright.config.ts --workers=4`
- Evaluation: `backend/.venv/bin/python -m unittest discover -s evaluation/tests`
- Gateway contract: `free-router/docs/API_CONTRACTS.md`, section "Audio speech and transcription"
