# ADR 0071: Large Whisper models measured through the product path; the current clips cannot tell the models apart

Status: Accepted (2026-12-30). Records Q4 in `takeover.md`. Does not change the product default or any threshold.

## Context
`takeover.md` Q4 said `large-v3` and `large-v3-turbo` were "cached but untested". Checking the cache on 2026-12-30 showed that
was wrong in two ways:
- `large-v3` was not on disk at all. The app stores models in `models/` (`WHISPER_MODEL_CACHE`), not the Hugging Face home cache.
- The product id `large-v3-turbo` resolves through `MODEL_ALIASES` to `dropbox-dash/faster-whisper-large-v3-turbo`. That repo was
  not on disk. The turbo copies in the Hugging Face home cache are different repositories that the product does not load.

## Decision
- `backend/tests/test_real_wer.py` has two opt-in tests per large model: a short clip and a long clip, through
  `ModelManager.transcribe` with the product's ids. They run only with `STT_STUDIO_REAL_WHISPER=1` and
  `STT_STUDIO_REAL_WHISPER_LARGE=1`, because the first run downloads 1.5 to 3 GB per model.
- Thresholds stay at `MAX_WER = 0.10`. They are not tightened until Q2 adds a clip set that can separate the models.
- The product default is unchanged.

## Measurements (2026-12-30, this Mac, CPU int8 for Whisper, MLX for Parakeet and Qwen)
Same two clips for every model, measured with `evaluation/wer.py`:

| Model | Short clip WER | Long clip WER |
| --- | --- | --- |
| small (`Systran/faster-whisper-small`) | 0.000 | 0.041 |
| large-v3 (`Systran/faster-whisper-large-v3`) | 0.000 | 0.041 |
| large-v3-turbo (`dropbox-dash/faster-whisper-large-v3-turbo`) | 0.000 | 0.041 |
| Parakeet TDT 0.6B v3 (`mlx-community/parakeet-tdt-0.6b-v3`) | 0.000 | 0.041 |
| Qwen3-ASR 0.6B 8-bit (`mlx-community/Qwen3-ASR-0.6B-8bit`) | 0.000 | 0.041 |

The long-clip error is the same four words in every model, twice:
- "Linh" is heard as "Lin" (small, large) or "Lynn" (Parakeet). The name is rare, and the vocabulary-hint tests cover it.
- "standup" is written as "stand up". That is a spelling variant, not a mishearing.

Speed and memory were not measured in this pass.

Opt-in suite after the change: `STT_STUDIO_REAL_WHISPER=1 pytest backend/tests/test_real_wer.py` gives 9 passed and 2 skipped
(hosted). With `STT_STUDIO_REAL_WHISPER_LARGE=1`, the four large-model tests pass (`WER large-v3 long: 0.041`, and the same for turbo).

## Consequences
- The clips are too easy to separate the models. Every model is within 0.041 on the long clip, and all of that is one name and one spelling.
  Choosing a model on this evidence would be guessing. Q2 (a larger clip set, with names, numbers and fast speech) is the next measurement.
- The Parakeet load is verified again. Its earlier "reported working" status is now a passing test.
- About 4.5 GB of model files now sit in `models/`, which is git-ignored, and is reusable by the product.
- The turbo result is for the product's `dropbox-dash` repository. The Hugging Face home-cache copies were not measured.
