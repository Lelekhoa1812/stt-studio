"""Model routes: the catalog, loaded models, the on-disk model cache, unloading and loading.

create_app registers these routes with ModelDeps, which carries the catalog and the cache helpers from
app.py. The helpers stay in app.py because tests patch its MODEL_CACHE, and passing them in keeps that
patch in effect. This module imports nothing from app, so the two cannot form an import cycle.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from backend import diarization
from backend.request_checks import live_caption_running


class LoadRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    compute_type: str = "int8"
    runtime: str | None = None


@dataclass(frozen=True)
class ModelDeps:
    """What the model routes need from app.py."""
    catalog: tuple[dict[str, Any], ...]
    catalog_by_id: dict[str, dict[str, Any]]
    compute_types: frozenset[str] | set[str]
    default_model: str
    cache_root: Callable[[], Path]
    model_is_cached: Callable[[str], bool]
    cache_folder: Callable[[str], Path]
    folder_bytes: Callable[[Path], int]
    remove_model_folder: Callable[[Path], tuple[int, bool]]
    validate_model_settings: Callable[..., tuple[str, str]]
    model_capabilities: Callable[..., dict[str, Any]]
    public_error: Callable[[Exception], str]
    model_busy: type[Exception]


def register_model_routes(api: FastAPI, deps: ModelDeps) -> None:
    def runtimes() -> set[str]:
        return set(getattr(api.state.models, "adapters", {"faster-whisper": None}))

    @api.get("/api/models")
    def models():
        root = deps.cache_root()
        cached = sorted({p.name for p in root.glob("models--*") if p.is_dir()}) if root.exists() else []
        loaded = api.state.models.snapshot()
        available_runtimes = runtimes()
        available_models = [model for model in deps.catalog
                            if model["supported"] and model["runtime"] in available_runtimes]
        return {"default_model": deps.default_model, "compute_types": sorted(deps.compute_types),
                "models": [{**model, "cached": deps.model_is_cached(model["repository"])} for model in available_models],
                "cached_models": cached, "loaded_models": loaded,
                "runtimes": sorted(runtimes()),
                "runtime_capabilities": {name: deps.model_capabilities(name) for name in sorted(available_runtimes)},
                "custom_model_runtime": "CTranslate2 / faster-whisper",
                "custom_model_help": "Custom Hugging Face repositories must contain a compatible CTranslate2 Whisper model."}

    def transcription_running() -> bool:
        return live_caption_running(api) or any(j.status == "running" for j in api.state.jobs.values())

    @api.post("/api/models/unload")
    def unload_models():
        with api.state.jobs_lock:
            if transcription_running():
                raise HTTPException(409, "A transcription is running; wait for it or cancel it before unloading")
        diarization.stop_diarizer()
        return api.state.models.unload()

    @api.get("/api/models/cache")
    def model_cache():
        """Every catalog entry with whether its files are cached and how many bytes they take on disk."""
        models = []
        for model in deps.catalog:
            if model["capabilities"].get("hosted"):
                continue  # hosted models keep nothing on this Mac, so they have no cache to list
            try:
                folder = deps.cache_folder(model["repository"])
            except ValueError:
                models.append({"id": model["id"], "cached": False, "sizeBytes": None})
                continue
            present = folder.is_dir()
            models.append({"id": model["id"], "cached": deps.model_is_cached(model["repository"]),
                           "sizeBytes": deps.folder_bytes(folder) if present else None})
        return {"models": models}

    @api.delete("/api/models/cache/{model_id:path}")
    def delete_cached_model(model_id: str):
        """Delete one catalog model's cached files. Other models and their files are never touched."""
        model = deps.catalog_by_id.get(model_id)
        if model is None:
            raise HTTPException(404, "Model not found in the catalog")
        try:
            folder = deps.cache_folder(model["repository"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        with api.state.jobs_lock:
            jobs = list(api.state.jobs.values())
            running = transcription_running()
            # A queued job for this model would download into the folder as it is removed.
            wanted = any(j.model == model_id and j.status in ("queued", "running") for j in jobs)
            loaded = any(entry["model"] == model_id for entry in api.state.models.snapshot())
            if api.state.models.downloading(model_id):
                raise HTTPException(409, "This model is being downloaded; try again when it finishes")
            if wanted or (running and loaded):
                raise HTTPException(409, "This model is loaded and a transcription is running, or a job is queued "
                                         "for it; wait for the jobs to finish before deleting its files")
        if running:
            # Another model's transcription holds the manager, so it cannot be waited on; this model is not in use.
            freed, deleted = deps.remove_model_folder(folder)
        else:
            try:
                with api.state.models.exclusive():
                    api.state.models.evict(model_id)
                    freed, deleted = deps.remove_model_folder(folder)
            except deps.model_busy:
                raise HTTPException(409, "A model is being loaded; try again when it finishes") from None
        return {"id": model_id, "deleted": deleted, "freedBytes": freed}

    @api.post("/api/models/load")
    def load_model(request: LoadRequest):
        runtime, compute_type = deps.validate_model_settings(request.model, request.compute_type, 1, request.runtime,
                                                             available_runtimes=runtimes())
        with api.state.jobs_lock:
            if transcription_running():
                raise HTTPException(409, "A transcription is running; wait for it or cancel it before loading a model")
        try:
            return api.state.models.load(request.model, compute_type, runtime)
        except Exception as exc:
            raise HTTPException(503, f"Could not load or warm up model: {deps.public_error(exc)}") from exc
