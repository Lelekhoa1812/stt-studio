"""A harder speech set for ranking the local transcription models (Q2).

Ten clips in meeting-style speech, rendered by macOS `say` in six English accents, some of them fast. The references
are written the way a transcript reads: "4,200", "9:30", "Q3", so a number written two ways is not counted as an error.

Run: `STT_STUDIO_REAL_WHISPER=1 python -m evaluation.speech_set --report docs/reports/speech-set-2026-12-30.md`
This downloads the models that are not yet in `models/`, and it is slow: every model runs on every clip.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from evaluation.wer import compare, tokenize

CLIPS: list[dict[str, Any]] = [
    {"id": "budget-names", "title": "Names, money and a date", "voice": "Samantha", "rate": 180,
     "text": "Priya Raghunathan will send the Q3 budget to Mateo Ortiz by Friday, and the vendor invoices for Hanoi Clinic "
             "follow on 14 March."},
    {"id": "migration-acronyms", "title": "Technical terms, UK voice", "voice": "Daniel", "rate": 175,
     "text": "Thanks everyone. The migration to PostgreSQL 16 went live on Tuesday, but the OAuth callback still fails "
             "for users on Safari."},
    {"id": "spend-numbers", "title": "Amounts written as digits, Australian voice", "voice": "Karen", "rate": 175,
     "text": "We spent 4,200 dollars on three vendors for the Hanoi pilot, and the new target for the whole region is "
             "18,500 dollars by June, so Karen needs the invoices before the board pack goes out."},
    {"id": "compliance-irish", "title": "Acronyms, Irish voice", "voice": "Moira", "rate": 170,
     "text": "Can someone check the GDPR retention policy before the audit? I think Siobhan has the spreadsheet with the "
             "Kubernetes cluster costs."},
    {"id": "office-indian", "title": "Places and a Wi-Fi name, Indian voice", "voice": "Rishi", "rate": 175,
     "text": "The Wi-Fi in the Bangalore office dropped during the demo, so Aanya will retest the speech pipeline on the "
             "backup line tomorrow morning."},
    {"id": "pricing-south-african", "title": "Vietnamese and Kenyan names, South African voice", "voice": "Tessa",
     "rate": 175,
     "text": "Linh, Dmitri and Kwame reviewed the pricing sheet, and the discount for the Nairobi team drops from 15 "
             "percent to 10 percent."},
    {"id": "action-items-fast", "title": "Action items, fast", "voice": "Samantha", "rate": 280,
     "text": "Action items: Anika books the room, Joaquin updates the roadmap, and Mei Lin sends the notes to the Lisbon "
             "group before noon on Monday."},
    {"id": "latency-fast", "title": "Metrics and units, fast", "voice": "Daniel", "rate": 260,
     "text": "Quick update: the API latency is down to 240 milliseconds, but the p99 is still around 1.8 seconds on the "
             "reporting endpoint."},
    {"id": "meeting-logistics", "title": "Times, room and dial-in codes", "voice": "Karen", "rate": 170,
     "text": "The call starts at 9:30 on 12 May, the room is Level 4 Bay B, and the dial-in code is 4471 with the "
             "passcode 0829."},
    {"id": "release-gates-fast", "title": "Surnames and release gates, fast Indian voice", "voice": "Rishi", "rate": 270,
     "text": "Nguyen, Okonkwo and Fitzgerald all agreed: no release until the diarizer pin, the FFmpeg check and the lock "
             "file are merged."},
]

# The same five local models as the WER tests, through the product's own transcription path.
MODELS: dict[str, dict[str, Any]] = {
    "small": {"model": "small"},
    "large-v3": {"model": "large-v3"},
    "large-v3-turbo": {"model": "large-v3-turbo"},
    "parakeet": {"model": "mlx-community/parakeet-tdt-0.6b-v3", "compute_type": "native", "language": None,
                 "runtime": "mlx-audio"},
    "qwen": {"model": "mlx-community/Qwen3-ASR-0.6B-8bit", "compute_type": "native", "language": "en",
             "runtime": "mlx-audio"},
}


def clip_file(clip: dict[str, Any], directory: Path) -> Path:
    """Where a clip's WAV lives. The name carries a hash of its voice, rate and text, so an edited clip is re-rendered."""
    digest = hashlib.sha256(json.dumps([clip["voice"], clip["rate"], clip["text"]], ensure_ascii=False).encode()).hexdigest()
    return directory / f"{clip['id']}-{digest[:12]}.wav"


def render_clip(clip: dict[str, Any], directory: Path) -> Path:
    """The clip as 16 kHz mono WAV, rendered once per text, voice and rate, then reused."""
    target = clip_file(clip, directory)
    if target.exists():
        return target
    directory.mkdir(parents=True, exist_ok=True)
    aiff = target.with_suffix(".aiff")
    subprocess.run(["say", "-v", clip["voice"], "-r", str(clip["rate"]), "-o", str(aiff), clip["text"]], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(aiff), "-ac", "1", "-ar", "16000", str(target)],
                   check=True)
    aiff.unlink()
    return target


