# ADR 0046: Test live captions pause while another caption is running

Status: Accepted (2026-12-29)

## Context
`POST /api/live` returns 429 while another caption holds the captioning
lock. A backend test already covers the pause while a job is running. No
test posted two overlapping live captions.

## Decision
- Add a backend test that holds the first live caption inside `transcribe`,
  posts a second caption, and asserts 429 with `Live captions pause while
  something else is being transcribed`. After the first caption finishes, a
  later caption succeeds.

## Consequences
- CI fails if overlapping live captions stop returning 429.
