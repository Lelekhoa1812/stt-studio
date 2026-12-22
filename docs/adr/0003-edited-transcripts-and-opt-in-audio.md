# ADR 0003: Edits live in the local database, and audio is kept only on request

Status: Accepted (2026-12-22)

## Context
Edits were held in the browser, so History, the command line and exports from the API still showed the unedited text,
and clearing browser data lost the work. History could not play anything back, because audio was always deleted. The
earlier promise was that audio is never stored.

## Decision
- An edited transcript replaces `segments` on the job. The engine's version is copied to `original_segments` on the first
  edit and can be restored. Each save may carry the `edited_at` it was based on; a mismatch is refused with `409`, and the
  person chooses which version to keep.
- Audio stays deleted by default. `keep_audio=true`, or the checkbox, stores the original upload beside the database for
  that run only. It is removed with the job, with its batch, or on its own.
- Search uses a folded text column in SQLite and a plain substring match, not a full-text index: a local history is small,
  and substring matching also works for languages written without spaces.

## Consequences
- Every client sees the same transcript. Browser storage now holds only edits that have not been saved.
- Kept audio is personal data on disk, unencrypted, readable by the current user only. The interface shows how much there is.
- Databases move to schema version 5 when first opened, and an older server refuses to open them.
