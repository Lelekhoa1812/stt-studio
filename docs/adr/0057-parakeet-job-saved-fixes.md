# ADR 0057: Test saved vocabulary fixes on Parakeet jobs

Status: Accepted (2026-12-29)

## Context
The job runner already rewrites finished text with saved vocabulary
fixes. Parakeet live captions and Parakeet `/v1` have saved-fixes tests.
Parakeet jobs ignore `initial_prompt` and had no saved-fixes test.

## Decision
- Add a Parakeet `/api/jobs` test that saves the fix `mlx→MLX` and
  asserts the finished transcript text is `hello from MLX`.

## Consequences
- CI fails if Parakeet jobs stop applying saved vocabulary fixes.
