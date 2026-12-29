# ADR 0058: Test saved vocabulary terms on job reruns

Status: Accepted (2026-12-29)

## Context
A rerun transcribes a kept recording again as a new job. The job runner
hints saved vocabulary terms to models that accept a prompt. The rerun
tests covered settings, live-caption refusal and CLI wiring. They never
saved a term before rerunning.

## Decision
- Add a rerun test that saves the term `Kubernetes` and asserts the fake
  model received `Kubernetes` in `initial_prompt`.

## Consequences
- CI fails if job reruns stop hinting saved vocabulary terms.
