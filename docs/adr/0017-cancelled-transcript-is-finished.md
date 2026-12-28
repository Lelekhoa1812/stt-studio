# ADR 0017: Treat a cancelled transcript as finished in the workspace

Status: Accepted (2026-12-28)

## Context
The engine keeps a cancelled job's partial transcript, and AI modes and edits are allowed on
`cancelled` jobs. The workspace `isDone` check matched only completed statuses, so a cancelled
job never loaded its kept segments, AI modes stayed disabled with "once the transcript is
complete", and a reload did not restore the cancelled job.

## Decision
- `isDone` includes `cancelled`.
- A reload that finds a cancelled job restores it and says the transcription was cancelled.

## Consequences
- A cancelled transcript with kept text can be edited, exported, translated and summarised.
- Queued and running jobs stay unfinished.
