# ADR 0052: Test saved vocabulary fixes on Qwen OpenAI transcriptions

Status: Accepted (2026-12-29)

## Context
The OpenAI-compatible route already rewrites finished text with saved
vocabulary fixes. Parakeet `/v1` has a saved-fixes test. Qwen `/v1` had a
saved-terms test and no saved-fixes test.

## Decision
- Add a Qwen `/v1/audio/transcriptions` test that saves the fix `mlx→MLX`
  and asserts the reply text is `hello from MLX`.

## Consequences
- CI fails if Qwen OpenAI transcriptions stop applying saved vocabulary
  fixes.
