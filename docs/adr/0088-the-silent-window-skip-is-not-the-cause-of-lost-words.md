# 0088. The silent window skip is not the cause of the lost words

Date: 2026-12-31

## Status

Accepted

## Context

faster-whisper skips a whole 30-second window, without any log, when it judges it to be silence with low confidence.
A code review named this as the most likely cause of the content lost in sequential decoding (ADR 0076).

## Decision

Keep the library default. The experiment stays available as `--no-skip-gate` in `evaluation/speech_set.py`.

## Evidence

The 20-minute Quotient recording against its AWS transcript, numbers normalised, fillers ignored, sequential decode
on 2026-12-31 with the skip off: small 11.5%, large-v3-turbo 8.3%. Both equal the figures with the skip on
(ADR 0076), so switching it off recovered nothing measurable. The text stays private in `.local/`.

## Consequences

The cause of the sequential loss is still unknown. One recording, scored against a machine transcript.
