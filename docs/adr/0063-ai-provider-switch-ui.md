# ADR 0063: Choose the AI provider from the AI panel

Status: Accepted (2026-12-29)

## Context
ADR 0062 saved the provider on the engine, but only through the API. The AI panel and the
translation panel also said "NVIDIA NIM" in fixed text, which would be wrong once FreeRouter is
chosen.

## Decision
- The AI panel shows a two-option switch, NVIDIA NIM and FreeRouter. Choosing one saves it with
  `PUT /api/ai/provider`, then reads capabilities back so availability and the key reason follow it.
- The engine keeps the saved provider (`id` and `label`) from `/api/capabilities`.
- The AI panel notice, the usage line, the "Written by" line and the translation notice all name the
  active provider. With NVIDIA selected the wording is unchanged.

## Consequences
- The switch is visible only when the AI panel is wired to the engine (it is in the transcript view).
- A missing FreeRouter key shows the FreeRouter reason in the existing hint, not a NVIDIA message.
- Browser test `the AI provider switch saves FreeRouter and the panels name it` covers the save and
  the wording. The full Playwright suite passed: 304 tests.
