# ADR 0059: Test saved vocabulary fixes on job reruns

Status: Accepted (2026-12-29)

## Context
A rerun transcribes a kept recording again as a new job. The job runner
rewrites finished text with saved vocabulary fixes. The rerun tests
covered saved terms, settings and live-caption refusal. They never saved
a fix before rerunning.

## Decision
- Add a rerun test that saves the fix `cube ernetes→Kubernetes` and
  asserts the rerun transcript is rewritten.

## Consequences
- CI fails if job reruns stop applying saved vocabulary fixes.
