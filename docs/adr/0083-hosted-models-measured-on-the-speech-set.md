# 0083. Hosted models measured on the speech set

Date: 2026-12-31

## Status

Accepted

## Context

The two FreeRouter-hosted models had been checked on one sentence only (ADR 0065). The user approved sending the
synthetic speech-set clips to them.

## Decision

Keep both as opt-in choices and keep the language field as it is. Run them on the ten clips with
`python -m evaluation.speech_set --hosted`, which sends audio out and spends account credit.

## Evidence

Run on 2026-12-31 (`docs/reports/speech-set-hosted-2026-12-31.md`, 237 reference words, numbers normalised):

| Model | Errors | WER |
| --- | --- | --- |
| Fish Transcribe 2 Pro | 19 | 8.0% |
| ElevenLabs Scribe v2, no language | 24 | 10.1% |
| ElevenLabs Scribe v2, `en` | 24 | 10.1% |

Part of ElevenLabs's error count is number format: it writes dial-in codes and times as words or runs digits
together. Both miss some names and product terms (Nguyen, diarizer, FFmpeg).

## Consequences

One short synthetic set cannot rank the two models or compare them with the local ones on real speech. The language
field made no difference for ElevenLabs on English audio; it was not tried on other languages.
