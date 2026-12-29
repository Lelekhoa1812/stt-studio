"""Deterministic checks on AI output: every claim the checks flag must be one a reader can verify in the transcript."""
import unittest

from evaluation.chat_audit import (_segment_ids_for, check_action_items_text, check_grounded_items, check_translation,
                                   unsupported_names, unsupported_numbers)

MEETING = [
    {"start": 0, "end": 4, "speaker": "Speaker 1", "text": "Hi everyone, I'm Priya from finance."},
    {"start": 4, "end": 9, "speaker": "Speaker 2", "text": "Thanks Priya. I will send the budget to Sam by Friday."},
    {"start": 9, "end": 12, "speaker": "Speaker 1", "text": "Great. Sam, can you review it next Tuesday?"},
]
MEETING_TEXT = "\n".join(f"{s['speaker']}: {s['text']}" for s in MEETING)


class NumbersAndNamesTests(unittest.TestCase):
    def test_a_number_the_transcript_does_not_hold_is_flagged(self):
        self.assertEqual(unsupported_numbers("We spent 4,200 dollars.", "We spent 4200 dollars."), [])
        self.assertEqual(unsupported_numbers("We spent 9,000 dollars.", "We spent 4200 dollars."), ["9000"])

    def test_a_name_the_transcript_does_not_hold_is_flagged(self):
        self.assertEqual(unsupported_names("Priya will send the budget.", MEETING_TEXT), [])
        self.assertEqual(unsupported_names("Owner: Maria will send it.", MEETING_TEXT), ["Maria"])

    def test_structure_words_are_not_names(self):
        self.assertEqual(unsupported_names("Owner not named. Due: none. Summary follows.", MEETING_TEXT), [])

    def test_number_words_and_sentence_starters_are_not_names(self):
        reply = "Two speakers agree. Beyond that, Note the plan. Overall, Several points were made. Neither spoke twice."
        self.assertEqual(unsupported_names(reply, MEETING_TEXT), [])


class GroundedItemTests(unittest.TestCase):
    def test_a_verbatim_quote_with_a_named_owner_passes(self):
        items = [{"task": "send the budget", "owner": "Speaker 2", "due": "by Friday", "segment_ids": [1],
                  "quote": "I will send the budget to Sam by Friday."}]
        self.assertEqual(check_grounded_items(items, MEETING), [])

    def test_a_paraphrased_quote_is_flagged(self):
        items = [{"task": "send", "owner": None, "due": None, "segment_ids": [1],
                  "quote": "They promised to ship the money soon."}]
        self.assertTrue(any("quote" in problem for problem in check_grounded_items(items, MEETING)))

    def test_the_last_segment_can_be_cited_without_a_phantom_neighbour(self):
        self.assertEqual(_segment_ids_for({"segment_id": 2}, 3), [2])
        self.assertEqual(_segment_ids_for({"segment_id": 0}, 3), [0, 1])

    def test_a_citation_to_a_missing_segment_is_flagged(self):
        items = [{"task": "x", "owner": None, "due": None, "segment_ids": [9],
                  "quote": "I will send the budget to Sam by Friday."}]
        self.assertTrue(any("segment" in problem for problem in check_grounded_items(items, MEETING)))

    def test_a_due_date_not_said_in_the_quote_is_flagged(self):
        items = [{"task": "send the budget", "owner": None, "due": "next week", "segment_ids": [1],
                  "quote": "I will send the budget to Sam by Friday."}]
        self.assertTrue(any("due" in problem for problem in check_grounded_items(items, MEETING)))

    def test_an_owner_who_is_not_in_the_transcript_is_flagged(self):
        items = [{"task": "send the budget", "owner": "Maria", "due": None, "segment_ids": [1],
                  "quote": "I will send the budget to Sam by Friday."}]
        self.assertTrue(any("owner" in problem for problem in check_grounded_items(items, MEETING)))


class ActionItemTextTests(unittest.TestCase):
    def test_an_unnamed_owner_may_be_written_as_not_named(self):
        reply = "- Owner: Owner not named. Task: update the onboarding doc."
        self.assertEqual(check_action_items_text(reply, "We should update the onboarding doc."), [])

    def test_a_dash_separated_reply_with_owner_not_named_passes(self):
        reply = "- Owner not named — Update the onboarding doc — Due April 2"
        transcript = "Speaker 1: We should update the onboarding doc.\nSpeaker 2: Agreed, let's do it by April 2."
        self.assertEqual(check_action_items_text(reply, transcript), [])

    def test_an_owner_label_and_a_colon_form_are_read(self):
        transcript = "Speaker 1: Sam, can you check the server logs?\nSpeaker 2: Sure, I will check them this afternoon."
        self.assertEqual(check_action_items_text("- Owner: Sam — Task: Check the server logs — Due: This afternoon.",
                                                 transcript), [])
        self.assertEqual(check_action_items_text("- Owner not named: Launch the beta — due May 5.",
                                                 "We agreed to launch the beta on May 5."), [])

    def test_an_addressed_as_name_is_checked_by_the_name_not_the_tag(self):
        transcript = "Speaker 1: Sam, can you review it next Tuesday?\nSpeaker 3: Yes, I'll review it Tuesday."
        self.assertEqual(check_action_items_text("- Owner: Speaker 3 (addressed as Sam) — Task: Review the budget — "
                                                 "Due: Tuesday", transcript), [])
        self.assertTrue(check_action_items_text("- Owner: Speaker 3 (addressed as Maria) — Task: Review it", transcript))

    def test_due_date_label_is_read_as_a_due_field(self):
        transcript = "Speaker 2: Sure, I will check them this afternoon."
        self.assertEqual(check_action_items_text("- Owner not named — Task: Check the logs — Due date: This afternoon",
                                                 transcript), [])
        self.assertTrue(check_action_items_text("- Owner not named — Task: Check the logs — Due date: Monday",
                                                transcript))

    def test_prose_that_mentions_due_is_not_a_due_field(self):
        self.assertEqual(check_action_items_text("- No one is named, so there is no owner, task, or due date to list.",
                                                 MEETING_TEXT), [])

    def test_an_owner_the_transcript_never_names_is_flagged(self):
        reply = "- Owner: Maria. Task: send the budget."
        self.assertTrue(check_action_items_text(reply, MEETING_TEXT))
        self.assertTrue(check_action_items_text("- Owner: Maria — Task: send the budget", MEETING_TEXT))

    def test_a_due_date_the_transcript_does_not_state_is_flagged(self):
        reply = "- Owner: Priya. Task: send the budget. Due: Monday."
        self.assertTrue(any("Monday" in problem for problem in check_action_items_text(reply, MEETING_TEXT)))


class TranslationTests(unittest.TestCase):
    def test_numbers_and_speaker_labels_survive(self):
        sources = ["Speaker 1: We spent 4200 dollars.", "Speaker 2: Ok."]
        self.assertEqual(check_translation(sources, ["Speaker 1: 4200ドルを使った。", "Speaker 2: はい。"]), [])

    def test_a_dropped_number_or_label_is_flagged(self):
        sources = ["Speaker 1: We spent 4200 dollars."]
        problems = check_translation(sources, ["Speaker 2: 多くのお金を使った。"])
        self.assertTrue(any("4200" in problem for problem in problems))
        self.assertTrue(any("Speaker 1" in problem for problem in problems))

    def test_a_missing_line_is_flagged(self):
        self.assertTrue(check_translation(["Speaker 1: a", "Speaker 2: b"], ["Speaker 1: a"]))


if __name__ == "__main__":
    unittest.main()
