# ADR 0061: FreeRouter as an AI provider behind a Provider description

Status: Accepted (2026-12-29)

## Context
AI summaries, action items and translation are sent to NVIDIA NIM. The endpoint, the
model chain and the key variables were fixed in `backend/nim.py`. The user approved an
opt-in FreeRouter option with the `fr-quality` and `fr-fast` aliases, and NVIDIA NIM stays
the default.

## Decision
- `nim.Provider` describes a service: endpoint, models answering in order, key variables,
  the missing-key reason and the label used in errors.
- `NVIDIA` keeps the existing endpoint (read at call time, so tests can redirect it),
  model chain and `NVIDIA_NIM_API_KEY_*` variables.
- `FREEROUTER` uses `FREEROUTER_BASE_URL` (default `http://127.0.0.1:3301/v1`), the models
  `fr-quality` then `fr-fast`, and `FREEROUTER_API_KEY`.
- `generate`, `translate` and `generate_grounded` take `provider=NVIDIA`. `send_chat` takes an
  optional `endpoint`. The NVIDIA-only `enable_thinking` switch is sent only to NVIDIA.

## Consequences
- Default behaviour is unchanged; NVIDIA tests still pass unmodified.
- The switcher setting, its API and the UI are not wired yet, so no route can pick FreeRouter
  until the next slice.
- FreeRouter keys are never printed or logged; errors name the variable at most.
