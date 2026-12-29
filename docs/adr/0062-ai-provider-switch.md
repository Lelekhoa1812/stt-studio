# ADR 0062: A saved switch picks the AI provider for summaries and translation

Status: Accepted (2026-12-29)

## Context
ADR 0061 added FreeRouter as a `Provider`, but nothing could choose it. The user wants an
opt-in switch with NVIDIA NIM left as the default.

## Decision
- `PUT /api/ai/provider` saves `nvidia` or `freerouter` in the settings store. Any other value is
  refused with 422. The default, when nothing is saved, is NVIDIA NIM.
- Summaries, action items, grounded modes and translation read the saved provider and use its keys,
  models and endpoint. A missing key returns 503 with that provider's own reason.
- `/api/capabilities` reports the selected provider: `provider`, `label`, `model` (its first model),
  `available` and `reason`.

## Consequences
- The choice survives a restart and applies to every AI route at once.
- Existing clients get three extra fields in `ai`; nothing is removed.
- The UI toggle is not built yet, so the switch is API-only until the next slice.
