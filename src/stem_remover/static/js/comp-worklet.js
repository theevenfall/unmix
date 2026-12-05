// The page's inserts (app/compressor.js), as AudioWorklet processors in one module:
// - COMP ('comp-processor'): a stereo compressor in the style of a rack unit: threshold,
//   attack, ratio, release, a knee, a thrust (peak or RMS detection), a link amount, a
//   sidechain shape filter, an auto gain or a manual one, and a bypass.
// - LIMITER ('limiter-processor'): a true-peak brickwall limiter with a lookahead: the
//   threshold raises the signal by as much as it is under 0 dB, the ceiling is the most
//   that comes out (between samples too), the release how fast the gain comes back.
// - EQ ('eq-processor'): unMIX Equalizer, a low cut, five bands and a high cut; its
//   filters are eq-math.js's (`unmixEq`, loaded into this scope first). Its parameters
//   glide to new values (EQ_GLIDE_SECONDS, coefficients redone every EQ_UPDATE_FRAMES):
//   a knob turned jumps no coefficient, so it never clicks or zips.
// They run in the worklet's scope, nothing from the page: the page sends the settings
// as messages and gets meters back (every few blocks).
// inserts.py runs the same arithmetic, in the same order, for exports: they come out
// sample-identical. The per-sample loops allocate nothing (no arrays, no closures): with
// them, nine strips of EQ + LIMITER took 44% of the audio thread.

const METER_BLOCKS = 4;            // blocks of 128 frames between meter messages
const COMP_RMS_SECONDS = 0.03;     // the RMS detector's window (thrust)

function decibels(linear) {
    return 20 * Math.log10(linear + 1e-12);
}

function pole(seconds) {
    return Math.exp(-1 / (Math.max(seconds, 1e-5) * sampleRate));
}

// The meters a processor gathers between two messages, per channel.
class Meter {
    constructor() {
        this.inSq = new Float64Array(2);
        this.outSq = new Float64Array(2);
        this.inPk = new Float64Array(2);
        this.outPk = new Float64Array(2);
        this.reduction = new Float64Array(2);
        this.frames = 0;
    }

    reset() {
        this.inSq.fill(0);
        this.outSq.fill(0);
        this.inPk.fill(0);
        this.outPk.fill(0);
        this.reduction.fill(0);
        this.frames = 0;
    }

    add(i0, i1, o0, o1, r0, r1) {
        this.inSq[0] += i0 * i0;
        this.inSq[1] += i1 * i1;
        this.outSq[0] += o0 * o0;
        this.outSq[1] += o1 * o1;
        this.inPk[0] = Math.max(this.inPk[0], Math.abs(i0));
        this.inPk[1] = Math.max(this.inPk[1], Math.abs(i1));
        this.outPk[0] = Math.max(this.outPk[0], Math.abs(o0));
        this.outPk[1] = Math.max(this.outPk[1], Math.abs(o1));
        if (r0 > this.reduction[0]) this.reduction[0] = r0;
        if (r1 > this.reduction[1]) this.reduction[1] = r1;
        this.frames++;
    }

    message() {
        const rms = sq => 10 * Math.log10(sq / Math.max(1, this.frames) + 1e-12);
        const data = {
            inDb: Array.from(this.inSq, rms), outDb: Array.from(this.outSq, rms),
            inPk: Array.from(this.inPk, decibels), outPk: Array.from(this.outPk, decibels),
            reduction: Array.from(this.reduction),
        };
        this.reset();
        return data;
    }
}

