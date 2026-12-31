# ADR 0090: Keep previous-text conditioning on; the voice detector is not why words are lost

Status: Accepted (2026-12-31). Closes the conditioning question left open in ADR 0076. The product is unchanged.

## Context
ADR 0076 found conditioning off slightly better on minutes 0 to 20 of one real recording (fillers ignored: small by 1.1 points,
large-v3-turbo by 0.7) and waited for a second labelled section. No human-checked text exists for the rest of the recording, and
the user asked for the decision to be made without their manual correction.

## Method
`python -m evaluation.consensus --start 20` scores minutes 20 to 55 of the same recording. Parakeet and Qwen3-ASR stand in as
references. Each Whisper variant gets a word error rate against each, and the share it misses of the 3,840 words both agree on.

| Whisper variant | WER vs Parakeet | WER vs Qwen3-ASR | Agreed words missed |
| --- | --- | --- | --- |
| small sequential | 24.7% | 9.2% | 5.5% |
| small conditioning off | 25.4% | 11.0% | 6.7% |
| small voice detector off | 24.6% | 9.8% | 5.7% |
| small batched | 28.6% | 16.0% | 11.9% |
| small batched, no timestamps | 25.2% | 11.1% | 7.2% |
| large-v3-turbo sequential | 22.4% | 5.7% | 1.6% |
| large-v3-turbo conditioning off | 22.2% | 6.5% | 2.6% |
| large-v3-turbo voice detector off | 22.1% | 6.0% | 1.7% |
| large-v3-turbo batched | 28.2% | 13.0% | 10.0% |
| large-v3-turbo batched, no timestamps | 23.4% | 8.7% | 4.8% |

## Decision
- Conditioning stays on. Off is worse on small on all three measures, and on turbo it is worse on two and 0.2 points better on
  one. The small gain in ADR 0076 did not repeat.
- The voice detector is not the cause of lost words: turning it off leaves the missed share the same within 0.2 points.
- Batched decoding is still the large loss. Turning timestamps off recovers about 5 points of it, as in ADR 0076, but the app
  needs segment timestamps. Batched discarding the unfinished end of a window was also ruled out (no words discarded in 40
  windows). The rest of the gap is unexplained. The batched option keeps its warning and stays off by default.

## Limits
These references are machine transcripts, so the numbers rank options and do not state accuracy. The two sections come from one
recording, with one run each.
