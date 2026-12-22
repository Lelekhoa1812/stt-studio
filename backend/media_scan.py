"""What the bytes of a recording show that ffmpeg does not say: several files joined into one, packets that are missing,
and where the sound begins. Nothing is decoded. Standard library only, because the command-line client uses it too."""

from __future__ import annotations

import mmap
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

CLOCK = 90000  # MPEG times, per second
CLOCK_WRAP = 1 << 33


class Scan(NamedTuple):
    joined: bool = False  # files were put end to end, so the stated length and jumps only cover one of them
    damaged: bool = False  # sound is missing, whatever ffmpeg says
    sound_at: int = 0  # the byte where the sound of an MPEG stream begins


def scan(path: Path) -> Scan:
    try:
        stat = path.stat()
        return _scan(str(path), stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError):
        return Scan()


@lru_cache(maxsize=32)
def _scan(name: str, size: int, _changed: int) -> Scan:
    if size < 1024:
        return Scan()
    with open(name, "rb") as media, mmap.mmap(media.fileno(), 0, access=mmap.ACCESS_READ) as data:
        head = data[:4]
        if head == b"OggS":
            return _scan_ogg(data)
        if head == b"\0\0\1\xba":
            return _scan_program_stream(data)
        packet, first = _packet_size(data, 0, 192 * 5)
        if packet:
            return _scan_transport_stream(data, packet, first)
        if head[:3] == b"ID3" or _mp3_frame(data, 0):
            return _scan_mp3(data)
    return Scan()


def _scan_ogg(data: mmap.mmap) -> Scan:
    at, size, joined, begun = 0, len(data), False, False
    while at + 27 <= size and data[at:at + 4] == b"OggS":
        count = data[at + 26]
        body = at + 27 + count
        if data[at + 5] & 2:  # a stream begins here
            joined = joined or begun
        else:
            begun = True
        at = body + sum(data[at + 27:body])
    # The last page runs past the end, or pages stop making sense. A file that ends between two pages looks whole.
    return Scan(joined=joined, damaged=at != size)


def _packet_size(data: mmap.mmap, start: int, reach: int) -> tuple[int, int]:
    """The packet size of a transport stream and where its next packet begins, or (0, 0)."""
    end = len(data)
    for first in range(start, min(start + reach, end)):
        if data[first] != 0x47:
            continue
        for packet in (188, 192, 204):
            if first + 4 * packet < end and all(data[first + n * packet] == 0x47 for n in range(1, 5)):
                return packet, first
    return 0, 0


def _is_sound(payload: bytes, *, numbered: bool = False) -> bool:
    """Whether a packet that starts with a PES header carries sound. In a program stream (`numbered`) private data
    begins with the number of its track."""
    if payload[:3] != b"\0\0\1" or len(payload) < 9:
        return False
    if 0xC0 <= payload[3] <= 0xDF:
        return True
    if payload[3] not in (0xBD, 0xFD):
        return False
    body = payload[9 + payload[8]:]
    if numbered:
        return body[:1] >= b"\x80"  # AC-3, DTS and PCM; subtitles are below
    # Subtitles and teletext are private data too. Sound begins with the mark of AC-3, DTS or Opus.
    return body[:2] == b"\x0b\x77" or len(body) > 1 and body[0] == 0x7F and body[1] & 0xE0 == 0xE0


def _pes_time(payload: bytes) -> int | None:
    return _clock(payload[9:14]) if len(payload) >= 14 and payload[7] & 0x80 else None


def _clock(p: bytes) -> int:
    """A 33-bit MPEG time, spread over five bytes."""
    return (p[0] >> 1 & 7) << 30 | p[1] << 22 | (p[2] >> 1) << 15 | p[3] << 7 | p[4] >> 1


def _moved_back(before: int | None, after: int | None) -> bool:
    """Whether the clock was set anew, as it is where another recording begins."""
    if before is None or after is None:
        return False
    step = (after - before) % CLOCK_WRAP
    return CLOCK * 600 < step < CLOCK_WRAP - CLOCK  # up to a second back is normal reordering


def _scan_transport_stream(data: mmap.mmap, packet: int, first: int) -> Scan:
    size = len(data)
    counters: dict[int, int] = {}  # per track of sound: the last continuity counter
    times: dict[int, int] = {}
    broken: set[int] = set()  # tracks that skipped packets, until their next time tells a gap from a new recording
    silent: set[int] = set()  # tracks that are not sound
    sound_at, joined, damaged = 0, False, False
    at = first
    block = packet * 20000
    while at + packet <= size:
        stop = min(size - (size - at) % packet, at + block)
        chunk = data[at:stop]
        sync = chunk[0::packet]
        good = len(sync) if sync.count(0x47) == len(sync) else next(n for n, byte in enumerate(sync) if byte != 0x47)
        for n, (high, low, flags) in enumerate(zip(chunk[1::packet], chunk[2::packet], chunk[3::packet])):
            if n >= good:
                break
            track = (high & 0x1F) << 8 | low
            if track in silent or not flags & 0x10:
                continue
            starts = high & 0x40
            known = track in counters
            if not known and not starts:
                continue
            begin = n * packet + 4
            fresh = False
            if flags & 0x20:
                length = chunk[begin]
                fresh = bool(length and chunk[begin + 1] & 0x80)  # the recorder says the counter starts again
                begin += 1 + length
            payload = chunk[begin:n * packet + 188] if starts else b""
            if not known:
                if not _is_sound(payload):
                    silent.add(track)
                    continue
                sound_at = sound_at or at + n * packet
            counter = flags & 0x0F
            if known and not fresh and counter not in (counters[track], counters[track] + 1 & 0x0F):
                broken.add(track)
            counters[track] = counter
            if starts and (time := _pes_time(payload)) is not None:
                if _moved_back(times.get(track), time):
                    joined = True
                elif track in broken:
                    damaged = True
                broken.discard(track)
                times[track] = time
        at += good * packet
        if good < len(sync):  # lost the packets: find where they go on
            damaged = True
            packet_again, at = _packet_size(data, at + 1, 1 << 20)
            if not packet_again:
                break
            packet, block = packet_again, packet_again * 20000
    else:
        # A camera's 192-byte packets carry their extra four bytes in front, so the last one has 188 left.
        if size - at not in (0, 188) and data[at] == 0x47:
            damaged = True  # it ends in the middle of a packet
    return Scan(joined, damaged or bool(broken), sound_at)


