"""Whether a song's guitar stem holds different guitars across the stereo field.

Rock often has two rhythm guitars hard left and right and a lead in the centre.
Splitting the stem by pan (as the RePAN plugin does) only helps when those
play different things: a part recorded twice and panned L and R (double
tracking) splits into two copies of the same part. numpy only:

- Per time-frequency bin of the stereo stem, its pan (the L/R magnitude
  ratio) and the channels' in-phase coherence over ~90 ms. A coherent bin
  not hard to one side is C (one source in both channels, wherever panned);
  the rest stays in each channel, as L and R: a bin both sides play at once
  (balanced, phases unrelated) counts in both.
- Per stream (L, C, R), each beat's pitch classes and an onset envelope.
- Per two bars, the streams carrying a real share of the guitar, and each
  pair of them compared: pitch classes beat by beat and onsets (within two
  frames). A double-tracked part matches on both (same notes, same rhythm,
  takes a few ms apart, phases unrelated); different parts don't.
- The verdict: "mono" (one guitar stream: nothing to split), "same" (L and
  R, maybe C, playing the same: double tracking or a stereo effect, nothing
  worth splitting) or "different", with a confidence and the stretches
  where the streams differ.

split() then cuts the stem into those three streams (masks on the STFT that
add back up to the stem).

Computed on demand (a couple of seconds a song) and kept next to the stems.
"""

import logging
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

from . import analysis, audio, stem_cache

log = logging.getLogger(__name__)

VERSION = 1  # bump when results change: stored verdicts are then redone
RATE = 22_050  # enough for pitch classes and attacks, half the work
STEM_RATE = 44_100  # what both separators write: split() works at it
_WINDOW, _HOP = 2048, 256  # 93 ms windows every 11.6 ms
STREAMS = ("L", "C", "R")
VERDICTS = ("mono", "same", "different")
# Pan of a bin: -1 hard left, 0 centre, +1 hard right (from atan2(|R|, |L|)).
# A coherent bin is C unless it is hard to one side: from _SIDE_START (one
# channel ~11 dB over the other) less, past _SIDE_FULL (~20 dB) not at all.
# (Coherent bins at a milder pan taken as sides made a guitar panned half
# left read as two guitars playing the same.)
_SIDE_START, _SIDE_FULL = 0.6, 0.8
# The coherence (real part of the cross-spectrum over +-_SMOOTH frames,
# normalised) a bin needs to be C, ramping from _COHERENT_START. With 0.5 to
# 0.9, two takes of one part (or a copy under a wandering 0-25 ms delay) put
# 12-20% of the guitar in C, read as a third guitar; with 0.8 to 0.97, 5-10%.
_COHERENT_START, _COHERENT_FULL = 0.8, 0.97
_SMOOTH = 4  # frames each side (46 ms)
_LOW_HZ, _HIGH_HZ = 80.0, 5000.0  # where a guitar's notes and attacks are
_BEATS_PER_BLOCK = 8  # two bars of 4/4
_BLOCK_SECONDS = 4.0  # without beats
# A stream takes part in a block with at least this share of its guitar
# energy (C, leakier, needs more); a block counts when its guitar is no more
# than _QUIET_DB under the song's loudest block.
_ACTIVE_SHARE = (0.15, 0.25, 0.15)  # L, C, R
_QUIET_DB = 30.0
# Two streams play the same part when their similarity reaches _SAME:
# _CHROMA_WEIGHT of their per-beat pitch-class correlation, the rest their
# onsets' (both floored at 0). Measured on 4 songs' real guitar stems made
# into cases (2026-11): L/R a copy under a wandering 0-25/40 ms delay
# 0.90-0.96; another stretch of the same song (32 beats on: same key, tempo
# and sound) 0.28-0.40; another song 0.13-0.20; a lead added in the centre
# over such a double, C against the sides 0.05-0.19. C pairs sit lower even
# when alike (C is sparse, and a lead's stereo delay puts its echoes in the
# sides). Onsets weigh less: delays and leaking bins blur them, notes less.
_SAME = {"LR": 0.6, "LC": 0.55, "CR": 0.55}
_CHROMA_WEIGHT = 0.75
_ONSET_SLACK = 2  # frames (23 ms) two takes' attacks may be apart
# The song is "different" when the streams differ over _DIFFERENT_SHARE of
# its guitar time and at least _MIN_SPAN_SECONDS of it; "same" when at least
# _WIDE_SHARE of its guitar time has two streams or more.
_DIFFERENT_SHARE = 0.15
_MIN_SPAN_SECONDS = 15.0
_WIDE_SHARE = 0.25
_SPAN_GAP = 6.0  # seconds between differing blocks still one stretch
_MIN_SPAN = 4.0  # shortest stretch listed