def clip_differences(reference: str, hypothesis: str) -> list[tuple[str, str, str]]:
    """The word-level differences: (kind, what the reference says, what the model wrote). Empty means identical."""
    ref, hyp = tokenize(reference), tokenize(hypothesis)
    matcher = difflib.SequenceMatcher(a=ref, b=hyp, autojunk=False)
    return [(tag, " ".join(ref[i1:i2]), " ".join(hyp[j1:j2]))
            for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]


_UNITS = {w: n for n, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen".split())}
_TENS = {w: n * 10 for n, w in enumerate(
    "x x twenty thirty forty fifty sixty seventy eighty ninety".split()) if n >= 2}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1000000}
_NUMBER_WORDS = set(_UNITS) | set(_TENS) | set(_SCALES)
_TRAILING = ".,;:!?"


def _core(token: str) -> str:
    return token.lower().strip(_TRAILING + "\"'()")


def _value(words: list[str]) -> int:
    total = current = 0
    for word in words:
        if word in _UNITS:
            current += _UNITS[word]
        elif word in _TENS:
            current += _TENS[word]
        elif word == "hundred":
            current = (current or 1) * 100
        else:
            total += (current or 1) * _SCALES[word]
            current = 0
    return total + current


_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_THE_DAY_OF = re.compile(rf"\bthe (\d+) of ({_MONTHS})\b", re.IGNORECASE)
_MONTH_DAY = re.compile(rf"\b({_MONTHS}) (\d{{1,2}})\b", re.IGNORECASE)


def normalize_format(text: str) -> str:
    """Spoken numbers as digits, so "fifteen percent" and "15%" are the same content. A reply that spells a number and a
    reference that writes it are not a transcription error. Ordinals lose their suffix; "percent" and "%" are dropped."""
    tokens = text.replace("$", "").split()
    out: list[str] = []
    i = 0
    while i < len(tokens):
        core = _core(tokens[i])
        if core in ("percent", "dollars", "dollar"):  # dropped, but a full stop or comma after it stays
            tail = tokens[i][len(tokens[i].rstrip(_TRAILING)):]
            if tail and out:
                out[-1] += tail
            i += 1
            continue
        if core in _NUMBER_WORDS:
            run: list[str] = []
            j = i
            while j < len(tokens):
                word = _core(tokens[j])
                if word in _NUMBER_WORDS:
                    run.append(word)
                elif word == "and" and run and run[-1] in _SCALES and j + 1 < len(tokens) and _core(tokens[j + 1]) in _NUMBER_WORDS:
                    pass
                else:
                    break
                j += 1
            value = str(_value(run))
            tail = tokens[j - 1][len(tokens[j - 1].rstrip(_TRAILING)):]
            if j + 1 < len(tokens) and _core(tokens[j]) == "point" and _core(tokens[j + 1]) in _UNITS:
                k = j + 1
                digits = ""
                while k < len(tokens) and _core(tokens[k]) in _UNITS and _UNITS[_core(tokens[k])] < 10:
                    digits += str(_UNITS[_core(tokens[k])])
                    k += 1
                if digits:
                    value += "." + digits
                    tail = tokens[k - 1][len(tokens[k - 1].rstrip(_TRAILING)):]
                    j = k
            out.append(value + tail)
            i = j
            continue
        ordinal = re.fullmatch(r"(\d+)(?:st|nd|rd|th)([.,;:!?]*)", tokens[i], re.IGNORECASE)
        if ordinal:
            out.append(ordinal.group(1) + ordinal.group(2))
        else:
            cleaned = tokens[i].replace("%", "")
            if cleaned:
                out.append(cleaned)
        i += 1
    joined = " ".join(out)
    joined = _THE_DAY_OF.sub(r"\1 \2", joined)
    return _MONTH_DAY.sub(r"\2 \1", joined)


# Disfluencies Whisper omits by design (clean verbatim). Ignoring them on both sides measures content, not style.
FILLERS = ("um", "uh", "er", "erm", "ah", "hmm", "mm", "mhm")
_FILLER_RE = re.compile(r"\b(?:" + "|".join(FILLERS) + r")\b[,.;:!?]?", re.IGNORECASE)


def drop_fillers(text: str) -> str:
    """The text without disfluencies such as um and uh, on both the reference and the hypothesis."""
    return " ".join(_FILLER_RE.sub(" ", text).split())


