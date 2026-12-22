"""A local meeting bot: join a Meet, Teams or Zoom link as a guest in a browser, record the meeting audio, and log
who the page shows as speaking, so a diarized transcript can be given real names.

Audio is tapped inside the page (remote WebRTC tracks mixed in an AudioContext and recorded with MediaRecorder), so
no virtual audio device is needed. Nothing leaves this machine. The join and speaker selectors for each platform are
best effort and change when the vendor changes its page; they are verified here only against a mock page (see
backend/tests/test_meeting_bot.py). Recording a meeting needs every participant's consent: the CLI refuses to run
without `--i-have-consent`, names the bot as a recorder, and posts a notice in the meeting chat when it can.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

DEFAULT_BOT_NAME = "AXION Notetaker (recording)"
CONSENT_NOTICE = ("This meeting is being recorded and transcribed by AXION Notetaker. "
                  "If you do not agree, please tell the host or leave the meeting.")

_HOSTS = {
    "meet": ("meet.google.com",),
    "teams": ("teams.microsoft.com", "teams.live.com"),
    "zoom": ("zoom.us",),
}
_MEET_CODE = re.compile(r"^/[a-z]{3}-[a-z]{4}-[a-z]{3}/?$", re.ASCII)
_ZOOM_JOIN = re.compile(r"^/(?:j|wc/join)/([0-9]{8,12})/?$", re.ASCII)
_TEAMS_PATH = re.compile(r"^/(?:l/meetup-join|meet)/", re.ASCII)
MAX_AUDIO_BYTES = 2 * 1024**3
MAX_EVENTS = 200_000
MAX_CHUNK_BYTES = 4 * 1024 * 1024


class MeetingLinkError(ValueError):
    """The link is not a supported meeting link. The message is safe to show."""


def detect_platform(url: str) -> tuple[str, str]:
    """(platform, join url) for a meeting link, or raise MeetingLinkError.

    Only https links on the platforms' own hosts and the default port are accepted, so a pasted link cannot send
    the browser elsewhere. The returned URL is rebuilt from the parsed parts (no fragment, no userinfo). A Zoom
    `/j/ID` link is rewritten to the web client (`/wc/join/ID`), which needs no app install.
    """
    if not isinstance(url, str) or any(ord(ch) < 32 or ord(ch) == 127 for ch in url.strip()):
        raise MeetingLinkError("Use the https meeting link")
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError:
        raise MeetingLinkError("Use the https meeting link") from None
    if parsed.scheme != "https" or parsed.username or parsed.password or port not in (None, 443):
        raise MeetingLinkError("Use the https meeting link")
    for platform, hosts in _HOSTS.items():
        if any(host == name or host.endswith("." + name) for name in hosts):
            break
    else:
        raise MeetingLinkError("Only Google Meet, Microsoft Teams and Zoom links are supported")
    query = f"?{parsed.query}" if parsed.query else ""
    if platform == "meet":
        if host != "meet.google.com" or not _MEET_CODE.match(parsed.path):
            raise MeetingLinkError("That Google Meet link has no meeting code")
        return platform, f"https://{host}{parsed.path.rstrip('/')}{query}"
    if platform == "teams":
        if host not in _HOSTS["teams"] or not _TEAMS_PATH.match(parsed.path):
            raise MeetingLinkError("That Teams link is not a meeting join link")
        return platform, f"https://{host}{parsed.path}{query}"
    match = _ZOOM_JOIN.match(parsed.path)
    if not match:
        raise MeetingLinkError("That Zoom link has no meeting id")
    return platform, f"https://{host}/wc/join/{match.group(1)}{query}"


# ---- Speaker fusion ----------------------------------------------------------------------------------------------

def events_to_intervals(events: list[dict[str, Any]], end: float | None = None) -> list[tuple[float, float, str]]:
    """Turn {t, name, active} events into (start, end, name) intervals. Still-active speakers close at `end`."""
    open_at: dict[str, float] = {}
    out: list[tuple[float, float, str]] = []
    last = 0.0
    clean = []
    for event in events:
        try:
            t = float(event.get("t"))
        except (TypeError, ValueError, AttributeError):
            continue
        if math.isfinite(t) and t >= 0:
            clean.append((t, event.get("active") is True, str(event.get("name") or "").strip()))
    # At the same instant a stop sorts before a start, so a quick hand-over is not read as one long turn.
    for t, active, name in sorted(clean, key=lambda e: (e[0], e[1])):
        last = max(last, t)
        if not name:
            continue
        if active:
            open_at.setdefault(name, t)
        elif name in open_at:
            start = open_at.pop(name)
            if t > start:
                out.append((start, t, name))
    close = end if end is not None else last
    for name, start in open_at.items():
        if close > start:
            out.append((start, close, name))
    return sorted(out)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def name_voices(turns: list[tuple[float, float, str]], intervals: list[tuple[float, float, str]],
                min_seconds: float = 3.0, min_share: float = 0.6) -> dict[str, str]:
    """Map each diarized voice to the participant the page showed speaking while that voice talked.

    A voice is named only when one participant holds at least `min_share` of its overlapped time and at least
    `min_seconds` of it. Anything weaker stays unnamed, so a wrong name is never guessed.
    """
    per_voice: dict[str, dict[str, float]] = {}
    for t0, t1, voice in turns:
        for s0, s1, name in intervals:
            seconds = _overlap(t0, t1, s0, s1)
            if seconds > 0:
                per_voice.setdefault(voice, {})[name] = per_voice.get(voice, {}).get(name, 0.0) + seconds
    named: dict[str, str] = {}
    for voice, totals in per_voice.items():
        name, best = max(totals.items(), key=lambda item: item[1])
        if best >= min_seconds and best >= min_share * sum(totals.values()):
            named[voice] = name
    return named


def apply_names(segments: list[dict[str, Any]], intervals: list[tuple[float, float, str]],
                min_share: float = 0.6, min_seconds: float = 3.0) -> int:
    """Rename "Speaker N" labels using the speaking log. Returns the number of labels renamed."""
    mapping = suggest_names(segments, intervals, min_share, min_seconds)
    for segment in segments:
        if segment.get("speaker") in mapping:
            segment["speaker"] = mapping[segment["speaker"]]
    return len(mapping)


def suggest_names(segments: list[dict[str, Any]], intervals: list[tuple[float, float, str]],
                  min_share: float = 0.6, min_seconds: float = 3.0) -> dict[str, str]:
    """The names the speaking log supports for each label, without changing the segments.

    A label is renamed only when one participant holds at least `min_share` of the time the log overlaps its
    segments, and at least `min_seconds` of it. Ties, weak evidence, two labels that resolve to the same person,
    and a name that is itself an existing label are all left unnamed rather than guessed.
    """
    totals: dict[str, dict[str, float]] = {}
    for segment in segments:
        label = segment.get("speaker")
        if not label:
            continue
        try:
            s0, s1 = float(segment["start"]), float(segment["end"])
        except (KeyError, TypeError, ValueError):
            continue
        for i0, i1, name in intervals:
            seconds = _overlap(s0, s1, i0, i1)
            if seconds > 0:
                totals.setdefault(label, {})[name] = totals.get(label, {}).get(name, 0.0) + seconds
    labels = {segment.get("speaker") for segment in segments if segment.get("speaker")}
    proposed: dict[str, str] = {}
    for label, by_name in totals.items():
        ranked = sorted(by_name.items(), key=lambda item: -item[1])
        name, best = ranked[0]
        if len(ranked) > 1 and ranked[1][1] == best:
            continue
        if best >= min_seconds and best >= min_share * sum(by_name.values()) and name not in labels:
            proposed[label] = name
    taken = [name for name in proposed.values()]
    return {label: name for label, name in proposed.items() if taken.count(name) == 1}


# ---- In-page scripts ----------------------------------------------------------------------------------------------

# Runs before any page script. Mixes every remote audio track into one stream and records it in 1 s chunks.
RECORDER_JS = r"""
(() => {
  if (window.__sttRecorder) return;
  const ctx = new (window.AudioContext || window.webkitAudioContext)();
  const dest = ctx.createMediaStreamDestination();
  const seen = new Set();
  const tap = (track) => {
    if (track.kind !== 'audio' || seen.has(track.id)) return;
    seen.add(track.id);
    ctx.createMediaStreamSource(new MediaStream([track])).connect(dest);
  };
  const Native = window.RTCPeerConnection;
  if (Native) {
    const Patched = function (...args) {
      const pc = new Native(...args);
      pc.addEventListener('track', (e) => tap(e.track));
      return pc;
    };
    Patched.prototype = Native.prototype;
    window.RTCPeerConnection = Patched;
  }
  window.__sttTap = tap;  // lets a mock page, or a test, feed a track in directly
  const rec = new MediaRecorder(dest.stream, { mimeType: 'audio/webm;codecs=opus' });
  rec.ondataavailable = async (e) => {
    if (!e.data.size) return;
    const buf = new Uint8Array(await e.data.arrayBuffer());
    let bin = ''; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
    window.__sttChunk(btoa(bin));
  };
  window.__sttRecorder = rec;
  window.__sttStart = () => { ctx.resume(); if (rec.state === 'inactive') rec.start(1000); };
  window.__sttStop = () => { if (rec.state !== 'inactive') rec.stop(); };
})();
"""

# Active-speaker observers. Selectors are best effort per platform; `mock` is what the test page uses.
OBSERVER_JS = r"""
(platform) => {
  const SEL = {
    mock:  { tile: '[data-participant]', name: '[data-name]', active: (t) => t.dataset.speaking === 'true' },
    meet:  { tile: '[data-participant-id]', name: '[data-self-name], .notranslate',
             active: (t) => !!t.querySelector('[data-is-speaking="true"], .IisKdb.kBkDmb, .gjg47c') },
    teams: { tile: '[data-tid="roster-participant"], [data-cid="calling-participant-tile"]', name: '[data-tid="display-name"], .ui-text',
             active: (t) => t.getAttribute('data-is-speaking') === 'true' || !!t.querySelector('[data-tid="voice-level-stream-outline"].vdi-frame-occlusion') },
    zoom:  { tile: '.speaker-active-container__video-frame, .gallery-video-container__video-frame', name: '.video-avatar__avatar-footer',
             active: (t) => t.classList.contains('speaker-active-container__video-frame') },
  }[platform];
  if (!SEL) return;
  const t0 = performance.now();
  const state = new Map();
  setInterval(() => {
    const now = (performance.now() - t0) / 1000;
    const live = new Set();
    document.querySelectorAll(SEL.tile).forEach((tile) => {
      const el = tile.querySelector(SEL.name);
      const name = (el ? el.textContent : '').trim();
      if (!name) return;
      live.add(name);
      const active = SEL.active(tile);
      if (state.get(name) !== active) { state.set(name, active); window.__sttSpeaker(JSON.stringify({ t: now, name, active })); }
    });
    for (const [name, active] of state) if (!live.has(name) && active) { state.set(name, false); window.__sttSpeaker(JSON.stringify({ t: now, name, active: false })); }
  }, 250);
}
"""

_JOIN_CLICKS = {
    "meet": [r"Ask to join", r"Join now"],
    "teams": [r"Continue on this browser", r"Join now"],
    "zoom": [r"Join", r"Join Audio by Computer"],
}
_NAME_FIELDS = {
    "meet": ["input[aria-label='Your name']", "input[placeholder='Your name']"],
    "teams": ["input[data-tid='prejoin-display-name-input']", "input[placeholder*='name' i]"],
    "zoom": ["#input-for-name", "input[name='name']"],
}


def _clean_name(value: Any) -> str:
    text = "".join(ch for ch in str(value) if ch.isprintable())
    return " ".join(text.split())[:100]


def _is_private_host(host: str) -> bool:
    """Loopback, link-local and private addresses and local names: never needed by a meeting, and the bot browser
    could otherwise be steered at this machine's own services (including the STT Studio API)."""
    host = host.strip("[]").lower()
    if host in ("localhost",) or host.endswith((".local", ".localhost", ".internal")):
        return True
    try:
        # Browsers also read 127.1, 2130706433 and 0x7f000001 as addresses, and so does inet_aton.
        address = ipaddress.ip_address(socket.inet_aton(host) if re.fullmatch(r"[0-9a-fx.]*[0-9][0-9a-fx.]*", host) else host)
    except (ValueError, OSError):
        return False
    return address.is_private or address.is_loopback or address.is_link_local or address.is_reserved


