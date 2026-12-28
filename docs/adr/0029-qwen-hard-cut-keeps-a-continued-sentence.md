# ADR 0029: Keep a Qwen sentence open across a 30-second hard cut

Status: Accepted (2026-12-28)

## Context
Qwen3-ASR returns text without timestamps, so speech is cut at pauses and at
30 seconds. A live 45-second clip was split at 25.95 s. The first caption ended
"hiring." and the next began "and the support", which invented a sentence end
in the middle of a phrase. Overlap already lets the later piece hear the cut,
and repeated words of three or more are dropped, but a continued sentence can
start with a new word.

## Decision
- When the gap to the next piece is shorter than a pause and the later caption
  starts with a lowercase letter, drop a single final period from the previous
  caption.
- Keep the period when a pause separates the pieces, or when the next caption
  starts with a capital letter.

## Consequences
- A hard-cut join no longer inserts a false sentence end in the middle of a phrase.
- Approximate times stay on each piece.