def score_model(clips: dict[str, dict[str, str]], normalise: bool = False,
                ignore_fillers: bool = False) -> dict[str, Any]:
    """Pool the errors of every clip: the WER of the whole set, not the average of clip WERs."""
    errors = reference_words = 0
    for pair in clips.values():
        reference, hypothesis = pair["reference"], pair["hypothesis"]
        if normalise:
            reference, hypothesis = normalize_format(reference), normalize_format(hypothesis)
        if ignore_fillers:
            reference, hypothesis = drop_fillers(reference), drop_fillers(hypothesis)
        result = compare(reference, hypothesis)
        errors += result.errors
        reference_words += result.reference_words
    return {"errors": errors, "reference_words": reference_words,
            "wer": errors / reference_words if reference_words else None}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_report(per_model: dict[str, dict[str, Any]], clip_titles: dict[str, str], *,
                  models: str = "local models") -> str:
    """A Markdown report: one row per model with both scores, then each clip's differences for each model (numbers
    normalised, so only content differences are listed)."""
    lines = [f"# Speech set: {models} on the same ten clips", "",
             "| Model | WER as written | WER, numbers normalised | WER, numbers normalised, fillers ignored | Errors / words (normalised) |",
             "| --- | --- | --- | --- | --- |"]
    for name, data in per_model.items():
        raw = score_model(data["clips"])
        normal = score_model(data["clips"], normalise=True)
        content = score_model(data["clips"], normalise=True, ignore_fillers=True)
        lines.append(f"| {name} | {_pct(raw['wer'])} | {_pct(normal['wer'])} | {_pct(content['wer'])} | "
                     f"{normal['errors']} / {normal['reference_words']} |")
    lines += ["", "## Differences per clip (numbers normalised)", ""]
    clip_ids = list(dict.fromkeys(clip_id for data in per_model.values() for clip_id in data["clips"]))
    for clip_id in clip_ids:
        lines += [f"### {clip_titles.get(clip_id, clip_id)} (`{clip_id}`)", ""]
        for name, data in per_model.items():
            pair = data["clips"].get(clip_id)
            if pair is None:
                continue
            diffs = clip_differences(normalize_format(pair["reference"]), normalize_format(pair["hypothesis"]))
            text = "; ".join(f"{ref or '(nothing)'} -> {hyp or '(nothing)'}" for _kind, ref, hyp in diffs) or "none"
            lines.append(f"- {name}: {text}")
        lines.append("")
    return "\n".join(lines)


# Names and terms from the references. A real user would list the names they expect, so this is an upper bound on
# what the hint can recover: the list is written from the answers, not guessed in advance.
HINT_TERMS: tuple[str, ...] = ("Raghunathan", "Linh", "Dmitri", "Aanya", "Mei Lin", "Nguyen", "Okonkwo", "Siobhan",
                               "Kubernetes", "PostgreSQL", "OAuth", "ffmpeg", "diarizer", "p99")


def hosted_models() -> dict[str, dict[str, Any]]:
    """The FreeRouter-hosted models. A language is also tried where the adapter passes it on (ElevenLabs only)."""
    from backend import cloud_speech

    entries: dict[str, dict[str, Any]] = {}
    for hosted in cloud_speech.HOSTED_MODELS:
        base = {"model": hosted["id"], "compute_type": "native", "language": None, "runtime": cloud_speech.RUNTIME_ID}
        name = hosted["id"].split("/")[0]
        entries[name] = base
        if hosted.get("capabilities", {}).get("languageHint"):
            entries[f"{name}-en"] = base | {"language": "en"}
    return entries


def hint_prompt(model: dict[str, Any], terms: tuple[str, ...] = HINT_TERMS) -> str | None:
    """The prompt the product would send for this model: the saved terms, when the model accepts a prompt."""
    from backend.model_catalog import accepts_prompt
    from backend.request_checks import MAX_INITIAL_PROMPT_CHARS
    from backend.vocabulary import Vocabulary, hint

    options = {"runtime": "faster-whisper"} | model
    if not accepts_prompt(options["model"], options["runtime"]):
        return None
    return hint(Vocabulary(terms=list(terms)), None, MAX_INITIAL_PROMPT_CHARS)


def decode_control(*, batched: bool) -> Any:
    """The product's job control for this run: batched=True asks for faster-whisper's batched pipeline."""
    from backend.job_store import JobControl

    control = JobControl()
    control.batched = batched
    return control


def transcribe(model: dict[str, Any], wav: Path, prompt: str | None = None, *, batched: bool = False) -> str:
    """One clip through the product path, the same call the WER tests make."""
    from backend.app import ModelManager

    options = {"compute_type": "int8", "language": "en", "runtime": "faster-whisper"} | model
    rows, _info = ModelManager().transcribe(
        wav, model=options["model"], compute_type=options["compute_type"], language=options["language"],
        beam_size=5, vad_filter=True, initial_prompt=prompt, runtime=options["runtime"],
        control=decode_control(batched=batched) if batched else None)
    return " ".join(str(row.get("text") or "").strip() for row in rows).strip()


LONG_ID = "long-meeting"


