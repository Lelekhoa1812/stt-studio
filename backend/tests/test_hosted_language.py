from backend.model_catalog import MODEL_CATALOG_BY_ID
from backend.request_checks import _accept_controls

ELEVENLABS = "elevenlabs/scribe_v2"
FISH = "fish/transcribe-2-pro"


def test_elevenlabs_takes_a_language_choice_and_fish_does_not():
    assert MODEL_CATALOG_BY_ID[ELEVENLABS]["capabilities"]["languageHint"] == "codes"
    assert MODEL_CATALOG_BY_ID[FISH]["capabilities"]["languageHint"] == "auto"


def test_a_language_is_kept_for_elevenlabs_and_reported_as_ignored_for_fish():
    kept = _accept_controls(ELEVENLABS, "freerouter-cloud", 5, True, None, "en")
    assert kept.language == "en"
    assert "language" not in kept.ignored
    dropped = _accept_controls(FISH, "freerouter-cloud", 5, True, None, "en")
    assert dropped.language is None
    assert "language" in dropped.ignored
