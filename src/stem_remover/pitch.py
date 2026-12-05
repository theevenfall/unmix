"""Transpose stems by whole semitones, and change their tempo, with Rubber Band.

Drums are never shifted: they carry the groove, and the other stems must stay
locked to them, so every shifted stem keeps its exact length and timing.

A tempo change stretches all six stems, after transposing, with the same
settings: their onsets move together, with no drift along the song.
"""

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import soundfile as sf
from pedalboard import time_stretch

from .errors import InvalidMixError, JobCancelled
from .stems import STEMS

MIN_SEMITONES = -5
MAX_SEMITONES = 5
TEMPO_MIN = (
    25  # percent of the original speed (Rubber Band and the live Stretch take any)
)
TEMPO_MAX = 200
TEMPO_STEP = 1  # whole percents: the page steps the tempo by 5 BPM
UNPITCHED = frozenset({"drums"})
PITCHED = tuple(s for s in STEMS if s not in UNPITCHED)

# How late (ms) Rubber Band R2 "crisp" output lands for each shift, measured
# on real Demucs stems by spectral-flux cross-correlation against the original
# (median of five stems, spread within +-1 ms). Mostly set by the shift, so
# one table undoes it. Re-measured on 2026-10-30 on two songs separated by
# BS-RoFormer: within +-1 ms after this table, except -5 (-2 to -3.5 ms) and
# one song at +3 (-1.6 ms). The two songs differ from each other as much as
# from the table, so a per-model table would not help; all of it is well
# under audible flamming (~10 ms). R3 (high_quality=True) is not used: its
# offset reached 20-100 ms and drifted along the song.
_LATE_MS = {
    -5: 6.3, -4: 4.9, -3: 3.7, -2: 2.6, -1: 1.6,
    1: -1.6, 2: -2.9, 3: -3.2, 4: -4.0, 5: -4.6,
}  # fmt: skip

# Each worker holds a whole stem (offline processing) plus Rubber Band's own
# buffers, about 3x the float32 audio: cap the threads by this budget.
_MEMORY_BUDGET = 2 << 30  # 2 GiB


def check_semitones(semitones):
    """Return semitones if it is a whole number within range, else raise."""
    if isinstance(semitones, bool) or not isinstance(semitones, int):
        raise InvalidMixError(
            f"Invalid transposition: '{semitones}'.",
            code="invalid_semitones",
            value=str(semitones),
        )
    if not MIN_SEMITONES <= semitones <= MAX_SEMITONES:
        raise InvalidMixError(
            f"Transposition out of range: {semitones:+d} "
            f"({MIN_SEMITONES:+d} to {MAX_SEMITONES:+d} semitones).",
            code="semitones_out_of_range",
            value=semitones,
            min=MIN_SEMITONES,
            max=MAX_SEMITONES,
        )
    return semitones


def check_tempo(tempo):
    """Return tempo (a percentage) if it is a step within range, else raise."""
    if isinstance(tempo, bool) or not isinstance(tempo, int):
        raise InvalidMixError(
            f"Invalid tempo: '{tempo}'.", code="invalid_tempo", value=str(tempo)
        )
    if not TEMPO_MIN <= tempo <= TEMPO_MAX or tempo % TEMPO_STEP:
        raise InvalidMixError(
            f"Tempo out of range: {tempo}% "
            f"({TEMPO_MIN}% to {TEMPO_MAX}%, in steps of {TEMPO_STEP}%).",
            code="tempo_out_of_range",
            value=tempo,
            min=TEMPO_MIN,
            max=TEMPO_MAX,
            step=TEMPO_STEP,
        )
    return tempo


def label(semitones, tempo=100):
    """How result files are named: "PITCH +2", "TEMPO 85%", "PITCH -3 TEMPO 85%",
    or "" when nothing changes."""
    parts = [f"PITCH {semitones:+d}" if semitones else ""]
    parts.append(f"TEMPO {tempo}%" if tempo != 100 else "")
    return " ".join(p for p in parts if p)