def long_reference(*, reverse: bool = False) -> str:
    """Every clip's words, in the order the joined recording plays them."""
    clips = list(reversed(CLIPS)) if reverse else CLIPS
    return " ".join(clip["text"] for clip in clips)


def join_wavs(parts: list[Path], out: Path, gap_seconds: float = 1.0) -> Path:
    """Join WAV files of one format with a silent gap between them, so one recording spans several decoding windows."""
    import wave

    readers = [wave.open(str(part), "rb") for part in parts]
    try:
        first = readers[0]
        params = (first.getnchannels(), first.getsampwidth(), first.getframerate())
        if any((r.getnchannels(), r.getsampwidth(), r.getframerate()) != params for r in readers):
            raise ValueError("all parts must share channels, sample width and rate")
        channels, width, rate = params
        silence = b"\x00" * int(rate * gap_seconds) * width * channels
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as writer:
            writer.setnchannels(channels)
            writer.setsampwidth(width)
            writer.setframerate(rate)
            for index, reader in enumerate(readers):
                if index:
                    writer.writeframes(silence)
                writer.writeframes(reader.readframes(reader.getnframes()))
    finally:
        for reader in readers:
            reader.close()
    return out


def long_clip(directory: Path, *, reverse: bool = False) -> Path:
    """All ten clips joined into one recording, rendered from the same cached parts."""
    clips = list(reversed(CLIPS)) if reverse else CLIPS
    parts = [render_clip(clip, directory) for clip in clips]
    return join_wavs(parts, directory / f"{LONG_ID}{'-reversed' if reverse else ''}.wav")


