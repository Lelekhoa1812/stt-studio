# ADR 0049: Test CLI translate on a cancelled job

Status: Accepted (2026-12-29)

## Context
The engine keeps a cancelled job's partial transcript. The API already
translates that text. CLI AI already has a cancelled-job test. CLI
`translate` had no cancelled-job test.

## Decision
- Add a CLI test that `translate` on a cancelled job posts the language
  and prints the translated text.

## Consequences
- CI fails if CLI translate stops working on a cancelled job with kept
  text.
