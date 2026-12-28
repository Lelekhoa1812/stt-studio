# ADR 0006: Overlap sliced and tail parts the same way as long-file cuts

Status: Accepted (2026-12-28)

## Context
ADR 0005 overlapped later decode parts of a long recording. Two other split paths still met at a hard
timestamp: `_transcribe_slices`, used when a short probe decoded more audio than `max_audio_seconds`, and
`_transcribe_until_end`, used when the first decode filled its safety cap. A word on those cuts could still
be lost or split.

## Decision
- Later slices start up to two seconds before the previous unique window (half the part size when the part
  is shorter than four seconds), using the same `_part_overlap` rule as long-file parts.
- Tail parts after a filled decode cap seek back by that same overlap, then continue from the audio actually
  decoded.
- A later slice or tail drops a line whose text matches an earlier line and whose times overlap that earlier
  line by more than half the shorter duration.

## Consequences
- Short-probe and filled-cap jobs decode a little more audio at each cut.
- Duplicate boundary lines from the overlap are kept once.
- Long-file decode-part overlap from ADR 0005 is unchanged.
