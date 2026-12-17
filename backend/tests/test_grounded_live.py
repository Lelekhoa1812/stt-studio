"""Opt-in eval of the cited modes against real NVIDIA NIM: STT_STUDIO_REAL_NIM=1 with a key in .env or the environment.

Fixed transcript, fixed expectations: it fails when a model route changes, is retired (HTTP 410) or stops quoting faithfully.
"""
import os

import pytest

from backend import nim

pytestmark = pytest.mark.skipif(os.environ.get("STT_STUDIO_REAL_NIM") != "1" or not nim.configured_keys(),
                                reason="opt-in: set STT_STUDIO_REAL_NIM=1 with a NVIDIA_NIM_API_KEY_n")

SEGMENTS = [
    {"start": 0, "end": 4, "speaker": "Speaker 1", "text": "Hi everyone, I'm Priya from finance."},
    {"start": 4, "end": 9, "speaker": "Speaker 2", "text": "Thanks Priya. I will send the budget to Sam by Friday."},
    {"start": 9, "end": 12, "speaker": "Speaker 1", "text": "Great. Sam, can you review it next Tuesday?"},
    {"start": 12, "end": 14, "speaker": "Speaker 3", "text": "Yes, I'll review it Tuesday."},
]


def test_action_items_are_verified_and_owner_comes_from_the_quote():
    out = nim.generate_grounded("action_items_cited", SEGMENTS, nim.configured_keys())
    assert out["items"] and out["windows_failed"] == 0
    assert any("budget" in item["task"].lower() for item in out["items"])
    assert all(item["segment_id"] in range(4) for item in out["items"])


def test_speaker_name_is_proposed_only_for_the_self_introduction():
    out = nim.generate_grounded("speaker_names", SEGMENTS, nim.configured_keys())
    assert [(i["label"], i["name"]) for i in out["items"]] == [("Speaker 1", "Priya")]


def test_every_fallback_model_is_still_listed_by_nim():
    import json
    import urllib.request
    request = urllib.request.Request("https://integrate.api.nvidia.com/v1/models",
                                     headers={"Authorization": "Bearer " + nim.configured_keys()[0][1]})
    listed = {m["id"] for m in json.load(urllib.request.urlopen(request, timeout=30))["data"]}
    assert {nim.MODEL_ID, *nim.FALLBACK_MODEL_IDS} <= listed
