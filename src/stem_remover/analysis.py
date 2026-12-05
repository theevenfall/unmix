"""Beats, tempo and key of a separated song, read from its cached stems.

The preview's metronome and count-in click on the song's own beats, and the
player shows its tempo and key. numpy only, no new dependency:

- Beats: Beat This!, a neural tracker run in its own process (beats/, a
  model downloaded once), heard on the whole mix; it also says each bar's
  first beat. Where it can't run (no network for its first download), the
  analysis' own: a log spectral-flux onset envelope of the drums and bass,
  its tempo by autocorrelation (weighted toward 120 BPM, as common beat
  trackers do), then dynamic-programming beat tracking (D. Ellis, "Beat
  Tracking by Dynamic Programming", 2007), kept at quarter notes: the kick
  and snare tell when the tracker kept half notes (beats on the snare only)
  or eighths, and move half notes on the snare onto 1 and 3. That one keeps
  one pulse for the whole song; by ear the model was better in 13 songs of
  16 where they differed (docs/analysis.md "Beats").
- Key: the chroma of the pitched stems (no drums) against the Krumhansl-
  Kessler major and minor profiles.
- Chords: per beat, the major or minor triad or power chord its pitch
  classes fit best (the bass's root counting extra), smoothed so passing
  notes don't flicker.
- Sections: where the song's pattern of repetitions changes, each part
  labelled like the earlier one it repeats (verse, chorus...: A, B, A, B).
- Chroma: the same pitch classes every CHROMA_HOP seconds, so the page can
  line an imported tab up with the song (js/tabs.js). A fixed time grid,
  not beats: a tab's tempo may change (say 90 to 200 BPM) where the beat
  tracker keeps one pulse, and the alignment then fights a 2:1 ratio for
  whole sections; on a time grid the ratio stays near 1 everywhere.
  The guitar and bass stems get their own (TRACK_STEMS): the page picks the
  tab's track that sounds most like its stem.

Computed once per song (about a second) and kept next to its stems.
"""

import logging
import time

import numpy as np
import soundfile as sf

from . import audio, devices, optin, stem_cache
from . import beats as beat_model

log = logging.getLogger(__name__)

VERSION = 15  # bump when results change: cached analyses are then redone
# An analysis made without the beat model (it couldn't be downloaded) is made
# again once this many seconds have passed, in case it can be had now.
MODEL_RETRY = 24 * 3600
# settings.json's switch for the beat model (the preferences): true or missing
# uses it, false tracks the beats here and never downloads it.
HOP = 512  # onset envelope frame: 11.6 ms at 44.1 kHz
_WINDOW = 2048
STEM_RATE = 44_100  # what both separators write
MIN_BPM, MAX_BPM = 60, 200
# Envelope frame i compares the windows starting at i and i + 1; its peak
# comes 34 ms before the hit is heard (half a window, plus the attack).
# Measured on synthetic kicks and snares at 70 to 174 BPM: every one within
# 3.5 ms of 34 ms. Beat times get it added. Re-measure if the envelope changes.
_ONSET_DELAY = 0.034
_TIGHTNESS = 100  # how strongly beats keep to the tempo (Ellis: 100)
# The tracker may keep half notes or eighth notes instead of quarters (of 24
# songs with a GP tab, 3 at half tempo, 5 at double, 1 at 4/3). The drums'
# kick and snare tell (_quarter_beats), measured against the tabs' tempos
# (2026-11):
_KICK_BAND = (30.0, 120.0)
_SNARE_BAND = (150.0, 400.0)
# Kick this much stronger halfway between beats than on them: half notes
# (beats on the snare, 2 and 4), so the halfway points are beats too. Every
# song tracked right stayed under 1.11; the three at half tempo, over 1.9.
_KICK_BETWEEN = 1.5
# Half notes on the snare with a kick that doesn't tell (a double bass drum
# on every eighth, in a fast metal song): the snare this much stronger
# on the beats than halfway, the kick at least this share as strong halfway as
# on them. The beats are 2 and 4: half a beat later, they are 1 and 3, where
# the bass, guitar and voice of that song hit hardest. Of 34 songs, only it
# passes both: every other with the snare over 3.5x kept the kick under 0.61.
_SNARE_ON = 3.5
_KICK_OFF = 0.85
# From this tempo up, every other beat this much weaker in kick and snare:
# eighth notes, so only the stronger ones are beats.
_EIGHTHS_BPM = 130
_EIGHTHS_ALTERNATION = 0.65
# A ternary feel: the rhythm's autocorrelation at three tracked beats this many
# times that at one. The tracker took two triplet eighths for the beat, so the
# beat is three of them: 3/2 of its period. A 6/8 ballad (6/8 feel,
# tracked at 143 BPM, its tab at 96): 2.09; every other song of 24 with tabs
# at most 1.02, of the 10 without, one at 1.50 (unknown: left alone), the
# rest at most 1.05.
_TRIPLE_AC = 1.8
# Beats are evened out over this many beats each side (_even_beats), where the
# beats before and after agree within _EVEN_AGREE of a beat on the place, and
# unless the beat is over _EVEN_REACH from it. Against 24 songs with tabs
# (against tabs, 2026-11): the typical difference between a beat's
# length and its neighbours' 1.35 -> 0.47% of a beat; beats over 8% off 2.45 ->
# 2.1% (those are jumps of the pulse itself: without _EVEN_AGREE they read
# 0.45%, smeared over the beats around); beats within 20 ms of an attack of
# the guitar, piano and other stems (which the tracker never hears) 43.8 ->
# 47.1%. 8 each side, twice over, drifted off those attacks (45.7%).
_EVEN_AROUND = 4
# Chords and parts read on the analysis' own beats move onto the beat model's
# when this close (a share of a beat): the chord views count them by the beats
# clicked. Without it, against the tabs, chords lasting an odd number of beats
# 4.1 -> 18.4% (one song, its beats the same within ms: +14.6).
_SNAP = 0.25
_EVEN_REACH = 0.25
_EVEN_AGREE = 0.08