// A biquad (RBJ cookbook) for COMP's sidechain shape: 'hp', 'lp' or 'bp'.
function biquad(kind, frequency, q) {
    const w = 2 * Math.PI * frequency / sampleRate;
    const cos = Math.cos(w);
    const alpha = Math.sin(w) / (2 * q);
    let b0, b1, b2;
    if (kind === 'hp') { b0 = (1 + cos) / 2; b1 = -(1 + cos); b2 = (1 + cos) / 2; }
    else if (kind === 'lp') { b0 = (1 - cos) / 2; b1 = 1 - cos; b2 = (1 - cos) / 2; }
    else { b0 = alpha; b1 = 0; b2 = -alpha; }
    const a0 = 1 + alpha, a1 = -2 * cos, a2 = 1 - alpha;
    return { b0: b0 / a0, b1: b1 / a0, b2: b2 / a0, a1: a1 / a0, a2: a2 / a0, x1: 0, x2: 0, y1: 0, y2: 0 };
}

function runBiquad(f, x) {
    const y = f.b0 * x + f.b1 * f.x1 + f.b2 * f.x2 - f.a1 * f.y1 - f.a2 * f.y2;
    f.x2 = f.x1; f.x1 = x; f.y2 = f.y1; f.y1 = y;
    return y;
}

const SHAPES = {
    indep: null,
    hp: { kind: 'hp', frequency: 120, q: 0.707 },
    lp: { kind: 'lp', frequency: 1800, q: 0.707 },
    bp: { kind: 'bp', frequency: 900, q: 1.2 },
};

// AUTO GAIN's makeup for the reduction a full-scale peak gets.
function compMakeup(fullScaleReduction) {
    return fullScaleReduction / 2;
}

class CompProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.settings = {
            bypass: true, threshold: -18, ratio: 4, attack: 0.01, release: 0.3,
            knee: 4, thrust: 0, link: 1, shape: 'indep', autoGain: true, manualGain: 0,
        };
        // Giannoulis, Massberg & Reiss (JAES 2012): the gain computer runs on each sample's
        // level, and its reduction (dB) is smoothed by a smooth decoupled peak detector:
        // `held` releases, `smooth` attacks. So ATTACK and RELEASE are the reduction's own
        // times, whatever the level does (smoothing the level instead, they were 31 and 76 ms
        // for 10 and 300 ms asked; and the waveform's ripple distorted the lows).
        this.held0 = 0; this.held1 = 0;
        this.smooth0 = 0; this.smooth1 = 0;
        this.square0 = 0; this.square1 = 0;   // the RMS detectors' mean squares
        this.blocks = 0;
        this.meter = new Meter();
        this.port.onmessage = (event) => {
            Object.assign(this.settings, event.data);
            this.coefficients();
        };
        this.coefficients();
    }

    coefficients() {
        const s = this.settings;
        this.attackPole = pole(s.attack);
        this.releasePole = pole(s.release);
        this.rmsPole = pole(COMP_RMS_SECONDS);
        this.slope = s.ratio === null || s.ratio === Infinity ? 1 : 1 - 1 / s.ratio;
        this.knee = s.knee;
        const spec = SHAPES[s.shape] || null;
        this.filters = spec ? [biquad(spec.kind, spec.frequency, spec.q), biquad(spec.kind, spec.frequency, spec.q)] : null;
        // AUTO GAIN is static, as in Pro-C or MATLAB's compressor: half the reduction a
        // full-scale peak would get. (Riding the reduction undid the compression: a 20 dB
        // step came out 20 dB louder.)
        this.autoMakeup = compMakeup(this.reductionFor(-s.threshold));
    }

    // Gain reduction for a level over the threshold (dB): hard above the knee, a curve across it.
    reductionFor(over) {
        const knee = this.knee;
        const half = knee / 2;
        if (over <= -half) return 0;
        if (over >= half || knee <= 0) return over * this.slope;
        return ((over + half) ** 2) / (2 * knee) * this.slope;
    }

    process(inputs, outputs) {
        const output = outputs[0];
        if (!output || output.length === 0) return true;
        const input = inputs[0] || [];
        const left = input[0];
        const right = input.length > 1 ? input[1] : left;
        const frames = output[0].length;
        const s = this.settings;
        const outLeft = output[0];
        const outRight = output.length > 1 ? output[1] : output[0];
        // Thrust: 0 = peak detection, 0.5 = between, 1 = RMS ("loud").
        const thrust = [0, 0.5, 1][s.thrust] ?? 0;
        const link = Math.min(1, Math.max(0, s.link));
        const makeup = s.autoGain ? this.autoMakeup : s.manualGain;
        const rp = this.rmsPole, ap = this.attackPole, lp = this.releasePole, threshold = s.threshold;
        const filters = this.filters;
        const meter = this.meter;
        for (let i = 0; i < frames; i++) {
            const i0 = left ? left[i] : 0;
            const i1 = right ? right[i] : 0;
            if (s.bypass) {
                outLeft[i] = i0;
                if (outRight !== outLeft) outRight[i] = i1;
                meter.add(i0, i1, i0, i1, 0, 0);
                continue;
            }
            // Each channel's level now (its sidechain shape, peak and RMS by thrust); the
            // link amount mixes in the louder channel.
            const sc0 = filters ? runBiquad(filters[0], i0) : i0;
            this.square0 = rp * this.square0 + (1 - rp) * sc0 * sc0;
            const level0 = (1 - thrust) * decibels(Math.abs(sc0)) + thrust * 10 * Math.log10(this.square0 + 1e-12);
            const sc1 = filters ? runBiquad(filters[1], i1) : i1;
            this.square1 = rp * this.square1 + (1 - rp) * sc1 * sc1;
            const level1 = (1 - thrust) * decibels(Math.abs(sc1)) + thrust * 10 * Math.log10(this.square1 + 1e-12);
            const linked = Math.max(level0, level1);
            const wanted0 = this.reductionFor(link * linked + (1 - link) * level0 - threshold);
            this.held0 = Math.max(wanted0, lp * this.held0 + (1 - lp) * wanted0);
            this.smooth0 = ap * this.smooth0 + (1 - ap) * this.held0;
            const wanted1 = this.reductionFor(link * linked + (1 - link) * level1 - threshold);
            this.held1 = Math.max(wanted1, lp * this.held1 + (1 - lp) * wanted1);
            this.smooth1 = ap * this.smooth1 + (1 - ap) * this.held1;
            const o0 = i0 * 10 ** ((makeup - this.smooth0) / 20);
            const o1 = i1 * 10 ** ((makeup - this.smooth1) / 20);
            outLeft[i] = o0;
            if (outRight !== outLeft) outRight[i] = o1;
            meter.add(i0, i1, o0, o1, this.smooth0, this.smooth1);
        }
        for (let c = 2; c < output.length; c++) output[c].set(output[c % 2]);
        if (++this.blocks % METER_BLOCKS === 0) this.port.postMessage(this.meter.message());
        return true;
    }
}

// --- LIMITER -------------------------------------------------------------------------
// After Geraint Luff's "Designing a straightforward limiter" (Signalsmith Audio, 2022), with a
// true-peak detector (ITU-R BS.1770's way: the signal read 4x oversampled):
// 1. each sample's true peak (TP_TAPS windowed-sinc taps per phase) gives the gain it may have;
// 2. the least of those over the next LIMIT_WINDOW samples (and LIMIT_HOLD before), kept in a
//    monotonic queue; 3. an exponential release back up (RELEASE); 4. two box filters, short
//    enough (together under LIMIT_WINDOW) that the gain stays under every sample's own limit.
// The audio waits LIMIT_WINDOW - 1 + TP_HALF frames (`limitLatency`), bypassed too, so the
// gain dips smoothly before a peak instead of stepping (a 50 Hz tone 3 dB over went from 1.1%
// distortion to none measurable) and no peak between samples gets past the ceiling (one did
// by 3 dB).
const LIMIT_LOOKAHEAD_SECONDS = 0.005;
const LIMIT_HOLD_SECONDS = 0.01;
const TP_HALF = 12;      // taps each side of an interpolated point
const TP_SPAN = 2 * TP_HALF;

