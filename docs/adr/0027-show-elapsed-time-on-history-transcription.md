# ADR 0027: Show elapsed time on a History transcription

Status: Accepted (2026-12-28)

## Context
Opening a running transcript in History showed Transcribing audio and a percent.
The workspace progress card already shows elapsed seconds.

## Decision
- The History progress card shows whole seconds elapsed while the viewed job is
  queued or running.

## Consequences
- A History run shows the same rising second count as the workspace.
- Cancel and percent stay as they were.
