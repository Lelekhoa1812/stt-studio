"""Local FastAPI wrapper around faster-whisper."""
from __future__ import annotations

import errno
import fcntl
import asyncio
import gc
import importlib.util
import json
import logging
import math
import os
import ipaddress
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Protocol

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend import audio_timeline, diarization, exporters, media_scan, nim
from backend.audio_store import AudioStore
from backend.worker import SerialWorker
from backend.job_store import (DEFAULT_BEAM_SIZE, DEFAULT_MODEL, INTERRUPTED_MESSAGE, TERMINAL_STATUSES, Job, JobCancelled,
                               JobControl, JobStore, StorageError, _data_dir, _data_dir_label, _file_size)
from backend.transcription_routes import TranscriptionDeps, register_transcription_routes
from backend.model_routes import ModelDeps, register_model_routes
from backend.batch_routes import BatchDeps, register_batch_routes
from backend.job_routes import register_job_routes
from backend.transcript_routes import register_transcript_routes

logger = logging.getLogger(__name__)
MODEL_CATALOG_PATH = Path(__file__).resolve().parent.parent / "models" / "catalog.json"
# What each runtime can accept. Family-level catalog entries may override only what differs
# (for example, Qwen3-ASR takes language names while Parakeet v3 is auto-detect only).
RUNTIME_CAPABILITIES: dict[str, dict[str, Any]] = {
    "faster-whisper": {"computeTypes": True, "beamSize": True, "vad": True,
                       "initialPrompt": True, "languageHint": "codes", "timedSegments": True},
    "mlx-audio": {"computeTypes": False, "beamSize": False, "vad": False,
                  "initialPrompt": False, "languageHint": "auto", "timedSegments": False},
}
# MLX-Audio language models expect English names; map the UI's ISO codes to them.
MLX_LANGUAGE_NAMES = {
    "zh": "Chinese", "yue": "Cantonese", "en": "English", "ar": "Arabic", "de": "German",
    "fr": "French", "es": "Spanish", "pt": "Portuguese", "id": "Indonesian", "it": "Italian",
    "ko": "Korean", "ru": "Russian", "th": "Thai", "vi": "Vietnamese", "ja": "Japanese",
    "tr": "Turkish", "hi": "Hindi", "ms": "Malay", "nl": "Dutch", "sv": "Swedish",
    "da": "Danish", "fi": "Finnish", "pl": "Polish", "cs": "Czech", "fa": "Persian",
    "el": "Greek", "ro": "Romanian", "hu": "Hungarian", "mk": "Macedonian",
}
MLX_LANGUAGE_CODES = {name.lower(): code for code, name in MLX_LANGUAGE_NAMES.items()}


