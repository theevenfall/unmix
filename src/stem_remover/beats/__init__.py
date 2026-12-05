"""A song's beats and downbeats from Beat This! (CPJKU, MIT), a neural tracker.

The analysis' own tracker (analysis.track_beats) keeps one tempo for the
whole song and decides once whether it heard quarters, halves or eighths; by
ear (2026-11-24, blind A/B on 16 songs where the two differed) this model was
better in 13, as good in 2 and worse in 1. It decides beat by beat, so a song
that changes feel no longer drags a wrong pulse along. Measurements and what
was tried: docs/analysis.md "Beats".

It runs in a process of its own (`python -m stem_remover.beats`, __main__.py),
once per song, so the server never imports torch: `track()` runs it. Here,
without torch: the frame grid, the peaks and the fixes made to them.
"""

import json
import logging
import os
import subprocess
import sys
import threading
import time

import numpy as np

log = logging.getLogger(__name__)

EXIT_NO_WEIGHTS = 3  # the process's exit code when the model can't be had
VERSION = 1  # of the result: part of the analysis (bump analysis.VERSION with it)
RATE = 22_050  # what the model hears
HOP = 441  # 20 ms frames
FPS = RATE / HOP
N_FFT = 1024
N_MELS = 128
F_MIN, F_MAX = 30.0, 11_000.0
_CHUNK = 1500  # frames the model sees at once (30 s), as it was trained
_BORDER = 6  # frames dropped at each chunk's edges (they overlap by that much)
_PEAK = 3  # frames each side a peak must top (+-60 ms)
TIMEOUT = 600  # s: a long song on the CPU, after downloading the model
# A run of at least _DOUBLED_MIN beat spans each under _DOUBLED of the song's
# pulse (the median span) went to eighth notes: every other beat is dropped.
# By ear, two fast songs went "from quarters to eighths" for a while; a slow
# one's first two minutes came out at twice the rest.
_DOUBLED = 0.65
_DOUBLED_MIN = 6
# A song whose pulse comes out over this (eighths most of the way: two fast
# songs at 272) is halved first, as analysis.MAX_BPM bounds its own.
_MAX_BPM = 200

_lock = threading.Lock()  # one model in memory at a time


# --- Frames to times (no torch) -----------------------------------------------


def peaks(logits):
    """Frames where `logits` is over 0 (probability over 1/2) and the highest
    within _PEAK frames each side; neighbours (a flat top) become their mean,
    and each is moved to the top of a parabola through it and its neighbours.
    Fractional frames."""
    logits = np.asarray(logits, dtype=np.float64)
    n = len(logits)
    if n == 0:
        return np.zeros(0)
    padded = np.pad(logits, _PEAK, constant_values=-np.inf)
    window = np.lib.stride_tricks.sliding_window_view(padded, 2 * _PEAK + 1)
    frames = np.flatnonzero((logits > 0) & (logits >= window.max(axis=1)))
    merged = []
    for f in frames:
        if merged and f - merged[-1][-1] <= 1:
            merged[-1].append(f)
        else:
            merged.append([f])
    out = []
    for group in merged:
        f = float(np.mean(group))
        i = int(round(f))
        if len(group) == 1 and 0 < i < n - 1:
            a, b, c = logits[i - 1], logits[i], logits[i + 1]
            curve = a - 2 * b + c
            if curve < 0:
                f += float(np.clip(0.5 * (a - c) / curve, -0.5, 0.5))
        out.append(f)
    return np.array(out)


def undouble(beats, strength=None):
    """The beats with every other one dropped where a run of them comes at
    about twice the song's pulse (_DOUBLED), and all through a song over
    _MAX_BPM: the half whose beats are stronger (`strength`, per beat) stays,
    else the half the run starts on."""
    beats = np.asarray(beats, dtype=float)
    strength = None if strength is None else np.asarray(strength, dtype=float)
    if len(beats) < 2 * _DOUBLED_MIN:
        return beats
    if 60 / float(np.median(np.diff(beats))) > _MAX_BPM:
        phase = _stronger_half(strength)
        beats = beats[phase::2]
        strength = None if strength is None else strength[phase::2]
    spans = np.diff(beats)
    fast = spans < _DOUBLED * float(np.median(spans))
    keep = np.ones(len(beats), dtype=bool)
    i = 0
    while i < len(spans):
        if not fast[i]:
            i += 1
            continue
        end = i
        while end < len(spans) and fast[end]:
            end += 1
        # Spans i..end-1 are fast: beats i..end lie in the run.
        if end - i >= _DOUBLED_MIN:
            phase = _stronger_half(None if strength is None else strength[i : end + 1])
            idx = np.arange(i, end + 1)
            keep[idx[(idx - i) % 2 != phase]] = False
        i = end
    return beats[keep]


def _stronger_half(strength):
    """0 if the even beats are as strong as the odd ones (or nothing says), else 1."""
    if strength is None or len(strength) < 2:
        return 0
    return int(strength[1::2].mean() > strength[0::2].mean())


def to_times(beat_logits, downbeat_logits):
    """(beats, downbeats) in seconds from the model's logits per frame: the
    peaks, stretches gone to eighths undone, each downbeat on its nearest beat."""
    beat_logits = np.asarray(beat_logits, dtype=np.float64)
    downbeat_logits = np.asarray(downbeat_logits, dtype=np.float64)
    frames = peaks(beat_logits)
    at = np.clip(np.round(frames).astype(int), 0, max(0, len(beat_logits) - 1))
    # A beat the model also takes for a bar's first is the stronger one.
    strength = beat_logits[at] + downbeat_logits[at] if len(frames) else None
    beats = undouble(frames / FPS, strength)
    downs = peaks(downbeat_logits) / FPS
    if len(beats) and len(downs):
        nearest = np.abs(downs[:, None] - beats[None, :]).argmin(axis=1)
        downs = np.unique(beats[nearest])
    else:
        downs = np.zeros(0)
    return beats, downs


