"""How fast each local model transcribes, and how much memory it takes, on this Mac.

Each model runs in its own process through the product's ModelManager, so one model's memory is not counted for another.

    backend/.venv/bin/python -m evaluation.speed_memory
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

from evaluation.speech_set import CLIPS, MODELS, render_clip


def peak_memory_bytes(time_report: str) -> int:
    """From `/usr/bin/time -l`. The footprint counts memory the GPU holds for the process; resident size does not."""
    for label in ("peak memory footprint", "maximum resident set size"):
        found = re.search(rf"^\s*(\d+)\s+{label}$", time_report, re.M)
        if found:
            return int(found.group(1))
    raise ValueError("no memory figure in the time report")


def too_busy(load: float, cores: int) -> bool:
    """Whether other work would distort a timing: more than a third of the cores already have something to run."""
    return load > cores / 3


def render(audio_seconds: float, results: dict[str, dict[str, Any]], machine: str) -> str:
    lines = ["# Speed and memory of the local models", "",
             f"{machine}. {audio_seconds:.0f} s of synthetic speech, beam size 5, voice-activity detection on.", "",
             "| Model | Load | Transcribe (warm) | Times real time | Peak memory |", "| --- | --- | --- | --- | --- |"]
    for name, row in results.items():
        lines.append(f"| {name} | {row['load']:.1f} s | {row['warm']:.1f} s | {audio_seconds / row['warm']:.1f}x | "
                     f"{row['peak'] / 1e9:.1f} GB |")
    return "\n".join([*lines, "", "Peak memory is the whole process: the app's Python libraries and the model.", ""])


def _child(name: str, wav: str) -> None:
    from backend.app import ModelManager

    options = {"compute_type": "int8", "language": "en", "runtime": "faster-whisper"} | MODELS[name]
    manager = ModelManager()

    def run() -> float:
        started = time.monotonic()
        manager.transcribe(Path(wav), model=options["model"], compute_type=options["compute_type"],
                           language=options["language"], beam_size=5, vad_filter=True, initial_prompt=None,
                           runtime=options["runtime"])
        return time.monotonic() - started

    first = run()
    warm = run()
    print(json.dumps({"load": max(0.0, first - warm), "first": first, "warm": warm}))


def _joined(workdir: Path) -> tuple[Path, float]:
    """The ten clips twice over, as one recording."""
    target = workdir / "speed-memory.wav"
    parts = [render_clip(clip, workdir) for clip in CLIPS]
    with wave.open(str(target), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        for part in parts * 2:
            with wave.open(str(part), "rb") as source:
                out.writeframes(source.readframes(source.getnframes()))
    with wave.open(str(target), "rb") as written:
        return target, written.getnframes() / 16000


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--report", default="docs/reports/speed-memory-2026-12-30.md")
    parser.add_argument("--workdir", default=".local/speech-set")
    parser.add_argument("--child", nargs=2, metavar=("MODEL", "WAV"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        _child(*args.child)
        return 0
    load, cores = os.getloadavg()[0], os.cpu_count() or 1
    if too_busy(load, cores):
        print(f"not measured: load average {load:.0f} on {cores} cores. Run again when the machine is idle.")
        return 2
    wav, seconds = _joined(Path(args.workdir))
    results: dict[str, dict[str, Any]] = {}
    for name in MODELS:
        done = subprocess.run(["/usr/bin/time", "-l", sys.executable, "-m", "evaluation.speed_memory", "--child", name,
                               str(wav)], capture_output=True, text=True)
        if done.returncode:
            print(f"{name}: failed: {done.stderr.strip().splitlines()[-1:]}")
            continue
        results[name] = json.loads(done.stdout.strip().splitlines()[-1]) | {"peak": peak_memory_bytes(done.stderr)}
        print(f"{name}: {results[name]}", flush=True)
    chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    memory = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout or 0)
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render(seconds, results, f"{chip}, {memory / 2**30:.0f} GB"), encoding="utf-8")
    report.with_name(report.stem + "-raw.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"wrote {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
