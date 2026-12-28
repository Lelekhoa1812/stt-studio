# ADR 0018: Retry a failed translation from the error

Status: Accepted (2026-12-28)

## Context
A failed AI summary already offers Retry. A failed translation showed only the engine
message, so the user had to press Translate again with no named recovery action.
Download failures used the same error slot, so a retry control on every translation
error would also appear after a failed download.

## Decision
- After a translation request fails, the workspace shows Retry translation beside the
  error and runs the same language again.
- A download failure still shows the error and does not offer Retry translation.

## Consequences
- A timeout or engine error can be retried without hunting for Translate.
- The error alert text stays the engine message, so existing status tests still match.
