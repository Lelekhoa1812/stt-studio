# ADR 0082: Long-form decoding research; keep faster-whisper's defaults

Status: Accepted (2026-12-30)

## Context
ADR 0076 found that batched decoding drops words on a real recording and sequential decoding loses some content. This
records what outside sources say and what was tested against it.

## Sources (read 2026-12-30; third-party claims, not reproduced here unless stated)
- faster-whisper [#1351](https://github.com/SYSTRAN/faster-whisper/issues/1351): batched chunks are decoded without the
  previous text, which costs quality.
- faster-whisper [#1427](https://github.com/SYSTRAN/faster-whisper/issues/1427): the batched path overrides
  `condition_on_previous_text` and can diverge from sequential output, sometimes by omission.
- [Big Iron, batched pipeline measured](https://www.bigiron.cc/guides/faster-whisper-batched-pipeline-speed-vs-accuracy-measured):
  batch size does not change the words; one batched run silently lost a whole sentence. The author suspects, but did
  not prove, the missing temperature fallback. This agrees with ADR 0076 and supports the warning on the batched option.
- [Big Iron, repeated sentences measured](https://www.bigiron.cc/guides/whisper-repeating-the-same-sentence-vad-and-previous-text-conditioning):
  voice-activity detection removes most invented text; turning conditioning off cost accuracy on their audio, unlike ours.

## Tested
`python -m evaluation.speech_set --real --prompt-reset 0` (drop the previous text after any retried window, instead of
above temperature 0.5). Real 20-minute recording, fillers ignored:

| Model | Default | Prompt reset 0 | Conditioning off (ADR 0076) |
| --- | --- | --- | --- |
| small | 11.5% | 11.5% | 10.4% |
| large-v3-turbo | 8.3% | 8.3% | 7.6% |

## Decision
Keep voice-activity detection on, sequential decoding as default, conditioning on (the user's choice until a second
labelled recording exists) and the default prompt reset, which changed nothing.
