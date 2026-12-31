"""Inference adapters and the manager that loads models and runs them over decoded audio."""
from __future__ import annotations

import gc
import importlib.util
import logging
import os
import platform
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from backend import mlx_chunks, transcript_checks
from backend.job_store import JobControl
from backend.live_config import live
from backend.media import (DecodeFailed, NoSamples, _PCM_RATE, _bounded_decode_command, _decode, _find_cut_points,
                           _map_pcm, _part_decode_command, _part_overlap, _part_spans, _pcm_directory,
                           _probe_audio_duration, _require_decode_space)
from backend.cloud_speech import FreeRouterSpeechAdapter
from backend.model_catalog import (MLX_LANGUAGE_CODES, MLX_LANGUAGE_NAMES, MODEL_ALIASES, MODEL_CATALOG_BY_ID,
                                   _model_is_cached, model_capabilities)

# The name stays backend.app, so log filters written for it still match.
logger = logging.getLogger("backend.app")

def _model_factory(model: str, compute_type: str):
    # Keep the native dependency lazy so API utilities and tests can load without it.
    from faster_whisper import WhisperModel

    device = os.environ.get("WHISPER_DEVICE", "cpu")
    return WhisperModel(MODEL_ALIASES.get(model, model), device=device, compute_type=compute_type,
                        download_root=str(live().MODEL_CACHE))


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

    def finish_part(self) -> None:
        # A hosted adapter sends one part in smaller pieces and saves the partial transcript after each.
        if self._control is not None:
            self._control.finish_part()

    @property
    def cancelled(self) -> bool:
        return self._control is not None and self._control.cancelled

    @property
    def mark_unsure(self) -> bool:
        return self._control is not None and self._control.mark_unsure

    @property
    def batched(self) -> bool:
        return self._control is not None and self._control.batched

    @property
    def temperature(self) -> float:
        return self._control.temperature if self._control is not None else 0.0

    @property
    def word_timestamps(self) -> bool:
        return self._control is not None and self._control.word_timestamps

    @property
    def segment_detail(self) -> bool:
        return self._control is not None and self._control.segment_detail


class InferenceAdapter(Protocol):
    """Runtime contract: load, warm, and return normalized transcript data."""

    runtime_id: str

    def load(self, model: str, compute_type: str) -> Any: ...
    def warmup(self, instance: Any) -> None: ...
    def transcribe(self, instance: Any, audio: Any, *, language: str | None, beam_size: int,
                   vad_filter: bool, initial_prompt: str | None, task: str = "transcribe",
                   control: JobControl | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]: ...


# Parts of up to 30 seconds decoded together. Cancellation and progress are checked between groups of this size.
BATCH_SIZE = 8

# A word the model gave less than this probability is offered to the person to check.
UNSURE_PROBABILITY = 0.5


def _unsure_words(segment: Any) -> list[str]:
    words = (str(w.word).strip().strip(".,!?;:\"'()[]\u3002\u3001\uff0c\uff1f\uff01") for w in segment.words or []
             if w.probability < UNSURE_PROBABILITY)
    return list(dict.fromkeys(word for word in words if word))


class FasterWhisperAdapter:
    runtime_id = "faster-whisper"

    def __init__(self, factory: Callable[[str, str], Any] = _model_factory):
        self.factory = factory

    def download(self, model: str) -> None:
        """Fetch the files of a model that has none yet. ModelManager runs this without holding its lock."""
        if self.missing(model):
            from faster_whisper.utils import download_model

            download_model(MODEL_ALIASES.get(model, model), cache_dir=str(live().MODEL_CACHE))

    def missing(self, model: str) -> bool:
        if self.factory is not _model_factory:
            return False
        from faster_whisper.utils import _MODELS

        name = MODEL_ALIASES.get(model, model)
        return not os.path.isdir(name) and not _model_is_cached(_MODELS.get(name, name))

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
        mark = control is not None and control.mark_unsure
        options: dict[str, Any] = dict(language=language, beam_size=beam_size, vad_filter=vad_filter,
                                       initial_prompt=initial_prompt, task=task,
                                       **({"word_timestamps": True} if mark or (control is not None and control.word_timestamps) else {}))
        if control is not None and control.temperature:
            options["temperature"] = control.temperature
        transcriber = instance
        batched = control is not None and control.batched
        if batched:
            from faster_whisper import BatchedInferencePipeline

            transcriber = BatchedInferencePipeline(instance)
            # Batched decoding cuts the audio at pauses, so voice detection is always on. Without timestamps it
            # would return one line for each 30 seconds.
            options.update(vad_filter=True, without_timestamps=False, batch_size=BATCH_SIZE)
        if options.get("vad_filter"):
            options["vad_parameters"] = transcript_checks.whisper_vad_options(batched=batched)
        segments, info = transcriber.transcribe(audio, **options)
        duration = float(getattr(info, "duration", 0) or 0)
        rows: list[dict[str, Any]] = []
        for s in segments:
            if control is not None:
                control.check()
            row = {"start": float(s.start), "end": float(s.end), "text": s.text.strip(),
                   "avg_logprob": float(s.avg_logprob), "no_speech_prob": float(s.no_speech_prob)}
            if mark and (unsure := _unsure_words(s)):
                row["unsure"] = unsure
            if control is not None and control.segment_detail:
                row.update({key: getattr(s, key) for key in ("seek", "tokens", "temperature", "compression_ratio")
                            if getattr(s, key, None) is not None})
            if control is not None and control.word_timestamps:
                row["words"] = [{"word": str(w.word).strip(), "start": float(w.start), "end": float(w.end)}
                                for w in s.words or []]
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

    return snapshot_download(repo_id=repository, cache_dir=str(live().MODEL_CACHE))


