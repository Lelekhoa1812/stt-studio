"""The speed and memory report reads the operating system's peak figure and states speed against real time."""
import unittest

from evaluation.speed_memory import too_busy, peak_memory_bytes, render


class SpeedMemoryTests(unittest.TestCase):
    def test_peak_memory_footprint_is_preferred_because_it_includes_gpu_memory(self):
        report = "  123456  maximum resident set size\n  999999999  peak memory footprint\n"
        self.assertEqual(peak_memory_bytes(report), 999999999)

    def test_resident_size_is_used_when_there_is_no_footprint(self):
        self.assertEqual(peak_memory_bytes("  123456  maximum resident set size\n"), 123456)

    def test_no_figure_is_an_error_not_a_zero(self):
        with self.assertRaises(ValueError):
            peak_memory_bytes("real 1.0\n")

    def test_the_report_states_how_many_times_faster_than_real_time(self):
        report = render(160.0, {"small": {"load": 2.0, "first": 30.0, "warm": 20.0, "peak": 1_500_000_000}}, "M9")
        self.assertIn("| small | 2.0 s | 20.0 s | 8.0x | 1.5 GB |", report)
        self.assertIn("M9", report)

    def test_timings_are_refused_on_a_busy_machine(self):
        self.assertTrue(too_busy(32.0, 15))
        self.assertFalse(too_busy(3.0, 15))


if __name__ == "__main__":
    unittest.main()
