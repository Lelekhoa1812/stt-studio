# ADR 0010: Warn on missing or looped text for MLX jobs

Status: Accepted (2026-12-28)

## Context
Sparse-text and loop warnings ran only after faster-whisper jobs. Parakeet and Qwen3-ASR could
drop a stretch of speech or repeat a phrase and the finished job stayed silent, except for
Qwen's `approximate_times` label. Qwen already cuts audio with its own pause detector
(`min_silence` 500 ms, no padding). Scoring those jobs with Whisper's warning VAD would count
speech the Qwen path never sent to the model.

## Decision
- Every runtime records sparse stretches after each decoded part.
- Qwen3-ASR jobs count speech with the same pause cuts that model uses. Parakeet jobs count speech with Whisper `VadOptions()` defaults, because Parakeet transcribes the full waveform.
- Finished MLX jobs store `sparse_text` and `repeated_text` when those checks fire.
- `uncertain_language` and `doubtful_text` stay faster-whisper only, because MLX does not
  report language probability, `avg_logprob`, or `no_speech_prob`.
- Qwen jobs still carry `approximate_times`.
- The loop hint says the model can make up or loop text, without naming Whisper.

## Consequences
- A Parakeet or Qwen transcript with almost no text, or with a loop, now shows Check this
  transcript.
- Warning speech for Qwen matches the pieces the model heard.
- A second forced aligner is still out of scope; Qwen times stay approximate.
