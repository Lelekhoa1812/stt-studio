# Security Policy

STT Studio is an early-stage local transcription prototype. It is not designed as a hardened service and should not be exposed to untrusted networks.

## Supported versions

There are no versioned releases yet. Security fixes will be made on the current development branch while the project remains active.

## Reporting a vulnerability

Please do not publish recordings, transcripts, model files, credentials, or exploit details in a public issue. Contact the repository maintainers privately with a description, affected revision, reproduction steps, and potential impact. No private reporting address is configured in this early-stage repository; if you cannot contact a maintainer privately, report only a minimal description publicly and avoid including sensitive data.

## Security and privacy notes

- The FastAPI service accepts audio on its local HTTP endpoint and stores uploads in a temporary file while processing. It removes that file when processing completes or fails. A copy of the recording is kept in the data folder only when the caller asks for it (`keep_audio`), with permissions for the current user only.
- Transcripts, edits, speaker names and AI results are stored unencrypted in the local SQLite database until you delete them. A backup file downloaded from History holds the same text, and the recordings if you include them, also unencrypted.
- The optional AI modes send transcript text, never audio, to NVIDIA NIM, and only when a mode is chosen.
- The model may be downloaded on first use; check your environment's network policy before doing so.
- The API needs a local token (`api-token` in the data folder, mode 0600; see ADR 0066). Without it every `/api` and `/v1` request gets `401`. The token does not protect against code running as the same user. Bind the API to `127.0.0.1` and do not expose it to untrusted networks.
- Transcripts, recordings and backups are stored unencrypted in the data folder, and so are voice fingerprints when speaker recognition is on. Rely on FileVault for encryption at rest.
- Treat source audio and generated transcripts as sensitive. The repository ignore rules exclude common recordings, outputs, logs, model caches, and local environments, but verify `git status` before sharing changes.
