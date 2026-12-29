# ADR 0064: Hosted speech through FreeRouter, in 100-second pieces

Status: Accepted (2026-12-29)

## Context
FreeRouter's `/v1/audio/transcriptions` serves two hosted models: `fish/transcribe-2-pro` and
`elevenlabs/scribe_v2`. The gateway returns plain text only (no timestamps), accepts explicit model
IDs, and limits uploads to 4 MiB. Long recordings cannot go up in one request.

## Decision
- `backend/cloud_speech.py` adds `FreeRouterSpeechAdapter` (runtime `freerouter-cloud`) and
  `CloudSpeechError`. `backend/runtimes.py` re-exports them.
- Audio is cut into 100-second pieces. Each piece is sent as 16 kHz 16-bit mono WAV (about 3.2 MB), so
  it stays under the upload limit without ffmpeg. Pieces are sent in order and their text is joined.
- Each piece becomes one row. Its times are approximate, the same way Qwen rows are labelled, and the
  metadata sets `approximate_times: True`.
- Empty replies add no row. Cancellation is checked before each upload.
- The key comes from `FREEROUTER_API_KEY` (environment or `.env`). A missing key raises a message that
  names the variable. A refused request reports only the HTTP status, never the key or the body.
- Hosted models have nothing to download or load, so `download` does nothing and `missing` is false.

## Consequences
- Cloud models are not in the catalog or the model switcher yet. The adapter is tested in isolation
  (`backend/tests/test_freerouter_speech.py`, 6 tests) and is not reachable from a job until that wiring
  lands.
- Timestamps are coarse (100-second rows) until the gateway returns segments.
- Uploads use the local gateway only; the key is never logged.
