import asyncio
import importlib.util
import os
import shutil
import json
import subprocess
import sys
import types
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

needs_playwright = pytest.mark.skipif(importlib.util.find_spec("playwright") is None, reason="playwright is not installed (backend/requirements-bot.txt)")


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


@needs_playwright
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
    for host in ("localhost", "127.0.0.1", "192.168.1.5", "10.0.0.2", "169.254.169.254", "[::1]", "printer.local",
                 "127.1", "2130706433", "0x7f000001", "0177.0.0.1"):
        assert bot._is_private_host(host)
    assert not bot._is_private_host("meet.google.com") and not bot._is_private_host("142.250.1.1")


def test_a_public_name_that_points_at_this_machine_is_blocked(monkeypatch):
    points_to = {"rebind.example": "127.0.0.1", "nas.example": "192.168.1.9", "mapped.example": "::ffff:10.0.0.1",
                 "meet.google.com": "142.250.1.1", "nat64.example": "64:ff9b::8efa:101"}

    async def blocked(host, known):
        async def lookup(name, *_args, **_kwargs):
            if name not in points_to:
                raise OSError("unknown name")
            return [(0, 0, 0, "", (points_to[name], 0))]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", lookup, raising=False)
        return await bot._leads_home(host, known)

    results = {host: asyncio.run(blocked(host, {})) for host in (*points_to, "missing.example", "127.0.0.1")}
    assert results == {"rebind.example": True, "nas.example": True, "mapped.example": True, "meet.google.com": False,
                       "nat64.example": False, "missing.example": False, "127.0.0.1": True}


def test_only_a_real_true_marks_a_speaker_active():
    events = [{"t": 1, "name": "Ann", "active": True}, {"t": 2, "name": "Ann", "active": "false"}]
    assert bot.events_to_intervals(events, end=6) == [(1.0, 2.0, "Ann")]


class _GonePage:
    """A page whose browser disappears once `chunks` pieces of audio have arrived."""
    main_frame = object()

    def __init__(self, chunks):
        self.chunks, self.bound = chunks, {}

    async def expose_binding(self, name, call):
        self.bound[name] = call

    async def evaluate(self, script):
        if "__sttStop" in script:
            for _ in range(self.chunks):
                self.bound["__sttChunk"]({"frame": self.main_frame}, "QUJD")
            raise RuntimeError("Target page, context or browser has been closed")

    async def add_init_script(self, _script):
        pass

    async def goto(self, _url, **_options):
        pass


def _record_with(monkeypatch, tmp_path, page, **options):
    class Anything:
        def __getattr__(self, name):
            async def call(*_args, **_kwargs):
                return page if name == "new_page" else self
            return self if name == "chromium" else call

    class Playwright:
        async def __aenter__(self):
            return Anything()

        async def __aexit__(self, *_exc):
            return False

    fake = types.ModuleType("playwright.async_api")
    fake.async_playwright = Playwright
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake)
    monkeypatch.setattr(bot, "_finalize_wav", lambda webm: webm.with_suffix(".wav"))
    return asyncio.run(bot.record_meeting("file:///x", tmp_path, consent=True, max_seconds=0, **{"platform": "mock", **options}))


def test_a_browser_that_closes_early_keeps_what_was_recorded(monkeypatch, tmp_path):
    report = _record_with(monkeypatch, tmp_path, _GonePage(2))
    assert report["bytes"] == 6 and report["wav"] and "ended early (Target page" in report["warning"]
    with pytest.raises(RuntimeError, match="closed"):  # nothing was recorded, so there is nothing to finish
        _record_with(monkeypatch, tmp_path, _GonePage(0))


def test_naming_a_platform_does_not_skip_the_link_check(monkeypatch, tmp_path):
    with pytest.raises(bot.MeetingLinkError):
        _record_with(monkeypatch, tmp_path, _GonePage(1), platform="meet")


LOOPBACK = Path(__file__).parent / "fixtures" / "loopback_meeting.html"


@needs_playwright
def test_records_real_webrtc_remote_audio_through_the_patched_peer_connection(tmp_path):
    """No helper is called by the page: only the bot's RTCPeerConnection hook can have captured the tone."""
    async def run():
        return await bot.record_meeting(LOOPBACK.as_uri(), tmp_path, platform="mock", max_seconds=6, consent=True)
    try:
        report = asyncio.run(run())
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):
            pytest.skip("Playwright Chromium is not installed")
        raise
    assert report["bytes"] > 1000
    probe = subprocess.run(["ffmpeg", "-nostdin", "-i", report["audio"], "-af", "volumedetect", "-f", "null", "-"],
                           capture_output=True, text=True)
    mean = [float(line.split("mean_volume:")[1].split("dB")[0]) for line in probe.stderr.splitlines() if "mean_volume" in line]
    assert mean and mean[0] > -50, f"recording is silent: {mean}"


