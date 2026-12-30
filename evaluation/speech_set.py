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


def score_model(clips: dict[str, dict[str, str]], normalise: bool = False) -> dict[str, Any]:
    """Pool the errors of every clip: the WER of the whole set, not the average of clip WERs."""
    errors = reference_words = 0
    for pair in clips.values():
        reference, hypothesis = pair["reference"], pair["hypothesis"]
        if normalise:
            reference, hypothesis = normalize_format(reference), normalize_format(hypothesis)
        result = compare(reference, hypothesis)
        errors += result.errors
        reference_words += result.reference_words
    return {"errors": errors, "reference_words": reference_words,
            "wer": errors / reference_words if reference_words else None}


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def render_report(per_model: dict[str, dict[str, Any]], clip_titles: dict[str, str]) -> str:
    """A Markdown report: one row per model with both scores, then each clip's differences for each model (numbers
    normalised, so only content differences are listed)."""
    lines = ["# Speech set: local models on the same ten clips", "",
             "| Model | WER as written | WER, numbers normalised | Errors / words (normalised) |", "| --- | --- | --- | --- |"]
    for name, data in per_model.items():
        raw = score_model(data["clips"])
        normal = score_model(data["clips"], normalise=True)
        lines.append(f"| {name} | {_pct(raw['wer'])} | {_pct(normal['wer'])} | {normal['errors']} / {normal['reference_words']} |")
    lines += ["", "## Differences per clip (numbers normalised)", ""]
    clip_ids = list(next(iter(per_model.values()))["clips"]) if per_model else []
    for clip_id in clip_ids:
        lines += [f"### {clip_titles.get(clip_id, clip_id)} (`{clip_id}`)", ""]
        for name, data in per_model.items():
            pair = data["clips"][clip_id]
            diffs = clip_differences(normalize_format(pair["reference"]), normalize_format(pair["hypothesis"]))
            text = "; ".join(f"{ref or '(nothing)'} -> {hyp or '(nothing)'}" for _kind, ref, hyp in diffs) or "none"
            lines.append(f"- {name}: {text}")
        lines.append("")
    return "\n".join(lines)


# Names and terms from the references. A real user would list the names they expect, so this is an upper bound on
# what the hint can recover: the list is written from the answers, not guessed in advance.
HINT_TERMS: tuple[str, ...] = ("Raghunathan", "Linh", "Dmitri", "Aanya", "Mei Lin", "Nguyen", "Okonkwo", "Siobhan",
                               "Kubernetes", "PostgreSQL", "OAuth", "ffmpeg", "diarizer", "p99")


def hint_prompt(model: dict[str, Any]) -> str | None:
    """The prompt the product would send for this model: the saved terms, when the model accepts a prompt."""
    from backend.model_catalog import accepts_prompt
    from backend.request_checks import MAX_INITIAL_PROMPT_CHARS
    from backend.vocabulary import Vocabulary, hint

    options = {"runtime": "faster-whisper"} | model
    if not accepts_prompt(options["model"], options["runtime"]):
        return None
    return hint(Vocabulary(terms=list(HINT_TERMS)), None, MAX_INITIAL_PROMPT_CHARS)


def transcribe(model: dict[str, Any], wav: Path, prompt: str | None = None) -> str:
    """One clip through the product path, the same call the WER tests make."""
    from backend.app import ModelManager

    options = {"compute_type": "int8", "language": "en", "runtime": "faster-whisper"} | model
    rows, _info = ModelManager().transcribe(
        wav, model=options["model"], compute_type=options["compute_type"], language=options["language"],
        beam_size=5, vad_filter=True, initial_prompt=prompt, runtime=options["runtime"])
    return " ".join(str(row.get("text") or "").strip() for row in rows).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", default=None)
    parser.add_argument("--json", default=None)
    parser.add_argument("--workdir", default=".local/speech-set")
    parser.add_argument("--from-json", default=None, help="re-render the report from a saved run; runs no model")
    parser.add_argument("--hint", action="store_true", help="send the product's vocabulary prompt (HINT_TERMS)")
    args = parser.parse_args(argv)
    stem = "speech-set-hint-2026-12-30" if args.hint else "speech-set-2026-12-30"
    args.report = args.report or f"docs/reports/{stem}.md"
    args.json = args.json or f"docs/reports/{stem}-raw.json"
    if args.from_json:
        per_model = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        titles = {clip["id"]: clip["title"] for clip in CLIPS}
        Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
        print(f"wrote {args.report}")
        return 0
    if shutil.which("say") is None or shutil.which("ffmpeg") is None:
        print("needs macOS say and ffmpeg")
        return 2
    workdir = Path(args.workdir)
    wavs = {clip["id"]: render_clip(clip, workdir) for clip in CLIPS}
    per_model: dict[str, dict[str, Any]] = {}
    for name, model in MODELS.items():
        clips = {}
        for clip in CLIPS:
            prompt = hint_prompt(model) if args.hint else None
            hypothesis = transcribe(model, wavs[clip["id"]], prompt)
            clips[clip["id"]] = {"reference": clip["text"], "hypothesis": hypothesis}
        per_model[name] = {"clips": clips}
        print(f"{name}: as written {_pct(score_model(clips)['wer'])}, normalised {_pct(score_model(clips, normalise=True)['wer'])}",
              flush=True)
    titles = {clip["id"]: clip["title"] for clip in CLIPS}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(render_report(per_model, titles), encoding="utf-8")
    Path(args.json).write_text(json.dumps(per_model, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
