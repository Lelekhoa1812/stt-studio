# ADR 0077: Queue submissions behind the running job

Status: accepted (2026-12-30). The user chose "queue" for backlog item R3.

## Context
The engine runs one transcription at a time on a single worker (`SerialWorker` in `backend/app.py`). Until now, the job cap
(`WHISPER_MAX_ACTIVE_JOBS`, default 1) counted queued and running jobs together, so any second submission got `429` while a
job ran. Agents, the watch folder and the OpenAI-compatible route all submit on their own schedule, so refusals would fail
often once they run alongside the web page. A batch was also refused whenever any job was active.

## Decision
- A submission queues behind the running job and returns `202` with status `queued`. The worker runs queued jobs in
  submission order.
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
- Disk: up to 10 uploads (each up to 2 GiB by default) can wait at once. This is the trade-off of the default; lower the cap
  if disk is tight.
- The queue has no priority and no cancel-all: a queued job can be cancelled with the existing cancel route, and a batch with
  its cancel route.
- The frontend does not yet show a queue position. The job list shows `queued`.
