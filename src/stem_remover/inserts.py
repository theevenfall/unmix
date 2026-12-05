"""The page's inserts (COMP, LIMITER, unMIX Equalizer), run on an export.

The preview runs them in an AudioWorklet (static/js/comp-worklet.js, the EQ's filters in
static/js/eq-math.js); an export runs the same recursions here, sample by sample in float64
as the worklet does, so a file sounds as it was heard. Compiled with numba: a 5-minute
stem takes about a second per insert, against minutes in plain Python.

A chain is a list of inserts in the worklet's units (what `nodeSettings` sends): each a
dict with "kind" ("comp", "limiter" or "eq") and its settings. Files are processed in
blocks with each insert's state carried over, so memory stays flat; LIMITER's lookahead
is taken back out, so the output lines up with the input sample for sample.
"""

import math

import numpy as np
import soundfile as sf
from numba import njit

from .errors import JobCancelled

BLOCK_FRAMES = 1 << 16
LIMIT_LOOKAHEAD_SECONDS = 0.005
COMP_RMS_SECONDS = 0.03
EQ_BANDS = 5

# --- COMP: comp-worklet.js CompProcessor ---------------------------------------------
# Giannoulis, Massberg & Reiss (JAES 2012): the gain computer on each sample's level, its
# reduction smoothed by a smooth decoupled peak detector; AUTO GAIN static (half the
# reduction a full-scale peak gets).


def _pole(seconds, rate):
    return math.exp(-1 / (max(seconds, 1e-5) * rate))


@njit(cache=True, nogil=True)
def _reduction(over, slope, knee):
    half = knee / 2
    if over <= -half:
        return 0.0
    if over >= half or knee <= 0:
        return over * slope
    return (over + half) ** 2 / (2 * knee) * slope


@njit(cache=True, nogil=True)
def _comp_block(x, out, state, threshold, slope, knee, attack, release, rms, thrust, link,
                makeup):  # fmt: skip
    """state: [held L, held R, smooth L, smooth R, square L, square R]."""
    levels = np.empty(2)
    for i in range(x.shape[0]):
        for c in range(2):
            sc = np.float64(x[i, c])
            state[4 + c] = rms * state[4 + c] + (1 - rms) * sc * sc
            levels[c] = (1 - thrust) * (
                20 * math.log10(abs(sc) + 1e-12)
            ) + thrust * 10 * math.log10(state[4 + c] + 1e-12)
        linked = max(levels[0], levels[1])
        for c in range(2):
            wanted = _reduction(
                link * linked + (1 - link) * levels[c] - threshold, slope, knee
            )
            state[c] = max(wanted, release * state[c] + (1 - release) * wanted)
            state[2 + c] = attack * state[2 + c] + (1 - attack) * state[c]
        for c in range(2):
            out[i, c] = x[i, c] * 10 ** ((makeup - state[2 + c]) / 20)


class _Comp:
    latency = 0

    def __init__(self, s, rate):
        ratio = s["ratio"]
        self.slope = 1.0 if ratio is None or math.isinf(ratio) else 1 - 1 / ratio
        self.threshold = float(s["threshold"])
        self.knee = float(s.get("knee", 4))
        self.attack = _pole(s["attack"], rate)
        self.release = _pole(s["release"], rate)
        self.rms = _pole(COMP_RMS_SECONDS, rate)
        self.thrust = (0.0, 0.5, 1.0)[int(s.get("thrust", 0))]
        self.link = min(1.0, max(0.0, float(s.get("link", 1))))
        if s.get("autoGain", True):
            self.makeup = _reduction(-self.threshold, self.slope, self.knee) / 2
        else:
            self.makeup = float(s.get("manualGain", 0))
        self.state = np.zeros(6)

    def process(self, x):
        out = np.empty_like(x)
        _comp_block(x, out, self.state, self.threshold, self.slope, self.knee, self.attack,
                    self.release, self.rms, self.thrust, self.link, self.makeup)  # fmt: skip
        return out


# --- LIMITER: comp-worklet.js LimiterProcessor ----------------------------------------
# Luff's lookahead limiter on a 4x true-peak detector: the least allowed gain over the
# window (and the hold), an exponential release, two box filters; `latency` frames late.

LIMIT_HOLD_SECONDS = 0.01
TP_HALF = 12


def _true_taps():
    taps = np.empty((3, 2 * TP_HALF))
    for p in (1, 2, 3):
        for j, k in enumerate(range(-TP_HALF + 1, TP_HALF + 1)):
            t = k - p / 4
            sinc = math.sin(math.pi * t) / (math.pi * t)
            taps[p - 1, j] = sinc * 0.5 * (1 + math.cos(math.pi * t / TP_HALF))
    return taps


