# ADR 0007: Use the same voice detection for warnings and transcription

Status: Accepted (2026-12-28)

## Context
Sparse-text warnings measured speech with Silero settings of 500 ms silence and no padding. faster-whisper
transcription uses `VadOptions()` defaults (2000 ms silence, 400 ms padding). Batched decoding uses 160 ms
silence and a 30 s speech cap. The warning check could therefore count speech the model never heard, or
miss speech the model kept.

## Decision
- `whisper_vad_options()` returns the same settings faster-whisper uses for a normal or batched job.
- The Whisper adapter passes those options as `vad_parameters` whenever voice detection is on.
- Warning speech spans use the same options, including the batched settings when the job is batched.

## Consequences
- Warnings and transcription now agree on what counts as speech for a given job.
- Qwen3-ASR chunking still uses its own tighter pause cuts; those times stay approximate and are labelled so.