def _wav_float32(path: Path) -> Any:
    """16-bit mono WAV samples as float32 in [-1, 1), the scaling ffmpeg uses for the product's decode."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as reader:
        frames = reader.readframes(reader.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_direct(model: dict[str, Any], wav: Path, *, condition_on_previous_text: bool,
                      factory: Any = None) -> str:
    """The product's model loader and beam size, with one decoding option set directly. For experiments only:
    the product path does not expose condition_on_previous_text."""
    if factory is None:
        from backend.runtimes import _model_factory as factory
    options = {"compute_type": "int8"} | model
    instance = factory(options["model"], options["compute_type"])
    segments, _info = instance.transcribe(_wav_float32(wav), language="en", beam_size=5, vad_filter=True,
                                          condition_on_previous_text=condition_on_previous_text)
    return " ".join(segment.text.strip() for segment in segments).strip()


def uncovered_spans(speech: list[tuple[float, float]], segments: list[tuple[float, float]],
                    min_cover: float = 0.5) -> list[tuple[float, float]]:
    """Speech spans where less than min_cover of the span lies inside a transcript segment."""
    gaps = []
    for start, end in speech:
        covered = sum(max(0.0, min(end, seg_end) - max(start, seg_start)) for seg_start, seg_end in segments)
        if covered < min_cover * (end - start):
            gaps.append((start, end))
    return gaps


def splice(base: list[tuple[float, float, str]], recovered: list[tuple[float, float, str]]) -> str:
    """The transcript text with recovered segments placed by their start time."""
    ordered = sorted(base + recovered, key=lambda seg: seg[0])
    return " ".join(text.strip() for _start, _end, text in ordered if text.strip())


def _segments(instance: Any, audio: Any, *, condition: bool, offset: float = 0.0,
              prompt_reset: float | None = None, skip_gate: bool = True) -> list[tuple[float, float, str]]:
    """Segments from one decode of the audio, times shifted by offset seconds."""
    decoded, _info = instance.transcribe(audio, language="en", beam_size=5, vad_filter=True,
                                         condition_on_previous_text=condition,
                                         **({} if prompt_reset is None else {"prompt_reset_on_temperature": prompt_reset}),
                                         # None stops faster-whisper dropping a whole window it judges to be silence
                                         **({} if skip_gate else {"no_speech_threshold": None}))
    return [(seg.start + offset, seg.end + offset, seg.text) for seg in decoded]


def coverage_run(model: dict[str, Any], wav: Path, *, factory: Any = None) -> tuple[str, str, list[tuple[float, float]]]:
    """The sequential transcript, and the same transcript with each uncovered speech span decoded again on its own.
    Returns (baseline text, recovered text, the spans that were decoded again)."""
    from backend.transcript_checks import _speech_spans

    if factory is None:
        from backend.runtimes import _model_factory as factory
    options = {"compute_type": "int8"} | model
    instance = factory(options["model"], options["compute_type"])
    audio = _wav_float32(wav)
    base = _segments(instance, audio, condition=True)
    gaps = uncovered_spans(_speech_spans(audio), [(start, end) for start, end, _text in base])
    rate = 16000
    recovered: list[tuple[float, float, str]] = []
    for start, end in gaps:
        lo = max(0, int((start - 0.5) * rate))
        hi = min(len(audio), int((end + 0.5) * rate))
        recovered += _segments(instance, audio[lo:hi], condition=False, offset=lo / rate)
    baseline = splice(base, [])
    return baseline, splice(base, recovered), gaps


def _run_conditioning(workdir: Path, args: argparse.Namespace) -> int:
    """Both recordings, two faster-whisper models, previous-text conditioning on (control) and off."""
    per_model: dict[str, dict[str, Any]] = {}
    titles: dict[str, str] = {}
    for reverse in (False, True):
        wav = long_clip(workdir, reverse=reverse)
        recording = f"{LONG_ID}-reversed" if reverse else LONG_ID
        titles[recording] = "All ten clips, reversed order" if reverse else "All ten clips in order"
        for name in ("small", "large-v3-turbo"):
            for conditioned in (True, False):
                label = f"{'reversed' if reverse else 'forward'} {name} conditioning-{'on' if conditioned else 'off'}"
                started = time.monotonic()
                hypothesis = transcribe_direct(MODELS[name], wav, condition_on_previous_text=conditioned)
                seconds = round(time.monotonic() - started, 1)
                per_model[label] = {"clips": {recording: {"reference": long_reference(reverse=reverse),
                                                          "hypothesis": hypothesis}}, "seconds": seconds}
                print(f"{label}: normalised {_pct(score_model(per_model[label]['clips'], normalise=True)['wer'])}"
                      f" in {seconds} s", flush=True)
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


def _run_long(workdir: Path, args: argparse.Namespace) -> int:
    """Decode the joined recording with and without the batched pipeline, for each faster-whisper model."""
    wav = long_clip(workdir, reverse=args.reverse)
    long_id = f"{LONG_ID}-reversed" if args.reverse else LONG_ID
    per_model: dict[str, dict[str, Any]] = {}
    for name, model in MODELS.items():
        if model.get("runtime", "faster-whisper") != "faster-whisper":
            continue
        for mode, batched in (("sequential", False), ("batched", True)):
            started = time.monotonic()
            hypothesis = transcribe(model, wav, None, batched=batched)
            seconds = round(time.monotonic() - started, 1)
            per_model[f"{name} {mode}"] = {
                "clips": {long_id: {"reference": long_reference(reverse=args.reverse), "hypothesis": hypothesis}},
                "seconds": seconds}
            print(f"{name} {mode}: normalised {_pct(score_model(per_model[f'{name} {mode}']['clips'], normalise=True)['wer'])}"
                  f" in {seconds} s", flush=True)
    titles = {long_id: "All ten clips, reversed order, one recording" if args.reverse
              else "All ten clips in order, one recording"}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


def choose_per_speech_unit(speech: list[tuple[float, float]], sequential: list[tuple[float, float, str]],
                           batched: list[tuple[float, float, str]]) -> str:
    """For each VAD speech unit, the decode with more words in it; a tie keeps sequential. Text outside speech is dropped."""
    def inside(segments: list[tuple[float, float, str]], start: float, end: float) -> list[tuple[float, float, str]]:
        return [seg for seg in segments if start <= (seg[0] + seg[1]) / 2 < end]

    def words(segments: list[tuple[float, float, str]]) -> int:
        return sum(len(text.split()) for _start, _end, text in segments)

    chosen: list[tuple[float, float, str]] = []
    for start, end in sorted(speech):
        seq_in, bat_in = inside(sequential, start, end), inside(batched, start, end)
        chosen += bat_in if words(bat_in) > words(seq_in) else seq_in
    return " ".join(text.strip() for _start, _end, text in chosen if text.strip())


def batched_vad(*, product: bool) -> Any:
    """The voice-activity settings for a batched decode: the product's batched settings, or the library default (None)."""
    from backend.transcript_checks import whisper_vad_options

    return whisper_vad_options(batched=True) if product else None


def _batched_segments(instance: Any, audio: Any, *, product_vad: bool = True,
                      batch_size: int | None = None, timestamps: bool = True) -> list[tuple[float, float, str]]:
    """Segments from faster-whisper's batched pipeline, with the product's batched options unless overridden."""
    import faster_whisper

    from backend.runtimes import BATCH_SIZE

    decoded, _info = faster_whisper.BatchedInferencePipeline(instance).transcribe(
        audio, language="en", beam_size=5, vad_filter=True, vad_parameters=batched_vad(product=product_vad),
        batch_size=BATCH_SIZE if batch_size is None else batch_size, without_timestamps=not timestamps)
    return [(seg.start, seg.end, seg.text) for seg in decoded]


