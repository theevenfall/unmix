'use strict';
// Part of the page's script (see app.js): the master's inserts, COMP and LIMITER. Each is a
// plugin in a window that floats over the page (opened by its insert, Ctrl + click on the
// insert toggles its bypass), with the same look: the page's own knob and switch images
// (img/comp), two VU meters (left and right: GR, OUT or IN) and a bypass switch.
// - COMP, laid out after the 2500 rack unit: threshold, attack, ratio, release, the output
//   gain (red) with auto gain. Starts bypassed on every load.
// - LIMITER: threshold (how far the signal is raised into it), ceiling (the most that comes
//   out, true peak) and release. Starts on, at threshold 0 dB and ceiling -0.2 dB: only stray
//   peaks are held.
// Both run in comp-worklet.js; the chain is master -> COMP -> LIMITER -> output, and the
// master's meters read what LIMITER puts out. Exports run them too (inserts.py).
// Each strip has two insert slots of its own too ("Strip inserts"), each empty, a COMP or
// a LIMITER: the window of its kind shows whichever insert was opened last (`unit.target`;
// `unit.state` is that one's settings), so the knobs, meters and switch work on it.

const METER_MODES = ['gr', 'out', 'in'];
const COMP_RATIOS = [2, 4, 8, 12, 20, Infinity];   // Infinity is ALL (the last step)
// COMP's detector and sidechain are fixed: a medium knee, peak detection, the stereo link at
// 100 % and no filter (the worklet keeps the options; the window does not show them).
const COMP_KNEE_DB = 4;

