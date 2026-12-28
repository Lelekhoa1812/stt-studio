# ADR 0022: Reconnect to an AI mode that is still running

Status: Accepted (2026-12-28)

## Context
A page reload aborts the browser fetch for an AI mode, but the engine keeps the NIM call
running and saves the result when it finishes. `GET /api/jobs/{id}` returned `ai_results`
and hid which modes were still in flight, so a reopened transcript looked idle.

## Decision
- `GET /api/jobs/{id}` lists `ai_running`: the modes still in flight for that job.
- Opening a transcript whose `ai_running` names an AI mode shows that mode as pending and
  polls until the saved result arrives or the mode stops.
- Reload is not treated as cancel.

## Consequences
- A summary that finishes after a reload still appears on the reopened transcript.
- Cancel still stops a reconnected mode.
- `GET /api/jobs` still omits `ai_results` and `ai_running`.
