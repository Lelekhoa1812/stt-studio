"""The model catalog, what each runtime accepts, and the cached model files."""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from backend.cloud_speech import HOSTED_FAMILY, HOSTED_MODELS, HOSTED_NOTE, RUNTIME_ID
from backend.job_store import _file_size
from backend.live_config import live

# The name stays backend.app, so log filters written for it still match.
logger = logging.getLogger("backend.app")

MODEL_CATALOG_PATH = Path(__file__).resolve().parent.parent / "models" / "catalog.json"
# What each runtime can accept. Family-level catalog entries may override only what differs
# (for example, Qwen3-ASR takes language names while Parakeet v3 is auto-detect only).
RUNTIME_CAPABILITIES: dict[str, dict[str, Any]] = {
    "faster-whisper": {"computeTypes": True, "beamSize": True, "vad": True,
                       "initialPrompt": True, "languageHint": "codes", "timedSegments": True},
    "mlx-audio": {"computeTypes": False, "beamSize": False, "vad": False,
                  "initialPrompt": False, "languageHint": "auto", "timedSegments": False},
    # Hosted through FreeRouter: no local weights, times per piece of up to 100 seconds, no diarization.
    "freerouter-cloud": {"computeTypes": False, "beamSize": False, "vad": False, "initialPrompt": False,
                         "languageHint": "auto", "timedSegments": False, "approximateTimes": True, "hosted": True},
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


def accepts_prompt(model: str, runtime: str) -> bool:
    """True when this model applies a vocabulary hint: every faster-whisper model, and Qwen3-ASR."""
    catalog_model = MODEL_CATALOG_BY_ID.get(MODEL_ALIASES.get(model, model))
    capabilities = model_capabilities(runtime, catalog_model.get("capabilities") if catalog_model else None)
    return bool(capabilities.get("initialPrompt")) or runtime == "faster-whisper"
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


def _hosted_rows() -> tuple[dict[str, Any], ...]:
    """The FreeRouter-hosted speech models, in the same row shape as the source-linked families."""
    rows = []
    for hosted in HOSTED_MODELS:
        rows.append({"id": hosted["id"], "name": hosted["label"], "family": HOSTED_FAMILY, "size": None,
                     "repository": hosted["id"], "languages": None, "description": HOSTED_NOTE,
                     "publisher": hosted["publisher"], "publisher_slug": None, "publisher_url": hosted["publisher_url"],
                     "family_publisher": None, "source_url": hosted["publisher_url"], "license": None,
                     "runtime": RUNTIME_ID, "runtime_status": "supported", "supported": True,
                     "capabilities": {**model_capabilities(RUNTIME_ID, hosted.get("capabilities")), "translation": False},
                     "controls": {"language": hosted.get("capabilities", {}).get("languageHint") == "codes", "vad": False,
                                  "beamSize": False, "initialPrompt": False,
                                  "wordTimestamps": False, "diarization": False, "hotwords": False,
                                  "translation": False},
                     "emits": {"segments": True, "wordTimestamps": False, "detectedLanguage": False},
                     "cancellation": True})
    return tuple(rows)


MODEL_CATALOG = (*_load_model_catalog(), *_hosted_rows())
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


def _model_is_cached(repository: str) -> bool:
    snapshots = live().MODEL_CACHE / f"models--{repository.replace('/', '--')}" / "snapshots"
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
    root = live().MODEL_CACHE.resolve()
    name = f"models--{repository.replace('/', '--')}"
    folder = (root / name).resolve()
    if folder.parent != root or folder.name != name:
        raise ValueError("Refusing to touch a path outside the model cache")
    return folder


def _shared_blobs(folder: Path) -> set[Path]:
    """Weights this model keeps in the cache-wide `blobs` folder. Newer huggingface_hub versions store large files there
    once and link to them from every repository that uses them."""
    store = (live().MODEL_CACHE / "blobs").resolve()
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
        kept = set().union(*(_shared_blobs(other) for other in live().MODEL_CACHE.glob("*--*") if other.is_dir()))
        freed -= sum(_file_size(path) for path in shared & kept)
        for path in shared - kept:
            path.unlink(missing_ok=True)
            path.with_name(f"{path.name}.refs").unlink(missing_ok=True)
    except OSError:
        logger.exception("Could not remove a cached model folder")
        raise HTTPException(500, "Could not remove the cached model files; check file permissions") from None
    return freed, True
