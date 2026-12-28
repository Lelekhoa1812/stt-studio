# ADR 0035: Check vocabulary-hint WER in the opt-in local test

Status: Accepted (2026-12-29)

## Context
On the 45-second clip, small and Qwen both scored 6/146 without a hint.
With the hint `Linh, Priya, Mateo, rota`, small scored 4/146 and kept Linh,
and Qwen scored 2/146 and kept rota and Mateo. Parakeet ignores the hint
and stayed at 6/146. The opt-in WER tests always passed `initial_prompt=None`.

## Decision
- Add opt-in long-clip cases for small and Qwen that pass that hint and
  assert WER at or under 3 percent.
- The small case also asserts that Linh appears.
- Leave Parakeet on the unhinted 10 percent check.
- Keep CI offline.

## Consequences
- A local opt-in run can catch a vocabulary-hint regression on small and Qwen.
- Qwen may still write Lin for Linh; the 3 percent gate allows that.
