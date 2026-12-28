# ADR 0020: Show grounded windows that could not be checked

Status: Accepted (2026-12-28)

## Context
A long transcript is summarised in windows. If some windows fail after another succeeded,
the engine keeps the verified items and stores `windows_failed`. The workspace showed
dropped quotes and hid the failed windows, so a partial recap looked complete.

## Decision
- A grounded AI result with `windows_failed` greater than zero says how many transcript
  windows could not be checked.
- Verified items stay on screen.
- The notice still shows when the reply's items cannot be listed, because the failed
  windows are a property of the run, not of the item list.

## Consequences
- The user can regenerate or treat the recap as incomplete.
- A zero or missing `windows_failed` shows nothing extra.
