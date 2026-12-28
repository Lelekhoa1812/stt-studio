# ADR 0042: Test live captions pause while a job is running

Status: Accepted (2026-12-29)

## Context
`POST /api/live` returns 429 while a job is queued or running. The
workspace captions test mocked that 429. No backend test posted a live
caption while a job was still transcribing.

## Decision
- Add a backend test that holds a job inside `transcribe`, posts
  `/api/live`, and asserts 429 with `Live captions pause while something
  else is being transcribed`. After the job finishes, a live caption
  succeeds.

## Consequences
- CI fails if live captions stop pausing while a transcription is running.
