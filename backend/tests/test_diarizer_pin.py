"""The speaker pipeline and both of its sub-models load at pinned Hugging Face revisions, so a new upload cannot change
what runs unnoticed. The pipeline config is vendored with the two sub-model revisions added; removing them gives back
the exact upstream file, which is checked by hash."""
import ast
import hashlib
import re
from pathlib import Path

import yaml

from backend import diarization

CLI = Path(diarization.CLI_PATH)
CONFIG = Path(diarization.__file__).with_name(diarization.PIPELINE_CONFIG_NAME)
# Revision cached on the verified machine (refs/main of pyannote/speaker-diarization-3.1), checked on 2026-12-29.
PINNED_REVISION = "84fd25912480287da0247647c3d2b4853cb3ee5d"
# Upstream config.yaml at PINNED_REVISION, sha256 computed from the verified cache on 2026-12-29.
UPSTREAM_CONFIG_SHA256 = "04ad9cd59a93c3a7c754200ecc9e1c4ba87bf1657ef8a4debf7555e711daeeda"
HEX40 = re.compile(r"^[0-9a-f]{40}$")


def _cli_tree() -> ast.Module:
    """diarize_cli.py runs under the diarizer's own Python, so it is read as source and never imported."""
    return ast.parse(CLI.read_text(encoding="utf-8"))


def _cli_assignment(name: str):
    for node in _cli_tree().body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"diarize_cli.py must define {name}")


def _pipeline_params() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["pipeline"]["params"]


def test_the_revision_is_a_full_commit_hash():
    assert HEX40.match(diarization.MODEL_REVISION)


def test_the_revision_is_the_one_verified_on_this_machine():
    assert diarization.MODEL_REVISION == PINNED_REVISION


def test_the_upstream_config_hash_is_the_one_recorded():
    assert diarization.UPSTREAM_CONFIG_SHA256 == UPSTREAM_CONFIG_SHA256


def test_the_vendored_config_is_the_upstream_file_plus_pinned_sub_model_revisions():
    text = CONFIG.read_text(encoding="utf-8")
    stripped = text
    for model, revision in diarization.SUB_MODEL_REVISIONS.items():
        assert f"{model}@{revision}" in text, f"{model} must be pinned in {CONFIG.name}"
        stripped = stripped.replace(f"{model}@{revision}", model)
    assert hashlib.sha256(stripped.encode("utf-8")).hexdigest() == UPSTREAM_CONFIG_SHA256


def test_every_sub_model_in_the_config_carries_a_full_revision():
    params = _pipeline_params()
    for key in ("segmentation", "embedding"):
        model, _, revision = params[key].partition("@")
        assert model in diarization.SUB_MODEL_REVISIONS
        assert HEX40.match(revision), f"{key} is unpinned: {params[key]}"
        assert diarization.SUB_MODEL_REVISIONS[model] == revision


def test_the_config_names_the_same_models_as_upstream():
    params = _pipeline_params()
    assert {params["segmentation"].partition("@")[0], params["embedding"].partition("@")[0]} == set(
        diarization.SUB_MODEL_REVISIONS)


def test_the_cli_loads_the_vendored_config_and_the_pinned_pipeline():
    assert _cli_assignment("PIPELINE_CONFIG") == diarization.PIPELINE_CONFIG_NAME
    assert CONFIG.is_file()
    # The pipeline is loaded from that file, not from a hub name that could move.
    loads = [node for node in ast.walk(_cli_tree())
             if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "from_pretrained"]
    assert loads and all(isinstance(call.args[0], ast.Name) and call.args[0].id == "PIPELINE_CONFIG_PATH"
                         for call in loads)


def test_the_cli_pipeline_is_the_pinned_one_not_the_bare_name():
    # Nothing in the CLI may load the bare pipeline name, with or without a revision.
    source = CLI.read_text(encoding="utf-8")
    assert f'"{diarization.MODEL_ID}' not in source and f"'{diarization.MODEL_ID}" not in source
