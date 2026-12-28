# ADR 0012: Overlap CLI long-file chunks the same way as server parts

Status: Accepted (2026-12-28)

## Context
The server overlaps later decode parts so a word on a cut is heard twice (ADR 0005, ADR 0006).
`stt_cli.py transcribe` still split long files at hard cuts. A word on that join could be lost
or split. The skill notes recorded a real "chunk limit" / "chunk limiting" failure at a 20 s join.

## Decision
- Later CLI chunks start the same overlap as the server (`min(2 s, half the chunk)`) before the cut
  and run through the original chunk end. The CLI keeps that formula itself so `watch_folder.py`
  can still import it without FastAPI.
- Segment times are offset by the overlapped start.
- A later chunk drops a line whose text matches an earlier kept line and whose times overlap that
  line by more than half the shorter duration.

## Consequences
- CLI uploads a little more audio at each join.
- Duplicate boundary lines from the overlap are kept once.
- `--diarize` and `batch submit` still send the whole file, so they are unchanged.
