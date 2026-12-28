# ADR 0047: Refuse jobs while a live caption is running

Status: Accepted (2026-12-29)

## Context
Live captions already return 429 while a job is queued or running. A job,
rerun, batch or `/v1` transcription could still start while a live caption
held the model. The job then waited on the model lock. A reproduction on
2026-12-29 posted `/api/jobs` and `/api/batches` during a held caption and
both returned 202.

## Decision
- Keep the live-caption lock on app state.
- Return 429 from jobs, reruns, batches and `/v1` while that lock is held,
  with `A live caption is running; wait for it to finish before starting a
  transcription`.
- After a live caption takes the lock, check again that no job is queued or
  running.

## Consequences
- CI fails if a job, batch, rerun or `/v1` transcription starts while a live
  caption is running.
