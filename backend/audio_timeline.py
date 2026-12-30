"""How ffmpeg is asked to decode speech so that times stay right, and how its log shows that audio was lost.

The engine, the speaker labeller and the command-line client all use this, so their timelines agree. Standard library only.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from backend import media_scan

RATE = 16000
# A gap in the recording (a pause, or a stretch that cannot be read) becomes silence instead of pulling later speech
# forward. Jumps over ten minutes are clock faults in joined broadcast files, not gaps.
INPUT_ARGS = ["-dts_delta_threshold", "600"]
# astats reports how much audio was really read, so the silence that was added can be measured.
FILTER_ARGS = ["-af", f"aresample={RATE},astats=measure_perchannel=none:measure_overall=Number_of_samples,"
                      f"aresample={RATE}:async=1:first_pts=0"]
# Pauses are found on the same clock, so a part never ends in the middle of a word.
SILENCE_ARGS = ["-af", "aresample=async=1:first_pts=0,silencedetect=noise=-35dB:d=0.4"]
LOG_ARGS = ["-hide_banner", "-nostats", "-v", "level+info"]


def _head(path: Path) -> bytes:
    try:
        with open(path, "rb") as media:
            return media.read(4096)
    except OSError:
        return b""


def _wav_layout(path: Path) -> tuple[int, int] | None:
    """The format code and the stated audio size of a WAV (also RF64 and Wave64), or None for anything else."""
    try:
        with open(path, "rb") as media:
            head = media.read(12)
            wide = head[:4] == b"riff"  # Wave64: 16-byte names and 8-byte sizes that count the name and size too
            if not wide and head[:4] not in (b"RIFF", b"RF64"):
                return None
            media.seek(40 if wide else 12)
            code = None
            for _ in range(1000):
                name = media.read(16 if wide else 4)
                size = int.from_bytes(media.read(8 if wide else 4), "little") - (24 if wide else 0)
                if not name or size < 0:
                    return None
                if name[:4] == b"data":
                    return None if code is None else (code, size)
                body = media.tell()
                if name[:4] == b"fmt ":
                    code = int.from_bytes(media.read(2), "little")
                media.seek(body + (size + 7 & ~7 if wide else size + (size & 1)))
    except (OSError, OverflowError, ValueError):
        pass
    return None


def _is_stream(path: Path) -> bool:
    """Whether this is an MPEG transport stream (.ts, .m2ts) or program stream (.mpg, .vob)."""
    head = _head(path)
    if head[:4] == b"\0\0\1\xba":
        return True
    return any(len(head) > first + 4 * size and all(head[first + n * size] == 0x47 for n in range(5))
               for size in (188, 192) for first in range(size))


def seek_args(path: Path, start: float, length: float | None) -> tuple[list[str], list[str]]:
    """The arguments that read one part, for before the input and for after its filter.

    ffmpeg jumps to the wrong place in a WAV with compressed audio (ADPCM), so that is decoded from the start instead.
    """
    limit = [] if length is None else ["-t", f"{length:.3f}"]
    if not start:
        # No jump to zero: it can skip sound that begins before the picture. The limit counts from the start of the file,
        # which it would not do before the input when the sound begins late.
        return [], limit
    jump = ["-ss", f"{start:.3f}"]
    layout = _wav_layout(path)
    # Files put end to end each start their clock again, so a jump cannot find a time in the later ones.
    if media_scan.scan(path).joined:
        return [], [*jump, *limit]
    # Plain, float, A-law, mu-law and extensible WAV have samples of one size, so a jump lands where it should.
    if layout and layout[0] not in (1, 3, 6, 7, 0xFFFE):
        return [], [*jump, *limit]
    return [*jump, *limit], []


def probe_args(path: Path) -> list[str]:
    """For an MPEG stream: look further for the sound. ffmpeg otherwise misses one that starts seconds after the picture,
    or states a length that is too short."""
    if not _is_stream(path):
        return []
    sound_at = media_scan.scan(path).sound_at
    if sound_at < 20_000_000:
        # The sound can still be minutes in, when little happens in the picture.
        return ["-analyzeduration", "36000M" if sound_at > 1_000_000 else "120M", "-probesize", "100M"]
    return ["-analyzeduration", "36000M", "-probesize", str(sound_at + 50_000_000)]


def video_clock_args(path: Path) -> list[str]:
    """For an MPEG stream: a second output that reads the first picture packets without decoding them. ffmpeg otherwise
    starts the clock at the first sound, and every line is early when the sound starts after the picture. This format may
    stay empty, for a file without a picture."""
    return ["-map", "0:v:0?", "-t", "1", "-c", "copy", "-f", "ffmetadata", "-y", os.devnull] if _is_stream(path) else []


DAMAGED_MESSAGE = ("Part of this recording is damaged or missing, so the transcript may have gaps. Times match this file as "
                   "a player shows it, which can be a little earlier than the original recording.")

SILENCE_FALLBACK_MESSAGE = ("The pauses in this recording could not be found, so it was cut at fixed times. A cut may fall in "
                            "the middle of a word, so check the words near the part boundaries.")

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


def harmless(log: str, path: Path, *, start: float = 0.0) -> bool:
    """Whether what ffmpeg complained about in a decode is something that intact files cause too."""
    layout = _wav_layout(path)
    # Written to a pipe, so its length was never filled in or is a stand-in.
    if "Ignoring maximum wav data size" in log or layout and 0x7FFFF000 <= layout[1] <= 0x7FFFFFFF:
        return "Error submitting packet to decoder" not in log
    if media_scan.scan(path).joined and set(errors(log).splitlines()) and all(
            line.endswith("Header missing") or "Error submitting packet to decoder" in line for line in errors(log).splitlines()):
        return True  # the title block of the next MP3 is not sound
    # A part of an MPEG program stream begins in the middle of a frame. lost_audio still notices any sound that is missing.
    return bool(start) and "Input #0, mpeg, from" in log


def lost_audio(log: str, seconds: float, *, start: float = 0.0, limit: float | None = None) -> bool:
    """Whether a decode that ffmpeg called successful still lost audio. `seconds` is what it wrote.

    A gap alone is not damage: a paused recording has them too. It counts only when ffmpeg also reported an error.
    """
    read = re.findall(r"Number of samples: (\d+)", log)
    # Damage in a program stream can move its clock, which ffmpeg only warns about.
    moved = "Input #0, mpeg, from" in log and "timestamp discontinuity" in log
    if read and (errors(log) or moved) and seconds - int(read[-1]) / RATE > 0.25:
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
