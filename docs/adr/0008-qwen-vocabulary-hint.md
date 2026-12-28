# ADR 0008: Pass the vocabulary hint to Qwen3-ASR

Status: Accepted (2026-12-28)

## Context
Saved terms and the per-job vocabulary hint reached faster-whisper as `initial_prompt`. The MLX adapter
deleted that prompt for every MLX model, and the catalog marked `initialPrompt` false. Installed mlx-audio
Qwen3-ASR `generate()` accepts `system_prompt` and `hotwords`, which it folds into the system prompt.
Parakeet `generate()` swallows unknown keyword arguments and does not use a prompt.

## Decision
- Qwen3-ASR advertises `initialPrompt` and receives the same hint faster-whisper already builds from the
  request and saved terms, passed as `system_prompt`.
- Parakeet still ignores `initial_prompt` and reports it in `ignored_controls`.
- Live captions and the OpenAI-compatible `prompt` field follow the same per-model rule.
- The hint is not split into a separate hotwords list, because a phrase can contain commas.

## Consequences
- Names and jargon saved in Vocabulary now reach Qwen3-ASR jobs and live captions.
- The UI shows the vocabulary hint when Qwen3-ASR is selected, and the Vocabulary panel says Qwen3-ASR takes saved terms.
- Qwen times stay approximate; this change does not add a forced aligner.
