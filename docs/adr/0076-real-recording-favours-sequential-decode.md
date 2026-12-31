# ADR 0076: On a real 20-minute recording, sequential decoding is best and batched decoding deletes speech; the product default stays sequential

Status: Accepted as a measurement (2026-12-30). Supersedes the synthetic-speech conclusion in ADR 0075 for the question of which
decode to default to. The product code is unchanged. The batched option's accuracy cost is recorded as an open quality gap.

## Context
ADR 0074 and ADR 0075 used ten synthetic clips joined into two 90-second recordings. On those, batched decoding gave fewer errors
in total for all three models. The user asked for real recordings, and pointed to the local Quotient app. Its
`derivatives/sbc-checkpoint.mp4` is a 55-minute recording. Its `response/aws/transcript.json` covers the first 20 minutes and
has status `needs_review`.

## Decision
- The harness (`evaluation/speech_set.py --real`) takes the first 20 minutes of the recording as 16 kHz mono WAV and scores each
  decode against the AWS transcript. The local transcript (`response/local/transcript.json`) is scored against the AWS one as a
  reference check.
- The AWS transcript is a machine transcript, not human-verified. It is not an accuracy standard. The two machine transcripts
  differ by 2.5% word error over 2,662 words. Scores here measure agreement with that reference, and they are relative between
  modes.
- No product default changes. Sequential decoding is the best of the three modes on this recording for both models.

## Measurements (2026-12-30, 20 minutes of one real recording, numbers normalised, 2,661 reference words)

| Model, decode | WER | Deletions / substitutions / insertions | Time (s) |
| --- | --- | --- | --- |
| small, sequential | 17.7% | 324 / 116 / 31 | 145 |
| small, batched | 22.7% | 490 / 86 / 27 | 103 |
| small, second decode | 18.8% | not split | 248 |
| large-v3-turbo, sequential | 11.1% | 125 / 94 / 77 | 783 |
| large-v3-turbo, batched | 18.2% | 390 / 70 / 25 | 409 |
| large-v3-turbo, second decode | 11.9% | not split | 1192 |
| small, batched, library default VAD | 22.7% | identical to product VAD | 82 |
| large-v3-turbo, batched, library default VAD | 18.2% | identical to product VAD | 527 |

Reference check: the local transcript against the AWS transcript is 2.5% (67 of 2,661).

Reports and raw outputs are kept in the git-ignored `.local/speech-set/private/` folder, because they hold the text of a
private meeting. They are not committed. The numbers above are the record.

## What the measurements show
- Batched decoding deletes speech. Its output has 490 deletions (small) and 390 (turbo), against 324 and 125 sequential. Turbo
  batched hears about 2,290 of 2,661 reference words.
- The product's batched voice-activity settings (160 ms minimum silence) do not cause it. The library default gives identical
  output. The cause is still unknown. A batch-size or chunking test is the next candidate, not yet run.
- Sequential decoding also deletes speech: 324 deletions for small (12% of reference words). Real speech is harder than the
  short synthetic clips (small: 6.3%) and similar to the long synthetic recording (small sequential: 16.0%, ADR 0074; real: 17.7%). A real-speech gap remains in the default too.
- The second decode does not beat sequential on real speech: it is close to sequential but slightly worse for both models, and
  it costs about 1.7 times the time. The synthetic gain for small (ADR 0075) did not hold.

## Consequences
- Keep sequential decoding as the default. The batched option, which users can tick, costs 5 to 7 word-error points on real
  long audio. That is an accuracy gap the product does not warn about. A warning or a default change needs a decision from the
  user.
- The sequential gap (12% of words for small, 5% for turbo on this recording) is mostly fillers. See the addendum below: about
  6.5% of small's errors are um and uh, which Whisper omits by design. The content loss is smaller, about 5% for small and 1.4%
  for turbo, and no tested option closes it.
- Real evidence is one recording, 20 minutes, one run each. It does not show variance across speakers, accents or recording
  quality. The machine reference is a limit: a human-checked transcript would give absolute accuracy.
- Synthetic results (ADR 0072 to ADR 0075) stay useful for the clip-level and format findings. They are not a basis for the
  long-recording default.

## Addendum (2026-12-30): batch size and VAD do not explain the batched deletions

