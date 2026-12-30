# 0089. Keep the default NIM model after comparing it with the old one

Date: 2026-12-31

## Status

Accepted

## Context

ADR 0070 replaced `nvidia/nemotron-3-ultra-550b-a55b`, which returned 404 then, without a benchmark. A probe on
2026-12-31 found it answering again (one key throttled).

## Decision

Keep `qwen/qwen4-35b-a3b` as the default, with the same backup.

## Evidence

The six synthetic fixtures of `evaluation/chat_audit.py`, each model forced for every call:

| Model | Problems flagged | Translation | Calls | Wall time |
| --- | --- | --- | --- | --- |
| qwen4-35b-a3b | 0 | passed (Japanese) | 31 | 301 s |
| nemotron-3-ultra-550b-a55b | 0 on the five other modes | failed its check | 49 (retries, throttled) | 116 s, without translation |

Reports: `docs/reports/chat-audit-2026-12-31-default.md` and `chat-audit-2026-12-31-nemotron-ultra.md`.

## Consequences

The checks find invented numbers, names, owners and quotes; they do not rank quality. The times are not like for like:
the old model's run skipped translation and included fast throttled calls. One run each.