function limitWindow(rate) {
    return Math.max(2, Math.round(LIMIT_LOOKAHEAD_SECONDS * rate));
}

function limitLatency(rate) {
    return limitWindow(rate) - 1 + TP_HALF;
}

// The 4x interpolator: for phase p (1-3), the point p/4 after sample n is
// sum over k = -TP_HALF + 1 .. TP_HALF of x[n + k] * taps[(p - 1) * TP_SPAN + k + TP_HALF - 1]
// (a Hann-windowed sinc).
function trueTaps() {
    const taps = new Float64Array(3 * TP_SPAN);
    for (let p = 1; p <= 3; p++) {
        for (let k = -TP_HALF + 1; k <= TP_HALF; k++) {
            const t = k - p / 4;
            const sinc = Math.sin(Math.PI * t) / (Math.PI * t);
            taps[(p - 1) * TP_SPAN + k + TP_HALF - 1] = sinc * 0.5 * (1 + Math.cos(Math.PI * t / TP_HALF));
        }
    }
    return taps;
}

class LimiterProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.settings = { bypass: false, threshold: 0, ceiling: -0.2, release: 0.1 };
        this.window = limitWindow(sampleRate);
        this.hold = Math.max(0, Math.round(LIMIT_HOLD_SECONDS * sampleRate));
        this.latency = limitLatency(sampleRate);
        this.taps = trueTaps();
        // The interpolator's history, written twice (at n and n + TP_SPAN) so the last
        // TP_SPAN samples always sit in a row: no modulo per tap.
        this.history0 = new Float64Array(2 * TP_SPAN);
        this.history1 = new Float64Array(2 * TP_SPAN);
        this.at = 0;                                   // samples seen
        this.delay0 = new Float32Array(this.latency + 1);
        this.delay1 = new Float32Array(this.latency + 1);
        this.queueSize = this.window + this.hold + 1;
        this.queueIndex = new Float64Array(this.queueSize);
        this.queueValue = new Float64Array(this.queueSize);
        this.head = 0;
        this.count = 0;
        this.gain = 1;                                  // after the release
        this.box = Math.max(1, Math.floor((this.window + 1) / 2));
        this.box0 = new Float64Array(this.box).fill(1);
        this.box1 = new Float64Array(this.box).fill(1);
        this.sum0 = this.box;
        this.sum1 = this.box;
        this.boxAt = 0;
        this.blocks = 0;
        this.meter = new Meter();
        this.port.onmessage = (event) => {
            Object.assign(this.settings, event.data);
        };
    }

    // The true peak of the sample TP_HALF back in one channel's history (`start`: where its
    // TP_SPAN samples begin): itself and the three points after it.
    truePeak(h, start, peak) {
        const taps = this.taps;
        const own = Math.abs(h[start + TP_HALF - 1]);
        if (own > peak) peak = own;
        for (let p = 0; p < 3; p++) {
            const base = p * TP_SPAN;
            let v = 0;
            for (let k = 0; k < TP_SPAN; k++) v += h[start + k] * taps[base + k];
            const a = Math.abs(v);
            if (a > peak) peak = a;
        }
        return peak;
    }

    // The driven sample (both channels) goes in; out comes the gain for the sample
    // `latency` frames back.
    step(x0, x1, ceiling, releasePole) {
        const slot = this.at % TP_SPAN;
        this.history0[slot] = x0;
        this.history0[slot + TP_SPAN] = x0;
        this.history1[slot] = x1;
        this.history1[slot + TP_SPAN] = x1;
        // The samples m - TP_HALF + 1 .. m + TP_HALF (= at), m = at - TP_HALF.
        const m = this.at - TP_HALF;
        const start = (this.at + 1) % TP_SPAN;
        let peak = this.truePeak(this.history0, start, 0);
        peak = this.truePeak(this.history1, start, peak);
        const need = peak > ceiling ? ceiling / peak : 1;
        // The least gain of need[n - hold .. n + window - 1], n = m - window + 1.
        const size = this.queueSize;
        while (this.count > 0) {
            const back = (this.head + this.count - 1) % size;
            if (this.queueValue[back] < need) break;
            this.count--;
        }
        const tail = (this.head + this.count) % size;
        this.queueIndex[tail] = m;
        this.queueValue[tail] = need;
        this.count++;
        const oldest = m - this.window - this.hold + 1;
        while (this.queueIndex[this.head] < oldest) {
            this.head = (this.head + 1) % size;
            this.count--;
        }
        const least = this.queueValue[this.head];
        this.gain = least < this.gain ? least : least + (this.gain - least) * releasePole;
        // Two box filters.
        const at = this.boxAt;
        let g = this.gain;
        this.sum0 += g - this.box0[at];
        this.box0[at] = g;
        g = this.sum0 / this.box;
        this.sum1 += g - this.box1[at];
        this.box1[at] = g;
        g = this.sum1 / this.box;
        this.boxAt = (at + 1) % this.box;
        this.at++;
        return g;
    }

    process(inputs, outputs) {
        const output = outputs[0];
        if (!output || output.length === 0) return true;
        const input = inputs[0] || [];
        const left = input[0];
        const right = input.length > 1 ? input[1] : left;
        const frames = output[0].length;
        const s = this.settings;
        const outLeft = output[0];
        const outRight = output.length > 1 ? output[1] : output[0];
        const drive = 10 ** (-Math.min(0, s.threshold) / 20);   // the threshold's lift
        const ceiling = 10 ** (Math.min(0, s.ceiling) / 20);
        const releasePole = pole(s.release);
        const size = this.latency + 1;
        const meter = this.meter;
        for (let i = 0; i < frames; i++) {
            const i0 = left ? left[i] : 0;
            const i1 = right ? right[i] : 0;
            const w = this.at % size;
            this.delay0[w] = i0;
            this.delay1[w] = i1;
            const g = this.step(i0 * drive, i1 * drive, ceiling, releasePole);
            const o = this.at % size;   // `at` moved on: the oldest frame, `latency` back
            let o0, o1;
            if (s.bypass) {
                // Still `latency` late: switching never moves the signal in time.
                o0 = this.delay0[o];
                o1 = this.delay1[o];
                meter.add(i0, i1, o0, o1, 0, 0);
            } else {
                o0 = this.delay0[o] * drive * g;
                o1 = this.delay1[o] * drive * g;
                const reduction = -decibels(g);
                meter.add(i0, i1, o0, o1, reduction, reduction);
            }
            outLeft[i] = o0;
            if (outRight !== outLeft) outRight[i] = o1;
        }
        for (let c = 2; c < output.length; c++) output[c].set(output[c % 2]);
        if (++this.blocks % METER_BLOCKS === 0) this.port.postMessage(this.meter.message());
        return true;
    }
}

