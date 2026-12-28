# ADR 0045: Test saved vocabulary fixes on watch-folder transcription

Status: Accepted (2026-12-29)

## Context
The folder watcher runs the same CLI transcribe path, which applies saved
vocabulary fixes. The watch-folder tests wrote `hello` and never saved a
fix.

## Decision
- Add a watch-folder test that saves the fix `hello→HELLO`, transcribes a
  stable file, and asserts `talk.txt` is `HELLO`.

## Consequences
- CI fails if watch-folder transcripts stop applying saved vocabulary fixes.
