# ADR 0044: Test saved vocabulary fixes on CLI transcription

Status: Accepted (2026-12-29)

## Context
CLI `transcribe` submits a batch, and batch jobs apply saved vocabulary
fixes. The CLI tests transcribed files and read `hello`. They never saved
a fix before transcribing.

## Decision
- Add a CLI test that runs `vocabulary add-fix hello HELLO`, transcribes a
  file with `--json`, and asserts the file text is `HELLO`.

## Consequences
- CI fails if CLI transcriptions stop returning vocabulary-fixed text.
