# ADR 0048: Test saved vocabulary fixes on Qwen live captions

Status: Accepted (2026-12-29)

## Context
Live captions already rewrite finished text with saved vocabulary fixes.
A Parakeet live test covers that rewrite. Qwen live captions had a saved-
terms test and no saved-fixes test.

## Decision
- Add a Qwen live-caption test that saves the fix `mlx→MLX` and asserts
  the caption text is `hello from MLX`.

## Consequences
- CI fails if Qwen live captions stop applying saved vocabulary fixes.
