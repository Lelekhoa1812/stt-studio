# ADR 0073: The vocabulary hint helps the Whisper models a lot; for Qwen it trades errors; Parakeet cannot use it

Status: Accepted (2026-12-30). Adds to ADR 0072. The product code is unchanged.

## Context
ADR 0072 found that most errors on the ten-clip speech set are names and terms: "Raghunathan", "Linh", "Dmitri", "Aanya",
"Mei Lin", "Nguyen", "Okonkwo", "ffmpeg", "p99". The product has a saved vocabulary. Its hint is sent as `initial_prompt` to
faster-whisper models and to Qwen3-ASR, and is dropped for Parakeet (`backend/model_catalog.py::accepts_prompt`). The question was
how much the hint recovers, and whether it causes new errors.

## Decision
- The harness (`evaluation/speech_set.py --hint`) sends the product's own prompt: `vocabulary.hint(saved, None, 1000)` over
  `HINT_TERMS`, only when `accepts_prompt` is true. Tests check that the prompt is the product's and that Parakeet gets none
  (`HintTests`, 18 tests in the module pass).
- The hint terms are **an upper bound**. They were written from the answers in the references, so every name is spelled exactly
  as spoken. A real user lists the names they expect, who may not be spelled the same way. These numbers say what the hint can
  recover, not what a user will get.
- No product code is changed. Vocabulary is already applied and the prompt path already exists.

## Measurements (2026-12-30, same ten clips, numbers normalised, 237 words)

| Model | No prompt | With the product hint (oracle terms) | Change |
| --- | --- | --- | --- |
| small | 6.3% (15 errors) | 2.1% (5) | -10 |
| large-v3 | 5.5% (13) | 2.1% (5) | -8 |
| large-v3-turbo | 5.5% (13) | 4.6% (11) | -2 |
| Parakeet TDT 0.6B v3 | 6.8% (16) | 6.8% (16) | no prompt sent |
| Qwen3-ASR 0.6B 8-bit | 10.1% (24) | 5.9% (14) | -10, but 8 new differences |

Full tables: `docs/reports/speech-set-hint-2026-12-30.md` and `docs/reports/speech-set-hint-2026-12-30-raw.json`. Baseline:
`docs/reports/speech-set-2026-12-30*.{md,json}`.

Differences the hint introduced, from the per-clip comparison:
- small: "karen" became "karin".
- large-v3: no new difference. "Nguyen Okonkwo" now reads as "nguyen" becoming "when", which was already an error without the hint.
- large-v3-turbo: "wi fi" became "wifi" and "240 milliseconds" became "240ms". These are format changes, not misrecognitions,
  and the normaliser does not map them.
- Qwen: "mateo" became "matteo", "kwame" became "qua mei", "linh" became "lin", "bay" was dropped, "in code" became "encode",
  "ffmpeg" became "peg", "p99" became "page 99".

Repeatability: the unhinted run was repeated on the same clips. Every model gave identical hypotheses on 10 of 10 clips, so the
decoding is deterministic on this Mac and the earlier numbers are reproducible. This shows stability on these clips, not that the
set generalises to other speakers.

## Consequences
- With names the user lists, the Whisper models recover most name errors. The large gain is the strongest evidence yet that the
  vocabulary feature works through the product path.
- For Qwen the hint is mixed: it fixes 11 differences and introduces 8 others. The net gain is 10 word errors. This is recorded
  as a measured limit, not fixed in code.
- Parakeet gets no prompt, so its name errors can only be reduced by saved replacement rules (`vocabulary.apply`), which were
  not measured on this set.
- Without the hint, small and large-v3 differ by two word errors (15 and 13). With the hint they tie at 5. The hint does not change
  ADR 0072's conclusion that the set cannot rank the four Whisper and Parakeet models without it.
- The unrelated format gaps ("wi fi"/"wifi", "240 milliseconds"/"240ms") are a normaliser limit. They are counted as errors and
  left as they are.

## Addendum, 2026-12-31: a word list written without the answers

A Haiku agent saw only the meeting topics, used no tools, and wrote the terms it would save
(`docs/reports/hint-terms-blind-2026-12-31.json`). It had no names of people, which a real user would add.

| Model | No hint | Blind list | List written from the answers |
| --- | --- | --- | --- |
| small | 6.3% | 5.5% | 2.1% |
| large-v3 | 5.5% | 5.5% | 2.1% |
| large-v3-turbo | 5.5% | 6.8% | 4.6% |
| qwen | 10.1% | 10.1% | 5.9% |

Word error rate, numbers normalised, ten synthetic clips (237 words), one run each. A list of guessed jargon gave no
useful gain and made large-v3-turbo slightly worse (3 more errors). The gain in the upper bound therefore comes from
listing the exact names that are spoken. Advice to users: save the names of your people, clients and products, not
general technical terms.
