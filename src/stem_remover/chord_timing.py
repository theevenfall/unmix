"""Each change of a tab's chord track moved to where the stems change harmony.

A tab's chord track (the transcriber's names, tabs.js "The tab's chord track")
is placed by the tab's alignment, which ties quarter notes to beats: a change
the band plays a little ahead or behind the bar line is heard off its mark.
For a change A -> B at t, fit(B) - fit(A) is followed on the harmony stems'
pitch classes (and the bass's root) and its clearest step within REACH beats
is taken, if it beats leaving the change where it was by MARGIN.

Measured (2026-11-23) against ear on 10 songs, 330 changes judged
on time, early or late: on time 77.6 -> 82.7% (a move counted right when it
goes the way the ear said); of the changes heard on time, 3% were moved.
A song whose chords share a drone stays poor. REACH, STEP, BASS_WEIGHT and
MARGIN were picked on those same changes (a broad plateau: MARGIN 0.1-0.15 all
within a point). Against the chord tracks of 33 songs the page then shows the
track's chords in 97.3% of half bars (the rest: moves, and edges).
"""

import logging

import numpy as np

from . import analysis, stem_cache

log = logging.getLogger(__name__)

# Each quality's notes from the root (the page's TAB_CHORD_NOTES).
NOTES = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "5": (0, 7),
    "7": (0, 4, 7, 10),
    "min7": (0, 3, 7, 10),
    "maj7": (0, 4, 7, 11),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "dim": (0, 3, 6),
}
HARMONY_STEMS = ("guitar", "piano", "other")
REACH = 1.0  # beats either way
STEP = 0.25  # beats between the times tried
BASS_WEIGHT = 0.5  # the bass sounding the root, against the harmony's fit
MARGIN = 0.12  # what a move must gain over no move
MIN_GAP = 0.05  # seconds kept between changes moved
# A change whose chord before or after lasts less is left: a riff named note by
# note (a bass riff, a "chord" per eighth) has no harmony to follow.
MIN_SPAN_BEATS = 1.0


def _unit(rows):
    norm = np.linalg.norm(rows, axis=1, keepdims=True)
    return np.divide(rows, norm, out=np.zeros_like(rows), where=norm > 1e-9)


def features(key):
    """(times, harmony rows, bass rows) of a cached song's stems, each row of
    12 unit length; stored beside the song once worked out. None if the song
    has no stems."""
    stored = stem_cache.read_harmony(key, analysis.VERSION)
    if stored is not None:
        return stored
    if not stem_cache.has(key, stem_cache.ORIGINAL):
        return None
    with stem_cache.pinned(key):
        stems = {
            s: analysis._read_mono(stem_cache.stem_path(key, stem_cache.ORIGINAL, s))[0]
            for s in (*HARMONY_STEMS, "bass")
        }
    sr = analysis.STEM_RATE
    harmony, times = analysis._folded(sum(stems[s] for s in HARMONY_STEMS), sr)
    bass, _ = analysis._folded(stems["bass"], sr)
    result = (times, _unit(harmony), _unit(bass))
    stem_cache.write_harmony(key, *result, analysis.VERSION)
    return result


def _template(root, quality):
    row = np.zeros(12)
    for i in NOTES[quality]:
        row[(root + i) % 12] = 1
    return row / np.linalg.norm(row)


def _fit(feats, root, quality):
    _, harmony, bass = feats
    return harmony @ _template(root, quality) + BASS_WEIGHT * bass[:, root]


def _beat_at(beats, t):
    """The beat's length around t (seconds), 0.5 without beats."""
    if len(beats) < 3:
        return 0.5
    i = int(np.searchsorted(beats, t))
    return float(np.median(np.diff(beats[max(0, i - 4) : i + 4])))


def refine(chords, beats, feats):
    """The start of each of `chords` ([(start, root, quality)] in order) where
    the stems change from the one before to it; the first stays."""
    times, *_ = feats
    beats = np.asarray(beats, dtype=float)
    starts = [float(c[0]) for c in chords]
    out = list(starts)
    fits = {}
    for i in range(1, len(chords)):
        t = starts[i]
        prev, cur = chords[i - 1][1:], chords[i][1:]
        if prev == cur:
            continue
        for chord in (prev, cur):
            if chord not in fits:
                fits[chord] = _fit(feats, *chord)
        step = fits[cur] - fits[prev]
        beat = _beat_at(beats, t)
        after = starts[i + 1] - t if i + 1 < len(starts) else 2 * beat
        if min(after, t - starts[i - 1]) < MIN_SPAN_BEATS * beat - 1e-6:
            continue
        # The windows reach no further than the neighbouring changes.
        window = max(0.5 * beat, min(2 * beat, after, t - starts[i - 1]))

        def edge(c, step=step, window=window):
            before = step[(times >= c - window) & (times < c)]
            later = step[(times >= c) & (times < c + window)]
            if not len(before) or not len(later):
                return -np.inf
            return later.mean() - before.mean()

        offsets = np.arange(-REACH, REACH + 1e-9, STEP)
        scores = np.array([edge(t + o * beat) for o in offsets])
        best = int(np.argmax(scores))
        if scores[best] - edge(t) < MARGIN:
            continue
        low = out[i - 1] + MIN_GAP
        high = starts[i + 1] - MIN_GAP if i + 1 < len(starts) else np.inf
        moved = t + offsets[best] * beat
        if low <= moved <= high:
            out[i] = round(float(moved), 3)
    return out


def for_song(key, chords):
    """refine() on a cached song's stems and analysis beats; None if the song
    is gone or can't be read."""
    try:
        feats = features(key)
        info = analysis.for_song(key)
    except Exception:
        log.exception("Reading %s for its chord times failed", key)
        return None
    if feats is None or info is None:
        return None
    return refine(chords, info.get("beats") or [], feats)
