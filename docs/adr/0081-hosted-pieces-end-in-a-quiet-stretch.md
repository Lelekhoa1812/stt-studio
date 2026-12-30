# ADR 0081: A hosted piece ends in a quiet stretch, not at exactly 100 seconds

Status: Accepted (2026-12-30)

## Context
ADR 0064 cuts hosted uploads into 100-second pieces (kept by the user, ADR 0067). The cut was at exactly 100 s, so it
could fall inside a word, and each half went to a separate request with no overlap. The gateway returns no timestamps,
so overlapping pieces could not be joined without guessing which words repeat.

## Decision
- A piece ends at the middle of the quietest 200 ms in the 30 seconds before the 100-second limit, and at the limit
  when the audio there is as quiet as anywhere. No piece is longer than 100 s, so the upload size limit still holds.
- No voice-activity model is used. On fluent synthetic speech the pauses were 160 to 260 ms, and Silero merged the
  whole recording into one span even with a 300 ms silence threshold.

## Evidence
`backend/tests/test_freerouter_speech.py`. On 163 s of synthetic speech (the ten speech-set clips twice), the loudness
at the cut was 0.76 of the recording's average with the fixed cut (100.0 s) and 0.00 with the new one (90.6 s).
Not measured: the effect on a hosted model's word error rate, which needs hosted calls.

## Consequences
Rows are still coarse, and are now between 70 and 100 seconds long. In continuous noise the quietest stretch is still
used, which is no worse than a fixed cut.
