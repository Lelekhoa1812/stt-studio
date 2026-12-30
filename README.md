# STT Studio

STT Studio is an early-stage local speech-to-text workspace for Mac. It combines a FastAPI service running `faster-whisper` (and optionally `mlx-audio` on Apple Silicon) with a Vite/React interface. Select an audio file, choose a model and transcription settings, run a local job, then review, edit, search, copy, or export the transcript. It is a development project, not a packaged or production-ready application.

## Screenshots

The screenshots show synthetic demo content, made on this Mac: a three-speaker product meeting transcribed with the `small` model, and a two-voice interview transcribed with Parakeet. The AI summary, action items and Spanish translation come from NVIDIA NIM, using the transcript text only.

![The transcription workspace at 1440 px: audio, run settings and an empty transcript panel](docs/screenshots/workspace.png)

![A saved meeting transcript with named speakers, tags, a folder, speaker samples and editable lines](docs/screenshots/history-transcript.png)

![Saved action items with owners and token counts, and a saved Spanish translation with export buttons](docs/screenshots/ai-and-translation.png)

The interface supports drag-and-drop or file browsing, audio playback with a waveform timeline (click or drag to seek), model loading and warmup, language and compute settings, vocabulary hints, job status, editable timestamped segments, search with find and replace across segments, and TXT, SRT, VTT, JSON, Word and Markdown export. Long lines in SRT and VTT are wrapped to two lines of 42 characters (21 for Chinese, Japanese and Thai), and a long segment becomes several cues that share its time. You can also record with the microphone and transcribe the recording like any other file, split or merge lines, undo and redo, change the playback speed, and have the transcript follow the audio. The interface follows the system light or dark setting. The model and language you chose last are remembered in this browser. History says when kept recordings use more than 5 GB or the disk is nearly full. Keyboard shortcuts: Space plays or pauses, J or ArrowLeft and L or ArrowRight seek 5 seconds, Alt (Option) with ArrowUp or ArrowDown moves the active segment (the arrows alone scroll the page), Cmd/Ctrl+F focuses search, Escape clears the search when focus is outside a text field, Cmd/Ctrl+Enter starts a transcription, Cmd/Ctrl+Z undoes an edit (Shift+Cmd/Ctrl+Z or Ctrl+Y redoes it), and ? (or the keyboard icon at the foot of the page) lists them all. Single keys work outside text fields, and seeking needs audio. Edits are saved to the local database shortly after you type, the engine's original stays available to restore, and edits that could not be saved are offered again after a reload. Reloading the page during a transcription reconnects to it. History searches file names, speaker names and transcript text, and its transcripts can be edited, exported and used with the AI modes. Whisper models offer about 100 languages, and the multilingual ones can translate speech to English on this Mac. Batches retry only their failed files, keep a history you can delete from, and the model storage panel deletes cached models and unloads resident ones. Loading, unloading and deleting a model are refused while a live caption runs, and are disabled while you record. AI summary and action-item requests can be cancelled.

In History and the run settings you can also:

