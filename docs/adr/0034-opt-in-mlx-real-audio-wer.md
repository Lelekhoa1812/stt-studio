# ADR 0034: Measure Parakeet and Qwen WER in the opt-in local test

Status: Accepted (2026-12-29)

## Context
ADR 0030 added an opt-in real-audio WER check for the cached small model.
A later measurement on the same clips found Parakeet and Qwen also at 6/146
on the 45-second clip, and 0/17 on the short clip. Those MLX paths had no
automated real-audio check.

## Decision
- Keep the same opt-in switch, synthesized clips, and 10 percent threshold.
- Add Parakeet and Qwen cases that call `ModelManager` with `runtime=mlx-audio`.
- Skip each MLX case unless `mlx-audio` and that model's cache are present.
- Keep CI offline.

## Consequences
- A local opt-in run can catch a Parakeet or Qwen accuracy regression.
- A machine without MLX still runs the small-model cases.
- CI still does not measure real-audio WER.
