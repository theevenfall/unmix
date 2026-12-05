#!/usr/bin/env python3
"""Manual benchmark: time every pipeline stage on one local song.

Run from the repository root:

    uv run python -m scripts.bench_pipeline SONG [--model demucs|roformer|all]

Nothing touches your stem cache: jobs run in a fresh temporary work dir,
deleted at the end. Model weights come from their usual places (torch hub,
the stem-remover models folder) and download there on first use. Not run in
CI: it needs the models and minutes of CPU, or a GPU. Compare runs on the
same song and machine; the numbers in the commit messages came from here.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from stem_remover import paths
from stem_remover.roformer import weights as roformer_weights

MODELS = {"demucs": "htdemucs_6s", "roformer": "bs_roformer_sw"}
rows = []


def used_ram():
    """Bytes of RAM in use on the whole machine, or None if unknown here."""
    if sys.platform == "win32":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = Status()
        status.dwLength = ctypes.sizeof(status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.ullTotalPhys - status.ullAvailPhys
    try:
        info = dict(
            line.split(":", 1)
            for line in Path("/proc/meminfo").read_text().splitlines()
        )
    except OSError:
        return None
    kib = int(info["MemTotal"].split()[0]) - int(info["MemAvailable"].split()[0])
    return kib * 1024


def used_vram():
    """MiB of GPU memory in use, or None without nvidia-smi."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return int(out.split()[0]) if out.strip() else None


class Peak:
    """Peak RAM and VRAM above what was in use when the block started."""

    def __enter__(self):
        self.ram0, self.vram0 = used_ram(), used_vram()
        self.ram, self.vram = self.ram0, self.vram0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self._thread.start()
        return self

    def _sample(self):
        while not self._stop.wait(0.3):
            if self.ram is not None:
                self.ram = max(self.ram, used_ram())
            if self.vram is not None:
                self.vram = max(self.vram, used_vram() or 0)

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()

    def describe(self):
        parts = []
        if self.ram is not None:
            parts.append(f"+{(self.ram - self.ram0) / 2**30:.1f} GB RAM")
        if self.vram is not None:
            parts.append(f"+{(self.vram - self.vram0) / 1024:.1f} GB VRAM")
        return ", ".join(parts)


def timed(label, fn, *args, memory=False, **kwargs):
    """Run fn, print and record how long it took (and its peak memory)."""
    print(f"  {label} ...", end="", flush=True)
    peak = Peak() if memory else None
    if peak:
        peak.__enter__()
    started = time.perf_counter()
    try:
        result = fn(*args, **kwargs)
    finally:
        seconds = time.perf_counter() - started
        if peak:
            peak.__exit__(None, None, None)
    note = peak.describe() if peak else ""
    print(f" {seconds:.2f} s" + (f" ({note})" if note else ""), flush=True)
    rows.append((label, seconds, note))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("song", type=Path, help="a local audio file")
    parser.add_argument("--model", choices=[*MODELS, "all"], default="demucs")
    args = parser.parse_args()
    if not args.song.is_file():
        parser.error(f"no such file: {args.song}")

    # Weights stay where the app keeps them; everything else is thrown away.
    os.environ.setdefault(
        roformer_weights.MODELS_DIR_ENV, str(roformer_weights.models_dir())
    )
    work = Path(tempfile.mkdtemp(prefix="stem-remover-bench-"))
    os.environ[paths.WORK_DIR_ENV] = str(work)
    try:
        run(
            args.song,
            [MODELS[args.model]] if args.model != "all" else list(MODELS.values()),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(song_path, models):
    from stem_remover import audio, demucs_weights, devices, pitch, stem_cache
    from stem_remover.stem_separator import StemSeparator
    from stem_remover.stems import STEMS, MixPlan

    work = paths.work_dir()
    song = work / f"song{song_path.suffix}"
    shutil.copyfile(song_path, song)
    duration = audio.probe_duration(song)
    minutes = duration / 60
    device = devices.current()
    print(
        f"Song: {song_path.name}, {duration:.1f} s; device: {device.type} {device.name}"
    )

    print("Separation")
    demucs_weights.ensure()
    if MODELS["roformer"] in models:
        roformer_weights.ensure()  # the separator expects them there already
    separated = {}
    for model in models:
        separator = StemSeparator(out_path=work / "separated", model=model)
        separated[model] = timed(
            f"{model} ({minutes:.2f} min of audio)",
            separator.separate_file,
            song,
            memory=True,
        )
    stems_dir = next(iter(separated.values()))

    print("Stem cache")
    key = "y" + "0" * 64
    timed(
        "store the original (6 x FLAC)",
        stem_cache.store,
        key,
        "original",
        stems_dir,
        "bench",
        duration,
    )
    flac = sum(stem_cache.stem_path(key, "original", s).stat().st_size for s in STEMS)
    print(f"  cached FLACs: {flac / 2**20:.0f} MB (what a preview downloads)")
    restored = timed(
        "restore it as float32 WAVs",
        stem_cache.restore,
        key,
        "original",
        stem_cache.scratch_dir(),
    )

    print("Key and tempo (Rubber Band)")
    for label, semitones, tempo in (
        ("key +2", 2, 100),
        ("tempo 85%", 0, 85),
        ("key -3, tempo 85%", -3, 85),
    ):
        scratch = stem_cache.restore(key, "original", stem_cache.scratch_dir())
        timed(label, pitch.transform_stems, scratch, semitones, tempo, memory=True)
        shutil.rmtree(scratch)

    print("Export")
    out = work / "out"
    out.mkdir()
    plan = MixPlan.build(["vocals"], {})
    kept = plan.kept()
    peak, _ = timed(
        "mix 5 stems",
        audio.mix,
        [restored / f"{s}.wav" for s in kept],
        restored / "_mix.wav",
        [plan.gain(s) for s in kept],
    )
    timed(
        "mix -> MP3 320 kbps",
        audio.encode,
        restored / "_mix.wav",
        out / "mix.mp3",
        "mp3",
        audio.gain_for(peak),
    )
    timed(
        "mix -> WAV 24-bit", audio.encode, restored / "_mix.wav", out / "mix.wav", "wav"
    )

    def stems_mode():  # as process_job does it: one ffmpeg per stem at once
        with ThreadPoolExecutor(len(STEMS)) as pool:
            for future in [
                pool.submit(
                    audio.encode, restored / f"{s}.wav", out / f"{s}.mp3", "mp3"
                )
                for s in STEMS
            ]:
                future.result()

    timed("stems mode: 6 x MP3", stems_mode)

    def make_zip():
        with zipfile.ZipFile(work / "result.zip", "w", zipfile.ZIP_STORED) as zf:
            for file in out.iterdir():
                zf.write(file, file.name)

    timed("ZIP of the results", make_zip)

    print("\nSummary")
    width = max(len(label) for label, _, _ in rows)
    for label, seconds, note in rows:
        print(f"  {label:<{width}}  {seconds:7.2f} s  {note}")


if __name__ == "__main__":
    main()