const compUnit = {
    key: 'stem_remover.comp', processor: 'comp-processor', startsBypassed: true, perSong: true,
    songsKey: 'stem_remover.comp_songs', listField: 'comp',
    ranges: {
        threshold: { min: -40, max: 0 },            // dB
        attack: { min: 0.1, max: 100, log: true },    // ms
        release: { min: 50, max: 1500, log: true },   // ms
        manualGain: { min: 0, max: 20 },            // dB
    },
    steps: { ratio: COMP_RATIOS },
    defaults: { threshold: -18, ratio: 4, attack: 10, release: 300, autoGain: true, manualGain: 0, meter: 'gr' },
    scales: {
        threshold: [[-40, '40'], [-30, '30'], [-20, '20'], [-10, '10'], [0, '0']],
        ratio: COMP_RATIOS.map(ratio => [ratio, ratio === Infinity ? '∞' : `${ratio}`]),
        manualGain: [[0, '0'], [5, '5'], [10, '10'], [15, '15'], [20, '20']],
        attack: [[0.1, '0'], [100, '10']],
        release: [[50, '0'], [1500, '2']],
    },
    labels: { threshold: 'THRESH', ratio: 'RATIO', attack: 'ATTACK', release: 'RELEASE', manualGain: 'OUTPUT' },
    labelShort: 'COMP',
    knobs: [['compThresh', 'threshold'], ['compAttack', 'attack'], ['compRatio', 'ratio'],
        ['compRelease', 'release'], ['compGain', 'manualGain', 'pknob--red']],
    lamps: [['compAuto', 'autoGain']],
    idle: { manualGain: s => s.autoGain },   // the output knob waits while auto gain sets it
    // With AUTO GAIN on, OUTPUT shows (and points at) the makeup it applies.
    liveValue: (name, s) => (name === 'manualGain' && s.autoGain ? Math.min(20, compAutoMakeup(s)) : s[name]),
    ids: {
        window: 'compWindow', slot: 'compSlot', close: 'compClose', switch: 'compSwitch',
        needles: ['compNeedleL', 'compNeedleR'], ticks: ['compTicksL', 'compTicksR'],
        value: 'compVuValue', meters: 'compMeters',
    },
    // What the worklet gets: the settings in its units (seconds, dB).
    nodeSettings: s => ({
        bypass: s.bypass, threshold: s.threshold, ratio: s.ratio,
        attack: s.attack / 1000, release: s.release / 1000,
        knee: COMP_KNEE_DB, thrust: 0, link: 1, shape: 'indep',
        autoGain: s.autoGain, manualGain: s.manualGain,
    }),
    format(name, value) {
        if (name === 'ratio') return value === Infinity ? 'ALL' : `${value}:1`;
        if (name === 'attack') return value < 1 ? `${value.toFixed(1)} ms` : `${Math.round(value)} ms`;
        if (name === 'release') return value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(2)} s`;
        if (name === 'manualGain') return `+${value.toFixed(1)} dB`;
        return `${value.toFixed(1)} dB`;
    },
};

const limiterUnit = {
    key: 'stem_remover.limiter', processor: 'limiter-processor', startsBypassed: false,
    ranges: {
        threshold: { min: -20, max: 0 },   // dB: the signal is raised by as much as this is under 0
        ceiling: { min: -6, max: 0 },      // dB: the most that comes out, between samples too
        release: { min: 10, max: 1000, log: true },   // ms: how fast the gain comes back
    },
    steps: {},
    defaults: { threshold: 0, ceiling: -0.2, release: 100, meter: 'gr' },
    scales: {
        threshold: [[-20, '20'], [-15, '15'], [-10, '10'], [-5, '5'], [0, '0']],
        ceiling: [[-6, '6'], [-4, '4'], [-2, '2'], [0, '0']],
        release: [[10, '10'], [100, '100'], [1000, '1k']],
    },
    labels: { threshold: 'THRESHOLD', ceiling: 'CEILING', release: 'RELEASE' },
    labelShort: 'LIMITER',
    knobs: [['limThresh', 'threshold'], ['limCeiling', 'ceiling'], ['limRelease', 'release']],
    lamps: [],
    idle: {},
    ids: {
        window: 'limWindow', slot: 'limSlot', close: 'limClose', switch: 'limSwitch',
        needles: ['limNeedleL', 'limNeedleR'], ticks: ['limTicksL', 'limTicksR'],
        value: 'limVuValue', meters: 'limMeters',
    },
    nodeSettings: s => ({ bypass: s.bypass, threshold: s.threshold, ceiling: s.ceiling, release: s.release / 1000 }),
    format: (name, value) => (name === 'release' ? `${Math.round(value)} ms` : `${value.toFixed(1)} dB`),
};


// --- unMIX Equalizer ---------------------------------------------------------------
// The master's first insert (the song's, as COMP) and a strip insert: a low cut, five bands
// and a high cut, as eq-math.js
// builds them (`unmixEq`) and comp-worklet.js runs them. Each band has a lamp (on/off), a
// type (bell, low or high shelf, notch, band pass) and FREQ, GAIN and Q; each cut a slope
// (6 to 48 dB/oct), FREQ and Q (resonance over 0.71). Its window draws the curve: a band's
// dot dragged moves its frequency (and gain), the wheel over it changes its Q, a double
// click turns it on or off. OUTPUT trims the level after it.

const EQ_TYPES = ['bell', 'lowshelf', 'highshelf', 'notch', 'bandpass'];
const EQ_GAIN_TYPES = new Set(['bell', 'lowshelf', 'highshelf']);
const EQ_SLOPES = [6, 12, 24, 48];
// Each band as a new EQ starts: type, Hz, Q (all at 0 dB, so flat).
const EQ_START = [['lowshelf', 100, 0.71], ['bell', 250, 1], ['bell', 1000, 1], ['bell', 3500, 1], ['highshelf', 10000, 0.71]];
const EQ_BAND_KEYS = ['hp', 'b1', 'b2', 'b3', 'b4', 'b5', 'lp'];
const EQ_DB_SHOWN = 20;   // the screen spans ±20 dB
// The spectrum behind the curve: its own scale, SPECTRUM_FLOOR_DB at the bottom to 0 dBFS
// at the top; 4096-point analysers, drawn every frame while the window is open.
const EQ_FFT_SIZE = 4096;
const SPECTRUM_FLOOR_DB = -90;

const eqUnit = (() => {
    const freq = { min: 20, max: 20000, log: true, sig: 3 };
    const gain = { min: -18, max: 18 };
    const q = { min: 0.1, max: 18, log: true, sig: 2 };
    const freqScale = [[20, '20'], [200, '200'], [2000, '2k'], [20000, '20k']];
    const gainScale = [[-18, '18'], [0, '0'], [18, '18']];
    const qScale = [[0.1, '.1'], [1, '1'], [18, '18']];
    const unit = {
        key: 'stem_remover.eq', processor: 'eq-processor', startsBypassed: true, perSong: true,
        songsKey: 'stem_remover.eq_songs', listField: 'eq',
        defaults: {}, ranges: {}, steps: {}, scales: {}, labels: {}, idle: {}, knobs: [], lamps: [],
        labelShort: 'EQ', knobRadius: 29,
        ids: { window: 'eqWindow', slot: 'eqSlot', close: 'eqClose', switch: 'eqSwitch', needles: [], ticks: [] },
    };
    const add = (name, value, range, scale, label) => {
        unit.defaults[name] = value;
        if (range) unit.ranges[name] = range;
        if (scale) unit.scales[name] = scale;
        if (label) unit.labels[name] = label;
    };
    for (const cut of ['hp', 'lp']) {
        add(`${cut}_on`, false);
        add(`${cut}_freq`, cut === 'hp' ? 30 : 18000, freq, freqScale, 'FREQ');
        add(`${cut}_q`, 0.71, q, qScale, 'Q');
        add(`${cut}_slope`, 24);
        unit.steps[`${cut}_slope`] = EQ_SLOPES;
    }
    EQ_START.forEach(([type, hz, width], k) => {
        const b = `b${k + 1}`;
        add(`${b}_on`, true);
        add(`${b}_type`, type);
        unit.steps[`${b}_type`] = EQ_TYPES;
        add(`${b}_freq`, hz, freq, freqScale, 'FREQ');
        add(`${b}_gain`, 0, gain, gainScale, 'GAIN');
        add(`${b}_q`, width, q, qScale, 'Q');
        unit.idle[`${b}_gain`] = s => !EQ_GAIN_TYPES.has(s[`${b}_type`]);
    });
    add('output', 0, gain, gainScale, 'OUTPUT');
    for (const band of EQ_BAND_KEYS) {
        unit.knobs.push([`eqK_${band}_freq`, `${band}_freq`, 'pknob--small']);
        if (band[0] === 'b') unit.knobs.push([`eqK_${band}_gain`, `${band}_gain`, 'pknob--small']);
        unit.knobs.push([`eqK_${band}_q`, `${band}_q`, 'pknob--small']);
        unit.lamps.push([`eqOn_${band}`, `${band}_on`]);
    }
    unit.knobs.push(['eqOutput', 'output', 'pknob--small pknob--red']);  // its scale at the small knobs' radius
    unit.nodeSettings = s => ({
        bypass: s.bypass, ...Object.fromEntries(Object.keys(unit.defaults).map(name => [name, s[name]])),
    });
    unit.format = (name, value) => {
        if (name.endsWith('_freq')) {
            return value >= 1000 ? `${(value / 1000).toFixed(value >= 10000 ? 1 : 2)} kHz` : `${Math.round(value)} Hz`;
        }
        if (name.endsWith('_q')) return value.toFixed(2);
        return `${value > 0 ? '+' : ''}${value.toFixed(1)} dB`;
    };
    unit.render = renderEq;
    return unit;
})();

// The band's name as its column shows it.
function eqBandName(band) {
    if (band === 'hp') return t('eq.low_cut');
    if (band === 'lp') return t('eq.high_cut');
    return t('eq.band', { n: band.slice(1) });
}

// The columns, built once before the unit is (initUnit fills their knobs and lamps).
function buildEqBands() {
    const columns = EQ_BAND_KEYS.map((band, k) => {
        const column = createElement('div', `eq__band eq__band--${k}`);
        column.dataset.band = band;
        const name = createElement('span', 'eq__band-name', band[0] === 'b' ? band.slice(1) : '');
        if (band === 'hp') name.dataset.i18n = 'eq.low_cut';
        if (band === 'lp') name.dataset.i18n = 'eq.high_cut';
        const lamp = createElement('button', 'eq__on');
        lamp.type = 'button';
        lamp.id = `eqOn_${band}`;
        const pick = document.createElement('select');
        pick.className = 'eq__pick';
        pick.id = `eqPick_${band}`;
        const isCut = band[0] !== 'b';
        const field = isCut ? `${band}_slope` : `${band}_type`;
        for (const value of isCut ? EQ_SLOPES : EQ_TYPES) {
            const option = document.createElement('option');
            option.value = String(value);
            if (isCut) option.textContent = `${value} dB/oct`;
            else option.dataset.i18n = `eq.type_${value}`;
            pick.append(option);
        }
        pick.addEventListener('change', () => {
            const value = isCut ? Number(pick.value) : pick.value;
            if (eqUnit.steps[field].includes(value)) setUnit(eqUnit, { [field]: value });
        });
        const knobs = [`${band}_freq`, ...(isCut ? [] : [`${band}_gain`]), `${band}_q`].map((knob) => {
            const holder = createElement('div');
            holder.id = `eqK_${knob}`;
            return holder;
        });
        column.append(name, lamp, pick, ...knobs);
        return column;
    });
    $('eqBands').replaceChildren(...columns);
    applyStaticText($('eqBands'));
}

// Names that need the band's: each knob, lamp and list says whose it is.
function labelEqBands() {
    for (const band of EQ_BAND_KEYS) {
        const name = eqBandName(band);
        $(`eqOn_${band}`).title = t('eq.on_title', { band: name });
        $(`eqOn_${band}`).setAttribute('aria-label', $(`eqOn_${band}`).title);
        const pick = $(`eqPick_${band}`);
        pick.title = t(band[0] === 'b' ? 'eq.type_title' : 'eq.slope_title', { band: name });
        pick.setAttribute('aria-label', pick.title);
        for (const field of ['freq', 'gain', 'q']) {
            const knob = eqUnit.el.knobs[`${band}_${field}`];
            if (knob) knob.knob.setAttribute('aria-label', t('eq.knob', { band: name, name: eqUnit.labels[`${band}_${field}`] }));
        }
    }
}

function renderEq(unit) {
    const s = unit.state;
    for (const band of EQ_BAND_KEYS) {
        const field = band[0] === 'b' ? `${band}_type` : `${band}_slope`;
        $(`eqPick_${band}`).value = String(s[field]);
        $(`eqOn_${band}`).closest('.eq__band').classList.toggle('is-off', !s[`${band}_on`]);
    }
    if (unit.open) drawEq(unit);
}

// --- The curve -------------------------------------------------------------------------
const eqView = { drag: null, focus: null };

function eqX(frequency, width) {
    return width * Math.log(frequency / 20) / Math.log(1000);
}

function eqFrequency(x, width) {
    return 20 * 1000 ** Math.min(1, Math.max(0, x / width));
}

function eqY(db, height) {
    return height / 2 - (db / EQ_DB_SHOWN) * (height / 2 - 6);
}

// Where a band's dot sits: its frequency, and its gain (0 dB for a cut, notch or band pass).
function eqDot(s, band, width, height) {
    const gainy = band[0] === 'b' && EQ_GAIN_TYPES.has(s[`${band}_type`]) ? s[`${band}_gain`] : 0;
    return { x: eqX(s[`${band}_freq`], width), y: eqY(gainy, height) };
}

function eqBandSections(s, band) {
    if (band === 'hp' || band === 'lp') {
        return unmixEq.cut(band === 'hp', 2 * Math.PI * Math.min(s[`${band}_freq`], STEM_RATE * 0.49) / STEM_RATE, s[`${band}_q`], s[`${band}_slope`]);
    }
    return unmixEq.band(s[`${band}_type`], s[`${band}_freq`], s[`${band}_q`], s[`${band}_gain`], STEM_RATE);
}

function drawEq(unit) {
    const canvas = $('eqGraph');
    if (typeof unmixEq !== 'object' || !canvas.getContext) return;
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 600;
    const height = canvas.clientHeight || 190;
    if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const style = getComputedStyle(unit.el.window);
    const colour = name => style.getPropertyValue(name).trim();
    // The grid: octaves-ish across, 6 dB steps up and down.
    ctx.font = '9px "IBM Plex Sans Condensed", Arial, sans-serif';
    ctx.fillStyle = colour('--eq-text');
    for (const [hz, label] of [[50, '50'], [100, '100'], [200, '200'], [500, '500'], [1000, '1k'], [2000, '2k'], [5000, '5k'], [10000, '10k']]) {
        const x = Math.round(eqX(hz, width)) + 0.5;
        ctx.strokeStyle = colour('--eq-grid');
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke();
        ctx.fillText(label, x + 2, height - 3);
    }
    for (const db of [-18, -12, -6, 0, 6, 12, 18]) {
        const y = Math.round(eqY(db, height)) + 0.5;
        ctx.strokeStyle = colour(db === 0 ? '--eq-grid-zero' : '--eq-grid');
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke();
        if (db) ctx.fillText(`${db > 0 ? '+' : ''}${db}`, 3, y - 2);
    }
    drawSpectrum(ctx, unit.target, width, height, colour);
    const s = unit.state;
    const points = Math.max(64, Math.round(width / 2));
    const curves = eqCurves(unit, s, width, height, points);
    // Each band on, faint in its colour.
    EQ_BAND_KEYS.forEach((band, k) => {
        if (!s[`${band}_on`]) return;
        const ys = curves.bands[band];
        ctx.strokeStyle = colour(`--eq-c${k}`);
        ctx.globalAlpha = 0.45;
        ctx.beginPath();
        ys.forEach((y, n) => (n ? ctx.lineTo((n / points) * width, y) : ctx.moveTo(0, y)));
        ctx.stroke();
        ctx.globalAlpha = 1;
    });
    // The whole curve, filled to 0 dB.
    const total = curves.total;
    const zero = eqY(0, height);
    ctx.beginPath();
    ctx.moveTo(0, zero);
    total.forEach((y, n) => ctx.lineTo((n / points) * width, y));
    ctx.lineTo(width, zero);
    ctx.closePath();
    ctx.fillStyle = colour('--eq-fill');
    ctx.fill();
    ctx.strokeStyle = colour('--plug-lamp');
    ctx.lineWidth = 2;
    ctx.beginPath();
    total.forEach((y, n) => (n ? ctx.lineTo((n / points) * width, y) : ctx.moveTo(0, y)));
    ctx.stroke();
    ctx.lineWidth = 1;
    // The dots.
    EQ_BAND_KEYS.forEach((band, k) => {
        const { x, y } = eqDot(s, band, width, height);
        ctx.beginPath();
        ctx.arc(x, y, eqView.focus === band ? 8 : 6.5, 0, 2 * Math.PI);
        ctx.fillStyle = colour(`--eq-c${k}`);
        ctx.strokeStyle = colour('--plug-black');
        ctx.globalAlpha = s[`${band}_on`] ? 1 : 0.35;
        ctx.fill();
        ctx.stroke();
        ctx.globalAlpha = 1;
        ctx.fillStyle = colour('--plug-black');
        ctx.font = '700 9px "IBM Plex Sans Condensed", Arial, sans-serif';
        const label = band[0] === 'b' ? band.slice(1) : band === 'hp' ? 'L' : 'H';
        ctx.fillText(label, x - 2.5, y + 3);
    });
}

// The curves (each band's and the whole), worked out again only when a setting or the
// size changed: the window redraws every frame for the spectrum.
let eqCurveCache = { key: '', curves: null };

function eqCurves(unit, s, width, height, points) {
    const key = `${width}x${height}:` + JSON.stringify(Object.keys(unit.defaults).map(name => s[name]));
    if (eqCurveCache.key === key) return eqCurveCache.curves;
    const curve = (list, extra) => Array.from({ length: points + 1 }, (_, k) => {
        const hz = eqFrequency((k / points) * width, width);
        return eqY(Math.max(-EQ_DB_SHOWN - 2, Math.min(EQ_DB_SHOWN + 2, unmixEq.responseDb(list, hz, STEM_RATE) + extra)), height);
    });
    const bands = {};
    for (const band of EQ_BAND_KEYS) if (s[`${band}_on`]) bands[band] = curve(eqBandSections(s, band), 0);
    const curves = { bands, total: curve(unmixEq.sections(s, STEM_RATE), s.output) };
    eqCurveCache = { key, curves };
    return curves;
}

// Each frame while the EQ's window is open: the spectrum moves, the curve with it.
// One loop at most: openUnit runs again for a window already open (a slot of
// another strip clicked) and each call once started another, drawing N times a frame.
let eqRaf = null;
function eqFrame() {
    if (!eqUnit.open) {
        eqRaf = null;
        return;
    }
    drawEq(eqUnit);
    eqRaf = requestAnimationFrame(eqFrame);
}

const spectrumData = new Float32Array(EQ_FFT_SIZE / 2);

// One analyser's spectrum as a y per x, or null when nothing plays.
function spectrumLine(analyser, width, height) {
    analyser.getFloatFrequencyData(spectrumData);
    const binHz = STEM_RATE / EQ_FFT_SIZE;
    const ys = new Array(width + 1);
    let any = false;
    for (let x = 0; x <= width; x++) {
        // The loudest bin under this pixel (low ones span several pixels: interpolated).
        const from = eqFrequency(x - 0.5, width) / binHz;
        const to = eqFrequency(x + 0.5, width) / binHz;
        let db = -Infinity;
        if (Math.floor(to) <= Math.floor(from)) {
            const k = Math.min(spectrumData.length - 2, Math.max(0, Math.floor(from)));
            const f = from - k;
            db = spectrumData[k] * (1 - f) + spectrumData[k + 1] * f;
        } else {
            for (let k = Math.ceil(from); k <= Math.min(spectrumData.length - 1, Math.floor(to)); k++) {
                db = Math.max(db, spectrumData[k]);
            }
        }
        if (db > SPECTRUM_FLOOR_DB) any = true;
        const norm = Math.min(1, Math.max(0, (db - SPECTRUM_FLOOR_DB) / -SPECTRUM_FLOOR_DB));
        ys[x] = height - norm * (height - 4);
    }
    return any ? ys : null;
}

// Before the EQ, a soft fill; after it, a line: where the energy is, and what the EQ did.
function drawSpectrum(ctx, insert, width, height, colour) {
    if (!insert || !insert.pre || !player.playing) return;
    const pre = spectrumLine(insert.pre, width, height);
    const post = spectrumLine(insert.post, width, height);
    if (pre) {
        ctx.beginPath();
        ctx.moveTo(0, height);
        pre.forEach((y, x) => ctx.lineTo(x, y));
        ctx.lineTo(width, height);
        ctx.closePath();
        ctx.fillStyle = colour('--eq-spec-pre');
        ctx.fill();
    }
    if (post) {
        ctx.beginPath();
        post.forEach((y, x) => (x ? ctx.lineTo(x, y) : ctx.moveTo(0, y)));
        ctx.strokeStyle = colour('--eq-spec-post');
        ctx.stroke();
    }
}

// The band whose dot is nearest (within reach), or null.
function eqBandAt(event) {
    const box = $('eqGraph').getBoundingClientRect();
    const x = event.clientX - box.left;
    const y = event.clientY - box.top;
    let best = null;
    let bestDistance = 14;
    for (const band of EQ_BAND_KEYS) {
        const dot = eqDot(eqUnit.state, band, box.width, box.height);
        const distance = Math.hypot(dot.x - x, dot.y - y);
        if (distance < bestDistance) [best, bestDistance] = [band, distance];
    }
    return best;
}

function roundTo(value, digits) {
    if (!value) return value;
    const scale = 10 ** (digits - Math.ceil(Math.log10(Math.abs(value))));
    return Math.round(value * scale) / scale;
}

function initEqGraph() {
    // The window sits after the page's scripts: its elements are looked up now.
    const eqGraph = $('eqGraph');
    const eqFlat = $('eqFlat');
    eqGraph.addEventListener('pointerdown', (event) => {
        const band = eqBandAt(event);
        if (!band) return;
        eqView.drag = band;
        eqView.focus = band;
        eqGraph.classList.add('is-dragging');
        eqGraph.setPointerCapture(event.pointerId);
        event.preventDefault();
    });
    eqGraph.addEventListener('pointermove', (event) => {
        const band = eqView.drag;
        if (!band) {
            const near = eqBandAt(event);
            if (near !== eqView.focus) {
                eqView.focus = near || eqView.focus;
                if (near) drawEq(eqUnit);
            }
            return;
        }
        const box = eqGraph.getBoundingClientRect();
        const change = { [`${band}_freq`]: roundTo(eqFrequency(event.clientX - box.left, box.width), 3) };
        if (band[0] === 'b' && EQ_GAIN_TYPES.has(eqUnit.state[`${band}_type`])) {
            const db = ((box.height / 2 - (event.clientY - box.top)) / (box.height / 2 - 6)) * EQ_DB_SHOWN;
            change[`${band}_gain`] = Math.round(Math.min(18, Math.max(-18, db)) * 10) / 10;
        }
        setUnit(eqUnit, change);
    });
    const stop = () => {
        eqView.drag = null;
        eqGraph.classList.remove('is-dragging');
    };
    eqGraph.addEventListener('pointerup', stop);
    eqGraph.addEventListener('pointercancel', stop);
    eqGraph.addEventListener('dblclick', (event) => {
        const band = eqBandAt(event);
        if (band) setUnit(eqUnit, { [`${band}_on`]: !eqUnit.state[`${band}_on`] });
    });
    // The wheel over a dot (or the last one touched) widens or narrows it.
    eqGraph.addEventListener('wheel', (event) => {
        const band = eqBandAt(event) || eqView.focus;
        if (!band) return;
        event.preventDefault();
        eqView.focus = band;
        const range = eqUnit.ranges[`${band}_q`];
        const q = eqUnit.state[`${band}_q`] * (event.deltaY < 0 ? 1.1 : 1 / 1.1);
        setUnit(eqUnit, { [`${band}_q`]: roundTo(Math.min(range.max, Math.max(range.min, q)), 2) });
    }, { passive: false });
    eqFlat.addEventListener('click', () => {
        const flat = { hp_on: false, lp_on: false, output: 0 };
        for (let n = 1; n <= 5; n++) flat[`b${n}_gain`] = 0;
        setUnit(eqUnit, flat);
    });
    window.addEventListener('resize', () => { if (eqUnit.open) drawEq(eqUnit); });
}

// The master's chain, in order: master -> EQ -> COMP -> LIMITER -> output.
// AUTO GAIN's makeup, as comp-worklet.js computes it (compMakeup of reductionFor at 0 dBFS):
// half the reduction a full-scale peak gets.
function compAutoMakeup(s) {
    const slope = s.ratio === Infinity ? 1 : 1 - 1 / s.ratio;
    const over = -s.threshold;
    const half = COMP_KNEE_DB / 2;
    let reduction;
    if (over <= -half) reduction = 0;
    else if (over >= half || COMP_KNEE_DB <= 0) reduction = over * slope;
    else reduction = ((over + half) ** 2) / (2 * COMP_KNEE_DB) * slope;
    return reduction / 2;
}

const MASTER_INSERTS = [eqUnit, compUnit, limiterUnit];
const PLUGIN_UNITS = MASTER_INSERTS;   // every window

// --- Settings: kept per browser, except the bypass (each starts as it should) ----------
// A saved value is kept only if it is a number in its range (or a listed choice).
function cleanUnit(unit, saved) {
    const data = saved && typeof saved === 'object' ? saved : {};
    const clean = {};
    for (const [name, fallback] of Object.entries(unit.defaults)) {
        const value = data[name];
        if (name === 'meter') clean[name] = METER_MODES.includes(value) ? value : fallback;
        else if (unit.steps[name]) clean[name] = unit.steps[name].includes(value) ? value : fallback;
        else if (typeof fallback === 'boolean') clean[name] = value === undefined ? fallback : value === true;
        else {
            const range = unit.ranges[name];
            clean[name] = Number.isFinite(value) ? Math.min(range.max, Math.max(range.min, value)) : fallback;
        }
    }
    return clean;
}

function readUnit(unit) {
    try {
        return cleanUnit(unit, JSON.parse(localStorage.getItem(unit.key) || 'null'));
    } catch {
        return cleanUnit(unit, null);  // storage blocked or unreadable: the defaults
    }
}

function rememberUnit(unit) {
    if (unit.target !== unit.master) {
        saveStripInserts();
        return;
    }
    const kept = Object.fromEntries(Object.keys(unit.defaults).map(name => [name, unit.state[name]]));
    try {
        localStorage.setItem(unit.key, JSON.stringify(kept));
    } catch {
        // not kept: the settings last until the page is reloaded
    }
    if (unit.perSong && unit.song) rememberSongUnit(unit, unit.song, { ...kept, bypass: unit.state.bypass });
}

// --- COMP per song ---------------------------------------------------------------------
// The compressor is the song's: each remembers whether it was on and its settings
// (a mix is compressed for its song); one never set starts as
// the compressor always did, bypassed, with the settings last used. LIMITER stays one
// for every song. The last COMP_SONGS songs are kept, in this browser.

const COMP_SONGS_KEY = 'stem_remover.comp_songs';   // compUnit.songsKey; the EQ's is its own
const COMP_SONGS = 300;

function songUnits(unit) {
    try {
        const kept = JSON.parse(localStorage.getItem(unit.songsKey) || 'null');
        return kept && typeof kept === 'object' && !Array.isArray(kept) ? kept : {};
    } catch {
        return {};
    }
}

function rememberSongUnit(unit, song, settings) {
    const all = songUnits(unit);
    delete all[song];  // set last: kept longest
    all[song] = settings;
    const songsKept = Object.keys(all);
    for (const old of songsKept.slice(0, Math.max(0, songsKept.length - COMP_SONGS))) delete all[old];
    try {
        localStorage.setItem(unit.songsKey, JSON.stringify(all));
    } catch {
        // not kept: this song's settings last until the page is reloaded
    }
    renderListStateSoon();
}

// The song's own COMP (cleaned, never trusted), or null when it has none.
function songUnitSettings(unit, song) {
    const saved = song === null ? null : songUnits(unit)[song];
    if (!saved || typeof saved !== 'object') return null;
    return { ...cleanUnit(unit, saved), bypass: saved.bypass !== false };
}

// Another song opened (or none): COMP takes its settings, else the starting ones.
function insertsForSong(song) {
    for (const unit of MASTER_INSERTS) {
        if (!unit.perSong || !unit.state) continue;
        unit.song = song;
        Object.assign(unit.master.state, songUnitSettings(unit, song) || { ...readUnit(unit), bypass: unit.startsBypassed });
        postSettings(unit, unit.master);
        renderUnit(unit);
    }
    stripInsertsForSong(song);
}

// Changes a setting, sends it to the worklet and redraws the window.
function setUnit(unit, change) {
    Object.assign(unit.state, change);
    rememberUnit(unit);
    applyUnit(unit);
}

function applyUnit(unit) {
    postSettings(unit, unit.target);
    renderUnit(unit);
}

// One insert's settings to its worklet (an insert not attached yet gets them when it is).
function postSettings(unit, insert) {
    if (insert.node) insert.node.port.postMessage(unit.nodeSettings(insert.state));
}

// A worklet node for one insert; its readings feed that insert's meters.
function insertNode(context, unit, insert) {
    const node = new AudioWorkletNode(context, unit.processor, {
        numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [2],
    });
    node.port.onmessage = (event) => {
        insert.state.reading = event.data;
    };
    insert.node = node;
    insert.entry = node;  // where the chain connects to it
    if (unit === eqUnit) {
        // The spectrum before and after (the window draws them behind its curve).
        const inlet = context.createGain();
        insert.pre = makeSpectrumAnalyser(context);
        insert.post = makeSpectrumAnalyser(context);
        inlet.connect(node);
        inlet.connect(insert.pre);
        node.connect(insert.post);
        insert.entry = inlet;
    }
    postSettings(unit, insert);
    return node;
}

// An analyser for the EQ's spectrum: 4096 points (10.8 Hz apart at 44.1 kHz), smoothed as
// an EQ's display is (it would flicker otherwise).
function makeSpectrumAnalyser(context) {
    const analyser = context.createAnalyser();
    analyser.fftSize = EQ_FFT_SIZE;
    analyser.smoothingTimeConstant = 0.8;
    analyser.minDecibels = -100;
    analyser.maxDecibels = 0;
    return analyser;
}

// After a node's outputs are cut (the chain rewired), an EQ keeps feeding its analyser.
function keepSpectrum(insert) {
    if (insert.post) insert.node.connect(insert.post);
}

// --- The audio: master -> COMP -> LIMITER -> output -----------------------------------
// Until they are attached the master goes straight to the output (ensureAudio). The
// worklet module sits beside the page's script: js/comp-worklet.js.
async function attachInserts(context) {
    if (!context.audioWorklet || typeof AudioWorkletNode !== 'function') return null;
    try {
        const script = document.querySelector('script[src*="js/app.js"]');
        await context.audioWorklet.addModule(new URL('eq-math.js', script.src));
        await context.audioWorklet.addModule(new URL('comp-worklet.js', script.src));
        for (const unit of MASTER_INSERTS) insertNode(context, unit, unit.master);
        const { master, volume } = player.nodes;
        master.disconnect(volume);
        master.connect(eqUnit.master.entry);
        eqUnit.master.node.connect(compUnit.master.node);
        compUnit.master.node.connect(limiterUnit.master.node);
        limiterUnit.master.node.connect(volume);
        player.nodes.comp = compUnit.master.node;
        player.nodes.limiter = limiterUnit.master.node;
        for (const unit of MASTER_INSERTS) renderUnit(unit);
        // The strips' inserts chosen before (or before the audio started) get theirs.
        for (const id of Object.keys(stripInserts)) wireStrip(id);
        alignStrips();
        return true;
    } catch (error) {
        logEvent(t('comp.no_live', { reason: errorText(error) }), 'warn');
        return null;
    }
}

// --- The windows -------------------------------------------------------------------
function openUnit(unit, open) {
    unit.open = open;
    unit.el.window.hidden = !open;
    unit.target.slot.setAttribute('aria-pressed', String(open));
    if (open) {
        // The one opened last sits on top.
        for (const other of PLUGIN_UNITS) other.el.window.classList.toggle('is-front', other === unit);
        if (unit.el.needles.length && unit.meterRaf == null) {
            unit.meterRaf = requestAnimationFrame(() => meterFrame(unit));
        }
        if (unit.render) unit.render(unit);
        if (unit === eqUnit && eqRaf === null) eqRaf = requestAnimationFrame(eqFrame);
    }
}

// Where a meter's needle points, 0 (the bottom of the scale) to 1 (the top).
function needleTarget(unit, reading, channel) {
    if (!reading) return 0;
    if (unit.state.meter === 'gr') return 1 - Math.min(20, reading.reduction[channel]) / 20;
    const db = unit.state.meter === 'out' ? reading.outDb[channel] : reading.inDb[channel];
    return (db + 20) / 25;
}

// The needles follow the reading with a little inertia, like a VU meter's.
function meterFrame(unit) {
    const state = unit.state;
    if (!unit.open) {
        unit.meterRaf = null;  // one loop per window at most (see eqRaf)
        return;
    }
    const reading = state.reading;
    for (let c = 0; c < 2; c++) {
        const target = Math.min(1, Math.max(0, needleTarget(unit, reading, c)));
        unit.needles[c] += (target - unit.needles[c]) * 0.25;
        unit.el.needles[c].style.transform = `rotate(${-45 + 90 * unit.needles[c]}deg)`;
    }
    const most = list => (reading ? Math.max(...list) : -Infinity);
    unit.el.value.textContent = state.meter === 'gr'
        ? `GR −${(reading ? Math.max(...reading.reduction) : 0).toFixed(1)} dB`
        : `${state.meter.toUpperCase()} ${most(state.meter === 'out' ? (reading || {}).outDb : (reading || {}).inDb).toFixed(1)} dBFS`;
    unit.meterRaf = requestAnimationFrame(() => meterFrame(unit));
}

// The SVG elements of the VU faces: the page builds every node itself.
const COMP_SVG_NS = 'http://www.w3.org/2000/svg';
function compSvgElement(name, attributes) {
    const element = document.createElementNS(COMP_SVG_NS, name);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
    return element;
}

// The VU's dB marks: the needle turns from -45° (the bottom of the scale) to +45°.
const VU_MARKS = [[-20, '-20'], [-10, '-10'], [-5, '-5'], [0, '0'], [3, '+3']];
function drawVuMarks(group) {
    const angle = db => (-45 + 90 * ((db + 20) / 25)) * Math.PI / 180;
    const point = (radius, db) => [120 + radius * Math.sin(angle(db)), 112 - radius * Math.cos(angle(db))];
    for (const [db, label] of VU_MARKS) {
        const [x1, y1] = point(88, db);
        const [x2, y2] = point(100, db);
        const [tx, ty] = point(74, db);
        group.append(compSvgElement('line', { x1, y1, x2, y2 }));
        const text = compSvgElement('text', { x: tx, y: ty + 3 });
        text.textContent = label;
        group.append(text);
    }
}

// Where a value sits on a knob's 0..1 travel (a stepped knob's steps are even).
function knobNorm(unit, name, value) {
    const steps = unit.steps[name];
    if (steps) return steps.indexOf(value) / (steps.length - 1);
    const range = unit.ranges[name];
    return range.log
        ? Math.log(value / range.min) / Math.log(range.max / range.min)
        : (value - range.min) / (range.max - range.min);
}

// The value at a 0..1 travel position.
function knobValue(unit, name, norm) {
    const clamped = Math.min(1, Math.max(0, norm));
    const steps = unit.steps[name];
    if (steps) return steps[Math.round(clamped * (steps.length - 1))];
    const range = unit.ranges[name];
    const value = range.log
        ? range.min * (range.max / range.min) ** clamped
        : range.min + (range.max - range.min) * clamped;
    if (range.sig) return roundTo(value, range.sig);
    return Math.round(value * 10) / 10;
}

// A knob: drag it up and down (or use the arrows). Its cap turns over 270°, its scale is
// printed round it.
function makeKnob(unit, name, extra) {
    const knob = createElement('div', `pknob${extra ? ` ${extra}` : ''}`);
    knob.setAttribute('role', 'slider');
    knob.setAttribute('tabindex', '0');
    knob.setAttribute('aria-label', unit.labels[name]);
    const cap = createElement('div', 'pknob__cap');
    const scale = createElement('div', 'pknob__ticks');
    scale.append(...unit.scales[name].map(([value, label]) => {
        const span = createElement('span', null, label);
        const angle = -135 + 270 * knobNorm(unit, name, value);
        span.style.transform = `rotate(${angle}deg) translateY(-${unit.knobRadius || 44}px) rotate(${-angle}deg)`;
        return span;
    }));
    const output = createElement('output', 'pknob__value');
    knob.append(scale, cap, createElement('span', 'pknob__label', unit.labels[name]), output);
    const setNorm = norm => setUnit(unit, { [name]: knobValue(unit, name, norm) });
    let drag = null;
    knob.addEventListener('pointerdown', (event) => {
        if (event.ctrlKey || event.metaKey) {
            // Ctrl + click (Cmd on a Mac): back to where it starts.
            event.preventDefault();
            setUnit(unit, { [name]: unit.defaults[name] });
            return;
        }
        drag = { y: event.clientY, norm: knobNorm(unit, name, unit.state[name]) };
        knob.setPointerCapture(event.pointerId);
    });
    knob.addEventListener('pointermove', (event) => {
        if (drag) setNorm(drag.norm + (drag.y - event.clientY) / 160);
    });
    knob.addEventListener('pointerup', () => { drag = null; });
    knob.addEventListener('pointercancel', () => { drag = null; });
    knob.addEventListener('keydown', (event) => {
        const steps = { ArrowUp: 0.02, ArrowRight: 0.02, ArrowDown: -0.02, ArrowLeft: -0.02 };
        if (!(event.key in steps)) return;
        event.preventDefault();
        setNorm(knobNorm(unit, name, unit.state[name]) + steps[event.key]);
    });
    unit.el.knobs[name] = { knob, cap, output };
    return knob;
}

function renderUnit(unit) {
    if (!unit.el) return;
    const state = unit.state;
    for (const [name, { knob, cap, output }] of Object.entries(unit.el.knobs)) {
        const value = unit.liveValue ? unit.liveValue(name, state) : state[name];
        const auto = Boolean(unit.liveValue && unit.idle[name] && unit.idle[name](state));
        cap.style.transform = `rotate(${-135 + 270 * knobNorm(unit, name, value)}deg)`;
        output.textContent = unit.format(name, value) + (auto ? ' AUTO' : '');
        knob.setAttribute('aria-valuetext', output.textContent);
        if (unit.idle[name]) knob.classList.toggle('is-idle', unit.idle[name](state));
    }
    for (const [button, name] of unit.el.lamps) button.setAttribute('aria-pressed', String(state[name]));
    unit.el.switch.setAttribute('aria-pressed', String(!state.bypass));
    unit.el.window.classList.toggle('is-bypassed', state.bypass);
    unit.target.slot.classList.toggle('slot--bypass', state.bypass);
    // Whose insert the window shows: the master's, or a strip's (named in its head).
    unit.el.whose.textContent = unit.target === unit.master ? '' : stemName(unit.target.stemId);
    unit.el.whose.hidden = unit.target === unit.master;
    if (unit.target.stemId !== null && stripSlots[unit.target.stemId]) renderStripSlots(unit.target.stemId);
    for (const button of unit.el.meterButtons) {
        button.setAttribute('aria-pressed', String(button.dataset.meter === state.meter));
    }
    if (unit.render) unit.render(unit);
}

// Moves a window by its head; it stays on the page. `moved` runs once it is let go.
function dragPluginWindow(win, event, moved = null) {
    if (event.target.closest('button')) return;
    const start = { x: event.clientX, y: event.clientY, left: win.offsetLeft, top: win.offsetTop };
    const move = (moved) => {
        const left = Math.min(window.innerWidth - 80, Math.max(0, start.left + moved.clientX - start.x));
        const top = Math.min(window.innerHeight - 40, Math.max(0, start.top + moved.clientY - start.y));
        win.style.left = `${left}px`;
        win.style.top = `${top}px`;
    };
    const stop = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', stop);
        if (moved) moved();
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
}

function initUnit(unit) {
    const ids = unit.ids;
    unit.master = {
        state: { ...readUnit(unit), bypass: unit.startsBypassed, reading: null },
        // EQ has no master slot: a stand-in nobody sees
        slot: ids.slot ? $(ids.slot) : document.createElement('button'), node: null, stemId: null,
    };
    unit.target = unit.master;
    unit.open = false;
    unit.needles = [0, 0];
    Object.defineProperty(unit, 'state', { get: () => unit.target.state, configurable: true });
    const whose = createElement('span', 'plugin__whose');
    whose.hidden = true;
    $(ids.close).before(whose);  // in the head, by the close button
    unit.el = {
        window: $(ids.window), slot: unit.master.slot, switch: $(ids.switch), value: ids.value ? $(ids.value) : null,
        needles: ids.needles.map(id => $(id)), knobs: {}, whose,
        lamps: unit.lamps.map(([id, name]) => [$(id), name]),
    };
    unit.el.meterButtons = ids.meters ? METER_MODES.map((meter) => {
        const button = createElement('button', 'comp__btn', meter.toUpperCase());
        button.type = 'button';
        button.dataset.meter = meter;
        button.addEventListener('click', () => setUnit(unit, { meter }));
        return button;
    }) : [];
    if (ids.meters) $(ids.meters).replaceChildren(...unit.el.meterButtons);
    for (const id of ids.ticks) drawVuMarks($(id));
    for (const [id, name, extra] of unit.knobs) $(id).replaceChildren(makeKnob(unit, name, extra));
    for (const [button, name] of unit.el.lamps) {
        button.addEventListener('click', () => setUnit(unit, { [name]: !unit.state[name] }));
    }
    if (ids.slot) unit.el.slot.addEventListener('click', (event) => clickInsert(unit, unit.master, event));
    unit.el.switch.addEventListener('click', () => setUnit(unit, { bypass: !unit.state.bypass }));
    $(ids.close).addEventListener('click', () => openUnit(unit, false));
    unit.el.window.querySelector('.plugin__head').addEventListener('pointerdown', event => dragPluginWindow(unit.el.window, event));
    unit.el.window.addEventListener('pointerdown', () => {
        for (const other of PLUGIN_UNITS) other.el.window.classList.toggle('is-front', other === unit);
    });
    renderUnit(unit);
    openUnit(unit, false);
}

function initMasterInserts() {
    buildEqBands();
    for (const unit of PLUGIN_UNITS) initUnit(unit);
    labelEqBands();
    initEqGraph();
    initInsertMenu();
}

// A click on an insert opens its window (showing that insert), or closes it when it shows
// it already; Ctrl + click (or Cmd on a Mac) turns its bypass on and off.
function clickInsert(unit, insert, event) {
    if (event.ctrlKey || event.metaKey) {
        showInsert(unit, insert);
        setUnit(unit, { bypass: !insert.state.bypass });
        return;
    }
    if (unit.open && unit.target === insert) openUnit(unit, false);
    else {
        showInsert(unit, insert);
        openUnit(unit, true);
    }
}

// The window of `unit`'s kind shows `insert` from now on.
function showInsert(unit, insert) {
    if (unit.target === insert) return;
    unit.target.slot.setAttribute('aria-pressed', 'false');
    unit.target = insert;
    unit.target.slot.setAttribute('aria-pressed', String(unit.open));
    unit.needles = [0, 0];
    renderUnit(unit);
}

// --- Strip inserts ---------------------------------------------------------------------
// Two slots per strip, before its fader: a click on an empty one offers COMP, LIMITER or EQ; on
// a filled one it opens its window (as the master's); a right click changes or removes it.
// They are the song's, like its COMP (STRIP_SONGS_KEY, the last COMP_SONGS songs, cleaned on
// read): a song never set starts with empty slots, and with no song open nothing is kept.
// Each is a worklet node of its own, input -> slot 1 -> slot 2 -> align -> fader (preview.js
// ensureAudio). A LIMITER comes out LIMIT_LOOKAHEAD_FRAMES late, bypassed or not (its lookahead
// and its true-peak detector): `alignStrips` delays every other strip (and the click) to match.
// Exports run the same inserts on the server (inserts.py, `exportInserts`).

const STRIP_SLOTS = 2;
const STRIP_SONGS_KEY = 'stem_remover.strip_inserts_songs';
const INSERT_KINDS = { comp: compUnit, limiter: limiterUnit, eq: eqUnit };
// comp-worklet.js limitLatency(): its 5 ms window less one, and the true-peak detector's 12.
const LIMIT_LOOKAHEAD_FRAMES = Math.max(2, Math.round(0.005 * STEM_RATE)) - 1 + 12;
const stripInserts = {};  // stem id -> [insert | null] x STRIP_SLOTS
const stripSlots = {};    // stem id -> [slot button] x STRIP_SLOTS
let stripSong = null;     // the song whose strip inserts these are

function kindOf(insert) {
    return Object.keys(INSERT_KINDS).find(kind => INSERT_KINDS[kind] === insert.unit);
}

// One kept slot, cleaned: { kind, bypass, ...its settings } or null.
function cleanStripEntry(entry) {
    if (!entry || typeof entry !== 'object' || !Object.hasOwn(INSERT_KINDS, entry.kind)) return null;
    const unit = INSERT_KINDS[entry.kind];
    return { ...cleanUnit(unit, entry), bypass: entry.bypass === true, kind: entry.kind };
}

// A song's strips, cleaned: { stem id: [entry | null] x STRIP_SLOTS }, only strips that have one.
function cleanStrips(saved) {
    const clean = {};
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return clean;
    for (const stem of [...STEMS, ...GUITAR_PARTS]) {
        const kept = saved[stem.id];
        if (!Array.isArray(kept)) continue;
        const entries = Array.from({ length: STRIP_SLOTS }, (_, n) => cleanStripEntry(kept[n]));
        if (entries.some(Boolean)) clean[stem.id] = entries;
    }
    return clean;
}

function stripSongsKept() {
    try {
        const kept = JSON.parse(localStorage.getItem(STRIP_SONGS_KEY) || 'null');
        return kept && typeof kept === 'object' && !Array.isArray(kept) ? kept : {};
    } catch {
        return {};
    }
}

// The song's strip inserts (cleaned), or null when it has none.
function songStrips(song) {
    if (song === null) return null;
    const clean = cleanStrips(stripSongsKept()[song]);
    return Object.keys(clean).length ? clean : null;
}

function rememberSongStrips(song, strips) {
    const all = stripSongsKept();
    delete all[song];  // set last: kept longest
    const clean = cleanStrips(strips);
    if (Object.keys(clean).length) all[song] = clean;
    const songsKept = Object.keys(all);
    for (const old of songsKept.slice(0, Math.max(0, songsKept.length - COMP_SONGS))) delete all[old];
    try {
        localStorage.setItem(STRIP_SONGS_KEY, JSON.stringify(all));
    } catch {
        // not kept: this song's strip inserts last until the page is reloaded
    }
    renderListStateSoon();
}

function stripEntries() {
    const kept = {};
    for (const [id, inserts] of Object.entries(stripInserts)) {
        if (!inserts.some(Boolean)) continue;
        kept[id] = inserts.map(insert => (insert ? {
            kind: kindOf(insert), bypass: insert.state.bypass,
            ...Object.fromEntries(Object.keys(insert.unit.defaults).map(name => [name, insert.state[name]])),
        } : null));
    }
    return kept;
}

function saveStripInserts() {
    if (stripSong !== null) rememberSongStrips(stripSong, stripEntries());
}

function makeStripInsert(unit, id, n, settings) {
    return {
        unit, stemId: id, index: n, node: null, slot: stripSlots[id][n],
        state: { ...(settings || readUnit(unit)), bypass: settings ? settings.bypass : false, reading: null },
    };
}

// An insert taken out: its window goes back to the master's, its node lets go.
function dropStripInsert(insert) {
    if (!insert) return;
    if (insert.unit.target === insert) {
        openUnit(insert.unit, false);
        showInsert(insert.unit, insert.unit.master);
    }
    if (insert.node) {
        insert.node.disconnect();
        insert.node.port.close();
        if (insert.entry && insert.entry !== insert.node) insert.entry.disconnect();
        insert.node = null;
        insert.entry = null;
    }
}

// The strips' inserts as `saved` says ({} or null: all empty).
function fillStrips(id, saved) {
    const mine = (saved && saved[id]) || [];
    stripInserts[id] = Array.from({ length: STRIP_SLOTS }, (_, n) => (mine[n]
        ? makeStripInsert(INSERT_KINDS[mine[n].kind], id, n, mine[n]) : null));
}

// Called by console.js for each strip it builds: its two slots, with what the song kept.
function initStripSlots(id, slots) {
    stripSlots[id] = slots;
    fillStrips(id, songStrips(stripSong));
    slots.forEach((slot, n) => {
        slot.addEventListener('click', (event) => {
            const insert = stripInserts[id][n];
            if (insert) clickInsert(insert.unit, insert, event);
            else openInsertMenu(id, n, slot);
        });
        slot.addEventListener('contextmenu', (event) => {
            event.preventDefault();
            openInsertMenu(id, n, slot);
        });
    });
    renderStripSlots(id);
}

// Another song opened (or none): every strip takes that song's inserts.
function stripInsertsForSong(song) {
    stripSong = song;
    const saved = songStrips(song);
    for (const id of Object.keys(stripSlots)) {
        for (const insert of stripInserts[id]) dropStripInsert(insert);
        fillStrips(id, saved);
        wireStrip(id);
        renderStripSlots(id);
    }
    alignStrips();
}

function renderStripSlots(id) {
    stripSlots[id].forEach((slot, n) => {
        const insert = stripInserts[id][n];
        slot.textContent = insert ? insert.unit.labelShort : '—';
        slot.classList.toggle('slot--empty', !insert);
        slot.classList.toggle('slot--bypass', Boolean(insert && insert.state.bypass));
        slot.setAttribute('aria-pressed', String(Boolean(insert && insert.unit.open && insert.unit.target === insert)));
        const name = { stem: stemName(id), n: n + 1 };
        slot.title = insert ? t('inserts.slot_title', { ...name, kind: insert.unit.labelShort }) : t('inserts.empty_title', name);
        slot.setAttribute('aria-label', slot.title);
    });
}

// Put `kind` ('comp', 'limiter' or null: empty) in a strip's slot.
function setStripInsert(id, n, kind) {
    dropStripInsert(stripInserts[id][n]);
    stripInserts[id][n] = kind ? makeStripInsert(INSERT_KINDS[kind], id, n, null) : null;
    saveStripInserts();
    wireStrip(id);
    renderStripSlots(id);
    alignStrips();
    const added = stripInserts[id][n];
    if (added) {
        showInsert(added.unit, added);
        openUnit(added.unit, true);
    }
}

// The strip's chain anew: input -> each insert -> align -> its fader. Inserts get their
// nodes once the worklet module is there (compressor.js attachInserts).
function wireStrip(id) {
    const nodes = player.nodes && player.nodes.stems[id];
    if (!nodes || !nodes.input) return;
    const live = player.nodes.comp !== null;  // the worklet module loaded
    nodes.input.disconnect();
    let at = nodes.input;
    for (const insert of stripInserts[id] || []) {
        if (!insert || !live) continue;
        if (!insert.node) insertNode(player.context, insert.unit, insert);
        insert.node.disconnect();
        keepSpectrum(insert);
        at.connect(insert.entry || insert.node);
        at = insert.node;
    }
    at.connect(nodes.align || nodes.gain);
}

// How many frames late a strip comes out of its inserts (each LIMITER's lookahead).
function stripLatency(id) {
    if (!player.nodes || player.nodes.comp === null) return 0;
    return (stripInserts[id] || []).filter(insert => insert && insert.unit === limiterUnit).length
        * LIMIT_LOOKAHEAD_FRAMES;
}

// Every strip waits for the latest one, so the stems stay sample-aligned; the click
// (which skips the master) waits for that and the master's LIMITER too.
function alignStrips() {
    if (!player.nodes) return;
    const ids = Object.keys(player.nodes.stems);
    const latest = Math.max(0, ...ids.map(stripLatency));
    for (const id of ids) {
        const { align } = player.nodes.stems[id];
        if (align) align.delayTime.value = (latest - stripLatency(id)) / player.context.sampleRate;
    }
    const master = player.nodes.limiter ? LIMIT_LOOKAHEAD_FRAMES : 0;
    if (player.nodes.clickAlign) player.nodes.clickAlign.delayTime.value = (latest + master) / player.context.sampleRate;
}

// What an export runs on the server for a song (inserts.py): the strips' and, for a mix,
// the master's EQ and COMP (the song's) and LIMITER, each in the worklet's units. Bypassed
// ones are left out; null when nothing would run.
function exportInserts(song) {
    const eq = songUnitSettings(eqUnit, song) || { ...readUnit(eqUnit), bypass: true };
    const comp = songUnitSettings(compUnit, song) || { ...readUnit(compUnit), bypass: true };
    const limiter = limiterUnit.master.state;
    const run = (kind, settings) => (settings.bypass ? null
        : { kind, ...INSERT_KINDS[kind].nodeSettings(settings) });
    const strips = {};
    const saved = song === stripSong ? cleanStrips(stripEntries()) : (songStrips(song) || {});
    for (const [id, entries] of Object.entries(saved)) {
        if (!STEM_IDS.includes(id)) continue;  // the guitar's parts: exports take it whole
        const chain = entries.filter(Boolean).map(entry => run(entry.kind, entry)).filter(Boolean);
        if (chain.length) strips[id] = chain;
    }
    const master = [run('eq', eq), run('comp', comp), run('limiter', limiter)].filter(Boolean);
    return Object.keys(strips).length || master.length ? { strips, master } : null;
}

// The small menu a slot opens: COMP, LIMITER, and (on a filled one) remove.
let insertMenuFor = null;

function openInsertMenu(id, n, slot) {
    const insert = stripInserts[id][n];
    const entries = [
        ['comp', 'COMP'], ['limiter', 'LIMITER'], ['eq', 'EQ'],
        ...(insert ? [null, [null, t('inserts.remove')]] : []),
    ];
    insertMenu.replaceChildren(...entries.map((entry) => {
        if (!entry) return createElement('div', 'menu__line');
        const [kind, label] = entry;
        const button = createElement('button', 'menu__item' + (kind === null ? ' menu__item--danger' : ''), label);
        button.type = 'button';
        button.setAttribute('role', 'menuitem');
        if (insert && kind === kindOf(insert)) button.setAttribute('aria-current', 'true');
        button.addEventListener('click', () => {
            closeInsertMenu();
            if (!(insert && kind === kindOf(insert))) setStripInsert(id, n, kind);
        });
        return button;
    }));
    insertMenu.setAttribute('aria-label', t('inserts.menu', { stem: stemName(id), n: n + 1 }));
    insertMenu.hidden = false;
    const box = slot.getBoundingClientRect();
    const menu = insertMenu.getBoundingClientRect();
    insertMenu.style.left = Math.max(4, Math.min(box.left, window.innerWidth - menu.width - 4)) + 'px';
    insertMenu.style.top = Math.max(4, Math.min(box.bottom + 2, window.innerHeight - menu.height - 4)) + 'px';
    insertMenuFor = slot;
    const first = insertMenu.querySelector('.menu__item');
    if (first) first.focus();
}

function closeInsertMenu() {
    if (insertMenu.hidden) return;
    insertMenu.hidden = true;
    insertMenu.replaceChildren();
    insertMenuFor = null;
}

function initInsertMenu() {
    insertMenu.addEventListener('keydown', (event) => {
        event.stopPropagation();  // not the page's shortcuts
        const buttons = [...insertMenu.querySelectorAll('.menu__item')];
        const at = buttons.indexOf(document.activeElement);
        if (event.key === 'Escape' || event.key === 'Tab') {
            const slot = insertMenuFor;
            closeInsertMenu();
            if (slot) slot.focus();
        } else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && buttons.length) {
            const step = event.key === 'ArrowDown' ? 1 : -1;
            buttons[(at + step + buttons.length) % buttons.length].focus();
        } else return;
        event.preventDefault();
    });
    insertMenu.addEventListener('contextmenu', (event) => event.preventDefault());
    document.addEventListener('pointerdown', (event) => {
        if (!insertMenu.hidden && !insertMenu.contains(event.target)) closeInsertMenu();
    }, true);
    window.addEventListener('blur', closeInsertMenu);
    window.addEventListener('resize', closeInsertMenu);
}
