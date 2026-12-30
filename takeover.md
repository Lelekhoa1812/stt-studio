# Takeover: STT-Studio open work

_Written: 2026-12-31. Replaces the earlier takeover of the same day. Finished work is in the ADRs and git history._

## 0. Before you start

1. `git status` and `git log -3`: expect a clean `main` equal to `origin/main`. After each push check CI with `gh run list -L 3`.
2. Gate commands are in `docs/TODO.md`, run from the repo root.
3. Failing test first; one ADR per decision (next number **0090**); journal in `.goal-loop/`; no attribution trailers; never force-push.
4. The user approved restarting 8765 and 8766 after fixes whenever no job is active.

## 1. Open, agent can do

| ID | Item | State |
|---|---|---|
| N7 | Speed and memory per local model | `evaluation/speed_memory.py` refuses above load 5 on this 15-core Mac. Run it when idle |
| N8 | Cause of sequential content loss (small about 5%, turbo 1.4%) and batched deletions | Prompt reset (ADR 0082) and the silent window skip (ADR 0088) are ruled out. Untested leads: the voice detector removing speech before decoding, and batched text after the last timestamp pair being dropped (faster-whisper) |
| Low | Audit leftovers, not fixed | Worker shutdown race leaves a job queued with a 500; `SerialWorker` ignores `BaseException`; `/api/restore` and import can use a lot of memory (no new limits, user decision); transcript search holds the jobs lock; `/api/live` does not stop on disconnect; `AbortSignal.timeout` needs Safari 16.4 or Firefox 100; model delete has a 30 s client deadline; AI cancel flag is shared across modes; batch poll can briefly undo a cancel; `/v1` warnings omit the fixed-cut note |

## 2. Waiting on the user

| ID | Item | What is needed | Done when |
|---|---|---|---|
| Q3 | Conditioning default | The user corrects `.local/reference-draft/minutes-22-27-corrected.txt` against `minutes-22-27.wav` (private, minutes 22 to 27 of the Quotient recording). The draft came from large-v3-turbo, so it favours that model | Conditioning on and off scored on it; decision in ADR 0076 |
| Q2 | Realistic hint gain | A hint list written without seeing the answers | Number recorded |
| New FreeRouter models | Any further integration | Confirm key and model first | ADR |

**Deferred by the user (2026-12-31):** F1 live meeting join, F2 speaker recognition on real voices, F3 overlapping speech, F5 physical microphone, Safari and Firefox.

## 3. Waiting on others

- **H1.** Hosted timestamps are one row per 100-second piece until the gateway returns segments.
- **D4 / S3.** Pyannote community-1 migration, deferred by the user.

## 4. Decisions already made (do not ask again)

- 100-second hosted pieces; MCP reads any readable path; token pasted once; community-1 deferred (ADR 0067).
- No new resource limits. Sequential default, batched warning, clean output, conditioning on (ADR 0076).
- Queue with cap 10 (0077); waiting jobs with kept audio resume after a restart (0086); a recording that cannot be kept stays on disk (0087).
- MLX speaker refusal (0078); ElevenLabs language only (0079); no hosted cost line (0080).
- Arrow keys scroll, Alt with them moves lines. Dev tools pinned. No separate Settings page.
- Forecasting dropped.

## 5. Where things live

- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`.
- Real recording and references: `/Users/liamle/Downloads/Axion/quotient` (`derivatives/sbc-checkpoint.mp4`, `response/aws/transcript.json`, `response/local/transcript.json`). Both references are machine transcripts and cover about the first 20 of 55 minutes. The Kollab files have none.
- Research notes from 2026-12-31: `.local/research_notes/Whisper long audio content loss/`.