def _run_second_decode(workdir: Path, args: argparse.Namespace) -> int:
    """Both recordings, two models: sequential, batched, and the per-speech-unit choice between them, with timings."""
    from backend.runtimes import _model_factory
    from backend.transcript_checks import _speech_spans

    per_model: dict[str, dict[str, Any]] = {}
    titles: dict[str, str] = {}
    for reverse in (False, True):
        wav = long_clip(workdir, reverse=reverse)
        recording = f"{LONG_ID}-reversed" if reverse else LONG_ID
        titles[recording] = "All ten clips, reversed order" if reverse else "All ten clips in order"
        direction = "reversed" if reverse else "forward"
        audio = _wav_float32(wav)
        for name in ("small", "large-v3-turbo"):
            options = {"compute_type": "int8"} | MODELS[name]
            instance = _model_factory(options["model"], options["compute_type"])
            started = time.monotonic()
            sequential = _segments(instance, audio, condition=True)
            seq_seconds = time.monotonic() - started
            started = time.monotonic()
            batched = _batched_segments(instance, audio)
            bat_seconds = time.monotonic() - started
            speech = _speech_spans(audio)
            texts = {
                "sequential": " ".join(t.strip() for _s, _e, t in sequential if t.strip()),
                "batched": " ".join(t.strip() for _s, _e, t in batched if t.strip()),
                "second-decode": choose_per_speech_unit(speech, sequential, batched),
            }
            seconds = {"sequential": seq_seconds, "batched": bat_seconds,
                       "second-decode": seq_seconds + bat_seconds}
            for mode, hypothesis in texts.items():
                key = f"{direction} {name} {mode}"
                per_model[key] = {"clips": {recording: {"reference": long_reference(reverse=reverse),
                                                        "hypothesis": hypothesis}},
                                  "seconds": round(seconds[mode], 1)}
                print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}"
                      f" in {round(seconds[mode], 1)} s", flush=True)
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


def _run_coverage(workdir: Path, args: argparse.Namespace) -> int:
    """Both recordings, two models: the sequential transcript, and the transcript with uncovered speech decoded again."""
    per_model: dict[str, dict[str, Any]] = {}
    titles: dict[str, str] = {}
    for reverse in (False, True):
        wav = long_clip(workdir, reverse=reverse)
        recording = f"{LONG_ID}-reversed" if reverse else LONG_ID
        titles[recording] = "All ten clips, reversed order" if reverse else "All ten clips in order"
        for name in ("small", "large-v3-turbo"):
            baseline, recovered, gaps = coverage_run(MODELS[name], wav)
            for label, hypothesis in ((f"{name} baseline", baseline), (f"{name} + coverage", recovered)):
                key = f"{'reversed' if reverse else 'forward'} {label}"
                per_model[key] = {"clips": {recording: {"reference": long_reference(reverse=reverse),
                                                        "hypothesis": hypothesis}},
                                  "gaps": [list(gap) for gap in gaps]}
                print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}"
                      f" ({len(gaps)} spans re-decoded)", flush=True)
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


def reference_text(document: dict[str, Any]) -> str:
    """One reference text from a Quotient transcript file: its audio lines, in order."""
    return " ".join(str(document["transcript"]["audio"]).split())


def _extract_minutes(source: Path, minutes: float, out: Path) -> Path:
    """The first minutes of a recording as 16 kHz mono 16-bit WAV, the format the product decodes to."""
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-t", str(minutes * 60), "-i", str(source), "-vn", "-ac", "1",
                        "-ar", "16000", "-c:a", "pcm_s16le", str(out)], check=True)
    return out


