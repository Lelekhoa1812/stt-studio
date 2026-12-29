# ADR 0054: Test saved vocabulary terms on MCP transcription

Status: Accepted (2026-12-29)

## Context
MCP `transcribe_file` posts `/api/jobs`, and jobs hint saved vocabulary
terms to models that accept a prompt. The MCP tests covered saved fixes.
They never saved a term before transcribing.

## Decision
- Add an MCP test that saves the term `Kubernetes`, calls
  `transcribe_file`, and asserts the fake model received `Kubernetes` in
  `initial_prompt`.

## Consequences
- CI fails if MCP transcriptions stop hinting saved vocabulary terms.
