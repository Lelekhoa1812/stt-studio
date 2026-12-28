"""Regressions for confirmed defects: overwritten exports, restore clean-up, loose inputs, cue splitting,
translations left untranslated, speaker attribution and missing licence notices."""
# ruff: noqa: F811  (pytest fixtures imported from other test files)
import io
import json
import re
import tracemalloc
import zipfile
from pathlib import Path

import pytest

from backend import exporters, nim
from test_history_features import _zip, client, submit  # noqa: F401  (client is a fixture)
from test_stt_cli import _make_media, cli, server  # noqa: F401  (server is a fixture)

ROOT = Path(__file__).resolve().parents[2]
JOB = "11111111-1111-1111-1111-111111111111"
ROW = {"id": JOB, "status": "completed", "created_at": 1, "model": "tiny", "runtime": "faster-whisper",
       "compute_type": "int8", "audio_file": f"{JOB}.wav"}
MANIFEST = {"format": "stt-studio-backup", "version": 1, "jobs": [ROW]}


def restore(client, body):
    return client.post("/api/restore", files={"file": ("b.zip", body)})


# -- 1. CLI never replaces a file unasked

@pytest.mark.parametrize("flag", ["-o", "--output-dir"])
def test_transcribe_refuses_an_existing_file_before_transcribing(server, tmp_path, capsys, monkeypatch, flag):
    clip = tmp_path / "talk.mp4"
    _make_media(clip, 1)
    target = tmp_path / "talk.txt"
    target.write_text("keep me")
    argv = ["transcribe", str(clip), "--model", "tiny", flag, str(target if flag == "-o" else tmp_path)]
    ran = []
    real = cli.run_work_items
    monkeypatch.setattr(cli, "run_work_items", lambda *a: ran.append(1) or real(*a))
    assert cli.main(argv) == 1
    assert "--force" in capsys.readouterr().err and not ran and target.read_text() == "keep me"
    assert cli.main([*argv, "--force"]) == 0
    assert target.read_text() != "keep me"


@pytest.mark.parametrize("flag", ["-o", "--output-dir"])
def test_a_file_that_appears_while_transcribing_is_kept_and_the_result_goes_beside_it(
        server, tmp_path, capsys, monkeypatch, flag):
    clip = tmp_path / "talk.mp4"
    _make_media(clip, 1)
    target = tmp_path / "talk.txt"
    real = cli.run_work_items

    def slow(*args):
        results = real(*args)
        target.write_text("made meanwhile")
        return results

    monkeypatch.setattr(cli, "run_work_items", slow)
    assert cli.main(["transcribe", str(clip), "--model", "tiny", flag, str(target if flag == "-o" else tmp_path)]) == 0
    assert target.read_text() == "made meanwhile"
    assert (tmp_path / "talk-2.txt").read_text().strip()
    assert "talk-2.txt" in capsys.readouterr().err


@pytest.mark.parametrize("command", [["job", "export"], ["batch", "export"]])
def test_export_needs_force_to_replace_a_file(tmp_path, monkeypatch, command):
    calls = []
    monkeypatch.setattr(cli, "call", lambda *a, **k: calls.append(1) or b"new")
    target = tmp_path / "x.txt"
    target.write_text("keep me")
    assert cli.main([*command, "abc", "-o", str(target)]) == 1
    assert target.read_text() == "keep me" and not calls
    assert cli.main([*command, "abc", "-o", str(target), "--force"]) == 0
    assert target.read_bytes() == b"new"


# -- 2. restore

def test_a_vocabulary_failure_after_the_restore_keeps_the_restored_recordings(client, monkeypatch):
    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(client.app.state.store, "set_setting", broken)
    answer = restore(client, _zip(MANIFEST, [(f"audio/{JOB}.wav", b"sound")]))
    assert answer.status_code == 200 and answer.json()["recordings"] == 1
    assert client.get(f"/api/jobs/{JOB}/audio").content == b"sound"


def test_a_failed_restore_does_not_damage_or_delete_a_recording_already_on_disk(client, monkeypatch):
    root = client.app.state.audio.root
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{JOB}.wav").write_bytes(b"already here")

    def broken(*_):
        raise OSError("disk full")

    monkeypatch.setattr(client.app.state.store, "restore", broken)
    assert restore(client, _zip(MANIFEST, [(f"audio/{JOB}.wav", b"sound")])).status_code == 503
    assert (root / f"{JOB}.wav").is_file()
    assert [path.name for path in root.iterdir()] == [f"{JOB}.wav"]