def _windows(x, size, hop):
    """Frames of each channel of stereo x: (left, right) sliding views."""
    if x.shape[1] < size:
        x = np.pad(x, ((0, 0), (0, size - x.shape[1])))
    return (
        np.lib.stride_tricks.sliding_window_view(x[0], size)[::hop],
        np.lib.stride_tricks.sliding_window_view(x[1], size)[::hop],
    )


def _spectra(x, size=_WINDOW, hop=_HOP, chunk=512):
    """(left, right) complex spectra of stereo x, `chunk` frames at a time."""
    window = np.hanning(size).astype(np.float32)
    left, right = _windows(x, size, hop)
    for start in range(0, len(left), chunk):
        stop = start + chunk
        yield (
            np.fft.rfft(left[start:stop] * window, axis=1),
            np.fft.rfft(right[start:stop] * window, axis=1),
        )


def _smooth(x):
    """x (frames, bins) summed over _SMOOTH frames each side."""
    c = np.cumsum(np.pad(x, ((_SMOOTH + 1, _SMOOTH), (0, 0)), mode="edge"), axis=0)
    return c[2 * _SMOOTH + 1 :] - c[: -2 * _SMOOTH - 1]


def _ramp(x, start, full):
    return np.clip((x - start) / (full - start), 0.0, 1.0)


def centre_weight(left, right):
    """Per bin of the spectra (frames, bins), 0-1: how much of it is C, one
    source in both channels (the rest stays in its channel, as L or R)."""
    ml, mr = np.abs(left), np.abs(right)
    pan = np.arctan2(mr, ml) * (4 / np.pi) - 1
    # In-phase coherence over _SMOOTH frames each side: one source in both
    # channels stays near 1, two takes (phases unrelated) or a wandering
    # delay fall towards 0.
    cross = _smooth(np.real(left * np.conj(right)))
    cos = cross / np.sqrt(np.maximum(_smooth(ml**2) * _smooth(mr**2), 1e-24))
    sided = _ramp(np.abs(pan), _SIDE_START, _SIDE_FULL)
    return (1 - sided) * _ramp(cos, _COHERENT_START, _COHERENT_FULL)


def _matrices(sr):
    """(bins kept, pitch-class matrix, band matrix) for the spectra."""
    freqs = np.fft.rfftfreq(_WINDOW, 1 / sr)
    keep = np.flatnonzero((freqs >= _LOW_HZ) & (freqs <= _HIGH_HZ))
    f = freqs[keep]
    classes = np.zeros((len(keep), 12), dtype=np.float32)
    classes[
        np.arange(len(keep)), np.round(12 * np.log2(f / 440) + 9).astype(int) % 12
    ] = 1
    classes[f > 2000] = 0  # pitch classes from the notes, not their harmonics
    edges = np.geomspace(_LOW_HZ, _HIGH_HZ, 25)
    bands = np.zeros((len(keep), 24), dtype=np.float32)
    which = np.clip(np.searchsorted(edges, f) - 1, 0, 23)
    bands[np.arange(len(keep)), which] = 1
    return keep, classes, bands


def stream_features(x, sr):
    """Per frame and stream (L, C, R): pitch classes (frames, 3, 12), band
    energies (frames, 3, 24) and energy (frames, 3); and per frame the
    guitar's whole energy (frames,)."""
    keep, classes, bands = _matrices(sr)
    pcs, bnd, energy, total = [], [], [], []
    for left, right in _spectra(x):
        left, right = left[:, keep], right[:, keep]
        ml, mr = np.abs(left), np.abs(right)
        power = ml**2 + mr**2
        w_centre = centre_weight(left, right)
        # The sides keep each channel's own bins but the centre's: a bin
        # both sides play at once (balanced, phases unrelated) is in both.
        rest = 1 - w_centre
        part = np.stack([ml**2 * rest, power * w_centre, mr**2 * rest], axis=1)
        energy.append(part.sum(axis=2))
        total.append(power.sum(axis=1))
        mag = np.sqrt(part)
        pcs.append(mag @ classes)
        bnd.append(part @ bands)
    return (
        np.concatenate(pcs).astype(np.float32),
        np.concatenate(bnd).astype(np.float32),
        np.concatenate(energy),
        np.concatenate(total),
    )


