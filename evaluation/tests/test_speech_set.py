"""The speech set: its clips are valid, and the report shows what each model got wrong, clip by clip."""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from evaluation import speech_set
from evaluation.speech_set import CLIPS, clip_differences, render_report, score_model
from evaluation.wer import tokenize


def _english_voices() -> set[str]:
    if shutil.which("say") is None:
        return set()
    listed = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    return {line.split()[0] for line in listed.splitlines() if " en_" in line}


class ClipSetTests(unittest.TestCase):
    def test_every_clip_has_a_unique_id_and_enough_words_to_score(self):
        ids = [clip["id"] for clip in CLIPS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(CLIPS), 10)
        for clip in CLIPS:
            self.assertGreaterEqual(len(tokenize(clip["text"])), 20, clip["id"])

    def test_the_set_covers_several_accents_and_fast_speech(self):
        voices = {clip["voice"] for clip in CLIPS}
        self.assertGreaterEqual(len(voices), 4)
        self.assertTrue(any(clip["rate"] >= 260 for clip in CLIPS))

    def test_every_voice_is_installed_on_this_mac(self):
        installed = _english_voices()
        if not installed:
            self.skipTest("macOS say is not available")
        self.assertLessEqual({clip["voice"] for clip in CLIPS}, installed)


class ScoringTests(unittest.TestCase):
    def test_a_correct_transcript_has_no_differences(self):
        self.assertEqual(clip_differences("Send the budget by 9:30.", "send the budget by 9:30"), [])

    def test_differences_name_the_words_that_were_wrong(self):
        diffs = clip_differences("Linh sends the Q3 budget.", "Lin sends the Q3 budget.")
        self.assertEqual(diffs, [("replace", "linh", "lin")])

    def test_a_number_written_the_same_way_is_not_a_difference(self):
        self.assertEqual(clip_differences("We spent 4,200 dollars.", "We spent 4200 dollars."), [])

    def test_score_model_pools_the_words_of_every_clip(self):
        results = {"a": {"reference": "one two three four", "hypothesis": "one two three four"},
                   "b": {"reference": "five six seven eight", "hypothesis": "five six seven nine"}}
        score = score_model(results)
        self.assertEqual(score["errors"], 1)
        self.assertEqual(score["reference_words"], 8)
        self.assertAlmostEqual(score["wer"], 1 / 8)


class ReportTests(unittest.TestCase):
    def test_the_report_has_a_row_per_model_and_the_differences_per_clip(self):
        per_model = {"small": {"clips": {"c1": {"reference": "a b c", "hypothesis": "a x c"}}}}
        report = render_report(per_model, clip_titles={"c1": "Clip one"})
        self.assertIn("| small |", report)
        self.assertIn("Clip one", report)
        self.assertIn("b -> x", report)


if __name__ == "__main__":
    unittest.main()


class FormatNormalizationTests(unittest.TestCase):
    """Spoken number words and written digits are the same content: both sides are normalised before scoring."""

    def test_spoken_numbers_become_digits(self):
        from evaluation.speech_set import normalize_format
        self.assertEqual(normalize_format("fifteen percent"), "15")
        self.assertEqual(normalize_format("four thousand two hundred dollars"), "4200")
        self.assertEqual(normalize_format("two hundred and forty milliseconds"), "240 milliseconds")
        self.assertEqual(normalize_format("one point eight seconds"), "1.8 seconds")

    def test_ordinal_suffixes_and_written_digits_match_the_digits(self):
        from evaluation.speech_set import normalize_format
        self.assertEqual(normalize_format("14th March"), "14 March")
        self.assertEqual(normalize_format("$4,200 and 15%"), "4,200 and 15")

    def test_a_word_that_is_not_a_number_is_left_alone(self):
        from evaluation.speech_set import normalize_format
        self.assertEqual(normalize_format("Mei Lin sends the roadmap"), "Mei Lin sends the roadmap")

    def test_format_only_difference_scores_zero_after_normalisation(self):
        from evaluation.speech_set import score_model
        raw = score_model({"c": {"reference": "It is 240 milliseconds.", "hypothesis": "It is two hundred and forty milliseconds."}})
        normal = score_model({"c": {"reference": "It is 240 milliseconds.", "hypothesis": "It is two hundred and forty milliseconds."}}, normalise=True)
        self.assertGreater(raw["wer"], 0)
        self.assertEqual(normal["wer"], 0)


