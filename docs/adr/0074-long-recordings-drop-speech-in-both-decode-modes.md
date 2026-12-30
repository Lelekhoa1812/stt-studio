# ADR 0074: Long recordings lose speech in both decode modes; no default changes

Status: Accepted (2026-12-30). Records Q3 in `takeover.md`. The product code is unchanged. The long-form reliability gap stays open.

## Context
ADR 0072 and ADR 0073 use clips of 10 to 12 seconds, under one 30-second decoding window. On clips that short, the batched
pipeline and the sequential decode produce identical text (30 of 30 clip-model pairs, `docs/reports/speech-set-batched-2026-12-30-raw.json`).
So those clips cannot answer Q3. The product's batched option (`batched` on jobs, `BatchedInferencePipeline` in
`backend/runtimes.py`) and previous-text conditioning (faster-whisper's default, not exposed by the product) only matter on
audio longer than one window.

## Decision
- The harness adds two long-form measurements. `--long` joins all ten clips into one recording of about 90 seconds with 1-second
  gaps, and `--long --reverse` plays them last first. `--conditioning` runs the same two recordings with previous-text conditioning
  on (control) and off, for `small` and `large-v3-turbo`, through the product's model loader and beam size.
- The control reproduces the product's sequential numbers exactly on all four recording-model pairs, so the direct path is a valid
  stand-in for the experiment.
- No product default changes. Neither the batched option nor conditioning is shown to be better across both recordings.

## Measurements (2026-12-30, numbers normalised, 237 words per recording, one run each)

| Model, decode | Forward recording | Reversed recording | Both (474 words) |
| --- | --- | --- | --- |
| small, sequential | 16.0% (38) | 6.8% (16) | 54 |
| small, batched | 8.0% (19) | 12.2% (29) | 48 |
| large-v3, sequential | 7.2% (17) | 9.3% (22) | 39 |
| large-v3, batched | 5.9% (14) | 9.3% (22) | 36 |
| large-v3-turbo, sequential | 6.3% (15) | 6.8% (16) | 31 |
| large-v3-turbo, batched | 5.1% (12) | 5.5% (13) | 25 |

| Model, previous-text conditioning | Forward recording | Reversed recording | Both |
| --- | --- | --- | --- |
| small, on (control) | 16.0% (38) | 6.8% (16) | 54 |
| small, off | 6.8% (16) | 8.0% (19) | 35 |
| large-v3-turbo, on (control) | 6.3% (15) | 6.8% (16) | 31 |
| large-v3-turbo, off | 7.2% (17) | 6.8% (16) | 33 |

Reports: `docs/reports/speech-set-long-2026-12-30.md`, `docs/reports/speech-set-long-reversed-2026-12-30.md`,
`docs/reports/speech-set-conditioning-2026-12-30.md`, with the raw JSON beside each.

What went wrong, from the differences:
- Forward, sequential small: the action-items sentence (about 10 seconds of speech) is missing. The segment that should cover it
  carries the latency sentence instead.
- Reversed, sequential large-v3: the decode adds "thank you for watching, see you next time" after the last sentence. Nothing was
  said there. This is a known failure on trailing quiet.
- Reversed, batched small: the GDPR sentence is missing.
- Reversed, batched large-v3: the OAuth sentence is missing.
- Conditioning off, reversed small: "Priya Raghunathan" becomes "Maria Ragunathan". This is a new name substitution that the control
  does not make.

## Consequences
- Neither mode is reliable on long recordings. Each drops a whole sentence in at least one arrangement, and sequential decoding also
  hallucinates a closing phrase. The batched option is not a fix: it drops speech too. Its advantage on the forward recording
  does not hold on the reversed one.
- Previous-text conditioning is the likely cause of the dropped sentences in the sequential decode. Turning it off removes the
  forward small drop, but it adds a new name substitution in another run. Summed over both recordings it helps small (54 to 35
  errors) and is neutral for turbo (31 to 33). That is two recordings, so it is not enough to change the product default.
- Batched decoding is 25 to 35 percent faster on the forward recording, and about the same on the reversed one. Speed is a real
  benefit but does not fix the drops.
- The sample is two recordings, one run each, synthetic voices. Two recordings cannot show how often real meetings lose speech.
  The product's long-file path (`_transcribe_in_parts`, cut at silences) is not measured here, because these recordings are under
  its size limit.
- The gap is open. Options that need a decision: (a) a coverage check that finds unexplained gaps in the transcript and
  re-decodes them, (b) a larger recording set, including real speech (F2), before choosing a default, (c) keep the current
  defaults and document the limit. Each has a cost in code or time, so this is recorded for the user, not implemented.

## Addendum (2026-12-30): the coverage check does not find the dropped sentence

The coverage option was built and measured (`python -m evaluation.speech_set --coverage`, report
`docs/reports/speech-set-coverage-2026-12-30.md`). It did not work, so no product change was made.

- Timing trigger (VAD speech spans less than half covered by a transcript segment): zero spans were re-decoded on all four
  recording-model pairs. The sentence that sequential small drops sits inside a segment whose time range covers it. The timing
  check is blind to it.
- Density trigger (the product's `sparse_stretches`, 20-second windows at 2 characters per speech second): no stretch is reported
  on the forward small baseline. The neighbouring segments carry normal text density, so the check is blind to it as well.
- Both baselines reproduce the sequential scores (16.0%, 6.3%, 6.8%, 6.8%), so the decode path is sound. The gap is in detection.

Consequence: a cheap product-side detector does not exist for this failure. Finding it needs a second decode to compare against
(for example batched against sequential), which doubles decode time. That cost has not been measured, and the batched decode drops
speech too, so a comparison would need a third decode to settle disagreements. The choice of approach belongs to the user.