const EQ_GLIDE_SECONDS = 0.03;
const EQ_UPDATE_FRAMES = 32;
// Settings that glide, and how: frequencies and Qs on a log scale, gains in dB.
const EQ_LOG = /_(freq|q)$/;
const EQ_GLIDES = /_(freq|q|gain)$|^output$/;

class EqProcessor extends AudioWorkletProcessor {
    constructor() {
        super();
        this.target = null;     // the settings asked for
        this.now = null;        // where the gliding ones are
        this.gliding = [];      // the names that glide
        this.count = 0;         // sections
        this.coef = new Float64Array(0);     // per section: b0 b1 b2 a1 a2
        this.memory = new Float64Array(0);   // per section and channel: x1 x2 y1 y2
        this.shape = '';        // what decides the sections' count: types, ons, slopes
        this.gain = 1;
        this.blocks = 0;
        this.meter = new Meter();
        this.glide = 1 - Math.exp(-EQ_UPDATE_FRAMES / (EQ_GLIDE_SECONDS * sampleRate));
        this.port.onmessage = (event) => {
            this.target = { ...event.data };
            if (!this.now) this.now = { ...this.target };
            this.gliding = Object.keys(this.target).filter(name => EQ_GLIDES.test(name));
            // Types, switches and slopes change at once; the rest glides there.
            for (const [name, value] of Object.entries(this.target)) {
                if (!EQ_GLIDES.test(name)) this.now[name] = value;
            }
            this.rebuild();
        };
    }