@needs_playwright
def test_recording_is_finalised_to_a_wav_with_a_duration_and_a_silent_meeting_warns(tmp_path):
    async def run(page, folder):
        return await bot.record_meeting(page.as_uri(), folder, platform="mock", max_seconds=6, consent=True)
    try:
        report = asyncio.run(run(LOOPBACK, tmp_path / "tone"))
        silent_page = tmp_path / "silent.html"
        silent_page.write_text("<!doctype html><title>silent</title>")
        silent = asyncio.run(run(silent_page, tmp_path / "silent"))
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):
            pytest.skip("Playwright Chromium is not installed")
        raise
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", report["wav"]],
                           capture_output=True, text=True)
    assert float(probe.stdout) > 2.0 and "warning" not in report
    assert silent["bytes"] == 0 and silent["wav"] is None and "No audio was captured" in silent["warning"]


@pytest.mark.skipif(os.environ.get("STT_STUDIO_REAL_WHISPER") != "1" or shutil.which("say") is None
                    or shutil.which("ffmpeg") is None, reason="opt-in: STT_STUDIO_REAL_WHISPER=1, macOS say, ffmpeg and the cached small model")
@needs_playwright
def test_eval_speech_over_webrtc_is_recorded_and_transcribed(tmp_path):
    """Speech played through two real peer connections -> the bot's wav -> faster-whisper small: every word must come back."""
    import base64
    import re
    import numpy as np
    from faster_whisper import WhisperModel
    from backend import app as app_module

    phrase = "Good morning everyone. Let us review the budget and send the draft to Daniel before Thursday afternoon."
    aiff, wav = tmp_path / "s.aiff", tmp_path / "s.wav"
    subprocess.run(["say", "-v", "Samantha", "-o", str(aiff), phrase], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(wav)], check=True)
    page = tmp_path / "speech.html"
    page.write_text(LOOPBACK.read_text().split("<script>")[0] + """<script>(async () => {
      const bytes = Uint8Array.from(atob("%s"), c => c.charCodeAt(0));
      const ctx = new AudioContext(); const buf = await ctx.decodeAudioData(bytes.buffer);
      const src = ctx.createBufferSource(); src.buffer = buf; src.loop = true;
      const dest = ctx.createMediaStreamDestination(); src.connect(dest);
      const a = new RTCPeerConnection(), b = new RTCPeerConnection();
      a.onicecandidate = e => e.candidate && b.addIceCandidate(e.candidate);
      b.onicecandidate = e => e.candidate && a.addIceCandidate(e.candidate);
      b.ontrack = e => { const el = new Audio(); el.srcObject = e.streams[0]; el.play().catch(() => {}); };
      dest.stream.getTracks().forEach(t => a.addTrack(t, dest.stream));
      await a.setLocalDescription(await a.createOffer()); await b.setRemoteDescription(a.localDescription);
      await b.setLocalDescription(await b.createAnswer()); await a.setRemoteDescription(b.localDescription);
      await ctx.resume(); src.start();
    })();</script>""" % base64.b64encode(wav.read_bytes()).decode())
    report = asyncio.run(bot.record_meeting(page.as_uri(), tmp_path / "out", platform="mock", max_seconds=16, consent=True))
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", report["wav"], "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True).stdout
    model = WhisperModel("small", device="cpu", compute_type="int8", download_root=str(app_module.MODEL_CACHE))
    segments, _ = model.transcribe(np.frombuffer(raw, dtype=np.float32), language="en", beam_size=5, vad_filter=True)
    got = re.sub(r"[^a-z ]", "", " ".join(s.text for s in segments).lower()).split()
    want = re.sub(r"[^a-z ]", "", phrase.lower()).split()
    assert sum(word in got for word in want) == len(want), got


def _command(*args):
    import subprocess
    import sys
    from pathlib import Path
    script = Path(__file__).resolve().parents[2] / "scripts" / "meeting_bot.py"
    return subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True, timeout=60)


def test_the_command_explains_bad_input_without_a_traceback(tmp_path):
    import json
    good, log = tmp_path / "t.json", tmp_path / "speakers.json"
    good.write_text(json.dumps([{"start": 0, "end": 5, "speaker": "Speaker 1", "text": "hi"}]))
    log.write_text(json.dumps({"events": [{"t": 0, "name": "Priya", "active": True}]}))
    named = _command("name", good, log)
    assert named.returncode == 0 and json.loads(named.stdout)[0]["speaker"] == "Priya"
    for content in ("not json", "[]", '{"speakers": []}', '{"events": {}}'):
        bad = tmp_path / "bad.json"
        bad.write_text(content)
        result = _command("name", good, bad)
        assert result.returncode == 1 and "bad.json" in result.stderr and "Traceback" not in result.stderr
    for content in ("{}", '[{"start": 0}]', "[1]"):
        bad.write_text(content)
        result = _command("name", bad, log)
        assert result.returncode == 1 and "bad.json" in result.stderr and "Traceback" not in result.stderr
    missing = _command("name", tmp_path / "none.json", log)
    assert missing.returncode == 1 and "cannot read" in missing.stderr and "Traceback" not in missing.stderr
    unnamed = _command("join", "https://meet.google.com/abc-defg-hij", "--i-have-consent", "--name", "Guest", "--out", tmp_path / "m")
    assert unnamed.returncode == 2 and "recording" in unnamed.stderr and "Traceback" not in unnamed.stderr