- **Delete several transcripts at once:** choose Select, tick the transcripts and confirm once. Ones still running are skipped and counted.
- **Tag transcripts:** add or remove tags on the open transcript, and filter the list by tag.
- **File in folders:** put one or many transcripts in a folder (`/` for subfolders, up to 5 levels), filter History by folder together with search and tags, and rename a folder. A folder exists while something is in it. CLI: `folders list|set|clear|rename`, `jobs list --folder`, and `--folder` on `transcribe` and the watch folder.
- **Import transcripts:** add an `.srt`, `.vtt` or `.txt` file (up to 2 MB, 15,000 lines) to History to search, edit, translate and summarise it. There is no audio. A plain text file gets no timestamps, so it cannot be exported as subtitles. "Name: text" lines become speakers only when the file clearly reads as a conversation. CLI: `import FILE... [--folder NAME]`.
- **Limit kept recordings:** under Recordings and backup, delete kept audio after 7, 30, 90 or 365 days (never by default). It says how many recordings will go before you confirm; transcripts stay.
- **Back up and restore:** download History as a .zip (the browser writes it straight to disk), with or without the kept recordings, and restore it. Restoring only adds what is missing.
- **Transcribe again:** on a transcript with kept audio, pick a model and language, starting from the ones used the first time. The result is a new entry and the original stays.
- **Check this transcript:** a finished run warns when automatic language detection was unsure, when a long stretch of speech gave hardly any text, or when the same words loop. faster-whisper jobs also warn when the model itself doubted a line. Qwen3-ASR jobs still say that times are approximate. The warnings are kept in History and printed by the command line. No warning does not mean the text is right.
- **Batched mode:** off by default (faster-whisper only; `--batched`). It decodes several pieces of a long recording at once, which can be faster but less accurate. It always skips silence, and text and Cancel update less often.
- **Mark words to check:** off by default and a little slower (faster-whisper models only). Words the model was unsure of are listed under each line; choosing one selects it.
- **Select every match:** select all the transcripts matching the search and tag, not only those on screen. Queued and running ones in the list update by themselves.
- **Vocabulary and fixes:** save names and terms as a hint to faster-whisper models and Qwen3-ASR, and replacements that rewrite finished text. Korean and other spaced scripts match whole words, and a Korean particle after the word is kept. The unfixed text can be restored.
- **Live captions:** tick "Show captions while recording" for a rough preview made on this Mac. The transcript is still made from the whole recording. Qwen3-ASR captions say that their times are approximate.
- **Text so far in batches:** open the running file to read what has been transcribed.
- **Translate a transcript:** choose a language on a finished transcript, then copy the result or download it as SRT, VTT or TXT. The transcript text goes to NVIDIA NIM when you ask. A failed translation offers Retry translation, and a pending one can be cancelled.
- **Summaries, tasks and names with quotes:** Recap + quotes, Tasks + quotes and Suggest names return items that cite transcript segments. Each quote is checked word for word against the transcript; items that cannot be checked are dropped and counted. Each item has a play-from-timestamp button, and a suggested name can be applied to a speaker in one click.
- **AI results you can trust and keep:** a result shows the NIM token counts when they are reported, can be regenerated or copied, and stays with the transcript until you delete it. A pending AI request can be cancelled, which asks the server to stop it.
- **Speakers:** each speaker has up to three samples to hear, and "Same person as" merges two voices into one name. Names appear in exports and in History search.

The runnable catalog includes Whisper size/language variants, compatible Distil-Whisper conversions, and, on Apple Silicon when `mlx-audio` is installed, Parakeet TDT 0.6B v3 (timed sentences, 25 European languages; the workspace warns when the saved default is outside that set) and Qwen3-ASR 0.6B 8-bit (approximate times); custom CTranslate2 Whisper repositories are supported too. Other ASR families are documented as adapter candidates and are not presented as runnable yet. You can explicitly save and reopen projects in the browser, including their audio, edited transcript, and settings, or export a portable `.sttproj` file. With faster-whisper and Qwen3-ASR, segments and measured progress appear while a job runs.

## Run locally

Requirements: Python 3.12 (pinned in `.python-version`), Node.js 22.12 or later, npm, and `ffmpeg` and `ffprobe` available on `PATH`. The first model use downloads weights from Hugging Face.

The simplest way to run the app on macOS is one command and one address:

```sh
./scripts/start.sh
```

It builds the web app and serves it from the engine at http://127.0.0.1:8765. Set `STT_STUDIO_PORT` if that port is taken. While changing the code, use `./scripts/dev.sh` instead, which runs the engine and the Vite development server separately:

```sh
./scripts/dev.sh
```

The launcher creates the Python environment, installs backend and frontend dependencies when needed, and binds the services to loopback. On Apple Silicon it also tries to install the optional MLX-Audio runtime. It requires Python 3.12, Node.js, npm, `ffmpeg`, and `ffprobe`; on macOS you can install missing tools with `brew install python@3.12 node ffmpeg`. Keep the terminal open while using the app and press Ctrl+C to stop both services.