class ClipCacheTests(unittest.TestCase):
    """A changed clip text, voice or rate must never reuse an old rendering."""

    def test_the_rendered_file_name_changes_with_the_text(self):
        from evaluation.speech_set import clip_file
        from pathlib import Path
        first = {"id": "c", "voice": "Daniel", "rate": 175, "text": "one two three"}
        changed = {**first, "text": "one two four"}
        self.assertNotEqual(clip_file(first, Path("/x")), clip_file(changed, Path("/x")))
        self.assertEqual(clip_file(first, Path("/x")), clip_file(dict(first), Path("/x")))


class DateAndCurrencyFormatTests(unittest.TestCase):
    def test_a_currency_symbol_and_the_word_dollars_are_the_same(self):
        from evaluation.speech_set import normalize_format
        self.assertEqual(normalize_format("We spent $4,200."), normalize_format("We spent 4,200 dollars."))

    def test_the_day_before_the_month_is_written_one_way(self):
        from evaluation.speech_set import normalize_format
        self.assertEqual(normalize_format("the 12th of May"), normalize_format("12 May"))
        self.assertEqual(normalize_format("March 14"), normalize_format("14 March"))
        self.assertEqual(normalize_format("the meeting on March 14"), "the meeting on 14 March")


class HintTests(unittest.TestCase):
    """The hinted run sends the product's own prompt, and only to runtimes that accept one."""

    def test_every_hint_term_appears_in_a_reference(self):
        from evaluation.speech_set import HINT_TERMS

        references = " ".join(clip["text"].lower() for clip in CLIPS)
        for term in HINT_TERMS:
            self.assertIn(term.lower(), references, term)

    def test_faster_whisper_and_qwen_get_the_product_prompt(self):
        from backend.request_checks import MAX_INITIAL_PROMPT_CHARS
        from backend.vocabulary import Vocabulary, hint
        from evaluation.speech_set import HINT_TERMS, MODELS, hint_prompt

        expected = hint(Vocabulary(terms=list(HINT_TERMS)), None, MAX_INITIAL_PROMPT_CHARS)
        self.assertIsNotNone(expected)
        self.assertEqual(hint_prompt(MODELS["small"]), expected)
        self.assertEqual(hint_prompt(MODELS["large-v3"]), expected)
        self.assertEqual(hint_prompt(MODELS["qwen"]), expected)

    def test_parakeet_gets_no_prompt_because_the_product_drops_it(self):
        from evaluation.speech_set import MODELS, hint_prompt

        self.assertIsNone(hint_prompt(MODELS["parakeet"]))

    def test_a_supplied_word_list_is_hinted_in_place_of_the_built_in_one(self):
        from evaluation.speech_set import MODELS, hint_prompt

        self.assertEqual(hint_prompt(MODELS["small"], ("Kubernetes", "GST")), "Kubernetes, GST")


class DecodeTests(unittest.TestCase):
    """The batched run asks the product for faster-whisper's batched pipeline; the default run does not."""

    def test_batched_run_requests_the_batched_pipeline(self):
        from evaluation.speech_set import decode_control

        self.assertTrue(decode_control(batched=True).batched)
        self.assertFalse(decode_control(batched=False).batched)


class LongRecordingTests(unittest.TestCase):
    """One recording of all ten clips, longer than a 30-second window, so batching and sequential decoding differ."""

    def test_the_long_reference_is_every_clip_in_order(self):
        from evaluation.speech_set import CLIPS as ALL, long_reference

        self.assertEqual(long_reference(), " ".join(clip["text"] for clip in ALL))

    def test_joined_audio_keeps_every_part_and_adds_the_gaps(self):
        import tempfile
        import wave
        from pathlib import Path

        from evaluation.speech_set import join_wavs

        with tempfile.TemporaryDirectory() as tmp:
            parts = []
            for index in range(3):
                path = Path(tmp) / f"part{index}.wav"
                with wave.open(str(path), "wb") as out:
                    out.setnchannels(1)
                    out.setsampwidth(2)
                    out.setframerate(16000)
                    out.writeframes(b"\x01\x00" * 16000)  # one second of audio
                parts.append(path)
            joined = join_wavs(parts, Path(tmp) / "joined.wav", gap_seconds=1.0)
            with wave.open(str(joined)) as read:
                self.assertEqual(read.getframerate(), 16000)
                self.assertEqual(read.getnframes(), 3 * 16000 + 2 * 16000)  # three parts, two one-second gaps


