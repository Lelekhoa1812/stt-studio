"""Defects found by QA against the real engine: damaged audio, kept recordings, shared model weights, odd input."""
import io
import json
import os
import random
import shutil
import subprocess
import threading
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from backend import app as app_module
from backend import audio_timeline, diarization, exporters
from backend.tests.test_api import mock_audio_tools
from backend.tests.test_transcript_features import Model, make, seed, upload, wait_done
from scripts import stt_cli as cli
from backend import job_store as _job_store, media as _media

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


@pytest.fixture()
def damaged_mp3(tmp_path):
    path = tmp_path / "damaged.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000", "-t", "30",
                    "-b:a", "64k", "-y", str(path)], check=True)
    data = bytearray(path.read_bytes())
    middle = len(data) // 2
    data[middle:middle + 600] = b"\x55" * 600
    path.write_bytes(data)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("part_seconds", [7200, 10])
def test_one_damaged_spot_does_not_cost_the_recording(monkeypatch, damaged_mp3, part_seconds):
    monkeypatch.setattr(app_module, "MAX_AUDIO_SECONDS", part_seconds)
    client, _ = make()
    job_id = client.post("/api/jobs", files={"file": ("talk.mp3", damaged_mp3.read_bytes(), "audio/mpeg")},
                         data={"model": "tiny"}).json()["id"]
    job = wait_done(client, job_id)
    assert job["status"] == "completed" and job["segments"]
    assert job["info"]["audio_damaged"] == audio_timeline.DAMAGED_MESSAGE


@needs_ffmpeg
def test_a_sound_recording_carries_no_damage_warning(tmp_path):
    path = tmp_path / "ok.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine", "-t", "1", "-y", str(path)], check=True)
    client, _ = make()
    job = wait_done(client, client.post("/api/jobs", files={"file": ("ok.wav", path.read_bytes(), "audio/wav")},
                                        data={"model": "tiny"}).json()["id"])
    assert job["status"] == "completed" and "audio_damaged" not in job["info"]


class Failing(Model):
    def transcribe(self, source, **kwargs):
        raise RuntimeError("the model broke")


class Paused(Model):
    """Reports lines, then waits, so a job can be cancelled or the server stopped while it runs."""

    def __init__(self, lines=1):
        super().__init__()
        self.lines, self.waiting, self.go = lines, threading.Event(), threading.Event()

    def transcribe(self, source, **kwargs):
        def rows():
            for n in range(self.lines):
                yield SimpleNamespace(start=n / 10, end=(n + 1) / 10, text=f"line {n}", avg_logprob=-0.1, no_speech_prob=0.0)
            self.waiting.set()
            self.go.wait(10)
            yield SimpleNamespace(start=0.9, end=1.0, text="last", avg_logprob=-0.1, no_speech_prob=0.0)
        return rows(), SimpleNamespace(language="en", language_probability=1.0, duration=1.0)


