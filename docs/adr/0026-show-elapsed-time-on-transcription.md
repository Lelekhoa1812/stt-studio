# ADR 0026: Show elapsed time on transcription

Status: Accepted (2026-12-28)

## Context
A running transcription showed percent, filename, and a reload hint. It did not
say how long the run had lasted. AI waits already show elapsed seconds.

## Decision
- The transcription progress card shows whole seconds elapsed since the card
  appeared.

## Consequences
- A long run shows a rising second count next to the filename.
- Percent, cancel, and the reload hint stay as they were.
