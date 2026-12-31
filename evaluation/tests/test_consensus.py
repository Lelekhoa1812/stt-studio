import unittest

from evaluation.consensus import agreed_words, missed_share


class ConsensusTests(unittest.TestCase):
    def test_only_words_both_references_have_in_order_are_agreed(self):
        first = "we ship the report on friday morning"
        second = "we shipped the report friday morning"
        self.assertEqual(agreed_words(first, second), ["we", "the", "report", "friday", "morning"])

    def test_missed_share_is_the_part_of_the_agreed_words_the_transcript_lacks(self):
        agreed = ["we", "the", "report", "friday", "morning"]
        self.assertAlmostEqual(missed_share(agreed, "we sent the report on friday"), 1 / 5)

    def test_missed_share_is_none_without_agreed_words(self):
        self.assertIsNone(missed_share([], "anything"))


if __name__ == "__main__":
    unittest.main()
