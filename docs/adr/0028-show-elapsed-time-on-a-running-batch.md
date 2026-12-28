# ADR 0028: Show elapsed time on a running batch

Status: Accepted (2026-12-28)

## Context
A running batch showed how many files were complete, running, or waiting. It
did not say how long the batch had lasted. Single-file, History, AI, and
translation waits already show elapsed seconds.

## Decision
- The running batch summary shows whole seconds elapsed since the batch started
  on this page.

## Consequences
- A long batch shows a rising second count next to the running and waiting counts.
- Per-file percent and the reload hint stay as they were.
