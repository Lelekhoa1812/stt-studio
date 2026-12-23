"""Recognise known speakers: name a voice once and have it labelled in later recordings.

A voice fingerprint (the speaker embedding the diarizer computes) is biometric data. It is off until the person turns
it on, stays in the local database only, and is never sent to a client, written to a backup or an export, or logged.
Turning the setting off, or forgetting a voice, deletes the stored fingerprints.
"""
from __future__ import annotations

import math
import time
import uuid
from typing import Any, Callable

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field, StrictBool

from backend import exporters

ENABLED_KEY = "recognise_speakers"
SPEAKERS_KEY = "known_speakers"
MAX_KNOWN = 50
MAX_JOB_VOICES = 50
MAX_DIMENSIONS = 512  # pyannote 3.1 gives 256
MAX_SAMPLES = 10  # a saved voice is the running mean of at most this many remembered recordings
MAX_NAME = 80
# Cosine distance. On synthetic (macOS `say`) recordings the same voice measured 0.01-0.03 and different voices 0.36
# or more. Real voices vary far more between rooms and microphones, so a miss is expected sometimes; a wrong name is
# the worse mistake, which is why this sits well below the different-voice distances.
MATCH_DISTANCE = 0.25
# A voice about equally close to two saved people is left unnamed.
MATCH_MARGIN = 0.1


def unit(vector: Any) -> list[float] | None:
    """The vector scaled to length 1, or None when it is not a usable fingerprint."""
    if not isinstance(vector, list) or not 0 < len(vector) <= MAX_DIMENSIONS:
        return None
    if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector):
        return None
    length = math.sqrt(sum(value * value for value in vector))
    if not 0 < length < math.inf:
        return None
    return [round(value / length, 6) for value in vector]


def distance(left: list[float], right: list[float]) -> float:
    """Cosine distance of two unit vectors; vectors of different sizes never match."""
    if len(left) != len(right):
        return 2.0
    return 1.0 - sum(a * b for a, b in zip(left, right))


def match(voices: dict[str, list[float]], known: list[dict[str, Any]]) -> dict[str, str]:
    """{label: saved name}. Closest pairs are taken first, and each label and each person is used once."""
    pairs = []
    for label, vector in voices.items():
        ranked = sorted((distance(vector, person["embedding"]), person["name"]) for person in known)
        if not ranked or ranked[0][0] > MATCH_DISTANCE:
            continue
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < MATCH_MARGIN:
            continue
        pairs.append((ranked[0][0], label, ranked[0][1]))
    names: dict[str, str] = {}
    for _distance, label, name in sorted(pairs):
        if name not in names.values():
            names[label] = name
    return names


def enabled(store: Any) -> bool:
    return store.get_setting(ENABLED_KEY) is True


def _known(store: Any) -> list[dict[str, Any]]:
    return store.get_setting(SPEAKERS_KEY) or []


def record(store: Any, job: Any, voices: dict[str, list[float]]) -> dict[str, str]:
    """Keep a job's voice fingerprints and name the voices that are recognised. The caller holds jobs_lock.

    Does nothing when the setting is off, including when it was turned off while the job ran. A name the person
    already gave is never replaced.
    """
    if not enabled(store):
        return {}
    kept = {label: vector for label, raw in list(voices.items())[:MAX_JOB_VOICES] if (vector := unit(raw))}
    job.speaker_embeddings = kept
    taken = {name.casefold() for name in job.speaker_names.values()}
    recognised = {label: name for label, name in match(kept, _known(store)).items()
                  if label not in job.speaker_names and name.casefold() not in taken}
    job.speaker_names = {**job.speaker_names, **recognised}
    return recognised


class EnabledRequest(BaseModel):
    enabled: StrictBool


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)


class RememberRequest(NameRequest):
    job_id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=200)


def _clean(name: str) -> str:
    cleaned = exporters.clean_name(name)
    if not cleaned:
        raise HTTPException(422, "Enter a name")
    return cleaned


