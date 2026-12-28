# ADR 0041: Test saved vocabulary fixes on Parakeet live captions

Status: Accepted (2026-12-29)

## Context
Parakeet ignores vocabulary hints. Live captions still apply saved fixes to
the finished text. Qwen and Whisper live captions already had tests for
saved terms. Parakeet `/v1` already had a saved-fix test. Parakeet live
captions did not.

## Decision
- Add a Parakeet live-caption test that saves the term `Kubernetes` and the
  fix `mlx→MLX`, asserts the caption text is `hello from MLX`, and asserts
  `system_prompt` is absent.

## Consequences
- CI fails if Parakeet live captions stop applying saved fixes, or if they
  start sending a vocabulary hint the model cannot use.