def test_a_failed_job_keeps_the_recording_it_was_asked_to_keep(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    client, _ = make(Failing())
    job = wait_done(client, upload(client, keep_audio="true").json()["id"])
    assert job["status"] == "failed" and job["has_audio"] is True
    assert client.get(f"/api/jobs/{job['id']}/audio").content == b"RIFF-audio"


def test_a_file_cancelled_while_queued_keeps_its_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    model = Paused()
    client, _ = make(model)
    batch = client.post("/api/batches", data={"model": "tiny", "keep_audio": "true"}, files=[
        ("files", (name, io.BytesIO(b"RIFF-audio"), "audio/wav")) for name in ("a.wav", "b.wav")]).json()
    assert model.waiting.wait(5)
    client.post(f"/api/batches/{batch['id']}/cancel")
    model.go.set()
    client.app.state.executor.shutdown(timeout=5)
    for job in batch["jobs"]:
        stored = client.get(f"/api/jobs/{job['id']}").json()
        assert stored["status"] == "cancelled" and stored["has_audio"] is True


def test_a_running_job_does_not_let_go_of_its_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    model = Paused()
    client, _ = make(model)
    job_id = upload(client, keep_audio="true").json()["id"]
    assert model.waiting.wait(5)
    assert client.delete(f"/api/jobs/{job_id}/audio").status_code == 409
    model.go.set()
    assert wait_done(client, job_id)["has_audio"] is True
    assert client.delete(f"/api/jobs/{job_id}/audio").status_code == 200


def test_stopping_the_server_keeps_every_line_already_shown_and_the_recording(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    monkeypatch.setattr(app_module, "SHUTDOWN_GRACE_SECONDS", 0.2)
    model = Paused(lines=6)
    with make(model)[0] as client:
        job_id = upload(client, keep_audio="true").json()["id"]
        assert model.waiting.wait(5)
        assert len(client.get(f"/api/jobs/{job_id}").json()["segments"]) == 6
    # The model never returned, as when a long part is being decoded, so only the shutdown itself could save these.
    with make()[0] as client:
        job = client.get(f"/api/jobs/{job_id}").json()
        assert job["status"] == "failed" and [row["text"] for row in job["segments"]] == [f"line {n}" for n in range(6)]
        assert client.get(f"/api/jobs/{job_id}/audio").content == b"RIFF-audio"
    model.go.set()


def _shared_model(cache, repository, blob, size):
    """The layout newer huggingface_hub versions write: weights once in blobs/, linked from each repository."""
    store = cache / "blobs" / blob[:2]
    store.mkdir(parents=True, exist_ok=True)
    (store / blob).write_bytes(b"x" * size)
    (store / f"{blob}.refs").write_text("")
    folder = cache / f"models--{repository.replace('/', '--')}"
    (folder / "blobs").mkdir(parents=True)
    (folder / "blobs" / "small").write_bytes(b"y" * 5)
    os.symlink(f"../../blobs/{blob[:2]}/{blob}", folder / "blobs" / "weights")
    snapshot = folder / "snapshots" / "rev"
    snapshot.mkdir(parents=True)
    os.symlink("../../blobs/weights", snapshot / "model.bin")
    return store / blob


def test_shared_weights_are_counted_and_deleted_once_nothing_uses_them(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "MODEL_CACHE", tmp_path)
    weights = _shared_model(tmp_path, "Systran/faster-whisper-tiny", "ab" * 32, 1000)
    _shared_model(tmp_path, "Systran/faster-whisper-small", "ab" * 32, 1000)
    client, _ = make()
    sizes = {m["id"]: m["sizeBytes"] for m in client.get("/api/models/cache").json()["models"]}
    assert sizes["tiny"] == sizes["small"] == 1005
    assert client.delete("/api/models/cache/tiny").json()["freedBytes"] == 5
    assert weights.exists()  # small still uses it
    assert client.delete("/api/models/cache/small").json()["freedBytes"] == 1005
    assert not weights.exists() and not weights.with_name(f"{weights.name}.refs").exists()


def test_a_link_out_of_the_cache_is_never_counted_or_deleted(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"mine")
    blobs = cache / "models--Systran--faster-whisper-tiny" / "blobs"
    blobs.mkdir(parents=True)
    os.symlink(outside, blobs / "weights")
    monkeypatch.setattr(app_module, "MODEL_CACHE", cache)
    client, _ = make()
    assert client.delete("/api/models/cache/tiny").json()["freedBytes"] == 0
    assert outside.read_bytes() == b"mine"


@pytest.mark.parametrize("body", ['{"segments": [{"start": NaN, "end": 1, "text": "x"}]}',
                                  '{"segments": [{"start": 0, "end": 1, "text": "\\ud800"}]}',
                                  '{"segments": [{"start": 0, "end": 1e308, "text": "x"}]}'])
def test_values_json_cannot_hold_are_refused_not_a_crash(data_dir, body):
    client, _ = make()
    seed(client)
    for method, path in (("PUT", "/api/jobs/job-1/segments"), ("POST", "/api/render")):
        reply = client.request(method, path, content=body if method == "PUT" else body[:-1] + ', "format": "txt"}',
                               headers={"Content-Type": "application/json"})
        assert reply.status_code == 422, reply.text
        assert json.loads(reply.text)["detail"]


def test_exports_survive_a_stored_time_no_clock_can_show():
    rows = [{"start": 0, "end": 1e308, "text": "lost"}, {"start": 0, "end": 1, "text": "hello"}]
    for fmt in exporters.EXPORT_FORMATS:
        assert exporters.render_bytes(rows, fmt, title="t")
    assert exporters.to_txt(rows) == "hello\n"


def _raised(error, cause=None):
    try:
        try:
            if cause:
                raise cause
        except Exception:
            raise error  # its implicit context is what the loader leaves
        raise error
    except Exception as exc:
        return exc


def test_a_model_that_cannot_be_downloaded_is_explained_in_plain_words():
    errors = pytest.importorskip("huggingface_hub.errors")

    def hub(kind):  # built without a real HTTP response, whose type differs between hub versions
        return kind.__new__(kind)

    offline = app_module._public_error(_raised(errors.LocalEntryNotFoundError("set 'HF_HUB_OFFLINE=0'")))
    assert "Check the internet connection" in offline and "HF_HUB" not in offline
    missing = app_module._public_error(_raised(errors.LocalEntryNotFoundError("no snapshot"), hub(errors.RepositoryNotFoundError)))
    assert "no public model with this name" in missing
    assert "licence" in app_module._public_error(_raised(hub(errors.GatedRepoError)))
    assert app_module._public_error(FileNotFoundError("audio is missing")) == "audio is missing"


def test_an_offset_too_large_for_the_database_is_refused(data_dir):
    client, _ = make()
    for path in ("/api/jobs", "/api/batches"):
        assert client.get(path, params={"offset": 2**63 - 1 + 1}).status_code == 422
        assert client.get(path, params={"offset": 2**63 - 1}).status_code == 422


def test_an_export_keeps_a_name_in_any_script(data_dir):
    client, _ = make()
    seed(client, filename="会議 Họp.wav")
    header = client.get("/api/jobs/job-1/export", params={"format": "srt"}).headers["content-disposition"]
    assert "filename*=UTF-8''%E4%BC%9A%E8%AD%B0%20H%E1%BB%8Dp.srt" in header
    assert header.isascii() and 'filename="' in header


# One second of tone every five seconds, so a line that moved is easy to see.
def _beeps(path, *options, seconds=60, keep="1"):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=16000:duration={seconds}",
                    "-af", f"volume='lt(mod(t,5),1)':eval=frame,aselect='{keep}'", *options, "-y", str(path)], check=True)
    return path


