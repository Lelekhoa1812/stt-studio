# ADR 0077: Queue submissions behind the running job

Status: accepted (2026-12-30). The user chose "queue" for backlog item R3.

## Context
The engine runs one transcription at a time on a single worker (`SerialWorker` in `backend/app.py`). Until now, the job cap
(`WHISPER_MAX_ACTIVE_JOBS`, default 1) counted queued and running jobs together, so any second submission got `429` while a
job ran. Agents, the watch folder and the OpenAI-compatible route all submit on their own schedule, so refusals would fail
often once they run alongside the web page. A batch was also refused whenever any job was active.

## Decision
- A submission queues behind the running job and returns `202` with status `queued`. The worker runs queued jobs in
  submission order, with one exception: a job whose model still has to be downloaded joins the run queue after the download
  (`start_job`, `queue_when_downloaded`), so later jobs with a model on disk go first.
- The cap still applies, but at a higher default: `WHISPER_MAX_ACTIVE_JOBS` now defaults to 10, counting queued and running
  jobs. Above the cap a submission returns `429` with the same message as before. The cap bounds disk use, because each
  queued upload is kept on disk until it runs. A user who wants strictly one job at a time can set it to 1.
- A batch needs room for all of its files under the cap, instead of being refused whenever anything is active.
- Live captions keep their rule: a job, batch or `/v1` transcription is refused with `429` while a live caption is running.
  Captions are not queued.
- The web page keeps its own single-run lock: its Transcribe button waits for that page's run, and "Engine busy" appears
  only when the cap is reached. Other clients queue behind the running job.

## Evidence
- `backend/tests/test_job_queue.py`: a second submission queues (`202`, status `queued`) and both finish, in order; the
  refusal comes only past the cap; a batch that fits waits in the queue and a batch that does not fit is refused.
  The first of these failed before the change (`429`).
- Tests that asserted the old single-job refusal now pin the cap to 1 where that is the behaviour under test:
  `test_lifecycle_regressions.py::test_second_job_is_refused_before_its_upload_is_stored` and every test in
  `test_openai_api.py` (the `client` fixture).
- The full backend suite passes (see `docs/TODO.md`).

## Consequences
- A restart marks every queued job failed, as well as the running one (`JobStore.mark_interrupted`; tested by
  `test_persistence.py::test_jobs_running_or_queued_at_restart_fail_with_the_restart_message`). With a queue, more work can be
  lost to one restart than before. Queued jobs are not resumed.
- The CLI's `--timeout` includes time spent queued, and on expiry it cancels its batch.
- The overtaking order is deliberate and tested
  (`test_model_download.py::test_a_queued_job_with_a_model_on_disk_does_not_wait_for_another_download`).
- Disk: up to 10 uploads (each up to 2 GiB by default) can wait at once. This is the trade-off of the default; lower the cap
  if disk is tight.
- The queue has no priority and no cancel-all: a queued job can be cancelled with the existing cancel route, and a batch with
  its cancel route.
- The frontend does not yet show a queue position. The job list shows `queued`.

Addendum 2026-12-30: a watched file that only waited in the queue until `--file-timeout` ran out was counted as a failed
attempt, so three busy periods marked it `failed` without it ever being transcribed. When every job of a CLI batch is
still queued at the deadline, the watcher now treats it like a busy server: it waits and records no attempt. A file that
started and overran still counts.

Addendum 2026-12-30 (architecture audit, each reproduced and then covered by a test):
- "A batch needs room under the cap" refused every batch of 11 to 25 files, even on an idle engine. The cap now applies
  only when there is other work to queue behind; an idle engine takes any batch within `WHISPER_MAX_BATCH_FILES`.
- A cancelled queued job deletes its upload at once. A `/v1` caller that disconnects while waiting gives up its place
  and upload at once. Before, both waited for the running job to end.
- `/v1` `verbose_json` carries the same warnings as a saved job, including a damaged recording; MCP `get_transcript`
  reports damage too.
- The startup sweep leaves another running server's temporary files for up to a day, not an hour.

Addendum 2026-12-30 (second round, each reproduced first):
- `GET /api/jobs/{id}?wait=` now waits on the event loop. Sixty waiters stalled an ordinary request for seven seconds.
- A refused CLI batch is not sent again until `/api/health` shows room; the server can only refuse after receiving it.
- A kept recording is moved outside the jobs lock, so a long copy does not stall the API.

Later: ADR 0086 runs waiting jobs with kept audio again after a restart.
