"""Saved vocabulary hints: a term too long for the prompt limit must not hide the shorter terms after it."""
from backend import vocabulary


def test_hint_skips_a_term_that_does_not_fit_and_keeps_the_shorter_ones_after_it():
    saved = vocabulary.Vocabulary(terms=["Pneumonoultramicroscopic", "Kubernetes"])

    assert vocabulary.hint(saved, None, 20) == "Kubernetes"


def test_hint_keeps_fitting_terms_in_their_saved_order_around_a_skipped_one():
    saved = vocabulary.Vocabulary(terms=["Kubernetes", "Pneumonoultramicroscopic", "Postgres"])

    assert vocabulary.hint(saved, None, 20) == "Kubernetes, Postgres"
