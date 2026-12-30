"""The watcher's --tag, --keep-audio and --mark-unsure, against the same loopback server as test_watch_folder."""
import shutil
from types import SimpleNamespace

import pytest

from test_api import FakeModel
import test_watch_folder
from test_watch_folder import _folders, _get_json, _jobs, _make_media, _watcher, watch

pytestmark = test_watch_folder.pytestmark


class WordsModel(FakeModel):
    """Segments with word probabilities, which --mark-unsure reads."""

    def transcribe(self, source, **kwargs):
        rows, info = super().transcribe(source, **kwargs)
        doubted = SimpleNamespace(word=" hello", probability=0.1)
        return iter([SimpleNamespace(**{**vars(row), "words": [doubted]}) for row in rows]), info


def _run(watcher):
    watcher.cycle()
    watcher.cycle()


def test_a_long_file_tags_the_job_of_every_chunk(serve, tmp_path):  # noqa: F811
    live = serve()
    watch_dir, out_dir = _folders(tmp_path)
    shutil.copy(_make_media(tmp_path / "source.mp4", seconds=12), watch_dir / "talk.mp4")
    _run(_watcher(watch_dir, out_dir, "--chunk-seconds", "5", "--tag", "Meetings", "--tag", "Q3"))
    jobs = _jobs(live)
    assert len(jobs) > 1 and all(job["tags"] == ["Meetings", "Q3"] for job in jobs)
    assert (out_dir / "talk.txt").is_file()


def test_keep_audio_makes_one_job_with_its_recording(serve, tmp_path):  # noqa: F811
    live = serve(WordsModel())
    watch_dir, out_dir = _folders(tmp_path)
    shutil.copy(_make_media(tmp_path / "source.mp4", seconds=12), watch_dir / "talk.mp4")
    watcher = _watcher(watch_dir, out_dir, "--chunk-seconds", "5", "--keep-audio", "--mark-unsure")
    _run(watcher)
    [job] = _jobs(live)
    assert _get_json(live, f"/api/jobs/{job['id']}")["segments"][0]["unsure"] == ["hello"]
    assert _get_json(live, "/api/storage")["audio_files"] == 1


def test_a_tag_that_cannot_be_saved_still_leaves_the_transcript(serve, tmp_path, monkeypatch, capsys):  # noqa: F811
    serve()
    watch_dir, out_dir = _folders(tmp_path)
    shutil.copy(_make_media(tmp_path / "source.mp4", seconds=1), watch_dir / "talk.mp4")

    def refuse(*args, **kwargs):
        raise watch.stt_cli.CliError("no room")

    monkeypatch.setattr(watch.stt_cli, "put_json", refuse)
    _run(_watcher(watch_dir, out_dir, "--tag", "Meetings"))
    assert (out_dir / "talk.txt").is_file()
    assert "was not tagged: no room" in capsys.readouterr().err


@pytest.mark.parametrize("tag", ["  ", "x" * 41])
def test_a_tag_the_server_would_refuse_stops_at_startup(tmp_path, tag):
    with pytest.raises(SystemExit) as exit_info:
        watch.main([str(tmp_path), "--output-dir", str(tmp_path / "out"), "--tag", tag])
    assert exit_info.value.code == 2
