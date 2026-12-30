# Handoff: STT-Studio audit and refinement, session of 2026-12-29 to 2026-12-31

_Written: 2026-12-31. Focus for next session: full takeover. Remaining agent work first (`takeover.md` section 1), then items that need the user._

**Superseded on 2026-12-31:** the engines were restarted on the current code, the audit findings were fixed and several items closed. Read `takeover.md` for what is open. The text below describes the state before that session.

**Start here:** you own the STT-Studio quality mission. It is **not complete**. The previous agent is closing its own session because the user's Cursor quota ended (2026-12-31, 00:25). The engines were last restarted 2026-12-30 at 22:38, so later changes are **not live**. Read `takeover.md` section 0, then section 1. Do not mark the mission complete without requirement-by-requirement evidence.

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

**Git:** `main`, equal to `origin/main`. Last code commit `86b03ce`; later commits are docs only.

**Done, each pushed** (details in the ADR named):

| Area | Result | Source |
|---|---|---|
| FreeRouter (opt-in) | AI provider and hosted speech (Fish, ElevenLabs) | ADR 0061 to 0065 |
| Security | Local API token; pinned diarizer models; FFmpeg floor; package lock; voice-fingerprint disclosure | ADR 0066 to 0069 |
| AI modes | Chat-level audit on synthetic transcripts; dead default model replaced | ADR 0070 |
| Accuracy, synthetic | Ten-clip speech set, vocabulary hint, long recordings | ADR 0071 to 0075 |
| Accuracy, real 20-minute recording | Sequential beats batched; warning on the batched option; fillers-ignored score | ADR 0076 |
| Job queue | Submissions queue instead of 429; cap default 10. A later audit reproduced six defects, all fixed; long polls no longer occupy worker threads | ADR 0077 and addenda, `78c5a2e`, `ee49f82` |
| Hosted cuts | Pieces end in a quiet stretch so a word is not split | ADR 0081, `4b7b1a8` |
| Damaged recordings | Word and Markdown exports say so | `86b03ce` |
| Research | Long-form decoding sources; prompt reset changes nothing (small 11.5%, turbo 8.3%) | ADR 0082 |
| Speed and memory | Harness written, never completed a run (machine busy) | `441600c` |
| Speaker labels on MLX | Refusal kept | ADR 0078 |
| Hosted language | ElevenLabs has a choice; Fish does not | ADR 0079, `1873f0e` |
| Hosted cost line | Not added | ADR 0080 |
| Tests and lint | Cancel-during-download test; shared fixtures as pytest plugins; pyflakes 0 | `1d4d8d3`, `ca41124` |

**Gates:**

| Gate | Result | Run on |
|---|---|---|
| Backend `pytest -q backend/tests` | 979 passed, 24 skipped (opt-in real-audio tests) | 2026-12-31 00:25, after the `httpx` 0.29.0 upgrade |
| Evaluation unit tests | 87 OK | 2026-12-30 |
| GitHub CI (Linux backend tests, frontend build, typecheck, Playwright) | success | `c67054e`; check the newest run with `gh run list -L 3` |
| pyflakes (command in `docs/TODO.md`, plus `evaluation/*.py`) | 0 findings | `28101b9` |
| Playwright locally, `--workers=4` | 308 passed; no `frontend/src` change since | `1873f0e` |

**Services on this Mac:**

- `127.0.0.1:8765`: login service `com.sttstudio.server` on the real `data/`. Started 2026-12-30 22:38.
- `127.0.0.1:8766`: verification engine, `WHISPER_DATA_DIR=/tmp/stt-studio-verify`, log `/tmp/verify-8766.log`. Started 22:38.
- `127.0.0.1:3301`: FreeRouter gateway (Node), from `/Users/liamle/Downloads/projects/free-router`. Listening; not restarted.
- Dev venv `backend/.venv`: `httpx` upgraded from 0.28.1 to 0.29.0 on 2026-12-31 to match `backend/requirements-dev.txt` (`pip check` clean; lock and ffmpeg tests 20 passed). The venv is not committed.
- Machine load was 83 on 15 cores at 00:25 on 2026-12-31 (97 at 00:19). The speed harness refuses at this load.
- Not live on 8765 or 8766: ADR 0081 cuts, long-poll, CLI full-queue wait, kept-recording lock fix, export damage notes. `frontend/dist` is current.
- `/api/health` now needs the API token; check jobs with `python3 scripts/stt_cli.py status`.

