# ADR 0015: Do not invent finer subtitle times for Qwen3-ASR pieces

Status: Accepted (2026-12-28)

## Context
Qwen3-ASR gives no timestamps. Each caption takes the times of the speech piece it was cut from,
and finished jobs already warn that those times are approximate. `/v1` SRT still split a long
piece into several cues and shared the piece time by character length, which looked like measured
subtitle times. `/api/live` and `/v1` verbose JSON did not say the times were approximate.

## Decision
- When times are approximate, SRT and VTT keep one cue per piece, with that piece's start and end.
  Lines may still wrap inside the cue.
- `/api/live` returns `approximate_times: true` for Qwen3-ASR.
- Live captions in the workspace say the times are approximate when that flag is set.
- `/v1` verbose JSON includes the same `approximate_times` warning as a finished job.
- Whisper cue splitting is unchanged.

## Consequences
- A Qwen subtitle file no longer claims times the model never produced.
- Clients that read `/v1` or live captions can see that the times are approximate.
