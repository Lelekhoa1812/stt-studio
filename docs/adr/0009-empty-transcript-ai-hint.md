# ADR 0009: Say when AI modes need transcript text

Status: Accepted (2026-12-28)

## Context
A completed job with no speech segments showed "No speech segments found" and still told the person
that AI modes would be available once the transcript was complete. The transcript was already complete;
there was simply no text to send.

## Decision
When a job is finished and the panel has no segments, the AI switcher stays disabled and the hint is
"AI modes need transcript text." The earlier wait-until-complete hint remains for jobs that are not
finished yet.

## Consequences
- An empty completed transcript no longer looks unfinished.
- Translation stays hidden until there is transcript text, because `ai.ready` still requires segments.
