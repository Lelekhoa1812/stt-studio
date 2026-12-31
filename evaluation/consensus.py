"""Score Whisper decoding options on a recording nobody has transcribed (N8, ADR 0076).

Two local models from other families (Parakeet and Qwen3-ASR) stand in as references. Each Whisper variant gets a word
error rate against each one, and the share it misses of the words both agree on. This is a machine reference, not a
human-checked one: it can rank decoding options, but it cannot state how accurate any of them is.

    backend/.venv/bin/python -m evaluation.consensus --source <recording> --start 20

The text is private, so every output stays in the git-ignored workdir and only numbers are printed.
"""
from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from evaluation.speech_set import (MODELS, _batched_segments, _wav_float32, drop_fillers, normalize_format,
                                   score_model, transcribe)
from evaluation.wer import tokenize

REFERENCES = ("parakeet", "qwen")
WHISPER = ("small", "large-v3-turbo")


def _words(text: str) -> list[str]:
    return tokenize(drop_fillers(normalize_format(text)))


def agreed_words(first: str, second: str) -> list[str]:
    """The words both references have, in the same order."""
    a, b = _words(first), _words(second)
    matcher = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    return [word for i, _j, size in matcher.get_matching_blocks() for word in a[i:i + size]]


def missed_share(agreed: list[str], hypothesis: str) -> float | None:
    """The share of the agreed words that the transcript does not have."""
    if not agreed:
        return None
    matcher = difflib.SequenceMatcher(a=agreed, b=_words(hypothesis), autojunk=False)
    return 1 - sum(size for _i, _j, size in matcher.get_matching_blocks()) / len(agreed)


def _decode(instance: Any, audio: Any, *, condition: bool = True, vad: bool = True) -> str:
    segments, _info = instance.transcribe(audio, language="en", beam_size=5, vad_filter=vad,
                                          condition_on_previous_text=condition)
    return " ".join(s.text.strip() for s in segments if s.text.strip())


def _batched(instance: Any, audio: Any, *, timestamps: bool = True) -> str:
    segments = _batched_segments(instance, audio, timestamps=timestamps)
    return " ".join(text.strip() for _s, _e, text in segments if text.strip())


VARIANTS = {
    "sequential": lambda i, a: _decode(i, a),
    "conditioning off": lambda i, a: _decode(i, a, condition=False),
    "voice detector off": lambda i, a: _decode(i, a, vad=False),
    "batched": lambda i, a: _batched(i, a),
    "batched, no timestamps": lambda i, a: _batched(i, a, timestamps=False),
}


def render(title: str, agreed_count: int, rows: dict[str, dict[str, Any]]) -> str:
    def pct(value: float | None) -> str:
        return "n/a" if value is None else f"{value * 100:.1f}%"

    lines = [f"# {title}", "",
             "Machine references (Parakeet and Qwen3-ASR), not human-checked. Numbers normalised, fillers ignored.", "",
             f"Words both references agree on: {agreed_count}.", "",
             "| Whisper variant | WER vs Parakeet | WER vs Qwen3-ASR | Agreed words missed | Words written |",
             "| --- | --- | --- | --- | --- |"]
    lines += [f"| {name} | {pct(r['parakeet'])} | {pct(r['qwen'])} | {pct(r['missed'])} | {r['words']} |"
              for name, r in rows.items()]
    return "\n".join(lines) + "\n"


def _cut(source: Path, start: float, end: float | None, out: Path) -> Path:
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        length = [] if end is None else ["-t", str((end - start) * 60)]
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start * 60), *length, "-i", str(source),
                        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out)], check=True)
    return out


def _score(reference: str, hypothesis: str) -> float | None:
    return score_model({"r": {"reference": reference, "hypothesis": hypothesis}},
                       normalise=True, ignore_fillers=True)["wer"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True)
    parser.add_argument("--start", type=float, default=0.0, help="minutes into the recording")
    parser.add_argument("--end", type=float, default=None, help="minutes; the whole rest when left out")
    parser.add_argument("--workdir", default=".local/speech-set/private")
    args = parser.parse_args(argv)

    from backend.runtimes import _model_factory

    workdir = Path(args.workdir)
    name = f"consensus-{args.start:g}-{'end' if args.end is None else format(args.end, 'g')}"
    wav = _cut(Path(args.source), args.start, args.end, workdir / f"{name}.wav")
    texts: dict[str, str] = {}
    for model in REFERENCES:
        started = time.monotonic()
        texts[model] = transcribe(MODELS[model], wav)
        print(f"{model}: {len(_words(texts[model]))} words in {time.monotonic() - started:.0f} s", flush=True)
    agreed = agreed_words(texts["parakeet"], texts["qwen"])
    audio = _wav_float32(wav)
    rows: dict[str, dict[str, Any]] = {}
    for model in WHISPER:
        instance = _model_factory(MODELS[model]["model"], "int8")
        for variant, run in VARIANTS.items():
            key = f"{model} {variant}"
            started = time.monotonic()
            texts[key] = run(instance, audio)
            rows[key] = {reference: _score(texts[reference], texts[key]) for reference in REFERENCES} | {
                "missed": missed_share(agreed, texts[key]), "words": len(_words(texts[key]))}
            print(f"{key}: {rows[key]} in {time.monotonic() - started:.0f} s", flush=True)
            (workdir / f"{name}-texts.json").write_text(json.dumps(texts, ensure_ascii=False, indent=2), encoding="utf-8")
    (workdir / f"{name}.md").write_text(render(f"Decoding options, {name}", len(agreed), rows), encoding="utf-8")
    print(f"wrote {workdir / (name + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
