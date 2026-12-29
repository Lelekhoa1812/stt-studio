# ADR 0072: A ten-clip speech set ranks Qwen last; it cannot separate small, large-v3 and Parakeet

Status: Accepted (2026-12-30). Records Q2 in `takeover.md`. Thresholds in `backend/tests/test_real_wer.py` are not changed.

## Context
The WER tests use two clips, one of them a repeat of five short sentences. ADR 0071 found that every local model scores the
same on those clips, so they cannot rank the models. Q2 asked for a larger set, with names, numbers and fast speech, before any
threshold is tightened.

## Decision
- `evaluation/speech_set.py` holds ten clips in meeting-style speech, about 24 words each, rendered by macOS `say` in six
  English voices (US, UK, Australian, Irish, Indian, South African), two of them fast (rate 260 to 280 words per minute).
  The references are written the way a transcript reads: "4,200 dollars", "9:30", "Q3".
- Each model runs through the product's transcription path (`ModelManager.transcribe`), the same call as the WER tests.
- Every score is reported twice. "As written" is the plain word error rate. "Numbers normalised" applies `normalize_format`
  to both sides: spoken numbers become digits, "percent", "%", "dollars" and "$" are dropped, ordinal suffixes are removed,
  and the date order "March 14" and "14 March" is made the same. These are format differences, not transcription errors.
- The raw outputs are saved (`docs/reports/speech-set-2026-12-30-raw.json`), so the report is re-scored without running a model:
  `python -m evaluation.speech_set --from-json docs/reports/speech-set-2026-12-30-raw.json`.
- Rendered clips are cached by a hash of voice, rate and text, so an edited clip is re-rendered. The cache is in `.local/`,
  which is git-ignored.

## Measurements (2026-12-30, one run, this Mac)

| Model | WER as written | WER, numbers normalised | Errors / words (normalised) |
| --- | --- | --- | --- |
| small | 8.7% | 6.3% | 15 / 237 |
| large-v3 | 9.1% | 5.5% | 13 / 237 |
| large-v3-turbo | 9.1% | 5.5% | 13 / 237 |
| Parakeet TDT 0.6B v3 | 9.1% | 6.8% | 16 / 237 |
| Qwen3-ASR 0.6B 8-bit | 19.1% | 10.1% | 24 / 237 |

The clip-level differences are in the report. Most of the errors are the same in every model: "Raghunathan", "Linh Dmitri",
"Aanya", "Mei Lin", "Nguyen Okonkwo", "ffmpeg", "p99". These are names and terms the vocabulary hint is meant for. Qwen also
gets "Siobhan" and "Kubernetes" wrong, and "OAuth" and "diarizer pin".

## Consequences
- Qwen is the weakest model on this set, by 9 to 11 errors out of 237 words. That gap is larger than the noise of this set.
- Small, large-v3, large-v3-turbo and Parakeet are not separated. Their differences are one to four words, and which one ranks
  first depends on the format rule: as written, small is best; normalised, the large models are. The set cannot choose among them.
- One run per model. Repeatability was not measured, and each clip is one speaker. Synthetic voices are easier than people, and
  they do not overlap. Both limits are the same as in ADR 0071 and F2 of `takeover.md`.
- `normalize_format` is a deliberate, tested rule set (`evaluation/tests/test_speech_set.py`, 15 tests). It is not a general
  inverse text normaliser. "Bay B" and "BB", and "p99" and "page 99", are still counted as errors.
- No threshold is tightened, because a tighter bound from this set would be set by two words of difference.
- The next measurement that can change a decision is the vocabulary hint on the same clips: how much a list of the set's names
  and terms recovers. It is not measured yet.