def _scan_program_stream(data: mmap.mmap) -> Scan:
    # A start code cannot occur inside a picture, so the first one for sound is the sound.
    sound_at = next((found.start() for found in re.finditer(rb"\x00\x00\x01[\xbd\xc0-\xdf]", data)
                     if _is_sound(data[found.start():found.start() + 300], numbered=True)), 0)
    joined, before = False, None
    for pack in re.finditer(rb"\x00\x00\x01\xba(.{6})", data, re.S):
        p = pack[1]
        if p[0] >> 6 == 1:  # MPEG-2
            now = ((p[0] >> 3 & 7) << 30 | (p[0] & 3) << 28 | p[1] << 20 | (p[2] >> 3) << 15 | (p[2] & 3) << 13
                   | p[3] << 5 | p[4] >> 3)
        elif p[0] >> 4 == 2:  # MPEG-1
            now = _clock(p)
        else:
            continue
        joined = joined or _moved_back(before, now)
        before = now
    return Scan(joined=joined, sound_at=sound_at)


_MP3_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}
_MP3_KBPS = {(3, 3): (32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
             (3, 2): (32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
             (3, 1): (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
             (2, 3): (32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
             (2, 2): (8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}


def _mp3_frame(data: mmap.mmap, at: int) -> int:
    """The size of the MPEG audio frame that begins here, or 0."""
    head = data[at:at + 4]
    if len(head) < 4 or head[0] != 0xFF or head[1] & 0xE0 != 0xE0:
        return 0
    version, layer, rate, speed = head[1] >> 3 & 3, head[1] >> 1 & 3, head[2] >> 4, head[2] >> 2 & 3
    if version == 1 or not layer or not 0 < rate < 15 or speed == 3:
        return 0
    kbps = _MP3_KBPS[(3, layer) if version == 3 else (2, max(layer, 2))][rate - 1]
    hertz, padding = _MP3_RATES[version][speed], head[2] >> 1 & 1
    if layer == 3:
        return (12000 * kbps // hertz + padding) * 4
    return (72000 if layer == 1 and version != 3 else 144000) * kbps // hertz + padding


def _tag(data: mmap.mmap, at: int) -> int:
    """The size of the tag (title, cover) that begins here, or 0."""
    head = data[at:at + 32]
    if head[:3] == b"ID3" and len(head) >= 10 and all(byte < 128 for byte in head[6:10]):
        return 10 + (head[6] << 21 | head[7] << 14 | head[8] << 7 | head[9]) + (10 if head[5] & 0x10 else 0)
    if head[:3] == b"TAG":
        return 128
    if head[:8] == b"APETAGEX":
        return 32 + int.from_bytes(head[12:16], "little")
    return 0


def _stated_frames(frame: bytes) -> int:
    """How many frames the header in the first MP3 frame promises (Xing, Info or VBRI), or 0 without one."""
    at = max(frame.find(b"Xing", 0, 200), frame.find(b"Info", 0, 200))
    if at >= 0:
        return int.from_bytes(frame[at + 8:at + 12], "big") if frame[at + 4:at + 8][-1:] and frame[at + 7] & 1 else 0
    return int.from_bytes(frame[50:54], "big") if frame[36:40] == b"VBRI" else 0


def _more_mp3(data: mmap.mmap, at: int) -> bool:
    """Whether whole frames follow somewhere after bytes that make no sense."""
    for found in re.compile(rb"\xff[\xe0-\xff]").finditer(data, at):
        step = _mp3_frame(data, found.start())
        if step and _mp3_frame(data, found.start() + step):
            return True
    return False


def _scan_mp3(data: mmap.mmap) -> Scan:
    """Joined when every byte is a whole frame or a tag, with a tag between frames. Cut off when the frames run out before
    the count in the header is reached. Other damage shows in what ffmpeg says."""
    at, size, frames, stated, joined = 0, len(data), 0, 0, False
    while at < size:
        step = _mp3_frame(data, at)
        if step:
            if not frames:
                stated = _stated_frames(data[at:at + min(step, 256)])
            frames += at + step <= size
        else:
            step = _tag(data, at)
            if not step:
                if _more_mp3(data, at):
                    return Scan()
                break  # padding, or the tag after a frame that was cut short
            joined = joined or bool(frames) and data[at:at + 3] == b"ID3"
        at += step
    # A tenth of a second of slack: encoders differ on whether the header frame counts.
    return Scan(joined=joined and at == size, damaged=not joined and stated - frames > 4)
