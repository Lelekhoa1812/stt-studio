# ADR 0078: Speaker labels stay refused on the MLX runtime

Status: accepted (2026-12-30). The user chose to keep the refusal (backlog F4).

## Context
Speaker labels match diarization turns to segment times. The MLX runtimes do not give those times reliably for every model:
Parakeet gives sentence times, and Qwen3-ASR gives no times at all (`timedSegments` is false in
`backend/model_catalog.py`). Enabling labels there would mean running diarization after transcription and matching it to
approximate times, which the app cannot check against real meetings.

## Decision
Keep the refusal. A speaker-labels request on an MLX model returns `422` with "Speaker labels are not offered on the mlx-audio
runtime. Use a faster-whisper model." (`backend/request_checks.py`, `_require_diarization`). The web app shows the same
instruction (`frontend/tests/speakers.spec.ts`).

## Evidence
- `backend/tests/test_diarization.py` asserts the `422` and the "not offered" text.
- `frontend/tests/speakers.spec.ts` asserts the on-screen instruction.

## Consequences
- Users who need speaker labels use a faster-whisper model (small, large-v3 or turbo).
- Revisit only if an MLX model gives reliable segment times. That is measurable with the speech-set harness and a labelled
  recording.
