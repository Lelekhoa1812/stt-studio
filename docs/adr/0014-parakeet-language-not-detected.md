# ADR 0014: Do not report an ignored Parakeet language hint as detected

Status: Accepted (2026-12-28)

## Context
Parakeet is auto-detect only (`languageHint: auto`, `emits.detectedLanguage: false`). A request
could still send `language=fr`. The adapter did not pass that hint to the model, then wrote
`info.language` as `fr` because metadata used `detected or language`. History and `/v1` then
treated the unused hint as the spoken language.

## Decision
- When `languageHint` is `auto` and a language is requested, the job stores language as `NULL`
  and lists `language` in `ignored_controls`.
- Adapter metadata reports only a language the model actually returned.
- `/v1` and live captions use that same accepted language, so they do not fall back to the hint.

## Consequences
- A Parakeet job that asked for French no longer claims French was detected.
- Qwen3-ASR still accepts a language name and can report the request when the model returns none.
- The browser already sends `auto` for Parakeet, so the workspace path is unchanged.