Optionally, on macOS, STT Studio can start when you log in. Run `./scripts/start.sh` once, stop it, then run `./scripts/login-service.sh install`. It writes `~/Library/LaunchAgents/com.sttstudio.server.plist`, which serves the already built web app on the same address (`STT_STUDIO_PORT` is read at install time) and logs to `~/Library/Logs/stt-studio/server.log`. It does not load the agent: it starts at your next login, or now with the `launchctl bootstrap` command it prints. It reads `.env`, but not variables exported in your shell. It is restarted only after a crash. macOS may block background services from reading a project kept in Desktop, Documents or Downloads. `status` and `uninstall` show and remove it.

To start the services manually, run the backend from the repository root:

```sh
python3.12 -m venv backend/.venv
backend/.venv/bin/python -m pip install --require-hashes -r backend/requirements.lock
backend/.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --timeout-graceful-shutdown 5
```

Then, in a second terminal, install and start the frontend with `cd frontend && npm ci && npm run dev`. Open the local URL printed by Vite. Its development proxy sends `/api` requests to the backend on port 8765.

The API lists models with `GET /api/models`, shows the local cache with `GET /api/models/cache`, and removes a cached model with `DELETE /api/models/cache/{model_id}`. Models are loaded and unloaded with `POST /api/models/load` and `POST /api/models/unload`. Limits and runtimes come from `GET /api/capabilities`, `GET /api/health` reports service state, and `POST /api/probe` inspects media without transcribing. Transcription jobs use `POST /api/jobs`, `GET /api/jobs` (paginated, newest first, searchable with `?q=`), `GET /api/jobs/{id}` (with `?wait=`), job cancel, export, `PUT /api/jobs/{id}/segments` and `POST /api/jobs/{id}/restore` for edits, `GET` and `DELETE /api/jobs/{id}/audio` for kept audio, `POST /api/render`, `POST /api/jobs/{id}/ai` and `DELETE /api/jobs/{id}`. Batches use `POST /api/batches`, `GET /api/batches` (paginated, newest first), `GET /api/batches/{id}`, batch cancel, export and `DELETE /api/batches/{id}`. `GET /api/storage` reports stored counts and disk use. Finished jobs and batches stay until deleted. The default model is `small` with `int8` compute. [backend/README.md](backend/README.md) covers settings, fields, limits, and error responses; [API_REFERENCE.md](skills/stt-studio/API_REFERENCE.md) lists every request and response, and [SKILL.md](skills/stt-studio/SKILL.md) gives agent instructions.

Optional speaker labels (`--diarize` or `diarize=true`, on faster-whisper jobs only) run a local pyannote model. Set them up once with `scripts/setup-diarizer.sh` and put `HF_TOKEN` in `.env`, after accepting the terms of `pyannote/speaker-diarization-3.1` and `pyannote/segmentation-3.0` on Hugging Face. If the token cannot access those gated repositories, the job's diarization status says so. Labels are anonymous and their accuracy depends on the recording; see [backend/README.md](backend/README.md#speaker-labels-optional).

You can also have known speakers recognised: turn on **Known speakers** in the app (or run `stt_cli.py voices on`), name a speaker, and choose **Remember this voice**. It is off by default, because a voice fingerprint is biometric data; it is stored only on this computer, and turning it off deletes every fingerprint. A recognised name can be wrong, so check it.

## OpenAI-compatible API

Apps that speak the OpenAI audio API can use this engine: set their base URL to `http://127.0.0.1:8765/v1` and give the local API token as the API key (Settings in the web app shows it).

```sh
curl http://127.0.0.1:8765/v1/audio/transcriptions -F file=@talk.mp3 -F model=whisper-1
```

