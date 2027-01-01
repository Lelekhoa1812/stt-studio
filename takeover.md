# Takeover: STT-Studio open work

_Written: 2026-12-31. Replaces the earlier takeover of the same day. Finished work is in the ADRs and git history._

## 0. Before you start

1. `git status` and `git log -3`: expect a clean `main` equal to `origin/main`. CI is paused (1 January 2027, to save Actions credit): the `CI` workflow is disabled, so a push runs no checks. Run the gates locally, including `ruff check backend scripts evaluation` (ruff 0.17.6). Re-enable it only when asked: `gh workflow enable ci.yml`.
2. Gate commands are in `docs/TODO.md`, run from the repo root.
3. Failing test first; one ADR per decision (next number **0091**); journal in `.goal-loop/`; no attribution trailers; never force-push.
4. The user approved restarting 8765 and 8766 after fixes whenever no job is active.

## 1. Open, agent can do

| ID | Item | State |
|---|---|---|
| N8 | Cause of batched deletions, and the last of the sequential content loss | Ruled out: prompt reset (ADR 0082), silent window skip (ADR 0088), voice detector and discarded window tails (ADR 0090). Batched timestamps explain about half the batched gap, but the app needs them |
| Low | Audit leftovers, left as they are | `/api/restore` and import can use a lot of memory and transcript search holds the jobs lock (no new limits, user decision); `/api/live` does not stop on disconnect (clips are at most 60 s) |
| Unproven | From the 2026-12-31 audit, read in code and not reproduced | After unlocking in place (unsaved work), panels that fetched while locked may stay empty until reload. `/v1/models/{id}` answers 404 with type `not_found_error`, which may differ from OpenAI. An idle engine accepts a batch above the job cap, which ADR 0077 intends |

## 2. Waiting on the user

| ID | Item | What is needed | Done when |
|---|---|---|---|
| New FreeRouter models | Any further integration | Confirm key and model first | ADR |

Closed on 2026-12-31: speed and memory (`docs/reports/speed-memory-2026-12-31.md`), hint gain with a blind list (ADR 0073 addendum), conditioning stays on (ADR 0090; the user will not correct a transcript by hand).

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