def register_known_speaker_routes(api: FastAPI, find_job: Callable[[str], Any]) -> None:
    """Attach the routes to `api`. The jobs lock guards the setting, the list and every job's fingerprints."""

    def listing() -> dict[str, Any]:
        store = api.state.store
        return {"enabled": enabled(store), "limit": MAX_KNOWN,
                "speakers": [{key: person[key] for key in ("id", "name", "created_at", "samples")}
                             for person in _known(store)]}

    def purge(doomed: Callable[[str, list[float], dict[str, str]], bool]) -> None:
        """Delete the per-job fingerprints for which `doomed(label, vector, job_names)` is true."""
        def keep(voices: dict, names: dict) -> dict:
            return {label: vector for label, vector in voices.items() if not doomed(label, vector, names)}
        for job in api.state.jobs.values():
            job.speaker_embeddings = keep(job.speaker_embeddings, job.speaker_names)
        api.state.store.filter_voiceprints(keep)

    def find(speakers: list[dict[str, Any]], speaker_id: str) -> dict[str, Any]:
        person = next((person for person in speakers if person["id"] == speaker_id), None)
        if person is None:
            raise HTTPException(404, "Saved voice not found")
        return person

    @api.get("/api/known-speakers")
    def list_known():
        return listing()

    @api.put("/api/known-speakers/enabled")
    def set_enabled(request: EnabledRequest):
        """Turn recognition on or off. Turning it off deletes every stored voice fingerprint."""
        with api.state.jobs_lock:
            api.state.store.set_setting(ENABLED_KEY, request.enabled)
            if not request.enabled:
                api.state.store.set_setting(SPEAKERS_KEY, [])
                purge(lambda *_: True)
        return listing()

    @api.post("/api/known-speakers", responses={404: {"description": "Job not found"},
                                                409: {"description": "Recognition is off, the job has no voice "
                                                                     "fingerprint for the label, or the list is full"}})
    def remember(request: RememberRequest):
        """Save the voice behind a job's speaker label under a name."""
        name = _clean(request.name)
        with api.state.jobs_lock:
            store = api.state.store
            if not enabled(store):
                raise HTTPException(409, "Recognising known speakers is turned off")
            job = find_job(request.job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            vector = job.speaker_embeddings.get(request.label)
            if vector is None:
                raise HTTPException(409, "There is no voice fingerprint for this speaker. Transcribe the recording "
                                         "again with speaker labels while recognition is on.")
            speakers = _known(store)
            person = next((p for p in speakers if p["name"].casefold() == name.casefold()), None)
            if person is None:
                if len(speakers) >= MAX_KNOWN:
                    raise HTTPException(409, f"At most {MAX_KNOWN} voices can be saved; forget one first")
                speakers.append({"id": uuid.uuid4().hex, "name": name, "embedding": vector,
                                 "created_at": time.time(), "samples": 1})
            else:
                weight = min(person["samples"], MAX_SAMPLES - 1)
                mean = unit([old * weight + new for old, new in zip(person["embedding"], vector)])
                if len(person["embedding"]) != len(vector) or mean is None:
                    mean, weight = vector, 0
                person.update(name=name, embedding=mean, samples=weight + 1)
            store.set_setting(SPEAKERS_KEY, speakers)
        return listing()

    @api.patch("/api/known-speakers/{speaker_id}", responses={404: {"description": "Saved voice not found"},
                                                             409: {"description": "The name is taken"}})
    def rename(speaker_id: str, request: NameRequest):
        """Rename a saved voice. Transcripts already labelled keep their names."""
        name = _clean(request.name)
        with api.state.jobs_lock:
            speakers = _known(api.state.store)
            person = find(speakers, speaker_id)
            if any(p is not person and p["name"].casefold() == name.casefold() for p in speakers):
                raise HTTPException(409, "Another saved voice has this name")
            person["name"] = name
            api.state.store.set_setting(SPEAKERS_KEY, speakers)
        return listing()

    @api.delete("/api/known-speakers/{speaker_id}", responses={404: {"description": "Saved voice not found"}})
    def forget(speaker_id: str):
        """Delete one saved voice, and the fingerprints in transcripts that carry its name or sound like it."""
        with api.state.jobs_lock:
            speakers = _known(api.state.store)
            person = find(speakers, speaker_id)
            speakers.remove(person)
            api.state.store.set_setting(SPEAKERS_KEY, speakers)
            name = person["name"].casefold()
            purge(lambda label, vector, names: names.get(label, "").casefold() == name
                  or distance(vector, person["embedding"]) <= MATCH_DISTANCE)
        return listing()

    @api.delete("/api/known-speakers")
    def forget_all():
        """Delete every saved voice and every fingerprint. The setting stays as it is."""
        with api.state.jobs_lock:
            api.state.store.set_setting(SPEAKERS_KEY, [])
            purge(lambda *_: True)
        return listing()

    @api.get("/api/jobs/{job_id}/voices", responses={404: {"description": "Job not found"}})
    def job_voices(job_id: str):
        """Which of a job's speaker labels have a voice fingerprint that can be remembered. Never the fingerprint."""
        with api.state.jobs_lock:
            job = find_job(job_id)
            if job is None:
                raise HTTPException(404, "Job not found")
            on = enabled(api.state.store)
            return {"enabled": on, "labels": sorted(job.speaker_embeddings) if on else []}
