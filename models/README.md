# Model catalog

`catalog.json` is the source-linked inventory for model-family discovery. It separates models that have a verified CTranslate2 repository for the current `faster-whisper` backend from candidate families that need a different runtime. `backend/app.py` reads the catalog and exposes only families marked `supported` through the runnable model API. Download sizes in the UI are approximate repository sizes; quantization affects memory use and does not rewrite the cached source files.

## Capability metadata

Every model entry declares what its runtime actually applies, so clients can enable or hide controls without hard-coding runtime rules:

- `controls`: booleans for `language`, `vad`, `beamSize`, `initialPrompt`, `wordTimestamps`, `diarization`, `hotwords` and `translation`. `diarization` means the segments are timed enough for speaker labels.
- `emits`: booleans for `segments`, `wordTimestamps` and `detectedLanguage`.
- `cancellation`: `true` only when the adapter can stop inside a generation. The faster-whisper adapter checks between segments; the MLX adapter checks between Parakeet windows and Qwen pause pieces.
- `downloadSize`: an approximate size string, or `null` when no size is recorded. Faster-whisper sizes are the app's existing estimates.

Values follow the adapters in `backend/app.py`, not the model card alone. Candidate families leave their `controls` false because no adapter drives them yet, and set `emits` only where the candidate is known to produce that output. Hotwords stay `false` because the public field is still `initial_prompt`; Qwen3-ASR maps that hint onto its system prompt. Translation is `true` on multilingual faster-whisper Whisper checkpoints and `false` on English-only, Distil, turbo and MLX entries. `GET /api/models` returns `controls`, `emits`, `cancellation` and `size` (the approximate download size) on each model.

## Current runtime

The current backend can load Whisper checkpoints in CTranslate2 format. On Apple Silicon with the optional `mlx-audio` package, it also loads the Parakeet TDT 0.6B v3 and Qwen3-ASR 0.6B 8-bit MLX conversions (see below). Built-in Whisper aliases resolve to Systran's `faster-whisper` conversions. Large v3 Turbo uses the public `dropbox-dash/faster-whisper-large-v3-turbo` conversion because the similarly named Systran repository was not publicly accessible during review. The curated Distil-Whisper choices use Systran's converted repositories, except Distil Large v3.5, which is Distil-Whisper's own CTranslate2 export (`distil-whisper/distil-large-v3.5-ct2`, MIT card). It is English only, so the engine always tells it the language is English. These records were checked against the public Hugging Face model API and the repositories exposed CTranslate2 files such as `model.bin`, `config.json`, `preprocessor_config.json`, and tokenizer/vocabulary files. Their repository cards listed MIT at the time of review.

An arbitrary Hugging Face repository ID is not automatically compatible: it must contain a CTranslate2 model supported by the installed `faster-whisper` version. A Transformers checkpoint made of `.safetensors` files does not become loadable just because it is an ASR model. Model aliases and converted repositories can change; verify the exact model card and files before adding a preset.

## Family candidates