def _run_real(workdir: Path, args: argparse.Namespace) -> int:
    """A recording from the Quotient app, scored against its AWS transcript, with the local transcript as a check."""
    from backend.runtimes import _model_factory
    from backend.transcript_checks import _speech_spans

    source, reference_path = Path(args.source), Path(args.reference)
    wav = _extract_minutes(source, args.minutes, workdir / f"real-{args.minutes:g}min.wav")
    local_path = Path(args.local_reference) if args.local_reference else reference_path.parents[1] / "local" / "transcript.json"
    documents = {"aws": json.loads(reference_path.read_text(encoding="utf-8")),
                 "local": json.loads(local_path.read_text(encoding="utf-8"))}
    reference = reference_text(documents["aws"])
    clip_id, title = "quotient-recording", f"Quotient recording, first {args.minutes:g} minutes"
    per_model: dict[str, dict[str, Any]] = {
        "reference check: local transcript vs AWS": {"clips": {clip_id: {
            "reference": reference, "hypothesis": reference_text(documents["local"])}}}}
    audio = _wav_float32(wav)
    speech = _speech_spans(audio)
    for name in ("small", "large-v3-turbo"):
        options = {"compute_type": "int8"} | MODELS[name]
        instance = _model_factory(options["model"], options["compute_type"])
        if getattr(args, "no_conditioning", False):
            started = time.monotonic()
            decoded = _segments(instance, audio, condition=False)
            key = f"{name} sequential conditioning-off"
            per_model[key] = {"clips": {clip_id: {"reference": reference, "hypothesis": " ".join(
                t.strip() for _s, _e, t in decoded if t.strip())}}, "seconds": round(time.monotonic() - started, 1)}
            print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}", flush=True)
            continue
        if getattr(args, "no_skip_gate", False):
            started = time.monotonic()
            decoded = _segments(instance, audio, condition=True, skip_gate=False)
            key = f"{name} sequential no-skip-gate"
            per_model[key] = {"clips": {clip_id: {"reference": reference, "hypothesis": " ".join(
                t.strip() for _s, _e, t in decoded if t.strip())}}, "seconds": round(time.monotonic() - started, 1)}
            print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}, fillers ignored "
                  f"{_pct(score_model(per_model[key]['clips'], normalise=True, ignore_fillers=True)['wer'])}", flush=True)
            continue
        if getattr(args, "prompt_reset", None) is not None:
            started = time.monotonic()
            decoded = _segments(instance, audio, condition=True, prompt_reset=args.prompt_reset)
            key = f"{name} sequential prompt-reset-{args.prompt_reset:g}"
            per_model[key] = {"clips": {clip_id: {"reference": reference, "hypothesis": " ".join(
                t.strip() for _s, _e, t in decoded if t.strip())}}, "seconds": round(time.monotonic() - started, 1)}
            print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}, fillers ignored "
                  f"{_pct(score_model(per_model[key]['clips'], normalise=True, ignore_fillers=True)['wer'])}", flush=True)
            continue
        if args.batched_default_vad:
            started = time.monotonic()
            batched = _batched_segments(instance, audio, product_vad=False, batch_size=args.batch_size,
                                        timestamps=not args.no_timestamps)
            suffix = " no-timestamps" if args.no_timestamps else ""
            key = f"{name} batched default-vad batch-{args.batch_size}{suffix}"
            per_model[key] = {"clips": {clip_id: {"reference": reference, "hypothesis": " ".join(
                t.strip() for _s, _e, t in batched if t.strip())}}, "seconds": round(time.monotonic() - started, 1)}
            print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}", flush=True)
            continue
        started = time.monotonic()
        sequential = _segments(instance, audio, condition=True)
        seq_seconds = time.monotonic() - started
        started = time.monotonic()
        batched = _batched_segments(instance, audio)
        bat_seconds = time.monotonic() - started
        texts = {
            "sequential": " ".join(t.strip() for _s, _e, t in sequential if t.strip()),
            "batched": " ".join(t.strip() for _s, _e, t in batched if t.strip()),
            "second-decode": choose_per_speech_unit(speech, sequential, batched),
        }
        seconds = {"sequential": seq_seconds, "batched": bat_seconds, "second-decode": seq_seconds + bat_seconds}
        for mode, hypothesis in texts.items():
            key = f"{name} {mode}"
            per_model[key] = {"clips": {clip_id: {"reference": reference, "hypothesis": hypothesis}},
                              "seconds": round(seconds[mode], 1)}
            print(f"{key}: normalised {_pct(score_model(per_model[key]['clips'], normalise=True)['wer'])}"
                  f" in {round(seconds[mode], 1)} s", flush=True)
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, {clip_id: title}), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", default=None)
    parser.add_argument("--json", default=None)
    parser.add_argument("--workdir", default=".local/speech-set")
    parser.add_argument("--from-json", default=None, help="re-render the report from a saved run; runs no model")
    parser.add_argument("--hint", action="store_true", help="send the product's vocabulary prompt (HINT_TERMS)")
    parser.add_argument("--hint-file", default=None,
                        help="a JSON array of terms to hint instead of HINT_TERMS, such as a list written without the answers")
    parser.add_argument("--long", action="store_true",
                        help="one recording of all clips, decoded sequentially and batched (faster-whisper models)")
    parser.add_argument("--reverse", action="store_true", help="with --long: play the clips last first")
    parser.add_argument("--real", action="store_true",
                        help="a Quotient recording (--source) against its AWS transcript (--reference)")
    parser.add_argument("--source", default=None, help="with --real: the recording (mp4 or wav)")
    parser.add_argument("--reference", default=None, help="with --real: the AWS transcript.json")
    parser.add_argument("--local-reference", default=None, help="with --real: the local transcript.json (optional)")
    parser.add_argument("--minutes", type=float, default=20.0, help="with --real: how much of the recording to use")
    parser.add_argument("--batch-size", type=int, default=8,
                        help="with --batched-default-vad: faster-whisper batch size (the product uses 8)")
    parser.add_argument("--batched-default-vad", action="store_true",
                        help="with --real: only the batched decode, with the library's default voice-activity settings")
    parser.add_argument("--no-timestamps", action="store_true",
                        help="with --real --batched-default-vad: the batched decode with timestamps switched off")
    parser.add_argument("--no-conditioning", action="store_true",
                        help="with --real: only the sequential decode, with previous-text conditioning off")
    parser.add_argument("--prompt-reset", type=float, default=None,
                        help="with --real: only the sequential decode, dropping previous text above this temperature")
    parser.add_argument("--no-skip-gate", action="store_true",
                        help="with --real: only the sequential decode, never skipping a window as silence")
    parser.add_argument("--second", action="store_true",
                        help="experiment: sequential and batched decodes, and the per-speech-unit choice between them")
    parser.add_argument("--coverage", action="store_true",
                        help="experiment: re-decode speech spans with no transcript, two recordings, two models")
    parser.add_argument("--conditioning", action="store_true",
                        help="experiment: previous-text conditioning on and off, two recordings, two models")
    parser.add_argument("--hosted", action="store_true",
                        help="the FreeRouter-hosted models instead of the local ones; sends the synthetic clips out "
                             "and spends account credit")
    parser.add_argument("--batched", action="store_true",
                        help="faster-whisper models only: the product's batched pipeline (other runtimes ignore it)")
    args = parser.parse_args(argv)
    stem = ("speech-set-quotient-no-skip-gate-2026-12-31" if args.real and args.no_skip_gate else
            "speech-set-quotient-prompt-reset-2026-12-30" if args.real and args.prompt_reset is not None else
            "speech-set-quotient-conditioning-off-2026-12-30" if args.real and args.no_conditioning else
            "speech-set-quotient-batched-no-timestamps-2026-12-30" if args.real and args.batched_default_vad and args.no_timestamps else
            "speech-set-quotient-batched-default-vad-2026-12-30" if args.real and args.batched_default_vad else
            "speech-set-quotient-2026-12-30" if args.real else
            "speech-set-second-decode-2026-12-30" if args.second else
            "speech-set-coverage-2026-12-30" if args.coverage else
            "speech-set-conditioning-2026-12-30" if args.conditioning else
            "speech-set-long-reversed-2026-12-30" if args.long and args.reverse else
            "speech-set-long-2026-12-30" if args.long else
            "speech-set-hosted-2026-12-31" if args.hosted else
            "speech-set-batched-2026-12-30" if args.batched else
            "speech-set-hint-blind-2026-12-31" if args.hint_file else
            "speech-set-hint-2026-12-30" if args.hint else "speech-set-2026-12-30")
    # A real recording's text is private: its outputs stay in the git-ignored workdir, never in docs/reports.
    folder = Path(args.workdir) / "private" if args.real else Path("docs/reports")
    args.report = args.report or str(folder / f"{stem}.md")
    args.json = args.json or str(folder / f"{stem}-raw.json")
    if args.from_json:
        per_model = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        titles = {clip["id"]: clip["title"] for clip in CLIPS}
        titles |= {LONG_ID: "All ten clips in order", f"{LONG_ID}-reversed": "All ten clips, reversed order"}
        if Path(args.report).exists():  # the long runs word their headings differently; keep what was there
            existing = Path(args.report).read_text(encoding="utf-8")
            titles |= {clip_id: title for title, clip_id in re.findall(r"^### (.*) \(`(.+)`\)$", existing, re.M)}
        Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
        print(f"wrote {args.report}")
        return 0
    if shutil.which("say") is None or shutil.which("ffmpeg") is None:
        print("needs macOS say and ffmpeg")
        return 2
    workdir = Path(args.workdir)
    if args.long:
        return _run_long(workdir, args)
    if args.conditioning:
        return _run_conditioning(workdir, args)
    if args.coverage:
        return _run_coverage(workdir, args)
    if args.second:
        return _run_second_decode(workdir, args)
    if args.real:
        return _run_real(workdir, args)
    wavs = {clip["id"]: render_clip(clip, workdir) for clip in CLIPS}
    per_model: dict[str, dict[str, Any]] = {}
    for name, model in (hosted_models() if args.hosted else MODELS).items():
        if args.batched and model.get("runtime", "faster-whisper") != "faster-whisper":
            continue
        clips = {}
        started = time.monotonic()
        for clip in CLIPS:
            prompt = None
            if args.hint_file:
                prompt = hint_prompt(model, tuple(json.loads(Path(args.hint_file).read_text(encoding="utf-8"))))
            elif args.hint:
                prompt = hint_prompt(model)
            hypothesis = transcribe(model, wavs[clip["id"]], prompt, batched=args.batched)
            clips[clip["id"]] = {"reference": clip["text"], "hypothesis": hypothesis}
        per_model[name] = {"clips": clips, "seconds": round(time.monotonic() - started, 1)}
        print(f"{name}: as written {_pct(score_model(clips)['wer'])}, normalised {_pct(score_model(clips, normalise=True)['wer'])}",
              flush=True)
    titles = {clip["id"]: clip["title"] for clip in CLIPS}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    models = "FreeRouter-hosted models" if args.hosted else "local models"
    Path(args.report).write_text(render_report(per_model, titles, models=models), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
