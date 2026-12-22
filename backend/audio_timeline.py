"""How ffmpeg is asked to decode speech so that times stay right, and how its log shows that audio was lost.

The engine, the speaker labeller and the command-line client all use this, so their timelines agree. Standard library only.
"""

from __future__ import annotations

import re
from pathlib import Path

RATE = 16000
# A gap in the recording (a pause, or a stretch that cannot be read) becomes silence instead of pulling later speech
# forward. Jumps over ten minutes are clock faults in joined broadcast files, not gaps.
INPUT_ARGS = ["-dts_delta_threshold", "600"]
# astats reports how much audio was really read, so the silence that was added can be measured.
FILTER_ARGS = ["-af", f"aresample={RATE},astats=measure_perchannel=none:measure_overall=Number_of_samples,"
                      f"aresample={RATE}:async=1:first_pts=0"]
LOG_ARGS = ["-hide_banner", "-nostats", "-v", "level+info"]


def _head(path: Path) -> bytes:
    try:
        with open(path, "rb") as media:
            return media.read(4096)
    except OSError:
        return b""


def seek_args(path: Path, start: float, length: float | None) -> tuple[list[str], list[str]]:
    """The arguments that read one part, for before the input and for after its filter.

    ffmpeg jumps to the wrong place in a WAV with compressed audio (ADPCM), so that is decoded from the start instead.
    """
    # No jump to zero: some ffmpeg versions misplace a file whose sound starts late when asked for one.
    wanted = [*(["-ss", f"{start:.3f}"] if start else []), *([] if length is None else ["-t", f"{length:.3f}"])]
    head = _head(path)
    position = head.find(b"fmt ")
    # Plain, float, A-law, mu-law and extensible WAV have samples of one size, so a jump lands where it should.
    compressed = (head[:4] in (b"RIFF", b"RF64") and position > 0
                  and int.from_bytes(head[position + 8:position + 10], "little") not in (1, 3, 6, 7, 0xFFFE))
    return ([], wanted) if compressed and start else (wanted, [])


def video_clock_args(path: Path) -> list[str]:
    """For a transport stream: read its picture packets too, without decoding them. ffmpeg otherwise starts the clock at
    the first sound, and every line is early when the sound starts after the picture."""
    head = _head(path)
    if len(head) > 376 and head[0] == head[188] == head[376] == 0x47:
        return ["-map", "0:v?", "-map", "0:a:0", "-c", "copy", "-f", "null", "-", "-map", "0:a:0"]
    return []


DAMAGED_MESSAGE = ("Part of this recording is damaged or missing, so the transcript may have gaps, and times after "
                   "the damage may be a little early.")

_ERROR = re.compile(r"\[(?:error|fatal)\] ?")
_DURATION = re.compile(r"^(?:\[info\] )?  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)(?:, start: (\d+(?:\.\d+)?))?", re.M)


def duration_is_estimate(log: str) -> bool:
    """Whether ffprobe (at `-v warning`) guessed the length from the bitrate, as it must for a raw AAC file or an MP3
    without a length header. The guess can be far too short, so the packets have to be counted instead."""
    return "Estimating duration from bitrate" in log


def errors(log: str) -> str:
    """The error lines of a log, without their level tags."""
    found = [_ERROR.sub("", line).strip() for line in log.splitlines() if _ERROR.search(line)]
    # ffmpeg 8.0 says this once at the end of an intact Opus file. Damage says more than that.
    if len(found) == 1 and "Error parsing Opus packet header" in found[0]:
        return ""
    return "\n".join(found)


def harmless(log: str, *, start: float = 0.0) -> bool:
    """Whether what ffmpeg complained about in a decode is something that intact files cause too."""
    if "Ignoring maximum wav data size" in log:  # written to a pipe, so its length was never filled in
        return "Error submitting packet to decoder" not in log
    # A part of an MPEG program stream begins in the middle of a frame. lost_audio still notices any sound that is missing.
    return bool(start) and "Input #0, mpeg, from" in log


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
    hours, minutes, rest, first = declared.groups()
    expected = int(hours) * 3600 + int(minutes) * 60 + float(rest) - start
    if container[1] != "mp3":
        expected -= float(first or 0)  # Matroska counts its length from zero, not from its first packet
    return (expected if limit is None else min(expected, limit)) - seconds > 2
