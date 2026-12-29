# ADR 0055: Test saved vocabulary terms on watch-folder transcription

Status: Accepted (2026-12-29)

## Context
The folder watcher runs `stt_cli.py transcribe` in-process. That command
submits a batch, and batch jobs hint saved vocabulary terms to models
that accept a prompt. The watch-folder tests covered saved fixes. They
never saved a term before a file landed.

## Decision
- Add a watch-folder test that saves the term `Kubernetes`, transcribes a
  landed file, and asserts the fake model received `Kubernetes` in
  `initial_prompt`.

## Consequences
- CI fails if watch-folder transcriptions stop hinting saved vocabulary
  terms.
