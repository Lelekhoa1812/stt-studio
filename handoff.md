# Handoff: STT-Studio audit and refinement, session of 2026-12-29 to 2026-12-30

_Written: 2026-12-30. Focus for next session: general continuation (agent-doable gaps first, then items that need the user)._

**Start here:** the goal ("continuously audit and refine STT-Studio to excellent quality, zero measurable gaps") is **active and not complete**. Code gates were green on the last code commit, but the running app is older than the code and some docs are wrong after the last changes. Read `takeover.md` and start with N1 to N3.

## 1. Goal & Scope

- Objective: audit and refine STT-Studio (local macOS speech-to-text: FastAPI in `backend/`, React/Vite in `frontend/`). Record decisions as ADRs (`docs/adr/`), progress in `docs/TODO.md` and the loop journals (`.goal-loop/`).
- Out of scope: forecasting (the goal text still mentions it; the user dropped it on 2026-12-29).
- User constraints:
  - Confirm each FreeRouter key and model with the user before adding a new integration.
  - Commit and push to `origin/main` once verified. No attribution trailers. Never force-push.
  - Never enable fast mode. Never print credential values.
  - Real-audio checks use recordings from the local Quotient app only. Their text is private: keep outputs in `.local/`, never commit them.
  - Do not mark the goal complete without requirement-by-requirement evidence.

## 2. Current State & Changes Made

**Git:** `main`, equal to `origin/main`. Last code commit `1873f0e`; `606603c` after it is docs only. The commit that adds this file is on top.

**Done, each pushed** (details in the ADR named):

| Area | Result | Source |
|---|---|---|
| FreeRouter (opt-in) | AI provider and hosted speech (Fish, ElevenLabs) | ADR 0061 to 0065 |
| Security | Local API token; pinned diarizer models; FFmpeg floor; package lock; voice-fingerprint disclosure | ADR 0066 to 0069 |
| AI modes | Chat-level audit on synthetic transcripts; dead default model replaced | ADR 0070 |
| Accuracy, synthetic | Ten-clip speech set, vocabulary hint, long recordings | ADR 0071 to 0075 |
| Accuracy, real 20-minute recording | Sequential beats batched; warning on the batched option; fillers-ignored score | ADR 0076 |
| Job queue | Submissions queue instead of 429; cap default 10 | ADR 0077, `927035f` |
| Speaker labels on MLX | Refusal kept | ADR 0078 |
| Hosted language | ElevenLabs has a choice; Fish does not | ADR 0079, `1873f0e` |
| Hosted cost line | Not added | ADR 0080 |
| Tests and lint | Cancel-during-download test; shared fixtures as pytest plugins; pyflakes 0 | `1d4d8d3`, `ca41124` |

**Gates:**

| Gate | Result | Run on |
|---|---|---|
| Backend `pytest -q backend/tests` | 964 passed, 24 skipped (opt-in real-audio tests) | `1873f0e` |
| Playwright, `--workers=4` | 308 passed | `1873f0e` |
| Evaluation unit tests | 78 OK | `606603c` |
| pyflakes (command in `docs/TODO.md`) | 0 findings | `606603c` |
| `tsc` app and test configs; `vite build` (temp out dir) | pass | `606603c` |

**Services on this Mac (checked 2026-12-30, about 21:30):**

- `127.0.0.1:8765`: login service on the real `data/`. Process started 2026-12-29 22:56, so it runs **older backend code** (no queue, no ElevenLabs language).
- `127.0.0.1:8766`: verification engine, started 2026-12-29 22:59, also older. Token file `/tmp/stt-studio-verify/api-token` (not checked).
- `127.0.0.1:3301`: FreeRouter gateway (Node), from `/Users/liamle/Downloads/projects/free-router`.
- `frontend/dist` was built 2026-12-29 22:13. It **lacks the batched warning** the user chose. It was not rebuilt, because 8765 serves it.

## 3. Key Decisions & Rationale

All were chosen by the user unless marked.

- Keep sequential decoding as default; warn on batched, which lost 390 to 490 words on real speech (ADR 0076).
- Clean output: um and uh omissions are not errors (ADR 0076).
- Keep previous-text conditioning on until a second labelled recording confirms the gain from turning it off (ADR 0076).
- Queue submissions (ADR 0077). Keep MLX speaker refusal (0078). Language choice for ElevenLabs only (0079). No cost line (0080).
- Keep 100-second hosted pieces; MCP may read any readable path (accepted risk); token pasted once; community-1 migration deferred (ADR 0067).
- Lint fixed by registering fixture modules as plugins, fixture bodies unchanged.

## 4. Failed Attempts & Gotchas

- **Correction to earlier chat reports:** they said everything not needing the user was done. That is not so. See `takeover.md` N1 to N9.
- Batched deletions: batch size 1 and default VAD give identical output. `without_timestamps` explains only part. Do not retest these.
- Conditioning off looked worse for turbo until fillers were excluded. Judge accuracy with `score_model(..., ignore_fillers=True)`.
- A timing-based coverage re-decode cannot see the drop: the lost words sit inside a normally timed segment.
- `5f17fda` is an empty commit (files not staged before `write-tree`). `3034dca` holds the change. Leave it.
- Committing with `commit-tree`: run `git add` first, then check `git show --stat HEAD`.
- Run `evaluation.speech_set` as a module (`python -m evaluation.speech_set`), not by path.
- Run pytest from the repo root. A shell `&` wrapper killed long jobs; use the tool's background mode.
- Eight older pushed commits carry `Co-authored-by` trailers. Do not rewrite them.
- One hosted-job test failure from 2026-12-29 was never explained; 50 later runs passed.
- Unverified: whether the user rotated the FreeRouter password and key printed in chat on 2026-12-29. `.env` has `FREEROUTER_API_KEY`; its age is unknown.

## 5. Next Steps

1. `takeover.md` N1: fix the docs that still describe one job at a time.
2. N2 and N3: true up the queue's order and restart claims.
3. N4: ask the user, then rebuild `frontend/dist` and restart the engines.
4. Then the other N items, then ask about the items that need the user.

Definition of done: every item in `takeover.md` is done with evidence or dropped by the user, gates pass on the final commit, and the user confirms.

## 6. Relevant Files & Skills

- Inspect first: `takeover.md`, `docs/TODO.md`, `docs/adr/0076-*.md`, `docs/adr/0077-*.md`, `backend/app.py` (`start_job`, `queue_when_downloaded`).
- Accuracy harness: `evaluation/speech_set.py`, `evaluation/wer.py`. Private outputs and diagnostic scripts: `.local/speech-set/private/`.
- Journals: `.goal-loop/quality-2026-12-30-budget14.jsonl` (budget spent) and `-budget15.jsonl` (stopped for a user decision). A new loop needs a new journal.
- Older close-out: `handoff-2026-12-24.md`. Earlier versions of this file are in git history.
- Skills to load: `continuous-refine-loop`, `test-driven-development`, `decision-records`, `verification-before-completion`.