_MAJOR = np.array(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]
)
_MINOR = np.array(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
)


def _frames(x, size, hop, chunk=1024):
    """Hann-windowed magnitude spectra of x, `chunk` frames at a time (a whole
    song at once would take hundreds of MB)."""
    if len(x) < size:
        x = np.pad(x, (0, size - len(x)))
    view = np.lib.stride_tricks.sliding_window_view(x, size)[::hop]
    window = np.hanning(size).astype(np.float32)
    for start in range(0, len(view), chunk):
        yield np.abs(np.fft.rfft(view[start : start + chunk] * window, axis=1))


def _bands(sr, count=40, low=30.0, high=11_000.0):
    """A (bins x bands) matrix of triangular bands evenly spaced in log
    frequency: each octave weighs about the same, so the many high bins of
    cymbals don't drown the kick and snare that mark the beat."""
    freqs = np.fft.rfftfreq(_WINDOW, 1 / sr)
    edges = np.geomspace(low, high, count + 2)
    matrix = np.zeros((len(freqs), count), dtype=np.float32)
    for b in range(count):
        lo, mid, hi = edges[b : b + 3]
        rise = (freqs - lo) / (mid - lo)
        fall = (hi - freqs) / (hi - mid)
        matrix[:, b] = np.clip(np.minimum(rise, fall), 0, None)
    return matrix / np.maximum(matrix.sum(axis=0), 1e-9)


def onset_envelope(x, sr):
    """Half-wave rectified flux of log band energies, one value per HOP
    samples; the value at i compares the windows starting at i and i + 1."""
    bands = _bands(sr)
    previous = None
    flux = []
    for mag in _frames(x, _WINDOW, HOP):
        logband = np.log1p(1000 * (mag.astype(np.float32) @ bands))
        if previous is not None:
            logband_all = np.vstack([previous[None], logband])
        else:
            logband_all = logband
        flux.append(np.maximum(0, np.diff(logband_all, axis=0)).mean(axis=1))
        previous = logband[-1]
    env = np.concatenate(flux) if flux else np.zeros(1)
    if env.size == 0:
        env = np.zeros(1)
    # Remove the slow trend, so loud passages don't swamp quiet ones. Under 64
    # values (a stem under ~0.74 s) "same" gives 64 back, not len(env): the
    # mean is the trend there (that once failed, and was retried on every open).
    if env.size >= 64:
        trend = np.convolve(env, np.ones(64) / 64, mode="same")
    else:
        trend = np.full_like(env, env.mean())
    env = np.maximum(0, env - trend)
    std = env.std()
    return env / std if std > 0 else env


def _band_onsets(x, sr, bands):
    """Onset flux of each (low, high) Hz band, frame-aligned with
    onset_envelope: one array per band, scaled to unit deviation."""
    freqs = np.fft.rfftfreq(_WINDOW, 1 / sr)
    picks = [(freqs >= low) & (freqs < high) for low, high in bands]
    previous = None
    flux = []
    for mag in _frames(x, _WINDOW, HOP):
        energy = np.stack([np.log1p(1000 * mag[:, p].mean(axis=1)) for p in picks], 1)
        start = energy[:1] if previous is None else previous[None]
        flux.append(np.maximum(0, np.diff(np.vstack([start, energy]), axis=0)))
        previous = energy[-1]
    out = np.concatenate(flux) if flux else np.zeros((1, len(bands)))
    return [b / (b.std() or 1.0) for b in out.T]


def _strength(env, times, sr):
    """The envelope's peak within 2 frames of each time (beat times, which
    carry _ONSET_DELAY)."""
    frames = np.round((np.asarray(times) - _ONSET_DELAY) * sr / HOP - 1).astype(int)
    frames = np.clip(frames, 0, len(env) - 1)
    return np.array([env[max(0, f - 2) : f + 3].max() for f in frames])


def _quarter_beats(beats, kick, snare, sr):
    """The beats at quarter notes: the tracked ones, the halfway points added
    when they are half notes, the halfway points instead when they are half
    notes on the snare (2 and 4) that the kick can't fill in, or every other
    one when they are eighths.
    `kick` and `snare`: the drums' _band_onsets in those bands."""
    if len(beats) < 8 or not (np.any(kick) or np.any(snare)):
        return beats  # too few, or silent drums: nothing to tell
    halfway = (beats[:-1] + beats[1:]) / 2
    on, between = _strength(kick, beats, sr), _strength(kick, halfway, sr)
    if on.size and between.size and between.mean() >= _KICK_BETWEEN * on.mean():
        both = np.empty(len(beats) + len(halfway))
        both[0::2], both[1::2] = beats, halfway
        return both
    s_on, s_between = _strength(snare, beats, sr), _strength(snare, halfway, sr)
    if (
        s_on.mean() >= _SNARE_ON * s_between.mean()
        and between.mean() >= _KICK_OFF * on.mean()
    ):
        first = beats[0] - (beats[1] - beats[0]) / 2
        return np.concatenate([[first], halfway]) if first >= 0 else halfway
    bpm = 60 / float(np.median(np.diff(beats)))
    hits = _strength(kick + snare, beats, sr)
    if bpm >= _EIGHTHS_BPM:
        even, odd = hits[0::2].mean(), hits[1::2].mean()
        if min(even, odd) < _EIGHTHS_ALTERNATION * max(even, odd):
            return beats[0::2] if even >= odd else beats[1::2]
    return beats