def _starts(pcm):
    loud = np.abs(pcm[:len(pcm) // 1600 * 1600]).reshape(-1, 1600).max(1) > 0.02
    return [n / 10 for n in range(1, len(loud)) if loud[n] and not loud[n - 1]]


def _damage(path, share=0.06):
    data = bytearray(path.read_bytes())
    start, size = int(len(data) * 0.4), int(len(data) * share)
    data[start:start + size] = random.Random(1).randbytes(size)
    path.write_bytes(data)
    return path


def _decoded(path, tmp_path):
    control, pcm = _job_store.JobControl(), tmp_path / "out.f32"
    _media._decode(_media._bounded_decode_command(path, pcm, 7200), path, pcm, 60, control, limit=7200)
    return np.fromfile(pcm, "f4"), control.audio_damaged


@needs_ffmpeg
@pytest.mark.parametrize("name", ["a.webm", "a.ogg", "a.m4a", "a.flac"])
def test_damage_is_reported_and_later_speech_keeps_its_time(tmp_path, name):
    options = ["-c:a", "libopus"] if name.endswith(("webm", "ogg")) else []
    path = _damage(_beeps(tmp_path / name, *options))
    pcm, damaged = _decoded(path, tmp_path)
    assert damaged
    late = [start for start in _starts(pcm) if start > 40]
    assert late and all(abs((start + 1) % 5 - 1) <= 0.15 for start in late), late
    wav = tmp_path / "speakers.wav"
    diarization._to_wav(path, wav)
    assert abs((wav.stat().st_size - 44) / 32000 - len(pcm) / 16000) < 0.05


@needs_ffmpeg
@pytest.mark.parametrize("name", ["a.webm", "a.ogg", "a.mp4"])
def test_a_paused_recording_is_not_called_damaged_and_keeps_its_times(tmp_path, name):
    options = ["-c:a", "aac"] if name.endswith("mp4") else ["-c:a", "libopus"]
    pcm, damaged = _decoded(_beeps(tmp_path / name, *options, keep="not(between(t,20,35))"), tmp_path)
    assert not damaged
    late = [start for start in _starts(pcm) if start > 36]
    assert late and all(abs((start + 1) % 5 - 1) <= 0.15 for start in late), late


@needs_ffmpeg
@pytest.mark.parametrize(("name", "stated_seconds"), [("a.mp3", 60), ("a.wav", 30)])  # as the length probe reads them
def test_a_recording_that_was_cut_off_says_so(tmp_path, name, stated_seconds):
    path = _beeps(tmp_path / name)
    data = path.read_bytes()
    path.write_bytes(data[:len(data) // 2 + 101])
    assert _decoded(path, tmp_path)[1]
    assert _in_parts(path, tmp_path, stated_seconds)[1]
    assert cli.extract_chunk(path, 0.0, None, tmp_path / "out.wav")


@needs_ffmpeg
@pytest.mark.parametrize("options", [["a.aac"], ["a.mp3", "-q:a", "6", "-write_xing", "0"]])
def test_a_file_without_a_length_is_read_to_its_end(tmp_path, options):
    path = _beeps(tmp_path / options[0], *options[1:])
    assert abs(_media._probe_audio_duration(path) - 60) < 0.5
    assert abs(app_module._ffprobe_media(path)["duration_seconds"] - 60) < 0.5
    assert abs(cli.probe_local(path)["duration"] - 60) < 0.5


@needs_ffmpeg
def test_a_video_longer_than_its_sound_is_not_called_damaged(monkeypatch, tmp_path):
    path = tmp_path / "a.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:rate=5", "-f", "lavfi", "-i", "sine",
                    "-t", "35", "-af", "atrim=0:8", "-c:v", "mpeg4", "-c:a", "aac", "-y", str(path)], check=True)
    monkeypatch.setattr(app_module, "MAX_AUDIO_SECONDS", 10)
    client, _ = make()
    job = wait_done(client, client.post("/api/jobs", files={"file": ("a.mp4", path.read_bytes(), "video/mp4")},
                                        data={"model": "tiny"}).json()["id"])
    assert job["status"] == "completed" and "audio_damaged" not in job["info"]


def test_a_queued_file_has_its_recording_on_disk_before_its_turn(monkeypatch, data_dir):
    mock_audio_tools(monkeypatch)
    model = Paused()
    client, _ = make(model)
    batch = client.post("/api/batches", files=[("files", (f"{n}.wav", b"audio", "audio/wav")) for n in "ab"],
                        data={"model": "tiny", "keep_audio": "true"}).json()
    assert model.waiting.wait(5)
    waiting = client.get(f"/api/batches/{batch['id']}").json()["jobs"][1]
    assert waiting["status"] == "queued"
    assert len(list((data_dir / "audio").iterdir())) == 2
    model.go.set()
    for job in batch["jobs"]:
        assert wait_done(client, job["id"])["has_audio"]


def _in_parts(path, tmp_path, seconds, part=20):
    pcm, sound, control = tmp_path / "part.f32", [], _job_store.JobControl()
    for start in range(0, seconds, part):
        length = min(part, seconds - start)
        _media._decode(_media._part_decode_command(path, pcm, start, length), path, pcm, 60, control,
                           start=start, limit=length)
        sound.append(np.fromfile(pcm, "f4"))
    return sound, control.audio_damaged


@needs_ffmpeg
@pytest.mark.parametrize(("name", "codec", "extra"), [("a.wav", "adpcm_ima_wav", 0), ("a.wav", "adpcm_ms", 0),
                                                      ("a.wav", "adpcm_ima_wav", 5000), ("a.w64", "adpcm_ima_wav", 0)])
def test_a_compressed_wav_is_read_to_its_end_in_parts(tmp_path, name, codec, extra):
    path = _beeps(tmp_path / name, "-c:a", codec)
    if extra:  # another chunk, whose text looks like a format header, before the real one
        data = path.read_bytes()
        path.write_bytes(data[:12] + b"junk" + extra.to_bytes(4, "little") + b"fmt \x10\0\0\0\1\0".ljust(extra, b"\0") + data[12:])
    whole, _ = _decoded(path, tmp_path)
    parts, damaged = _in_parts(path, tmp_path, 60)
    assert not damaged
    assert [round(len(part) / 16000) for part in parts] == [20, 20, 20]
    assert _starts(np.concatenate(parts)) == pytest.approx(_starts(whole), abs=0.1)
    cli_part = tmp_path / "part.wav"
    assert not cli.extract_chunk(path, 40.0, 20.0, cli_part)
    assert cli_part.stat().st_size / 32000 == pytest.approx(20, abs=0.1)


def _late_video(path, late, seconds=20):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=30", "-itsoffset",
                    str(late), "-f", "lavfi", "-i", f"sine=sample_rate=48000:duration={seconds}", "-c:v", "mpeg2video", "-c:a",
                    "mp2", *(["-mpegts_m2ts_mode", "1"] if path.suffix == ".m2ts" else []), "-y", str(path)], check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize(("name", "late"), [("a.ts", 7), ("a.ts", 9), ("a.m2ts", 4), ("a.mpg", 4), ("a.mpg", 9), ("a.mkv", 7)])
def test_a_video_whose_sound_starts_late_keeps_its_times(tmp_path, name, late):
    path = _late_video(tmp_path / name, late, seconds=30)  # the sound also ends after the picture
    seconds = _media._probe_audio_duration(path)
    assert seconds == pytest.approx(30 + late, abs=0.3)
    assert cli.probe_local(path)["duration"] == pytest.approx(30 + late, abs=0.3)
    pcm, damaged = _decoded(path, tmp_path)
    parts, parts_damaged = _in_parts(path, tmp_path, 30 + late)
    assert not damaged and not parts_damaged
    for sound in (pcm, np.concatenate(parts)):
        assert np.argmax(np.abs(sound) > 0.02) / 16000 == pytest.approx(late, abs=0.15)
        assert len(sound) / 16000 == pytest.approx(30 + late, abs=0.3)
    wav = tmp_path / "speakers.wav"
    diarization._to_wav(path, wav)
    assert (wav.stat().st_size - 44) / 32000 == pytest.approx(len(pcm) / 16000, abs=0.05)
    # The silence before the sound is found where the decoded sound has it.
    assert _media._silence_midpoints(path, seconds)[0] == pytest.approx(late / 2, abs=0.2)


@needs_ffmpeg
def test_the_main_audio_track_of_a_broadcast_file_is_the_one_heard(tmp_path):
    path = tmp_path / "two.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=10", "-f", "lavfi", "-i",
                    "anullsrc=channel_layout=mono:sample_rate=48000", "-f", "lavfi", "-i", "sine=sample_rate=48000:duration=10",
                    "-map", "0", "-map", "1", "-map", "2", "-t", "10", "-c:v", "mpeg2video", "-c:a", "mp2", "-ac:a:0", "1",
                    "-ac:a:1", "2", "-y", str(path)], check=True)
    pcm, _ = _decoded(path, tmp_path)
    assert np.abs(pcm).max() > 0.02


