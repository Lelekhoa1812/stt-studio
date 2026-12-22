#!/usr/bin/env python3
"""Join a Google Meet, Microsoft Teams or Zoom link, record it locally, and name the speakers.

  python3 scripts/meeting_bot.py join https://meet.google.com/abc-defg-hij --i-have-consent --out meeting-1
  python3 scripts/stt_cli.py transcribe meeting-1/meeting.wav --diarize --format json --output meeting-1/t.json
  python3 scripts/meeting_bot.py name meeting-1/t.json meeting-1/speakers.json --output meeting-1/named.json

Needs `pip install playwright` and a Chromium (`playwright install chromium`, or STT_STUDIO_BOT_CHROMIUM=path).
Recording needs every participant's consent: the bot is named as a recorder and posts a notice in the chat, and this
command refuses to run without --i-have-consent. The browser runs on this machine; nothing is uploaded.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import meeting_bot as bot  # noqa: E402


def cmd_join(args: argparse.Namespace) -> int:
    if not args.i_have_consent:
        print("Refusing to record: confirm that all participants have been told and agree with --i-have-consent.",
              file=sys.stderr)
        return 2
    try:
        bot.detect_platform(args.url)
    except bot.MeetingLinkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    stopped = {"flag": False}
    # A stop signal or a closed terminal ends the recording like Ctrl-C, so what was recorded is still finished.
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name) and (name == "SIGINT" or signal.getsignal(getattr(signal, name)) == signal.SIG_DFL):
            signal.signal(getattr(signal, name), lambda *_: stopped.update(flag=True))
    try:
        report = asyncio.run(bot.record_meeting(args.url, Path(args.out), consent=True, bot_name=args.name,
                                                max_seconds=args.max_minutes * 60, stop=lambda: stopped["flag"],
                                                headless=not args.show_browser))
    except bot.MeetingLinkError as exc:  # a bot name that does not say it is recording
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ModuleNotFoundError as exc:
        if exc.name != "playwright":
            raise
        print("error: Playwright is not installed. Run: pip install playwright && playwright install chromium", file=sys.stderr)
        return 1
    except Exception as exc:
        if not type(exc).__module__.startswith("playwright"):
            raise
        print(f"error: the browser could not record the meeting: {(str(exc).splitlines() or [''])[0]}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


def _is_transcript(data) -> bool:
    return isinstance(data, list) and all(
        isinstance(row, dict) and all(type(row.get(key)) in (int, float) for key in ("start", "end")) for row in data)


def _is_speaker_log(data) -> bool:
    return isinstance(data, dict) and isinstance(data.get("events"), list)


def _read_json(path: str, valid, expected: str):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise SystemExit(f"error: cannot read {path}: {exc.strerror or exc}") from None
    except ValueError:
        raise SystemExit(f"error: {path} is not JSON") from None
    if not valid(data):
        raise SystemExit(f"error: {path} is not {expected}")
    return data


def cmd_name(args: argparse.Namespace) -> int:
    rows = _read_json(args.transcript, _is_transcript, "a transcript exported as JSON (a list of segments with start and end)")
    log = _read_json(args.speakers, _is_speaker_log, 'a speakers.json from "join" (an object with an "events" list)')
    intervals = bot.events_to_intervals(log["events"], end=max((float(r["end"]) for r in rows), default=0))
    count = bot.apply_names(rows, intervals)
    text = json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    print(f"named {count} speaker label(s)", file=sys.stderr)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    join = sub.add_parser("join", help="join a meeting link and record it")
    join.add_argument("url")
    join.add_argument("--out", required=True, help="folder for meeting.webm and speakers.json")
    join.add_argument("--name", default=bot.DEFAULT_BOT_NAME)
    join.add_argument("--max-minutes", type=float, default=90)
    join.add_argument("--show-browser", action="store_true")
    join.add_argument("--i-have-consent", action="store_true")
    join.set_defaults(func=cmd_join)
    name = sub.add_parser("name", help="rename Speaker N labels in a JSON transcript from speakers.json")
    name.add_argument("transcript")
    name.add_argument("speakers")
    name.add_argument("--output")
    name.set_defaults(func=cmd_name)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
