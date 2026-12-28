# ADR 0038: Test saved vocabulary terms on Qwen OpenAI transcriptions

Status: Accepted (2026-12-29)

## Context
Qwen jobs and live captions already have tests that saved terms reach
`system_prompt`. The Qwen `/v1/audio/transcriptions` test only sent a
request prompt.

## Decision
- Add a Qwen `/v1` test that saves `Kubernetes` and sends prompt
  `A meeting.`.
- Assert `system_prompt` is `A meeting., Kubernetes`.

## Consequences
- CI now fails if Qwen OpenAI transcriptions stop adding saved terms.
