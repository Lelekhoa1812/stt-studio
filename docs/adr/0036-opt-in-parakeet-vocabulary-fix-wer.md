# ADR 0036: Check Parakeet vocabulary-fix WER in the opt-in local test

Status: Accepted (2026-12-29)

## Context
Parakeet ignores the vocabulary hint. On the 45-second clip it wrote Lynn
and stand-up, for 6/146 errors. The job path applies saved fixes after
transcription. Applying Lynn to Linh and stand-up to standup on those rows
made 4 fixes and WER 0/146. The opt-in WER tests stopped at `ModelManager`.

## Decision
- Add an opt-in Parakeet long-clip case that transcribes through
  `ModelManager`, applies those two fixes, and asserts WER 0.
- Keep the unhinted Parakeet 10 percent check.
- Keep CI offline.

## Consequences
- A local opt-in run can catch a Parakeet vocabulary-fix regression.
- The case expects the current Parakeet misspellings; a later model that
  already writes Linh and standup would need the raw-error assertion updated.
