# ADR 0060: Vocabulary hint skips a term that does not fit

Status: Accepted (2026-12-29)

## Context
`vocabulary.hint()` adds saved terms to the model prompt in saved order,
up to the prompt limit. It stopped at the first term that did not fit.
One long saved term near the top of the list therefore hid every shorter
term after it. Reproduced with a limit of 20 and the terms
`Pneumonoultramicroscopic`, `Kubernetes`: the hint was empty.

## Decision
- A term that does not fit is skipped; later terms that fit are still added,
  in saved order.
- Unit tests in `backend/tests/test_vocabulary.py` cover both cases.

## Consequences
- Every surface that hints saved terms (jobs, reruns, live captions, CLI,
  MCP, watch folder, `/v1`) keeps the shorter terms when a long one is saved.
- The hint never exceeds the limit.
