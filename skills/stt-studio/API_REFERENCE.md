# STT Studio API reference

Local HTTP API for STT Studio. Base URL `http://127.0.0.1:8765`. JSON in, JSON out, except
media uploads (multipart) and exports (file download).

The server accepts loopback clients only. Non-loopback peers, non-loopback `Host` headers, and
mutating requests with a non-local `Origin` are rejected with `403`.

Every `/api` and `/v1` request also needs the local API token, or it is refused with `401`. Send it
as `Authorization: Bearer <token>`. The token is created once in the data folder as `api-token`
(owner-only, mode 0600). Read it there, or from `STT_STUDIO_TOKEN`. Browsers paste it once through
`POST /api/session` and then hold an HttpOnly cookie. Only `GET /api/session` and
`POST /api/session` are open to callers without the token. Do not expose the port.

## Contents

- [Start the server](#start-the-server)
- [GET /api/health](#get-apihealth)
- [GET /api/session](#get-apisession)
- [POST /api/session](#post-apisession)
- [GET /api/session/token](#get-apisessiontoken)
- [GET /api/capabilities](#get-apicapabilities)
- [GET /api/models](#get-apimodels)
- [POST /api/models/load](#post-apimodelsload)
- [POST /api/models/unload](#post-apimodelsunload)
- [GET /api/models/cache](#get-apimodelscache)
- [DELETE /api/models/cache/{model_id}](#delete-apimodelscachemodel_id)
- [POST /api/probe](#post-apiprobe)
- [POST /api/jobs](#post-apijobs)
- [GET /api/jobs](#get-apijobs)
- [GET /api/jobs/{job_id}](#get-apijobsjob_id)
- [POST /api/jobs/{job_id}/cancel](#post-apijobsjob_idcancel)
- [PUT /api/ai/provider](#put-apiai_provider)
- [POST /api/jobs/{job_id}/ai](#post-apijobsjob_idai)
- [POST /api/jobs/{job_id}/ai/cancel](#post-apijobsjob_idaicancel)
- [POST /api/jobs/{job_id}/translation](#post-apijobsjob_idtranslation)
- [POST /api/jobs/{job_id}/translation/cancel](#post-apijobsjob_idtranslationcancel)
- [GET /api/jobs/{job_id}/export](#get-apijobsjob_idexport)
- [DELETE /api/jobs/{job_id}](#delete-apijobsjob_id)
- [POST /api/batches](#post-apibatches)
- [GET /api/batches](#get-apibatches)
- [GET /api/batches/{batch_id}](#get-apibatchesbatch_id)
- [POST /api/batches/{batch_id}/cancel](#post-apibatchesbatch_idcancel)
- [GET /api/batches/{batch_id}/export](#get-apibatchesbatch_idexport)
- [DELETE /api/batches/{batch_id}](#delete-apibatchesbatch_id)
- [GET /api/storage](#get-apistorage)
- [History, vocabulary, live captions and OpenAI-compatible routes](#history-vocabulary-live-captions-and-openai-compatible-routes)
- [Data shapes](#data-shapes)
- [Errors](#errors)
- [Environment variables](#environment-variables)
- [Command-line client](#command-line-client)

## Start the server

```sh
backend/.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --timeout-graceful-shutdown 5
```

`./scripts/dev.sh` starts this backend plus the Vite UI. `ffmpeg` and `ffprobe` are required.

## GET /api/health

```json
{"status": "ok", "active_jobs": 0, "loaded_models": 0}
```

`active_jobs` counts queued and running jobs. `loaded_models` counts resident models.

## GET /api/session

Open to any local caller. Says whether the caller holds the token, so a client can ask before it sends work.

```json
{"authorised": true}
```

## POST /api/session

Open. Pastes the token once. A wrong token gets `401` and no cookie. The right one gets `200` and
an `HttpOnly`, `SameSite=Strict` cookie named `stt_token`, which the browser then sends on every request.

```json
{"token": "<api-token>"}
```

## GET /api/session/token

Needs the token (header or cookie). Returns it for Settings, so it can be copied to another client.

```json
{"token": "<api-token>"}
```

To change the token, stop the engine, delete `api-token` in the data folder, and start again.
Every browser and script then needs the new token.

## GET /api/capabilities

Everything an agent needs to plan work. Values come from the running server, so read them
rather than hard-coding limits.

```json
{
  "service": "stt-studio",
  "api_version": "1.0.0",
  "default_model": "small",
  "compute_types": ["float16", "float32", "int8", "int8_float16"],
  "runtimes": ["faster-whisper", "mlx-audio"],
  "runtime_capabilities": {
    "faster-whisper": {"computeTypes": true, "beamSize": true, "vad": true,
                        "initialPrompt": true, "languageHint": "codes", "timedSegments": true},
    "mlx-audio": {"computeTypes": false, "beamSize": false, "vad": false,
                   "initialPrompt": false, "languageHint": "auto", "timedSegments": false}
  },
  "accepted_extensions": ["wav", "mp3", "m4a", "aac", "flac", "ogg", "opus", "wma",
                           "mp4", "m4v", "mov", "mkv", "webm"],
  "accepts_any_ffmpeg_decodable_media": true,
  "diarization": {"available": true, "model": "pyannote/speaker-diarization-3.1", "license": "MIT", "reason": null},
  "ai": {"available": false, "model": "qwen/qwen4-35b-a3b", "modes": ["summary", "action_items"],
         "reason": "AI modes need an NVIDIA NIM key. Add NVIDIA_NIM_API_KEY_1 to .env or the environment to turn them on."},
  "export_formats": ["txt", "srt", "vtt", "json", "md", "docx"],
  "batch_export_formats": ["txt", "json"],
  "limits": {
    "max_upload_bytes": 2147483648,
    "max_batch_files": 25,
    "max_batch_upload_bytes": 8589934592,
    "max_audio_seconds": 7200.0,
    "max_active_jobs": 10,
    "max_language_length": 20,
    "beam_size": [1, 20]
  },
  "notes": ["..."],
  "endpoints": [{"method": "GET", "path": "/api/health", "purpose": "..."}]
}
```

`accepted_extensions` is advisory. Any container ffmpeg can decode is accepted; an undecodable
file fails at probe/transcription time with `422`.

## GET /api/models

Runnable presets, cache state and loaded models.

```json
{
  "default_model": "small",
  "compute_types": ["float16", "float32", "int8", "int8_float16"],
  "models": [{"id": "...", "name": "...", "runtime": "faster-whisper", "supported": true,
              "repository": "Systran/faster-whisper-small", "cached": true, "...": "..."}],
  "cached_models": ["models--Systran--faster-whisper-small"],
  "loaded_models": [{"model": "small", "compute_type": "int8", "runtime": "faster-whisper"}],
  "runtimes": ["faster-whisper", "mlx-audio"],
  "runtime_capabilities": {"...": "..."},
  "custom_model_runtime": "CTranslate2 / faster-whisper",
  "custom_model_help": "Custom Hugging Face repositories must contain a compatible CTranslate2 Whisper model."
}
```

Only entries with `supported: true` for an installed runtime are listed. A custom
`owner/model` must contain CTranslate2 weights.

Each entry also carries:

- `size`: the approximate download size, a string such as `"≈ 480 MB"`, or `null`. It comes from the catalog's `downloadSize`.
- `controls`: which request fields its runtime applies: `language`, `vad`, `beamSize`, `initialPrompt`, `wordTimestamps`, `diarization`, `hotwords`, `translation`. Qwen3-ASR overrides the MLX runtime default and sets `initialPrompt` true.
- `emits`: which outputs it produces: `segments`, `wordTimestamps`, `detectedLanguage`.
- `cancellation`: `true` when a running job can stop inside generation (faster-whisper stops between segments; MLX stops between Parakeet windows or Qwen3-ASR pieces).

Candidate families without a runnable adapter report every control and `cancellation` as `false`. See [capability metadata](../../models/README.md#capability-metadata).

## POST /api/models/load

JSON body:

```json
{"model": "small", "compute_type": "int8", "runtime": "faster-whisper"}
```

`runtime` is optional for built-in presets. Downloads the model if it is not cached, loads it,
and runs a one-second silent warmup. Returns `{"model", "compute_type", "loaded": true,
"runtime", "warmup": "complete", "device"}`. A failed download or load returns `503`. The call
can take minutes on a cold model and runs in the worker thread pool, so health checks stay
responsive. `409` if a job or a live caption is running.

## POST /api/models/unload

No body. Releases resident models, runs garbage collection, and clears the MLX cache when that
runtime was used.

```json
{"unloaded": [{"model": "tiny", "compute_type": "int8", "runtime": "faster-whisper"}],
 "loaded_models": []}
```

`409` if a job or a live caption is running. Model swaps release the previous model automatically.

## GET /api/models/cache

Every catalog entry, whether its weights are cached, and the bytes its folder uses on disk.

```json
{"models": [{"id": "small", "cached": true, "sizeBytes": 487123456},
            {"id": "tiny", "cached": false, "sizeBytes": null}]}
```

`cached` is true when the snapshot holds weights. `sizeBytes` is `null` when nothing is stored.

## DELETE /api/models/cache/{model_id}

Deletes one catalog model's cache folder and unloads it if it is resident. Other models are never touched.
Catalog ids that contain a slash (MLX repositories) work in the path unchanged.

```json
{"id": "small", "deleted": true, "freedBytes": 487123456}
```

`deleted` is `false` when nothing was cached. Errors: `404` for an id outside the catalog; `409` while a job is
queued or running for that model, while that model is loaded and a job or live caption is running, or while a
model is being loaded; `422` if the folder would resolve outside the model cache.

## POST /api/probe

`multipart/form-data` with one field, `file`. Streams the upload to a temporary file, runs
ffprobe, and deletes it. Bounded by `max_upload_bytes`.

```json
{
  "container": "mov,mp4,m4a,3gp,3g2,mj2",
  "duration_seconds": 45.914014,
  "has_audio": true,
  "has_video": true,
  "streams": [
    {"index": 0, "type": "video", "codec": "mpeg4", "width": 640, "height": 360, "duration_seconds": 45.88},
    {"index": 1, "type": "audio", "codec": "aac", "channels": 1, "sample_rate": 22050.0, "duration_seconds": 45.914014}
  ],
  "filename": "talk.mp4",
  "max_audio_seconds": 7200.0,
  "exceeds_audio_limit": false,
  "transcribable": true
}
```

When `transcribable` is false, `reason` explains why:

- no audio track — `"The file has no audio track to transcribe."`
- longer than one decode part — `"This file is longer than max_audio_seconds. The server will process it in parts."` Later parts overlap the previous cut so a word on the boundary is kept.

`422` when the file is empty or ffprobe cannot read it.

## POST /api/jobs

`multipart/form-data`:

| Field | Type | Default | Notes |
| --- | --- | --- | --- |
| `file` | file | required | Audio or video; ffmpeg extracts the audio |
| `model` | string | `small` | Preset, Hugging Face `owner/model`, or a hosted speech model: `fish/transcribe-2-pro` or `elevenlabs/scribe_v2` (sends the job's audio to FreeRouter; needs `FREEROUTER_API_KEY`; times are approximate, one per piece of up to 100 seconds, ended at a quiet point; refused for live captions) |
| `runtime` | string | inferred | `faster-whisper` or `mlx-audio` |
| `compute_type` | string | `int8` | `int8`, `int8_float16`, `float16`, `float32` |
| `language` | string | auto | Code such as `en`; max 20 characters |
| `beam_size` | int | `5` | 1–20 |
| `vad_filter` | bool | `true` | Voice-activity filtering |
| `initial_prompt` | string | empty | Vocabulary hint (names, jargon) |
| `diarize` | bool | `false` | Add anonymous speaker labels (local pyannote). Refused with `422` when unavailable, or on the `mlx-audio` runtime |
| `task` | string | `transcribe` | `translate` writes English text. Refused with `422` when the model cannot translate |
| `keep_audio` | bool | `false` | Store the original file with the job until it is deleted, whether the job completes, fails or is cancelled |

`202` response: `{"id": "<uuid>", "status": "queued", "ignored_controls": []}`. A file with no audio track is refused with `422` and `The file has no audio track to transcribe.` before the job is queued.

`ignored_controls` lists, by request field name, the controls the model accepted but cannot apply: `beam_size` (any value other than 5), `vad_filter` (when true), `initial_prompt` (when non-empty), `language` (when the model is auto-detect only), `batched` and `mark_unsure`. Parakeet ignores those when they are requested. Qwen3-ASR applies `initial_prompt` as its system prompt and still ignores beam size, VAD, batched mode and `mark_unsure`. The same list appears on every job object, including batch files. Unused beam size, VAD, prompt and language are stored as `NULL`; ignored `mark_unsure` is stored as false.

Jobs run one at a time. A later job or batch queues (`202`, status `queued`). `429` comes only when
queued plus running jobs would exceed `max_active_jobs` (default 10); a batch queued behind other work needs room for all its
files. A job whose model still has to be downloaded joins the run queue after the download, so a later
job with its model on disk can run first. A job, rerun or batch also returns `429` while a live caption
is running. Uploads are
capped at `max_upload_bytes` plus a 1 MiB multipart allowance, enforced before parsing from both
`Content-Length` and streamed chunks. The file count is checked after the body is accepted.

## GET /api/jobs/{job_id}

Query `wait`: seconds to long-poll, `0`–`60`, default `0`. The request returns as soon as the
job reaches `completed`, `failed` or `cancelled`, or when the wait expires.

```json
{
  "id": "3ac69a80-3b6e-4e39-a223-2b1f77ebfae5",
  "status": "completed",
  "created_at": 1795146532.5,
  "model": "tiny",
  "runtime": "faster-whisper",
  "compute_type": "int8",
  "language": null,
  "beam_size": 5,
  "vad_filter": true,
  "segments": [{"start": 0.0, "end": 2.24, "text": "Welcome to STT Studio.", "avg_logprob": -0.2, "no_speech_prob": 0.01}],
  "info": {"language": "en", "language_probability": 0.99, "duration": 45.9},
  "error": null,
  "progress": 100.0,
  "cancel_requested": false,
  "filename": "talk.mp4",
  "batch_id": null,
  "diarize": false,
  "task": "transcribe",
  "edited_at": null,
  "has_audio": false,
  "speaker_names": {},
  "ai_results": [],
  "ai_running": [],
  "ignored_controls": []
}
```

`ai_results` lists the stored [AI modes](#post-apijobsjob_idai) for the job, one entry per mode (`[]` until one is run). `ai_running` lists the modes still in flight for that job, including `translation:<code>` while a translation is running. `GET /api/jobs` omits both.

Statuses: `queued`, `running`, `completed`, `failed`, `cancelled`. `segments` grows while a job
runs (a cancelled job keeps what it produced). Finished jobs stay available until deleted, including
after a server restart, with the same `id`. A job that was `queued` or `running` when the server stopped
returns `failed` with `error: "Interrupted by a server restart"`. `progress` is a measured percentage for
faster-whisper, or `null` when the runtime cannot report it. `error` is a readable message.

`edited_at` is the time of the last saved edit, or `null` when `segments` is the engine's own transcript.

## PUT /api/jobs/{job_id}/segments

Body `{"segments": [{"start", "end", "text", "speaker"?}], "base_edited_at": null}`. Saves an edited transcript of a
completed or cancelled job and returns the job. The engine's original is kept from the first edit. Send the `edited_at`
you last read as `base_edited_at`: if another client saved since, the answer is `409` and nothing changes. Leave it out
to overwrite. `422` when a segment ends before it starts.

## POST /api/jobs/{job_id}/restore

No body. Drops the edits and returns the job with its original segments. `409` when there are none.

## GET and DELETE /api/jobs/{job_id}/audio

`GET` returns the recording kept with `keep_audio=true` and supports `Range`. `DELETE` (`409` while the job runs) removes it and keeps the
transcript. Both answer `404` when nothing is kept.

## POST /api/render

Body `{"format": "docx", "title": "Planning", "segments": [...]}`. Returns the segments in that export format without
storing them. Add `"cancelled": true` when they come from a cancelled job.

## POST /api/jobs/{job_id}/cancel

No body. A queued job becomes `cancelled` immediately. A running job sets `cancel_requested`.
Audio inspection, the pause scan, and ffmpeg decode stop at once. faster-whisper then stops
between segments. Partial segments are kept. Returns the job object. `409` if it has already
finished, `404` if unknown.

The MLX runtime stops between Parakeet windows or Qwen3-ASR pieces, not inside one. Speaker-label audio preparation stops at once. The labeller stops within about a second.

## PUT /api/ai/provider

Chooses the provider for the AI modes and translation: `nvidia` (NVIDIA NIM, the default) or `freerouter`
(FreeRouter's `fr-quality`, with `fr-fast` as a fallback; needs `FREEROUTER_API_KEY`). Request body:
`{"provider": "freerouter"}`. The choice is saved and survives a restart. The response is the same
`availability` object as `capabilities.ai`, so `available` and `reason` show whether the chosen provider can run.
An unknown provider returns `422`. The AI modes still send transcript text only, to whichever provider is chosen.

## POST /api/jobs/{job_id}/ai

Optional. Runs one AI mode on a finished transcript through NVIDIA NIM. This is the only endpoint
that sends transcript text to a hosted service, and it runs only when called. (Jobs that name a hosted speech
model send their audio to FreeRouter; see `POST /api/jobs`.) Check
`GET /api/capabilities` → `ai` first: `available` is false, with a `reason`, when no key is set.

Request body (JSON):

```json
{"mode": "summary", "segments": [{"speaker": "Speaker 1", "text": "We agreed to ship the beta on Friday."}]}
```

- `mode` is `summary` (one overview sentence and 5 to 8 bullets) or `action_items` (owner if the
  transcript names one, the task, and the due date only if it is stated). Any other value is `422`.
  The quote-checked modes `summary_cited`, `action_items_cited` and `speaker_names` return JSON `items`
  (`statement` or `task`/`owner`/`due`, or `label`/`name`; plus `quote`, `segment_id`, `start`, `speaker`) and a
  `dropped` count. An item is kept only when its quote is found word for word in the cited segment(s). Send `start`
  on each segment to get timestamps. Transcripts over about 290k characters get `422` for these modes; a repeat
  call while one runs is `409`.
- `POST /api/jobs/{id}/speaker-log` with `{"events": [{"t": 12.5, "name": "Priya", "active": true}]}` (a meeting bot's speaking log,
  seconds from the start of the recording) returns `{"suggestions": {"Speaker 1": "Priya"}}` and saves nothing. A label is
  named only when one participant holds at least 60% of its overlapped time and 3 s; ties and weak evidence get no name.
- `PUT /api/jobs/{id}/speaker-names` with `{"names": {"Speaker 1": "Priya"}}` stores names and replaces every earlier one; the job JSON carries `speaker_names`. `PATCH` with the same body changes only
  the labels sent, and `""` removes one, so two clients can name different speakers.
- `segments` is optional. Send it to use the transcript as the user sees it, with edits and speaker
  names. Omit it to use the job's stored segments. Each item needs `text`; `speaker` is optional.

Only transcript text is sent: no timestamps, audio, file names or job ids. The prompt tells the model
to use only the transcript and to say so when the transcript does not contain the answer. The model is
`qwen/qwen4-35b-a3b` (text, OpenAI-compatible chat completions), with one backup model on the same
service. `model` in the response names the one that answered.

Response `200`:

```json
{"mode": "summary", "text": "Overview: the team agreed on a Friday beta.\n- Beta ships on Friday\n- ...",
 "model": "qwen/qwen4-35b-a3b", "created_at": 1795146600.12,
 "usage": {"prompt_tokens": 23, "completion_tokens": 2, "total_tokens": 25}}
```

The result is stored in the job's `ai_results`. A repeat request for the same mode replaces the stored
result for that mode. Stored results survive a server restart and are deleted with the job.
`usage` is present only when NVIDIA NIM returned readable token counts. It is omitted when the reply
had none. The counts are not a price.

## POST /api/jobs/{job_id}/ai/cancel

Stops a running AI mode for this job. Body: `{"mode": "summary"}` (same mode names as `/ai`).
Returns `{"id", "mode", "cancelled": true}`. `409` if that mode is not running, `404` if the job is unknown.
Cancel closes the in-flight NIM HTTP call. A NIM reply that arrives after cancel is discarded and not saved.

Behaviour and limits:

- The job must be `completed` or `cancelled`. The transcript text must be non-empty and at most 150,000
  characters, counted after speaker labels are added.
- Each model call has a 120-second timeout, and the whole request stops after 240 seconds (600 for the quote-checked
  modes). A retired model, a timeout or an unusable answer moves to the next model. Keys are tried in order
  (`NVIDIA_NIM_API_KEY_1` to `_9`, from the environment or `.env`), and a `401`, `403`, `429` or `5xx`
  moves on to the next key. Other refusals (for example `400`) are not retried.
- Keys are never returned, logged or stored, and error bodies do not contain them, the request URL, or
  local paths. Log lines name the variable, never its value, and never contain transcript text.

| Code | When |
| --- | --- |
| `404` | Unknown job id |
| `409` | The job is queued or running, or failed (only completed or cancelled jobs have a transcript) |
| `422` | Unknown `mode`, empty transcript, or transcript over 150,000 characters (the detail says so) |
| `502` | NVIDIA NIM refused every configured key, returned an error, or could not be reached (no key or URL in the detail) |
| `503` | No `NVIDIA_NIM_API_KEY_*` is configured; the detail names the variable |

## POST /api/jobs/{job_id}/translation

Translates a finished transcript line by line. Body: `{"language": "fr"}`. Only transcript text goes to
NVIDIA NIM. The result is stored in `ai_results` as `mode: "translation"` for that language.
When NIM returns readable token counts, the result includes `usage` with those counts summed across batches.

| Code | When |
| --- | --- |
| `404` | Unknown job id |
| `409` | The job is not finished, or this language is already being translated |
| `422` | Unknown language, empty transcript, or transcript over the character limit |
| `502` | NVIDIA NIM refused, timed out or returned an unusable reply |
| `503` | No NVIDIA NIM key is configured |

## POST /api/jobs/{job_id}/translation/cancel

Stops a running translation for this job. Body: `{"language": "fr"}`.
Returns `{"id", "language", "cancelled": true}`. `409` if that language is not being translated, `404` if
the job is unknown. Cancel closes the in-flight NIM HTTP call. A NIM reply that arrives after cancel is
discarded and not saved.

## GET /api/jobs/{job_id}/export

Query `format`: `txt` (default), `srt`, `vtt`, `json`, `md`, `docx`. Saved speaker names replace the labels; add
`speaker_names=false` to keep `Speaker 1`.

- For a cancelled job, `md` and `docx` say that the transcript may be incomplete.
- `200` with `Content-Disposition: attachment`. `filename*` holds the upload's name in any script; `filename` is an ASCII version of it.
- `409` while queued/running, or if the job failed.
- `422` for an unknown format.
- `404` for an unknown job.

A cancelled job exports its partial transcript.

## DELETE /api/jobs/{job_id}

No body. Deletes a finished job (`completed`, `failed` or `cancelled`) and its stored transcript.
Returns `{"id": "<uuid>", "deleted": true}`. `409` while the job is `queued` or `running`; `404` if
unknown or already deleted. If the job belongs to a batch, the batch keeps its record and the job is
removed from it, so the batch's `total`, `jobs` and export no longer include that file.

## POST /api/batches

`multipart/form-data` with repeated `files` fields (1–25) plus the same model fields as
`/api/jobs`. Files run one after another in submission order on the single worker.

`202` returns the batch summary (see below). `429` if the queue has no room for all the files or a live caption is running,
`422` for no files, too many files, invalid settings, or any file with no audio track (nothing is queued). The combined upload is capped at
`max_batch_upload_bytes` plus the multipart allowance.

## GET /api/batches

Stored batches, newest first, paginated like `GET /api/jobs`: `limit` (1–200, default 50) and `offset` (default 0).
Each item has the batch summary fields, but its files carry no `segments` or `ai_results`. Read
`GET /api/batches/{batch_id}` for per-file detail. Out-of-range values return `422`.

```json
{"batches": [{"id": "c7933540-...", "created_at": 1795146532.5, "total": 1,
              "counts": {"queued": 0, "running": 0, "completed": 1, "failed": 0, "cancelled": 0},
              "done": true, "jobs": [{"id": "...", "filename": "talk.mp4", "status": "completed"}]}],
 "total": 1, "limit": 50, "offset": 0}
```

## GET /api/batches/{batch_id}

```json
{
  "id": "c7933540-9194-4c88-9d35-5b29295c47be",
  "created_at": 1795146532.5,
  "total": 1,
  "counts": {"queued": 0, "running": 0, "completed": 1, "failed": 0, "cancelled": 0},
  "done": true,
  "jobs": [{"...": "job objects, in submission order"}]
}
```

`done` is true when every job is terminal.

## POST /api/batches/{batch_id}/cancel

No body. Cancels queued jobs immediately and asks the running job to stop. Returns the summary.
`404` if unknown.

## GET /api/batches/{batch_id}/export

Query `format`: `json` (default), `txt`, `md` or `docx`. Requires every file to be finished (`409` otherwise);
`422` for an unknown format.

`txt` writes one headed section per file:

```text
== talk.mp4 (completed) ==
Welcome to STT Studio.
...
```

`json`:

```json
{
  "format": "stt-studio-batch-results",
  "version": 1,
  "batch_id": "c7933540-...",
  "exported_at": "2026-11-20T03:48:57.363978+00:00",
  "files": [
    {"filename": "talk.mp4", "status": "completed", "error": null,
     "info": {"language": "en", "duration": 45.9},
     "segments": [{"start": 0.0, "end": 2.24, "text": "Welcome to STT Studio."}]}
  ]
}
```

## DELETE /api/batches/{batch_id}

No body. Deletes a finished batch, its record and all of its jobs. Returns
`{"id", "deleted": true, "jobs_deleted": n}`. `409` while any file in the batch is `queued` or `running`
(cancel the batch and wait first); `404` if unknown.

## GET /api/jobs

Lists stored jobs, newest first, as metadata only (no `segments`; fetch a transcript with
`GET /api/jobs/{job_id}`). Query: `limit` (1–200, default 50) and `offset` (default 0). Out-of-range values
return `422`. `q` (up to 200 characters) searches file names, speaker names and transcript text, ignoring case and
accents; each result then carries `match: {"start", "text"}` for the first matching line, or `null`.

```json
{"jobs": [{"id": "...", "status": "completed", "created_at": 1795146532.5, "model": "tiny",
           "runtime": "faster-whisper", "compute_type": "int8", "language": null, "beam_size": 5,
           "vad_filter": true, "info": {"language": "en", "language_probability": 0.99, "duration": 45.9},
           "error": null, "progress": 100.0, "cancel_requested": false, "filename": "talk.mp4",
           "batch_id": null, "diarize": false}],
 "total": 1, "limit": 50, "offset": 0}
```

## GET /api/storage

Where results are kept and how much space they take.

```json
{"data_dir": "data", "jobs": 12, "batches": 2, "bytes": 3145728, "audio_files": 0, "audio_bytes": 0, "free_bytes": 250000000000}
```

`data_dir` is the folder name only (relative to the repository when it is inside it, otherwise the
last path component). It is never an absolute path. `bytes` counts the SQLite database and its WAL and
SHM files; kept audio is counted separately. `free_bytes` is the free space on that disk (`null` if unknown). Set the folder with `WHISPER_DATA_DIR`; the default is `data/` in the repository.

## History, vocabulary, live captions and OpenAI-compatible routes

These routes are listed by `GET /api/capabilities`. They stay on this Mac.

### POST /api/jobs/{job_id}/rerun

Transcribe a kept recording again as a new job. The old transcript stays. Optional multipart fields match `POST /api/jobs`; omitted fields keep the first job's settings. `202` with the new job id. `404` if the job is unknown. `422` if the recording was not kept.

### Tags, folders and import

- `GET /api/tags` returns `{"tags": [{"tag", "count"}, ...]}`. `GET /api/jobs?tag=` filters History.
- `PUT /api/jobs/{job_id}/tags` with `{"tags": ["Clients"]}` replaces that job's tags. Tags are trimmed, empty values dropped, and a tag longer than 40 characters is `422`.
- `GET /api/folders` returns `{"folders": [{"folder", "count"}, ...]}`. `GET /api/jobs?folder=` filters History, including subfolders.
- `POST /api/jobs/folder` with `{"ids": ["…"], "folder": "Clients/Acme"}` files transcripts. `"folder": null` takes them out. Unknown ids are skipped.
- `POST /api/folders/rename` with `{"folder": "Clients", "to": "Customers"}` renames a folder and everything under it.
- `POST /api/import` accepts multipart `file` (`.srt`, `.vtt` or `.txt`) and optional `folder`. `201` with the new finished job. Nothing is transcribed.

### Settings, backup and restore

- `GET /api/settings` returns `{"audio_retention_days": N or null}`. `?preview_days=N` adds `would_delete`.
- `PUT /api/settings` with `{"audio_retention_days": N or null}` sets how long kept recordings stay. Transcripts are not deleted. `0` is refused.
- `GET /api/backup` downloads History as a zip. `?include_audio=true` adds kept recordings. Voice fingerprints are never included.
- `POST /api/restore` accepts multipart `file` of a backup zip and adds jobs that are not already in History.

### Vocabulary

- `GET /api/vocabulary` returns `{"terms": [...], "replacements": [{"from", "to"}, ...]}`.
- `PUT /api/vocabulary` replaces both lists. Terms are a hint for later faster-whisper and Qwen3-ASR jobs and live captions. Parakeet ignores them. Replacements are applied to the finished text. They match whole words in spaced scripts, including Korean, and keep a Korean particle after the word. Japanese, Chinese and Thai match inside a longer run of text. Each term or side is 1–80 characters, at most 200 of each. A bad value is `422`.

### Known speakers

Recognition is off by default. Fingerprints stay in the local database and are never returned.

- `GET /api/known-speakers` returns `{"enabled", "limit", "speakers": [{"id", "name"}, ...]}`.
- `PUT /api/known-speakers/enabled` with `{"enabled": true|false}`. Turning it off deletes every saved fingerprint.
- `POST /api/known-speakers` with `{"job_id", "label", "name"}` remembers a voice from a diarized job. `409` if recognition is off or the list is full.
- `PATCH /api/known-speakers/{speaker_id}` with `{"name"}` renames a saved voice.
- `DELETE /api/known-speakers/{speaker_id}` forgets one voice. `DELETE /api/known-speakers` forgets every voice.
- `GET /api/jobs/{job_id}/voices` returns `{"enabled", "labels"}` for labels that can be remembered.

### POST /api/live

Multipart `file` plus optional `model`, `compute_type`, `runtime` and `language`. Returns `{"segments": [{"start","end","text"}], "language"}` and saves nothing. Saved terms are hinted to faster-whisper and Qwen3-ASR, and saved fixes rewrite the caption text. Qwen3-ASR also returns `"approximate_times": true`, and the workspace live captions say those times are approximate. At most 60 seconds and 4 MiB. `429` while a job or another caption is running. `422` for a longer clip or an unknown model. `413` over the byte cap.

### OpenAI-compatible routes

These wait for the result and save nothing. Only downloaded models are used; a missing model is `503` and does not start a download.

- `POST /v1/audio/transcriptions` — multipart `file` and `model`. Optional `language`, `prompt`, `temperature`, `response_format` (`json`, `text`, `srt`, `vtt`, `verbose_json`) and word timestamps. Default JSON is `{"text": "..."}`. Qwen3-ASR `verbose_json` includes the `approximate_times` warning, and its SRT/VTT keep one cue per speech piece. `verbose_json` lists doubts about the transcript (damaged recording, speech with little text, approximate times) in `warnings`; the other formats have no place for them.
- `POST /v1/audio/translations` — same shape, English text.
- `GET /v1/models` — `{"data": [{"id"}, ...]}` of downloaded models, including the `whisper-1` alias when `small` is cached.
- `GET /v1/models/{model_id}` — one of those entries by name (MLX ids contain a slash), or `404` `model_not_found`.

Errors on `/v1` use `{"error": {"message", "type", "param"}}`. A busy engine, including a live caption in progress, is `429` with `rate_limit_error`.

## Speaker labels (`diarize`)

Set `diarize=true` on `POST /api/jobs` or `POST /api/batches`. Labelling runs locally after
transcription, with the pyannote `speaker-diarization-3.1` model (MIT on its card). The pipeline also loads `pyannote/wespeaker-voxceleb-resnet34-LM`, which is CC-BY-4.0 and needs attribution.

- **Availability:** `GET /api/capabilities` returns `diarization: {available, model, license, reason}`.
  A request with `diarize=true` is refused with `422` and the same `reason` when it is unavailable. It is also refused for the `mlx-audio` runtime.
- **Requirements:** the diarizer environment (`scripts/setup-diarizer.sh`) and `HF_TOKEN` in the
  project's `.env` or the server environment. The token's account must have accepted the model terms
  (`pyannote/speaker-diarization-3.1` and `pyannote/segmentation-3.0`). If Hugging Face refuses the gated
  repositories, the failure `reason` says so and names those two repositories; accept them with the account
  that owns the token, then run again.
- **Isolation:** the diarizer child process receives an allowlisted environment only (`PATH`, `HOME`, `TMPDIR`, locale,
  `HF_HOME`/`HF_HUB_CACHE`, `PYTHONPATH`, the threshold, and `HF_TOKEN`). Backend secrets such as `NVIDIA_NIM_API_KEY_*` are not passed to it.
  Failure reasons keep only the last line of diarizer output, with local paths and the token removed.
- **Result:** each segment takes the speaker who talks longest inside it, with labels `Speaker 1`,
  `Speaker 2`, ... in order of first turn. The job's `info.diarization` reports
  `{"model", "license", "status", "speakers"}`; a failure has `"status": "failed"` and a `reason`
  with no local paths. A cancel during labelling gives `"status": "cancelled"`. The transcript is kept in every case.
- **Exports:** TXT and SRT prefix each line `Speaker 1: `; VTT uses `<v Speaker 1>`; JSON and
  batch JSON add a `speaker` key to each segment.
- **Limits:** labels are per job, so the CLI never splits a file when `--diarize` is used. Overlapping
  speech is not separated. Accuracy varies with the recording; see SKILL.md for the measured results.

## Data shapes

Segment: `{"start": <seconds>, "end": <seconds>, "text": "<string>"}`, plus `"speaker": "Speaker 1"` when
diarization labelled it, plus runtime extras
(`avg_logprob`, `no_speech_prob`). Exporters drop extras and empty text.

Export formats:

- `txt` — one segment per line, trailing newline.
- `srt` — numbered blocks, `HH:MM:SS,mmm`.
- `vtt` — `WEBVTT` header, `HH:MM:SS.mmm`.
- `json` — array of `{"start", "end", "text"}`.
- `md`, `docx` — a titled document that groups each speaker's consecutive lines under a name and start time.

Milliseconds are rounded identically to the browser export.

## Errors

`segments` is always a list (empty until the job produces segments). A well-formed `owner/model` that does not exist is accepted with `202`; the job then fails, and its `error` says what went wrong.

Most error bodies are `{"detail": "<message>"}`. Validation errors (422 from a bad query or form value) return `detail` as a list of objects with `type`, `loc`, `msg`, `input` and `ctx`. Malformed HTTP requests (400) can return plain text.

| Code | When |
| --- | --- |
| `400` | Malformed `Content-Length` on an upload |
| `403` | Non-loopback peer, non-loopback `Host`, or non-local `Origin` on a mutation |
| `404` | Unknown job or batch id, or one that was deleted |
| `409` | Export before completion, export of a failed job, unload or load while a job or live caption is running, cancel after completion, delete while queued or running, AI mode before the job completes |
| `413` | Upload over the configured byte limit |
| `422` | Invalid model/runtime/compute type/`beam_size`/format/language length, empty upload, undecodable media, a file with no audio track, `wait` outside 0–60, `diarize=true` when speaker labels are unavailable or the runtime does not offer them |
| `429` | The job queue is full (a batch queued behind other work needs room for all its files; an idle engine takes up to `max_batch_files`), or a live caption is running |
| `502` | AI mode: NVIDIA NIM refused every key, returned an error, or was unreachable |
| `503` | Model could not be downloaded, loaded or warmed; local job storage is unavailable (the body names no paths); or an AI mode was requested with no NVIDIA key configured |

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `WHISPER_MAX_UPLOAD_BYTES` | `2147483648` (2 GiB) | Per-file upload cap |
| `WHISPER_MAX_BATCH_UPLOAD_BYTES` | `8589934592` (8 GiB) | Combined batch upload cap |
| `WHISPER_MULTIPART_OVERHEAD_BYTES` | `1048576` (1 MiB) | Allowance for multipart headers |
| `WHISPER_MAX_ACTIVE_JOBS` | `10` | Queued plus running jobs (one runs at a time); an idle engine also takes a larger batch |
| `WHISPER_MAX_BATCH_FILES` | `25` | Files per batch |
| `WHISPER_MAX_AUDIO_SECONDS` | `7200` | Decoded audio per job |
| `WHISPER_MODEL_CACHE` | `<repo>/models` | Model cache directory |
| `WHISPER_DATA_DIR` | `<repo>/data` | Folder for the job and transcript database (`stt-studio.sqlite`); and audio kept on request |
| `WHISPER_DEVICE` | `cpu` | CTranslate2 device |
| `WHISPER_DISABLE_MLX` | unset | `1` disables the MLX runtime |
| `HF_TOKEN` | unset (also read from `.env`) | Hugging Face token for the gated pyannote model; never returned by the API |
| `STT_STUDIO_DIARIZER_PYTHON` | `.local/diarizer-venv/bin/python` | Interpreter for speaker labels; a configured path is used as-is |
| `STT_STUDIO_DIARIZER_THRESHOLD` | `0.7046` | pyannote clustering threshold; `0.5` splits more, for large groups |
| `NVIDIA_NIM_API_KEY_1` … `NVIDIA_NIM_API_KEY_9` | unset (also read from `.env`) | NVIDIA NIM keys for the optional AI modes, tried in order; never returned by the API or written to logs |

## Command-line client

`scripts/stt_cli.py` (standard library only) wraps this API, extracts video audio, splits long
files at pauses, overlaps later chunks with the previous cut, retries `429`, and writes exports:

```sh
python3 scripts/stt_cli.py status
python3 scripts/stt_cli.py capabilities
python3 scripts/stt_cli.py models
python3 scripts/stt_cli.py load small --compute-type int8
python3 scripts/stt_cli.py unload
python3 scripts/stt_cli.py probe clip.mp4
python3 scripts/stt_cli.py transcribe clip.mp4 --format srt -o clip.srt --chunk-seconds 1200
python3 scripts/stt_cli.py transcribe meeting.mp4 --diarize --format vtt -o meeting.vtt
python3 scripts/stt_cli.py transcribe a.wav b.mp4 --output-dir out --format vtt
python3 scripts/stt_cli.py batch submit a.wav b.wav
python3 scripts/stt_cli.py batch status <batch-id>
python3 scripts/stt_cli.py batch cancel <batch-id>
python3 scripts/stt_cli.py batch export <batch-id> --format json -o batch.json
python3 scripts/stt_cli.py job status <job-id> --wait 60
python3 scripts/stt_cli.py job cancel <job-id>
python3 scripts/stt_cli.py job export <job-id> --format vtt -o captions.vtt
python3 scripts/stt_cli.py jobs list --limit 20 --offset 0          # newest first
python3 scripts/stt_cli.py jobs delete <job-id>
python3 scripts/stt_cli.py batches list --limit 20 --offset 20 --json
python3 scripts/stt_cli.py batches delete <batch-id>
python3 scripts/stt_cli.py ai summary <job-id>                      # sends transcript text to NVIDIA NIM
python3 scripts/stt_cli.py ai action-items <job-id> --json
python3 scripts/stt_cli.py storage
python3 scripts/stt_cli.py job rerun <job-id> --model medium          # needs a kept recording
python3 scripts/stt_cli.py tags set <job-id> Clients Q3
python3 scripts/stt_cli.py retention set 30                           # --yes if recordings would be deleted
python3 scripts/stt_cli.py backup -o history.zip --include-audio
python3 scripts/stt_cli.py restore history.zip
python3 scripts/stt_cli.py vocabulary add-term Leichhardt
python3 scripts/stt_cli.py translate <job-id> fr                      # sends transcript text to NVIDIA NIM
python3 scripts/stt_cli.py transcribe call.mp4 --diarize --json        # adds speaker labels, one job per file
```

Flags (from `build_parser` in `scripts/stt_cli.py`):

| Command | Flags |
| --- | --- |
| `status`, `capabilities`, `models`, `unload`, `probe FILE...`, `storage` | `storage` takes `--json`; the others take no flags. Bare `models` lists runnable models |
| `models cache list`, `models cache delete MODEL_ID` | `--json`. Delete frees one catalog model's cached files. A 409 means a job is using that model |
| `load [MODEL]` | `MODEL` defaults to `small`; `--compute-type` (default `int8`), `--runtime` |
| `transcribe FILE...` | model options below; `--format txt\|srt\|vtt\|json\|md\|docx` (default `txt`); `-o/--output` (one file); `--output-dir`; `--json`; `--chunk-seconds` (default 1200); `--timeout` (default 3600); `--diarize`; `--force`. An existing output file is refused before transcribing unless `--force` is given; one that appears during the run is kept and the result is written beside it (`name-2.ext`) |
| `batch submit FILE...` | model options below; `--diarize` |
| `batch status ID` | `--wait SECONDS` (optional, must be greater than 0). Polls about once a second. Exit 0 when `done` is true, exit 1 when the budget ends |
| `batch cancel ID` | none |
| `batch export ID` | `--format txt\|json\|md\|docx` (default `json`); `-o/--output`; `--force` (needed to replace a file) |
| `job status ID` | `--wait SECONDS` (default 0, max 60) |
| `job cancel ID` | none |
| `job export ID` | `--format txt\|srt\|vtt\|json\|md\|docx` (default `txt`); `-o/--output`; `--force` (needed to replace a file) |
| `job rerun ID` | `--model`, `--runtime`, `--compute-type`, `--language` (`auto` detects again), `--beam-size`, `--prompt`, `--vad`/`--no-vad`, `--diarize`/`--no-diarize`, `--translate`/`--no-translate`, `--mark-unsure`, `--json`. Only the flags given are sent |
| `jobs list` | `--limit` 1–200 (default 50); `--offset` (default 0); `--search`; `--tag`; `--json` |
| `jobs delete ID...` | `--json`. Several ids use `POST /api/jobs/delete`; exit 1 if any was skipped |
| `tags list`, `tags set ID TAG...` | `--json`; `set --clear` removes every tag |
| `retention show`, `retention set DAYS\|off` | `--preview-days N` (show); `--yes` (set, required when recordings would be deleted, otherwise exit 2); `--json` |
| `backup` | `-o/--output` (default `stt-studio-backup-DATE.zip`); `--include-audio`; `--force`; `--json` |
| `restore FILE` | `--json` |
| `vocabulary show\|add-term\|add-fix\|remove\|clear` | `--json`; `clear` requires `--yes`. Terms and `FROM` are 1–80 characters, `TO` 0–80, at most 200 of each |
| `translate ID LANG` | `--json`. Sends transcript text to NVIDIA NIM |
| `batches list` | `--limit` 1–200 (default 50); `--offset` (default 0); `--json` |
| `batches delete ID` | `--json` |
| `ai summary ID`, `ai action-items ID` | `--json`. The CLI needs a `completed` job (the API also accepts `cancelled`) |

Model options for `transcribe` and `batch submit`: `--model` (default `small`), `--runtime`, `--compute-type`
(default `int8`), `--language` (default `auto`), `--beam-size` (default 5), `--no-vad`, `--prompt`, `--translate`, `--keep-audio`, `--mark-unsure`.

Uploads: videos, and non-WAV audio over 1 GiB, go up as extracted 16 kHz mono WAV, for `transcribe` and `batch submit`.
Chunks from long files are always WAV.

Environment: `STT_STUDIO_URL` (default `http://127.0.0.1:8765`). Exit codes: `0` success,
`1` failure, `2` usage error, `130` interrupted (the CLI cancels batches it started). `job status --wait` must be between 0 and 60; a value outside that range exits `2` before any request. `job status` exits `1` when the job has `failed`. `transcribe` has a
`--timeout` budget (default 3,600 s). On expiry the CLI cancels the remaining chunks, writes no `-o`
file and exits 1. A file the server refuses, or a server that stops part way, does not affect transcripts that already
finished: they are still written. A damaged recording is transcribed as far as it can be read; the CLI prints a warning, adds
`warning` to that file's `--json` entry, and the job's `info.audio_damaged` explains it. When the server stopped or stayed
busy, the entry has `retry_later: true`: the file itself is not at fault. Chunks that finished stay on the server: the batch id is printed to stderr in every
mode, so export them with `batch export <batch-id>`. `batch status --wait SECONDS` polls until
`done` is true. Omit `--wait` to read the batch once.

Known limits: jobs and batches persist until deleted, but a job queued or running at a restart is marked failed rather than resumed; jobs run one at a time and later submissions queue;
later parts overlap the previous cut so a word on the boundary is kept, and a repeated boundary line is kept once; Qwen3-ASR (MLX) times are approximate, taken from
the pauses it is cut at, and a later piece after a 30-second voice-detection split starts up to two seconds early. Finished jobs may carry `info.warnings` (`sparse_text`, `repeated_text`, and for faster-whisper also `uncertain_language` and `doubtful_text`; Qwen3-ASR also `approximate_times`). Speaker labels are anonymous and
measured on few recordings (see SKILL.md, "Speaker labels"); overlapping speech is not separated.
