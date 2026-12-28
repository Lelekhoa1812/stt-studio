# ADR 0023: Reconnect to a translation that is still running

Status: Accepted (2026-12-28)

## Context
ADR 0022 lists in-flight work on `GET /api/jobs/{id}`, including `translation:<code>`.
Opening a transcript restored a running AI mode, but the Translate panel still looked idle
until the person asked again.

## Decision
- Opening a transcript whose `ai_running` names `translation:<code>` shows that language as
  pending and polls until the saved translation arrives or the translation stops.
- Reload is not treated as cancel.
- Cancel still posts `/translation/cancel` for a reconnected translation.

## Consequences
- A translation that finishes after a reload still appears on the reopened transcript.
- The Translate panel opens itself while that translation is pending.
- `GET /api/jobs` still omits `ai_running`.
