"""The speaker model is loaded at a pinned Hugging Face revision, so a new upload cannot change what runs unnoticed."""
import ast
from pathlib import Path

from backend import diarization

CLI = Path(diarization.CLI_PATH)
# Revision cached on the verified machine (refs/main of pyannote/speaker-diarization-3.1), checked on 2026-12-29.
PINNED_REVISION = "84fd25912480287da0247647c3d2b4853cb3ee5d"


def _cli_checkpoint() -> str:
    """Read CHECKPOINT from diarize_cli.py without importing it: that file runs under the diarizer's own Python."""
    for node in ast.parse(CLI.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "CHECKPOINT" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("diarize_cli.py must define CHECKPOINT")


def test_the_revision_is_a_full_commit_hash():
    assert len(diarization.MODEL_REVISION) == 40
    int(diarization.MODEL_REVISION, 16)


def test_the_revision_is_the_one_verified_on_this_machine():
    assert diarization.MODEL_REVISION == PINNED_REVISION


def test_the_cli_loads_exactly_the_pinned_checkpoint():
    assert _cli_checkpoint() == f"{diarization.MODEL_ID}@{diarization.MODEL_REVISION}"

