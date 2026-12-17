#!/usr/bin/env python3
"""Join a Google Meet, Microsoft Teams or Zoom link, record it locally, and name the speakers.

  python3 scripts/meeting_bot.py join https://meet.google.com/abc-defg-hij --i-have-consent --out meeting-1
  python3 scripts/stt_cli.py transcribe meeting-1/meeting.webm --diarize --format json --output meeting-1/t.json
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
    signal.signal(signal.SIGINT, lambda *_: stopped.update(flag=True))
    report = asyncio.run(bot.record_meeting(args.url, Path(args.out), consent=True, bot_name=args.name,
                                            max_seconds=args.max_minutes * 60, stop=lambda: stopped["flag"],
                                            headless=not args.show_browser))
    print(json.dumps(report, indent=2))
    return 0


def cmd_name(args: argparse.Namespace) -> int:
    rows = json.loads(Path(args.transcript).read_text(encoding="utf-8"))
    log = json.loads(Path(args.speakers).read_text(encoding="utf-8"))
    intervals = bot.events_to_intervals(log.get("events", []), end=max((float(r["end"]) for r in rows), default=0))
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