@njit(cache=True, nogil=True)
def _limit_block(x, out, delay, history, taps, qi, qv, ints, floats, boxes, sums,
                 drive, ceiling, release, window, hold, box):  # fmt: skip
    """ints: [at, head, count, box at]; floats: [gain]."""
    size = delay.shape[0]
    span = history.shape[1]
    qsize = qi.shape[0]
    for i in range(x.shape[0]):
        at = ints[0]
        w = at % size
        delay[w, 0] = x[i, 0]
        delay[w, 1] = x[i, 1]
        x0 = np.float64(x[i, 0]) * drive
        x1 = np.float64(x[i, 1]) * drive
        slot = at % span
        history[0, slot] = x0
        history[1, slot] = x1
        m = at - TP_HALF
        peak = 0.0
        for c in range(2):
            peak = max(peak, abs(history[c, ((m % span) + span) % span]))
            for p in range(3):
                v = 0.0
                for k in range(taps.shape[1]):
                    v += (
                        history[c, (((m - TP_HALF + 1 + k) % span) + span) % span]
                        * taps[p, k]
                    )
                peak = max(peak, abs(v))
        need = ceiling / peak if peak > ceiling else 1.0
        head, count = ints[1], ints[2]
        while count > 0:
            back = (head + count - 1) % qsize
            if qv[back] < need:
                break
            count -= 1
        tail = (head + count) % qsize
        qi[tail] = m
        qv[tail] = need
        count += 1
        oldest = m - window - hold + 1
        while qi[head] < oldest:
            head = (head + 1) % qsize
            count -= 1
        ints[1], ints[2] = head, count
        least = qv[head]
        if least < floats[0]:
            floats[0] = least
        else:
            floats[0] = least + (floats[0] - least) * release
        g = floats[0]
        bat = ints[3]
        for b in range(2):
            sums[b] += g - boxes[b, bat]
            boxes[b, bat] = g
            g = sums[b] / box
        ints[3] = (bat + 1) % box
        ints[0] = at + 1
        o = (at + 1) % size
        out[i, 0] = delay[o, 0] * drive * g
        out[i, 1] = delay[o, 1] * drive * g


