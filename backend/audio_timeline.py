"""How ffmpeg is asked to decode speech so that times stay right, and how its log shows that audio was lost.

The engine, the speaker labeller and the command-line client all use this, so their timelines agree. Standard library only.
"""

from __future__ import annotations

import re

RATE = 16000
# A gap in the recording (a pause, or a stretch that cannot be read) becomes silence instead of pulling later speech
# forward. Jumps over ten minutes are clock faults in joined broadcast files, not gaps.
INPUT_ARGS = ["-dts_delta_threshold", "600"]
# astats reports how much audio was really read, so the silence that was added can be measured.
FILTER_ARGS = ["-af", f"aresample={RATE},astats=measure_perchannel=none:measure_overall=Number_of_samples,"
                      f"aresample={RATE}:async=1:first_pts=0"]
LOG_ARGS = ["-hide_banner", "-nostats", "-v", "level+info"]

DAMAGED_MESSAGE = ("Part of this recording is damaged or missing, so the transcript may have gaps, and times after "
                   "the damage may be a little early.")

_ERROR = re.compile(r"\[(?:error|fatal)\] ?")
_DURATION = re.compile(r"^(?:\[info\] )?  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", re.M)


def duration_is_estimate(log: str) -> bool:
    """Whether ffprobe (at `-v warning`) guessed the length from the bitrate, as it must for a raw AAC file or an MP3
    without a length header. The guess can be far too short, so the packets have to be counted instead."""
    return "Estimating duration from bitrate" in log


def errors(log: str) -> str:
    """The error lines of a log, without their level tags."""
    return "\n".join(_ERROR.sub("", line).strip() for line in log.splitlines() if _ERROR.search(line))


def lost_audio(log: str, seconds: float, *, start: float = 0.0, limit: float | None = None) -> bool:
    """Whether a decode that ffmpeg called successful still lost audio. `seconds` is what it wrote.

    A gap alone is not damage: a paused recording has them too. It counts only when ffmpeg also reported an error.
    """
    read = re.findall(r"Number of samples: (\d+)", log)
    if read and errors(log) and seconds - int(read[-1]) / RATE > 0.25:
        return True
    # A file that ends before its header says was cut off. Only these headers are reliable, and only for plain audio.
    container = re.search(r"Input #0, ([\w,]+), from", log)
    declared = _DURATION.search(log)
    if not container or not declared or duration_is_estimate(log):
        return False
    if container[1] != "mp3" and not (container[1] == "matroska,webm" and not re.search(r"Stream #0:.*: Video:", log)):
        return False
    hours, minutes, rest = declared.groups()
    expected = int(hours) * 3600 + int(minutes) * 60 + float(rest) - start
    return (expected if limit is None else min(expected, limit)) - seconds > 2