def _onsets(bands):
    """Half-wave rectified flux of log band energies, per frame and stream,
    widened by _ONSET_SLACK frames so takes a few ms apart still meet."""
    logs = np.log1p(bands / max(float(bands.mean()), 1e-12))
    flux = np.maximum(0, np.diff(logs, axis=0, prepend=logs[:1])).sum(axis=2)
    widened = flux.copy()
    for k in range(1, _ONSET_SLACK + 1):
        widened[k:] = np.maximum(widened[k:], flux[:-k])
        widened[:-k] = np.maximum(widened[:-k], flux[k:])
    return widened  # (frames, 3)


def _corr(a, b):
    a, b = a - a.mean(), b - b.mean()
    den = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / den) if den > 0 else 0.0


def _edges(beats, frames, sr):
    """Block edges in frames: every _BEATS_PER_BLOCK beats, else a fixed grid."""
    per_second = sr / _HOP
    end = frames / per_second
    if beats is not None and len(beats) > _BEATS_PER_BLOCK:
        times = list(beats[::_BEATS_PER_BLOCK])
        if times[0] > 1.0:
            times.insert(0, 0.0)
        if end - times[-1] > 1.0:
            times.append(end)
    else:
        times = list(np.arange(0, end, _BLOCK_SECONDS)) + [end]
    edges = np.unique(np.clip(np.round(np.array(times) * per_second), 0, frames))
    return edges.astype(int), per_second


def _beat_rows(beats, start, stop, per_second):
    """Frame edges of the beats inside [start, stop): pitch classes compared
    beat by beat (a quarter of a block without beats)."""
    if beats is not None:
        inner = [int(round(b * per_second)) for b in beats]
        inner = [b for b in inner if start < b < stop]
        if len(inner) >= 2:
            return [start, *inner, stop]
    return list(np.linspace(start, stop, 5).astype(int))


def similarity(pcs, onsets, a, b, cuts):
    """(pitch-class, onset) agreement of streams a and b over one block:
    the mean per-beat correlation of their pitch classes, and the correlation
    of their onset envelopes."""
    rows = []
    for lo, hi in zip(cuts[:-1], cuts[1:], strict=False):
        if hi <= lo:
            continue
        pa, pb = pcs[lo:hi, a].sum(axis=0), pcs[lo:hi, b].sum(axis=0)
        if pa.any() and pb.any():
            rows.append(_corr(pa, pb))
    start, stop = cuts[0], cuts[-1]
    chroma = float(np.mean(rows)) if rows else 0.0
    onset = _corr(onsets[start:stop, a], onsets[start:stop, b])
    return chroma, onset


def blocks(x, sr, beats=None):
    """Per block (two bars): its seconds, guitar level in dB, each stream's
    share of the guitar and, for each pair of streams taking part, their
    (pitch-class, onset) agreement."""
    pcs, bands, energy, total = stream_features(x, sr)
    onsets = _onsets(bands)
    edges, per_second = _edges(beats, len(total), sr)
    out = []
    for start, stop in zip(edges[:-1], edges[1:], strict=False):
        if stop - start < 4:
            continue
        whole = float(total[start:stop].sum())
        shares = energy[start:stop].sum(axis=0) / max(whole, 1e-12)
        cuts = _beat_rows(beats, start, stop, per_second)
        level = 10 * np.log10(max(whole / (stop - start), 1e-20))
        active = [s for s in range(3) if shares[s] >= _ACTIVE_SHARE[s]]
        pairs = {}
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                pairs[STREAMS[a] + STREAMS[b]] = similarity(pcs, onsets, a, b, cuts)
        out.append(
            {
                "start": start / per_second,
                "end": stop / per_second,
                "level": level,
                "shares": [float(v) for v in shares],
                "pairs": pairs,
            }
        )
    return out


def _same(chroma, onset):
    """0-1: how surely two streams play the same part."""
    return _CHROMA_WEIGHT * max(chroma, 0.0) + (1 - _CHROMA_WEIGHT) * max(onset, 0.0)