def _even_beats(beats):
    """The beats, each put where the _EVEN_AROUND before and after it say it
    falls at their tempo (the median of where each of them puts it): the
    tracker places a beat on the nearest onset frame, and a drummer's hit
    early or late by a hair made the pulse drawn and clicked uneven. Only
    where those before and those after agree (_EVEN_AGREE of a beat): where
    they don't, the pulse itself jumped (a held note, a new tempo) and the
    beats there stay as tracked, as does one over _EVEN_REACH from its place."""
    beats = np.asarray(beats, dtype=float)
    count = len(beats)
    if count < 2 * _EVEN_AROUND + 1:
        return beats
    spans = np.diff(beats)
    evened = beats.copy()
    for i in range(count):
        low, high = max(0, i - _EVEN_AROUND), min(count, i + _EVEN_AROUND + 1)
        period = float(np.median(spans[low : high - 1]))
        others = np.array([j for j in range(low, high) if j != i])
        places = beats[others] + (i - others) * period
        before, after = places[others < i], places[others > i]
        if (
            len(before)
            and len(after)
            and abs(np.median(before) - np.median(after)) > _EVEN_AGREE * period
        ):
            continue
        expected = float(np.median(places))
        if abs(beats[i] - expected) <= _EVEN_REACH * period:
            evened[i] = expected
    return evened


def _on_beats(rows, beats):
    """[start, end, ...] rows with their ends _snapped onto `beats`; a row left
    with no length is dropped (its neighbours meet where it was)."""
    ends = _snapped([t for r in rows for t in r[:2]], beats)
    out = []
    for k, r in enumerate(rows):
        start, end = round(ends[2 * k], 3), round(ends[2 * k + 1], 3)
        if end > start:
            out.append([start, end, *r[2:]])
    return out


def _snapped(times, beats):
    """Each time put on the nearest of `beats` when within _SNAP of a beat of
    it: chords read on the analysis' own beats, put on the beats clicked."""
    beats = np.asarray(beats, dtype=float)
    if len(beats) < 2:
        return [float(t) for t in times]
    spans = np.diff(beats)
    out = []
    for t in times:
        k = int(np.clip(np.searchsorted(beats, t), 1, len(beats) - 1))
        if t - beats[k - 1] < beats[k] - t:
            k -= 1
        span = spans[min(k, len(spans) - 1)]
        out.append(float(beats[k]) if abs(t - beats[k]) <= _SNAP * span else float(t))
    return out


def _moved(times, beats, evened):
    """Times told on `beats`, as they fall once the beats are `evened`."""
    if len(beats) < 2:
        return list(times)
    times = np.asarray(times, dtype=float)
    moved = np.interp(times, beats, evened)
    past = times > beats[-1]
    moved[past] = times[past] + evened[-1] - beats[-1]
    return [round(float(t), 3) for t in moved]


def _autocorrelation(env):
    n = len(env)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(env - env.mean(), size)
    return np.fft.irfft(spectrum * np.conj(spectrum), size)[:n]


def _ternary(env, sr, bpm):
    """The envelope's autocorrelation at three beats of `bpm` over that at one
    (each the peak within 2 frames): over _TRIPLE_AC, a ternary feel."""
    ac = _autocorrelation(env)
    lag = 60 * (sr / HOP) / bpm

    def peak(m):
        k = int(round(lag * m))
        return ac[max(0, k - 2) : k + 3].max() if k + 2 < len(ac) else 0.0

    one = peak(1)
    return float(peak(3) / one) if one > 0 else 0.0


def _ternary_beats(beats, accent, sr):
    """Beats tracked two triplet eighths apart, made three apart: every 1.5
    tracked beats (a half one halfway between two), on whichever of the three
    phases `accent` (kick and bass) is strongest. The tracked beats sit on the
    music; tracking again at the slower tempo lost them where the drums rest."""
    if len(beats) < 6:
        return beats
    index = np.arange(len(beats), dtype=float)
    best, chosen = -np.inf, beats
    for phase in (0.0, 0.5, 1.0):
        at = np.arange(phase, len(beats) - 1, 1.5)
        times = np.interp(at, index, beats)
        strength = float(_strength(accent, times, sr).mean())
        if strength > best:
            best, chosen = strength, times
    return chosen


def tempo(env, sr):
    """Beats per minute of an onset envelope, from its autocorrelation."""
    fps = sr / HOP
    n = len(env)
    ac = _autocorrelation(env)
    lags = np.arange(n)
    with np.errstate(divide="ignore"):
        bpm = 60 * fps / lags
    ok = (bpm >= MIN_BPM) & (bpm <= MAX_BPM)
    if not ok.any():
        return 120.0
    weight = np.exp(-0.5 * (np.log2(bpm[ok] / 120) / 0.9) ** 2)
    best = lags[ok][np.argmax(ac[ok] * weight)]
    # Refine the lag between frames with a parabola through its neighbours.
    if 0 < best < n - 1:
        a, b, c = ac[best - 1], ac[best], ac[best + 1]
        denominator = a - 2 * b + c
        if denominator < 0:
            best = best + 0.5 * (a - c) / denominator
    return float(60 * fps / best)


def track_beats(env, sr, bpm):
    """Beat times (seconds) by dynamic programming: each beat is an onset that
    lies about one period after the previous beat."""
    period = 60 * (sr / HOP) / bpm
    offsets = np.arange(-round(2 * period), -round(period / 2) + 1)
    penalty = -_TIGHTNESS * np.log(-offsets / period) ** 2
    n = len(env)
    score = env.astype(np.float64).copy()
    back = np.full(n, -1)
    for t in range(n):
        previous = t + offsets
        valid = previous >= 0
        if not valid.any():
            continue
        candidates = score[previous[valid]] + penalty[valid]
        k = int(np.argmax(candidates))
        if candidates[k] > 0:
            score[t] += candidates[k]
            back[t] = previous[valid][k]
    # The last beat: the best score within the final period.
    tail = max(0, n - int(round(period)))
    t = tail + int(np.argmax(score[tail:]))
    beats = []
    while t >= 0:
        beats.append(t)
        t = back[t]
    frames = np.array(beats[::-1], dtype=np.float64)
    # Between frames: the top of a parabola through each beat's neighbours.
    inner = (frames > 0) & (frames < n - 1)
    i = frames[inner].astype(int)
    a, b, c = env[i - 1], env[i], env[i + 1]
    curve = a - 2 * b + c
    with np.errstate(divide="ignore", invalid="ignore"):
        shift = np.where(curve < 0, 0.5 * (a - c) / curve, 0.0)
    frames[inner] += np.clip(shift, -0.5, 0.5)
    return (frames + 1) * HOP / sr + _ONSET_DELAY