def _mlx_loader(path: str) -> Any:
    from mlx_audio.stt import load
    from mlx_audio.utils import get_model_name_parts

    # A checkpoint such as Parakeet names no model type in its config, so mlx-audio reads it from the model's name.
    # Given a snapshot folder it would read the commit hash instead, so pass the repository's name.
    folder = next((part for part in reversed(Path(path).parts) if part.startswith("models--")), Path(path).name)
    return load(path, model_name_parts=get_model_name_parts(folder.split("--")[-1]))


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


def _mlx_language(result: Any) -> str | None:
    """The language code a result names, if any."""
    detected = getattr(result, "language", None)
    if isinstance(detected, (list, tuple)):
        detected = detected[0] if detected else None
    if not isinstance(detected, str) or not detected or detected.lower() == "none":
        return None
    return MLX_LANGUAGE_CODES.get(detected.lower(), detected.lower())


@dataclass
class _MlxInstance:
    repository: str
    model: Any
    language_hint: str
    approximate_times: bool = False  # the model gives no times, so it is fed one stretch of speech at a time
    long_audio_windows: bool = False  # the model can transcribe a long recording in overlapping windows
    uses_prompt: bool = False  # Qwen3-ASR accepts a vocabulary hint as its system prompt




class MlxAudioAdapter:
    """Optional Apple Silicon runtime for MLX-Audio speech models (Parakeet, Qwen3-ASR).

    Whisper-only controls (compute type, beam size, VAD) do not apply here and are ignored.
    Qwen3-ASR applies a vocabulary hint as its system prompt; Parakeet does not.
    """

    runtime_id = "mlx-audio"
    device = "metal"  # MLX runs on Apple's Metal GPU backend
    WARMUP_SAMPLES = 16000
    SAMPLE_RATE = 16000
    WINDOW_SECONDS = 120.0  # keeps memory bounded on long recordings
    OVERLAP_SECONDS = 15.0

    def __init__(self, snapshot: Callable[[str], str] = _mlx_snapshot,
                 loader: Callable[[str], Any] = _mlx_loader,
                 to_array: Callable[[Any], Any] = _mlx_to_array,
                 speech: Callable[[Any], list[tuple[float, float]]] = mlx_chunks.speech_spans):
        self.snapshot = snapshot
        self.loader = loader
        self.to_array = to_array
        self.speech = speech

    def download(self, model: str) -> None:
        if self.missing(model):
            self.snapshot(model)

    def missing(self, model: str) -> bool:
        return not _model_is_cached(model)

    def load(self, model: str, compute_type: str) -> Any:
        del compute_type  # CTranslate2 quantization does not apply to MLX checkpoints.
        loaded = self.loader(self.snapshot(model))
        capabilities = model_capabilities(self.runtime_id, (MODEL_CATALOG_BY_ID.get(model) or {}).get("capabilities"))
        return _MlxInstance(repository=model, model=loaded, language_hint=capabilities["languageHint"],
                            approximate_times=bool(capabilities.get("approximateTimes")),
                            long_audio_windows=bool(capabilities.get("longAudioWindows")),
                            uses_prompt=bool(capabilities.get("initialPrompt")))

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
        del beam_size, vad_filter, task  # Whisper-only controls do not apply to MLX models.
        kwargs = {}
        language_name = self._language_argument(instance, language)
        if language_name:
            kwargs["language"] = language_name
        if instance.uses_prompt and initial_prompt:
            kwargs["system_prompt"] = initial_prompt
        duration = len(audio) / self.SAMPLE_RATE
        if instance.approximate_times:
            rows, detected = self._transcribe_at_pauses(instance, audio, kwargs, duration, control)
        elif instance.long_audio_windows and duration > self.WINDOW_SECONDS:
            rows, detected = self._transcribe_in_windows(instance, audio, kwargs, duration, control)
        else:
            if control is not None:
                control.check()
            result = instance.model.generate(self.to_array(audio), **kwargs)
            rows, detected = _mlx_rows(result, duration), _mlx_language(result)
        if control is not None:
            control.check()
        reported = detected if instance.language_hint == "auto" else (detected or language)
        metadata = {"language": reported, "language_probability": None, "duration": duration}
        return rows, metadata

    def _transcribe_at_pauses(self, instance: _MlxInstance, audio: Any, kwargs: dict[str, Any], duration: float,
                              control: JobControl | None) -> tuple[list[dict[str, Any]], str | None]:
        """One row per stretch of speech, and the language heard for the most speech."""
        chunks = mlx_chunks.plan_chunks(self.speech(audio))
        rows: list[dict[str, Any]] = []
        heard: dict[str, float] = {}
        previous_text = ""
        for index, (start, end) in enumerate(chunks):
            if control is not None:
                control.check()
            piece = audio[mlx_chunks.padded_samples(chunks, index, len(audio))]
            result = instance.model.generate(self.to_array(piece), **kwargs)
            if language := _mlx_language(result):
                heard[language] = heard.get(language, 0.0) + end - start
            text = str(getattr(result, "text", "") or "").strip()
            if previous_text and index and start - chunks[index - 1][1] < mlx_chunks.MIN_SILENCE_SECONDS:
                text = mlx_chunks.drop_overlap_prefix(previous_text, text)
                joined = mlx_chunks.drop_hard_cut_period(previous_text, text)
                if joined != previous_text and rows:
                    rows[-1]["text"] = joined
            previous_text = text
            if not text:
                continue
            row = {"start": start, "end": min(end, duration), "text": text,
                   "avg_logprob": None, "no_speech_prob": None}
            rows.append(row)
            if control is not None:
                control.report(row, duration)
        return rows, max(heard, key=heard.__getitem__) if heard else None

    def _transcribe_in_windows(self, instance: _MlxInstance, audio: Any, kwargs: dict[str, Any], duration: float,
                               control: JobControl | None) -> tuple[list[dict[str, Any]], str | None]:
        """Read long Parakeet audio in overlapping windows and keep each sentence from one window.

        mlx-audio's own window merge can drop a sentence that sits on the cut. Each window is
        decoded on its own. A later window keeps a sentence that starts at or after the overlap
        midpoint; the earlier window keeps the sentences before that.
        """
        window = self.WINDOW_SECONDS
        overlap = self.OVERLAP_SECONDS
        step = window - overlap
        rows: list[dict[str, Any]] = []
        detected = None
        start = 0.0
        while start < duration:
            if control is not None:
                control.check()
            end = min(start + window, duration)
            piece = audio[int(start * self.SAMPLE_RATE):min(len(audio), int(end * self.SAMPLE_RATE))]
            result = instance.model.generate(self.to_array(piece), **kwargs)
            if detected is None:
                detected = _mlx_language(result)
            window_rows = _with_offset(_mlx_rows(result, end - start), start)
            if end < duration:
                window_rows = [row for row in window_rows if row["end"] < end - 0.05]
            if rows:
                midpoint = start + overlap / 2
                rows = [row for row in rows if row["start"] < midpoint]
                last_kept = rows[-1]["end"] if rows else start
                window_rows = [row for row in window_rows
                               if row["start"] >= midpoint or row["start"] >= last_kept - 0.05]
            rows.extend(window_rows)
            if control is not None:
                reported = window_rows
                if end < duration:
                    next_midpoint = start + step + overlap / 2
                    reported = [row for row in window_rows if row["start"] < next_midpoint]
                for row in reported:
                    control.report(row, duration)
            if end >= duration:
                break
            start += step
        return rows, detected


