"""When each word of a song's lyrics is sung, from its vocals stem.

A forced aligner, not a transcriber: the lyrics are known, the model (Meta's
MMS, model.py) only says how likely each letter is in every 20 ms of the
vocals, and a Viterbi pass finds the one path through the letters, in order,
that fits best (CTC: a letter may last many frames, blanks lie between).
Words not sung as written score low, and their lines keep their old times.

Lines with LRC times (already lined up by lyrics.align) bound the search: a
line's letters must lie within `BAND` of where it is said to be, so a verse
the singer skips or a chorus sung once more cannot drag the rest along.

It runs in a process of its own (`python -m stem_remover.wordsync`, see
__main__.py), once per song: the model takes ~1.3 GB of RAM while it runs.
"""

import itertools
import unicodedata

import numpy as np

from . import letters

EXIT_NO_WEIGHTS = 3  # the process's exit code when the model can't be had
VERSION = 2  # of the result: bump when it changes, stored ones are redone
FRAME = letters.HOP / letters.RATE  # 20 ms
BAND = 8.0  # s: how far before its start, or after the next line's, a line may be sung
# A line lasts at most this long past its start's band (s per letter, at least
# `_LINE_MIN`): without it, a line before a solo spread its last words over it.
_LINE_PER_LETTER = 0.3
_LINE_MIN = 6.0
# Lines not trusted (they keep the times they had): a mean log-probability per
# letter under MIN_SCORE, or two words further apart than WORD_GAP seconds (a
# weak line before a solo once had its first word pulled 7 s away).
MIN_SCORE = -3.0
WORD_GAP = 6.0
HOLD_MAX = 4.0  # s a word may be held past its last letter, while the voice goes on
_CHUNK = 15.0  # s of audio per pass of the model (30 s took 0.3 GB more RAM)
_CONTEXT = 2.0  # s heard on either side of a chunk, then dropped

_INDEX = {c: i for i, c in enumerate(letters.LABELS) if i != letters.BLANK}
_APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "´": "'", "`": "'"})


def tokens(word):
    """The model's letters for a word: accents dropped, ñ as n, anything it has
    no letter for (digits, symbols) left out."""
    plain = unicodedata.normalize("NFKD", word.lower().translate(_APOSTROPHES))
    return [_INDEX[c] for c in plain if c in _INDEX]