def _pitch_classes(size, sr):
    """A (bins x 12) matrix folding a spectrum's 55 Hz-2 kHz bins into pitch
    classes (C = 0), where the notes of guitars, bass and keys are."""
    freqs = np.fft.rfftfreq(size, 1 / sr)
    keep = (freqs > 55) & (freqs < 2000)
    matrix = np.zeros((len(freqs), 12), dtype=np.float32)
    pitch_class = np.round(12 * np.log2(freqs[keep] / 440) + 9).astype(int) % 12
    matrix[np.flatnonzero(keep), pitch_class] = 1
    return matrix


def key(x, sr):
    """(pitch class 0-11 with C = 0, "major" or "minor", confidence) of x."""
    size, hop = 8192, 4096
    total = np.zeros(size // 2 + 1)
    count = 0
    for mag in _frames(x, size, hop, chunk=256):
        total += mag.sum(axis=0)
        count += len(mag)
    spectrum = total / max(count, 1)
    chroma = spectrum @ _pitch_classes(size, sr)
    if not chroma.any():
        return 0, "major", 0.0
    scores = []
    for tonic in range(12):
        for profile, mode in ((_MAJOR, "major"), (_MINOR, "minor")):
            r = np.corrcoef(np.roll(profile, tonic), chroma)[0, 1]
            scores.append((float(r), tonic, mode))
    r, tonic, mode = max(scores)
    return tonic, mode, round(r, 2)


_CHROMA_SIZE, _CHROMA_HOP = 8192, 2048  # 186 ms windows every 46 ms: low notes resolved
CHROMA_HOP = 0.2  # seconds per chroma row sent to the page
TRACK_STEMS = ("guitar", "bass")  # stems a tab's tracks are compared with


def _folded(x, sr):
    """(pitch classes per analysis window, each window's center in seconds)."""
    folded = np.concatenate(
        [
            mag @ _pitch_classes(_CHROMA_SIZE, sr)
            for mag in _frames(x, _CHROMA_SIZE, _CHROMA_HOP)
        ]
    )
    folded = np.sqrt(folded)  # loudness counts less than which notes
    # Window k covers [k * hop, k * hop + size): it is heard at its center.
    times = (np.arange(len(folded)) * _CHROMA_HOP + _CHROMA_SIZE / 2) / sr
    return folded, times


def chroma_frames(x, sr, hop=CHROMA_HOP, folded=None):
    """The pitch classes heard in each `hop` seconds of x, from 0: one row of
    12 per frame, scaled so its largest is 1; zeros where nothing pitched
    sounds. `folded` is _folded(x, sr), if already at hand."""
    folded, times = folded or _folded(x, sr)
    count = int(np.ceil(len(x) / sr / hop))
    which = np.minimum((times / hop).astype(int), count - 1)
    rows = np.zeros((count, 12))
    np.add.at(rows, which, folded)
    peak = rows.max(axis=1, keepdims=True)
    loud = peak[:, 0] > 1e-3 * max(float(peak.max()), 1e-12)
    rows[loud] /= peak[loud]
    rows[~loud] = 0
    return rows


# Intervals from the root. "5" is a power chord: root and fifth, no third,
# the rock guitar's staple (as major or minor it would be a coin toss).
QUALITIES = {"maj": (0, 4, 7), "min": (0, 3, 7), "5": (0, 7)}
_CHORD_GRID = 0.5  # seconds per step when there are no beats
_CHORD_SWITCH = 0.15  # what a new chord costs, against a step's fit of 0 to 1
# What a chord lasting an odd number of beats costs: chords change on the bar
# and half way, as a song book writes them (over
# a few tenths of a point against the tabs). Against 24 songs' tabs
# (against tabs) 0.3 took the chord time in such chords from 34% to
# 4%, root -0.15 and two notes -0.45 points; no other setting made up for it.
_CHORD_ODD = 0.3
_CHORD_MAX_STEPS = 16  # longest stretch weighed as one chord (longer ones join after)
_BASS_ROOT = 0.2  # how much the bass sounding a chord's root adds to its fit
_CHORD_SILENT = 0.02  # a step this much quieter than the loudest has no chord
_CHORD_REPEAT = 0.4  # how much a part's steps lean on its repeats' (same section label)
_CHORD_REPEAT_SLACK = 2  # steps a repeat may start early or late
_CHORD_SHARPEN = (
    1.5  # power on each step's pitch classes: its strongest notes count most
)
# What each chord note's fifth adds to its template, against the note's 1: the
# note's third harmonic, loud in distorted guitars, where it made the fifth
# pass for the root. Measured on 24 songs' tabs (2026-11): root 71.4 -> 72.7%,
# compatible 78.1 -> 81.0%; 0.3 to 0.65 all helped, 0.9 made it worse.
_CHORD_HARMONIC = 0.5


def _chord_templates():
    """(roots, qualities, unit 12-vectors) of every chord of QUALITIES: its
    notes, each with its fifth at _CHORD_HARMONIC (the third harmonic)."""
    roots, qualities, rows = [], [], []
    for root in range(12):
        for quality, intervals in QUALITIES.items():
            row = np.zeros(12)
            for i in intervals:
                row[(root + i) % 12] += 1
                row[(root + i + 7) % 12] += _CHORD_HARMONIC
            roots.append(root)
            qualities.append(quality)
            rows.append(row / np.linalg.norm(row))
    return np.array(roots), qualities, np.array(rows)


def _per_step(folded, times, edges):
    """The pitch classes summed over each step [edges[i], edges[i + 1])."""
    steps = np.zeros((len(edges) - 1, 12))
    which = np.searchsorted(edges, times, side="right") - 1
    inside = (which >= 0) & (which < len(steps))
    np.add.at(steps, which[inside], folded[inside])
    return steps


def _like_repeats(unit, bass_unit, edges, parts):
    """unit/bass_unit with each part's steps leaning on (_CHORD_REPEAT) the
    average of every part of its label at the same place, each repeat lined
    up within _CHORD_REPEAT_SLACK steps: a chorus is played alike every time,
    and its stray notes average out."""
    unit, bass_unit = unit.copy(), bass_unit.copy()
    spans = {}
    for start, end, label in parts:
        a, b = np.searchsorted(edges, [start, end])
        if b - a >= 4:
            spans.setdefault(label, []).append((int(a), int(b)))
    n = len(unit)
    for found in spans.values():
        if len(found) < 2:
            continue
        length = min(b - a for a, b in found)
        first = found[0][0]
        starts = []
        for a, _ in found:
            # The shift that makes this repeat sound most like the first.
            shifts = [
                d
                for d in range(-_CHORD_REPEAT_SLACK, _CHORD_REPEAT_SLACK + 1)
                if a + d >= 0 and a + d + length <= n
            ]
            starts.append(
                max(
                    shifts,
                    key=lambda d, a=a: float(
                        np.sum(
                            unit[a + d : a + d + length] * unit[first : first + length]
                        )
                    ),
                )
                + a
            )
        mean = np.mean([unit[s : s + length] for s in starts], axis=0)
        bass_mean = np.mean([bass_unit[s : s + length] for s in starts], axis=0)
        for s in starts:
            unit[s : s + length] = (1 - _CHORD_REPEAT) * unit[
                s : s + length
            ] + _CHORD_REPEAT * mean
            bass_unit[s : s + length] = (1 - _CHORD_REPEAT) * bass_unit[
                s : s + length
            ] + _CHORD_REPEAT * bass_mean
    return unit, bass_unit


def chords(harmony, bass, sr, beats, folded=None, parts=None):
    """The chords of a song, on its beats: [[start, end, root, quality]]
    (seconds, pitch class with C = 0, a key of QUALITIES), only where one
    sounds. `harmony` is the pitched stems (the bass among them: without
    it, power chords and fast changes read worse against Guitar Pro tabs);
    the bass alone adds _BASS_ROOT. `folded` is (_folded(harmony),
    _folded(bass)), if at hand; `parts` the song's sections(), if known.

    A chord is chosen for a whole stretch of beats, from every note in it,
    so an arpeggio counts as its chord and not as the note on each beat.
    The song is cut into the stretches that fit best, each new chord costing
    _CHORD_SWITCH: it changes only when the music clearly does. The bass
    sounding a chord's root adds to its fit; repeats of a part lean on each
    other (_like_repeats). Sevenths and the like show as their triad.
    """
    duration = len(harmony) / sr
    edges = np.asarray(beats, dtype=float)
    if len(edges) < 2:
        edges = np.arange(0.0, duration, _CHORD_GRID)
    edges = np.append(edges[edges < duration], duration)
    if len(edges) < 2:
        return []
    high, low = folded or (_folded(harmony, sr), _folded(bass, sr))
    steps = _per_step(*high, edges)
    low = _per_step(*low, edges)
    energy = np.linalg.norm(steps, axis=1)
    sounding = energy > _CHORD_SILENT * max(float(energy.max()), 1e-12)
    roots, qualities, templates = _chord_templates()
    sharp = steps**_CHORD_SHARPEN  # stray notes of a melody or arpeggio weigh less
    unit = sharp / np.maximum(np.linalg.norm(sharp, axis=1), 1e-12)[:, None]
    bass_unit = low / np.maximum(low.max(axis=1, keepdims=True), 1e-12)
    unit[~sounding] = 0
    bass_unit[~sounding] = 0
    if parts:
        unit, bass_unit = _like_repeats(unit, bass_unit, edges, parts)
    # Running sums: a stretch's notes and bass in two subtractions.
    notes = np.vstack([np.zeros(12), np.cumsum(unit, axis=0)])
    basses = np.vstack([np.zeros(12), np.cumsum(bass_unit, axis=0)])
    n = len(unit)
    best = np.full(n + 1, -np.inf)
    best[0] = 0.0
    came = np.zeros(n + 1, dtype=int)  # where the stretch ending here starts
    pick = np.full(n + 1, -1)  # its chord; -1: silence
    run = 0  # sounding steps right before the current one
    for j in range(1, n + 1):
        if not sounding[j - 1]:
            best[j], came[j], pick[j], run = best[j - 1], j - 1, -1, 0
            continue
        run += 1
        lengths = np.arange(1, min(run, _CHORD_MAX_STEPS) + 1)
        starts = j - lengths
        # Per stretch and chord: how well each of its steps fits the chord, summed
        # (a step's fit is linear in its notes: a sum of steps' notes is enough).
        fit = (notes[j] - notes[starts]) @ templates.T
        fit += _BASS_ROOT * (basses[j] - basses[starts])[:, roots]
        total = best[starts][:, None] + fit - _CHORD_SWITCH
        if _CHORD_ODD:
            total -= (_CHORD_ODD * (lengths % 2))[:, None]
        k, chord = np.unravel_index(int(np.argmax(total)), total.shape)
        best[j], came[j], pick[j] = total[k, chord], starts[k], chord
    stretches = []
    j = n
    while j > 0:
        stretches.append((came[j], j, pick[j]))
        j = came[j]
    # Touching stretches on one root are one chord (A, A5, A is A): its
    # quality the triad heard longest, else the power chord. A power chord
    # is a triad without its third, so it never contradicts one.
    runs = []
    for a, b, chord in reversed(stretches):
        if chord < 0:
            continue
        start, end = round(float(edges[a]), 3), round(float(edges[b]), 3)
        if runs and runs[-1]["root"] == roots[chord] and runs[-1]["end"] == start:
            runs[-1]["end"] = end
        else:
            runs.append({"start": start, "end": end, "root": roots[chord], "time": {}})
        heard = runs[-1]["time"]
        heard[qualities[chord]] = heard.get(qualities[chord], 0.0) + end - start
    found = []
    for run in runs:
        triads = {q: t for q, t in run["time"].items() if q != "5"}
        quality = max(triads, key=triads.get) if triads else "5"
        found.append([run["start"], run["end"], int(run["root"]), quality])
    return found


_SECTION_CONTEXT = 8  # beats each beat's description spans: a progression, not a chord
_SECTION_NEIGHBOURS = 0.04  # share of the song's beats each beat may recur at
_SECTION_SMOOTH = 4.0  # beats: how far the repetition pattern is blurred in time
_SECTION_MIN = 12  # beats: shorter parts are not sections
_SECTION_PEAK = 0.25  # a boundary's novelty: at least this share of the largest
_SECTION_SAME = 0.5  # parts whose beats recur at each other this often are one part
_SECTION_SLACK = 2  # beats a repeat may be early or late
_SECTION_LOUDNESS = 0.5  # weight of loudness against pitch classes
# Steps compared all against all: past this, two beats make a step (1200^2
# floats is 11 MB; a 30-minute song at 200 BPM has 6000 beats).
_SECTION_MAX_STEPS = 1200


def _beat_features(mix, folded, bass_folded, sr, edges):
    """Per step: its pitch classes, its bass's, and its loudness, each scaled
    to a unit vector or 0..1, then each step joined with the ones around it
    (_SECTION_CONTEXT), so a step says which progression it is part of."""
    rows = []
    for high, low in ((folded, 1.0), (bass_folded, 0.5)):
        steps = _per_step(*high, edges)
        norm = np.linalg.norm(steps, axis=1, keepdims=True)
        rows.append(low * steps / np.maximum(norm, 1e-12))
    bounds = np.round(edges * sr).astype(int)
    power = np.concatenate([[0.0], np.cumsum(mix.astype(np.float64) ** 2)])
    span = np.maximum(np.diff(bounds), 1)
    rms = np.sqrt((power[bounds[1:]] - power[bounds[:-1]]) / span)
    db = 20 * np.log10(np.maximum(rms, 1e-6))
    rows.append(_SECTION_LOUDNESS * np.clip((db - db.max() + 30) / 30, 0, 1)[:, None])
    features = np.hstack(rows)
    # Centred on the step, so a boundary shows where it is, not before it.
    back = _SECTION_CONTEXT // 2
    padded = np.vstack(
        [
            np.repeat(features[:1], back, 0),
            features,
            np.repeat(features[-1:], _SECTION_CONTEXT - back - 1, 0),
        ]
    )
    return np.hstack([padded[k : k + len(features)] for k in range(_SECTION_CONTEXT)])


def _recurrence(features):
    """Which steps recur where: each step linked to the steps elsewhere that
    sound most like it, both ways (mutual nearest neighbours)."""
    count = len(features)
    unit = features / np.maximum(np.linalg.norm(features, axis=1, keepdims=True), 1e-12)
    similar = unit @ unit.T
    near = (
        np.abs(np.arange(count)[:, None] - np.arange(count)[None, :]) < _SECTION_CONTEXT
    )
    similar[near] = -np.inf  # overlapping descriptions are alike by construction
    k = max(2, int(round(_SECTION_NEIGHBOURS * count)))
    nearest = np.zeros((count, count), dtype=bool)
    rows = np.arange(count)[:, None]
    nearest[rows, np.argpartition(-similar, k, axis=1)[:, :k]] = True
    return (nearest & nearest.T).astype(np.float32)


def _novelty(linked):
    """How much each step starts something new: where the song's pattern of
    repetitions changes ("structure features", Serrà et al., 2012). Seen as
    lags (how long ago, or ahead, each link is), the pattern stays put within
    a part, even while its chords change, and shifts where another starts."""
    count = len(linked)
    rows = np.arange(count)[:, None]
    lags = linked[rows, (rows + np.arange(count)[None, :]) % count]
    # Blurred in time by a Gaussian, edges held: a sum of shifted copies.
    reach = int(3 * _SECTION_SMOOTH)
    padded = np.pad(lags, ((reach, reach), (0, 0)), mode="edge")
    weights = np.exp(-0.5 * (np.arange(-reach, reach + 1) / _SECTION_SMOOTH) ** 2)
    pattern = sum(
        w * padded[k : k + count] for k, w in enumerate(weights / weights.sum())
    )
    change = np.concatenate([[0.0], (np.diff(pattern, axis=0) ** 2).sum(axis=1)])
    return change / max(float(change.max()), 1e-12)


def _boundaries(novelty):
    """Steps where a section starts, 0 included: novelty peaks of at least
    _SECTION_PEAK, at least _SECTION_MIN steps from each other and the ends."""
    chosen = []
    for i in np.argsort(-novelty):
        if novelty[i] < _SECTION_PEAK:
            break
        if i < _SECTION_MIN or len(novelty) - i < _SECTION_MIN:
            continue
        if all(abs(i - j) >= _SECTION_MIN for j in chosen):
            chosen.append(int(i))
    return [0] + sorted(chosen)


def _repeated_from(linked, part):
    """Where part (a, b) best repeats something earlier: (how surely, 0 to 1;
    the step its match starts at). How surely is the share of its beats
    that recur at the beat as far back, within _SECTION_SLACK: a diagonal
    stripe in the recurrence matrix. Any earlier stretch counts, however the
    song was cut there."""
    a, b = part
    length = b - a
    if a < length:
        return 0.0, None
    # A link counts if it is within the slack of the diagonal.
    dilated = linked.copy()
    for shift in range(1, _SECTION_SLACK + 1):
        dilated[:, shift:] = np.maximum(dilated[:, shift:], linked[:, :-shift])
        dilated[:, :-shift] = np.maximum(dilated[:, :-shift], linked[:, shift:])
    starts = a - length + 1  # matches that end before the part starts
    score = np.zeros(starts)
    for t in range(length):
        score += dilated[t : t + starts, a + t]
    best = int(np.argmax(score))
    return float(score[best] / length), best


def sections(mix, sr, beats, folded, bass_folded):
    """The parts of a song: [[start, end, label]] in seconds, label 0, 1, 2...
    by first appearance; parts with the same label sound alike (a chorus
    and its repeats). `folded`/`bass_folded` are _folded() of the pitched
    stems and of the bass.

    Each beat is described by the pitch classes and loudness of it and the
    next few; boundaries are where the pattern of repetitions changes
    (_novelty), and a part takes the label of the earlier part it repeats
    (_repeated_from).
    """
    duration = len(mix) / sr
    edges = np.asarray(beats, dtype=float)
    if len(edges) < 2:
        edges = np.arange(0.0, duration, _CHORD_GRID)
    edges = np.append(edges[edges < duration], duration)
    while len(edges) - 1 > _SECTION_MAX_STEPS:
        edges = np.append(edges[:-1:2], duration)
    if len(edges) - 1 < 2 * _SECTION_MIN:
        return []
    features = _beat_features(mix, folded, bass_folded, sr, edges)
    linked = _recurrence(features)
    starts = _boundaries(_novelty(linked))
    parts = list(zip(starts, starts[1:] + [len(features)], strict=True))
    labels = []
    for part in parts:
        surely, at = _repeated_from(linked, part)
        if surely >= _SECTION_SAME:
            # The label of the part the match's middle falls in.
            middle = at + (part[1] - part[0]) // 2
            labels.append(
                # (labels so far: shorter than parts, on purpose)
                next(
                    lab
                    for (a, b), lab in zip(parts, labels, strict=False)
                    if a <= middle < b
                )
            )
        else:
            labels.append(max(labels, default=-1) + 1)
    found = []
    for (a, b), label in zip(parts, labels, strict=True):
        if found and found[-1][2] == label:  # a part played twice in a row is one
            found[-1][1] = round(float(edges[b]), 3)
        else:
            found.append([round(float(edges[a]), 3), round(float(edges[b]), 3), label])
    # Labels by first appearance again: merging may have dropped some.
    order = list(dict.fromkeys(label for _, _, label in found))
    return [[start, end, order.index(label)] for start, end, label in found]


def analyze(stems, model=None):
    """{"version", "bpm", "beats", "downbeats", "beat_source", "accents",
    "key", "mode", "key_confidence", "chroma_hop", "chroma", "stem_chroma",
    "chords", "sections"} of the stems in `stems` ({stem name: (mono float32
    samples, rate)}); "chroma" has a row of 12 every "chroma_hop" seconds
    (chroma_frames) of the pitched stems together, "stem_chroma" the same per
    stem of TRACK_STEMS; "chords" is chords(), "sections" sections().
    `model`: (beats, downbeats) from the beat model (model_beats): the beats
    clicked and the bars ("beat_source" "beat_this"); else those are the
    analysis' own ("tracker") and "downbeats" is []. Chords and sections are
    always read on the analysis' own beats, which their settings were tuned on:
    on the model's, against the tabs (2026-11-24), root 73.3 -> 72.1% (one song
    -26 at 87 BPM instead of 117: fewer slots for its chords) and parts F
    0.546 -> 0.523."""
    drums, sr = stems["drums"]
    kick, snare = _band_onsets(drums, sr, (_KICK_BAND, _SNARE_BAND))
    env = onset_envelope(drums + stems["bass"][0], sr)
    bpm = tempo(env, sr)
    tracked = track_beats(env, sr, bpm)
    tracked = tracked[tracked >= 0]
    if _ternary(env, sr, bpm) >= _TRIPLE_AC and bpm * 2 / 3 >= MIN_BPM:
        tracked = _ternary_beats(
            tracked, kick + _band_onsets(stems["bass"][0], sr, (_BASS_BAND,))[0], sr
        )
    heard = _quarter_beats(tracked, kick, snare, sr)
    grid = _even_beats(heard)  # where the chords and parts are moved to
    downbeats = []
    if model is not None and len(model[0]) >= _MODEL_MIN_BEATS:
        source = "beat_this"
        clicked = np.asarray(model[0], dtype=float)
        beats = _even_beats(clicked)
        downbeats = _moved(model[1], clicked, beats) if len(model[1]) else []
    else:
        source = "tracker"
        beats = grid
    pitched = sum(stems[s][0] for s in ("bass", "guitar", "piano", "other"))
    tonic, mode, confidence = key(pitched, sr)
    # Each stem's spectra are worked out once, for its chroma and the chords.
    folded = {s: _folded(stems[s][0], sr) for s in TRACK_STEMS}
    folded["pitched"] = _folded(pitched, sr)
    # The parts first: a part's repeats steady its chords.
    # On the tracker's own beats, which its settings were tuned on: on the
    # quarter notes, F fell 0.54 -> 0.537 (a metal song, at half notes, 0.78 -> 0.61).
    parts = sections(pitched + drums, sr, tracked, folded["pitched"], folded["bass"])
    # The chords too are read on the beats as tracked (evened ones read 0.7
    # points worse against the tabs); both then move with their beats.
    found = chords(
        pitched, stems["bass"][0], sr, heard, (folded["pitched"], folded["bass"]), parts
    )
    chord_times = _moved([t for c in found for t in c[:2]], heard, grid)
    found = [
        [chord_times[2 * k], chord_times[2 * k + 1], c[2], c[3]]
        for k, c in enumerate(found)
    ]
    part_times = _moved([t for p in parts for t in p[:2]], heard, grid)
    parts = [
        [part_times[2 * k], part_times[2 * k + 1], p[2]] for k, p in enumerate(parts)
    ]
    if source == "beat_this":
        found = _on_beats(found, beats)
        parts = _on_beats(parts, beats)
    (bass_on,) = _band_onsets(stems["bass"][0], sr, (_BASS_BAND,))
    hits = accents(beats, kick, snare, bass_on, sr)
    bpm = 120.0
    if len(beats) > 1:  # the tempo heard: the beats' own median spacing
        bpm = 60 / float(np.median(np.diff(beats)))
    return {
        "version": VERSION,
        "bpm": round(bpm, 1),
        "beats": [round(float(b), 3) for b in beats],
        "downbeats": downbeats,
        "beat_source": source,
        "accents": hits,
        "key": tonic,
        "mode": mode,
        "key_confidence": confidence,
        "chroma_hop": CHROMA_HOP,
        "chroma": _rounded(chroma_frames(pitched, sr, folded=folded["pitched"])),
        "stem_chroma": {
            s: _rounded(chroma_frames(stems[s][0], sr, folded=folded[s]))
            for s in TRACK_STEMS
        },
        "chords": found,
        "sections": parts,
    }


# Bass notes' attacks: its onset flux over the bass's whole range.
_BASS_BAND = (30.0, 300.0)


def accents(beats, kick, snare, bass, sr):
    """Per beat, how hard [kick, snare, bass] hit on it, each 0-1 (its
    strength over the song's 95th percentile, capped): the page tells the
    bar's first beat by them (tabs.js "Bar lines from the audio")."""
    if len(beats) == 0:
        return []
    rows = []
    for env in (kick, snare, bass):
        hit = _strength(env, beats, sr)
        top = float(np.percentile(hit, 95)) or 1.0
        rows.append(np.clip(hit / top, 0, 1))
    return [[round(float(v), 2) for v in row] for row in np.stack(rows, 1)]


def _rounded(rows):
    return [[round(float(v), 2) for v in row] for row in rows]


def _read_mono(path):
    if path.suffix == ".flac":  # a variant stored before MP3
        x, sr = sf.read(str(path), dtype="float32", always_2d=True)
        return x.mean(axis=1), sr
    return audio.decode(path, STEM_RATE).mean(axis=0), STEM_RATE


# The beat model hears the whole mix, as it was trained.
_MIX = ("drums", "bass", "guitar", "piano", "other", "vocals")
_MODEL_MIN_BEATS = 8  # fewer (a short clip, silence): the analysis' own tracker


def beat_model_on():
    """Whether analyses use the beat model: off until the user accepts its
    notice (optin.BEAT_MODEL); its weights are never downloaded before."""
    return optin.is_on(optin.BEAT_MODEL)


def set_beat_model(on):
    """Use the beat model or not from now on; each song's analysis is made
    again the next time it is asked for (_fresh)."""
    optin.set_on(optin.BEAT_MODEL, on)


def model_beats(key):
    """(beats, downbeats) of a cached song from the beat model, or None if it
    is turned off, failed or could not be had (the analysis then tracks the
    beats itself)."""
    if not beat_model_on():
        return None
    paths = [stem_cache.stem_path(key, stem_cache.ORIGINAL, s) for s in _MIX]
    try:
        return beat_model.track(paths, devices.current().type)
    except beat_model.Unavailable:
        return None


def _fresh(cached):
    """Whether a stored analysis can be used as it is: of this version and
    made as the beat model's switch now says. Switched on: with the model's
    beats, or tried without them in the last MODEL_RETRY (an analysis made
    while it was off has no "beat_tried": made again at once). Switched off:
    with the analysis' own beats."""
    if cached is None or cached.get("version") != VERSION:
        return False
    by_model = cached.get("beat_source") == "beat_this"
    if not beat_model_on():
        return not by_model
    if by_model:
        return True
    return time.time() - float(cached.get("beat_tried") or 0) < MODEL_RETRY


def for_song(key):
    """The analysis of a cached song: from its cache, else computed now and
    stored. None if the song left the cache or the analysis failed (the
    preview works without it)."""
    cached = stem_cache.read_analysis(key)
    if _fresh(cached):
        return cached
    with stem_cache.render_lock(key, "analysis"):
        cached = stem_cache.read_analysis(key)
        if _fresh(cached):
            return cached
        try:
            with stem_cache.pinned(key):
                if not stem_cache.has(key, stem_cache.ORIGINAL):
                    return None
                stems = {
                    s: _read_mono(stem_cache.stem_path(key, stem_cache.ORIGINAL, s))
                    for s in ("drums", "bass", "guitar", "piano", "other")
                }
                wanted = beat_model_on()
                result = analyze(stems, model_beats(key) if wanted else None)
            if wanted and result["beat_source"] != "beat_this":
                result["beat_tried"] = round(time.time())
            stem_cache.write_analysis(key, result)
            return result
        except Exception:
            log.exception("Analyzing %s failed", key)
            return None
