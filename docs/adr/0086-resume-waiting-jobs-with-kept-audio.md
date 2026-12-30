# 0086. Run waiting jobs again after a restart when their recording was kept

Date: 2026-12-31

## Status

Accepted. Supersedes the restart rule of ADR 0077 for waiting jobs with kept audio. Chosen by the user.

## Context

Every queued or running job failed at a restart. A waiting job whose recording is in the audio folder has all it
needs to run.

## Decision

At startup, and only in the instance that owns the data folder, queue again each job whose status is `queued` and
whose kept recording exists. A clean stop leaves such a job queued. The batched choice is stored in the job's info
while it waits; the doubted-words choice already has a column.

A running job, and any job without a kept recording, is still marked failed. Uploads that are not kept are temporary
files that the startup sweep removes.

## Consequences

A job that crashes the server while waiting cannot loop, because it is `running` when it decodes and running jobs are
not resumed. Resumed jobs count toward the active-job cap, which they may exceed until they finish. An older server
opening the same database would mark them failed.

## Evidence

`backend/tests/test_restart_resume.py` (crash, clean stop, stored choices).
