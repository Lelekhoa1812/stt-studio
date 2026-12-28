# ADR 0031: Show the token counts NVIDIA NIM returned

Status: Accepted (2026-12-28)

## Context
A live NVIDIA NIM chat reply on 2026-12-28 included `usage` with
`prompt_tokens`, `completion_tokens` and `total_tokens`. It did not include a
charge. STT Studio kept only the message text, so a finished summary,
translation or cited result showed the model name and no usage.

## Decision
- Keep those three token counts on the saved AI or translation result when NIM
  returns them.
- Show the counts under the result. Sum them across translation batches and
  grounded windows.
- Do not invent a dollar cost. Omit usage when the reply has no readable counts.

## Consequences
- A finished AI wait now shows how many tokens NIM reported.
- Older saved results without usage stay unchanged.
- A price still cannot be shown from this API.