def test_a_manifest_that_understates_its_size_is_not_unpacked_into_memory(client):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("history.json", b" " * (64 * 1024 * 1024))
    body = bytearray(buffer.getvalue())
    size = (64 * 1024 * 1024).to_bytes(4, "little")
    for at in [m.start() for m in re.finditer(re.escape(size), bytes(body))]:
        body[at:at + 4] = (100).to_bytes(4, "little")
    tracemalloc.start()
    try:
        assert restore(client, bytes(body)).status_code == 422
        assert tracemalloc.get_traced_memory()[1] < 32 * 1024 * 1024
    finally:
        tracemalloc.stop()


# -- 3 to 6. loose inputs

@pytest.mark.parametrize("value", [True, "7", 2.0])
def test_retention_takes_only_a_whole_number(client, value):
    assert client.put("/api/settings", json={"audio_retention_days": value}).status_code == 422
    assert client.get("/api/settings").json()["audio_retention_days"] is None


def test_speaker_names_lose_control_characters(client):
    job = submit(client)["id"]
    saved = client.put(f"/api/jobs/{job}/speaker-names", json={"names": {"Speaker 1": "An\x00n\x07a\n\x1bLee"}})
    assert saved.json()["speaker_names"] == {"Speaker 1": "Anna Lee"}
    patched = client.patch(f"/api/jobs/{job}/speaker-names", json={"names": {"Speaker 2": "\x00"}})
    assert patched.json()["speaker_names"] == {"Speaker 1": "Anna Lee"}
    rows = [{"start": 0, "end": 1, "text": "hi", "speaker": "Bo\x00b"}]
    assert client.put(f"/api/jobs/{job}/segments", json={"segments": rows}).status_code == 200
    assert client.get(f"/api/jobs/{job}").json()["segments"][0]["speaker"] == "Bob"


def test_deeply_nested_json_is_refused_not_a_server_error(client):
    body = '{"audio_retention_days": ' + "[" * 5000 + "]" * 5000 + "}"
    answer = client.put("/api/settings", content=body, headers={"Content-Type": "application/json"})
    assert answer.status_code == 422


@pytest.mark.parametrize("padding", [b" " * 5000, b"\xef\xbb\xbf" + b"\n" * (3 * 1024 * 1024)])
def test_padding_does_not_hide_a_playlist(client, padding):
    answer = client.post("/api/jobs", files={"file": ("a.wav", padding + b"#EXTM3U\n/etc/hosts\n")})
    assert answer.status_code == 422 and "playlist" in answer.json()["detail"]


# -- 7. subtitle cues

def test_no_cue_is_shorter_than_three_tenths_of_a_second():
    text = "We agreed to move the release to Thursday because the testers need two more days. " * 3 + "Yes."
    for length in (0.2, 0.5, 0.7, 1.0, 2.0, 3.1):
        blocks = exporters.to_srt([{"start": 5, "end": 5 + length, "text": text}]).strip().split("\n\n")
        times = [[float(t[6:].replace(",", ".")) for t in block.split("\n")[1].split(" --> ")] for block in blocks]
        assert all(end - start >= min(0.3, length) - 0.002 for start, end in times), (length, times)
        assert " ".join(line for block in blocks for line in block.split("\n")[2:]) == " ".join(text.split())


@pytest.mark.parametrize("name", ["Alexandra Montgomery-Fitzgerald 山田太郎 from the Finance Team", "Ann " * 25])
def test_a_long_speaker_name_never_makes_a_cue_on_its_own(name):
    srt = exporters.to_srt([{"start": 0, "end": 6, "speaker": name.strip(), "text": "We will ship on Thursday."}])
    first = "".join(srt.split("\n\n")[0].split("\n")[2:])
    assert "We" in first.replace(" ", "") and first.startswith(name.split()[0])


# -- 8. translation

def translator(monkeypatch, replies):
    used = []

    def fake(key, messages, model=None, **_):
        used.append(model)
        lines = re.findall(r"^<<(\d+)>> (.*)$", messages[1]["content"], re.MULTILINE)
        return "\n".join(f"<<{n}>> {replies(model, text)}" for n, text in lines)

    monkeypatch.setattr(nim, "send_chat", fake)
    return used


SPOKEN = ["we will meet again tomorrow morning", "OK", "42", "Priya Sharma", "the budget is ready for review"]


