# ADR 0021: Stitch Parakeet windows at the overlap midpoint

Status: Accepted (2026-12-28)

## Context
Parakeet reads long audio in two-minute windows. The adapter asked mlx-audio to merge those
windows. On a 133 s numbered-sentence clip, that merge dropped sentence 33 and stretched
sentence 32 across the cut. The same clip decoded as one piece kept all 35 sentences, and the
later window from 105 s heard sentence 33. Raising mlx-audio overlap to 20, 30 or 45 seconds
still dropped the sentence.

## Decision
- The adapter cuts Parakeet audio into 120 s windows with 15 s overlap and decodes each window
  on its own.
- A later window keeps a sentence that starts at or after the overlap midpoint. The earlier
  window keeps the sentences before that.
- mlx-audio `chunk_duration` is not used.

## Consequences
- A sentence that sits on a two-minute cut is kept when the later window heard it in full.
- Long recordings still use bounded windows.
- Cancellation still happens between windows.