def verdict(found):
    """{"verdict", "confidence", "spans", "shares", ...} from blocks()."""
    if not found:
        return {"verdict": "mono", "confidence": 0.0, "spans": [], "differ": 0.0,
                "wide": 0.0, "width": 0.0, "pairs": {}}  # fmt: skip
    loudest = max(b["level"] for b in found)
    heard = [b for b in found if b["level"] >= loudest - _QUIET_DB]
    time = sum(b["end"] - b["start"] for b in heard) or 1.0
    wide = differ = 0.0
    spans = []
    pair_scores = {}
    clarity = []  # per differing block: how far under the bar, 0-1
    for b in heard:
        length = b["end"] - b["start"]
        same = {k: _same(*v) for k, v in b["pairs"].items()}
        for k, v in same.items():
            pair_scores.setdefault(k, []).append((v, length))
        if same:
            wide += length
        who = sorted(k for k, v in same.items() if v < _SAME[k])
        if not who:
            continue
        differ += length
        clarity.append(max(min(1.0, 2 * (1 - same[k] / _SAME[k])) for k in who))
        if spans and b["start"] - spans[-1][1] <= _SPAN_GAP:
            spans[-1][1] = b["end"]
            spans[-1][2] = sorted(set(spans[-1][2]) | set(who))
        else:
            spans.append([b["start"], b["end"], who])
    side = sum(
        (b["shares"][0] + b["shares"][2]) * (b["end"] - b["start"]) for b in heard
    )
    differ_share, wide_share = differ / time, wide / time
    if differ_share >= _DIFFERENT_SHARE and differ >= _MIN_SPAN_SECONDS:
        kind = "different"
        # How far over the bar, and how clearly the differing blocks differ.
        margin = 0.5 * min(differ_share / (2 * _DIFFERENT_SHARE), 1.0)
        margin += 0.5 * float(np.mean(clarity))
    elif wide_share >= _WIDE_SHARE:
        kind = "same"
        margin = min(wide_share / (2 * _WIDE_SHARE), 1.0) * (
            1 - differ_share / _DIFFERENT_SHARE
        )
    else:
        kind = "mono"
        margin = 1 - wide_share / _WIDE_SHARE
    spans = (
        [s for s in spans if s[1] - s[0] >= _MIN_SPAN] if kind == "different" else []
    )
    return {
        "verdict": kind,
        "confidence": round(float(0.5 + 0.5 * margin), 2),
        "spans": [[round(a, 2), round(b, 2), w] for a, b, w in spans],
        "differ": round(differ_share, 3),
        "wide": round(wide_share, 3),
        "width": round(side / time, 3),
        "pairs": {
            k: round(float(sum(v * w for v, w in rows) / sum(w for _, w in rows)), 3)
            for k, rows in pair_scores.items()
        },
    }


def analyze(x, sr, beats=None):
    """The verdict on stereo float samples x (2, frames) at sr (RATE best)."""
    result = verdict(blocks(x, sr, beats))
    result["version"] = VERSION
    return result


def split(x, sr):
    """{"L", "C", "R"}: stereo float32 (2, frames) each, adding up to x
    (stereo, at sr): C keeps its own pan, L only the left channel, R only the
    right. The same time and frequency steps as the analysis at any rate."""
    overlap = _WINDOW // _HOP
    size = _WINDOW * max(1, round(sr / RATE))
    hop = size // overlap
    n = x.shape[1]
    hops = len(_windows(x, size, hop)[0]) + overlap
    out = np.zeros((3, 2, hops * hop), dtype=np.float32)
    window = np.hanning(size).astype(np.float32)
    first = 0
    for left, right in _spectra(x, size, hop):
        centre = centre_weight(left, right)
        parts = (
            (0, 0, left * (1 - centre)),
            (1, 0, left * centre),
            (1, 1, right * centre),
            (2, 1, right * (1 - centre)),
        )
        count = len(left)
        for stream, channel, spectra in parts:
            frames = np.fft.irfft(spectra, size, axis=1) * window
            # Overlap-add: frame k's j-th hop lands on hop first + k + j.
            pieces = frames.reshape(count, overlap, hop)
            for j in range(overlap):
                at = (first + j) * hop
                out[stream, channel, at : at + count * hop] += pieces[:, j].ravel()
        first += count
    norm = np.zeros(hops * hop, dtype=np.float32)
    squared = (window**2).reshape(overlap, hop)
    for j in range(overlap):
        norm[j * hop : (j + first) * hop] += np.tile(squared[j], first)
    out /= np.maximum(norm, 1e-6)
    # Where the windows hardly reach (the first samples), the stem as is, in C.
    edge = norm[:n] < 1e-3
    result = {s: out[i, :, :n].copy() for i, s in enumerate(STREAMS)}
    result["L"][:, edge] = result["R"][:, edge] = 0
    result["C"][:, edge] = x[:, edge]
    return result