def model_capabilities(runtime: str, family_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    capabilities = dict(RUNTIME_CAPABILITIES.get(runtime, RUNTIME_CAPABILITIES["faster-whisper"]))
    capabilities.update(family_overrides or {})
    return capabilities
_MODEL_SIZES = {"tiny": "≈ 75 MB", "base": "≈ 145 MB", "small": "≈ 480 MB", "medium": "≈ 1.5 GB",
                "large-v1": "≈ 2.9 GB", "large-v2": "≈ 2.9 GB", "large-v3": "≈ 2.9 GB",
                "large-v3-turbo": "≈ 1.6 GB", "distil-small.en": "≈ 360 MB",
                "distil-medium.en": "≈ 800 MB", "distil-large-v2": "≈ 1.5 GB", "distil-large-v3": "≈ 1.5 GB"}


def _load_model_catalog() -> tuple[dict[str, Any], ...]:
    """Build the runnable model switcher from the source-linked catalog."""
    document = json.loads(MODEL_CATALOG_PATH.read_text(encoding="utf-8"))
    rows = []
    for family in document["families"]:
        for source in family.get("models", []):
            source_id = source["id"]
            # Keep faster-whisper's standard aliases, while custom CT2 repositories
            # are passed to the runtime by their exact repository ID.
            runtime_id = family.get("runtimeId", "faster-whisper")
            expected_repo = f"Systran/faster-whisper-{source_id}"
            model_id = source_id if runtime_id == "faster-whisper" and source.get("repository") == expected_repo else source["repository"]
            rows.append({"id": model_id, "name": source.get("label", source_id), "family": family["name"],
                         "size": _MODEL_SIZES.get(source_id, _MODEL_SIZES.get(source_id.removesuffix(".en"),
                                                                               source.get("downloadSize"))),
                         "repository": source["repository"],
                         "languages": source.get("languages"),
                         "description": family.get("runtimeNote"),
                         "publisher": source.get("repositoryPublisher", family.get("publisher")),
                         "publisher_slug": source.get("repositoryPublisherOrganization", family.get("publisherOrganization")),
                         "publisher_url": source.get("repositoryPublisherProfile", family.get("publisherProfile")),
                         "family_publisher": family.get("publisher"), "source_url": source.get("repositorySource"),
                         "license": source.get("license"), "runtime": runtime_id,
                         "runtime_status": family.get("runtimeStatus", "candidate"),
                         "supported": family.get("runtimeStatus") == "supported",
                         "capabilities": {
                             **model_capabilities(runtime_id, family.get("capabilities")),
                             "translation": bool((source.get("controls") or {}).get("translation"))},
                         # Per-model controls and outputs as the runtime actually applies them.
                         "controls": source.get("controls"), "emits": source.get("emits"),
                         "cancellation": source.get("cancellation")})
    return tuple(rows)


MODEL_CATALOG = _load_model_catalog()
MODEL_CATALOG_BY_ID = {model["id"]: model for model in MODEL_CATALOG}
MODEL_ALIASES = {"large-v3-turbo": "dropbox-dash/faster-whisper-large-v3-turbo"}
KNOWN_MODELS = {model["id"] for model in MODEL_CATALOG} | set(MODEL_ALIASES)
COMPUTE_TYPES = {"int8", "int8_float16", "float16", "float32"}
# Language codes faster-whisper accepts (its tokenizer table). A constant keeps faster_whisper out of import time.
WHISPER_LANGUAGE_CODES = frozenset({
    "af", "am", "ar", "as", "az", "ba", "be", "bg", "bn", "bo", "br", "bs", "ca", "cs", "cy", "da",
    "de", "el", "en", "es", "et", "eu", "fa", "fi", "fo", "fr", "gl", "gu", "ha", "haw", "he", "hi",
    "hr", "ht", "hu", "hy", "id", "is", "it", "ja", "jw", "ka", "kk", "km", "kn", "ko", "la", "lb",
    "ln", "lo", "lt", "lv", "mg", "mi", "mk", "ml", "mn", "mr", "ms", "mt", "my", "ne", "nl", "nn",
    "no", "oc", "pa", "pl", "ps", "pt", "ro", "ru", "sa", "sd", "si", "sk", "sl", "sn", "so", "sq",
    "sr", "su", "sv", "sw", "ta", "te", "tg", "th", "tk", "tl", "tr", "tt", "uk", "ur", "uz", "vi",
    "yi", "yo", "zh", "yue",
})
MAX_INITIAL_PROMPT_CHARS = 1000
# The data protocol can smuggle another input. Allow only local files.
_MEDIA_PROTOCOL_WHITELIST = "file,crypto"
# ffprobe stdout is stopped at this size. A longer stream is refused and is not kept.
_FFPROBE_STDOUT_LIMIT = 1024 * 1024
def _env_int(name: str, default: str) -> int:
    """Read a count or byte limit from the environment. A bad value stops startup with the variable's name."""
    raw = os.environ.get(name, default)
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1; got {raw!r}")
    return value


def _env_seconds(name: str, default: str) -> float:
    raw = os.environ.get(name, default)
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not (value > 0 and value != float("inf")):
        raise ValueError(f"{name} must be a positive number of seconds; got {raw!r}")
    return value


MAX_UPLOAD_BYTES = _env_int("WHISPER_MAX_UPLOAD_BYTES", str(2 * 1024**3))
MAX_MULTIPART_OVERHEAD_BYTES = _env_int("WHISPER_MULTIPART_OVERHEAD_BYTES", str(1024 * 1024))
MAX_ACTIVE_JOBS = _env_int("WHISPER_MAX_ACTIVE_JOBS", "1")
MAX_BATCH_FILES = _env_int("WHISPER_MAX_BATCH_FILES", "25")
MAX_BATCH_UPLOAD_BYTES = _env_int("WHISPER_MAX_BATCH_UPLOAD_BYTES", str(8 * 1024**3))
MAX_AUDIO_SECONDS = _env_seconds("WHISPER_MAX_AUDIO_SECONDS", "7200")
MODEL_CACHE = Path(os.environ.get("WHISPER_MODEL_CACHE", str(Path(__file__).parent.parent / "models")))


def _model_is_cached(repository: str) -> bool:
    snapshots = MODEL_CACHE / f"models--{repository.replace('/', '--')}" / "snapshots"
    if not snapshots.is_dir():
        return False
    weight_suffixes = (".safetensors", ".gguf", ".onnx")
    for snapshot in snapshots.iterdir():
        if not snapshot.is_dir():
            continue
        for artifact in snapshot.iterdir():
            name = artifact.name
            if artifact.is_file() and (name == "model.bin" or name.endswith(weight_suffixes) or
                                       (name.startswith("pytorch_model") and name.endswith(".bin"))):
                return True
    return False


def _cache_folder(repository: str) -> Path:
    """The Hugging Face cache folder for a repository. Refuses any path that resolves outside MODEL_CACHE."""
    root = MODEL_CACHE.resolve()
    name = f"models--{repository.replace('/', '--')}"
    folder = (root / name).resolve()
    if folder.parent != root or folder.name != name:
        raise ValueError("Refusing to touch a path outside the model cache")
    return folder


def _shared_blobs(folder: Path) -> set[Path]:
    """Weights this model keeps in the cache-wide `blobs` folder. Newer huggingface_hub versions store large files there
    once and link to them from every repository that uses them."""
    store = (MODEL_CACHE / "blobs").resolve()
    links = (path for path in (folder / "blobs").glob("*") if path.is_symlink())
    return {target for target in (link.resolve() for link in links) if target.is_file() and store in target.parents}


def _folder_bytes(folder: Path) -> int:
    """Bytes a model uses: the files in its cache folder and the shared weights it links to. Snapshot links are skipped."""
    total = sum(_file_size(path) for path in _shared_blobs(folder))
    for root, _dirs, files in os.walk(folder):
        for name in files:
            path = Path(root, name)
            if not path.is_symlink():
                total += _file_size(path)
    return total


def _remove_model_folder(folder: Path) -> tuple[int, bool]:
    """Delete one cache folder. Returns the bytes it held and whether anything was there."""
    if not folder.is_dir():
        return 0, False
    shared = _shared_blobs(folder)
    freed = _folder_bytes(folder)
    try:
        shutil.rmtree(folder)
        # A shared file goes only when no other repository still links to it.
        kept = set().union(*(_shared_blobs(other) for other in MODEL_CACHE.glob("*--*") if other.is_dir()))
        freed -= sum(_file_size(path) for path in shared & kept)
        for path in shared - kept:
            path.unlink(missing_ok=True)
            path.with_name(f"{path.name}.refs").unlink(missing_ok=True)
    except OSError:
        logger.exception("Could not remove a cached model folder")
        raise HTTPException(500, "Could not remove the cached model files; check file permissions") from None
    return freed, True


def _model_factory(model: str, compute_type: str):
    # Keep the native dependency lazy so API utilities and tests can load without it.
    from faster_whisper import WhisperModel

    device = os.environ.get("WHISPER_DEVICE", "cpu")
    return WhisperModel(MODEL_ALIASES.get(model, model), device=device, compute_type=compute_type,
                        download_root=str(MODEL_CACHE))


def _note_transcribed_part(control: JobControl | None) -> None:
    if control is not None:
        control.finish_part()


class _TimelineControl:
    """Report one part's segments on the full recording so progress does not restart at each part."""

    def __init__(self, control: JobControl | None, offset: float, total_duration: float):
        self._control = control
        self._offset = offset
        self._total_duration = total_duration

    def check(self) -> None:
        if self._control is not None:
            self._control.check()

    def report(self, row: dict[str, Any], duration: float) -> None:
        del duration
        if self._control is None:
            return
        text = str(row.get("text") or "").strip()
        if not text:
            return
        shifted = {**row, "start": float(row["start"]) + self._offset,
                   "end": float(row["end"]) + self._offset, "text": text}
        # A part-relative end would make progress fall back to 0 when the next part starts.
        self._control.report(shifted, self._total_duration)

    @property
    def cancelled(self) -> bool:
        return self._control is not None and self._control.cancelled


class InferenceAdapter(Protocol):
    """Runtime contract: load, warm, and return normalized transcript data."""

    runtime_id: str

    def load(self, model: str, compute_type: str) -> Any: ...
    def warmup(self, instance: Any) -> None: ...
    def transcribe(self, instance: Any, audio: Any, *, language: str | None, beam_size: int,
                   vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   control: JobControl | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]: ...


class FasterWhisperAdapter:
    runtime_id = "faster-whisper"

    def __init__(self, factory: Callable[[str, str], Any] = _model_factory):
        self.factory = factory

    def load(self, model: str, compute_type: str) -> Any:
        return self.factory(model, compute_type)

    def warmup(self, instance: Any) -> None:
        import numpy as np
        segments, _ = instance.transcribe(np.zeros(16000, dtype=np.float32), language="en",
                                           beam_size=1, vad_filter=False)
        list(segments)

    def transcribe(self, instance: Any, audio: Any, *, language: str | None, beam_size: int,
                   vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   control: JobControl | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        segments, info = instance.transcribe(audio, language=language, beam_size=beam_size,
                                             vad_filter=vad_filter, initial_prompt=initial_prompt, task=task)
        duration = float(getattr(info, "duration", 0) or 0)
        rows: list[dict[str, Any]] = []
        for s in segments:
            if control is not None:
                control.check()
            row = {"start": float(s.start), "end": float(s.end), "text": s.text.strip(),
                   "avg_logprob": float(s.avg_logprob), "no_speech_prob": float(s.no_speech_prob)}
            rows.append(row)
            if control is not None:
                control.report(row, duration)
        metadata = {"language": getattr(info, "language", language),
                    "language_probability": getattr(info, "language_probability", None),
                    "duration": getattr(info, "duration", None)}
        return rows, metadata


def _mlx_audio_available() -> bool:
    """MLX-Audio is optional: it needs Apple Silicon and the mlx-audio package."""
    if os.environ.get("WHISPER_DISABLE_MLX") == "1":
        return False
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return False
    return importlib.util.find_spec("mlx_audio") is not None


def _mlx_snapshot(repository: str) -> str:
    # Download into MODEL_CACHE so _model_is_cached sees MLX checkpoints like other runtimes.
    from huggingface_hub import snapshot_download

    return snapshot_download(repo_id=repository, cache_dir=str(MODEL_CACHE))


def _mlx_loader(path: str) -> Any:
    from mlx_audio.stt import load

    return load(path)


def _mlx_to_array(audio: Any) -> Any:
    import mlx.core as mx
    import numpy as np

    return mx.array(np.asarray(audio, dtype=np.float32))


def _mlx_rows(result: Any, duration: float) -> list[dict[str, Any]]:
    """Normalize MLX-Audio output (timed sentences, segments, or plain text) to job segments."""

    def row(start: Any, end: Any, text: Any) -> dict[str, Any]:
        return {"start": float(start), "end": float(end), "text": str(text).strip(),
                "avg_logprob": None, "no_speech_prob": None}

    sentences = [s for s in (getattr(result, "sentences", None) or []) if str(getattr(s, "text", "")).strip()]
    if sentences:
        return [row(s.start, s.end, s.text) for s in sentences]
    rows = []
    for segment in getattr(result, "segments", None) or []:
        if not isinstance(segment, dict):
            continue
        text = str(segment.get("text", "")).strip()
        if text:
            rows.append(row(segment.get("start", segment.get("start_time", 0.0)),
                            segment.get("end", segment.get("end_time", duration)), text))
    if rows:
        return rows
    text = str(getattr(result, "text", "") or "").strip()
    return [row(0.0, duration, text)] if text else []


@dataclass
class _MlxInstance:
    repository: str
    model: Any
    language_hint: str


class MlxAudioAdapter:
    """Optional Apple Silicon runtime for MLX-Audio speech models (Parakeet, Qwen3-ASR).

    Whisper-only controls (compute type, beam size, VAD, vocabulary prompt) do not apply here
    and are ignored; the API reports them as unsupported through the runtime capabilities.
    """

    runtime_id = "mlx-audio"
    device = "metal"  # MLX runs on Apple's Metal GPU backend
    WARMUP_SAMPLES = 16000
    SAMPLE_RATE = 16000

    def __init__(self, snapshot: Callable[[str], str] = _mlx_snapshot,
                 loader: Callable[[str], Any] = _mlx_loader,
                 to_array: Callable[[Any], Any] = _mlx_to_array):
        self.snapshot = snapshot
        self.loader = loader
        self.to_array = to_array

    def load(self, model: str, compute_type: str) -> Any:
        del compute_type  # CTranslate2 quantization does not apply to MLX checkpoints.
        loaded = self.loader(self.snapshot(model))
        capabilities = model_capabilities(self.runtime_id, (MODEL_CATALOG_BY_ID.get(model) or {}).get("capabilities"))
        return _MlxInstance(repository=model, model=loaded, language_hint=capabilities["languageHint"])

    def warmup(self, instance: Any) -> None:
        import numpy as np

        instance.model.generate(self.to_array(np.zeros(self.WARMUP_SAMPLES, dtype=np.float32)))

    @staticmethod
    def _language_argument(instance: _MlxInstance, language: str | None) -> str | None:
        if instance.language_hint != "names" or not language or language.lower() == "auto":
            return None
        name = MLX_LANGUAGE_NAMES.get(language.lower())
        if name is None:
            raise ValueError(f"Language {language} is not supported by {instance.repository}")
        supported = getattr(getattr(instance.model, "config", None), "support_languages", None) or []
        if supported and name.lower() not in {entry.lower() for entry in supported}:
            raise ValueError(f"Language {name} is not supported by {instance.repository}")
        return name

    def transcribe(self, instance: Any, audio: Any, *, language: str | None, beam_size: int,
                   vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   control: JobControl | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        del beam_size, vad_filter, initial_prompt, task  # Whisper-only controls do not apply to MLX models.
        kwargs = {}
        language_name = self._language_argument(instance, language)
        if language_name:
            kwargs["language"] = language_name
        duration = len(audio) / self.SAMPLE_RATE
        if control is not None:
            control.check()
        # generate() is a single call with no per-segment hook, so cancellation can only be
        # honoured before and after it. Progress is reported as indeterminate for this runtime.
        result = instance.model.generate(self.to_array(audio), **kwargs)
        if control is not None:
            control.check()
        detected = getattr(result, "language", None)
        if isinstance(detected, (list, tuple)):
            detected = detected[0] if detected else None
        if isinstance(detected, str) and detected:
            detected = MLX_LANGUAGE_CODES.get(detected.lower(), detected.lower())
        metadata = {"language": detected or language, "language_probability": None, "duration": duration}
        return _mlx_rows(result, duration), metadata


def _default_adapters(factory: Callable[[str, str], Any]) -> dict[str, InferenceAdapter]:
    adapters: dict[str, InferenceAdapter] = {FasterWhisperAdapter.runtime_id: FasterWhisperAdapter(factory)}
    if _mlx_audio_available():
        adapters[MlxAudioAdapter.runtime_id] = MlxAudioAdapter()
    return adapters


class ModelBusy(Exception):
    """Another model load or inference holds the model manager."""


_PCM_RATE = 16000
_PCM_BYTES = 4


def _require_decode_space(seconds: float) -> None:
    expected_bytes = int(seconds * _PCM_RATE * _PCM_BYTES)
    free_bytes = shutil.disk_usage(tempfile.gettempdir()).free
    if free_bytes < expected_bytes + 64 * 1024 * 1024:
        raise RuntimeError("Not enough free disk space to decode this audio; free space and retry")


@contextmanager
def _pcm_directory():
    """A temporary directory for one decode. The sweep leaves it alone while this process holds it."""
    try:
        temporary = tempfile.TemporaryDirectory(prefix=f"stt-pcm-{os.getpid()}-")
    except OSError as exc:
        raise RuntimeError("Could not create temporary storage for audio decoding") from exc
    path = Path(temporary.name)
    tracked = [path]
    try:
        resolved = path.resolve()
        if resolved != path:
            tracked.append(resolved)
    except OSError:
        pass
    for item in tracked:
        _track_upload(item)
    try:
        yield temporary.name
    finally:
        try:
            temporary.cleanup()
        finally:
            for item in tracked:
                _untrack_upload(item)


def _terminate_ffmpeg_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        process.wait(timeout=5)
    except Exception:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            process.wait(timeout=5)
        except Exception:
            pass


class DecodeFailed(RuntimeError):
    """ffmpeg reported an error in the audio itself."""


def _decode(command: list[str], path: Path, pcm_path: Path, timeout: float, control: JobControl | None = None,
            *, start: float = 0.0, limit: float | None = None) -> None:
    """Decode audio to `pcm_path`. A damaged file is decoded again past its errors, so one bad spot does not cost the
    whole recording; the job then says that text may be missing. `start` and `limit` name the part being read."""
    damaged = False
    try:
        log = _run_ffmpeg(command, path, timeout, control)
    except DecodeFailed as strict_error:
        log = ""
        pcm_path.unlink(missing_ok=True)
        try:
            log = _run_ffmpeg([part for part in command if part != "-xerror"], path, timeout, control)
            damaged = not audio_timeline.harmless(log, path, start=start)
        except DecodeFailed:
            damaged = True  # whatever it could read is in the file
        if not pcm_path.is_file() or not pcm_path.stat().st_size:
            raise strict_error from None
    written = pcm_path.stat().st_size / (_PCM_RATE * _PCM_BYTES) if pcm_path.is_file() else 0.0
    # Some formats hide damage: ffmpeg skips it and reports success.
    if damaged or media_scan.scan(path).damaged or audio_timeline.lost_audio(log, written, start=start, limit=limit):
        logger.warning("Decoded a damaged recording past its errors")
        if control is not None:
            control.audio_damaged = True
    if limit is not None and written > limit + 0.1:  # a damaged clock stretched the part over the ones after it
        os.truncate(pcm_path, round(limit * _PCM_RATE) * _PCM_BYTES)


def _read_log(log_file) -> str:
    """The start and end of an ffmpeg log. A badly damaged file can fill the middle with millions of errors."""
    size = log_file.seek(0, os.SEEK_END)
    log_file.seek(0)
    text = log_file.read(65536)
    if size > 65536:
        log_file.seek(max(65536, size - 65536))
        text += b"\n" + log_file.read()
    return text.decode("utf-8", errors="replace")


def _run_ffmpeg(command: list[str], path: Path, timeout: float, control: JobControl | None = None) -> str:
    """Run one ffmpeg argument list and return its log. Local paths in the decoder error are redacted."""
    try:
        with tempfile.TemporaryFile(mode="w+b") as error_log:
            try:
                if control is None:
                    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=error_log, check=True, timeout=timeout)
                else:
                    process = subprocess.Popen(
                        command, stdout=subprocess.DEVNULL, stderr=error_log, start_new_session=True,
                    )
                    deadline = time.monotonic() + timeout
                    try:
                        while True:
                            code = process.poll()
                            if code is not None:
                                if code != 0:
                                    raise subprocess.CalledProcessError(code, command)
                                break
                            if control.cancelled:
                                _terminate_ffmpeg_group(process)
                                raise JobCancelled("Transcription was cancelled")
                            if time.monotonic() >= deadline:
                                _terminate_ffmpeg_group(process)
                                raise subprocess.TimeoutExpired(command, timeout)
                            time.sleep(0.05)
                    except JobCancelled:
                        raise
                    except subprocess.TimeoutExpired:
                        raise
                    except subprocess.CalledProcessError:
                        raise
            except FileNotFoundError as exc:
                raise RuntimeError("ffmpeg is required to decode audio; install it and retry") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Audio decoding timed out; try a shorter or simpler audio file") from exc
            except subprocess.CalledProcessError as exc:
                log = _read_log(error_log)
                detail = (audio_timeline.errors(log) or log).strip()[-8192:]
                detail = detail.replace(str(path), "uploaded audio")
                raise DecodeFailed(f"Audio decoding failed: {detail or 'ffmpeg could not decode this file'}") from exc
            return _read_log(error_log)
    except JobCancelled:
        raise
    except OSError as exc:
        raise RuntimeError("Could not write temporary decoded audio; check available disk space") from exc


def _bounded_decode_command(path: Path, pcm_path: Path, decode_limit_seconds: float) -> list[str]:
    return ["ffmpeg", "-nostdin", *audio_timeline.LOG_ARGS, "-xerror", *audio_timeline.INPUT_ARGS,
            *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
            *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.FILTER_ARGS, "-f", "f32le", "-ac", "1", "-ar", "16000",
            "-t", str(decode_limit_seconds), "-y", str(pcm_path)]


def _part_decode_command(path: Path, pcm_path: Path, start: float, length: float) -> list[str]:
    # -ss and -t are input options so ffmpeg does not decode the rest of the file into this part, where that is exact.
    seek, cut = audio_timeline.seek_args(path, start, length)
    return ["ffmpeg", "-nostdin", *audio_timeline.LOG_ARGS, "-xerror", *audio_timeline.INPUT_ARGS,
            *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
            *seek, "-i", str(path),
            *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.FILTER_ARGS, *cut, "-f", "f32le", "-ac", "1", "-ar", "16000",
            "-y", str(pcm_path)]


class NoSamples(RuntimeError):
    """ffmpeg ran but the audio held nothing to transcribe."""


def _map_pcm(pcm_path: Path):
    import numpy as np

    try:
        pcm_bytes = pcm_path.stat().st_size
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg did not produce decoded audio; check the input file") from exc
    if pcm_bytes == 0:
        raise NoSamples("Audio decoder produced no samples; check the input file")
    if pcm_bytes % _PCM_BYTES:
        raise RuntimeError("Audio decoder produced invalid PCM data")
    try:
        audio = np.memmap(pcm_path, dtype=np.float32, mode="r", shape=(pcm_bytes // _PCM_BYTES,))
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the temporary decoded audio; free disk space and retry") from exc
    return audio, pcm_bytes / (_PCM_RATE * _PCM_BYTES)


_SILENCE_STDERR_CAP = 1024 * 1024


def _parse_silence_midpoints(stderr: bytes, path: Path) -> list[float]:
    detail = stderr.decode("utf-8", errors="replace").replace(str(path), "uploaded audio")
    pauses: list[float] = []
    pending: float | None = None
    for line in detail.splitlines():
        start = re.search(r"silence_start: (-?[\d.]+)", line)
        if start:
            pending = float(start.group(1))
            continue
        end = re.search(r"silence_end: (-?[\d.]+)", line)
        if end and pending is not None:
            pauses.append((pending + float(end.group(1))) / 2)
            pending = None
    return pauses


def _accumulate_silence_stderr(chunk: bytes, stored: bytearray, *, cap: int, overflow: list[bool]) -> None:
    if not chunk or overflow[0]:
        return
    room = cap - len(stored)
    if len(chunk) <= room:
        stored.extend(chunk)
    else:
        stored.extend(chunk[:room])
        overflow[0] = True


def _read_available_silence_stderr(stderr) -> bytes:
    import select

    collected = bytearray()
    while stderr is not None:
        try:
            ready, _, _ = select.select([stderr], [], [], 0)
        except (ValueError, OSError):
            break
        if not ready:
            break
        chunk = stderr.read1(4096)  # read() would wait for 4096 bytes and hold up a cancel
        if not chunk:
            break
        collected.extend(chunk)
    return bytes(collected)


def _silence_midpoints(path: Path, duration: float, control: JobControl | None = None) -> list[float]:
    """Midpoints of pauses at least 0.4 s long, below -35 dB. An empty list means fixed boundaries."""
    command = ["ffmpeg", "-nostdin", "-hide_banner", *audio_timeline.INPUT_ARGS, *audio_timeline.probe_args(path),
               "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
               *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.SILENCE_ARGS, "-f", "null", "-"]
    timeout = max(300.0, duration * 2)
    if control is None:
        try:
            result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout)
        except Exception:
            # A missing pause list still leaves fixed boundaries. The part decode reports a real ffmpeg failure.
            logger.debug("Silence detection failed; using fixed part boundaries", exc_info=True)
            return []
        return _parse_silence_midpoints(result.stderr or b"", path)

    stored = bytearray()
    overflow = [False]
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   start_new_session=True)
    except Exception:
        logger.debug("Silence detection failed; using fixed part boundaries", exc_info=True)
        return []

    deadline = time.monotonic() + timeout
    try:
        while True:
            if process.stderr is not None:
                chunk = _read_available_silence_stderr(process.stderr)
                _accumulate_silence_stderr(chunk, stored, cap=_SILENCE_STDERR_CAP, overflow=overflow)

            code = process.poll()
            if code is not None:
                if process.stderr is not None:
                    while True:
                        chunk = process.stderr.read(4096)
                        if not chunk:
                            break
                        if overflow[0]:
                            continue
                        _accumulate_silence_stderr(chunk, stored, cap=_SILENCE_STDERR_CAP, overflow=overflow)
                if overflow[0] or code != 0:
                    logger.debug("Silence detection failed; using fixed part boundaries")
                    return []
                return _parse_silence_midpoints(bytes(stored), path)

            if control.cancelled:
                _terminate_ffmpeg_group(process)
                raise JobCancelled("Transcription was cancelled")
            if time.monotonic() >= deadline:
                _terminate_ffmpeg_group(process)
                logger.debug("Silence detection failed; using fixed part boundaries", exc_info=True)
                return []
            time.sleep(0.05)
    except JobCancelled:
        raise
    except Exception:
        logger.debug("Silence detection failed; using fixed part boundaries", exc_info=True)
        try:
            _terminate_ffmpeg_group(process)
        except Exception:
            pass
        return []


def _find_cut_points(path: Path, duration: float, chunk_seconds: float,
                     control: JobControl | None = None) -> list[float]:
    """Choose a cut near each boundary, preferring the middle of a pause, and never past the limit."""
    targets = [index * chunk_seconds for index in range(1, math.ceil(duration / chunk_seconds))]
    if not targets:
        return []
    window = min(120.0, chunk_seconds * 0.25)
    pauses = _silence_midpoints(path, duration, control)
    cuts: list[float] = []
    for target in targets:
        previous = cuts[-1] if cuts else 0.0
        latest = previous + chunk_seconds
        candidates = [pause for pause in pauses
                      if abs(pause - target) <= window and previous + 1.0 < pause <= latest and pause < duration]
        chosen = min(candidates, key=lambda pause: abs(pause - target)) if candidates else min(target, latest)
        if cuts and chosen <= cuts[-1] + 1.0:
            chosen = min(target, latest)
        chosen = min(chosen, latest)
        if chosen <= previous or chosen >= duration:
            continue
        cuts.append(chosen)
    return cuts


def _part_spans(cuts: list[float], duration: float, chunk_seconds: float) -> list[tuple[float, float]]:
    """Return (start, length) pairs. Each length is at most chunk_seconds and the spans cover the file."""
    points = [0.0]
    for cut in cuts:
        if points[-1] + 1e-3 < cut < duration:
            points.append(cut)
    if duration - points[-1] > 1e-3:
        points.append(duration)
    spans: list[tuple[float, float]] = []
    for start, end in zip(points, points[1:]):
        cursor = start
        while end - cursor > chunk_seconds + 1e-3:
            spans.append((cursor, chunk_seconds))
            cursor += chunk_seconds
        remaining = end - cursor
        if remaining > 1e-3:
            spans.append((cursor, remaining))
    return spans


def _with_offset(rows: list[dict[str, Any]], offset: float) -> list[dict[str, Any]]:
    kept = []
    for row in rows:
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        kept.append({**row, "start": float(row["start"]) + offset,
                     "end": float(row["end"]) + offset, "text": text})
    return kept


def _take_language(chosen: tuple[Any, Any], meta: dict[str, Any]) -> tuple[Any, Any]:
    language, probability = chosen
    detected = meta.get("language")
    if language is None and detected:
        return detected, meta.get("language_probability")
    return chosen


def _chunk_meta(language_state: tuple[Any, Any], duration: float, chunk_count: int) -> dict[str, Any]:
    language, probability = language_state
    return {"language": language, "language_probability": probability,
            "duration": duration, "chunk_count": chunk_count}


class ModelManager:
    def __init__(self, factory: Callable[[str, str], Any] = _model_factory,
                 adapters: dict[str, InferenceAdapter] | None = None):
        self.adapters = adapters if adapters is not None else _default_adapters(factory)
        self._models: dict[tuple[str, str, str], Any] = {}
        self._state_lock = threading.Lock()
        self._operation_lock = threading.RLock()

    @contextmanager
    def exclusive(self):
        """Hold the operation lock without waiting. Raises ModelBusy if a load or inference is in progress."""
        if not self._operation_lock.acquire(blocking=False):
            raise ModelBusy()
        try:
            yield
        finally:
            self._operation_lock.release()

    def evict(self, model: str) -> list[dict[str, str]]:
        """Drop the resident instances of one model and leave the others loaded. Call inside exclusive()."""
        with self._state_lock:
            keys = [key for key in self._models if key[0] == model]
            released = [{"model": m, "compute_type": c, "runtime": r} for m, c, r in keys]
            for key in keys:
                del self._models[key]
        if released:
            gc.collect()
            _release_accelerator_cache()
        return released

    def get(self, model: str, compute_type: str, runtime: str = "faster-whisper"):
        adapter = self.adapters.get(runtime)
        if adapter is None:
            raise ValueError(f"Inference runtime is unavailable: {runtime}")
        key = (model, compute_type, runtime)
        with self._operation_lock:
            with self._state_lock:
                if key in self._models:
                    return self._models[key]
                # Drop the previous resident reference before allocating another model.
                self._models.clear()
            _release_accelerator_cache()
            instance = adapter.load(model, compute_type)
            with self._state_lock:
                self._models[key] = instance
            return instance

    def load(self, model: str, compute_type: str, runtime: str = "faster-whisper") -> dict[str, Any]:
        # Keep the lock through replacement and warmup so another request cannot
        # evict this model while its native runtime is initializing.
        with self._operation_lock:
            adapter = self.adapters.get(runtime)
            if adapter is None:
                raise ValueError(f"Inference runtime is unavailable: {runtime}")
            instance = self.get(model, compute_type, runtime)
            try:
                adapter.warmup(instance)
            except BaseException:
                # A model that failed warmup must not stay resident or be reported as loaded.
                instance = None
                with self._state_lock:
                    self._models.pop((model, compute_type, runtime), None)
                gc.collect()
                _release_accelerator_cache()
                raise
            return {"model": model, "compute_type": compute_type, "loaded": True,
                    "runtime": runtime, "warmup": "complete",
                    # An adapter that knows its accelerator reports it; the rest use WHISPER_DEVICE.
                    "device": getattr(adapter, "device", None) or os.environ.get("WHISPER_DEVICE", "cpu")}

    def transcribe(self, path: Path, *, model: str, compute_type: str, language: str | None,
                   beam_size: int, vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   runtime: str = "faster-whisper", control: JobControl | None = None):
        if control is not None:
            control.check()
        duration = _probe_audio_duration(path, control)
        kwargs = dict(model=model, compute_type=compute_type, runtime=runtime, control=control,
                      options=dict(language=language, beam_size=beam_size, vad_filter=vad_filter,
                                   initial_prompt=initial_prompt, task=task))
        if duration <= MAX_AUDIO_SECONDS:
            return self._transcribe_within_limit(path, duration=duration, **kwargs)
        return self._transcribe_in_parts(path, duration=duration, **kwargs)

    def _open_runtime(self, runtime: str, model: str, compute_type: str):
        adapter = self.adapters.get(runtime)
        if adapter is None:
            raise ValueError(f"Inference runtime is unavailable: {runtime}")
        return adapter, self.get(model, compute_type, runtime)

    def _infer(self, adapter, instance, audio, *, options: dict[str, Any], control):
        """Run one decoded part. `options` holds the request's language, beam_size, vad_filter, initial_prompt and task."""
        if control is not None:
            control.check()
        return adapter.transcribe(instance, audio, **options,
                                  **({"control": control} if control is not None else {}))

    def _transcribe_within_limit(self, path: Path, *, duration: float, model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        # One decode, one inference. The -t cap stays so a wrong probe cannot fill the disk.
        decode_limit_seconds = MAX_AUDIO_SECONDS + 5
        _require_decode_space(min(duration, decode_limit_seconds))
        with _pcm_directory() as temp_name:
            pcm_path = Path(temp_name) / "audio.f32"
            timeout = max(120, min(duration, decode_limit_seconds) * 3)
            _decode(_bounded_decode_command(path, pcm_path, decode_limit_seconds), path, pcm_path, timeout, control,
                    limit=decode_limit_seconds)
            audio, decoded_seconds = _map_pcm(pcm_path)
            try:
                if decoded_seconds <= MAX_AUDIO_SECONDS:
                    with self._operation_lock:
                        adapter, instance = self._open_runtime(runtime, model, compute_type)
                        rows, meta = self._infer(
                            adapter, instance, audio, options=options, control=control)
                    _note_transcribed_part(control)
                    return rows, {**meta, "chunk_count": 1}
                collected, language_state, parts = self._transcribe_slices(
                    audio, total_duration=decoded_seconds, model=model, compute_type=compute_type,
                    options=options, runtime=runtime, control=control)
            finally:
                audio._mmap.close()
            if decoded_seconds + 0.05 < decode_limit_seconds:
                return collected, _chunk_meta(language_state, decoded_seconds, parts)
            # The probe was short and the safety cap was filled, so keep reading one part at a time.
            pcm_path.unlink(missing_ok=True)
            tail, language_state, tail_parts, covered = self._transcribe_until_end(
                path, pcm_path, start=decoded_seconds, language_state=language_state,
                model=model, compute_type=compute_type, options=options, runtime=runtime, control=control)
            return collected + tail, _chunk_meta(language_state, covered, parts + tail_parts)

    def _transcribe_slices(self, audio, *, total_duration: float, model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        max_samples = max(1, int(MAX_AUDIO_SECONDS * _PCM_RATE))
        collected: list[dict[str, Any]] = []
        language_state: tuple[Any, Any] = (None, None)
        parts = 0
        with self._operation_lock:
            adapter, instance = self._open_runtime(runtime, model, compute_type)
            offset_samples = 0
            total_samples = len(audio)
            while offset_samples < total_samples:
                if control is not None:
                    control.check()
                offset = offset_samples / _PCM_RATE
                timeline = _TimelineControl(control, offset, total_duration)
                rows, meta = self._infer(
                    adapter, instance, audio[offset_samples:offset_samples + max_samples],
                    options=options, control=timeline)
                collected.extend(_with_offset(rows, offset))
                language_state = _take_language(language_state, meta)
                parts += 1
                _note_transcribed_part(control)
                offset_samples += max_samples
        return collected, language_state, parts

    def _transcribe_in_parts(self, path: Path, *, duration: float, model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        spans = _part_spans(_find_cut_points(path, duration, MAX_AUDIO_SECONDS, control),
                            duration, MAX_AUDIO_SECONDS)
        if not spans:
            raise RuntimeError("Audio duration must be greater than zero")
        collected: list[dict[str, Any]] = []
        language_state: tuple[Any, Any] = (None, None)
        unreadable: Exception | None = None
        decoded_parts = 0
        with _pcm_directory() as temp_name:
            pcm_path = Path(temp_name) / "audio.f32"
            with self._operation_lock:
                adapter, instance = self._open_runtime(runtime, model, compute_type)
                for start, length in spans:
                    if control is not None:
                        control.check()
                    _require_decode_space(length)
                    try:
                        _decode(_part_decode_command(path, pcm_path, start, length), path, pcm_path,
                                max(120, length * 3), control, start=start, limit=length)
                        audio, _decoded = _map_pcm(pcm_path)
                    except (DecodeFailed, NoSamples) as exc:
                        # A cut-off or damaged part must not cost the parts that can be read.
                        unreadable = unreadable or exc
                        # A video can outlast its sound, so an empty part alone is not damage; _decode checks that.
                        if control is not None and isinstance(exc, DecodeFailed):
                            control.audio_damaged = True
                        continue
                    decoded_parts += 1
                    try:
                        timeline = _TimelineControl(control, start, duration)
                        rows, meta = self._infer(
                            adapter, instance, audio, options=options, control=timeline)
                    finally:
                        audio._mmap.close()
                        pcm_path.unlink(missing_ok=True)
                    collected.extend(_with_offset(rows, start))
                    language_state = _take_language(language_state, meta)
                    _note_transcribed_part(control)
        if not decoded_parts and unreadable is not None:
            raise unreadable
        return collected, _chunk_meta(language_state, duration, decoded_parts)

    def _transcribe_until_end(self, path: Path, pcm_path: Path, *, start: float,
                              language_state: tuple[Any, Any], model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        """Decode the rest of a file whose probe was too short, one limited part at a time."""
        collected: list[dict[str, Any]] = []
        parts = 0
        cursor = start
        length = MAX_AUDIO_SECONDS
        with self._operation_lock:
            adapter, instance = self._open_runtime(runtime, model, compute_type)
            while True:
                if control is not None:
                    control.check()
                _require_decode_space(length)
                try:
                    _decode(_part_decode_command(path, pcm_path, cursor, length), path, pcm_path,
                            max(120, length * 3), control)
                except RuntimeError as exc:
                    # Seeking past the end can fail under -xerror. Keep the audio already transcribed.
                    message = str(exc).lower()
                    if "disk" in message or "temporary" in message or "timed out" in message:
                        raise
                    break
                try:
                    audio, decoded = _map_pcm(pcm_path)
                except RuntimeError as exc:
                    if "no samples" in str(exc) or "did not produce" in str(exc):
                        break
                    raise
                try:
                    if decoded <= 0.01:
                        break
                    timeline = _TimelineControl(control, cursor, max(start, cursor + decoded))
                    rows, meta = self._infer(
                        adapter, instance, audio, options=options, control=timeline)
                finally:
                    audio._mmap.close()
                    pcm_path.unlink(missing_ok=True)
                collected.extend(_with_offset(rows, cursor))
                language_state = _take_language(language_state, meta)
                parts += 1
                _note_transcribed_part(control)
                if decoded < 0.01:
                    break
                cursor += decoded
                if decoded + 0.05 < length:
                    break
        return collected, language_state, parts, cursor

    def snapshot(self) -> list[dict[str, str]]:
        with self._state_lock:
            return [{"model": model, "compute_type": compute_type, "runtime": runtime}
                    for model, compute_type, runtime in self._models]

    def unload(self) -> dict[str, Any]:
        """Drop every resident model and release accelerator caches. Waits for any running inference."""
        with self._operation_lock:
            with self._state_lock:
                released = [{"model": model, "compute_type": compute_type, "runtime": runtime}
                            for model, compute_type, runtime in self._models]
                self._models.clear()
            gc.collect()
            _release_accelerator_cache()
        return {"unloaded": released, "loaded_models": []}


def _release_accelerator_cache() -> None:
    """Return MLX's cached Metal buffers after a model is dropped. No-op when MLX was never imported."""
    if "mlx.core" not in sys.modules:
        return
    try:
        import mlx.core as mx
        clear = getattr(mx, "clear_cache", None) or getattr(getattr(mx, "metal", None), "clear_cache", None)
        if callable(clear):
            clear()
    except Exception:
        logger.debug("Could not release MLX cached buffers", exc_info=True)


def _download_error(exc: BaseException) -> str | None:
    """Say what to do when Hugging Face could not supply a model. Its own messages talk about snapshots and settings."""
    names, seen = set(), set()
    cause: BaseException | None = exc
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        names.update(kind.__name__ for kind in type(cause).__mro__)
        cause = cause.__cause__ or cause.__context__
    # Checked first: the loader answers a missing repository by looking for a local copy, which then fails too.
    if "GatedRepoError" in names:
        return "This model needs its licence accepted on Hugging Face before it can be downloaded. Choose another model."
    if "RepositoryNotFoundError" in names:
        return "Hugging Face has no public model with this name. Check the spelling, or choose another model."
    if "LocalEntryNotFoundError" in names:
        return ("This model is not downloaded yet and could not be downloaded now. Check the internet connection and try "
                "again, or choose a model that is already downloaded.")
    return None


def _public_error(exc: Exception) -> str:
    """Keep useful diagnostics without returning local server paths."""
    if explained := _download_error(exc):
        return explained
    message = str(exc).replace(str(MODEL_CACHE), "<model cache>")
    # The temporary directory is whatever TMPDIR says (on macOS, a per-user folder), so redact it too.
    temp_roots = {tempfile.gettempdir(), str(Path(tempfile.gettempdir()).resolve()), "/tmp", "/private/tmp"}
    alternatives = "|".join(re.escape(root.rstrip("/")) for root in sorted(temp_roots, key=len, reverse=True))
    message = re.sub(rf"(?:{alternatives})/whisper-upload-[^\s:'\"]+", "<uploaded audio>", message)
    message = re.sub(rf"(?:{alternatives})/(?:stt-pcm|stt-diarize)-[^\s:'\"]+", "<path>", message)
    # Any other absolute path, including ones outside the temp roots.
    message = diarization.redact_paths(message)
    return message[:1000] or exc.__class__.__name__


def _require_audio(paths: list[Path], names: list[str] | None = None) -> None:
    """Refuse uploads with no audio track before they are queued, so the failure is immediate and clear.
    `names` are the files' own names, given when there are several, so the message says which one to remove."""
    labels = dict(zip(paths, names or []))
    for path in paths:
        label = f"{labels[path]}: " if path in labels else ""
        try:
            info = _ffprobe_media(path)
        except RuntimeError as exc:
            for other in paths:
                other.unlink(missing_ok=True)
            raise HTTPException(422, label + _public_error(exc)) from exc
        if not info["has_audio"]:
            for other in paths:
                other.unlink(missing_ok=True)
            raise HTTPException(422, f"{label}The file has no audio track to transcribe.")


def _normalize_language(language: str | None) -> str | None:
    """Return a Whisper language code, or None for auto-detection. Unknown codes are refused before any upload is stored."""
    if language is None:
        return None
    if len(language) > 20:
        raise HTTPException(422, "language must be at most 20 characters")
    code = language.strip().lower()
    if code in ("", "auto"):
        return None
    if code not in WHISPER_LANGUAGE_CODES:
        raise HTTPException(422, f"Unknown language code '{code}'. Use a code such as en or vi, or auto to detect it.")
    return code


def _require_model_language(model: str, runtime: str, language: str | None) -> None:
    """Refuse a language this model cannot accept, before any upload is stored."""
    if language is None:
        return
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    if catalog_model and catalog_model.get("languages") == "English" and language != "en":
        raise HTTPException(422, "This model accepts only English. Use en, or auto to detect the language.")
    if runtime == "mlx-audio" and language not in MLX_LANGUAGE_NAMES:
        raise HTTPException(422, f"Language '{language}' is not supported by this model. "
                                  "Use a supported code, or auto to detect the language.")


def _normalize_task(task: str, model: str, runtime: str) -> str:
    """"transcribe", or "translate" for English text. Refused for a model that would ignore it and return the original."""
    if task not in ("transcribe", "translate"):
        raise HTTPException(422, "task must be transcribe or translate")
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    known = (catalog_model.get("controls") or {}).get("translation", False) if catalog_model else True
    if task == "translate" and (runtime != "faster-whisper" or not known):
        raise HTTPException(422, "This model cannot translate. Use a multilingual Whisper model such as small, "
                                 "medium or large-v3.")
    return task


def _check_initial_prompt(initial_prompt: str | None) -> None:
    if initial_prompt is not None and len(initial_prompt) > MAX_INITIAL_PROMPT_CHARS:
        raise HTTPException(422, f"initial_prompt must be at most {MAX_INITIAL_PROMPT_CHARS} characters")


@dataclass(frozen=True)
class AcceptedControls:
    beam_size: int | None
    vad_filter: bool | None
    initial_prompt: str | None
    ignored: list[str]


def _accept_controls(model: str, runtime: str, beam_size: int, vad_filter: bool,
                     initial_prompt: str | None) -> AcceptedControls:
    """Accept Whisper-only controls the runtime cannot apply. They are stored as NULL and reported by name."""
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    capabilities = model_capabilities(runtime, catalog_model.get("capabilities") if catalog_model else None)
    ignored: list[str] = []
    if not capabilities["beamSize"]:
        if beam_size != DEFAULT_BEAM_SIZE:
            ignored.append("beam_size")
        beam_size = None
    if not capabilities["vad"]:
        if vad_filter:
            ignored.append("vad_filter")
        vad_filter = None
    if not capabilities["initialPrompt"]:
        if initial_prompt:
            ignored.append("initial_prompt")
        initial_prompt = None
    return AcceptedControls(beam_size, vad_filter, initial_prompt, ignored)


def _require_diarization(requested: bool, runtime: str) -> None:
    if not requested:
        return
    if not RUNTIME_CAPABILITIES.get(runtime, {}).get("timedSegments", False):
        # Labels are matched to segment times; an untimed result would give every segment one speaker.
        raise HTTPException(422, f"Speaker labels need timed segments, and the {runtime} runtime returns one "
                                 "untimed segment. Use a faster-whisper model.")
    state = diarization.availability()
    if not state["available"]:
        raise HTTPException(422, state["reason"])


def _run_diarization(job: Job, path: Path, duration: float | None) -> dict[str, Any]:
    """Attach speaker labels to a finished transcript. A failure keeps the transcript and records the reason."""
    report: dict[str, Any] = {"model": diarization.MODEL_ID, "license": diarization.MODEL_LICENSE}
    try:
        turns = diarization.diarize_file(path, seconds=duration, should_stop=lambda: job.cancel_requested,
                                         cache_dir=MODEL_CACHE)
    except Exception as exc:
        if job.cancel_requested:
            return {**report, "status": "cancelled", "speakers": 0}
        logger.exception("Speaker labelling failed for job %s; keeping the transcript", job.id)
        reason = diarization.redact_paths(_public_error(exc))
        return {**report, "status": "failed", "speakers": 0, "reason": reason}
    speakers = diarization.attach_speakers(job.segments, turns)
    if not speakers and job.segments:
        report["reason"] = "No voices could be told apart in this recording, so its lines have no speaker labels."
    return {**report, "status": "completed", "speakers": speakers}


def _read_pipe_bytes(pipe, limit: int) -> tuple[bytes, bool]:
    """Read at most limit bytes. The second value is true when more data was waiting."""
    if pipe is None:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    while total < limit:
        piece = pipe.read(min(65536, limit - total))
        if not piece:
            break
        chunks.append(piece)
        total += len(piece)
    extra = pipe.read(1)
    if extra:
        return b"".join(chunks), True
    return b"".join(chunks), False


def _stop_ffprobe(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _run_ffprobe(command: list[str], timeout: float, control: JobControl | None = None) -> subprocess.CompletedProcess:
    """Run ffprobe and stop after 1 MiB of stdout. The refusal does not include a local path."""
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        raise
    stdout_box: list[tuple[bytes, bool]] = []
    stderr_box: list[tuple[bytes, bool]] = []

    def read_stdout() -> None:
        data, over = _read_pipe_bytes(process.stdout, _FFPROBE_STDOUT_LIMIT)
        stdout_box.append((data, over))
        if over:
            _stop_ffprobe(process)

    def read_stderr() -> None:
        data, over = _read_pipe_bytes(process.stderr, _FFPROBE_STDOUT_LIMIT)
        stderr_box.append((data, over))
        if over:
            _stop_ffprobe(process)

    threads = [threading.Thread(target=read_stdout), threading.Thread(target=read_stderr)]
    for thread in threads:
        thread.start()
    timed_out: subprocess.TimeoutExpired | None = None
    try:
        if control is None:
            try:
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                timed_out = exc
                _stop_ffprobe(process)
                returncode = process.poll() if process.poll() is not None else -1
        else:
            deadline = time.monotonic() + timeout
            returncode: int | None = None
            while True:
                code = process.poll()
                if code is not None:
                    returncode = code
                    break
                if control.cancelled:
                    _stop_ffprobe(process)
                    raise JobCancelled("Transcription was cancelled")
                if time.monotonic() >= deadline:
                    timed_out = subprocess.TimeoutExpired(command, timeout)
                    _stop_ffprobe(process)
                    returncode = process.poll() if process.poll() is not None else -1
                    break
                time.sleep(0.05)
    except JobCancelled:
        for thread in threads:
            thread.join()
        raise
    for thread in threads:
        thread.join()
    stdout, stdout_over = stdout_box[0] if stdout_box else (b"", False)
    stderr, stderr_over = stderr_box[0] if stderr_box else (b"", False)
    if stdout_over or stderr_over or len(stdout) > _FFPROBE_STDOUT_LIMIT:
        raise RuntimeError("ffprobe output exceeded 1 MiB")
    if timed_out is not None:
        raise timed_out
    if returncode != 0:
        raise subprocess.CalledProcessError(returncode, command, stdout, stderr)
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


def _packet_duration(path: Path, control: JobControl | None = None) -> float:
    """Length in seconds from the audio packets, without decoding them. Raises ValueError when it stays unknown."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
               "-map", "0:a:0", "-c", "copy", "-f", "null", "-stats_period", "60", "-progress", "pipe:1", "-"]
    try:
        report = _run_ffprobe(command, 120, control).stdout
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        raise ValueError("The audio packets could not be read") from exc
    times = re.findall(rb"^out_time_us=(\d+)\s*$", report, re.MULTILINE)
    if not times:
        raise ValueError("The audio packets carry no times")
    return int(times[-1]) / 1_000_000


def _probe_audio_duration(path: Path, control: JobControl | None = None) -> float:
    """Read container duration before decoding the full waveform."""
    try:
        result = _run_ffprobe(
            ["ffprobe", "-v", "warning", *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
             "-select_streams", "a:0", "-show_entries",
             "format=duration:stream=duration", "-of", "json", str(path)],
            20,
            control,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe is required to inspect audio; install ffmpeg and retry") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Audio inspection timed out; check the input file") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        detail = detail.replace(str(path), "uploaded audio")
        raise RuntimeError(f"Could not inspect audio: {detail or 'ffprobe could not read this file'}") from exc
    try:
        metadata = json.loads(result.stdout)
        value = metadata.get("format", {}).get("duration")
        if value in (None, "N/A") and metadata.get("streams"):
            value = metadata["streams"][0].get("duration")
        if media_scan.scan(path).joined or audio_timeline.duration_is_estimate((result.stderr or b"").decode("utf-8", errors="replace")):
            value = None
        # A browser recording has no duration in its header, so its packets are read instead.
        duration = _packet_duration(path, control) if value in (None, "N/A") else float(value)
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise RuntimeError("Could not determine audio duration; use a valid audio file") from exc
    if not (duration > 0):
        raise RuntimeError("Audio duration must be greater than zero")
    return duration


def _ffprobe_media(path: Path) -> dict[str, Any]:
    """Describe every stream in a media file (audio, video, subtitles) without decoding it."""
    try:
        result = _run_ffprobe(
            ["ffprobe", "-v", "warning", *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
             "-show_format", "-show_streams", "-of", "json", str(path)],
            30,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe is required to inspect media; install ffmpeg and retry") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Media inspection timed out; check the input file") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip().replace(str(path), "uploaded file")
        reason = detail.splitlines()[-1].removeprefix("uploaded file: ") if detail else "no reason given"
        raise RuntimeError("This file could not be read as audio or video. It may be damaged, incomplete or another kind of "
                           f"file ({reason}).") from exc
    try:
        metadata = json.loads(result.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Media inspection returned unreadable output") from exc

    def number(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed == parsed and parsed >= 0 else None

    streams = []
    for raw in metadata.get("streams") or []:
        kind = raw.get("codec_type") or "other"
        item: dict[str, Any] = {"index": raw.get("index"), "type": kind, "codec": raw.get("codec_name")}
        if kind == "audio":
            item["channels"] = raw.get("channels")
            item["sample_rate"] = number(raw.get("sample_rate"))
        if kind == "video":
            item["width"] = raw.get("width")
            item["height"] = raw.get("height")
        item["duration_seconds"] = number(raw.get("duration"))
        streams.append(item)
    fmt = metadata.get("format") or {}
    estimated = media_scan.scan(path).joined or audio_timeline.duration_is_estimate(
        (result.stderr or b"").decode("utf-8", errors="replace"))
    duration = None if estimated else number(fmt.get("duration"))
    if duration is None:
        durations = [] if estimated else [s["duration_seconds"] for s in streams if s["duration_seconds"]]
        duration = max(durations) if durations else None
        if duration is None and any(s["type"] == "audio" for s in streams):
            try:
                duration = _packet_duration(path)
            except (ValueError, RuntimeError):
                duration = None
    return {
        "container": fmt.get("format_name"),
        "duration_seconds": duration,
        "has_audio": any(s["type"] == "audio" for s in streams),
        "has_video": any(s["type"] == "video" for s in streams),
        "streams": streams,
    }


API_ENDPOINTS = (
    {"method": "GET", "path": "/api/capabilities", "purpose": "Limits, accepted formats, runtimes and this endpoint list"},
    {"method": "GET", "path": "/api/health", "purpose": "Service status, active jobs, loaded models"},
    {"method": "GET", "path": "/api/models", "purpose": "Runnable models, cache state, runtimes"},
    {"method": "POST", "path": "/api/models/load", "purpose": "Download (if needed), load and warm a model"},
    {"method": "POST", "path": "/api/models/unload", "purpose": "Release resident models and accelerator memory"},
    {"method": "GET", "path": "/api/models/cache", "purpose": "Every catalog model with its cached flag and bytes on disk"},
    {"method": "DELETE", "path": "/api/models/cache/{model_id:path}", "purpose": "Delete one model's cached files (404 unknown id, 409 while in use)"},
    {"method": "POST", "path": "/api/probe", "purpose": "Inspect a media file's streams and duration (no transcription)"},
    {"method": "POST", "path": "/api/jobs", "purpose": "Queue one transcription from an uploaded file"},
    {"method": "GET", "path": "/api/jobs", "purpose": "Stored jobs, newest first, metadata only without segments (?limit=&offset=&q=); q searches file names, speaker names and transcript text and adds a match preview"},
    {"method": "GET", "path": "/api/jobs/{job_id}", "purpose": "Job state, progress and segments; ?wait=SECONDS long-polls until finished"},
    {"method": "DELETE", "path": "/api/jobs/{job_id}", "purpose": "Delete a finished job, its transcript and any kept audio (409 while queued or running)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/cancel", "purpose": "Cancel a queued or running job (partial text is kept)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/ai", "purpose": "Summary or action items for a finished job via NVIDIA NIM; sends transcript text only (503 without a key). Modes summary, action_items, and the quote-checked summary_cited, action_items_cited and speaker_names (items carry a quote, start time and segment_id; unverifiable items are dropped and counted)"},
    {"method": "POST", "path": "/api/jobs/{job_id}/speaker-log", "purpose": "Suggest speaker names from a meeting bot speaking log, e.g. {\"events\": [{\"t\": 1.5, \"name\": \"Priya\", \"active\": true}]}; returns {\"suggestions\": {\"Speaker 1\": \"Priya\"}} and saves nothing"},
    {"method": "PUT", "path": "/api/jobs/{job_id}/speaker-names", "purpose": "Save the names given to speaker labels, e.g. {\"names\": {\"Speaker 1\": \"Priya\"}}; History and the job JSON then carry speaker_names. Replaces every name"},
    {"method": "PATCH", "path": "/api/jobs/{job_id}/speaker-names", "purpose": "Change only the speaker names sent and keep the others; an empty name removes one"},
    {"method": "GET", "path": "/api/jobs/{job_id}/export", "purpose": "Download a finished job as txt, srt, vtt, json, md or docx (?format=). Saved speaker names replace the labels; ?speaker_names=false keeps Speaker 1, Speaker 2"},
    {"method": "PUT", "path": "/api/jobs/{job_id}/segments", "purpose": "Save an edited transcript, e.g. {\"segments\": [{\"start\": 0, \"end\": 2, \"text\": \"Hello\"}]}. The first save keeps the original; send base_edited_at to get 409 instead of overwriting a newer edit"},
    {"method": "POST", "path": "/api/jobs/{job_id}/restore", "purpose": "Discard saved edits and return to the original transcript (409 when there are none)"},
    {"method": "GET", "path": "/api/jobs/{job_id}/audio", "purpose": "The recording, only for a job started with keep_audio=true (404 otherwise)"},
    {"method": "DELETE", "path": "/api/jobs/{job_id}/audio", "purpose": "Delete the kept recording and leave the transcript"},
    {"method": "POST", "path": "/api/render", "purpose": "Render segments sent in the request as txt, srt, vtt, json, md or docx; saves nothing"},
    {"method": "POST", "path": "/api/batches", "purpose": "Queue up to N files that run one after another"},
    {"method": "GET", "path": "/api/batches", "purpose": "Stored batches, newest first, paginated like GET /api/jobs (limit, offset)"},
    {"method": "GET", "path": "/api/batches/{batch_id}", "purpose": "Batch counts, per-file status and transcripts; ?segments=false leaves the transcripts out, for polling"},
    {"method": "DELETE", "path": "/api/batches/{batch_id}", "purpose": "Delete a finished batch, its jobs and any kept audio (409 while any file is queued or running)"},
    {"method": "POST", "path": "/api/batches/{batch_id}/cancel", "purpose": "Cancel remaining files in a batch"},
    {"method": "GET", "path": "/api/batches/{batch_id}/export", "purpose": "Download a finished batch as txt, json, md or docx (?format=)"},
    {"method": "GET", "path": "/api/storage", "purpose": "Where jobs, transcripts and kept recordings are stored, with counts and bytes"},
)
MAX_JSON_BODY_BYTES = 1024 * 1024
MAX_TRANSCRIPT_BODY_BYTES = 4 * 1024 * 1024
# These carry a whole transcript, so they get the larger limit.
TRANSCRIPT_ROUTES = re.compile(r"POST /api/jobs/[^/]+/ai|PUT /api/jobs/[^/]+/segments|POST /api/render")
ACCEPTED_EXTENSIONS = ("wav", "mp3", "m4a", "aac", "flac", "ogg", "opus", "wma", "mp4", "m4v", "mov", "mkv", "webm")


class LocalAndBoundedUploadMiddleware:
    """Enforce loopback access and cap request bodies before multipart parsing."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _reject(send, status: int, detail: str):
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode("ascii"))]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        peer = (scope.get("client") or ("", 0))[0]
        try:
            if not ipaddress.ip_address(peer).is_loopback:
                await self._reject(send, 403, "This API only accepts local connections")
                return
        except ValueError:
            await self._reject(send, 403, "This API only accepts local connections")
            return

        from urllib.parse import urlsplit
        try:
            hostname = (urlsplit("//" + headers.get(b"host", b"").decode("latin-1")).hostname or "").lower()
            local_host = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            local_host = False
        if not local_host:
            await self._reject(send, 403, "Host must be localhost or a loopback address")
            return

        if scope.get("method") in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = headers.get(b"origin")
            if origin:
                try:
                    origin_host = (urlsplit(origin.decode("latin-1")).hostname or "").lower()
                except ValueError:
                    origin_host = ""
                if origin_host not in {"localhost", "127.0.0.1", "::1"}:
                    await self._reject(send, 403, "Mutations are only allowed from a local origin")
                    return

        is_upload = (scope.get("method") == "POST" and scope.get("path") in {"/api/jobs", "/api/batches", "/api/probe"}
                     and headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data"))
        if is_upload:
            total_limit = MAX_BATCH_UPLOAD_BYTES if scope.get("path") == "/api/batches" else MAX_UPLOAD_BYTES
            request_limit = total_limit + MAX_MULTIPART_OVERHEAD_BYTES
            label = "Multipart request"
        else:
            # Every other request is small JSON or an empty GET.
            carries_transcript = TRANSCRIPT_ROUTES.fullmatch(f"{scope.get('method')} {scope.get('path')}") is not None
            request_limit = MAX_TRANSCRIPT_BODY_BYTES if carries_transcript else MAX_JSON_BODY_BYTES
            label = "Request body"
        declared = headers.get(b"content-length")
        if declared is not None:
            try:
                declared_size = int(declared)
            except ValueError:
                await self._reject(send, 400, "Invalid Content-Length header")
                return
            if declared_size > request_limit:
                await self._reject(send, 413, f"{label} exceeds {request_limit} byte limit")
                return
        received = 0

        async def bounded_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > request_limit:
                    raise HTTPException(413, f"{label} exceeds {request_limit} byte limit")
            return message

        await self.app(scope, bounded_receive, send)


def _validate_model_settings(model: str, compute_type: str, beam_size: int, runtime: str | None = None,
                             available_runtimes: set[str] | None = None) -> tuple[str, str]:
    """Return the (runtime, compute_type) pair the runtime will actually use."""
    if not model.strip() or len(model) > 200:
        raise HTTPException(422, "model must be a non-empty model name (max 200 characters)")
    if model not in KNOWN_MODELS and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", model):
        raise HTTPException(422, "model must be a supported model name or Hugging Face owner/model identifier")
    if any(part in {".", ".."} for part in model.split("/")):
        raise HTTPException(422, "model identifier is invalid")
    if not 1 <= beam_size <= 20:
        raise HTTPException(422, "beam_size must be between 1 and 20")
    catalog_id = MODEL_ALIASES.get(model, model)
    catalog_model = MODEL_CATALOG_BY_ID.get(catalog_id)
    if catalog_model and not catalog_model["supported"]:
        raise HTTPException(422, f"Model family is catalogued but not supported yet: {catalog_model['family']}")
    expected_runtime = catalog_model.get("runtime") if catalog_model else None
    runtime = runtime or expected_runtime or "faster-whisper"
    if expected_runtime and runtime != expected_runtime:
        raise HTTPException(422, f"Model {model} requires the {expected_runtime} runtime")
    if available_runtimes is None:
        available_runtimes = {FasterWhisperAdapter.runtime_id}
    if runtime not in available_runtimes:
        raise HTTPException(422, f"Inference runtime is not installed: {runtime}")
    capabilities = model_capabilities(runtime, catalog_model.get("capabilities") if catalog_model else None)
    if capabilities["computeTypes"]:
        if compute_type not in COMPUTE_TYPES:
            raise HTTPException(422, f"compute_type must be one of: {', '.join(sorted(COMPUTE_TYPES))}")
    else:
        # CTranslate2 quantization does not apply; keep a stable sentinel for job and cache keys.
        compute_type = "native"
    return runtime, compute_type


# Text files that tell ffmpeg to open other files. Decoding one could read any recording on this Mac.
_PLAYLIST_STARTS = (b"#extm3u", b"ffconcat", b"<?xml", b"<mpd", b"<smil", b"v=0")


def _is_playlist(head: bytes) -> bool:
    return head.removeprefix(b"\xef\xbb\xbf").lstrip().lower().startswith(_PLAYLIST_STARTS)


async def _store_upload(file: UploadFile) -> Path:
    """Stream one uploaded file to a temporary path, enforcing the per-file size limit."""
    suffix = Path(file.filename or "audio").suffix[:16] or ".audio"
    fd, filename = tempfile.mkstemp(prefix=f"whisper-upload-{os.getpid()}-", suffix=suffix)
    path = Path(filename)
    total = 0
    try:
        with os.fdopen(fd, "wb") as target:
            while chunk := await file.read(1024 * 1024):
                if total == 0 and _is_playlist(chunk[:4096]):
                    raise HTTPException(422, "This file is a playlist, not a recording. Choose the audio or video file itself")
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, f"Upload exceeds {MAX_UPLOAD_BYTES} byte limit")
                target.write(chunk)
    except OSError as exc:
        path.unlink(missing_ok=True)
        if exc.errno == errno.ENOSPC:
            # The message names no path: the temporary location is a server detail.
            raise HTTPException(503, "Not enough disk space") from None
        raise
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
    if total == 0:
        path.unlink(missing_ok=True)
        raise HTTPException(422, "Uploaded audio file is empty")
    return path


# Uploads and decode directories that queued or running jobs still need.
# The startup sweep must never delete these.
_LIVE_UPLOADS: set[str] = set()
_LIVE_UPLOADS_LOCK = threading.Lock()


def _track_upload(path: Path) -> None:
    with _LIVE_UPLOADS_LOCK:
        _LIVE_UPLOADS.add(str(path))


def _untrack_upload(path: Path) -> None:
    with _LIVE_UPLOADS_LOCK:
        _LIVE_UPLOADS.discard(str(path))


def _descriptor_path(fd: int) -> str | None:
    """The path this process has open on one descriptor, when the platform can say."""
    getpath = getattr(fcntl, "F_GETPATH", None)
    if getpath is not None:
        try:
            # macOS F_GETPATH accepts at most PATH_MAX (1024) bytes.
            raw = fcntl.fcntl(fd, getpath, bytes(1024))
        except (OSError, ValueError):
            raw = b""
        if isinstance(raw, bytes):
            text = raw.split(b"\x00", 1)[0].decode("utf-8", "surrogateescape")
            if text:
                return text
    for root in ("/proc/self/fd", "/dev/fd"):
        try:
            return os.readlink(f"{root}/{fd}")
        except OSError:
            continue
    return None


def _process_has_open(path: Path) -> bool:
    """True when this process has the directory, or a file inside it, open."""
    try:
        target = str(path.resolve())
    except OSError:
        return True
    prefix = target + os.sep
    try:
        names = os.listdir("/dev/fd")
    except OSError:
        names = []
    if not names:
        try:
            names = os.listdir("/proc/self/fd")
        except OSError:
            return False
    for name in names:
        try:
            fd = int(name)
        except ValueError:
            continue
        opened = _descriptor_path(fd)
        if not opened:
            continue
        if opened == target or opened.startswith(prefix):
            return True
        try:
            resolved = str(Path(opened).resolve())
        except OSError:
            continue
        if resolved == target or resolved.startswith(prefix):
            return True
    return False


def _owner_is_gone(path: Path) -> bool:
    """Whether the process whose number is in a temporary file's name has ended, so nothing can still need the file."""
    owner = re.match(r"(?:whisper-upload|stt-diarize|stt-pcm)-(\d+)-", path.name)
    if owner is None or os.name != "posix":
        return False
    try:
        os.kill(int(owner.group(1)), 0)  # signal 0 only asks whether the process exists
    except (ProcessLookupError, OverflowError):
        return True
    except OSError:
        return False
    return False


def _sweep_stale_temp_files(max_age_seconds: float = 3600) -> None:
    """Remove uploads, diarization copies and decoded audio left by a crash, so a recording does not linger in /tmp.
    Files of a process that has ended go at once. Any other file goes once it is older than `max_age_seconds`."""
    cutoff = time.time() - max_age_seconds
    with _LIVE_UPLOADS_LOCK:
        live = set(_LIVE_UPLOADS)
    root = Path(tempfile.gettempdir())
    for pattern in ("whisper-upload-*", "stt-diarize-*", "stt-pcm-*"):
        for path in root.glob(pattern):
            if str(path) in live:
                continue
            try:
                if str(path.resolve()) in live:
                    continue
                if path.stat().st_mtime > cutoff and not _owner_is_gone(path):
                    continue
                # A directory this process still has open belongs to a running decode.
                if path.is_dir() and _process_has_open(path):
                    continue
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
            except OSError:
                continue


SHUTDOWN_GRACE_SECONDS = 5.0


def create_app(manager: ModelManager | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Restart recovery and temp cleanup run when the server starts, never when this module is imported.
        api.state.store.mark_interrupted()
        _sweep_stale_temp_files()
        if api.state.store.list_jobs(limit=1, offset=0)[1]:  # an empty history may be a replaced database, so nothing is swept
            api.state.audio.sweep(api.state.store.audio_files())
        yield
        await asyncio.to_thread(stop_work)

    api = FastAPI(title="STT Studio Local API", version="1.0.0", lifespan=lifespan)
    api.add_middleware(LocalAndBoundedUploadMiddleware)
    api.state.models = manager or ModelManager()
    # Jobs still queued or running live here; finished jobs are read back from the store.
    api.state.jobs = {}
    api.state.store = JobStore(_data_dir())
    api.state.audio = AudioStore(api.state.store.data_dir)
    api.state.jobs_lock = threading.Lock()
    api.state.ai_in_flight = set()  # (job id, mode) pairs with a NIM call running
    api.state.executor = SerialWorker("whisper-job")
    api.state.stopping = False
    uploads: dict[str, Path] = {}  # temporary recording of each queued or running job
    data_label = _data_dir_label(api.state.store.data_dir)

    @api.exception_handler(RequestValidationError)
    def invalid_request(_request, exc: RequestValidationError):
        errors = jsonable_encoder(exc.errors())
        try:
            return JSONResponse(status_code=422, content={"detail": errors})
        except ValueError:
            # The refused value itself (NaN, half a surrogate pair) cannot be sent back as JSON.
            safe = [{"type": e["type"], "loc": [ascii(p) if isinstance(p, str) and not p.isascii() else p for p in e["loc"]],
                     "msg": e["msg"]} for e in errors]
            return JSONResponse(status_code=422, content={"detail": safe})

    @api.exception_handler(UnicodeEncodeError)
    def unwritable_text(_request, _exc: UnicodeEncodeError):
        # JSON can carry half of a surrogate pair (a broken emoji), which no file or database can hold.
        return JSONResponse(status_code=422, content={"detail": "The text contains a broken character that cannot be saved. "
                                                                "Remove it and try again."})

    @api.exception_handler(StorageError)
    def storage_unavailable(_request, exc: StorageError):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    def find_job(job_id: str) -> Job | None:
        # Caller holds jobs_lock.
        job = api.state.jobs.get(job_id)
        return job if job is not None else api.state.store.load_job(job_id)

    def save_with_retry(job: Job) -> bool:
        # Caller holds jobs_lock. One retry covers a transient failure; a second failure means no durable row.
        for attempt in (1, 2):
            try:
                api.state.store.save_job(job)
                return True
            except StorageError:
                logger.warning("Could not save the state of job %s (attempt %d)", job.id, attempt)
        return False

    # Last time a partial transcript was written, per job. Saves stay about a second apart.
    _segment_checkpoint_at: dict[str, float] = {}
    # A save that is due for lines that came too soon after the last one. Speech models return lines in bursts, and the
    # next burst can be a minute away.
    _segment_save_due: dict[str, threading.Timer] = {}

    def save_later(job: Job, delay: float) -> None:
        def save() -> None:
            with api.state.jobs_lock:
                if _segment_save_due.pop(job.id, None) is None or job.status != "running":
                    return
                if save_with_retry(job):
                    _segment_checkpoint_at[job.id] = time.monotonic()

        with api.state.jobs_lock:
            if job.id not in _segment_save_due:
                timer = _segment_save_due[job.id] = threading.Timer(delay, save)
                timer.daemon = True
                timer.start()

    def checkpoint_segments(job: Job, *, force: bool = False) -> None:
        """Write the segments produced so far. A crash then leaves those rows in SQLite.

        Tiny segments do not each write a row. A part end always writes.
        """
        now = time.monotonic()
        previous = _segment_checkpoint_at.get(job.id)
        if not force and previous is not None and now - previous < 1.0:
            save_later(job, 1.0 - (now - previous))
            return
        with api.state.jobs_lock:
            if not save_with_retry(job):
                return
        _segment_checkpoint_at[job.id] = now

    def finish(job: Job, status: str, error: str | None = None, progress: float | None = None) -> None:
        """Persist the final state, then apply it in memory. Readers hold jobs_lock, so they never see a
        status the database does not hold."""
        _segment_checkpoint_at.pop(job.id, None)
        changes: dict[str, Any] = {"status": status, "error": error}
        if progress is not None:
            changes["progress"] = progress
        with api.state.jobs_lock:
            if (timer := _segment_save_due.pop(job.id, None)) is not None:
                timer.cancel()
            if save_with_retry(replace(job, **changes)):
                job.status, job.error = status, error
                if progress is not None:
                    job.progress = progress
                api.state.jobs.pop(job.id, None)
                return
            # Never report a job as completed without a durable row.
            failure = "Transcript could not be saved"
            saved = save_with_retry(replace(job, status="failed", error=failure))
            job.status, job.error = "failed", failure
            if saved:
                api.state.jobs.pop(job.id, None)
            else:
                # Kept in memory so readers see the failure instead of a stale status.
                logger.error("Job %s stays in memory as failed because its row could not be saved", job.id)

    def cancel_queued(job: Job) -> None:
        # Caller holds jobs_lock. The row is saved before memory changes, so a failed save leaves both as they were.
        api.state.store.save_job(replace(job, cancel_requested=True, status="cancelled"))
        job.cancel_requested = True
        job.status = "cancelled"
        api.state.jobs.pop(job.id, None)

    def start_job(job: Job, path: Path) -> None:
        _track_upload(path)
        uploads[job.id] = path
        if job.keep_audio:
            keep_unstarted(job.id, path)  # while it waits, too: a crash must not cost the recording
        api.state.executor.submit(run_job, job, path)

    def stop_work() -> None:
        """Server shutdown: ask the running job to stop, wait briefly, and leave no recording behind.

        A model that is still decoding cannot be interrupted. Its thread is a daemon, so the process exits anyway and
        the next start marks the job as interrupted.
        """
        api.state.stopping = True
        with api.state.jobs_lock:
            for job in api.state.jobs.values():
                job.control.cancel()
                if job.status == "running":
                    save_with_retry(job)  # the lines shown so far; the process may end before the job's own thread does
        diarization.stop_for_shutdown()
        if not api.state.executor.shutdown(timeout=SHUTDOWN_GRACE_SECONDS):
            for job_id, path in list(uploads.items()):
                job = api.state.jobs.get(job_id)
                if job is not None and job.keep_audio and not job.audio_file:
                    keep_unstarted(job_id, path)
                path.unlink(missing_ok=True)
            # The job's thread will not get to clean up, so remove the audio it had decoded.
            with _LIVE_UPLOADS_LOCK:
                decoded = [item for item in _LIVE_UPLOADS if Path(item).name.startswith("stt-pcm-")]
            for item in decoded:
                shutil.rmtree(item, ignore_errors=True)

    @api.get("/api/capabilities")
    def capabilities():
        """Everything an agent needs to plan a call: limits, formats, runtimes and endpoints."""
        runtimes = sorted(getattr(api.state.models, "adapters", {"faster-whisper": None}))
        return {
            "service": "stt-studio",
            "api_version": api.version,
            "default_model": DEFAULT_MODEL,
            "compute_types": sorted(COMPUTE_TYPES),
            "runtimes": runtimes,
            "runtime_capabilities": {name: model_capabilities(name) for name in runtimes},
            "diarization": diarization.availability(),
            "ai": nim.availability(),
            "languages": sorted(WHISPER_LANGUAGE_CODES),
            "tasks": ["transcribe", "translate"],
            "accepted_extensions": list(ACCEPTED_EXTENSIONS),
            "accepts_any_ffmpeg_decodable_media": True,
            "export_formats": list(exporters.EXPORT_FORMATS),
            "batch_export_formats": list(exporters.BATCH_EXPORT_FORMATS),
            "limits": {
                "max_upload_bytes": MAX_UPLOAD_BYTES,
                "max_batch_files": MAX_BATCH_FILES,
                "max_batch_upload_bytes": MAX_BATCH_UPLOAD_BYTES,
                "max_audio_seconds": MAX_AUDIO_SECONDS,
                "max_active_jobs": MAX_ACTIVE_JOBS,
                "max_language_length": 20,
                "beam_size": [1, 20],
            },
            "notes": [
                "The server processes a long recording in parts when it is longer than max_audio_seconds.",
                "task=translate returns English text from a multilingual Whisper model, on this machine. The turbo, distil "
                "and English-only models cannot translate and are refused.",
                "Video files are accepted directly; ffmpeg extracts the audio track.",
                "The supported MLX model (Qwen3-ASR) returns one untimed segment, so srt and vtt exports "
                "contain a single caption.",
                "diarize=true adds speaker labels (pyannote, local). It needs HF_TOKEN and the diarizer "
                "environment, runs after transcription, and a failure keeps the transcript with a reason in "
                "info.diarization. Speaker numbering is per job, so do not split a file when diarizing.",
                "Jobs, batches and transcripts persist in the local data directory until they are deleted, and ids "
                "stay valid across restarts. Audio is deleted after transcription unless the request sets "
                "keep_audio=true, which stores the file in the data directory until the job is deleted, even if the job fails. A damaged recording is transcribed as far as it can be read, and info.audio_damaged says so. A job still queued or running at a restart is "
                "marked failed with 'Interrupted by a server restart'.",
                "POST /api/jobs/{id}/ai (summary, action_items, summary_cited, action_items_cited or speaker_names) sends transcript text to NVIDIA NIM, never audio, "
                "and only when called. It needs NVIDIA_NIM_API_KEY_1 to _9 in .env or the environment; see capabilities.ai.",
            ],
            "endpoints": list(API_ENDPOINTS),
        }

    @api.get("/api/health")
    def health():
        with api.state.jobs_lock:
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
        return {"status": "ok", "active_jobs": active, "loaded_models": len(api.state.models.snapshot())}

    register_model_routes(api, ModelDeps(
        catalog=MODEL_CATALOG, catalog_by_id=MODEL_CATALOG_BY_ID, compute_types=COMPUTE_TYPES,
        default_model=DEFAULT_MODEL, cache_root=lambda: MODEL_CACHE, model_is_cached=_model_is_cached,
        cache_folder=_cache_folder, folder_bytes=_folder_bytes, remove_model_folder=_remove_model_folder,
        validate_model_settings=_validate_model_settings, model_capabilities=model_capabilities,
        public_error=_public_error, model_busy=ModelBusy))

    @api.post("/api/probe")
    async def probe(file: UploadFile = File(...)):
        path = await _store_upload(file)
        try:
            info = await asyncio.to_thread(_ffprobe_media, path)
        except RuntimeError as exc:
            raise HTTPException(422, _public_error(exc)) from exc
        finally:
            path.unlink(missing_ok=True)
        duration = info["duration_seconds"]
        info["filename"] = Path(file.filename or "media").name[:255]
        info["max_audio_seconds"] = MAX_AUDIO_SECONDS
        info["exceeds_audio_limit"] = bool(duration and duration > MAX_AUDIO_SECONDS)
        info["transcribable"] = bool(info["has_audio"])
        if not info["has_audio"]:
            info["reason"] = "The file has no audio track to transcribe."
        elif info["exceeds_audio_limit"]:
            info["reason"] = ("This file is longer than max_audio_seconds. "
                              "The server will process it in parts.")
        return info

    def record_segment(job: Job, row: dict[str, Any], duration: float) -> None:
        # Append in place; as_dict copies the list for readers.
        job.segments.append(row)
        if duration > 0:
            job.progress = round(min(99.9, 100.0 * float(row["end"]) / duration), 1)
        checkpoint_segments(job)

    def keep_recording(job: Job, path: Path) -> Path:
        """Move the upload into the audio folder before the work starts, so a failure or a stop cannot lose it.
        Returns where the recording is now."""
        try:
            job.audio_file = api.state.audio.keep(job.id, path)
        except OSError:
            # The transcript matters more than the copy, so the job still runs and says what happened.
            logger.exception("Could not keep the recording of job %s", job.id)
            return path
        return api.state.audio.locate(job.audio_file) or path

    def keep_unstarted(job_id: str, path: Path) -> None:
        """Keep the recording of a job that has not had its turn yet."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is not None and path.is_file():  # it may have been deleted since
                keep_recording(job, path)
                save_with_retry(job)

    def run_job(job: Job, path: Path):
        outcome: tuple[str, str | None, float | None] = ("failed", "Transcription did not finish", None)
        cancelled_in_queue = False
        try:
            with api.state.jobs_lock:
                if job.cancel_requested:
                    cancelled_in_queue = True  # cancel_queued already saved the cancelled state
                elif api.state.stopping:
                    raise JobCancelled()
                else:
                    api.state.store.save_job(replace(job, status="running"))
                    job.status = "running"
            if job.keep_audio and cancelled_in_queue:
                keep_unstarted(job.id, path)
            if not cancelled_in_queue:
                source = path
                if job.keep_audio:
                    source = (api.state.audio.locate(job.audio_file) or path) if job.audio_file else keep_recording(job, path)
                    checkpoint_segments(job, force=True)  # the row now names the recording
                job.segments = []
                job.control.on_segment = lambda row, duration: record_segment(job, row, duration)
                job.control.on_part = lambda: checkpoint_segments(job, force=True)
                rows, info = api.state.models.transcribe(
                    source, model=job.model, compute_type=job.compute_type, language=job.language,
                    beam_size=job.beam_size, vad_filter=job.vad_filter, initial_prompt=job.initial_prompt,
                    task=job.task, runtime=job.runtime, control=job.control)
                # Returned rows are the transcript of record. Earlier checkpoints already saved segments.
                if job.keep_audio and not job.audio_file:
                    info = {**info, "audio": {"kept": False, "reason": "The recording could not be saved; check disk space."}}
                if job.control.audio_damaged:
                    info = {**info, "audio_damaged": audio_timeline.DAMAGED_MESSAGE}
                job.segments, job.info = rows, info
                if job.diarize:
                    job.info = {**info, "diarization": _run_diarization(job, source, info.get("duration"))}
                outcome = ("cancelled" if job.cancel_requested else "completed", None, 100.0)
        except JobCancelled:
            # Keep whatever was transcribed so far so the user can review or copy it.
            outcome = ("failed", INTERRUPTED_MESSAGE, None) if api.state.stopping else ("cancelled", None, None)
        except Exception as exc:
            logger.exception("Transcription failed for job %s", job.id)
            outcome = ("failed", f"Transcription failed: {_public_error(exc)}", None)
        finally:
            if job.keep_audio and not job.audio_file and not cancelled_in_queue and api.state.stopping:
                keep_recording(job, path)  # stopped before its turn
            path.unlink(missing_ok=True)
            _untrack_upload(path)
            uploads.pop(job.id, None)
            if not cancelled_in_queue:
                finish(job, *outcome)

    def ensure_job_slot() -> None:
        with api.state.jobs_lock:
            active = sum(j.status in ("queued", "running") for j in api.state.jobs.values())
        if active >= MAX_ACTIVE_JOBS:
            raise HTTPException(429, f"At most {MAX_ACTIVE_JOBS} transcription job(s) may be active")

    register_transcription_routes(api, TranscriptionDeps(
        job_type=Job, find_job=find_job, start_job=start_job, cancel_queued=cancel_queued,
        ensure_job_slot=ensure_job_slot, store_upload=_store_upload, normalize_task=_normalize_task,
        require_audio=_require_audio, validate_model_settings=_validate_model_settings,
        normalize_language=_normalize_language, require_model_language=_require_model_language,
        check_initial_prompt=_check_initial_prompt, require_diarization=_require_diarization,
        accept_controls=_accept_controls, default_model=DEFAULT_MODEL, max_active_jobs=MAX_ACTIVE_JOBS,
        terminal_statuses=TERMINAL_STATUSES))
    register_job_routes(api, find_job)
    register_transcript_routes(api, find_job)

    register_batch_routes(api, BatchDeps(
        job_type=Job, find_job=find_job, start_job=start_job, cancel_queued=cancel_queued,
        store_upload=_store_upload, normalize_task=_normalize_task, require_audio=_require_audio,
        validate_model_settings=_validate_model_settings, normalize_language=_normalize_language,
        require_model_language=_require_model_language, check_initial_prompt=_check_initial_prompt,
        require_diarization=_require_diarization, accept_controls=_accept_controls,
        default_model=DEFAULT_MODEL, max_batch_files=MAX_BATCH_FILES, terminal_statuses=TERMINAL_STATUSES))

    @api.get("/api/storage")
    def storage():
        """Where results are kept and how much space they use. The path is reported as a name, never absolute."""
        return {"data_dir": data_label, **api.state.store.stats(), "audio_files": len(api.state.store.audio_files()),
                "audio_bytes": api.state.audio.total_bytes(), "free_bytes": api.state.audio.free_bytes()}

    return api


_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    # `uvicorn backend.app:app` looks this up, so the app is built when a server asks for it, never on import.
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
