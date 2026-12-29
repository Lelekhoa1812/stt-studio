"""Real-audio WER through the product transcription path.

Opt-in: set STT_STUDIO_REAL_WHISPER=1. Needs macOS say, ffmpeg, and a cached model.
A plain test run never loads a model.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.app import ModelManager
from backend.model_catalog import _model_is_cached
from backend import cloud_speech
from backend.vocabulary import Vocabulary, apply
from evaluation.wer import compare

_OPT_IN = (
    os.environ.get("STT_STUDIO_REAL_WHISPER") == "1"
    and shutil.which("say") is not None
    and shutil.which("ffmpeg") is not None
)
_MLX = _OPT_IN and importlib.util.find_spec("mlx_audio") is not None
PARAKEET = "mlx-community/parakeet-tdt-0.6b-v3"
QWEN = "mlx-community/Qwen3-ASR-0.6B-8bit"

pytestmark = pytest.mark.skipif(
    not _OPT_IN,
    reason="opt-in: STT_STUDIO_REAL_WHISPER=1, macOS say and ffmpeg",
)

SHORT = "Good morning everyone. Let us review the budget and send the draft to Daniel before Thursday afternoon."
LONG_PARTS = [
    "The quarterly budget review starts with travel, hiring, and the support rota for next month.",
    "Daniel asked for the revised draft before Thursday afternoon, including the vendor list.",
    "After that we will confirm the recording stays on this Mac and is never uploaded.",
    "Please keep the names Linh, Priya, and Mateo exactly as they appear in the notes.",
    "The last point is to send the summary to the team before the Friday standup.",
]
MAX_WER = 0.10


def _wav_from_say(text: str, target: Path) -> Path:
    aiff = target.with_suffix(".aiff")
    subprocess.run(["say", "-v", "Samantha", "-o", str(aiff), text], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(aiff),
                    "-ac", "1", "-ar", "16000", str(target)], check=True)
    return target


HINT = "Linh, Priya, Mateo, rota"
HINTED_MAX_WER = 0.03


def _transcribe(path: Path, *, model: str = "small", compute_type: str = "int8",
                language: str | None = "en", runtime: str = "faster-whisper",
                initial_prompt: str | None = None) -> str:
    rows, _info = ModelManager().transcribe(
        path, model=model, compute_type=compute_type, language=language,
        beam_size=5, vad_filter=True, initial_prompt=initial_prompt, runtime=runtime)
    return " ".join(str(row.get("text") or "").strip() for row in rows).strip()


def _long_clip(tmp_path: Path) -> tuple[Path, str]:
    pieces = [_wav_from_say(text, tmp_path / f"p{i}.wav") for i, text in enumerate(LONG_PARTS, 1)]
    concat = tmp_path / "concat.txt"
    concat.write_text("".join(f"file '{piece}'\n" for piece in pieces + pieces))
    wav = tmp_path / "long.wav"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0",
                    "-i", str(concat), "-c", "copy", str(wav)], check=True)
    return wav, " ".join(LONG_PARTS + LONG_PARTS)


def _assert_wer(reference: str, hypothesis: str, limit: float = MAX_WER) -> None:
    result = compare(reference, hypothesis)
    assert result.wer is not None and result.wer <= limit, result


@pytest.mark.skipif(not _model_is_cached("Systran/faster-whisper-small"),
                    reason="cached small model required")
def test_small_model_short_clip_wer_stays_under_ten_percent(tmp_path):
    wav = _wav_from_say(SHORT, tmp_path / "short.wav")
    _assert_wer(SHORT, _transcribe(wav))


@pytest.mark.skipif(not _model_is_cached("Systran/faster-whisper-small"),
                    reason="cached small model required")
def test_small_model_long_clip_wer_stays_under_ten_percent(tmp_path):
    wav, reference = _long_clip(tmp_path)
    _assert_wer(reference, _transcribe(wav))


@pytest.mark.skipif(not _MLX or not _model_is_cached(PARAKEET),
                    reason="opt-in MLX: mlx-audio and the cached Parakeet model")
def test_parakeet_short_clip_wer_stays_under_ten_percent(tmp_path):
    wav = _wav_from_say(SHORT, tmp_path / "short.wav")
    _assert_wer(SHORT, _transcribe(wav, model=PARAKEET, compute_type="native",
                                   language=None, runtime="mlx-audio"))


@pytest.mark.skipif(not _MLX or not _model_is_cached(PARAKEET),
                    reason="opt-in MLX: mlx-audio and the cached Parakeet model")
def test_parakeet_long_clip_wer_stays_under_ten_percent(tmp_path):
    wav, reference = _long_clip(tmp_path)
    _assert_wer(reference, _transcribe(wav, model=PARAKEET, compute_type="native",
                                       language=None, runtime="mlx-audio"))


@pytest.mark.skipif(not _MLX or not _model_is_cached(QWEN),
                    reason="opt-in MLX: mlx-audio and the cached Qwen model")
def test_qwen_short_clip_wer_stays_under_ten_percent(tmp_path):
    wav = _wav_from_say(SHORT, tmp_path / "short.wav")
    _assert_wer(SHORT, _transcribe(wav, model=QWEN, compute_type="native",
                                   language="en", runtime="mlx-audio"))


@pytest.mark.skipif(not _MLX or not _model_is_cached(QWEN),
                    reason="opt-in MLX: mlx-audio and the cached Qwen model")
def test_qwen_long_clip_wer_stays_under_ten_percent(tmp_path):
    wav, reference = _long_clip(tmp_path)
    _assert_wer(reference, _transcribe(wav, model=QWEN, compute_type="native",
                                       language="en", runtime="mlx-audio"))


# Large Whisper models are several GB each. They download on first use, so they run only when asked for by name.
_LARGE_OPT_IN = _OPT_IN and os.environ.get("STT_STUDIO_REAL_WHISPER_LARGE") == "1"
LARGE_MODELS = ("large-v3", "large-v3-turbo")  # product ids: "large-v3-turbo" resolves through MODEL_ALIASES


@pytest.mark.skipif(not _LARGE_OPT_IN, reason="opt-in: STT_STUDIO_REAL_WHISPER_LARGE=1 downloads 1.5-3 GB per model")
@pytest.mark.parametrize("model", LARGE_MODELS)
def test_large_model_short_clip_wer(tmp_path, model):
    wav = _wav_from_say(SHORT, tmp_path / "short.wav")
    hypothesis = _transcribe(wav, model=model)
    result = compare(SHORT, hypothesis)
    print(f"\nWER {model} short: {result.wer}")
    _assert_wer(SHORT, hypothesis)


@pytest.mark.skipif(not _LARGE_OPT_IN, reason="opt-in: STT_STUDIO_REAL_WHISPER_LARGE=1 downloads 1.5-3 GB per model")
@pytest.mark.parametrize("model", LARGE_MODELS)
def test_large_model_long_clip_wer(tmp_path, model):
    wav, reference = _long_clip(tmp_path)
    hypothesis = _transcribe(wav, model=model)
    result = compare(reference, hypothesis)
    print(f"\nWER {model} long: {result.wer}")
    _assert_wer(reference, hypothesis)


@pytest.mark.skipif(not _model_is_cached("Systran/faster-whisper-small"),
                    reason="cached small model required")
def test_small_model_long_clip_wer_with_vocabulary_hint_stays_under_three_percent(tmp_path):
    wav, reference = _long_clip(tmp_path)
    hypothesis = _transcribe(wav, initial_prompt=HINT)
    _assert_wer(reference, hypothesis, HINTED_MAX_WER)
    assert "Linh" in hypothesis


@pytest.mark.skipif(not _MLX or not _model_is_cached(QWEN),
                    reason="opt-in MLX: mlx-audio and the cached Qwen model")
def test_qwen_long_clip_wer_with_vocabulary_hint_stays_under_three_percent(tmp_path):
    wav, reference = _long_clip(tmp_path)
    _assert_wer(reference, _transcribe(wav, model=QWEN, compute_type="native",
                                       language="en", runtime="mlx-audio",
                                       initial_prompt=HINT), HINTED_MAX_WER)


@pytest.mark.skipif(not _MLX or not _model_is_cached(PARAKEET),
                    reason="opt-in MLX: mlx-audio and the cached Parakeet model")
def test_parakeet_long_clip_wer_with_vocabulary_fixes_is_zero(tmp_path):
    wav, reference = _long_clip(tmp_path)
    rows, _info = ModelManager().transcribe(
        wav, model=PARAKEET, compute_type="native", language=None,
        beam_size=5, vad_filter=True, initial_prompt=None, runtime="mlx-audio")
    raw = " ".join(str(row.get("text") or "").strip() for row in rows).strip()
    raw_result = compare(reference, raw)
    assert raw_result.wer is not None and raw_result.wer > 0, raw_result
    words = Vocabulary(replacements=[{"from": "Lynn", "to": "Linh"},
                                     {"from": "stand-up", "to": "standup"}])
    fixed, count = apply(words, rows)
    assert count == 4
    hypothesis = " ".join(str(row.get("text") or "").strip() for row in fixed).strip()
    result = compare(reference, hypothesis)
    assert result.wer == 0, result


# Hosted models spend FreeRouter account credit, so they run only when asked for and a key is set.
_HOSTED_OPT_IN = _OPT_IN and os.environ.get("STT_STUDIO_REAL_HOSTED") == "1" and cloud_speech.configured()


@pytest.mark.skipif(not _HOSTED_OPT_IN,
                    reason="opt-in: STT_STUDIO_REAL_HOSTED=1, STT_STUDIO_REAL_WHISPER=1 and a FreeRouter key")
@pytest.mark.parametrize("model", cloud_speech.MODELS)
def test_hosted_speech_short_clip_wer_stays_under_ten_percent(tmp_path, model):
    wav = _wav_from_say(SHORT, tmp_path / "short.wav")
    rows, _info = ModelManager().transcribe(wav, model=model, compute_type="native", language=None, beam_size=1,
                                            vad_filter=False, initial_prompt=None, runtime=cloud_speech.RUNTIME_ID)
    _assert_wer(SHORT, " ".join(str(row.get("text") or "").strip() for row in rows).strip())