def write_split(key, folder):
    """The split's MP3 paths in `folder` (see _split_into), or None."""
    made = _split_into(key, folder)
    return None if made is None else made[0]


def store_split(key, variant=stem_cache.ORIGINAL):
    """Cut the song's guitar (of `variant`: its key or tempo) into left, centre
    and right and keep the three files with it (stem_cache.GUITAR_PARTS), for
    the console to play in place of the guitar: True, or False if it left the
    cache. Kept only on request and dropped by drop_split: three times the
    guitar stem's room."""
    folder = stem_cache.scratch_dir()
    try:
        made = _split_into(key, folder, variant)
        if made is None:
            return False
        paths, gain = made
        return stem_cache.write_guitar_split(
            key,
            dict(zip(stem_cache.GUITAR_PARTS, paths, strict=True)),
            1 / gain,
            variant,
        )
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _split_into(key, folder, variant=stem_cache.ORIGINAL):
    """guitar_L.mp3, guitar_C.mp3 and guitar_R.mp3 (MP3 320) of a cached
    song's guitar in `folder`, at the stem's own level (one gain for the
    three, so they stay balanced and add up to the stem): their paths, or
    None if the song left the cache. Computed on demand, not kept: ~15 s for a
    7-minute song, wanted for few songs, and kept it would take three times
    the guitar stem's room (each stream is as long, at 320 kbps)."""
    with stem_cache.pinned(key):
        info = stem_cache.variant_info(key, variant)
        if info is None:
            return None
        path = stem_cache.stem_path(key, variant, "guitar")
        x = audio.decode(path, STEM_RATE) * np.float32(info.get("scale", 1.0))
    started = time.monotonic()
    parts = split(x, STEM_RATE)
    log.info("Split the guitar of %s in %.1f s", key, time.monotonic() - started)
    peak = max(float(np.abs(p).max()) for p in parts.values())
    gain = min(1.0, audio.ceiling_for("mp3") / peak) if peak > 0 else 1.0
    folder = Path(folder)
    wavs = []
    for stream, samples in parts.items():
        wavs.append(folder / f"guitar_{stream}.wav")
        sf.write(str(wavs[-1]), samples.T, STEM_RATE, subtype="FLOAT")
    del parts
    with ThreadPoolExecutor(len(wavs)) as pool:  # three ffmpeg at once
        out = list(
            pool.map(
                lambda w: audio.encode(w, w.with_suffix(".mp3"), "mp3", gain), wavs
            )
        )
    for wav in wavs:
        wav.unlink()
    log.info("Encoded its parts %.1f s later", time.monotonic() - started)
    return out, gain


def for_song(key):
    """The verdict on a cached song's guitar: stored, else computed now and
    stored. None if the song left the cache or the analysis failed."""
    cached = stem_cache.read_guitar_pan(key)
    if cached is not None and cached.get("version") == VERSION:
        return cached
    with stem_cache.render_lock(key, "guitar_pan"):
        cached = stem_cache.read_guitar_pan(key)
        if cached is not None and cached.get("version") == VERSION:
            return cached
        try:
            with stem_cache.pinned(key):
                if not stem_cache.has(key, stem_cache.ORIGINAL):
                    return None
                path = stem_cache.stem_path(key, stem_cache.ORIGINAL, "guitar")
                x = audio.decode(path, RATE)
            info = analysis.for_song(key) or {}  # its beats mark the bars
            result = analyze(x, RATE, info.get("beats"))
            stem_cache.write_guitar_pan(key, result)
            return result
        except Exception:
            log.exception("Guitar pan analysis of %s failed", key)
            return None
