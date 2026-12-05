'use strict';
// unMIX Equalizer's filters: what each band is, as biquads (b0, b1, b2, a1, a2; a0 = 1),
// and their response. Loaded twice: by the page (the window draws the curve) and into the
// worklet (comp-worklet.js runs them); inserts.py has the same formulas for exports.
//
// Bands: HP (low cut), five bands, LP (high cut). Each middle band is a bell, a low or high
// shelf, a notch or a band pass. Where the bilinear transform squeezes a curve towards
// Nyquist ("cramping": a bell at 12 kHz comes out narrower and lopsided at 44.1 kHz), the
// bell, band pass and both cuts are Vicanek's matched biquads (M. Vicanek, "Matched Second
// Order Digital Filters", 2016): poles by impulse invariance, zeros fitted to the analog
// curve at DC and at the band. Shelves and the notch are the RBJ cookbook's (W3C Audio EQ
// Cookbook). Steeper cuts are Butterworth cascades; Q above 0.707 adds resonance on the
// last section.

(() => {
    // Butterworth sections' Q per cut order (12, 24, 48 dB/oct).
    const BUTTERWORTH = {
        12: [Math.SQRT1_2],
        24: [0.5411961001461970, 1.3065629648763766],
        48: [0.5097955791041592, 0.6013448869350453, 0.8999762231364156, 2.5629154477415055],
    };

    // Impulse-invariant poles of s^2 + 2 q w s + w^2 (Vicanek eq. 12).
    function poles(w, q) {
        const a2 = Math.exp(-2 * q * w);
        const a1 = q <= 1
            ? -2 * Math.exp(-q * w) * Math.cos(Math.sqrt(1 - q * q) * w)
            : -2 * Math.exp(-q * w) * Math.cosh(Math.sqrt(q * q - 1) * w);
        return [a1, a2];
    }

    // The A terms and phis of |H|^2 at w (Vicanek eqs. 26-27).
    function terms(a1, a2, w) {
        const p1 = Math.sin(w / 2) ** 2;
        const p0 = 1 - p1;
        const A0 = (1 + a1 + a2) ** 2, A1 = (1 - a1 + a2) ** 2, A2 = -4 * a2;
        return { p0, p1, p2: 4 * p0 * p1, A0, A1, A2 };
    }

    function bell(w, q, gainDb) {
        const G = 10 ** (gainDb / 20);
        const [a1, a2] = poles(w, 1 / (2 * q * Math.sqrt(G)));
        const { p0, p1, p2, A0, A1, A2 } = terms(a1, a2, w);
        const B0 = A0;
        const R1 = (A0 * p0 + A1 * p1 + A2 * p2) * G * G;
        const R2 = (-A0 + A1 + 4 * (p0 - p1) * A2) * G * G;
        const B2 = (R1 - R2 * p1 - B0) / (4 * p1 * p1);
        const B1 = Math.max(0, R2 + B0 + 4 * (p1 - p0) * B2);
        const W = (Math.sqrt(B0) + Math.sqrt(B1)) / 2;
        const b0 = (W + Math.sqrt(Math.max(0, W * W + B2))) / 2;
        return [b0, (Math.sqrt(B0) - Math.sqrt(B1)) / 2, -B2 / (4 * b0), a1, a2];
    }

    function bandPass(w, q) {
        const [a1, a2] = poles(w, 1 / (2 * q));
        const { p0, p1, p2, A0, A1, A2 } = terms(a1, a2, w);
        const R1 = A0 * p0 + A1 * p1 + A2 * p2;
        const R2 = -A0 + A1 + 4 * (p0 - p1) * A2;
        const B2 = (R1 - R2 * p1) / (4 * p1 * p1);
        const B1 = Math.max(0, R2 + 4 * (p1 - p0) * B2);
        const b1 = -Math.sqrt(B1) / 2;
        const b0 = (Math.sqrt(Math.max(0, B2 + b1 * b1)) - b1) / 2;
        return [b0, b1, -b0 - b1, a1, a2];
    }

    function highPass2(w, q) {
        const [a1, a2] = poles(w, 1 / (2 * q));
        const { p0, p1, p2, A0, A1, A2 } = terms(a1, a2, w);
        const b0 = Math.sqrt(A0 * p0 + A1 * p1 + A2 * p2) * q / (4 * p1);
        return [b0, -2 * b0, b0, a1, a2];
    }

    function lowPass2(w, q) {
        const [a1, a2] = poles(w, 1 / (2 * q));
        const { p0, p1, p2, A0, A1, A2 } = terms(a1, a2, w);
        const B0 = A0;
        const R1 = (A0 * p0 + A1 * p1 + A2 * p2) * q * q;
        const B1 = Math.max(0, (R1 - B0 * p0) / p1);
        const b0 = (Math.sqrt(B0) + Math.sqrt(B1)) / 2;
        return [b0, Math.sqrt(B0) - b0, 0, a1, a2];
    }

    // First order (6 dB/oct), bilinear: Q plays no part.
    function onePole(w, high) {
        const k = Math.tan(w / 2);
        const a1 = (k - 1) / (k + 1);
        const b0 = high ? 1 / (1 + k) : k / (1 + k);
        return [b0, high ? -b0 : b0, 0, a1, 0];
    }

    // RBJ shelves and notch (their a0 divided out).
    function rbj(kind, w, q, gainDb) {
        const cos = Math.cos(w);
        const alpha = Math.sin(w) / (2 * q);
        let b0, b1, b2, a0, a1, a2;
        if (kind === 'notch') {
            [b0, b1, b2, a0, a1, a2] = [1, -2 * cos, 1, 1 + alpha, -2 * cos, 1 - alpha];
        } else {
            const A = 10 ** (gainDb / 40);
            const s = 2 * Math.sqrt(A) * alpha;
            const sign = kind === 'lowshelf' ? 1 : -1;
            b0 = A * ((A + 1) - sign * (A - 1) * cos + s);
            b1 = 2 * sign * A * ((A - 1) - sign * (A + 1) * cos);
            b2 = A * ((A + 1) - sign * (A - 1) * cos - s);
            a0 = (A + 1) + sign * (A - 1) * cos + s;
            a1 = -2 * sign * ((A - 1) + sign * (A + 1) * cos);
            a2 = (A + 1) + sign * (A - 1) * cos - s;
        }
        return [b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0];
    }

    // A cut (HP or LP) at `slope` dB/oct: its sections; Q over 0.707 raises the last one's.
    function cut(high, w, q, slope) {
        if (slope === 6) return [onePole(w, high)];
        const qs = BUTTERWORTH[slope] || BUTTERWORTH[12];
        const resonance = q / Math.SQRT1_2;
        return qs.map((sectionQ, k) => {
            const own = k === qs.length - 1 ? sectionQ * resonance : sectionQ;
            return high ? highPass2(w, own) : lowPass2(w, own);
        });
    }

    // One band's sections ([] when it does nothing).
    function band(type, frequency, q, gainDb, rate) {
        const w = 2 * Math.PI * Math.min(frequency, rate * 0.49) / rate;
        // At 0 dB a bell or shelf is an identity, kept: gliding the gain through 0 never
        // changes how many sections run, so their memories carry on.
        if (type === 'bell') return [bell(w, q, gainDb)];
        if (type === 'lowshelf' || type === 'highshelf') return [rbj(type, w, q, gainDb)];
        if (type === 'notch') return [rbj('notch', w, q, 0)];
        if (type === 'bandpass') return [bandPass(w, q)];
        return [];
    }

    const BANDS = 5;

    // Every section the settings ask for, in signal order: HP, bands 1-5, LP.
    function sections(s, rate) {
        const out = [];
        if (s.hp_on) out.push(...cut(true, 2 * Math.PI * Math.min(s.hp_freq, rate * 0.49) / rate, s.hp_q, s.hp_slope));
        for (let n = 1; n <= BANDS; n++) {
            if (s[`b${n}_on`]) out.push(...band(s[`b${n}_type`], s[`b${n}_freq`], s[`b${n}_q`], s[`b${n}_gain`], rate));
        }
        if (s.lp_on) out.push(...cut(false, 2 * Math.PI * Math.min(s.lp_freq, rate * 0.49) / rate, s.lp_q, s.lp_slope));
        return out;
    }

    // |H| in dB of a list of sections at `frequency` Hz.
    function responseDb(list, frequency, rate) {
        const w = 2 * Math.PI * frequency / rate;
        const c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
        let db = 0;
        for (const [b0, b1, b2, a1, a2] of list) {
            const nr = b0 + b1 * c1 + b2 * c2, ni = -(b1 * s1 + b2 * s2);
            const dr = 1 + a1 * c1 + a2 * c2, di = -(a1 * s1 + a2 * s2);
            db += 10 * Math.log10((nr * nr + ni * ni) / (dr * dr + di * di) + 1e-30);
        }
        return db;
    }

    globalThis.unmixEq = { BANDS, sections, band, cut, responseDb };
})();
