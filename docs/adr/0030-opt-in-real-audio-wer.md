# ADR 0030: Measure real-audio WER in an opt-in local test

Status: Accepted (2026-12-28)

## Context
CI runs only the offline WER unit tests. A local measurement on 2026-12-28
found the small model at 0/17 words on a short clip and 6/146 on a 45-second
clip. No automated test transcribed real audio through `ModelManager` and
checked that word error rate.

## Decision
- Add `backend/tests/test_real_wer.py`. It synthesizes speech with macOS `say`,
  transcribes it with the cached small model through `ModelManager`, and
  asserts WER at or under 10 percent on a short clip and a 45-second clip.
- Skip the tests unless `STT_STUDIO_REAL_WHISPER=1`, `say`, `ffmpeg`, and the
  cached small model are all present.
- Keep CI offline. Do not add a job that downloads models.

## Consequences
- A local opt-in run can catch a real accuracy regression that unit tests miss.
- CI still does not measure real-audio WER.
- The check covers the small faster-whisper path only. Parakeet and Qwen stay
  on the same opt-in switch if a later measurement needs them.