class ReversedRecordingTests(unittest.TestCase):
    def test_the_reversed_reference_plays_the_clips_last_first(self):
        from evaluation.speech_set import CLIPS as ALL, long_reference

        self.assertEqual(long_reference(reverse=True), " ".join(clip["text"] for clip in reversed(ALL)))


class ConditioningTests(unittest.TestCase):
    """The conditioning experiment passes the option through and joins the segment text."""

    def test_the_option_reaches_the_decoder_and_the_text_is_joined(self):
        from pathlib import Path

        from evaluation.speech_set import transcribe_direct

        seen: dict = {}

        class Segment:
            def __init__(self, text):
                self.text = text

        class FakeModel:
            def transcribe(self, audio, **options):
                seen.update(options)
                return iter([Segment(" first part "), Segment("second part")]), None

        import tempfile
        import wave

        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "clip.wav"
            with wave.open(str(clip), "wb") as writer:
                writer.setnchannels(1)
                writer.setsampwidth(2)
                writer.setframerate(16000)
                writer.writeframes(b"\x00\x00" * 16000)
            text = transcribe_direct({"model": "small"}, clip, condition_on_previous_text=False,
                                     factory=lambda model, compute_type: FakeModel())
        self.assertEqual(text, "first part second part")
        self.assertIs(seen["condition_on_previous_text"], False)
        self.assertTrue(seen["vad_filter"])


class MixedRecordingReportTests(unittest.TestCase):
    def test_entries_with_different_recordings_render_without_error(self):
        per_model = {
            "forward small": {"clips": {"long-meeting": {"reference": "a b", "hypothesis": "a b"}}},
            "reversed small": {"clips": {"long-meeting-reversed": {"reference": "c d", "hypothesis": "c"}}},
        }
        report = render_report(per_model, {"long-meeting": "forward", "long-meeting-reversed": "reversed"})
        self.assertIn("forward small: none", report)
        self.assertIn("reversed small: d -> (nothing)", report)


class CoverageTests(unittest.TestCase):
    """A speech span is uncovered when less than half of it falls inside a transcript segment."""

    def test_a_span_with_no_or_little_transcript_is_uncovered(self):
        from evaluation.speech_set import uncovered_spans

        speech = [(0.0, 10.0), (20.0, 30.0), (40.0, 50.0)]
        segments = [(0.0, 3.0), (41.0, 49.0)]
        self.assertEqual(uncovered_spans(speech, segments), [(0.0, 10.0), (20.0, 30.0)])

    def test_splicing_keeps_time_order(self):
        from evaluation.speech_set import splice

        base = [(0.0, 3.0, "first"), (30.0, 40.0, "third")]
        recovered = [(12.0, 18.0, "second")]
        self.assertEqual(splice(base, recovered), "first second third")


class SecondDecodeTests(unittest.TestCase):
    """Per speech unit, the decode with more words wins; a tie keeps the sequential decode; non-speech text goes."""

    def test_the_decode_with_more_words_in_a_speech_unit_wins(self):
        from evaluation.speech_set import choose_per_speech_unit

        speech = [(0.0, 10.0), (20.0, 30.0)]
        sequential = [(0.5, 4.0, "one two"), (20.5, 24.0, "three")]
        batched = [(0.5, 4.0, "one two"), (20.5, 24.0, "three four five")]
        self.assertEqual(choose_per_speech_unit(speech, sequential, batched), "one two three four five")

    def test_a_tie_keeps_sequential_and_text_outside_speech_is_dropped(self):
        from evaluation.speech_set import choose_per_speech_unit

        speech = [(0.0, 10.0)]
        sequential = [(1.0, 3.0, "hello there"), (50.0, 53.0, "thank you for watching")]
        batched = [(1.0, 3.0, "hi there")]
        self.assertEqual(choose_per_speech_unit(speech, sequential, batched), "hello there")


class RealRecordingTests(unittest.TestCase):
    """A transcript file from the Quotient app becomes one reference text: its audio lines, in order."""

    def test_the_audio_lines_join_into_one_reference(self):
        from evaluation.speech_set import reference_text

        document = {"transcript": {"audio": "good morning all\nthe budget   is late\n\nwe need a plan", "video": "slide"}}
        self.assertEqual(reference_text(document), "good morning all the budget is late we need a plan")


