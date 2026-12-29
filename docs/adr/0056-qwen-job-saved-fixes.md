# ADR 0056: Test saved vocabulary fixes on Qwen jobs

Status: Accepted (2026-12-29)

## Context
The job runner already rewrites finished text with saved vocabulary
fixes. Whisper jobs, Qwen live captions and Qwen `/v1` have saved-fixes
tests. Qwen jobs had a saved-terms test and no saved-fixes test.

## Decision
- Add a Qwen `/api/jobs` test that saves the fix `mlx→MLX` and asserts
  the finished transcript text is `hello from MLX`.

## Consequences
- CI fails if Qwen jobs stop applying saved vocabulary fixes.
