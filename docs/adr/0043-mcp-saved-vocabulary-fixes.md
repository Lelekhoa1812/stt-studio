# ADR 0043: Test saved vocabulary fixes on MCP transcription

Status: Accepted (2026-12-29)

## Context
MCP `transcribe_file` posts `/api/jobs`, and that path applies saved
vocabulary fixes. The MCP tests transcribed a file and read `hello`. They
never saved a fix.

## Decision
- Add an MCP test that saves the fix `hello→HELLO`, transcribes a file, and
  asserts `get_transcript` reads `HELLO`.

## Consequences
- CI fails if MCP transcriptions stop returning vocabulary-fixed text.
