# ADR 0040: Test saved vocabulary terms on live captions

Status: Accepted (2026-12-29)

## Context
Live captions already hint saved terms. The live-caption test saved a fix
and checked the rewritten text. It did not assert that a saved term reached
`initial_prompt`. Qwen live captions already had that check.

## Decision
- Add a live-caption test that saves `Kubernetes` and asserts
  `initial_prompt` is `Kubernetes`.
- Keep the live-caption duration, unknown-model, and byte-cap checks in a
  separate test.

## Consequences
- CI fails if Whisper live captions stop hinting saved terms.