## 3. Key Decisions & Rationale

All were chosen by the user unless marked.

- Keep sequential decoding as default; warn on batched, which lost 390 to 490 words on real speech (ADR 0076).
- Clean output: um and uh omissions are not errors (ADR 0076).
- Keep previous-text conditioning on until a second labelled recording confirms the gain from turning it off (ADR 0076).
- Queue submissions (ADR 0077). Keep MLX speaker refusal (0078). Language choice for ElevenLabs only (0079). No cost line (0080).
- Keep 100-second hosted pieces; MCP may read any readable path (accepted risk); token pasted once; community-1 migration deferred (ADR 0067).
- Lint fixed by registering fixture modules as plugins, fixture bodies unchanged.

## 4. Failed Attempts & Gotchas

- **Correction to earlier chat reports:** they said everything not needing the user was done, and reported gates from local runs while GitHub CI was failing. Check CI after every push.
- New `/v1` tests must not depend on downloaded models; reproduce CI with `WHISPER_MODEL_CACHE=/tmp/empty-models`.
- Cutting hosted audio at voice-detector pauses failed on fluent synthetic speech; the quietest-window cut replaced it (ADR 0081).
- A speed run under load gave implausible times; the harness now refuses above load cores/3.
- Prompt reset 0 does not change accuracy (ADR 0082). Do not retest.
- Batched deletions: batch size 1 and default VAD give identical output. `without_timestamps` explains only part. Do not retest these.
- Conditioning off looked worse for turbo until fillers were excluded. Judge accuracy with `score_model(..., ignore_fillers=True)`.
- A timing-based coverage re-decode cannot see the drop: the lost words sit inside a normally timed segment.
- `5f17fda` is an empty commit (files not staged before `write-tree`). `3034dca` holds the change. Leave it.
- Committing with `commit-tree`: run `git add` first, then check `git show --stat HEAD`.
- Run `evaluation.speech_set` as a module (`python -m evaluation.speech_set`), not by path.
- Run pytest from the repo root. A shell `&` wrapper killed long jobs; use the tool's background mode.
- Eight older pushed commits carry `Co-authored-by` trailers. Do not rewrite them.
- One hosted-job test failure from 2026-12-29 was never explained; 50 later runs passed.

## 5. Next Steps

1. `takeover.md` section 1: restart engines (only with the user's go-ahead), then N7 to N9.
2. Then ask about the items in `takeover.md` section 2.

Definition of done: every item in `takeover.md` is done with evidence or dropped by the user, gates pass on the final commit, and the user confirms.

## 6. Relevant Files & Skills

- Inspect first: `takeover.md`, `docs/TODO.md`, `docs/adr/0076-*.md`, `docs/adr/0077-*.md`, `docs/adr/0082-*.md`, `backend/app.py` (`start_job`).
- Accuracy harness: `evaluation/speech_set.py`, `evaluation/wer.py`. Private outputs and diagnostic scripts: `.local/speech-set/private/`.
- Journals: `.goal-loop/quality-2026-12-30-budget14.jsonl` (budget spent) and `-budget15.jsonl` (stopped for a user decision). A new loop needs a new journal.
- Older close-out: `handoff-2026-12-24.md`. Earlier versions of this file are in git history.
- Skills to load: `continuous-refine-loop`, `test-driven-development`, `decision-records`, `verification-before-completion`.
