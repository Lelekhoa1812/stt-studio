# ADR 0019: Cancel closes the in-flight NVIDIA NIM HTTP call

Status: Accepted (2026-12-28)

## Context
AI and translation Cancel already discarded a late result. The NVIDIA NIM HTTP call still ran
until it answered or timed out, so the worker stayed busy and the service kept generating.
ADR 0004 and ADR 0005 left that in-flight call running.

## Decision
- A cancel check is passed into summary, grounded, and translation NIM calls.
- The open NIM socket is closed when cancel is requested, including while the reply headers
  have not arrived.
- The route returns `409` and does not save the result. Later keys and grounded windows are
  not tried after cancel.

## Consequences
- Cancel frees the AI worker without waiting for the NIM timeout.
- A cancelled call may still have been billed for work NVIDIA already started.