class _Limiter:
    def __init__(self, s, rate):
        # JavaScript's Math.round (halves up; Python's round() goes to even: 220.5 -> 220).
        self.window = max(2, math.floor(LIMIT_LOOKAHEAD_SECONDS * rate + 0.5))
        self.hold = max(0, math.floor(LIMIT_HOLD_SECONDS * rate + 0.5))
        self.latency = self.window - 1 + TP_HALF
        self.box = max(1, (self.window + 1) // 2)
        self.delay = np.zeros((self.latency + 1, 2), dtype=np.float32)
        self.history = np.zeros((2, 2 * TP_HALF))
        self.taps = _true_taps()
        qsize = self.window + self.hold + 1
        self.qi = np.zeros(qsize)
        self.qv = np.zeros(qsize)
        self.ints = np.zeros(4, dtype=np.int64)
        self.floats = np.ones(1)
        self.boxes = np.ones((2, self.box))
        self.sums = np.full(2, float(self.box))
        self.drive = 10 ** (-min(0.0, float(s["threshold"])) / 20)
        self.ceiling = 10 ** (min(0.0, float(s["ceiling"])) / 20)
        self.release = _pole(float(s.get("release", 0.1)), rate)

    def process(self, x):
        out = np.empty_like(x)
        _limit_block(x, out, self.delay, self.history, self.taps, self.qi, self.qv, self.ints,
                     self.floats, self.boxes, self.sums, self.drive, self.ceiling, self.release,
                     self.window, self.hold, self.box)  # fmt: skip
        return out


# --- unMIX Equalizer: eq-math.js's formulas ------------------------------------------

_BUTTERWORTH = {
    12: [math.sqrt(0.5)],
    24: [0.5411961001461970, 1.3065629648763766],
    48: [
        0.5097955791041592,
        0.6013448869350453,
        0.8999762231364156,
        2.5629154477415055,
    ],
}


def _poles(w, q):
    a2 = math.exp(-2 * q * w)
    if q <= 1:
        a1 = -2 * math.exp(-q * w) * math.cos(math.sqrt(1 - q * q) * w)
    else:
        a1 = -2 * math.exp(-q * w) * math.cosh(math.sqrt(q * q - 1) * w)
    return a1, a2


def _terms(a1, a2, w):
    p1 = math.sin(w / 2) ** 2
    p0 = 1 - p1
    return p0, p1, 4 * p0 * p1, (1 + a1 + a2) ** 2, (1 - a1 + a2) ** 2, -4 * a2


def _bell(w, q, gain_db):
    g = 10 ** (gain_db / 20)
    a1, a2 = _poles(w, 1 / (2 * q * math.sqrt(g)))
    p0, p1, p2, A0, A1, A2 = _terms(a1, a2, w)
    B0 = A0
    R1 = (A0 * p0 + A1 * p1 + A2 * p2) * g * g
    R2 = (-A0 + A1 + 4 * (p0 - p1) * A2) * g * g
    B2 = (R1 - R2 * p1 - B0) / (4 * p1 * p1)
    B1 = max(0.0, R2 + B0 + 4 * (p1 - p0) * B2)
    W = (math.sqrt(B0) + math.sqrt(B1)) / 2
    b0 = (W + math.sqrt(max(0.0, W * W + B2))) / 2
    return (b0, (math.sqrt(B0) - math.sqrt(B1)) / 2, -B2 / (4 * b0), a1, a2)


def _band_pass(w, q):
    a1, a2 = _poles(w, 1 / (2 * q))
    p0, p1, p2, A0, A1, A2 = _terms(a1, a2, w)
    R1 = A0 * p0 + A1 * p1 + A2 * p2
    R2 = -A0 + A1 + 4 * (p0 - p1) * A2
    B2 = (R1 - R2 * p1) / (4 * p1 * p1)
    B1 = max(0.0, R2 + 4 * (p1 - p0) * B2)
    b1 = -math.sqrt(B1) / 2
    b0 = (math.sqrt(max(0.0, B2 + b1 * b1)) - b1) / 2
    return (b0, b1, -b0 - b1, a1, a2)


def _high_pass2(w, q):
    a1, a2 = _poles(w, 1 / (2 * q))
    p0, p1, p2, A0, A1, A2 = _terms(a1, a2, w)
    b0 = math.sqrt(A0 * p0 + A1 * p1 + A2 * p2) * q / (4 * p1)
    return (b0, -2 * b0, b0, a1, a2)


def _low_pass2(w, q):
    a1, a2 = _poles(w, 1 / (2 * q))
    p0, p1, p2, A0, A1, A2 = _terms(a1, a2, w)
    B0 = A0
    R1 = (A0 * p0 + A1 * p1 + A2 * p2) * q * q
    B1 = max(0.0, (R1 - B0 * p0) / p1)
    b0 = (math.sqrt(B0) + math.sqrt(B1)) / 2
    return (b0, math.sqrt(B0) - b0, 0.0, a1, a2)


def _one_pole(w, high):
    k = math.tan(w / 2)
    a1 = (k - 1) / (k + 1)
    b0 = 1 / (1 + k) if high else k / (1 + k)
    return (b0, -b0 if high else b0, 0.0, a1, 0.0)


def _rbj(kind, w, q, gain_db):
    cos = math.cos(w)
    alpha = math.sin(w) / (2 * q)
    if kind == "notch":
        b0, b1, b2, a0, a1, a2 = 1, -2 * cos, 1, 1 + alpha, -2 * cos, 1 - alpha
    else:
        A = 10 ** (gain_db / 40)
        s = 2 * math.sqrt(A) * alpha
        sign = 1 if kind == "lowshelf" else -1
        b0 = A * ((A + 1) - sign * (A - 1) * cos + s)
        b1 = 2 * sign * A * ((A - 1) - sign * (A + 1) * cos)
        b2 = A * ((A + 1) - sign * (A - 1) * cos - s)
        a0 = (A + 1) + sign * (A - 1) * cos + s
        a1 = -2 * sign * ((A - 1) + sign * (A + 1) * cos)
        a2 = (A + 1) + sign * (A - 1) * cos - s
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def _omega(frequency, rate):
    return 2 * math.pi * min(frequency, rate * 0.49) / rate


def _cut(high, w, q, slope):
    if slope == 6:
        return [_one_pole(w, high)]
    qs = _BUTTERWORTH.get(slope, _BUTTERWORTH[12])
    resonance = q / math.sqrt(0.5)
    out = []
    for k, section_q in enumerate(qs):
        own = section_q * resonance if k == len(qs) - 1 else section_q
        out.append(_high_pass2(w, own) if high else _low_pass2(w, own))
    return out


def _band(kind, frequency, q, gain_db, rate):
    w = _omega(frequency, rate)
    if kind == "bell":
        return [_bell(w, q, gain_db)]
    if kind in ("lowshelf", "highshelf"):
        return [_rbj(kind, w, q, gain_db)]
    if kind == "notch":
        return [_rbj("notch", w, q, 0)]
    if kind == "bandpass":
        return [_band_pass(w, q)]
    return []


def eq_sections(s, rate):
    """eq-math.js sections(): every biquad (b0, b1, b2, a1, a2) the settings ask
    for, in signal order: HP, bands 1-5, LP."""
    out = []
    if s["hp_on"]:
        out += _cut(True, _omega(s["hp_freq"], rate), s["hp_q"], s["hp_slope"])
    for n in range(1, EQ_BANDS + 1):
        if s[f"b{n}_on"]:
            out += _band(
                s[f"b{n}_type"], s[f"b{n}_freq"], s[f"b{n}_q"], s[f"b{n}_gain"], rate
            )
    if s["lp_on"]:
        out += _cut(False, _omega(s["lp_freq"], rate), s["lp_q"], s["lp_slope"])
    return out


def response_db(sections, frequency, rate):
    """|H| in dB of the sections at `frequency` Hz (eq-math.js responseDb)."""
    z = np.exp(-1j * 2 * math.pi * frequency / rate)
    total = 0.0
    for b0, b1, b2, a1, a2 in sections:
        h = (b0 + b1 * z + b2 * z * z) / (1 + a1 * z + a2 * z * z)
        total += 20 * math.log10(abs(h) + 1e-15)
    return total


@njit(cache=True, nogil=True)
def _biquads_block(x, out, coeffs, mem, gain):
    """Direct form I, as comp-worklet.js EqProcessor. mem: per section and channel
    [x1, x2, y1, y2]."""
    for i in range(x.shape[0]):
        for c in range(2):
            v = np.float64(x[i, c])
            for k in range(coeffs.shape[0]):
                b0, b1, b2, a1, a2 = (
                    coeffs[k, 0],
                    coeffs[k, 1],
                    coeffs[k, 2],
                    coeffs[k, 3],
                    coeffs[k, 4],
                )
                y = (
                    b0 * v
                    + b1 * mem[k, c, 0]
                    + b2 * mem[k, c, 1]
                    - a1 * mem[k, c, 2]
                    - a2 * mem[k, c, 3]
                )
                mem[k, c, 1] = mem[k, c, 0]
                mem[k, c, 0] = v
                mem[k, c, 3] = mem[k, c, 2]
                mem[k, c, 2] = y
                v = y
            out[i, c] = v * gain


class _Eq:
    latency = 0

    def __init__(self, s, rate):
        sections = eq_sections(s, rate)
        self.coeffs = np.array(sections, dtype=np.float64).reshape(len(sections), 5)
        self.mem = np.zeros((len(sections), 2, 4))
        self.gain = 10 ** (float(s.get("output", 0)) / 20)

    def process(self, x):
        out = np.empty_like(x)
        _biquads_block(x, out, self.coeffs, self.mem, self.gain)
        return out


_KINDS = {"comp": _Comp, "limiter": _Limiter, "eq": _Eq}


def apply_chain(path, chain, cancel=None):
    """Run `chain` over the float32 WAV at `path`, in place (mono files are run
    as stereo and written back as they were). Nothing happens for an empty chain.

    Returns:
        float: the file's absolute peak afterwards.
    """
    chain = [s for s in chain if not s.get("bypass")]
    if not chain:
        return None
    tmp = path.with_name(path.stem + "_fx.wav")
    peak = 0.0
    with sf.SoundFile(str(path)) as src:
        rate, channels = src.samplerate, src.channels
        units = [_KINDS[s["kind"]](s, rate) for s in chain]
        latency = sum(u.latency for u in units)
        skip = latency  # the first frames out are the lookahead's
        with sf.SoundFile(
            str(tmp), "w", samplerate=rate, channels=channels, subtype="FLOAT"
        ) as out:

            def run(block):
                nonlocal skip, peak
                for unit in units:
                    block = unit.process(block)
                if skip:
                    drop = min(skip, len(block))
                    block = block[drop:]
                    skip -= drop
                if len(block):
                    written = block if channels == 2 else block[:, :1]
                    peak = max(peak, float(np.abs(written).max()))
                    out.write(written.astype(np.float32))

            while True:
                if cancel is not None and cancel.is_set():
                    raise JobCancelled()
                block = src.read(BLOCK_FRAMES, dtype="float32", always_2d=True)
                if not len(block):
                    break
                if channels == 1:
                    block = np.repeat(block, 2, axis=1)
                run(np.ascontiguousarray(block[:, :2]))
            if latency:
                run(np.zeros((latency, 2), dtype=np.float32))
    tmp.replace(path)
    return peak
