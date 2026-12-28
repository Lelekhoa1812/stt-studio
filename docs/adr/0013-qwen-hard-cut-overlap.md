# ADR 0013: Overlap Qwen3-ASR pieces that meet at a 30-second hard cut

Status: Accepted (2026-12-28)

## Context
Qwen3-ASR returns text without timestamps, so the app cuts speech at pauses and at 30 seconds.
Pause-separated pieces keep padding from taking a neighbour's speech. A 30-second hard cut still
met at an exact sample, so a word on that cut could be split or lost.

## Decision
- When the gap to the next piece is shorter than a pause (0.5 s, the VAD minimum silence), the
  later piece starts up to two seconds early, and not before the previous piece's start. Live
  Silero splits of continuous speech leave about 0.22 s, not an exact abut.
- Pause-separated pieces keep the old padding rule.
- Caption times stay on the unique speech window.
- When a later hard-cut caption starts with three or more words that end the previous caption,
  those repeated words are dropped from the later caption.

## Consequences
- A hard-cut join decodes a little more audio.
- Approximate times are unchanged.