It serves transcriptions, translations into English and the model list. It uses only models you have already downloaded and saves nothing to History. See [backend/README.md](backend/README.md#openai-compatible-api).

## Command-line client

`scripts/stt_cli.py` drives the same API from a terminal. It uses `STT_STUDIO_URL` (default `http://127.0.0.1:8765`). Run `python scripts/stt_cli.py COMMAND --help` for every flag.

| Command | Purpose |
| --- | --- |
| `transcribe FILE... [--format txt\|srt\|vtt\|json\|md\|docx] [-o PATH \| --output-dir DIR] [--json] [--chunk-seconds 1200] [--timeout 3600] [--diarize]` | Transcribe audio or video. Inputs longer than the chunk size are split automatically, and later chunks overlap the previous cut |
| `batch submit FILE... [--diarize]` | Queue files and print the batch id without waiting |
| `batch status BATCH_ID [--wait SECONDS]`, `batch cancel BATCH_ID` | Show a batch, wait until it finishes, or cancel its remaining files |
| `batch export BATCH_ID [--format txt\|json\|md\|docx] [-o PATH]` | Download a finished batch |
| `job status JOB_ID [--wait SECONDS]`, `job cancel JOB_ID` | Show a job (`--wait` long-polls, max 60 s), or cancel it |
| `job export JOB_ID [--format txt\|srt\|vtt\|json\|md\|docx] [-o PATH]` | Download a finished job |
| `jobs list [--search TEXT] [--limit 1-200] [--offset N] [--json]`, `jobs delete JOB_ID [--json]` | List or search stored jobs, newest first (`--limit` defaults to 50), or delete a finished job |
| `batches list [--limit 1-200] [--offset N] [--json]`, `batches delete BATCH_ID [--json]` | List stored batches, or delete a finished batch and its jobs |
| `ai summary JOB_ID [--json]`, `ai action-items JOB_ID [--json]` | Summary or action items for a finished job via NVIDIA NIM (sends transcript text only) |
| `storage [--json]` | Count stored jobs and batches and show disk use |
| `job rerun JOB_ID [--model ...]` | Transcribe a kept recording again as a new job; the original transcript stays |
| `import FILE... [--folder NAME]` | Add `.srt`, `.vtt` or `.txt` files to History as transcripts without audio |
| `folders list`, `folders set`, `folders clear`, `folders rename` | List folders, file jobs in one, take them out, or rename a folder and everything under it |
| `tags list`, `tags set` | Every tag in use with its job count, or replace the tags of one job |
| `retention show`, `retention set` | Show or set how many days kept recordings last (`off` keeps them) |
| `backup [-o FILE] [--include-audio]`, `restore FILE` | Save History as a zip file, or add a backup's jobs (existing ones are kept) |
| `vocabulary show`, `add-term`, `add-fix`, `remove`, `clear` | Saved terms and text fixes used by new transcriptions |
| `voices show`, `on`, `off`, `remember`, `rename` | Known speakers. Opt-in, because stored voice fingerprints are biometric data |
| `translate JOB_ID LANGUAGE` | Translate a finished transcript via NVIDIA NIM (sends transcript text, never audio) |
| `unload` | Free resident models and accelerator memory |
| `models cache list [--json]`, `models cache delete MODEL_ID [--json]` | List cached model weights, or delete one catalog model |
| `status`, `capabilities`, `models`, `load [MODEL] [--compute-type] [--runtime]`, `unload`, `probe FILE...` | Service health, limits, model list, model load/unload, and media inspection |

`transcribe` and `batch submit` also accept `--model` (default `small`), `--runtime`, `--compute-type` (`int8` by default), `--language` (default `auto`), `--beam-size` (1-20, default 5), `--no-vad`, `--prompt`, `--translate` (write English text) and `--keep-audio`. Videos are uploaded as their 16 kHz mono WAV audio track, and non-WAV audio larger than 1 GiB is converted to WAV before upload.

To transcribe recordings as they land in a folder, run `scripts/watch_folder.py WATCH_DIR --output-dir OUT_DIR` while the backend is running. It waits while the server is down or answers `429`. A file that looks cut off is held back for two minutes, in case it is still being copied. If the copy goes on later than that, the full transcript replaces the partial one, unless you have edited it. A file that fails is retried, and after three failed attempts it is marked failed until `--retry-failed` is given. `--file-timeout` (default 3600 seconds) limits each attempt, and `--once` scans twice and exits. Optional flags match transcribe: `--beam-size`, `--no-vad`, `--prompt`, `--compute-type`, `--chunk-seconds`, `--translate`, and `--runtime`. The default format is `txt`. An exclusive `.watch.lock` in the output folder allows one writer at a time, so a second watcher refuses to start. On macOS, `scripts/watch_service/install.sh WATCH_DIR OUT_DIR` writes a launch agent that runs the watcher in the background. The script does not load the agent: it prints the `launchctl bootstrap` command to run. `status.sh` and `uninstall.sh` in the same folder show and remove it. See [SKILL.md](skills/stt-studio/SKILL.md#watch-a-folder) for details.

## Agent access (MCP)

`scripts/stt_mcp.py` is a Model Context Protocol server over stdio (standard library only) for a running engine. An agent can list and search transcripts, read one page by page, queue a local audio or video file, check the job and export TXT or SRT. It cannot delete anything or use the AI modes or translation. Add it to your MCP client's configuration with the path to your checkout:

```json
{
  "mcpServers": {
    "stt-studio": {
      "command": "python3",
      "args": ["/absolute/path/to/stt-studio/scripts/stt_mcp.py"],
      "env": {"STT_STUDIO_URL": "http://127.0.0.1:8765"}
    }
  }
}
```

Transcripts the agent reads go to whatever model your agent uses, which may be a cloud service.

## Meeting bot (experimental)

`scripts/meeting_bot.py join LINK --i-have-consent` joins a Google Meet, Microsoft Teams or Zoom web link as a named guest in a local Chromium, records the meeting audio from inside the page, and logs who the page shows as speaking. Recording needs every participant's consent: the bot is named as a recorder and posts a notice in the chat, and the command refuses to run without `--i-have-consent`. Transcribe the recording with `--diarize`, then `meeting_bot.py name` renames the `Speaker N` labels from the speaking log. It needs `pip install playwright` and a Chromium (`playwright install chromium`). Its selectors are verified only against a mock page, so real-platform joins are untested.


## Privacy and data handling

Inference runs on this machine by default. The one exception is the optional hosted speech models (Fish Transcribe 2 Pro and ElevenLabs Scribe v2, through FreeRouter): a job that names one sends its audio to that provider, and only when a FreeRouter key is set and you pick the model. The optional AI modes and translation are the one exception to "nothing leaves this machine": when you select an AI mode for a finished transcript, the app sends that transcript's text to NVIDIA NIM (`qwen/qwen4-35b-a3b` first, with two backup models on the same service). The text is the transcript as shown, with speaker labels or names you have entered, and no timestamps, file names or audio. Translating sends the transcript text, with speaker names, the same way. Nothing is sent unless you select a mode or press Translate, and neither runs automatically. The NVIDIA keys (`NVIDIA_NIM_API_KEY_1` to `_9`, read from the environment or `.env`) are never shown in the interface, returned by the API, or written to logs. AI results are kept with the job until you delete it. The backend writes uploads and decoded audio to local temporary files and removes them when processing finishes or fails normally. A forced termination can leave temporary files behind; the next start removes them. Model weights may be downloaded from Hugging Face on first use; cached weights can be listed and deleted from the model storage panel or through the cache endpoints. Backend jobs, batches and transcripts are kept in a local SQLite database in `data/` (or the folder named by `WHISPER_DATA_DIR`) until you delete them. Transcripts never expire; kept audio expires only if you set a limit in History. Audio is kept only when you turn on "Keep the audio in History" (or pass `--keep-audio`) for a run: the original file is then stored in the `audio` folder beside the database until you delete it or its transcript. It is off by default. A job still waiting when the server stopped runs again at the next start if its audio was kept; otherwise, and for a job that was running, it is marked failed with "Interrupted by a server restart". Job ids stay valid across restarts. Edits that have not reached the database yet are held in this browser's local storage, and projects are saved only when you choose to save them, in the same storage or as `.sttproj` files. Clearing browser site data can remove drafts and saved projects. For a backup, use Download backup in History (it can include kept recordings); transcript exports do not include the audio or settings. Bind the service to `127.0.0.1` as shown. Authentication and protections for exposing the API to a network are not implemented.

Keep recordings, transcripts, logs, model weights, and virtual environments out of source control. The ignore rules cover common media, meeting files, outputs, logs, and model caches, but verify `git status` before sharing changes.

## Architecture

`backend/app.py` wires up the local FastAPI API and job lifecycle; `backend/runtimes.py` holds the inference adapters and model manager, `backend/media.py` the ffmpeg/ffprobe work, `backend/uploads.py` upload handling, `backend/request_checks.py` request validation, `backend/model_catalog.py` the catalog and model cache, and `backend/middleware.py` the local-only and size limits. `backend/job_store.py` holds the database, `backend/worker.py` the serialized worker, `backend/audio_store.py` kept audio, and the `*_routes.py` files the job, batch, transcription and transcript endpoints. `backend/diarization.py` runs the optional speaker labelling, and `backend/nim.py` the optional AI modes.
- `backend/tests/` contains API tests using a fake transcription model.
- `frontend/src/App.tsx` connects the Workspace and History views. Editing, saving and undo are in `frontend/src/lib/useTranscript.ts`, playback in `frontend/src/lib/usePlayer.ts`, and the panels in `frontend/src/components/`.
- `scripts/stt_cli.py`, `scripts/watch_folder.py` and `scripts/watch_service/` are the command-line client, folder watcher, and macOS launch agent.
- `models/catalog.json` and [`models/README.md`](models/README.md) document model families, verified runtime formats, source cards, and license metadata. The same directory is used as the local model cache; downloaded weights are ignored and must not be committed.

## Testing

Run the backend suite with:

```sh
python -m pip install --require-hashes -r backend/requirements.lock
python -m pip install -r backend/requirements-dev.txt
python -m pytest backend/tests
```

Run the evaluation tests with:

```sh
python -m unittest discover -s evaluation/tests
```

Lint the Python code with the pyflakes rules configured in `ruff.toml`:

```sh
python -m pip install ruff==0.17.6
python -m ruff check backend scripts evaluation
```

Build, type-check and browser-test the frontend from `frontend/`:

```sh
cd frontend
npm ci
npm run build
npm run typecheck
npx playwright install chromium
npm run test:e2e
```

The browser suite includes a check that every icon-only control has an accessible name, a tooltip and an icon, so icon buttons stay usable with a screen reader.

An offline word error rate evaluator and calibration guidance are available in [evaluation/README.md](evaluation/README.md). A local opt-in check, `STT_STUDIO_REAL_WHISPER=1 python -m pytest backend/tests/test_real_wer.py`, transcribes synthesized speech with the cached small model and, when present, the cached Parakeet and Qwen models, and asserts WER at or under 10 percent. The same check also asserts that a vocabulary hint keeps the long clip at or under 3 percent for small and Qwen, and that saved fixes bring the Parakeet long clip to WER 0. CI stays offline and skips that check.

CI (`.github/workflows/ci.yml`) runs these same checks on pushes and pull requests.

## Current limits and planned work

The backend transcribes one job at a time and queues up to 10 (`WHISPER_MAX_ACTIVE_JOBS`, counting the running one), defaults to a two-hour audio limit, and shows partial segments and measured progress for faster-whisper and Qwen3-ASR; Parakeet shows an indeterminate state. Long recordings can still require substantial memory; see [backend/README.md](backend/README.md) for resource limits. Browser-saved projects are local to this browser; exported `.sttproj` files are portable but do not resume backend jobs. Jobs, batches and transcripts persist until deleted, and after a restart only a waiting job with kept audio runs again. Live captions are a preview: a microphone recording is transcribed again after it stops. The on-device translation while transcribing goes to English only (other languages use NVIDIA NIM), and splitting a line estimates the new time from the text, because the engine times whole segments.

## Attribution

STT Studio uses [faster-whisper](https://github.com/SYSTRAN/faster-whisper) for inference with OpenAI's [Whisper](https://github.com/openai/whisper) model and [FFmpeg](https://ffmpeg.org/) for audio decoding. See upstream projects for their licenses and model terms.

## License

The project is licensed under the MIT License; see [LICENSE](LICENSE).
