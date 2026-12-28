# ADR 0004: Pin detected language across parts, and cancel AI on the server

Status: Accepted (2026-12-28)

## Context
Long recordings are transcribed in parts. Automatic language detection ran again on every part, so a later
part could switch language while the job still reported the first detected language. Speaker labelling also
capped ffmpeg at the transcription part size, so a recording longer than that part was labelled only at the
start. AI Cancel aborted the browser request, but the NVIDIA NIM call kept running and saved its result.

## Decision
- After the first part that detects a language, later parts of the same job reuse that language when the
  request asked for automatic detection.
- Diarization WAV decode covers the probed recording length, with the same five-second margin as before.
- `POST /api/jobs/{id}/ai/cancel` marks a running mode cancelled. A result that finishes after cancel is
  discarded and not saved. The web Cancel button calls this route, then aborts the browser request.

## Consequences
- Mixed-language recordings that change language after the first part stay on the first detected language
  unless the user picks a language. That is the intended trade for consistency.
- An in-flight NIM HTTP call still finishes, but its text is not stored after cancel.
- Translation cancel is covered in ADR 0005.