def _realign(shifted, late_ms, samplerate):
    """Move the audio earlier by late_ms (later if negative), keeping its length."""
    k = round(late_ms / 1000 * samplerate)
    if k == 0:
        return shifted
    out = np.zeros_like(shifted)
    if k > 0:
        out[:, :-k] = shifted[:, k:]
    else:
        out[:, -k:] = shifted[:, :k]
    return out


def _rubber_band(audio, samplerate, semitones=0, tempo=100):
    return time_stretch(
        audio.T,
        samplerate,
        stretch_factor=tempo / 100,
        pitch_shift_in_semitones=semitones,
        high_quality=False,
        transient_mode="crisp",
        preserve_formants=True,
    )


def shift_file(path, semitones):
    """Transpose a float32 WAV in place, keeping its length and timing."""
    audio, samplerate = sf.read(str(path), dtype="float32", always_2d=True)
    shifted = _rubber_band(audio, samplerate, semitones=semitones)
    shifted = _realign(shifted[:, : len(audio)], _LATE_MS[semitones], samplerate)
    sf.write(str(path), shifted.T, samplerate, subtype="FLOAT")


def stretch_file(path, tempo):
    """Change a float32 WAV's tempo in place, keeping its pitch."""
    audio, samplerate = sf.read(str(path), dtype="float32", always_2d=True)
    stretched = _rubber_band(audio, samplerate, tempo=tempo)
    frames = round(len(audio) * 100 / tempo)
    stretched = stretched[:, :frames]
    if stretched.shape[1] < frames:  # never seen, but the mix needs equal lengths
        stretched = np.pad(stretched, ((0, 0), (0, frames - stretched.shape[1])))
    sf.write(str(path), stretched.T, samplerate, subtype="FLOAT")


def _workers(paths, growth=1.0):
    """Threads for processing paths in parallel, within the memory budget;
    growth is how much longer the output is than the input."""
    biggest = max(sf.info(str(p)).frames * sf.info(str(p)).channels for p in paths)
    by_memory = _MEMORY_BUDGET // max(1, int(biggest * 4 * (2 + growth)))
    return max(1, min(len(paths), os.cpu_count() or 1, by_memory))


def _each(paths, fn, cancel, growth=1.0):
    """fn(path) for every path in parallel; JobCancelled if `cancel` is set
    (checked before each one starts)."""

    def run(path):
        if cancel is not None and cancel.is_set():
            raise JobCancelled()
        fn(path)

    with ThreadPoolExecutor(_workers(paths, growth)) as pool:
        for future in [pool.submit(run, p) for p in paths]:
            future.result()


def shift_stems(stems_dir, semitones, cancel=None):
    """Transpose every pitched <stem>.wav in stems_dir in place; drums untouched.

    Raises:
        JobCancelled: `cancel` was set (checked before each stem starts).
    """
    check_semitones(semitones)
    if semitones == 0:
        return
    paths = [stems_dir / f"{s}.wav" for s in PITCHED]
    _each(paths, lambda p: shift_file(p, semitones), cancel)


def stretch_stems(stems_dir, tempo, cancel=None):
    """Change the tempo of every <stem>.wav in stems_dir in place, drums too.

    Raises:
        JobCancelled: `cancel` was set (checked before each stem starts).
    """
    check_tempo(tempo)
    if tempo == 100:
        return
    paths = [stems_dir / f"{s}.wav" for s in STEMS]
    _each(paths, lambda p: stretch_file(p, tempo), cancel, growth=100 / tempo)


def transform_stems(stems_dir, semitones=0, tempo=100, cancel=None):
    """Transpose (all but the drums), then change the tempo (all six)."""
    shift_stems(stems_dir, semitones, cancel)
    stretch_stems(stems_dir, tempo, cancel)