@needs_ffmpeg
def test_intact_files_that_ffmpeg_grumbles_about_are_not_called_damaged(monkeypatch, tmp_path):
    said, run = [], cli._run_tool
    monkeypatch.setattr(cli, "_run_tool", lambda *args, **options: said.append(run(*args, **options)) or said[-1])
    late = tmp_path / "late.mka"
    subprocess.run(["ffmpeg", "-v", "error", "-itsoffset", "7", "-f", "lavfi", "-i", "sine=duration=20", "-c:a", "libopus",
                    "-y", str(late)], check=True)
    piped = tmp_path / "piped.wav"
    piped.write_bytes(subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=20", "-f", "wav", "-"],
                                     check=True, capture_output=True).stdout)
    stand_in = tmp_path / "stand-in.wav"
    data = bytearray(piped.read_bytes())
    at = data.index(b"data") + 4
    data[at:at + 4] = b"\xff\xff\xff\x7f"
    stand_in.write_bytes(data)
    for path in (late, piped, stand_in):
        pcm, damaged = _decoded(path, tmp_path)
        assert not damaged and len(pcm) / 16000 >= 19.9
        assert not cli.extract_chunk(path, 0.0, None, tmp_path / "out.wav"), said[-1].stderr
        parts, damaged = _in_parts(path, tmp_path, 20, part=10)
        assert not damaged, [len(part) / 16000 for part in parts]
    disc = tmp_path / "disc.mpg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=60", "-f", "lavfi", "-i",
                    "sine=duration=60", "-c:v", "mpeg2video", "-c:a", "mp2", "-y", str(disc)], check=True)
    parts, damaged = _in_parts(disc, tmp_path, 60)
    assert not damaged and sum(map(len, parts)) / 16000 == pytest.approx(60, abs=0.3)
    broken = _damage(disc, 0.3)
    assert _in_parts(broken, tmp_path, 60)[1], "real damage in the same format is still reported"