@pytest.mark.parametrize("language", ["Japanese", "French"])
def test_a_reply_left_in_the_source_language_moves_to_the_next_model(monkeypatch, language):
    good = "明日また会います" if language == "Japanese" else "on se revoit demain"
    used = translator(monkeypatch, lambda model, text: text if model == nim.MODEL_ID or " " not in text else good)
    texts, model, _usage = nim.translate(SPOKEN, language, [("K", "x")])
    assert model == nim.FALLBACK_MODEL_IDS[0] and used == [nim.MODEL_ID, model] and texts[0] == good


def test_a_translation_no_model_can_do_fails_plainly(monkeypatch):
    translator(monkeypatch, lambda _model, text: f"Translated: {text}")
    with pytest.raises(nim.NimRequestError, match="Japanese"):
        nim.translate(SPOKEN, "Japanese", [("K", "x")])


def test_short_lines_names_and_same_language_text_may_stay_as_they_are(monkeypatch):
    translator(monkeypatch, lambda _model, text: text)
    for language in ("Japanese", "French"):
        lines = ["OK", "Priya Sharma", "42", "Thanks"]
        assert nim.translate(lines, language, [("K", "x")])[0] == lines
    assert nim.translate(SPOKEN, "English", [("K", "x")], source="English")[0] == SPOKEN


# -- 9. grounded attribution

def segment(speaker, text, start=0):
    return {"start": start, "end": start + 1, "speaker": speaker, "text": text}


def check(segments, item, mode):
    return nim.verify_item(item, nim.cited_transcript(segments)[0], mode)


def test_a_quote_across_speakers_is_credited_to_who_said_it():
    segments = [segment("Speaker 1", "Right."), segment("Speaker 2", "We should ship", 1),
                segment("Speaker 3", "on Friday after the final review", 2)]
    out = check(segments, {"statement": "s", "segment_ids": [0, 1, 2],
                           "quote": "We should ship on Friday after the final review"}, "summary_cited")
    assert (out["segment_id"], out["start"], out["speaker"]) == (1, 1, "Speaker 3")
    assert out["speakers"] == ["Speaker 2", "Speaker 3"]


def name_item(label, quote, ids):
    return {"label": label, "name": "Aisha", "quote": quote, "segment_ids": ids}


def test_a_name_needs_evidence_that_fits_the_label():
    segments = [segment("Speaker 1", "Aisha, can you send the report?"), segment("Speaker 2", "Sure, today."),
                segment("Speaker 3", "I saw Aisha yesterday."), segment("Speaker 1", "Good.")]
    address = "Aisha, can you send the report"
    assert check(segments, name_item("Speaker 2", address, [0]), "speaker_names")
    assert check(segments, name_item("Speaker 3", address, [0]), "speaker_names") is None
    assert check(segments, name_item("Speaker 1", address, [0]), "speaker_names") is None
    mention = "I saw Aisha yesterday"
    assert check(segments, name_item("Speaker 1", mention, [2]), "speaker_names") is None
    assert check(segments, name_item("Speaker 3", mention, [2]), "speaker_names") is None
    intro = [segment("Speaker 1", "Hello, my name is Aisha.")]
    assert check(intro, name_item("Speaker 1", "my name is Aisha", [0]), "speaker_names")


# -- 10. licence notices

def test_licence_notices_ship_with_the_web_app():
    notices = (ROOT / "frontend/public/THIRD_PARTY_LICENSES.txt").read_text(encoding="utf-8")
    for name in [*json.loads((ROOT / "frontend/package.json").read_text())["dependencies"], "scheduler"]:
        assert re.search(rf"^{re.escape(name)} \d", notices, re.MULTILINE), name


def test_lines_already_in_the_target_language_may_stay_as_they_are():
    from backend import nim
    japanese = ["今日は配送の予定を確認します。", "倉庫の在庫が二つ足りません。", "昼までに業者へ電話します。"]
    english = "We will review the delivery schedule today."
    reply = "\n".join(f"<<{n}>> {line}" for n, line in enumerate(japanese + ["今日は配送予定を確認します。"], 1))
    nim._check_translation(japanese + [english], reply, "Japanese", False)
    with pytest.raises(nim.NimRequestError):  # Chinese kept as it was is not Japanese
        chinese = ["今天我们要检查交货时间表。"] * 3
        nim._check_translation(chinese, "\n".join(f"<<{n}>> {line}" for n, line in enumerate(chinese, 1)), "Japanese", False)
