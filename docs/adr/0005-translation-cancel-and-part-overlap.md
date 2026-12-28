# ADR 0005: Cancel translation on the server, and overlap long-file parts

Status: Accepted (2026-12-28)

## Context
Translation Cancel was missing: the browser waited on NVIDIA NIM and a late reply could still be saved.
Long recordings were cut into parts that met at a single timestamp, so a word on the cut could be lost
or split. ADR 0004 left translation cancel as a separate gap.

## Decision
- `POST /api/jobs/{id}/translation/cancel` with `{"language":"fr"}` marks a running translation cancelled.
  A result that finishes after cancel is discarded and not saved. The web Cancel translation button calls
  this route, then aborts the browser request.
- Later decode parts start up to two seconds before the previous cut (half the part size when the part
  is shorter than four seconds). A later part drops a line whose text matches an earlier line and whose
  times overlap that earlier line by more than half the shorter duration.

## Consequences
- An in-flight NIM HTTP call still finishes, but cancelled translation text is not stored.
- Long-file jobs decode a little more audio at each cut. Duplicate boundary lines are kept once.
- Slice and tail overlap for short probes and filled decode caps is in ADR 0006.
- Mixed-language pinning from ADR 0004 is unchanged.
