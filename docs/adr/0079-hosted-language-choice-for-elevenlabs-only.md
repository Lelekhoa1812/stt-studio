# ADR 0079: Language choice for hosted models: ElevenLabs only

Status: accepted (2026-12-30). The user chose to offer the choice for ElevenLabs only (backlog H3).

## Context
ADR 0065 records that ElevenLabs Scribe v2 honours the `language` field, and Fish Transcribe 2 Pro ignores it. Until now
every hosted model reported `languageHint: auto`, so the Language control was disabled for both.

## Decision
- ElevenLabs Scribe v2 has a language choice. Its catalog row (`backend/model_catalog.py`, from the `capabilities` override on
  its entry in `backend/cloud_speech.py`) sets `languageHint: codes`, and the web app enables the Language control.
- Fish Transcribe 2 Pro keeps `languageHint: auto`. Its Language control stays disabled with "This model detects the
  language on its own." The request does not send a language, and the job reports `language` as ignored
  (`_accept_controls`).
- The FreeRouter runtime itself is unchanged; the choice is per model.

## Evidence
- `backend/tests/test_hosted_language.py`: ElevenLabs has `codes`, Fish has `auto`; a language is kept for ElevenLabs and
  reported as ignored for Fish. The first test failed before the change.
- `frontend/tests/workflow.spec.ts` ("ElevenLabs takes a language choice and Fish Transcribe ignores it"): the Language control
  is enabled for ElevenLabs and disabled for Fish. The frontend already reads `languageHint`, so this check passed without a
  frontend change. It shows the UI matches the catalog.
- Not measured: whether ElevenLabs output improves with the language set on the real recording (the FreeRouter key is
  needed; see S0).

## Consequences
- A user who sets English for ElevenLabs gets the language sent with the request. The Fish row still ignores it.
- The hosted tests that need a key (`STT_STUDIO_REAL_HOSTED=1`) are not run here.