# --- The model (torch, in the child process) ------------------------------------


def _mel_filters():
    """Slaney-scale triangular filters (frequency bins x mels), unnormalized:
    torchaudio's melscale_fbanks(..., norm=None, mel_scale="slaney"), which
    the model was trained with."""
    f_sp = 200.0 / 3
    min_log_hz, min_log_mel, logstep = 1000.0, 1000.0 / f_sp, np.log(6.4) / 27.0

    def hz_to_mel(f):
        return (
            min_log_mel + np.log(f / min_log_hz) / logstep
            if f >= min_log_hz
            else f / f_sp
        )

    mels = np.linspace(hz_to_mel(F_MIN), hz_to_mel(F_MAX), N_MELS + 2)
    hz = np.where(
        mels >= min_log_mel,
        min_log_hz * np.exp(logstep * (mels - min_log_mel)),
        f_sp * mels,
    )
    bins = np.linspace(0, RATE // 2, N_FFT // 2 + 1)
    diff = np.diff(hz)
    slopes = hz[None, :] - bins[:, None]
    down = -slopes[:, :-2] / diff[:-1]
    up = slopes[:, 2:] / diff[1:]
    return np.maximum(0.0, np.minimum(down, up)).astype(np.float32)


def spectrogram(wave, device):
    """The model's input for mono `wave` at RATE: log(1 + 1000 * mel
    magnitudes), frames x N_MELS, as beat_this computes it with torchaudio
    (Hann window, centred, frame-length normalized)."""
    import torch

    x = torch.as_tensor(np.asarray(wave, dtype=np.float32), device=device)
    window = torch.hann_window(N_FFT, device=device)
    spec = torch.stft(
        x,
        N_FFT,
        HOP,
        N_FFT,
        window,
        center=True,
        pad_mode="reflect",
        return_complex=True,
    )
    spec = spec.abs() / window.pow(2.0).sum().sqrt()
    mel = torch.as_tensor(_mel_filters(), device=device).T @ spec
    return torch.log1p(1000 * mel.T)


def logits(net, wave, device):
    """(beat, downbeat) logits per 20 ms frame of mono `wave` at RATE, the
    model run over overlapping 30 s chunks (beat_this's split_predict_aggregate,
    earlier chunks kept where they overlap)."""
    import torch

    spect = spectrogram(wave, device)
    n = spect.shape[0]
    step = _CHUNK - 2 * _BORDER
    starts = list(range(-_BORDER, n - _BORDER, step))
    if n > step:
        starts[-1] = n - (_CHUNK - _BORDER)
    beat = torch.full((n,), -1000.0, device=device)
    down = torch.full((n,), -1000.0, device=device)
    with torch.inference_mode():
        for start in reversed(starts):  # earlier chunks overwrite later ones
            lo, hi = max(start, 0), min(start + _CHUNK, n)
            chunk = torch.nn.functional.pad(
                spect[lo:hi],
                (0, 0, max(0, -start), max(0, min(_BORDER, start + _CHUNK - n))),
            )
            b, d = net(chunk.unsqueeze(0))
            b, d = b[0, _BORDER:-_BORDER], d[0, _BORDER:-_BORDER]
            at = start + _BORDER
            beat[at : at + len(b)] = b[: n - at]
            down[at : at + len(d)] = d[: n - at]
    return beat.cpu().numpy(), down.cpu().numpy()


def load(device):
    """The model on `device`, its verified weights loaded strictly."""
    from safetensors.torch import load_file

    from . import weights
    from .model import BeatThis

    net = BeatThis()
    net.load_state_dict(load_file(str(weights.ensure()), device="cpu"), strict=True)
    return net.to(device).eval()


# --- Running it -------------------------------------------------------------------


class Unavailable(Exception):
    """The model could not be had (no network for its first download)."""


def track(paths, device):
    """(beats, downbeats) in seconds of the song whose stems are `paths`
    (summed), from the model run in its own process; None if it failed.

    Raises:
        Unavailable: Its weights could not be downloaded.
    """
    request = {"stems": [str(p) for p in paths], "device": device}
    env = {**os.environ, "PYTHONUTF8": "1"}
    started = time.monotonic()
    with _lock:
        try:
            done = subprocess.run(
                [sys.executable, "-m", "stem_remover.beats"],
                input=json.dumps(request).encode(),
                capture_output=True,
                timeout=TIMEOUT,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired:
            log.error("Tracking the beats took over %d s; given up", TIMEOUT)
            return None
    tail = done.stderr.decode("utf-8", "replace")[-2000:]
    if done.returncode == EXIT_NO_WEIGHTS:
        log.error("The beat tracker has no model: %s", tail)
        raise Unavailable(tail)
    try:
        result = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        result = None
    if not _valid(result):
        log.error("Tracking the beats failed (exit %s): %s", done.returncode, tail)
        return None
    log.info(
        "Tracked %d beats in %.1f s", len(result["beats"]), time.monotonic() - started
    )
    return np.array(result["beats"], dtype=float), np.array(
        result["downbeats"], dtype=float
    )


def _valid(result):
    if not isinstance(result, dict) or result.get("version") != VERSION:
        return False
    for name in ("beats", "downbeats"):
        times = result.get(name)
        if not isinstance(times, list) or not all(
            isinstance(t, int | float) and np.isfinite(t) and t >= 0 for t in times
        ):
            return False
    times = result["beats"]
    return all(b > a for a, b in zip(times, times[1:], strict=False))
