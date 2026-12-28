# ADR 0024: Warn when Parakeet misses the default language

Status: Accepted (2026-12-28)

## Context
Parakeet TDT 0.6B v3 covers 25 European languages and detects the language itself.
The language select is locked to Auto, and the job does not report a detected
language, so the existing mismatch warning never appears. A saved default of
Vietnamese still produced phonetic Latin text with no notice.

## Decision
- Keep the catalog `languages` field on the model list the interface reads.
- When Parakeet is selected and the saved default is outside those 25 languages,
  the run settings warn before transcription.

## Consequences
- A Vietnamese default is visible before a Parakeet run.
- Whisper and Qwen3-ASR keep Vietnamese in the language list.
- The warning uses the NVIDIA model-card language codes, not a guessed coverage.
