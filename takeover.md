# Takeover: STT-Studio open work

_Written: 2026-12-30. Read `handoff.md` first. Only open work is listed; finished items are in the ADRs and in git history._

The goal is **active and not complete**.

## 0. Before you start

1. `git status` and `git log -3`: expect a clean `main` equal to `origin/main`.
2. Gate commands are in `docs/TODO.md`, run from the repo root. Expected figures are in `handoff.md` section 2.
3. Rules: failing test first; one ADR per decision (next number **0081**); journal each loop stage; no attribution trailers; never force-push; ask before restarting an engine or changing what the live app serves.

## 1. Agent can do now (in this order)

### N1. Docs still say one job at a time (wrong since ADR 0077)
- `skills/stt-studio/SKILL.md` lines 422 and 430.
- `skills/stt-studio/API_REFERENCE.md` lines 272 to 274, 477 and 791.
- `README.md` line 198 ("one active transcription at a time": say jobs run one at a time and others queue).
- `PRODUCT.md` line 47 ("single-job limit").
- `scripts/stt_cli.py` line 592 comment.
- Truth: up to `WHISPER_MAX_ACTIVE_JOBS` (default 10) queued or running; 429 only above that, when a batch does not fit, or during a live caption.
- Done: `rg -n "max_active_jobs: 1|second (job|submission)" README.md skills` shows nothing stale, and the route-to-docs test passes.

### N2. Queue order claim is inaccurate
- ADR 0077 and `backend/README.md` say jobs run in submission order. From the code, a job whose model is not downloaded waits on `api.state.downloader` and joins the run queue only after the download (`backend/app.py`, `start_job`, `queue_when_downloaded`). Later jobs with a model on disk overtake it. This was read, not tested.
- Start: a test with one download-bound job and one ready job. Then fix the wording, or the order if the user wants strict order.
- Done: test records the real order; ADR 0077 and README match it.

### N3. Restart now loses the whole queue
- `JobStore.mark_interrupted` (`backend/job_store.py`) fails every queued **and** running job on restart. With a cap of 10 this can lose nine waiting jobs. ADR 0077 does not say so.
- Unverified: what happens to the queued uploads on disk after a restart.
- Start: a test that restarts with queued jobs. Ask the user whether queued jobs should resume. Record in an ADR.

### N4. Live app is older than the code (needs the user's go-ahead)
- `frontend/dist` (2026-12-29 22:13) lacks the batched warning. Engines on 8765 and 8766 started 2026-12-29 and lack the queue and ElevenLabs language.
- Start: confirm no job is running, then `cd frontend && npm run build`, `launchctl kickstart -k gui/$UID/com.sttstudio.server`, restart 8766 by hand.
- Done: the served page shows the warning; a second submission to 8765 returns 202. Check `~/Library/Logs/stt-studio/server.log` for the FFmpeg and package-lock lines.

### N5. Queue behaviour not checked end to end
- Unverified: CLI `--timeout` while a job waits in the queue (does queued time count against it, then cancel?); watch folder against a queue of 10; web batch upload while another job runs.
- Start: one test each. Done: behaviour recorded, defects fixed.

### N6. `docs/TODO.md` Open table is stale
- "Last reviewed: 2026-12-29". Item 2 (flake) passed 50 runs. Item 4 predates ADR 0072 to 0076. Item 5 says the chat audit is not done (ADR 0070 did it). Item 6 cites budget13. Item 11 describes engines before today.
- The evaluation gate line says "21 OK"; it is 78.

### N7. Measurements never taken
- Speed and memory per local model (noted as remaining in ADR 0071's work).
- The default NIM model against the one it replaced (ADR 0070 has checks, no benchmark).
- Fillers-ignored column in the committed synthetic reports (`docs/reports/`): not regenerated. `--from-json` re-renders from the raw files.
- Conditioning off with `--real` has no harness flag; the runs used `.local/speech-set/private/diag_decode.py`. Add the flag so the ADR 0076 figures can be reproduced.
- ADR 0076 gives small sequential errors as 472 in one table; the harness gives 471.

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
