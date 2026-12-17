"""The transcript digest that marks a saved AI result as stale. The vectors are shared with frontend/tests/transcript-digest.spec.ts."""
import pytest

from backend.transcript_digest import transcript_digest

VECTORS = [
    ([{"speaker": "Alice", "text": "Hello there", "start": 1.0}, {"speaker": None, "text": "Café — ok"}], "c4201a83-31"),
    ([], "811c9dc5-0"),
    ([{"text": "\ud800x"}], "80205f79-5"),
    ([{"speaker": "A", "text": "x"}], "842f0983-3"),
    ([{"speaker": "A", "text": "x2"}], "c70c41a3-4"),
]


@pytest.mark.parametrize("rows,expected", VECTORS)
def test_the_digest_matches_the_shared_vectors(rows, expected):
    assert transcript_digest(rows) == expected


def test_timestamps_never_change_the_digest():
    assert transcript_digest([{"text": "hi", "start": 1.0}]) == transcript_digest([{"text": "hi", "start": 9.5}])


def test_a_missing_speaker_and_an_empty_one_are_the_same():
    assert transcript_digest([{"text": "hi"}]) == transcript_digest([{"speaker": "", "text": "hi"}])


def test_an_edited_text_or_a_renamed_speaker_changes_the_digest():
    original = [{"speaker": "Ana", "text": "We agreed on Friday."}]
    assert transcript_digest(original) != transcript_digest([{"speaker": "Ana", "text": "We agreed on Monday."}])
    assert transcript_digest(original) != transcript_digest([{"speaker": "Ben", "text": "We agreed on Friday."}])


def test_segment_order_changes_the_digest():
    first, second = {"text": "one"}, {"text": "two"}
    assert transcript_digest([first, second]) != transcript_digest([second, first])
