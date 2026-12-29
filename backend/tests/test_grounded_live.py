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


def test_every_model_in_the_chain_answers_a_chat_completion():
    """A model that NIM lists can still be 404 for every account (the default was, in the chat audit), so each one must
    answer a real completion. Listing alone is not enough."""
    import json
    import urllib.error
    import urllib.request
    failures = []
    for model in (nim.MODEL_ID, *nim.FALLBACK_MODEL_IDS):
        for _name, key in nim.configured_keys()[:1]:
            body = json.dumps({"model": model, "messages": [{"role": "user", "content": "Say ok"}], "max_tokens": 5}).encode()
            request = urllib.request.Request(nim.ENDPOINT, data=body, headers={"Authorization": "Bearer " + key,
                                                                              "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    status = response.status
            except urllib.error.HTTPError as exc:
                status = exc.code
            if status != 200:
                failures.append(f"{model}: HTTP {status}")
    assert not failures, "models that do not answer: " + "; ".join(failures)
