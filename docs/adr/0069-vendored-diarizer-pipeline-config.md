# ADR 0069: Vendor the diarizer pipeline config with its sub-models pinned

Status: Accepted (2026-12-29). Supersedes the "Not pinned" consequence of ADR 0067.

## Context
ADR 0067 pinned `pyannote/speaker-diarization-3.1` at a commit, but the pipeline's own `config.yaml` names
its two sub-models with no revision: `pyannote/segmentation-3.0` and `pyannote/wespeaker-voxceleb-resnet34-LM`.
Those two still floated, so a new upload to either repository would change what runs. pyannote 3.4.0 accepts a
`repo@revision` string in the config (`pyannote/audio/core/model.py` splits on `@`), but the pipeline config
is fetched from the hub by name, so the config itself cannot carry the pins.

## Decision
- `backend/diarizer_pipeline.yaml` is vendored. It is the upstream `config.yaml` at
  `84fd25912480287da0247647c3d2b4853cb3ee5d` with exactly two lines changed:
  - `segmentation: pyannote/segmentation-3.0@e66f3d3b9eb0873085418a7b813d3b369bf160bb`
  - `embedding: pyannote/wespeaker-voxceleb-resnet34-LM@837717ddb9ff5507820346191109dc79c958d614`
- The upstream file's sha256 is `04ad9cd59a93c3a7c754200ecc9e1c4ba87bf1657ef8a4debf7555e711daeeda` (469 bytes).
  Removing the two `@revision` suffixes must give back that hash. A test checks it.
- `backend/diarize_cli.py` loads `Pipeline.from_pretrained(PIPELINE_CONFIG_PATH, ...)`, the local file, so no
  hub name that can move is loaded. The sub-model revisions are the ones that `refs/main` pointed to in the
  local Hugging Face cache on 2026-12-29, which is what the app had been loading. `use_auth_token` still reaches
  the sub-models (pyannote's `params.setdefault("use_auth_token", …)`).
- `backend/diarization.py` holds `SUB_MODEL_REVISIONS` and `UPSTREAM_CONFIG_SHA256`. The CLI cannot import
  backend modules, so `backend/tests/test_diarizer_pin.py` reads the YAML and the CLI source as text.

## Verification (2026-12-29)
- The CLI's `load()` succeeds with the local config on this Mac (MPS), with the token from `.env`.
- A two-voice `say` recording (`/tmp/diar-test.wav`, 11 s) gives identical turns through the old checkpoint
  and the vendored config: `[[30, 4975, "spk_0"], [5954, 10425, "spk_0"]]`. No regression. Both merge the two
  synthetic voices into one label, which is the known limit of synthetic voices (F2 in `takeover.md`).

## Consequences
- Updating a sub-model is a deliberate edit: change the YAML and `SUB_MODEL_REVISIONS`, update
  `UPSTREAM_CONFIG_SHA256` only if the upstream pipeline also changes, re-check the licence (wespeaker is
  CC-BY-4.0 and needs attribution; the skill docs say so), and re-run the speaker tests.
- The vendored YAML has no comments, so the hash test stays exact. Provenance lives here.
- The pinned sub-model revisions are not verified against the hub from CI (no network in tests); the test
  checks the file and the constants agree.
- The community-1 migration remains deferred (ADR 0067, D4).