def _default_adapters(factory: Callable[[str, str], Any]) -> dict[str, InferenceAdapter]:
    adapters: dict[str, InferenceAdapter] = {FasterWhisperAdapter.runtime_id: FasterWhisperAdapter(factory)}
    if _mlx_audio_available():
        adapters[MlxAudioAdapter.runtime_id] = MlxAudioAdapter()
    adapters[FreeRouterSpeechAdapter.runtime_id] = FreeRouterSpeechAdapter()
    return adapters


class ModelBusy(Exception):
    """Another model load or inference holds the model manager."""


def _new_part_rows(collected: list[dict[str, Any]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop a later part's copy of a line the previous part already kept in the overlap."""
    kept = []
    for row in rows:
        duplicate = False
        for previous in collected:
            overlap = min(previous["end"], row["end"]) - max(previous["start"], row["start"])
            shorter = min(previous["end"] - previous["start"], row["end"] - row["start"])
            if shorter > 0 and overlap > 0.5 * shorter and previous["text"] == row["text"]:
                duplicate = True
                break
        if not duplicate:
            kept.append(row)
    return kept


def _with_offset(rows: list[dict[str, Any]], offset: float) -> list[dict[str, Any]]:
    kept = []
    for row in rows:
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        kept.append({**row, "start": float(row["start"]) + offset,
                     "end": float(row["end"]) + offset, "text": text})
        if words := row.get("words"):
            kept[-1]["words"] = [{**w, "start": w["start"] + offset, "end": w["end"] + offset} for w in words]
    return kept


def _take_language(chosen: tuple[Any, Any], meta: dict[str, Any]) -> tuple[Any, Any]:
    language, probability = chosen
    detected = meta.get("language")
    if language is None and detected:
        return detected, meta.get("language_probability")
    return chosen


def _pin_language(options: dict[str, Any], language_state: tuple[Any, Any]) -> dict[str, Any]:
    """Keep later parts on the language the first successful detection named."""
    language, _probability = language_state
    if options.get("language") is None and language:
        return {**options, "language": language}
    return options


def _chunk_meta(language_state: tuple[Any, Any], duration: float, chunk_count: int) -> dict[str, Any]:
    language, probability = language_state
    return {"language": language, "language_probability": probability,
            "duration": duration, "chunk_count": chunk_count}


def _check_part(audio: Any, rows: list[dict[str, Any]], control: Any, adapter: Any = None,
                instance: Any = None) -> None:
    """Record stretches of one part where speech gave hardly any text. A failed check never fails the job."""
    job_control = getattr(control, "_control", control)
    offset = getattr(control, "_offset", 0.0)
    try:
        if (adapter is not None and getattr(adapter, "runtime_id", None) == "mlx-audio"
                and getattr(instance, "approximate_times", False)):
            spans = adapter.speech(audio)
        else:
            spans = transcript_checks._speech_spans(audio, batched=bool(getattr(job_control, "batched", False)))
        job_control.heard_speech = job_control.heard_speech or bool(spans)
        for start, end in transcript_checks.sparse_stretches(audio, rows, spans):
            job_control.sparse.append((round(start + offset, 1), round(end + offset, 1)))
    except Exception:
        logger.warning("Could not check the transcript for missing text", exc_info=True)


class _Download:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.error: BaseException | None = None


class ModelManager:
    def __init__(self, factory: Callable[[str, str], Any] = _model_factory,
                 adapters: dict[str, InferenceAdapter] | None = None):
        self.adapters = adapters if adapters is not None else _default_adapters(factory)
        self._models: dict[tuple[str, str, str], Any] = {}
        self._state_lock = threading.Lock()
        self._operation_lock = threading.RLock()
        self._downloads: dict[tuple[str, str], _Download] = {}  # (model, runtime) being fetched

    def downloading(self, model: str) -> bool:
        with self._state_lock:
            return any(key[0] == model for key in self._downloads)

    def needs_download(self, model: str, runtime: str = "faster-whisper") -> bool:
        missing = getattr(self.adapters.get(runtime), "missing", None)
        return bool(missing and missing(model))

    def fetch(self, model: str, compute_type: str, runtime: str, control: JobControl | None = None) -> None:
        self._fetch_files(model, compute_type, runtime, control)

    def _fetch_files(self, model: str, compute_type: str, runtime: str, control: JobControl | None = None) -> None:
        """Download a model that is not on disk before taking the operation lock, so other models keep working.

        Callers wanting the same model share one download. A cancelled job stops waiting; the download itself cannot
        be interrupted, so it finishes in the background and is there for next time.
        """
        download = getattr(self.adapters.get(runtime), "download", None)
        if download is None:
            return
        with self._state_lock:
            if (model, compute_type, runtime) in self._models:
                return
            flight = self._downloads.get((model, runtime))
            if flight is None:
                flight = self._downloads[(model, runtime)] = _Download()

                def run() -> None:
                    try:
                        download(model)
                    except BaseException as exc:
                        flight.error = exc
                    finally:
                        with self._state_lock:
                            del self._downloads[(model, runtime)]
                        flight.done.set()

                threading.Thread(target=run, name="model-download", daemon=True).start()
        while not flight.done.wait(0.1):
            if control is not None:
                control.check()
        if flight.error is not None:
            raise flight.error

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
        self._fetch_files(model, compute_type, runtime)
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
        self._fetch_files(model, compute_type, runtime, control)
        kwargs = dict(model=model, compute_type=compute_type, runtime=runtime, control=control,
                      options=dict(language=language, beam_size=beam_size, vad_filter=vad_filter,
                                   initial_prompt=initial_prompt, task=task))
        if duration <= live().MAX_AUDIO_SECONDS:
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
        rows, meta = adapter.transcribe(instance, audio, **options,
                                        **({"control": control} if control is not None else {}))
        if control is not None:
            _check_part(audio, rows, control, adapter, instance)
        return rows, meta

    def _transcribe_within_limit(self, path: Path, *, duration: float, model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        # One decode, one inference. The -t cap stays so a wrong probe cannot fill the disk.
        decode_limit_seconds = live().MAX_AUDIO_SECONDS + 5
        _require_decode_space(min(duration, decode_limit_seconds))
        with _pcm_directory() as temp_name:
            pcm_path = Path(temp_name) / "audio.f32"
            timeout = max(120, min(duration, decode_limit_seconds) * 3)
            _decode(_bounded_decode_command(path, pcm_path, decode_limit_seconds), path, pcm_path, timeout, control,
                    limit=decode_limit_seconds)
            audio, decoded_seconds = _map_pcm(pcm_path)
            try:
                if decoded_seconds <= live().MAX_AUDIO_SECONDS:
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
        max_samples = max(1, int(live().MAX_AUDIO_SECONDS * _PCM_RATE))
        overlap_samples = max(0, int(_part_overlap(live().MAX_AUDIO_SECONDS) * _PCM_RATE))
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
                start_samples = 0 if offset_samples == 0 else max(0, offset_samples - overlap_samples)
                end_samples = min(total_samples, offset_samples + max_samples)
                offset = start_samples / _PCM_RATE
                timeline = _TimelineControl(control, offset, total_duration)
                rows, meta = self._infer(
                    adapter, instance, audio[start_samples:end_samples],
                    options=_pin_language(options, language_state), control=timeline)
                collected.extend(_new_part_rows(collected, _with_offset(rows, offset)))
                language_state = _take_language(language_state, meta)
                parts += 1
                _note_transcribed_part(control)
                offset_samples += max_samples
        return collected, language_state, parts

    def _transcribe_in_parts(self, path: Path, *, duration: float, model: str, compute_type: str,
                                 options: dict[str, Any], runtime: str, control: JobControl | None):
        spans = _part_spans(_find_cut_points(path, duration, live().MAX_AUDIO_SECONDS, control),
                            duration, live().MAX_AUDIO_SECONDS)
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
                            adapter, instance, audio, options=_pin_language(options, language_state),
                            control=timeline)
                    finally:
                        audio._mmap.close()
                        pcm_path.unlink(missing_ok=True)
                    collected.extend(_new_part_rows(collected, _with_offset(rows, start)))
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
        length = live().MAX_AUDIO_SECONDS
        overlap = _part_overlap(length)
        with self._operation_lock:
            adapter, instance = self._open_runtime(runtime, model, compute_type)
            while True:
                if control is not None:
                    control.check()
                decode_start = max(0.0, cursor - overlap) if cursor > 0 else 0.0
                decode_length = length + (cursor - decode_start)
                _require_decode_space(decode_length)
                try:
                    _decode(_part_decode_command(path, pcm_path, decode_start, decode_length), path, pcm_path,
                            max(120, decode_length * 3), control, start=decode_start, limit=decode_length)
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
                    timeline = _TimelineControl(control, decode_start, max(start, decode_start + decoded))
                    rows, meta = self._infer(
                        adapter, instance, audio, options=_pin_language(options, language_state),
                        control=timeline)
                finally:
                    audio._mmap.close()
                    pcm_path.unlink(missing_ok=True)
                collected.extend(_new_part_rows(collected, _with_offset(rows, decode_start)))
                language_state = _take_language(language_state, meta)
                parts += 1
                _note_transcribed_part(control)
                covered = decode_start + decoded
                if covered <= cursor + 0.01:
                    break
                cursor = covered
                if decoded + 0.05 < decode_length:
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