def emissions(net, wave, device):
    """Log-probabilities per frame (frames x letters) for mono 16 kHz `wave`,
    `_CHUNK` seconds at a time so attention never spans a whole song."""
    import torch

    hop = letters.HOP
    total = letters.frames(len(wave))
    out = np.full((total, len(letters.LABELS)), -1e4, dtype=np.float32)
    out[:, letters.BLANK] = 0.0  # past the end: nothing but blank
    step = int(_CHUNK * letters.RATE) // hop * hop
    ctx = int(_CONTEXT * letters.RATE) // hop * hop
    with torch.inference_mode():
        for a in range(0, len(wave), step):
            lo = max(0, a - ctx)
            piece = wave[lo : min(len(wave), a + step + ctx)]
            if len(piece) < 400:  # shorter than one frame's window
                break
            x = torch.from_numpy(np.ascontiguousarray(piece, dtype=np.float32))
            e = net(x.to(device)[None])[0].float().cpu().numpy()
            first = (a - lo) // hop  # frames of the context before
            keep = e[first : first + step // hop]
            f0 = a // hop
            n = min(len(keep), total - f0)
            out[f0 : f0 + n] = keep[:n]
    return out


def viterbi(emission, targets, lo=None, hi=None):
    """The best CTC path of `targets` (letter ids) through `emission`: per
    letter its (first frame, last frame), or None if no path exists.

    `lo`/`hi` (per letter, frames) bound where each letter may be heard."""
    T, L = len(emission), len(targets)
    if L == 0 or T < L:
        return None
    S = 2 * L + 1
    ext = np.full(S, letters.BLANK, dtype=np.int64)
    ext[1::2] = targets
    skip = np.zeros(S, dtype=bool)  # may jump from s-2 (a letter after a letter)
    skip[3::2] = ext[3::2] != ext[1:-2:2]
    letter = np.zeros(S, dtype=bool)
    letter[1::2] = True
    s_lo = np.full(S, -1)
    s_hi = np.full(S, T)
    if lo is not None:
        s_lo[1::2] = lo
        s_hi[1::2] = hi
    neg = -np.inf
    score = np.full(S, neg)
    score[:2] = emission[0, ext[:2]]
    score[(letter & ((s_lo > 0) | (s_hi < 0)))] = neg
    back = np.zeros((T, S), dtype=np.int8)
    prev1 = np.empty(S)
    prev2 = np.empty(S)
    for t in range(1, T):
        prev1[0] = neg
        prev1[1:] = score[:-1]
        prev2[:2] = neg
        prev2[2:] = np.where(skip[2:], score[:-2], neg)
        best = score.copy()
        step = np.zeros(S, dtype=np.int8)
        m = prev1 > best
        best[m] = prev1[m]
        step[m] = 1
        m = prev2 > best
        best[m] = prev2[m]
        step[m] = 2
        best += emission[t, ext]
        best[letter & ((t < s_lo) | (t > s_hi))] = neg
        score = best
        back[t] = step
    s = S - 1 if score[S - 1] >= score[S - 2] else S - 2
    if not np.isfinite(score[s]):
        return None
    spans = [[-1, -1] for _ in range(L)]
    for t in range(T - 1, -1, -1):
        if s % 2:
            k = s // 2
            spans[k][0] = t
            if spans[k][1] < 0:
                spans[k][1] = t
        s -= int(back[t, s])
    return [tuple(span) for span in spans]


def voice(wave):
    """How much the voice sounds per frame (20 ms), 0 to 1: 0 at 35 dB under
    its loud parts, 1 at 15 dB under (as lyrics.py's activity)."""
    n = len(wave) // letters.HOP
    if not n:
        return np.zeros(0)
    power = (wave[: n * letters.HOP].reshape(n, letters.HOP) ** 2).mean(axis=1)
    db = 10 * np.log10(power + 1e-12)
    act = np.clip((db - (np.percentile(db, 95) - 35)) / 20, 0, 1)
    act[db < -60] = 0
    return act


def align(lines, times, emission, banded, sounding=None):
    """Word times for `lines` ([{"text"}]) heard in `emission`.

    `times`: each line's start as lined up so far (seconds or None). With
    `banded`, a line is looked for only within `BAND` of them. `sounding`
    (`voice()` per frame) lets a word last while it is held.

    Returns {"version", "times" (per line: its first word, or the time given
    when the line is not trusted), "words" (per line: [[start s, word, end s]]
    or None), "scores" (per line, mean log-probability per letter, or None)}.
    """
    n_frames = len(emission)
    words = [line["text"].split() for line in lines]
    targets, owner, lo, hi = [], [], [], []  # owner: (line, word) per letter
    letters = [sum(len(tokens(w)) for w in ws) for ws in words]
    starts = _band_starts(times, letters, n_frames) if banded else None
    for i, line_words in enumerate(words):
        for j, word in enumerate(line_words):
            ids = tokens(word)
            targets += ids
            owner += [(i, j)] * len(ids)
            if starts:
                a, b = starts[i]
                lo += [a] * len(ids)
                hi += [b] * len(ids)
    spans = viterbi(
        emission,
        np.array(targets, dtype=np.int64),
        np.array(lo) if banded else None,
        np.array(hi) if banded else None,
    )
    out_times = list(times)
    out_words = [None] * len(lines)
    scores = [None] * len(lines)
    if spans is None:
        return {
            "version": VERSION,
            "times": out_times,
            "words": out_words,
            "scores": scores,
        }
    per_line = {}
    for (i, j), ids, (a, b) in zip(owner, targets, spans, strict=True):
        entry = per_line.setdefault(i, {"logp": [], "words": {}})
        entry["logp"].append(float(emission[a : b + 1, ids].max()))
        w = entry["words"].setdefault(j, [a, b])
        w[0], w[1] = min(w[0], a), max(w[1], b)
    for i, entry in per_line.items():
        score = float(np.mean(entry["logp"]))
        scores[i] = round(score, 2)
        if score < MIN_SCORE:
            continue
        timed = _word_times(words[i], entry["words"])
        if any(b[0] - a[0] > WORD_GAP for a, b in itertools.pairwise(timed)):
            continue
        out_words[i] = timed
        out_times[i] = timed[0][0]
    _keep_in_order(out_times, out_words)
    _word_ends(out_words, sounding)
    return {
        "version": VERSION,
        "times": out_times,
        "words": out_words,
        "scores": scores,
    }


def _keep_in_order(times, words):
    """A line not trusted keeps its old time only where that lies between the
    trusted lines around it; else it goes as far between them as it was
    between its old neighbours."""
    trusted = [i for i, w in enumerate(words) if w]
    for i, t in enumerate(times):
        if words[i] or t is None:
            continue
        before = max((k for k in trusted if k < i), default=None)
        after = min((k for k in trusted if k > i), default=None)
        lo = times[before] if before is not None else None
        hi = times[after] if after is not None else None
        if (lo is None or t > lo) and (hi is None or t < hi):
            continue
        if lo is not None and hi is not None:
            times[i] = round(lo + (hi - lo) * (i - before) / (after - before), 2)
        elif lo is not None:
            times[i] = round(lo + 0.01 * (i - before), 2)
        else:
            times[i] = round(max(0.0, hi - 0.01 * (after - i)), 2)


def _band_starts(times, letters, n_frames):
    """Per line, the frames its letters may lie in: from `BAND` before its
    start to `BAND` after the next timed line's, and no longer than its
    letters may take (a line without a time takes its neighbours')."""
    known = [t for t in times if t is not None]
    if not known:
        return None
    band = int(BAND / FRAME)
    out = []
    for i, t in enumerate(times):
        before = next((times[k] for k in range(i, -1, -1) if times[k] is not None), 0.0)
        after = next(
            (times[k] for k in range(i + 1, len(times)) if times[k] is not None),
            n_frames * FRAME,
        )
        start = t if t is not None else before
        longest = max(_LINE_MIN, _LINE_PER_LETTER * letters[i])
        end = min(after + BAND, start + BAND + longest)
        out.append((max(0, int(start / FRAME) - band), int(end / FRAME)))
    return out


def _word_times(line_words, spans):
    """[[s, word, s of its last letter]] for every word of a line: a word with
    no letters (a digit, a symbol) takes the time the next one starts, or the
    last one's end."""
    out = []
    for j, word in enumerate(line_words):
        if j in spans:
            t, last = spans[j][0] * FRAME, spans[j][1] * FRAME
        else:
            later = [spans[k][0] for k in spans if k > j]
            earlier = [spans[k][1] for k in spans if k < j]
            t = last = (min(later) if later else max(earlier) + 1) * FRAME
        out.append([round(t, 2), word, last])
    for k in range(1, len(out)):  # never earlier than the word before
        out[k][0] = max(out[k][0], out[k - 1][0])
    return out


def _word_ends(words, sounding):
    """Each trusted word's end (in place of its last letter's time): one frame
    past that letter, then on while the voice still sounds (a held note), up
    to `HOLD_MAX` and never past the next word's start."""
    flat = [w for line in words if line for w in line]
    for k, w in enumerate(flat):
        limit = w[2] + HOLD_MAX
        if k + 1 < len(flat):
            limit = min(limit, flat[k + 1][0])
        f = int(round(w[2] / FRAME))
        if sounding is not None:
            stop = min(int(limit / FRAME), len(sounding))
            while f + 1 < stop and sounding[f + 1] > 0.5:
                f += 1
        end = min((f + 1) * FRAME, limit)
        w[2] = round(max(end, w[0] + FRAME), 2)


def load(device):
    """The model on `device`, its verified weights loaded strictly."""
    import torch
    from safetensors.torch import load_file

    from . import weights
    from .model import Wav2Vec2

    # Built empty and given the file's tensors as they are, on the device: one
    # copy of the weights in memory, never two (2.9 GB of RAM became ~1.5).
    with torch.device("meta"):
        net = Wav2Vec2()
    state = load_file(str(weights.ensure()), device=device)
    net.load_state_dict(state, strict=True, assign=True)
    return net.eval()