Parakeet, Canary, IBM Granite Speech, Moonshine, Qwen3-ASR (Transformers), VibeVoice-ASR, and FunASR are discovery candidates for future adapters. They use different model formats or runtimes and are not usable by the current backend, except the two MLX conversions noted below. [MLX-Audio](https://github.com/Blaizzy/mlx-audio) documents Apple Silicon support for both the [Parakeet MLX conversion](https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v3) and [Qwen3-ASR 0.6B 8-bit conversion](https://huggingface.co/mlx-community/Qwen3-ASR-0.6B-8bit), making it a promising shared runtime candidate. These are third-party conversions, smoke-tested in STT Studio on synthetic speech only. Their reviewed card licenses differ: Canary is CC-BY-NC-4.0 and therefore non-commercial; Parakeet is CC-BY-4.0; Granite Speech and Qwen3-ASR are Apache-2.0; the cited Moonshine and VibeVoice-ASR cards are MIT; and the selected Fun-ASR checkpoint is Apache-2.0. VibeVoice's official setup recommends CUDA, so Mac hardware support needs particular validation. These labels describe the exact Hugging Face repository card reviewed, not all models in a family or every underlying component. Check the card and repository license files again before download or redistribution.

## Publisher identity and images

The model card and repository owner identify the publisher of the weights or conversion being loaded; the family publisher identifies the upstream model family. For example, a faster-whisper Whisper conversion is published by SYSTRAN while Whisper itself is from OpenAI. The UI shows the repository publisher's name and a mark from a static list bundled with the frontend (`frontend/src/lib/publishers.ts`). The browser does not fetch Hugging Face avatars, so publisher images cause no network requests, and upstream attribution is kept separate. The bundled marks are publisher identification aids, not certified official logos: Hugging Face's organization avatar endpoint returns a profile image but does not certify it as an official logo or grant trademark rights. Link each mark to the source profile and label its provenance. Only use an “official logo” label after independently verifying the asset on the publisher's own site and checking that its terms allow this use. Never infer model identity or trust from image recognition alone; use the repository ID and card as the identity source.

The catalog is a discovery aid. Before a model is downloaded, show the exact repository, publisher/source link, runtime compatibility, download size where verified, and applicable model license or restrictions. Do not imply that a family logo means the model weights are published by that organization.

## Research sources

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) documents CTranslate2-based Whisper inference.
- [OpenAI Whisper](https://github.com/openai/whisper) documents the original Whisper family; model-format compatibility depends on the selected converted repository.
- [Hugging Face Hub model API](https://huggingface.co/docs/hub/api) provides repository metadata.
- [Buzz's documented backend list](https://chidiwilliams.github.io/buzz/docs) is a useful comparison for a broader family matrix, including Qwen3-ASR, VibeVoice-ASR, FunASR, Parakeet, and Whisper variants.
- [Qwen3-ASR model card](https://huggingface.co/Qwen/Qwen3-ASR-0.6B) and [Microsoft VibeVoice-ASR runtime notes](https://github.com/microsoft/VibeVoice/blob/main/docs/vibevoice-asr.md) were reviewed for formats, hardware prerequisites, and source links.
- [MLX-Audio's supported model list and examples](https://github.com/Blaizzy/mlx-audio) document local Apple Silicon inference for Whisper, Distil-Whisper, Qwen3-ASR, Parakeet, and other speech models; check exact conversion cards for their own licenses and requirements.
- Individual model-card links and exact repository names are recorded in [`catalog.json`](catalog.json). The model card and files are authoritative for each specific model; family-level descriptions are not license grants.

## MLX-Audio runtime validation (Apple Silicon)

The optional `mlx-audio` runtime (`backend/requirements-mlx.txt`) is registered only on Apple Silicon when the package is installed. Validation so far, on one Mac:

- `mlx-community/Qwen3-ASR-0.6B-8bit` downloaded into the project's `models/` cache and was detected by the cache check. A cold load including a roughly 1 GB download took about 80 seconds; a warm load took about 1 second. Warmup took about 0.2 seconds and a 4.8-second clip transcribed correctly. Peak process memory was about 2 GB, measured on a single short clip.
- Long audio (about 117 seconds, 253 words) transcribed correctly in about 2.4 seconds. Three load and transcribe cycles had peak memory of about 1.1 GB, 1.3 GB and 1.3 GB, so memory is roughly stable after the first reload. The adapter releases MLX's cached Metal buffers when a model is dropped; this was added after the measurements above and has not been re-measured.
- **Timestamps:** Qwen3-ASR returns none, so the app cuts the recording at pauses (Silero voice detection from faster-whisper) and labels the line times approximate. A later piece after a gap shorter than a pause, as a 30-second voice-detection split leaves, starts up to two seconds early.
- **Promotion:** `Qwen3-ASR (MLX conversion)` is now `runtimeStatus: supported` on the Apple Silicon MLX-Audio runtime only. The audit script checks `.safetensors` weights for `mlx-audio` families.
- **Parakeet (`mlx-community/parakeet-tdt-0.6b-v3`)** is supported. Its `config.json` has no `model_type`, so `mlx-audio` reads the architecture from the model name; the app passes the repository name, not the snapshot folder's commit hash. Measured with `mlx-audio` 0.6.7 on macOS `say` audio: 12.8 s in 0.25–0.4 s with four timed sentences; 642 s in 14 s. Long audio is read in two-minute windows with a 15-second overlap; each window is decoded on its own so a sentence on the cut is not dropped by mlx-audio's merge.
- Still unvalidated: quantization variants other than 8-bit, and repeated switches across different MLX families.
- MLX conversions are third-party `mlx-community` assets, not first-party publisher weights. Do not present them as official.

## Recheck repository metadata

Run the optional network audit after changing catalog entries. It checks public visibility, the recorded license tag, and the weight artifact for supported models (`model.bin` for faster-whisper, `.safetensors` for mlx-audio):

```sh
python3 scripts/verify_model_catalog.py
```

`--offline` runs only the local checks: every entry must declare `controls`, `emits`, a boolean `cancellation`, and a `downloadSize` string or `null`. It makes no network requests:

```sh
python3 scripts/verify_model_catalog.py --offline
```

The script is an audit aid, not a download or license approval step. Re-review model cards and applicable terms before presenting a new model as supported.