def test_the_stray_line_ffmpeg_8_0_ends_an_opus_file_with_is_not_an_error():
    stray = "[opus @ 0x5635767be500] [error] Error parsing Opus packet header."
    assert not audio_timeline.errors(stray)
    assert audio_timeline.errors(f"{stray}\n{stray}")
    assert audio_timeline.errors(f"{stray}\n[matroska,webm @ 0x1] [error] Element exceeds containing master element")


def test_damage_that_moves_the_clock_of_a_program_stream_is_reported():
    log = "\n".join(["[info] Input #0, mpeg, from 'a.mpg':", "[info]   Duration: 00:02:30.00, start: 0.5, bitrate: 1 kb/s", "{}",
                     "[Parsed_astats_1 @ 0x1] [info] Number of samples: 2400340"])
    moved = "[aist#0:1/mp2 @ 0x1] [warning] timestamp discontinuity (stream id=448): -13471288, new offset= 13471288"
    assert audio_timeline.lost_audio(log.format(moved), 163.5)
    assert not audio_timeline.lost_audio(log.format(""), 163.5), "sound that only starts late is not damage"


@needs_ffmpeg
def test_sound_that_begins_before_the_picture_is_kept_in_the_first_part(tmp_path):
    path = tmp_path / "a.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-itsoffset", "6", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=25:duration=24",
                    "-f", "lavfi", "-i", "sine=sample_rate=48000:duration=30", "-c:v", "mpeg2video", "-c:a", "mp2", "-y",
                    str(path)], check=True)
    parts, damaged = _in_parts(path, tmp_path, 30)
    assert not damaged and [round(len(part) / 16000) for part in parts] == [20, 10]
    assert np.argmax(np.abs(parts[0]) > 0.02) / 16000 < 0.3


@needs_ffmpeg
def test_a_damaged_clock_cannot_stretch_a_part_over_the_next_one(monkeypatch, tmp_path):
    path, control = _beeps(tmp_path / "a.wav"), _job_store.JobControl()
    pcm, chunk = tmp_path / "part.f32", tmp_path / "part.wav"
    monkeypatch.setattr(audio_timeline, "seek_args", lambda *_: ([], []))  # as if ffmpeg had ignored the limit
    _media._decode(_media._part_decode_command(path, pcm, 0, 20), path, pcm, 60, control, limit=20)
    cli.extract_chunk(path, 0.0, 20.0, chunk)
    assert pcm.stat().st_size == 20 * 16000 * 4
    with wave.open(str(chunk)) as sound:
        assert sound.getnframes() == 20 * 16000
