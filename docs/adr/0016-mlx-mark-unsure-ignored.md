# ADR 0016: Report ignored mark_unsure on MLX jobs

Status: Accepted (2026-12-28)

## Context
`mark_unsure=true` asks faster-whisper for word probabilities. The workspace already disables
"Mark words to check" for MLX models, but `POST /api/jobs` and `POST /api/batches` still stored
`mark_unsure` as true and left `ignored_controls` empty. Catalog `wordTimestamps` is false even
for Whisper, so that field cannot decide the ignore rule.

## Decision
- When `mark_unsure` is requested on a runtime other than faster-whisper, store it as false and
  list `mark_unsure` in `ignored_controls`.
- Jobs, re-runs and batches share that rule.
- faster-whisper still keeps `mark_unsure`.

## Consequences
- An API client can see that MLX did not mark doubted words.
- The unused request is no longer stored as if it had been applied.