class BatchedVadTests(unittest.TestCase):
    def test_product_batched_vad_is_selectable_against_the_library_default(self):
        from evaluation.speech_set import batched_vad

        product = batched_vad(product=True)
        self.assertEqual(product.min_silence_duration_ms, 160)
        self.assertIsNone(batched_vad(product=False))


class FillerScoringTests(unittest.TestCase):
    def test_fillers_are_not_counted_when_ignored_on_both_sides(self):
        from evaluation.speech_set import score_model

        clips = {"c": {"reference": "um the cat uh sat down", "hypothesis": "the cat sat down"}}
        self.assertEqual(score_model(clips, normalise=True)["errors"], 2)
        ignored = score_model(clips, normalise=True, ignore_fillers=True)
        self.assertEqual(ignored["errors"], 0)
        self.assertEqual(ignored["reference_words"], 4)

    def test_a_filler_added_by_the_model_is_not_an_error_when_ignored(self):
        from evaluation.speech_set import score_model

        clips = {"c": {"reference": "the cat sat", "hypothesis": "um the cat, uh sat."}}
        self.assertEqual(score_model(clips, normalise=True, ignore_fillers=True)["errors"], 0)

    def test_content_errors_still_count_when_fillers_are_ignored(self):
        from evaluation.speech_set import score_model

        clips = {"c": {"reference": "um the cat sat", "hypothesis": "uh the dog sat"}}
        self.assertEqual(score_model(clips, normalise=True, ignore_fillers=True)["errors"], 1)

    def test_the_report_has_a_fillers_ignored_column(self):
        from evaluation.speech_set import render_report

        per_model = {"m": {"clips": {"c": {"reference": "um the cat", "hypothesis": "the cat"}}}}
        report = render_report(per_model, {"c": "Clip"})
        self.assertIn("fillers ignored", report)


