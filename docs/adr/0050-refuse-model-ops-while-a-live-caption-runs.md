# ADR 0050: Refuse model unload, load and cache delete while a live caption is running

Status: Accepted (2026-12-29)

## Context
Jobs, reruns, batches and `/v1` already return 429 while a live caption
holds the model. Unload and load only checked running jobs. A live caption
is not a job, so a reproduction on 2026-12-29 posted `/api/models/unload`
and `/api/models/load` during a held caption and both returned 200.
Deleting a loaded model's cache during that caption returned 409 with
`A model is being loaded`, because the caption held the model lock.

## Decision
- Treat a held live-caption lock as transcription running for unload,
  load and cache delete.
- Return the same 409 messages used while a job is running.

## Consequences
- CI fails if unload, load or a loaded model's cache delete succeeds
  while a live caption is running.
