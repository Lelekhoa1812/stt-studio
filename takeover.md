# Takeover: STT-Studio open work

_Written: 2026-12-31 (00:25). Read `handoff.md` first. The user asked for a full takeover because the previous agent's Cursor quota ended. You own the mission and its open work. Only open work is listed; finished items are in the ADRs and in git history._

The mission is **not complete**. The previous agent is closing its session at the user's request. If your session starts with an active goal, keep it until every requirement has evidence. Mark it complete only when every requirement in the goal text has evidence and every item below is done or dropped by the user.

## 0. Before you start

1. `git status` and `git log -3`: expect a clean `main` equal to `origin/main`. After each push check CI with `gh run list -L 3` and `gh run watch`.
2. Gate commands are in `docs/TODO.md`, run from the repo root. Expected figures are in `handoff.md` section 2.
3. Rules: failing test first; one ADR per decision (next number **0083**); journal each loop stage; no attribution trailers; never force-push; ask before restarting an engine or changing what the live app serves.

## 1. Agent can do now (in this order)

### First: restart the engines (ask the user first)
Changes after 22:38 on 2026-12-30 are not live (list in `handoff.md` section 2).
1. Check no job is active on both: `python3 scripts/stt_cli.py status` (`STT_STUDIO_URL`, `WHISPER_DATA_DIR` select the engine).
2. 8765: `launchctl kickstart -k gui/$(id -u)/com.sttstudio.server`.
3. 8766: kill its pid and relaunch detached (Python `Popen(start_new_session=True)`) with `WHISPER_DATA_DIR=/tmp/stt-studio-verify WHISPER_UI_DIR=frontend/dist`, `--timeout-graceful-shutdown 5`, log `/tmp/verify-8766.log`.

### N7. Measurements never taken
- Machine load was 97 on 15 cores at 00:19 on 2026-12-31, from other processes. Wait for an idle machine before running the harness.
- Speed and memory per local model: run `backend/.venv/bin/python -m evaluation.speed_memory` when the Mac is idle (it refuses when busy). Not measured on 2026-12-30: load average was 32 on 15 cores from other projects.
- The default NIM model against the one it replaced (ADR 0070 has checks, no benchmark).

### N8. Accuracy: batched cause and sequential content loss
- Real recording, fillers ignored: small 11.5% sequential, 17.2% batched; turbo 8.3%, 14.1%.
- Sequential content loss about 5.0% (small), 1.4% (turbo). Largest case: about 35 words near 688 to 705 s for small; the same 20-second window decoded alone returns them.
- Untested ideas (not established as fixes): windowed decode with overlap; temperature or log-probability thresholds. Prompt reset was tested and changes nothing (ADR 0082). Do not change a default on one recording.

### N9. Gaps in the goal's own requirements
- The API audit is a route-to-docs drift test. (Architecture audit done 2026-12-30, ADR 0077 addenda; decoding research in ADR 0082.)
- Dependency lock leaves dev tools unpinned (ADR 0068, a deliberate choice; decide whether to pin dev tools). `httpx` is now 0.29.0 in the dev venv, which matches `requirements-dev.txt` (done 2026-12-31; `httpx` is not in the runtime lock).
- Token panel has no Settings page; `docs/TODO.md` item 12.

## 2. Needs the user

| ID | Item | What is needed | Done when |
|---|---|---|---|
| Q5 | Hosted models measured on one sentence only | Add synthetic clips to the `STT_STUDIO_REAL_HOSTED=1` test (the user approved running them with the current key, 2026-12-31) | Numbers recorded, including ElevenLabs with and without a language |
| Q3 | Conditioning default | A second recording with a human-checked reference (the user said on 2026-12-31 they can provide one) | Decision in ADR 0076 |
| Q2 | Realistic hint gain | A hint list written without seeing the answers | Number recorded |
| New FreeRouter models | Any further integration | Confirm key and model first | ADR |
| Resume after restart | Should queued jobs resume instead of failing? Today they fail, by tested design (ADR 0077) | Decision recorded |
| Refine loop | Budget spent or stopped | Approve a new journal | Journal opened |

- **Goal.** The user asked on 2026-12-31 to hand the mission to the next agent and close the previous session. The product work is still open. If a goal notice appears in your session, treat it as yours.

**Deferred by the user (2026-12-31):** F1 live meeting join, F2 speaker recognition on real voices, F3 overlapping speech, F5 physical microphone, Safari and Firefox. The parts of F5 an agent can test (official `openai` client on `/v1`, disconnect during a running `/v1` request) stay open.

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
