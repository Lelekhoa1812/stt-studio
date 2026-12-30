# ADR 0080: Hosted requests and upload size are not shown in the panel

Status: accepted (2026-12-30). The user chose to keep the current text, with no cost line (backlog H2).

## Facts
- Hosted speech sends each 100-second piece as one request of about 3.2 MB (`backend/cloud_speech.py`, `PIECE_SECONDS`).
- A 1-hour recording makes about 36 requests and uploads about 115 MB. A 2-hour recording makes 72 requests and about 230 MB.
- The panel says each transcription sends its audio to the provider (`frontend/src/components/ConfigPanel.tsx`). It does not
  give the request count or the upload size.
- Prices are not in the repository, so no dollar cost can be stated.

## Decision
Keep the current panel text. Do not add a request count, upload size or cost line. The user made this choice after the facts
above were presented.

## Consequences
- A user who transcribes long recordings through a hosted model may not expect the request count. Revisit if the user asks
  for it, or if the provider's pricing becomes part of the app.
