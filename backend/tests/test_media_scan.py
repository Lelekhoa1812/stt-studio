"""Joined, cut and damaged recordings that ffmpeg reads without a complaint."""

import random
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from backend import app as app_module
from backend import audio_timeline, media_scan
from backend.job_store import JobControl

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import stt_cli as cli  # noqa: E402
from backend import media as _media

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
CODECS = {"wav": [], "ogg": ["-c:a", "libopus"], "mp3": ["-c:a", "libmp3lame"], "ts": ["-c:a", "aac"], "m2ts": ["-c:a", "ac3"],
          "mpg": ["-c:a", "mp2"]}


def _sound(path, *more, seconds=30):
    """A second of tone every five seconds."""
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=sample_rate=48000:duration={seconds}", *more,
                    "-af", "volume='lt(mod(t,5),1)':eval=frame", *CODECS[path.suffix[1:]], "-y", str(path)], check=True)
    return path


def _starts(samples):
    loud = (np.abs(samples[:len(samples) // 1600 * 1600]) > 0.05).reshape(-1, 1600).any(axis=1)
    return [index / 10 for index in range(len(loud)) if loud[index] and (index == 0 or not loud[index - 1])]


def _read(path, tmp_path, part=20.0):
    """The length, the tone times read in parts, and whether the engine and the command line call the file damaged."""
    length, control, sound, hurt = _media._probe_audio_duration(path), JobControl(), [], False
    assert cli.probe_local(path)["duration"] == pytest.approx(length, abs=0.1)
    for start in np.arange(0, length, part):
        size, raw = float(min(part, length - start)), tmp_path / "part.f32"
        _media._decode(_media._part_decode_command(path, raw, float(start), size), path, raw, 60, control,
                           start=float(start), limit=size)
        samples = np.fromfile(raw, "f4")
        sound.append(np.pad(samples, (0, max(0, round(size * 16000) - len(samples)))))
        hurt |= cli.extract_chunk(path, float(start), size, tmp_path / "part.wav")
    assert hurt == control.audio_damaged
    return length, _starts(np.concatenate(sound)), hurt


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["ogg", "mp3", "ts", "m2ts", "mpg"])
def test_files_joined_end_to_end_are_read_to_the_end_without_a_warning(tmp_path, kind):
    one, both = _sound(tmp_path / f"one.{kind}"), tmp_path / f"both.{kind}"
    both.write_bytes(one.read_bytes() * 2)
    assert media_scan.scan(both).joined and not media_scan.scan(one).joined
    length, starts, damaged = _read(both, tmp_path)
    assert length == pytest.approx(60, abs=0.6) and not damaged
    assert starts == pytest.approx([5 * n for n in range(12)], abs=0.4)


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["ogg", "ts", "m2ts"])
@pytest.mark.parametrize("harm", ["cut", "overwritten", "missing"])
def test_damage_that_ffmpeg_hides_is_reported(tmp_path, kind, harm):
    whole = _sound(tmp_path / f"a.{kind}").read_bytes()
    packet = {"ts": 188, "m2ts": 192}.get(kind, 1)
    at, gone = int(len(whole) * 0.4) // packet * packet, max(int(len(whole) * 0.03) // packet, 1) * packet
    bad = tmp_path / f"bad.{kind}"
    bad.write_bytes({"cut": whole[:at + 100], "missing": whole[:at] + whole[at + gone:],
                     "overwritten": whole[:at] + random.Random(1).randbytes(gone) + whole[at + gone:]}[harm])
    assert _read(bad, tmp_path)[2]


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["ts", "mpg"])
def test_sound_that_starts_minutes_into_a_video_is_found(tmp_path, kind):
    path = tmp_path / f"late.{kind}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=190", "-itsoffset", "150",
                    "-i", str(_sound(tmp_path / "a.wav")), "-c:v", "mpeg2video", "-c:a", "mp2", "-y", str(path)], check=True)
    _, starts, damaged = _read(path, tmp_path, 100.0)
    assert starts == pytest.approx([150 + 5 * n for n in range(6)], abs=0.4) and not damaged


@needs_ffmpeg
@pytest.mark.parametrize("rate", [["-b:a", "128k"], ["-q:a", "4"], ["-ar", "22050", "-ac", "1"]])
def test_an_mp3_that_lost_only_its_last_second_is_reported(tmp_path, rate):
    path = tmp_path / "a.mp3"
    whole = _sound(path, *rate).read_bytes()
    assert not media_scan.scan(path).damaged and not _read(path, tmp_path)[2]
    path.write_bytes(whole[:int(len(whole) * 29.5 / 30)])
    assert media_scan.scan(path).damaged and _read(path, tmp_path)[2]
    # Padding or a tag at the end hides nothing, and is no damage itself.
    for number, end in enumerate((b"TAG" + bytes(125), bytes(5000), bytes(700) + b"TAG" + bytes(125))):
        for kept, damaged in ((len(whole), False), (int(len(whole) * 29 / 30), True), (int(len(whole) * 29 / 30) - 300, True)):
            other = tmp_path / f"{number}-{kept}.mp3"
            other.write_bytes(whole[:kept] + end)
            assert media_scan.scan(other).damaged is damaged


def test_a_damaged_mp3_is_not_taken_for_a_joined_one(tmp_path):
    frame = b"\xff\xfb\x90\x00" + bytes(413)  # 128 kbit/s, 44.1 kHz
    title = b"ID3\x04\0\0\0\0\0\x0a" + bytes(10)
    path = tmp_path / "a.mp3"
    for content, joined in ((title + frame * 9 + title + frame * 9, True), (title + frame * 18, False),
                            (title + frame * 9 + title + frame * 4 + bytes(50) + frame * 4, False)):
        path.write_bytes(content)
        media_scan._scan.cache_clear()
        assert media_scan.scan(path).joined is joined


def test_a_file_that_is_no_recording_is_harmless(tmp_path):
    for number, content in enumerate((b"", b"OggS", b"OggS" + bytes(5000), b"\x47" * 5000, b"\0\0\1\xba" * 2000,
                                      random.Random(2).randbytes(9000), b"ID3" + b"\x7f" * 3000)):
        path = tmp_path / str(number)
        path.write_bytes(content)
        media_scan.scan(path)
        audio_timeline.probe_args(path)
    assert media_scan.scan(tmp_path / "absent") == media_scan.Scan()
