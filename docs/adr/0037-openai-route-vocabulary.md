# ADR 0037: Test saved vocabulary on the OpenAI-compatible route

Status: Accepted (2026-12-29)

## Context
`/v1/audio/transcriptions` already hints saved terms and applies saved
fixes. Job and live-caption tests covered that path. The OpenAI-compatible
tests never saved vocabulary, so a regression there would not fail CI.

## Decision
- Add a `/v1/audio/transcriptions` test that saves a term and a fix.
- Assert the term reaches `initial_prompt` and the fix rewrites the reply.

## Consequences
- CI now fails if the OpenAI-compatible route stops applying saved vocabulary.
