"""Probe and decode media with ffprobe and ffmpeg, and choose where to cut a long recording."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from backend import audio_timeline, media_scan
from backend.job_store import JobCancelled, JobControl
from backend.uploads import _track_upload, _untrack_upload

# The name stays backend.app, so log filters written for it still match.
logger = logging.getLogger("backend.app")

# The data protocol can smuggle another input. Allow only local files.
_MEDIA_PROTOCOL_WHITELIST = "file,crypto"
# ffprobe stdout is stopped at this size. A longer stream is refused and is not kept.
_FFPROBE_STDOUT_LIMIT = 1024 * 1024


_PCM_RATE = 16000
_PCM_BYTES = 4


def _require_decode_space(seconds: float) -> None:
    expected_bytes = int(seconds * _PCM_RATE * _PCM_BYTES)
    free_bytes = shutil.disk_usage(tempfile.gettempdir()).free
    if free_bytes < expected_bytes + 64 * 1024 * 1024:
        raise RuntimeError("Not enough free disk space to decode this audio; free space and retry")


@contextmanager
def _pcm_directory():
    """A temporary directory for one decode. The sweep leaves it alone while this process holds it."""
    try:
        temporary = tempfile.TemporaryDirectory(prefix=f"stt-pcm-{os.getpid()}-")
    except OSError as exc:
        raise RuntimeError("Could not create temporary storage for audio decoding") from exc
    path = Path(temporary.name)
    tracked = [path]
    try:
        resolved = path.resolve()
        if resolved != path:
            tracked.append(resolved)
    except OSError:
        pass
    for item in tracked:
        _track_upload(item)
    try:
        yield temporary.name
    finally:
        try:
            temporary.cleanup()
        finally:
            for item in tracked:
                _untrack_upload(item)


def _terminate_ffmpeg_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        process.wait(timeout=5)
    except Exception:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
        try:
            process.wait(timeout=5)
        except Exception:
            pass


class DecodeFailed(RuntimeError):
    """ffmpeg reported an error in the audio itself."""


def _decode(command: list[str], path: Path, pcm_path: Path, timeout: float, control: JobControl | None = None,
            *, start: float = 0.0, limit: float | None = None) -> None:
    """Decode audio to `pcm_path`. A damaged file is decoded again past its errors, so one bad spot does not cost the
    whole recording; the job then says that text may be missing. `start` and `limit` name the part being read."""
    damaged = False
    try:
        log = _run_ffmpeg(command, path, timeout, control)
    except DecodeFailed as strict_error:
        log = ""
        pcm_path.unlink(missing_ok=True)
        try:
            log = _run_ffmpeg([part for part in command if part != "-xerror"], path, timeout, control)
            damaged = not audio_timeline.harmless(log, path, start=start)
        except DecodeFailed:
            damaged = True  # whatever it could read is in the file
        if not pcm_path.is_file() or not pcm_path.stat().st_size:
            raise strict_error from None
    written = pcm_path.stat().st_size / (_PCM_RATE * _PCM_BYTES) if pcm_path.is_file() else 0.0
    # Some formats hide damage: ffmpeg skips it and reports success.
    if damaged or media_scan.scan(path).damaged or audio_timeline.lost_audio(log, written, start=start, limit=limit):
        logger.warning("Decoded a damaged recording past its errors")
        if control is not None:
            control.audio_damaged = True
    if limit is not None and written > limit + 0.1:  # a damaged clock stretched the part over the ones after it
        os.truncate(pcm_path, round(limit * _PCM_RATE) * _PCM_BYTES)


def _read_log(log_file) -> str:
    """The start and end of an ffmpeg log. A badly damaged file can fill the middle with millions of errors."""
    size = log_file.seek(0, os.SEEK_END)
    log_file.seek(0)
    text = log_file.read(65536)
    if size > 65536:
        log_file.seek(max(65536, size - 65536))
        text += b"\n" + log_file.read()
    return text.decode("utf-8", errors="replace")


def _run_ffmpeg(command: list[str], path: Path, timeout: float, control: JobControl | None = None) -> str:
    """Run one ffmpeg argument list and return its log. Local paths in the decoder error are redacted."""
    try:
        with tempfile.TemporaryFile(mode="w+b") as error_log:
            try:
                if control is None:
                    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=error_log, check=True, timeout=timeout)
                else:
                    process = subprocess.Popen(
                        command, stdout=subprocess.DEVNULL, stderr=error_log, start_new_session=True,
                    )
                    deadline = time.monotonic() + timeout
                    try:
                        while True:
                            code = process.poll()
                            if code is not None:
                                if code != 0:
                                    raise subprocess.CalledProcessError(code, command)
                                break
                            if control.cancelled:
                                _terminate_ffmpeg_group(process)
                                raise JobCancelled("Transcription was cancelled")
                            if time.monotonic() >= deadline:
                                _terminate_ffmpeg_group(process)
                                raise subprocess.TimeoutExpired(command, timeout)
                            time.sleep(0.05)
                    except JobCancelled:
                        raise
                    except subprocess.TimeoutExpired:
                        raise
                    except subprocess.CalledProcessError:
                        raise
            except FileNotFoundError as exc:
                raise RuntimeError("ffmpeg is required to decode audio; install it and retry") from exc
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError("Audio decoding timed out; try a shorter or simpler audio file") from exc
            except subprocess.CalledProcessError as exc:
                log = _read_log(error_log)
                detail = (audio_timeline.errors(log) or log).strip()[-8192:]
                detail = detail.replace(str(path), "uploaded audio")
                raise DecodeFailed(f"Audio decoding failed: {detail or 'ffmpeg could not decode this file'}") from exc
            return _read_log(error_log)
    except JobCancelled:
        raise
    except OSError as exc:
        raise RuntimeError("Could not write temporary decoded audio; check available disk space") from exc


def _bounded_decode_command(path: Path, pcm_path: Path, decode_limit_seconds: float) -> list[str]:
    return ["ffmpeg", "-nostdin", *audio_timeline.LOG_ARGS, "-xerror", *audio_timeline.INPUT_ARGS,
            *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
            *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.FILTER_ARGS, "-f", "f32le", "-ac", "1", "-ar", "16000",
            "-t", str(decode_limit_seconds), "-y", str(pcm_path)]


def _part_decode_command(path: Path, pcm_path: Path, start: float, length: float) -> list[str]:
    # -ss and -t are input options so ffmpeg does not decode the rest of the file into this part, where that is exact.
    seek, cut = audio_timeline.seek_args(path, start, length)
    return ["ffmpeg", "-nostdin", *audio_timeline.LOG_ARGS, "-xerror", *audio_timeline.INPUT_ARGS,
            *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
            *seek, "-i", str(path),
            *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.FILTER_ARGS, *cut, "-f", "f32le", "-ac", "1", "-ar", "16000",
            "-y", str(pcm_path)]


class NoSamples(RuntimeError):
    """ffmpeg ran but the audio held nothing to transcribe."""


def _map_pcm(pcm_path: Path):
    import numpy as np

    try:
        pcm_bytes = pcm_path.stat().st_size
    except FileNotFoundError as exc:
        raise RuntimeError("ffmpeg did not produce decoded audio; check the input file") from exc
    if pcm_bytes == 0:
        raise NoSamples("Audio decoder produced no samples; check the input file")
    if pcm_bytes % _PCM_BYTES:
        raise RuntimeError("Audio decoder produced invalid PCM data")
    try:
        audio = np.memmap(pcm_path, dtype=np.float32, mode="r", shape=(pcm_bytes // _PCM_BYTES,))
    except (OSError, ValueError) as exc:
        raise RuntimeError("Could not read the temporary decoded audio; free disk space and retry") from exc
    return audio, pcm_bytes / (_PCM_RATE * _PCM_BYTES)


_SILENCE_STDERR_CAP = 1024 * 1024


def _parse_silence_midpoints(stderr: bytes, path: Path) -> list[float]:
    detail = stderr.decode("utf-8", errors="replace").replace(str(path), "uploaded audio")
    pauses: list[float] = []
    pending: float | None = None
    for line in detail.splitlines():
        start = re.search(r"silence_start: (-?[\d.]+)", line)
        if start:
            pending = float(start.group(1))
            continue
        end = re.search(r"silence_end: (-?[\d.]+)", line)
        if end and pending is not None:
            pauses.append((pending + float(end.group(1))) / 2)
            pending = None
    return pauses


def _accumulate_silence_stderr(chunk: bytes, stored: bytearray, *, cap: int, overflow: list[bool]) -> None:
    if not chunk or overflow[0]:
        return
    room = cap - len(stored)
    if len(chunk) <= room:
        stored.extend(chunk)
    else:
        stored.extend(chunk[:room])
        overflow[0] = True


def _read_available_silence_stderr(stderr) -> bytes:
    import select

    collected = bytearray()
    while stderr is not None:
        try:
            ready, _, _ = select.select([stderr], [], [], 0)
        except (ValueError, OSError):
            break
        if not ready:
            break
        chunk = stderr.read1(4096)  # read() would wait for 4096 bytes and hold up a cancel
        if not chunk:
            break
        collected.extend(chunk)
    return bytes(collected)


def _silence_fallback(control: JobControl | None, exc_info: bool = False) -> list[float]:
    """Record that pauses could not be found, so the job says its parts were cut at fixed times. Returns no pauses."""
    logger.warning("Silence detection failed; cutting the recording at fixed times, which may split words",
                   exc_info=exc_info)
    if control is not None:
        control.silence_fallback = True
    return []


def _silence_midpoints(path: Path, duration: float, control: JobControl | None = None) -> list[float]:
    """Midpoints of pauses at least 0.4 s long, below -35 dB. An empty list means fixed boundaries, and a failed scan
    is recorded on the job (`control.silence_fallback`) so the transcript can say so."""
    command = ["ffmpeg", "-nostdin", "-hide_banner", *audio_timeline.INPUT_ARGS, *audio_timeline.probe_args(path),
               "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
               *audio_timeline.video_clock_args(path), "-vn", *audio_timeline.SILENCE_ARGS, "-f", "null", "-"]
    timeout = max(300.0, duration * 2)
    if control is None:
        try:
            result = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=timeout)
        except Exception:
            # A missing pause list still leaves fixed boundaries. The part decode reports a real ffmpeg failure.
            return _silence_fallback(None, exc_info=True)
        return _parse_silence_midpoints(result.stderr or b"", path)

    stored = bytearray()
    overflow = [False]
    try:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   start_new_session=True)
    except Exception:
        return _silence_fallback(control, exc_info=True)

    deadline = time.monotonic() + timeout
    try:
        while True:
            if process.stderr is not None:
                chunk = _read_available_silence_stderr(process.stderr)
                _accumulate_silence_stderr(chunk, stored, cap=_SILENCE_STDERR_CAP, overflow=overflow)

            code = process.poll()
            if code is not None:
                if process.stderr is not None:
                    while True:
                        chunk = process.stderr.read(4096)
                        if not chunk:
                            break
                        if overflow[0]:
                            continue
                        _accumulate_silence_stderr(chunk, stored, cap=_SILENCE_STDERR_CAP, overflow=overflow)
                if overflow[0] or code != 0:
                    return _silence_fallback(control)
                return _parse_silence_midpoints(bytes(stored), path)

            if control.cancelled:
                _terminate_ffmpeg_group(process)
                raise JobCancelled("Transcription was cancelled")
            if time.monotonic() >= deadline:
                _terminate_ffmpeg_group(process)
                return _silence_fallback(control, exc_info=True)
            time.sleep(0.05)
    except JobCancelled:
        raise
    except Exception:
        try:
            _terminate_ffmpeg_group(process)
        except Exception:
            pass
        return _silence_fallback(control, exc_info=True)


def _find_cut_points(path: Path, duration: float, chunk_seconds: float,
                     control: JobControl | None = None) -> list[float]:
    """Choose a cut near each boundary, preferring the middle of a pause, and never past the limit."""
    targets = [index * chunk_seconds for index in range(1, math.ceil(duration / chunk_seconds))]
    if not targets:
        return []
    window = min(120.0, chunk_seconds * 0.25)
    pauses = _silence_midpoints(path, duration, control)
    cuts: list[float] = []
    for target in targets:
        previous = cuts[-1] if cuts else 0.0
        latest = previous + chunk_seconds
        candidates = [pause for pause in pauses
                      if abs(pause - target) <= window and previous + 1.0 < pause <= latest and pause < duration]
        chosen = min(candidates, key=lambda pause: abs(pause - target)) if candidates else min(target, latest)
        if cuts and chosen <= cuts[-1] + 1.0:
            chosen = min(target, latest)
        chosen = min(chosen, latest)
        if chosen <= previous or chosen >= duration:
            continue
        cuts.append(chosen)
    return cuts


def _part_overlap(chunk_seconds: float) -> float:
    """Seconds of shared audio at each cut, so a word on the boundary is heard in both parts."""
    return min(2.0, max(0.0, chunk_seconds / 2))


def _part_spans(cuts: list[float], duration: float, chunk_seconds: float) -> list[tuple[float, float]]:
    """Return (start, length) pairs. Later parts start before the previous cut; the spans cover the file."""
    points = [0.0]
    for cut in cuts:
        if points[-1] + 1e-3 < cut < duration:
            points.append(cut)
    if duration - points[-1] > 1e-3:
        points.append(duration)
    spans: list[tuple[float, float]] = []
    for start, end in zip(points, points[1:]):
        cursor = start
        while end - cursor > chunk_seconds + 1e-3:
            spans.append((cursor, chunk_seconds))
            cursor += chunk_seconds
        remaining = end - cursor
        if remaining > 1e-3:
            spans.append((cursor, remaining))
    if len(spans) < 2:
        return spans
    overlap = _part_overlap(chunk_seconds)
    overlapped = [spans[0]]
    for start, length in spans[1:]:
        back = min(overlap, start)
        overlapped.append((start - back, min(duration - (start - back), length + back)))
    return overlapped


def _read_pipe_bytes(pipe, limit: int) -> tuple[bytes, bool]:
    """Read at most limit bytes. The second value is true when more data was waiting."""
    if pipe is None:
        return b"", False
    chunks: list[bytes] = []
    total = 0
    while total < limit:
        piece = pipe.read(min(65536, limit - total))
        if not piece:
            break
        chunks.append(piece)
        total += len(piece)
    extra = pipe.read(1)
    if extra:
        return b"".join(chunks), True
    return b"".join(chunks), False


def _stop_ffprobe(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _run_ffprobe(command: list[str], timeout: float, control: JobControl | None = None) -> subprocess.CompletedProcess:
    """Run ffprobe and stop after 1 MiB of stdout. The refusal does not include a local path."""
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        raise
    stdout_box: list[tuple[bytes, bool]] = []
    stderr_box: list[tuple[bytes, bool]] = []

    def read_stdout() -> None:
        data, over = _read_pipe_bytes(process.stdout, _FFPROBE_STDOUT_LIMIT)
        stdout_box.append((data, over))
        if over:
            _stop_ffprobe(process)

    def read_stderr() -> None:
        data, over = _read_pipe_bytes(process.stderr, _FFPROBE_STDOUT_LIMIT)
        stderr_box.append((data, over))
        if over:
            _stop_ffprobe(process)

    threads = [threading.Thread(target=read_stdout), threading.Thread(target=read_stderr)]
    for thread in threads:
        thread.start()
    timed_out: subprocess.TimeoutExpired | None = None
    try:
        if control is None:
            try:
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                timed_out = exc
                _stop_ffprobe(process)
                returncode = process.poll() if process.poll() is not None else -1
        else:
            deadline = time.monotonic() + timeout
            returncode: int | None = None
            while True:
                code = process.poll()
                if code is not None:
                    returncode = code
                    break
                if control.cancelled:
                    _stop_ffprobe(process)
                    raise JobCancelled("Transcription was cancelled")
                if time.monotonic() >= deadline:
                    timed_out = subprocess.TimeoutExpired(command, timeout)
                    _stop_ffprobe(process)
                    returncode = process.poll() if process.poll() is not None else -1
                    break
                time.sleep(0.05)
    except JobCancelled:
        for thread in threads:
            thread.join()
        raise
    for thread in threads:
        thread.join()
    stdout, stdout_over = stdout_box[0] if stdout_box else (b"", False)
    stderr, stderr_over = stderr_box[0] if stderr_box else (b"", False)
    if stdout_over or stderr_over or len(stdout) > _FFPROBE_STDOUT_LIMIT:
        raise RuntimeError("ffprobe output exceeded 1 MiB")
    if timed_out is not None:
        raise timed_out
    if returncode != 0:
        raise subprocess.CalledProcessError(returncode, command, stdout, stderr)
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


def _packet_duration(path: Path, control: JobControl | None = None) -> float:
    """Length in seconds from the audio packets, without decoding them. Raises ValueError when it stays unknown."""
    command = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST, "-i", str(path),
               "-map", "0:a:0", "-c", "copy", "-f", "null", "-stats_period", "60", "-progress", "pipe:1", "-"]
    try:
        report = _run_ffprobe(command, 120, control).stdout
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        raise ValueError("The audio packets could not be read") from exc
    times = re.findall(rb"^out_time_us=(\d+)\s*$", report, re.MULTILINE)
    if not times:
        raise ValueError("The audio packets carry no times")
    return int(times[-1]) / 1_000_000


def _probe_audio_duration(path: Path, control: JobControl | None = None) -> float:
    """Read container duration before decoding the full waveform."""
    try:
        result = _run_ffprobe(
            ["ffprobe", "-v", "warning", *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
             "-select_streams", "a:0", "-show_entries",
             "format=duration:stream=duration", "-of", "json", str(path)],
            20,
            control,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe is required to inspect audio; install ffmpeg and retry") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Audio inspection timed out; check the input file") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        detail = detail.replace(str(path), "uploaded audio")
        raise RuntimeError(f"Could not inspect audio: {detail or 'ffprobe could not read this file'}") from exc
    try:
        metadata = json.loads(result.stdout)
        value = metadata.get("format", {}).get("duration")
        if value in (None, "N/A") and metadata.get("streams"):
            value = metadata["streams"][0].get("duration")
        if media_scan.scan(path).joined or audio_timeline.duration_is_estimate((result.stderr or b"").decode("utf-8", errors="replace")):
            value = None
        # A browser recording has no duration in its header, so its packets are read instead.
        duration = _packet_duration(path, control) if value in (None, "N/A") else float(value)
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise RuntimeError("Could not determine audio duration; use a valid audio file") from exc
    if not (duration > 0):
        raise RuntimeError("Audio duration must be greater than zero")
    return duration


def _ffprobe_media(path: Path) -> dict[str, Any]:
    """Describe every stream in a media file (audio, video, subtitles) without decoding it."""
    try:
        result = _run_ffprobe(
            ["ffprobe", "-v", "warning", *audio_timeline.probe_args(path), "-protocol_whitelist", _MEDIA_PROTOCOL_WHITELIST,
             "-show_format", "-show_streams", "-of", "json", str(path)],
            30,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ffprobe is required to inspect media; install ffmpeg and retry") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Media inspection timed out; check the input file") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip().replace(str(path), "uploaded file")
        reason = detail.splitlines()[-1].removeprefix("uploaded file: ") if detail else "no reason given"
        raise RuntimeError("This file could not be read as audio or video. It may be damaged, incomplete or another kind of "
                           f"file ({reason}).") from exc
    try:
        metadata = json.loads(result.stdout or b"{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("Media inspection returned unreadable output") from exc

    def number(value: Any) -> float | None:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
        return parsed if parsed == parsed and parsed >= 0 else None

    streams = []
    for raw in metadata.get("streams") or []:
        kind = raw.get("codec_type") or "other"
        item: dict[str, Any] = {"index": raw.get("index"), "type": kind, "codec": raw.get("codec_name")}
        if kind == "audio":
            item["channels"] = raw.get("channels")
            item["sample_rate"] = number(raw.get("sample_rate"))
        if kind == "video":
            item["width"] = raw.get("width")
            item["height"] = raw.get("height")
        item["duration_seconds"] = number(raw.get("duration"))
        streams.append(item)
    fmt = metadata.get("format") or {}
    estimated = media_scan.scan(path).joined or audio_timeline.duration_is_estimate(
        (result.stderr or b"").decode("utf-8", errors="replace"))
    duration = None if estimated else number(fmt.get("duration"))
    if duration is None:
        durations = [] if estimated else [s["duration_seconds"] for s in streams if s["duration_seconds"]]
        duration = max(durations) if durations else None
        if duration is None and any(s["type"] == "audio" for s in streams):
            try:
                duration = _packet_duration(path)
            except (ValueError, RuntimeError):
                duration = None
    return {
        "container": fmt.get("format_name"),
        "duration_seconds": duration,
        "has_audio": any(s["type"] == "audio" for s in streams),
        "has_video": any(s["type"] == "video" for s in streams),
        "streams": streams,
    }