Batch size 1 (against the product's 8) and the library's default VAD, both on the same 20-minute real recording, give output
identical to the product batched run. Small has 490 deletions and turbo has 390, in every configuration tried. Turbo's batch-1
run took 1,132 seconds, against 409 for the product batch size, so it is also slower. The cause of the batched deletions is not
batch size, not the VAD minimum silence, and not the VAD maximum speech length. The timestamp setting was the next candidate; see the next addendum.

## Addendum (2026-12-30): timestamps off narrows the batched gap but does not close it

The batched pipeline with `without_timestamps=True` (harness flag `--no-timestamps`, same 20-minute recording, product batch size 8,
library default VAD) gives:

| Model | Sequential | Batched (product) | Batched, no timestamps |
|---|---|---|---|
| small | 17.7% (324 deletions) | 22.7% (490 deletions) | 19.5% (379 deletions) |
| large-v3-turbo | 11.1% (125 deletions) | 18.2% (390 deletions) | 13.5% |

Turning timestamps off removes about a third of the batched deletions on small and 3 to 5 error points overall. It still stays 2
points behind sequential on both models. It is not a product change: the product's batched output needs segment timestamps, so
switching them off would remove the timing the app shows. The batched deletion cause is therefore only partly explained by the
timestamp setting. The remaining gap is covered by the warning in the decision below. Single run per model.

## Decision recorded by the user (2026-12-30): warn on the batched option
The user chose a visible warning and kept the sequential default. The batched option's hint (`frontend/src/components/ConfigPanel.tsx`)
now says it can drop words on long recordings and, in the 20-minute test, was less accurate than standard mode. The earlier text
only said "may be less accurate". Covered by `frontend/tests/quality.spec.ts` (the assertion now fails on the old text).

## Addendum (2026-12-30): the 12% sequential gap is mostly fillers

Splitting sequential deletions on this recording: small deleted 305 reference words. 173 of them are fillers (um, uh, er,
erm, ah, hmm, mm, mhm), which are 6.5% of the reference. Whisper omits these by design, so this is a verbatim-versus-clean
difference, not lost speech. Turbo deleted 105, of which 68 are fillers.

The content loss left is about 132 words for small (5.0% of the reference) and 37 for turbo (1.4%). The largest single loss is
a run of about 35 words for small, inside one timed segment near 688 to 705 seconds. The same 20-second window decoded alone
returns the full speech at normal loudness (about -18 to -23 dBFS per second), so the long-form decode drops it. Timing-based
coverage cannot see it, because the segment's time span is normal.

Previous-text conditioning off, same recording (errors = deletions + substitutions + insertions, 2,661 reference words):

| Model | Conditioning on | Conditioning off | Content deletions on to off |
|---|---|---|---|
| small | 472 (17.7%) | 443 (16.6%) | 132 to 113 |
| large-v3-turbo | 296 (11.1%) | 303 (11.4%) | 37 to 54 |

It helps small and hurts turbo, which matches the synthetic result in ADR 0074. Two models on one labelled recording is too little
to set a per-model rule, so the default is unchanged. Turning fillers into a verbatim output would be a product policy choice
(for example a disfluency prompt), not a bug fix.

Open for the user: keep clean-verbatim output as it is, or ask for verbatim fillers and test a disfluency prompt. A second
recording with a human-checked reference is needed before any conditioning change.

## Decision recorded by the user (2026-12-30): clean output, fillers not counted as errors
The user chose clean output. Whisper's omission of um and uh stays as designed, and those words are not counted as a defect.
Future accuracy reports should show content errors with fillers excluded. The harness report does not yet do this; that is a
follow-up. The content loss (about 5% for small, 1.4% for turbo) is still open and needs a second labelled recording.

## Correction (2026-12-30): fillers-ignored scores on the real recording
The harness now reports a fillers-ignored WER (`score_model(..., ignore_fillers=True)`; um, uh, er, erm, ah, hmm, mm and mhm are
removed from both sides). This is the metric the user chose: clean output, fillers not counted as errors. Scores from the saved
raw runs, same 2,469 reference words without fillers:

| Run | As normalised | Fillers ignored |
|---|---|---|
| small sequential (conditioning on) | 17.7% | 11.5% |
| small sequential, conditioning off | 16.6% | 10.4% |
| small batched (product) | 22.7% | 17.2% |
| small batched, no timestamps | 19.5% | 13.5% |
| small second decode | 18.8% | 12.6% |
| large-v3-turbo sequential (conditioning on) | 11.1% | 8.3% |
| large-v3-turbo sequential, conditioning off | 11.4% | 7.6% |
| large-v3-turbo batched (product) | 18.2% | 14.1% |
| large-v3-turbo batched, no timestamps | 13.5% | 9.0% |
| large-v3-turbo second decode | 11.9% | 9.4% |

This corrects the previous addendum. Turbo's extra errors with conditioning off were filler omissions, not content. On the
clean-output metric, conditioning off is better for both models on this one recording (small by 1.1 points, turbo by 0.7). The
synthetic result (ADR 0074) was mixed for turbo, so this is not yet a default change. It needs a second labelled recording, or a
user decision. Sequential with conditioning on remains the default. Batched and second decode stay behind it on every run.

## Decision recorded by the user (2026-12-30): keep conditioning on
The user chose to keep previous-text conditioning on as the default until a second labelled recording confirms the
fillers-ignored result. Nothing in the product changed.

Reproduce the conditioning-off runs with `python -m evaluation.speech_set --real --no-conditioning` (added 2026-12-30). The
harness counts 471 errors for small with conditioning on, one fewer than the 472 in the table above; the percentage is the
same.

## Addendum (2026-12-31)
The conditioning question and the voice detector test are settled in ADR 0090: conditioning stays on.