_LOCAL_NETWORKS = [ipaddress.ip_network(net) for net in (
    "0.0.0.0/8", "10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "::/127", "fc00::/7", "fe80::/10")]


async def _leads_home(host: str, known: dict[str, bool]) -> bool:
    """Whether a request to this host would reach this machine or its network, also through a public name that points
    there. Answers are kept in `known`. A name that cannot be looked up is left for the browser to fail on."""
    if host not in known:
        known[host] = _is_private_host(host)
        if not known[host]:
            try:
                found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
            except (OSError, UnicodeError):
                return False
            addresses = [ipaddress.ip_address(entry[4][0].split("%")[0]) for entry in found]
            addresses = [getattr(address, "ipv4_mapped", None) or address for address in addresses]
            known[host] = any(address in network for address in addresses for network in _LOCAL_NETWORKS)
    return known[host]


async def _best_effort_join(page, platform: str, bot_name: str) -> None:
    """Fill the guest name, mute mic and camera, and click the join buttons that appear. Never raises."""
    for selector in _NAME_FIELDS.get(platform, []):
        try:
            await page.fill(selector, bot_name, timeout=4000)
            break
        except Exception:
            continue
    for label in ("Turn off microphone", "Turn off camera", "Mute", "Stop Video"):
        try:
            await page.get_by_role("button", name=re.compile(label, re.I)).first.click(timeout=1000)
        except Exception:
            pass
    for pattern in _JOIN_CLICKS.get(platform, []):
        try:
            await page.get_by_role("button", name=re.compile(pattern, re.I)).first.click(timeout=4000)
        except Exception:
            continue


async def _post_notice(page, notice: str) -> bool:
    """Try to post the consent notice in the meeting chat. Returns whether a chat box accepted it."""
    try:
        box = page.locator("textarea, [contenteditable='true'][role='textbox']").first
        await box.fill(notice, timeout=3000)
        await page.keyboard.press("Enter")
        return True
    except Exception:
        return False


def _finalize_wav(webm: Path) -> Path | None:
    """16 kHz mono WAV next to the recording. Chrome's MediaRecorder writes WebM without a duration, which the
    transcription pipeline's length checks need, and 16 kHz mono is what the speech models read anyway."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    wav = webm.with_suffix(".wav")
    done = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(webm), "-ac", "1", "-ar", "16000",
                           "-c:a", "pcm_s16le", str(wav)], capture_output=True, timeout=1800)
    return wav if done.returncode == 0 and wav.exists() and wav.stat().st_size > 44 else None


async def record_meeting(url: str, out_dir: Path, *, consent: bool, bot_name: str = DEFAULT_BOT_NAME,
                         max_seconds: float = 3600, platform: str | None = None, stop: Callable[[], bool] | None = None,
                         headless: bool = True, executable_path: str | None = None,
                         post_notice: bool = True, ending: Callable[[Any], Any] | None = None) -> dict[str, Any]:
    """Join `url`, record until the meeting ends, `max_seconds` passes or `stop()` is true.

    `consent` must be True: the caller confirms every participant has been told and agrees. The bot name must say
    it is recording. Writes `meeting.webm` and `speakers.json` ({"events": [...], "platform": ..., "started_at": ...})
    to `out_dir`, even when the join fails part way. `platform` "mock" skips link checks (tests).
    Page-supplied data is untrusted: audio is capped, events are validated and capped, and only the main frame's
    calls are accepted.
    """
    from urllib.parse import urlparse as _parse

    if consent is not True:
        raise PermissionError("Recording needs the consent of every participant (consent=True)")
    if "record" not in bot_name.lower():
        raise MeetingLinkError("The bot name must say that it is recording")
    if platform != "mock":  # the link decides, whatever the caller names
        platform, url = detect_platform(url)
    from playwright.async_api import async_playwright  # optional dependency: after the checks that need none

    out_dir.mkdir(parents=True, exist_ok=True)
    audio_path, log_path = out_dir / "meeting.webm", out_dir / "speakers.json"
    events: list[dict[str, Any]] = []
    written = {"bytes": 0}
    started_wall = time.time()
    noticed = False
    cut_short = None
    try:
        with audio_path.open("wb") as audio:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(
                    headless=headless,
                    executable_path=executable_path or os.environ.get("STT_STUDIO_BOT_CHROMIUM") or None,
                    args=["--use-fake-ui-for-media-stream", "--autoplay-policy=no-user-gesture-required"])
                context = await browser.new_context(permissions=["microphone", "camera"])
                page = await context.new_page()

                known_hosts: dict[str, bool] = {}

                async def guard(route):
                    host = _parse(route.request.url).hostname or ""
                    if platform != "mock" and await _leads_home(host, known_hosts):
                        await route.abort()
                    else:
                        await route.continue_()

                await context.route("**/*", guard)

                def on_chunk(source, b64):
                    if source.get("frame") is not page.main_frame or not isinstance(b64, str) or len(b64) > MAX_CHUNK_BYTES * 4 // 3 + 4:
                        return
                    try:
                        data = base64.b64decode(b64, validate=True)
                    except (binascii.Error, ValueError):
                        return
                    if written["bytes"] + len(data) <= MAX_AUDIO_BYTES:
                        audio.write(data)
                        written["bytes"] += len(data)

                def on_speaker(source, raw):
                    if source.get("frame") is not page.main_frame or len(events) >= MAX_EVENTS or not isinstance(raw, str) or len(raw) > 1000:
                        return
                    try:
                        data = json.loads(raw)
                        t, name = float(data["t"]), _clean_name(data["name"])
                    except (ValueError, KeyError, TypeError):
                        return
                    if name and math.isfinite(t) and t >= 0:
                        events.append({"t": t, "name": name, "active": data.get("active") is True})

                await page.expose_binding("__sttChunk", on_chunk)
                await page.expose_binding("__sttSpeaker", on_speaker)
                await page.add_init_script(RECORDER_JS)
                await page.goto(url, wait_until="domcontentloaded")
                if platform != "mock":
                    await _best_effort_join(page, platform, bot_name)
                await page.evaluate(f"({OBSERVER_JS})({json.dumps(platform)})")
                await page.evaluate("window.__sttStart()")
                noticed = bool(post_notice and platform != "mock" and await _post_notice(page, CONSENT_NOTICE))
                deadline = time.monotonic() + max_seconds
                while time.monotonic() < deadline and not (stop and stop()):
                    if ending is not None and await ending(page):
                        break
                    await asyncio.sleep(0.5)
                await page.evaluate("window.__sttStop()")
                await asyncio.sleep(1.0)  # let the last chunk arrive
                await browser.close()
    except Exception as exc:
        if not written["bytes"]:
            raise
        # The browser or the page went away. What was recorded until then is still worth finishing.
        cut_short = (str(exc).splitlines() or [""])[0][:200] or exc.__class__.__name__
    finally:
        log_path.write_text(json.dumps({"platform": platform, "started_at": started_wall, "events": events}),
                            encoding="utf-8")
    size = audio_path.stat().st_size
    wav_path = _finalize_wav(audio_path) if size else None
    report = {"audio": str(audio_path), "wav": str(wav_path) if wav_path else None, "speakers": str(log_path),
              "events": len(events), "notice_posted": noticed, "bytes": size}
    if not size:
        report["warning"] = "No audio was captured: nobody spoke, or the page did not expose remote audio."
    elif wav_path is None:
        report["warning"] = "ffmpeg is missing or failed, so only meeting.webm was written (it has no duration; convert it first)."
    if cut_short:
        report["warning"] = " ".join(filter(None, [
            f"The recording ended early ({cut_short}). It holds what was captured until then.", report.get("warning")]))
    return report
