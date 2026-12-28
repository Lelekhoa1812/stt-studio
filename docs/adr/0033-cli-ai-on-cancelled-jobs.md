# ADR 0033: Let CLI AI run on a cancelled job

Status: Accepted (2026-12-29)

## Context
The engine keeps a cancelled job's partial transcript. The API and workspace
already allow AI modes on that text. `stt_cli.py ai` still refused every
status other than `completed`, so a cancelled job could be summarised in the
app and not from the CLI.

## Decision
- CLI AI accepts `completed` and `cancelled` jobs.
- Queued, running, and failed jobs stay refused, and no transcript text is sent.

## Consequences
- A cancelled transcript with kept text can be summarised from the CLI.
- An empty cancelled transcript still fails at the API.
