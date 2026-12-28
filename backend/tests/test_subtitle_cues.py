import re

from backend import exporters

LONG = ("We agreed to move the release to Thursday because the testers need two more days "
        "to check the export formats on a phone and on the oldest laptop we support.")


def _cues(srt):
    return [block.split("\n") for block in srt.strip().split("\n\n")]


def test_a_short_segment_is_left_exactly_as_it_was():
    assert exporters.to_srt([{"start": 0, "end": 2, "text": "two  spaces stay"}]) == (
        "1\n00:00:00,000 --> 00:00:02,000\ntwo  spaces stay\n")


def test_approximate_times_keep_one_cue_for_the_whole_piece():
    cues = _cues(exporters.to_srt([{"start": 0.096, "end": 8.0, "text": LONG}], approximate_times=True))
    assert len(cues) == 1
    assert cues[0][1] == "00:00:00,096 --> 00:00:08,000"
    assert " ".join(cues[0][2:]) == LONG


def test_a_long_segment_becomes_numbered_cues_of_two_short_lines_that_share_its_time():
    cues = _cues(exporters.to_srt([{"start": 10, "end": 20, "text": LONG}, {"start": 21, "end": 22, "text": "Done."}]))
    assert [cue[0] for cue in cues] == [str(n + 1) for n in range(len(cues))]
    body = [cue for cue in cues[:-1]]
    assert len(body) == 2 and all(1 <= len(cue) - 2 <= 2 and all(len(line) <= 42 for line in cue[2:]) for cue in body)
    assert " ".join(line for cue in body for line in cue[2:]) == LONG
    times = [cue[1].split(" --> ") for cue in body]
    assert times[0][0] == "00:00:10,000" and times[-1][1] == "00:00:20,000" and times[0][1] == times[1][0]
    assert cues[-1][2] == "Done."


def test_vtt_keeps_the_voice_on_every_cue_and_escapes_each_line():
    vtt = exporters.to_vtt([{"start": 0, "end": 8, "speaker": "A & B", "text": LONG.replace("phone", "<phone>")}])
    cues = vtt.split("\n\n")[1:]
    assert len(cues) == 2 and all(re.search(r"\n<v A &amp; B>[^\n]+(\n[^\n]+)?</v>\n?$", cue) for cue in cues)
    assert "&lt;phone&gt;" in vtt


def test_unspaced_scripts_are_cut_and_long_words_are_not():
    japanese = "今日はリリースの日程を確認します。" * 4
    lines = [line for cue in _cues(exporters.to_srt([{"start": 0, "end": 9, "text": japanese}])) for line in cue[2:]]
    assert all(len(line) <= 21 for line in lines) and "".join(lines) == japanese
    link = "https://example.com/" + "a" * 60
    assert link in exporters.to_srt([{"start": 0, "end": 2, "text": f"See {link} now"}]).split("\n")


def test_a_segment_without_a_length_keeps_two_lines_a_cue_at_the_same_times():
    cues = _cues(exporters.to_srt([{"start": 3, "end": 3, "text": LONG}]))
    assert len(cues) == 2 and {cue[1] for cue in cues} == {"00:00:03,000 --> 00:00:03,000"}
    assert all(len(cue) <= 4 for cue in cues) and " ".join(line for cue in cues for line in cue[2:]) == LONG


def test_a_few_leftover_words_do_not_get_a_cue_of_their_own():
    text = ("Good morning everyone, the release is planned for Friday afternoon, Priya will update the")
    cues = _cues(exporters.to_srt([{"start": 0, "end": 4.76, "text": text}]))
    assert len(cues) == 2 and len(" ".join(cues[-1][2:])) >= 21
    assert " ".join(line for cue in cues for line in cue[2:]) == text