    rebuild() {
        const s = this.now;
        const sections = unmixEq.sections(s, sampleRate);
        const shape = sections.length + JSON.stringify(Object.keys(s).filter(n => !EQ_GLIDES.test(n)).map(n => s[n]));
        if (shape !== this.shape) {
            // Another set of filters: they start from silence.
            this.shape = shape;
            this.memory = new Float64Array(sections.length * 8);
            this.coef = new Float64Array(sections.length * 5);
        }
        this.count = sections.length;
        sections.forEach((section, k) => this.coef.set(section, k * 5));
        this.gain = 10 ** ((s.output || 0) / 20);
    }

    // One step of the glide; true while anything still moves.
    step() {
        let moving = false;
        for (const name of this.gliding) {
            const goal = this.target[name];
            const at = this.now[name];
            if (at === goal) continue;
            let next;
            if (EQ_LOG.test(name)) next = Math.exp(Math.log(at) + (Math.log(goal) - Math.log(at)) * this.glide);
            else next = at + (goal - at) * this.glide;
            if (Math.abs(next - goal) <= Math.abs(goal) * 1e-4 + 1e-4) next = goal;
            this.now[name] = next;
            moving = true;
        }
        return moving;
    }

    // One sample of one channel through every section (direct form I).
    run(v, c) {
        const coef = this.coef, m = this.memory;
        for (let k = 0; k < this.count; k++) {
            const b = k * 5, at = (k * 2 + c) * 4;
            const y = coef[b] * v + coef[b + 1] * m[at] + coef[b + 2] * m[at + 1] - coef[b + 3] * m[at + 2] - coef[b + 4] * m[at + 3];
            m[at + 1] = m[at]; m[at] = v; m[at + 3] = m[at + 2]; m[at + 2] = y;
            v = y;
        }
        return v * this.gain;
    }

    process(inputs, outputs) {
        const output = outputs[0];
        if (!output || output.length === 0) return true;
        const input = inputs[0] || [];
        const left = input[0];
        const right = input.length > 1 ? input[1] : left;
        const frames = output[0].length;
        const outLeft = output[0];
        const outRight = output.length > 1 ? output[1] : output[0];
        const bypass = !this.target || this.target.bypass;
        const meter = this.meter;
        for (let start = 0; start < frames; start += EQ_UPDATE_FRAMES) {
            if (!bypass && this.step()) this.rebuild();
            const end = Math.min(frames, start + EQ_UPDATE_FRAMES);
            for (let i = start; i < end; i++) {
                const i0 = left ? left[i] : 0;
                const i1 = right ? right[i] : 0;
                if (bypass) {
                    outLeft[i] = i0;
                    if (outRight !== outLeft) outRight[i] = i1;
                    meter.add(i0, i1, i0, i1, 0, 0);
                    continue;
                }
                const o0 = this.run(i0, 0);
                const o1 = this.run(i1, 1);
                outLeft[i] = o0;
                if (outRight !== outLeft) outRight[i] = o1;
                meter.add(i0, i1, o0, o1, 0, 0);
            }
        }
        for (let c = 2; c < output.length; c++) output[c].set(output[c % 2]);
        if (++this.blocks % METER_BLOCKS === 0) this.port.postMessage(this.meter.message());
        return true;
    }
}

registerProcessor('comp-processor', CompProcessor);
registerProcessor('limiter-processor', LimiterProcessor);
registerProcessor('eq-processor', EqProcessor);
