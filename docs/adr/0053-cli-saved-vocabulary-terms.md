# ADR 0053: Test saved vocabulary terms on CLI transcription

Status: Accepted (2026-12-29)

## Context
CLI `transcribe` submits a batch, and batch jobs hint saved vocabulary
terms to models that accept a prompt. The CLI tests covered saved fixes
and vocabulary edits. They never saved a term before transcribing.

## Decision
- Add a CLI test that runs `vocabulary add-term Kubernetes`, transcribes a
  file, and asserts the fake model received `Kubernetes` in
  `initial_prompt`.

## Consequences
- CI fails if CLI transcriptions stop hinting saved vocabulary terms.
