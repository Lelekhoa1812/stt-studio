# 0087. Keep the upload when the recording cannot be kept

Date: 2026-12-31

## Status

Accepted. Chosen by the user.

## Context

With "keep the audio" on, a failed move into the audio folder (full disk, permissions) let the job run and then
deleted the upload, the only copy the engine had.

## Decision

Still transcribe. Rename the upload to `stt-unkept-<job id>.<ext>` in the system temporary folder, which the startup
sweep does not match, log its full path, and name the file in `info.audio.reason`. The API still returns no absolute
path.

## Consequences

The file stays until someone removes it or macOS clears its temporary folder, so the message says to copy it soon.

## Evidence

`backend/tests/test_restart_resume.py::test_an_upload_that_could_not_be_kept_is_left_on_disk`.

## Addendum (2026-12-31)

Deleting the job (one, several, or its batch) also deletes the set-aside upload, so that delete means the same for every
recording. Chosen by the user. Evidence: `test_deleting_a_job_also_deletes_the_copy_that_could_not_be_kept`.
