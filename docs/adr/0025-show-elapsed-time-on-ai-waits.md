# ADR 0025: Show elapsed time on AI waits

Status: Accepted (2026-12-28)

## Context
A pending summary or translation said only that the wait can take a few minutes.
The person could not tell whether the request was still moving.

## Decision
- Pending AI and translation status lines keep the existing wait sentence and add
  whole seconds elapsed since the wait started.
- Cost is left unshown. The NVIDIA NIM replies used here do not include a charge.

## Consequences
- A long wait shows a rising second count.
- Cancel and reconnect keep working; the count resets when the wait ends.