class ReRenderTests(unittest.TestCase):
    """--from-json must not lose the headings a saved report already had."""

    RAW = {"forward small": {"clips": {"long-meeting": {"reference": "a b", "hypothesis": "a b"}}},
           "reversed small": {"clips": {"long-meeting-reversed": {"reference": "c d", "hypothesis": "c"}}}}

    def _render(self, existing: str | None) -> str:
        with tempfile.TemporaryDirectory() as folder:
            raw, report = Path(folder, "raw.json"), Path(folder, "report.md")
            raw.write_text(json.dumps(self.RAW), encoding="utf-8")
            if existing is not None:
                report.write_text(existing, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(speech_set.main(["--from-json", str(raw), "--report", str(report),
                                                  "--json", str(Path(folder, "unused.json"))]), 0)
            return report.read_text(encoding="utf-8")

    def test_long_recordings_get_their_headings(self) -> None:
        report = self._render(None)
        self.assertIn("### All ten clips in order (`long-meeting`)", report)
        self.assertIn("### All ten clips, reversed order (`long-meeting-reversed`)", report)

    def test_a_heading_already_in_the_report_is_kept(self) -> None:
        report = self._render("### All ten clips in order, one recording (`long-meeting`)\n")
        self.assertIn("### All ten clips in order, one recording (`long-meeting`)", report)


class RealConditioningOffTests(unittest.TestCase):
    def test_real_run_can_decode_with_previous_text_conditioning_off(self):
        import json
        import tempfile
        from argparse import Namespace
        from pathlib import Path
        from unittest import mock

        from evaluation import speech_set

        seen: list[bool] = []

        def fake_segments(instance, audio, *, condition, offset=0.0):
            seen.append(condition)
            return [(0.0, 1.0, "good morning all")]

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("aws", "local"):
                (root / name).mkdir()
                (root / name / "transcript.json").write_text(json.dumps({"transcript": {"audio": "good morning all"}}))
            args = Namespace(source="x.mp4", reference=str(root / "aws" / "transcript.json"), local_reference=None,
                             minutes=1.0, batched_default_vad=False, no_conditioning=True,
                             report=str(root / "r.md"), json=str(root / "r.json"))
            with mock.patch.object(speech_set, "_extract_minutes", return_value=root / "x.wav"), \
                    mock.patch.object(speech_set, "_wav_float32", return_value=[]), \
                    mock.patch.object(speech_set, "_segments", fake_segments), \
                    mock.patch("backend.runtimes._model_factory", return_value=object()), \
                    mock.patch("backend.transcript_checks._speech_spans", return_value=[]):
                self.assertEqual(speech_set._run_real(root, args), 0)
            keys = list(json.loads((root / "r.json").read_text()))
        self.assertEqual(seen, [False, False])
        self.assertIn("small sequential conditioning-off", keys)
        self.assertIn("large-v3-turbo sequential conditioning-off", keys)


class PromptResetTests(unittest.TestCase):
    def test_a_real_run_can_drop_previous_text_after_any_retried_window(self):
        from argparse import Namespace
        from unittest import mock

        seen: list[tuple[bool, object]] = []

        def fake_segments(instance, audio, *, condition, offset=0.0, prompt_reset=None):
            seen.append((condition, prompt_reset))
            return [(0.0, 1.0, "good morning all")]

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("aws", "local"):
                (root / name).mkdir()
                (root / name / "transcript.json").write_text(json.dumps({"transcript": {"audio": "good morning all"}}))
            reference = root / "aws" / "transcript.json"
            args = Namespace(source="x.mp4", reference=str(reference), local_reference=None, minutes=1.0,
                             batched_default_vad=False, no_conditioning=False, prompt_reset=0.0,
                             report=str(root / "r.md"), json=str(root / "r.json"))
            with mock.patch.object(speech_set, "_extract_minutes", return_value=root / "x.wav"), \
                    mock.patch.object(speech_set, "_wav_float32", return_value=[]), \
                    mock.patch.object(speech_set, "_segments", fake_segments), \
                    mock.patch("backend.runtimes._model_factory", return_value=object()), \
                    mock.patch("backend.transcript_checks._speech_spans", return_value=[]):
                self.assertEqual(speech_set._run_real(root, args), 0)
            keys = list(json.loads((root / "r.json").read_text()))
        self.assertEqual(seen, [(True, 0.0), (True, 0.0)])
        self.assertIn("small sequential prompt-reset-0", keys)


class SkipGateTests(unittest.TestCase):
    def test_the_no_speech_skip_can_be_switched_off_for_one_decode(self):
        seen = {}

        class Instance:
            def transcribe(self, audio, **options):
                seen.update(options)
                return [], None

        speech_set._segments(Instance(), [], condition=True, skip_gate=False)
        self.assertIsNone(seen["no_speech_threshold"])
        seen.clear()
        speech_set._segments(Instance(), [], condition=True)
        self.assertNotIn("no_speech_threshold", seen)


class TimestampSettingTests(unittest.TestCase):
    def test_timestamps_can_be_switched_off_for_the_batched_pipeline(self):
        import faster_whisper

        from evaluation.speech_set import _batched_segments

        seen: dict = {}

        class FakePipeline:
            def __init__(self, instance):
                pass

            def transcribe(self, audio, **options):
                seen.update(options)
                return iter([]), None

        original = faster_whisper.BatchedInferencePipeline
        faster_whisper.BatchedInferencePipeline = FakePipeline
        try:
            _batched_segments(object(), [], timestamps=False)
            self.assertTrue(seen["without_timestamps"])
            _batched_segments(object(), [])
            self.assertFalse(seen["without_timestamps"])
        finally:
            faster_whisper.BatchedInferencePipeline = original


class BatchSizeTests(unittest.TestCase):
    def test_the_batch_size_reaches_the_batched_pipeline(self):
        import faster_whisper

        from evaluation.speech_set import _batched_segments

        seen: dict = {}

        class FakePipeline:
            def __init__(self, instance):
                pass

            def transcribe(self, audio, **options):
                seen.update(options)
                return iter([]), None

        original = faster_whisper.BatchedInferencePipeline
        faster_whisper.BatchedInferencePipeline = FakePipeline
        try:
            _batched_segments(object(), [], product_vad=False, batch_size=1)
        finally:
            faster_whisper.BatchedInferencePipeline = original
        self.assertEqual(seen["batch_size"], 1)
        self.assertIsNone(seen["vad_parameters"])


class HostedTests(unittest.TestCase):
    def test_hosted_models_cover_every_hosted_id_with_and_without_a_language_where_honoured(self):
        from backend import cloud_speech

        entries = speech_set.hosted_models()
        self.assertEqual({entry["model"] for entry in entries.values()}, set(cloud_speech.MODELS))
        self.assertTrue(all(entry["runtime"] == cloud_speech.RUNTIME_ID for entry in entries.values()))
        languages = sorted((entry["model"], str(entry["language"])) for entry in entries.values())
        self.assertEqual(languages, [("elevenlabs/scribe_v2", "None"), ("elevenlabs/scribe_v2", "en"),
                                     ("fish/transcribe-2-pro", "None")])
