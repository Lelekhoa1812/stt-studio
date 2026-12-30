# 0085. Say when a long recording was cut at fixed times

Date: 2026-12-31

## Status

Accepted

## Context

A long recording is split at pauses. When pause detection failed or timed out, it was split at fixed times with only
a debug log, so a word could be split without anyone knowing.

## Decision

Keep the fixed-time fallback. Log a warning, set `info.silence_fallback` on the job, show it in Word and Markdown
exports beside the damaged-recording note, and add it to the CLI record's warning. A scan that finds no pauses is not
a failure and is not flagged. The `/v1` warnings do not carry it.

## Evidence

`backend/tests/test_ffmpeg_cancel.py` (three cases) and
`backend/tests/test_transcript_features.py::test_exports_say_when_the_recording_was_cut_at_fixed_times`.
