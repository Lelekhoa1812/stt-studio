# ADR 0067: Record the user's decisions on hosted pieces, MCP access and the diarizer

Status: Accepted (2026-12-29)

## Context
The handover left four decisions to the user (`takeover.md`, section 2). The user answered them on
2026-12-29. The diarizer also loaded `pyannote/speaker-diarization-3.1` at whatever revision Hugging Face
served, so a new upload could change what runs without anyone noticing.

## Decision
- **D1, hosted piece length: keep 100-second WAV pieces** (ADR 0064). The user had earlier chosen
  "~3-minute compressed pieces"; they then confirmed the built behaviour. Pieces fit the 4 MiB gateway
  limit without ffmpeg.
- **D2, MCP folder access: no restriction.** The user chose that the MCP server may read any absolute
  path the user can read. This is an accepted risk, recorded here, not a defect. The Dec 23 report
  describes the risk: a recording with spoken instructions could steer an agent that also has web or
  email tools. Mitigations that stay: transcripts are labelled untrusted for the agent
  (`scripts/stt_mcp.py`), the MCP server cannot delete, and the app never calls the outside AI service
  from it. The agent host must keep a human approval on outbound actions.
- **D3, local API token: a token in the data folder, pasted once in the browser** (ADR 0066).
- **D4, pyannote community-1: deferred.** The pipeline is pinned at its current revision now (below).
  The migration stays open (`takeover.md`), because it is gated on Hugging Face and needs the voice
  threshold recalibrated.

## Diarizer revision pin
- The model is loaded as `pyannote/speaker-diarization-3.1@84fd25912480287da0247647c3d2b4853cb3ee5d`.
  That is the revision cached on the verified machine (`refs/main`; the snapshot directory exists).
- `backend/diarization.py` holds `MODEL_REVISION`. `backend/diarize_cli.py` holds `CHECKPOINT`. The CLI
  cannot import backend modules (it runs in the diarizer's own Python), so
  `backend/tests/test_diarizer_pin.py` reads `CHECKPOINT` from the source and checks it equals
  `MODEL_ID@MODEL_REVISION`.
- **Not pinned:** the pipeline's own config names `pyannote/segmentation-3.0` and
  `pyannote/wespeaker-voxceleb-resnet34-LM` without a revision. Those two still float. Pinning them needs
  a patched config or a local copy, and is recorded as open in `takeover.md`.

## Consequences
- Changing the revision is a deliberate act: update both constants, re-check the model card and licence,
  and re-run the speaker tests.
- The pin does not cover the two sub-models above.
