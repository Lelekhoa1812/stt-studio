# ADR 0039: Test Parakeet vocabulary fixes on the OpenAI route

Status: Accepted (2026-12-29)

## Context
Parakeet ignores vocabulary hints. The OpenAI-compatible route still
applies saved fixes after transcription, and it refuses a `prompt` for a
model that cannot take one. Qwen and faster-whisper `/v1` tests covered
saved words. Parakeet `/v1` did not.

## Decision
- Add a Parakeet `/v1/audio/transcriptions` test.
- A saved fix rewrites the reply, and the prompt never reaches the model.
- A request `prompt` is refused with `400`.

## Consequences
- CI fails if Parakeet OpenAI transcriptions stop applying saved fixes or
  start accepting a prompt.
