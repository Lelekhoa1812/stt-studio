# ADR 0051: Disable model load, unload and cache delete while recording

Status: Accepted (2026-12-29)

## Context
Unload, load and a loaded model's cache delete now return 409 while a live
caption holds the model. Captions pause between requests, so that 409 does
not cover the whole recording. The workspace already locks browse and
batch submit while recording. A Playwright reproduction on 2026-12-29
found Load and warm model still enabled after Record with the microphone.

## Decision
- Pass the recording lock to the settings panel and model storage, so
  load, unload and cache delete stay disabled until recording stops.

## Consequences
- CI fails if those model actions stay enabled while recording with
  captions.
