import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from backend import meeting_bot as bot

MOCK = Path(__file__).parent / "fixtures" / "mock_meeting.html"


@pytest.mark.parametrize("url,platform,joined", [
    ("https://meet.google.com/abc-defg-hij", "meet", "https://meet.google.com/abc-defg-hij"),
    ("https://teams.microsoft.com/l/meetup-join/xyz", "teams", "https://teams.microsoft.com/l/meetup-join/xyz"),
    ("https://us02web.zoom.us/j/12345678901?pwd=abc", "zoom", "https://us02web.zoom.us/wc/join/12345678901?pwd=abc"),
])
def test_detect_platform(url, platform, joined):
    assert bot.detect_platform(url) == (platform, joined)


@pytest.mark.parametrize("url", [
    "http://meet.google.com/abc-defg-hij", "https://meet.google.com.evil.test/abc-defg-hij",
    "https://evil.test/?u=meet.google.com", "https://meet.google.com/landing", "https://zoom.us/signin",
    "https://user:pw@meet.google.com/abc-defg-hij", "file:///etc/passwd", "javascript:alert(1)", "",
    "https://notzoom.us/j/12345678901",
])
def test_rejects_unsafe_or_unsupported_links(url):
    with pytest.raises(bot.MeetingLinkError):
        bot.detect_platform(url)


def test_name_voices_needs_clear_majority():
    intervals = bot.events_to_intervals([
        {"t": 0, "name": "Priya", "active": True}, {"t": 10, "name": "Priya", "active": False},
        {"t": 10, "name": "Sam", "active": True}, {"t": 14, "name": "Sam", "active": False}], end=20)
    turns = [(0.5, 9.5, "a"), (10.2, 13.8, "b"), (1.0, 2.0, "c")]
    assert bot.name_voices(turns, intervals) == {"a": "Priya", "b": "Sam"}  # "c" has under 3 s of evidence


def test_name_voices_leaves_split_voice_unnamed():
    intervals = [(0.0, 5.0, "Priya"), (5.0, 10.0, "Sam")]
    assert bot.name_voices([(0.0, 10.0, "a")], intervals) == {}


def test_open_speaker_closes_at_end_and_apply_names():
    intervals = bot.events_to_intervals([{"t": 2, "name": "Sam", "active": True}], end=8)
    assert intervals == [(2.0, 8.0, "Sam")]
    segs = [{"start": 2.0, "end": 6.0, "speaker": "Speaker 1", "text": "x"},
            {"start": 0.0, "end": 1.0, "speaker": "Speaker 2", "text": "y"}]
    assert bot.apply_names(segs, intervals) == 1
    assert segs[0]["speaker"] == "Sam" and segs[1]["speaker"] == "Speaker 2"


def test_record_mock_meeting(tmp_path):
    async def run():
        return await bot.record_meeting(MOCK.as_uri(), tmp_path, platform="mock", max_seconds=5, consent=True)
    try:
        report = asyncio.run(run())
    except Exception as exc:  # no usable Chromium on this machine
        if "Executable doesn't exist" in str(exc) or "playwright" in str(exc).lower() and "install" in str(exc).lower():
            pytest.skip("Playwright Chromium is not installed")
        raise
    log = json.loads((tmp_path / "speakers.json").read_text())
    names = [(e["name"], e["active"]) for e in log["events"]]
    assert ("Priya", True) in names and ("Priya", False) in names and ("Sam", True) in names
    assert report["bytes"] > 1000
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0",
                            report["audio"]], capture_output=True, text=True)
    assert "opus" in probe.stdout


@pytest.mark.parametrize("url", [
    "https://meet.google.com:8443/abc-defg-hij", "https://meet.google.com:abc/abc-defg-hij",
    "https://evil.teams.microsoft.com/l/meetup-join/x", "https://teams.microsoft.com/other",
    "https://zoom.us/j/\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "https://meet.google.com/abc-defg-hij\n#x",
])
def test_stricter_link_rules(url):
    with pytest.raises(bot.MeetingLinkError):
        bot.detect_platform(url)


def test_returned_url_is_rebuilt_without_fragment():
    assert bot.detect_platform("https://MEET.google.com/abc-defg-hij/#frag")[1] == "https://meet.google.com/abc-defg-hij"


def test_apply_names_never_guesses():
    seg = lambda label, a, b: {"start": a, "end": b, "speaker": label, "text": "x"}
    tie = [seg("Speaker 1", 0, 10)]
    assert bot.apply_names(tie, [(0, 10, "Ann"), (0, 10, "Bob")]) == 0 and tie[0]["speaker"] == "Speaker 1"
    two = [seg("Speaker 1", 0, 10), seg("Speaker 2", 10, 20)]
    assert bot.apply_names(two, [(0, 20, "Ann")]) == 0  # two labels, one person: not merged
    swap = [seg("Speaker 1", 0, 10), seg("Speaker 2", 10, 20)]
    assert bot.apply_names(swap, [(0, 10, "Speaker 2"), (10, 20, "Speaker 1")]) == 0
    weak = [seg("Speaker 1", 0, 2)]
    assert bot.apply_names(weak, [(0, 2, "Ann")]) == 0


def test_events_with_bad_times_are_skipped_and_handover_is_two_turns():
    events = [{"t": "abc", "name": "A", "active": True}, {"t": None, "name": "A", "active": True},
              {"t": float("nan"), "name": "A", "active": True}, {"t": 1, "name": "A", "active": True},
              {"t": 2, "name": "A", "active": True}, {"t": 2, "name": "A", "active": False},
              {"t": 3, "name": "A", "active": False}]
    assert bot.events_to_intervals(events) == [(1.0, 2.0, "A"), (2.0, 3.0, "A")]


def test_recording_requires_consent_and_a_recorder_name(tmp_path):
    with pytest.raises(PermissionError):
        asyncio.run(bot.record_meeting("https://meet.google.com/abc-defg-hij", tmp_path, consent=False))
    with pytest.raises(bot.MeetingLinkError):
        asyncio.run(bot.record_meeting("https://meet.google.com/abc-defg-hij", tmp_path, consent=True, bot_name="Sam"))


def test_private_hosts_are_blocked():
    for host in ("localhost", "127.0.0.1", "192.168.1.5", "10.0.0.2", "169.254.169.254", "[::1]", "printer.local"):
        assert bot._is_private_host(host)
    assert not bot._is_private_host("meet.google.com") and not bot._is_private_host("142.250.1.1")
