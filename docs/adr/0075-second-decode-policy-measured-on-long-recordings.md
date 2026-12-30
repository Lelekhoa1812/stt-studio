# ADR 0075: A second-decode policy helps small on two long recordings and does nothing for turbo; no product change yet

Status: Accepted as a measurement (2026-12-30). Follows ADR 0074. The product code is unchanged. The choice between the options
below belongs to the user. **Superseded in part by ADR 0076:** on a real 20-minute recording, sequential decoding is best and the
second decode does not beat it, so the synthetic gain for small does not carry over.

## Context
ADR 0074 found that both decode modes drop speech on long recordings, and that the timing and density detectors cannot see it.
The user chose to measure a second decode before any product change: decode the recording both ways, and keep the better decode
for each speech unit.

## Decision
- The harness (`evaluation/speech_set.py --second`) runs, per recording and model: sequential decode (previous-text conditioning
  on), batched decode (the product's batched options), and `choose_per_speech_unit`. That rule takes each VAD speech unit (the
  product's `_speech_spans`), keeps the decode with more words in it, breaks ties towards sequential, and drops text outside speech.
- The sequential and batched scores reproduce ADR 0074 exactly on all four recording-model pairs, so the direct route matches the
  product path.
- No product change. The policy is a heuristic, measured on two recordings with one run each, and its cost is high.

## Measurements (2026-12-30, numbers normalised, 237 words per recording)

| Model, mode | Forward | Reversed | Both (474 words) | Time, forward / reversed (s) |
| --- | --- | --- | --- | --- |
| small, sequential | 16.0% (38) | 6.8% (16) | 54 | 13.3 / 13.6 |
| small, batched | 8.0% (19) | 12.2% (29) | 48 | 8.2 / 9.1 |
| small, second decode | 8.0% (19) | 6.8% (16) | 35 | 21.6 / 22.7 |
| large-v3-turbo, sequential | 6.3% (15) | 6.8% (16) | 31 | 29.6 / 43.4 |
| large-v3-turbo, batched | 5.1% (12) | 5.5% (13) | 25 | 22.3 / 26.1 |
| large-v3-turbo, second decode | 6.3% (15) | 6.8% (16) | 31 | 51.9 / 69.6 |

Times are single runs on this Mac and vary with load. The turbo sequential reversed time was 34.8 s in a separate run (ADR 0074),
so use them as rough costs.

Report: `docs/reports/speech-set-second-decode-2026-12-30.md`; raw: `docs/reports/speech-set-second-decode-2026-12-30-raw.json`.

## Consequences
- Small: the second decode gives the better decode on both recordings (35 errors, against 54 sequential and 48 batched). This matches
  the best of each recording in the table, so the rule works here. Its cost is about 1.6 times sequential decode time.
- Turbo: the rule chooses sequential on both recordings, so it gives no gain and costs about 1.7 times. Batched alone is better
  (25 errors) and faster than sequential on both recordings.
- Across the two recordings, batched alone is better in total for all three models (small 48 against 54, large-v3 36 against 39,
  turbo 25 against 31), and faster on every model and recording timed (small and turbo here; large-v3 in ADR 0074). Its per-recording results still flip: small reversed is 12.2% against 6.8%
  sequential. A default change to batched would therefore trade one arrangement for another.
- The evidence is two recordings, one run each, synthetic voices. It does not show how often real meetings lose speech.
- Decisions the user owns:
  1. Second decode for long faster-whisper files: cost about 1.6 to 1.8 times decode time, gain shown only for small.
  2. Batched as the default for long faster-whisper files: cheaper and faster, better in total for all three models here, but worse
     in one arrangement. This needs more recordings before a default changes.
  3. Keep the current defaults and document the limit (see ADR 0074).
  4. Measure on real speech first (F2), which needs the user.
