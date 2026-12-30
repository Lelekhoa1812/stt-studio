# Takeover: STT-Studio open work

_Written: 2026-12-30. Read `handoff.md` first. Only open work is listed; finished items are in the ADRs and in git history._

The goal is **active and not complete**.

## 0. Before you start

1. `git status` and `git log -3`: expect a clean `main` equal to `origin/main`.
2. Gate commands are in `docs/TODO.md`, run from the repo root. Expected figures are in `handoff.md` section 2.
3. Rules: failing test first; one ADR per decision (next number **0081**); journal each loop stage; no attribution trailers; never force-push; ask before restarting an engine or changing what the live app serves.

## 1. Agent can do now (in this order)

### N4. Live app is older than the code (needs the user's go-ahead)
- `frontend/dist` (2026-12-29 22:13) lacks the batched warning. Engines on 8765 and 8766 started 2026-12-29 and lack the queue and ElevenLabs language.
- Start: confirm no job is running, then `cd frontend && npm run build`, `launchctl kickstart -k gui/$UID/com.sttstudio.server`, restart 8766 by hand.
- Done: the served page shows the warning; a second submission to 8765 returns 202. Check `~/Library/Logs/stt-studio/server.log` for the FFmpeg and package-lock lines.

### N5. Queue behaviour not checked end to end
- Unverified: web batch upload while another job runs. (The watch folder's queued-timeout case is fixed and tested; ADR 0077 addendum.)
- Start: one test each. Done: behaviour recorded, defects fixed.

### N7. Measurements never taken
- Speed and memory per local model (noted as remaining in ADR 0071's work).
- The default NIM model against the one it replaced (ADR 0070 has checks, no benchmark).
- Fillers-ignored column in the committed synthetic reports (`docs/reports/`): not regenerated. `--from-json` re-renders from the raw files.

### N8. Accuracy: batched cause and sequential content loss
- Real recording, fillers ignored: small 11.5% sequential, 17.2% batched; turbo 8.3%, 14.1%.
- Sequential content loss about 5.0% (small), 1.4% (turbo). Largest case: about 35 words near 688 to 705 s for small; the same 20-second window decoded alone returns them.
- Untested ideas (not established as fixes): windowed decode with overlap; temperature or log-probability thresholds. Do not change a default on one recording.

### N9. Gaps in the goal's own requirements
- No fresh architecture audit is on record for this session; the API audit is a route-to-docs drift test; best-practice research is not recorded in an ADR.
- Dependency lock leaves dev tools and `httpx` unpinned (ADR 0068).
- Token panel has no Settings page; `docs/TODO.md` item 12.

## 2. Needs the user

| ID | Item | What is needed | Done when |
|---|---|---|---|
| S0 | Rotate the FreeRouter sign-in password and API key printed in chat on 2026-12-29 | User rotates, sets `FREEROUTER_API_KEY` in `.env` | User confirms; old key returns 401. Never print either value |
| Q5 | Hosted models measured on one sentence only | S0 first, then add clips to the `STT_STUDIO_REAL_HOSTED=1` test | Numbers recorded, including ElevenLabs with and without a language |
| F1 | Live meeting join | A real Meet, Teams or Zoom call with consent | Manual check in `docs/TODO.md` |
| F2 | Speaker recognition on real voices | Two or three real speakers. Synthetic pairs sometimes merge | Threshold and limits in an ADR |
| F3 | Overlapping speech | F2's recordings (`backend/diarization.py`) | Number recorded |
| F5 | Safari, Firefox, physical microphone, official `openai` client on `/v1`, client disconnect on `/v1` | Hardware and browsers; the last two may be testable by an agent | Each marked tested or dropped |
| Q3 | Conditioning default | A second recording with a human-checked reference | Decision in ADR 0076 |
| Q2 | Realistic hint gain | A hint list written without seeing the answers | Number recorded |
| New FreeRouter models | Any further integration | Confirm key and model first | ADR |
| Resume after restart | Should queued jobs resume instead of failing? Today they fail, by tested design (ADR 0077) | Decision recorded |
| Refine loop | Budget spent or stopped | Approve a new journal | Journal opened |

## 3. Waiting on others

- **H1.** Hosted timestamps are one row per 100-second piece until the gateway returns segments.
- **D4 / S3.** Pyannote community-1 migration, deferred by the user. Needs Hugging Face gating and voice-threshold recalibration.

## 4. Decisions already made (do not ask again)

- 100-second hosted pieces; MCP reads any readable path; token pasted once; community-1 deferred (ADR 0067).
- No new resource limits. Sequential default, batched warning, clean output, conditioning on (ADR 0076).
- Queue with cap 10 (0077); MLX speaker refusal (0078); ElevenLabs language only (0079); no hosted cost line (0080).
- Forecasting dropped.

## 5. Where things live

- Gateway contract: `/Users/liamle/Downloads/projects/free-router/docs/API_CONTRACTS.md`.
- Real recording and references: `/Users/liamle/Downloads/Axion/quotient` (`derivatives/sbc-checkpoint.mp4`, `response/aws/transcript.json`, `response/local/transcript.json`). Both references are machine transcripts. The Kollab files have none.
