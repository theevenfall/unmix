'use strict';
// Part of the page's script (see app.js): the mixer, the console's settings (global or per song), separating and exporting.

const masterMeter = createMeters('meters--master');

// --- Mixer ----------------------------------------------------------------------------

// Fader law like Pro Tools': the printed marks sit at fixed heights and dB is
// linear between them, so 0 dB sits about a quarter of the way down and most
// of the throw covers the range that matters. Position 0 is the top.
const FADER_LAW = [[12, 0], [6, 0.12], [0, 0.26], [-5, 0.37], [-10, 0.48], [-15, 0.58],
    [-20, 0.67], [-30, 0.78], [-40, 0.87], [-60, 1]];
const FADER_MARKS = [12, 6, 0, -5, -10, -20, -40, -60];
const FADER_STEPS = 1000;  // the input's resolution along its throw
const PEAK_HOLD_MS = 1500;
// Meter ballistics, as a DAW's: up at once, down at this rate (a bar dropping to nothing
// between two readings looked jumpy).
const METER_FALL_DB_PER_S = 20;
const MASTER_VOLUME_KEY = 'stem_remover.master_volume';

function faderPosition(db) {
    for (let i = 1; i < FADER_LAW.length; i++) {
        const [db0, pos0] = FADER_LAW[i - 1];
        const [db1, pos1] = FADER_LAW[i];
        if (db >= db1) return pos0 + (pos1 - pos0) * (db0 - db) / (db0 - db1);
    }
    return 1;
}

// The gain at a fader position, rounded to the console's 0.5 dB steps.
function faderDb(position) {
    for (let i = 1; i < FADER_LAW.length; i++) {
        const [db0, pos0] = FADER_LAW[i - 1];
        const [db1, pos1] = FADER_LAW[i];
        if (position <= pos1) {
            return Math.round((db0 - (db0 - db1) * (position - pos0) / (pos1 - pos0)) * 2) / 2;
        }
    }
    return GAIN_MIN_DB;
}

// A stereo meter: two segmented bars, each holding its peak for a moment, falling slowly;
// `max` is the highest peak since it was reset (the green readout under the fader).
function createMeters(className) {
    const element = createElement('div', 'meters' + (className ? ' ' + className : ''));
    element.setAttribute('aria-hidden', 'true');
    const bars = [0, 1].map(() => {
        const bar = createElement('div', 'meter');
        const cover = createElement('div', 'meter__cover');
        const peak = createElement('div', 'meter__peak');
        bar.append(cover, peak);
        element.append(bar);
        return { cover, peak, hold: null, heldAt: 0, shown: null, shownAt: 0 };
    });
    return { element, bars, max: null };
}

// A fader with its printed scale (the stems' and the master's): calls `set(dB)`; double
// click or Ctrl + click (Cmd on a Mac) puts it at 0 dB; the arrows move 0.5 dB.
function createFader(get, set) {
    const scale = createElement('div', 'fader-scale');
    scale.setAttribute('aria-hidden', 'true');
    for (const db of FADER_MARKS) {
        const mark = createElement('span', null, String(Math.abs(db)));
        mark.style.setProperty('--at', String(faderPosition(db)));
        scale.append(mark);
    }
    // A real range input (keyboard and screen readers work); its value is
    // the position along the throw, mapped to dB by the fader law.
    const fader = createElement('input', 'fader');
    fader.type = 'range';
    fader.min = '0';
    fader.max = String(FADER_STEPS);
    fader.step = '1';
    fader.dataset.i18nTitle = 'console.fader_title';
    fader.addEventListener('input', () => set(faderDb(1 - Number(fader.value) / FADER_STEPS)));
    fader.addEventListener('dblclick', () => set(0));
    fader.addEventListener('mousedown', (event) => {
        if (!(event.ctrlKey || event.metaKey)) return;
        event.preventDefault();  // no drag: straight to 0 dB
        set(0);
    });
    // One input step is a fraction of a dB: arrow keys move whole console steps.
    fader.addEventListener('keydown', (event) => {
        const steps = { ArrowUp: 0.5, ArrowRight: 0.5, ArrowDown: -0.5, ArrowLeft: -0.5,
            PageUp: 3, PageDown: -3 };
        const gain = get();
        let next = null;
        if (event.key in steps) next = gain + steps[event.key];
        else if (event.key === 'Home') next = GAIN_MAX_DB;
        else if (event.key === 'End') next = GAIN_MIN_DB;
        if (next === null) return;
        event.preventDefault();
        set(next);
    });
    return { scale, fader };
}

function showFader(fader, readout, db) {
    fader.value = String(Math.round((1 - faderPosition(db)) * FADER_STEPS));
    fader.setAttribute('aria-valuetext', formatDb(db) + ' dB');
    readout.textContent = formatDb(db);
}

// The green readout: a click sets it back to −∞.
function watchPeakReadout(meters, readout) {
    readout.textContent = '−∞';
    readout.dataset.i18nTitle = 'console.peak_title';
    readout.addEventListener('click', () => resetPeak(meters, readout));
}

function resetPeak(meters, readout) {
    meters.max = null;
    readout.textContent = '−∞';
}

function resetPeaks() {
    for (const stem of stripOrder()) resetPeak(strips[stem.id].meters, strips[stem.id].peakReadout);
    resetPeak(masterMeter, masterPeak);
}

// --- The master's volume: after its inserts, for listening (exports take none, as no
// fader travels to them). Kept in this browser.
let masterVolume = readMasterVolume();
let masterFader = null;

function readMasterVolume() {
    try {
        const value = Number(localStorage.getItem(MASTER_VOLUME_KEY));
        return Number.isFinite(value) ? Math.min(GAIN_MAX_DB, Math.max(GAIN_MIN_DB, value)) : 0;
    } catch {
        return 0;
    }
}

function setMasterVolume(db) {
    masterVolume = Math.min(GAIN_MAX_DB, Math.max(GAIN_MIN_DB, db));
    try {
        localStorage.setItem(MASTER_VOLUME_KEY, String(masterVolume));
    } catch {
        // not kept: the volume lasts until the page is reloaded
    }
    applyMasterVolume();
    showFader(masterFader, masterGain, masterVolume);
}

function applyMasterVolume() {
    if (!player.nodes || !player.nodes.volume) return;
    player.nodes.volume.gain.setTargetAtTime(10 ** (masterVolume / 20), player.context.currentTime, 0.01);
}

// Every strip the console may show: the stems, the guitar's parts after the guitar.
function stripOrder() {
    const at = STEMS.findIndex(stem => stem.id === 'guitar');
    return [...STEMS.slice(0, at + 1), ...GUITAR_PARTS, ...STEMS.slice(at + 1)];
}

// A fader's level; a guitar part never set is at 0 dB.
function gainOf(id) {
    return mixer.gains[id] || 0;
}

function buildMixer() {
    for (const stem of stripOrder()) {
        const strip = createElement('div', 'strip');
        strip.hidden = !STEMS.includes(stem);  // a guitar part: while the song plays them
        strip.style.setProperty('--stem-color', stem.color);

        // Two insert slots, each empty, a COMP or a LIMITER (compressor.js "Strip inserts").
        const insertSlots = [0, 1].map(() => {
            const slot = createElement('button', 'slot slot--button slot--insert slot--empty', '—');
            slot.type = 'button';
            slot.setAttribute('aria-pressed', 'false');
            return slot;
        });

        const solo = createElement('button', 'btn-sm btn-solo', 'S');
        solo.type = 'button';
        solo.dataset.i18nTitle = 'console.solo_title';
        solo.addEventListener('click', () => toggleSolo(stem.id));

        const mute = createElement('button', 'btn-sm btn-mute', 'M');
        mute.type = 'button';
        mute.dataset.i18nTitle = 'console.mute_title';
        mute.addEventListener('click', () => toggleMute(stem.id));

        const buttons = createElement('div', 'strip__buttons');
        buttons.append(solo, mute);

        const { scale, fader } = createFader(() => gainOf(stem.id), db => setGain(stem.id, db));
        const panner = createPanner(stem.id);

        const meters = createMeters();
        const faderArea = createElement('div', 'strip__fader-area');
        faderArea.append(scale, fader, meters.element);

        const gainReadout = createElement('output', 'readout');
        const peakReadout = createElement('output', 'readout readout--peak');
        watchPeakReadout(meters, peakReadout);
        const readouts = createElement('div', 'readouts');
        readouts.append(gainReadout, peakReadout);

        strip.append(
            createElement('div', 'strip__band'),
            createTextElement('h3', 'strip__section', 'console.inserts'),
            ...insertSlots,
            panner,
            buttons,
            faderArea,
            readouts,
            createTextElement('div', 'strip__name', 'stem.' + stem.id),
        );
        // The guitar's L·C·R: whether its guitars differ by pan, and a click
        // makes (or, on the centre part, takes away) its three strips ("Guitar pan").
        let pan = null;
        if (stem.id === 'guitar' || stem.id === 'guitar_c') {
            pan = createElement('button', 'strip__pan', 'L·C·R');
            pan.type = 'button';
            pan.hidden = true;
            pan.addEventListener('click', toggleGuitarSplit);
            strip.append(pan);
        }
        stripsContainer.append(strip);
        strips[stem.id] = {
            strip, insertSlots, panner, solo, mute, fader, meters, gainReadout, peakReadout, pan,
        };
        initStripSlots(stem.id, insertSlots);
    }
    masterMeters.replaceChildren(masterMeter.element);
    // The master's fader, beside its meter as a stem's.
    const master = createFader(() => masterVolume, setMasterVolume);
    masterFader = master.fader;
    masterMeters.before(master.scale, master.fader);
    showFader(masterFader, masterGain, masterVolume);
    watchPeakReadout(masterMeter, masterPeak);
    applyStaticText(stripsContainer);
    const masterStrip = masterMeters.closest('.strip');
    if (masterStrip) applyStaticText(masterStrip);
    labelStrips();
}

// Accessible names that include the stem's name, in the current language.
function labelStrips() {
    for (const stem of stripOrder()) {
        const s = strips[stem.id];
        const name = { stem: stemName(stem.id) };
        s.solo.setAttribute('aria-label', t('console.solo', name));
        s.panner.setAttribute('aria-label', t('console.pan', name));
        s.mute.setAttribute('aria-label', t('console.mute', name));
        s.fader.setAttribute('aria-label', t('console.fader', name));
        s.gainReadout.setAttribute('aria-label', t('console.gain', name));
        s.peakReadout.setAttribute('aria-label', t('console.peak', name));
    }
    renderGuitarPan();
}

// --- Guitar pan ------------------------------------------------------------------
//
// Whether the loaded song's guitar stem holds different guitars across the
// stereo field (server guitar_pan.py): "mono" (one), "same" (the same part
// left and right: double tracking or a stereo effect) or "different". The
// guitar strip's L·C·R says it, with the confidence; a click asks, then cuts
// the guitar into left, centre and right, kept with the song, and the console
// plays three strips in its place (each with its own fader, S and M). The
// centre strip's L·C·R puts the guitar back. Key and tempo must be live (the
// stretch nodes): the server renders no variants of the parts. Exports still
// take the guitar whole.

const GUITAR_PAN_VERDICTS = ['mono', 'same', 'different'];
const GUITAR_PAN_SPANS_SHOWN = 3;

// The server's answer, kept only as known values and numbers (never trusted).
function validGuitarPan(data) {
    if (!data || typeof data !== 'object' || !GUITAR_PAN_VERDICTS.includes(data.verdict)) {
        return null;
    }
    const confidence = Number(data.confidence);
    if (!Number.isFinite(confidence)) return null;
    const spans = (Array.isArray(data.spans) ? data.spans : [])
        .filter(s => Array.isArray(s) && Number.isFinite(s[0]) && Number.isFinite(s[1])
            && s[0] >= 0 && s[1] > s[0])
        .map(s => [s[0], s[1]]);
    return { verdict: data.verdict, confidence: Math.min(1, Math.max(0, confidence)), spans };
}

// Asked for once the song's analysis is in: the server reads its beats.
async function loadGuitarPan(key, seq) {
    let found = null;
    try {
        const response = await fetch(`/api/library/${key}/guitar-pan`);
        if (response.ok) found = validGuitarPan((await response.json()).guitar_pan);
    } catch {
        // the strip just shows nothing
    }
    if (seq !== player.seq || player.key !== key) return;
    player.guitarPan = found;
    renderGuitarPan();
}

function guitarIsSplit() {
    return player.voices !== STEMS;
}

function verdictText(found) {
    const percent = Math.round(found.confidence * 100);
    const spans = found.spans.slice(0, GUITAR_PAN_SPANS_SHOWN)
        .map(([start, end]) => `${formatTime(start)}–${formatTime(end)}`).join(', ');
    return t('guitar_pan.' + found.verdict, { percent, spans });
}

function renderGuitarPan() {
    const split = guitarIsSplit();
    const found = player.key ? player.guitarPan : null;
    for (const id of ['guitar', 'guitar_c']) {
        const button = strips[id] && strips[id].pan;
        if (!button) continue;
        button.hidden = !player.key || !(found || split);
        strips[id].strip.classList.toggle('strip--pan', !button.hidden);
        button.dataset.verdict = found ? found.verdict : '';
        button.setAttribute('aria-pressed', String(split));
        button.disabled = player.splitting;
        const parts = [];
        if (found) parts.push(verdictText(found));
        parts.push(t(split ? 'guitar_pan.remove' : 'guitar_pan.create'));
        const text = parts.join(' ');
        button.title = text;
        button.setAttribute('aria-label', text);
    }
}

// Make the guitar's three strips for the loaded song, or put the guitar back,
// once asked; the song plays on from where it was.
async function toggleGuitarSplit() {
    if (!player.key || player.splitting) return;
    const split = guitarIsSplit();
    const found = player.guitarPan;
    const question = split ? 'guitar_pan.ask_remove'
        : found && found.verdict === 'different' ? 'guitar_pan.ask_create' : 'guitar_pan.ask_create_anyway';
    if (!window.confirm(t(question))) return;
    const key = player.key;
    player.splitting = true;
    renderGuitarPan();
    setPlayerStatus(t(split ? 'guitar_pan.removing' : 'guitar_pan.splitting'));
    try {
        const response = await postApi(`/api/library/${key}/guitar-split${split ? '/delete' : ''}`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'guitar_pan.failed');
        if (player.key !== key) return;
        const resume = player.playing;
        if (resume) pause();
        player.buffers = null;
        player.peaks = null;
        await loadPreview(resume);
        // The strips gone take their solo with them, and their mutes go across.
        const shown = new Set(player.voices.map(stem => stem.id));
        if (mixer.solo && !shown.has(mixer.solo)) mixer.solo = null;
        carryGuitarMute(shown.has(GUITAR_PARTS[0].id));
        changed();
    } catch (error) {
        if (player.key === key) setPlayerStatus(errorText(error), true);
    } finally {
        player.splitting = false;
        renderGuitarPan();
    }
}

// --- Console settings: global, or per song --------------------------------------
//
// The console always edits `mixer`, `semitones` and `tempo`. With settings per
// song, clicking a separated song saves the global settings aside, loads the
// song's (a copy of the global ones until it is changed) and plays it. A
// change made then becomes that song's own settings.

// A copy of the console's settings.
function snapshot() {
    return { muted: [...mixer.muted], solo: mixer.solo, gains: { ...mixer.gains }, pans: { ...mixer.pans }, semitones, tempo };
}

function loadSettings(s) {
    mixer.muted = new Set(s.muted);
    mixer.solo = s.solo;
    mixer.gains = { ...s.gains };
    mixer.pans = { ...(s.pans || {}) };
    semitones = s.semitones;
    tempo = s.tempo;
}

// The global settings, wherever they are kept right now.
function currentGlobal() {
    return editing === null ? snapshot() : globalSettings;
}

// What a song is exported (and previewed) with: its own settings only while
// settings per song are on.
function settingsOf(song) {
    return perSong && song.settings ? song.settings : currentGlobal();
}

function editSong(song) {
    if (!perSong || song.key === null) return;
    if (editing === null) globalSettings = snapshot();
    editing = song.id;
    loadSettings(song.settings || globalSettings);
    renderSongs();
    openPreview(song.key);  // redraws the console too
}

function editGlobal() {
    if (editing === null) return;
    editing = null;
    loadSettings(globalSettings);
    globalSettings = null;
    renderSongs();
    renderMixer();
}

function setPerSong(on) {
    if (on === perSong) return;
    if (!on) editGlobal();
    perSong = on;
    discardResult();
    renderSongs();
    renderMixer();
}

// A change made while editing a song becomes that song's own settings.
function rememberEdit() {
    const song = songById(editing);
    if (!song) return;
    const first = song.settings === null;
    song.settings = snapshot();
    if (first) renderSongs();
}

function mutedIn(s, id) {
    return s.solo ? s.solo !== id : s.muted.includes(id);
}

// What the console silences: what the preview plays, in either mode, and what a
// practice mode takes out.
function isMuted(id) {
    return practiced(id) || mutedIn(snapshot(), id);
}

// --- Practice modes ---------------------------------------------------------------------
// One button per instrument (PRACTICE_STEMS): on, that stem is silenced for every song,
// over its own settings, which stay as they were; off, all is back. A click practises that
// one alone (the others back; again, none); Shift + click adds or takes away one. For
// listening only: nothing is kept (not even across a reload) and exports never see it.
const PRACTICE_STEMS = ['guitar', 'bass', 'drums', 'vocals', 'piano'];
const practice = new Set();
const practiceButtons = {};

function practiced(id) {
    const stem = id.startsWith('guitar_') ? 'guitar' : id;  // the guitar's parts go with it
    return practice.has(stem);
}

function togglePractice(id, add = false) {
    if (add) {
        if (practice.has(id)) practice.delete(id);
        else practice.add(id);
    } else {
        const alone = practice.size === 1 && practice.has(id);
        practice.clear();
        if (!alone) practice.add(id);
    }
    renderMixer();
}

function initPracticeModes() {
    const label = createTextElement('span', 'practice-modes__label', 'practice.label');
    const buttons = PRACTICE_STEMS.map((id) => {
        const stem = STEMS.find(s => s.id === id);
        const button = createElement('button', 'practice-modes__btn');
        button.type = 'button';
        button.style.setProperty('--stem-color', stem.color);
        button.addEventListener('click', event => togglePractice(id, event.shiftKey));
        practiceButtons[id] = button;
        return button;
    });
    practiceModes.replaceChildren(label, ...buttons);
    renderPracticeModes();
}

function renderPracticeModes() {
    for (const id of PRACTICE_STEMS) {
        const button = practiceButtons[id];
        if (!button) continue;
        const name = stemName(id);
        button.textContent = name;
        button.setAttribute('aria-pressed', String(practice.has(id)));
        button.title = t('practice.title', { stem: name });
    }
}

// What an export silences. Exports take the guitar whole: it is in while any of
// its parts is heard (a part soloed, or not all three muted).
function exportMutedIn(s, id) {
    if (id !== 'guitar') return mutedIn(s, id);
    const parts = GUITAR_PARTS.map(part => part.id);
    if (parts.includes(s.solo)) return false;
    if (s.solo) return s.solo !== id;
    return s.muted.includes(id) || parts.every(part => s.muted.includes(part));
}

// The guitar's mute goes to its three parts when they come, and back when they
// go: a strip never keeps a mute nobody can see.
function carryGuitarMute(split) {
    const parts = GUITAR_PARTS.map(part => part.id);
    if (split && mixer.muted.delete('guitar')) parts.forEach(part => mixer.muted.add(part));
    if (!split) {
        if (parts.every(part => mixer.muted.has(part))) mixer.muted.add('guitar');
        parts.forEach(part => mixer.muted.delete(part));
    }
}

// What an export leaves out: in stems mode, nothing (every stem is a file).
function isExcluded(id, s = snapshot()) {
    return mode !== 'stems' && exportMutedIn(s, id);
}

// S, M and faders work in mix mode, and in stems mode while previewing, where
// they only change what is heard.
function consoleIsLive() {
    return mode === 'mix' || player.key !== null;
}

function planExclude(s = snapshot()) {
    return STEMS.filter(stem => isExcluded(stem.id, s)).map(stem => stem.id);
}

function planGains(s = snapshot()) {
    const gains = {};
    for (const stem of STEMS) {
        if (!isExcluded(stem.id, s) && s.gains[stem.id] !== 0) gains[stem.id] = s.gains[stem.id];
    }
    return gains;
}

// Same rules as the server's MixPlan.build; null when the plan is valid.
function planProblem(s = snapshot()) {
    if (mode === 'stems') return null;
    const excluded = planExclude(s);
    if (excluded.length === STEMS.length) return t('plan.all_muted');
    return null;  // nothing changed is fine: exporting is always allowed
}

// Whose settings the console shows, when that can vary.
function editingLabel() {
    if (!perSong) return '';
    const song = songById(editing);
    return song ? t('plan.editing_song', { title: song.title }) : t('plan.editing_global');
}

function describePlan() {
    const pitch = (semitones ? t('plan.transposed', { semitones: formatSemitones(semitones) }) : '')
        + (tempo !== 100 ? t('plan.tempo', { tempo }) : '');
    const who = editingLabel();
    if (mode === 'stems') {
        const listening = player.key !== null
            ? t('plan.stems_listening') : '';
        return who + t('plan.stems') + pitch + listening;
    }
    const problem = planProblem();
    if (problem) return who + problem;
    const names = (ids) => ids.map(stemName).join(', ');
    const excluded = planExclude();
    const kept = STEMS.filter(s => !excluded.includes(s.id)).map(s => s.id);
    const hasFaders = Object.keys(planGains()).length > 0;
    const faders = hasFaders ? t('plan.faders') : '';
    if (kept.length === 1) return who + t('plan.solo', { stems: names(kept) }) + faders + pitch;
    if (excluded.length) return who + t('plan.without', { stems: names(excluded) }) + faders + pitch;
    if (hasFaders) return who + t('plan.remix') + pitch;
    return who + t('plan.full') + pitch;
}

// A change to a song's settings (mute, solo, faders, key, tempo): a finished
// result no longer matches the console.
function changed() {
    discardResult();
    rememberEdit();
    renderMixer();
}

// S, M and faders: in stems mode they don't change the export, so a finished
// result still matches and is kept.
function mixerChanged() {
    if (mode === 'stems') {
        rememberEdit();
        renderMixer();
    } else {
        changed();
    }
}

// Mode, format and model belong to the whole export, not to one song.
function exportSettingChanged() {
    discardResult();
    renderMixer();
}

function toggleMute(id) {
    mixer.solo = null;
    if (mixer.muted.has(id)) mixer.muted.delete(id);
    else mixer.muted.add(id);
    mixerChanged();
}

function toggleSolo(id) {
    mixer.solo = mixer.solo === id ? null : id;
    mixerChanged();
}

// --- Pan -------------------------------------------------------------------------------
// A strip's pan, -1 (all left) to 1 (all right): a Web Audio StereoPannerNode after its
// fader; an export pans that stem the same way (audio.pan, the node's own law).
const PAN_STEPS = 100;

function panOf(id) {
    return (mixer.pans && mixer.pans[id]) || 0;
}

function setPan(id, value) {
    const pan = Math.round(Math.min(1, Math.max(-1, value)) * PAN_STEPS) / PAN_STEPS;
    mixer.pans = { ...mixer.pans, [id]: pan };
    mixerChanged();
}

// "C", "L35", "R100".
function panText(pan) {
    const amount = Math.round(Math.abs(pan) * 100);
    return amount === 0 ? 'C' : (pan < 0 ? 'L' : 'R') + amount;
}

function createPanner(id) {
    const panner = createElement('input', 'panner');
    panner.type = 'range';
    panner.min = String(-PAN_STEPS);
    panner.max = String(PAN_STEPS);
    panner.step = '1';
    panner.addEventListener('input', () => setPan(id, Number(panner.value) / PAN_STEPS));
    panner.addEventListener('dblclick', () => setPan(id, 0));
    panner.addEventListener('mousedown', (event) => {
        if (!(event.ctrlKey || event.metaKey)) return;
        event.preventDefault();  // Ctrl + click (Cmd on a Mac): back to the centre
        setPan(id, 0);
    });
    return panner;
}

function showPanner(panner, id) {
    const pan = panOf(id);
    panner.value = String(Math.round(pan * PAN_STEPS));
    const text = panText(pan);
    panner.setAttribute('aria-valuetext', text);
    panner.title = t('console.pan_title', { pan: text });
    panner.classList.toggle('is-off-centre', pan !== 0);
}

function setGain(id, db) {
    mixer.gains[id] = Math.min(GAIN_MAX_DB, Math.max(GAIN_MIN_DB, db));
    mixerChanged();
}

function setMode(value) {
    mode = value;
    exportSettingChanged();
}

function setFormat(value) {
    format = value;
    exportSettingChanged();
}

// The model separates the pending songs; separated ones keep theirs. A
// pending link may already be cached for the new model.
function setModel(value) {
    if (value === model) return;
    model = value;
    pendingSongs().filter(s => s.kind === 'youtube').forEach(checkCached);
    exportSettingChanged();
}

function setSemitones(value) {
    semitones = Math.min(SEMITONES_MAX, Math.max(SEMITONES_MIN, value));
    changed();
}

// --- Tempo in BPM -----------------------------------------------------------------------
// The console shows the tempo as the song's BPM (the analysis', as the click counts it) at
// the speed set, and beside TEMPO how far that is from the song's own ("(+10%)"); + and -
// move it 5 BPM; a double click types one (a point for decimals); Ctrl + click goes back to
// the song's own. Kept as a whole percent (what the server takes), so a BPM typed lands on
// the nearest one 1% reaches. With no song (or no analysis), it counts from TEMPO_DEFAULT_BPM.
function songBaseBpm() {
    if (!player.analysis || !player.buffers || !player.analysis.bpm) return TEMPO_DEFAULT_BPM;
    return player.analysis.bpm * songBeats().factor;
}

// Whole BPM, as the click shows them (the analysis' own is rarely whole: 87.4).
function formatBpm(bpm) {
    return String(Math.round(bpm));
}

function renderTempoValue() {
    const change = tempo - 100;
    tempoChange.textContent = change ? `(${change > 0 ? '+' : '−'}${Math.abs(change)}%)` : '';
    if (tempoValue.querySelector('input')) return;  // being typed in
    const base = songBaseBpm();
    tempoValue.textContent = `${formatBpm(base * tempo / 100)} BPM`;
    tempoValue.title = t('console.tempo_bpm_title', { percent: tempo, bpm: formatBpm(base) });
}

function bpmToTempo(bpm) {
    return Math.round(bpm / songBaseBpm() * 100);
}

function stepTempo(direction) {
    const base = songBaseBpm();
    const target = Math.round(base * tempo / 100) + direction * TEMPO_BPM_STEP;
    let next = bpmToTempo(target);
    if (next === tempo) next += direction;  // always a step
    setTempo(next);
}

// Ctrl + click anywhere on a knob's face (its name or its value) puts back the song's
// own: tempo 100%, key 0. Not while its − and + can't be used either (an export runs).
function resetOnCtrlClick(value, down, up, reset) {
    value.closest('.knob__face').addEventListener('click', (event) => {
        if (!(event.ctrlKey || event.metaKey) || (down.disabled && up.disabled)) return;
        event.preventDefault();
        reset();
    });
}

function initTempoValue() {
    resetOnCtrlClick(tempoValue, tempoDown, tempoUp, () => setTempo(100));
    resetOnCtrlClick(pitchValue, pitchDown, pitchUp, () => setSemitones(0));
    tempoValue.addEventListener('dblclick', () => {
        if (tempoDown.disabled && tempoUp.disabled) return;
        const base = songBaseBpm();
        const input = document.createElement('input');
        input.className = 'knob__input';
        input.type = 'text';
        input.inputMode = 'decimal';
        input.value = formatBpm(base * tempo / 100);
        input.setAttribute('aria-label', t('console.tempo_type_bpm'));
        let done = false;
        const finish = (keep) => {
            if (done) return;
            done = true;
            const value = Number(input.value.replace(',', '.'));
            input.remove();
            if (keep && Number.isFinite(value) && value > 0) setTempo(bpmToTempo(value));
            else renderTempoValue();
        };
        input.addEventListener('keydown', (event) => {
            event.stopPropagation();  // not the page's shortcuts
            if (event.key === 'Enter') finish(true);
            else if (event.key === 'Escape') finish(false);
        });
        input.addEventListener('blur', () => finish(true));
        tempoValue.replaceChildren(input);
        input.focus();
        input.select();
    });
}

function setTempo(value) {
    const stepped = Math.round(value / TEMPO_STEP) * TEMPO_STEP;
    tempo = Math.min(TEMPO_MAX, Math.max(TEMPO_MIN, stepped));
    changed();
}

function renderMixer() {
    rememberSession();
    const busy = exporting();
    const live = consoleIsLive();
    const shown = new Set(player.voices.map(stem => stem.id));
    for (const stem of stripOrder()) {
        const s = strips[stem.id];
        s.strip.hidden = !shown.has(stem.id);
        const excluded = isExcluded(stem.id);
        s.strip.classList.toggle('is-excluded', excluded);
        s.solo.setAttribute('aria-pressed', String(live && mixer.solo === stem.id));
        s.mute.setAttribute('aria-pressed', String(live && !mixer.solo && mixer.muted.has(stem.id)));
        s.mute.classList.toggle('is-practice', practiced(stem.id));
        s.strip.classList.toggle('is-practiced', practiced(stem.id));
        s.solo.disabled = busy || !live;
        s.mute.disabled = busy || !live;
        s.fader.disabled = busy || !live;  // muted too: the level waits for the unmute
        showFader(s.fader, s.gainReadout, gainOf(stem.id));
        showPanner(s.panner, stem.id);
        s.panner.disabled = busy || !live;
    }
    modelDemucs.setAttribute('aria-pressed', String(model === 'htdemucs_6s'));
    modelRoformer.setAttribute('aria-pressed', String(model === 'bs_roformer_sw'));
    // Only worth a word when RoFormer would run on the CPU (much slower).
    modelHint.hidden = !(model === 'bs_roformer_sw' && roformerOnCpu());
    modelHint.textContent = modelHint.hidden ? '' : t('model.hint_cpu');
    modelHint.classList.toggle('is-warn', !modelHint.hidden);
    modelDemucs.disabled = separating();
    modelRoformer.disabled = separating();
    renderPracticeModes();
    renderStripSelection();
    const edited = songById(editing);
    pitchValue.textContent = formatSemitones(semitones);
    pitchDown.disabled = busy || semitones <= SEMITONES_MIN;
    pitchUp.disabled = busy || semitones >= SEMITONES_MAX;
    renderTempoValue();
    tempoDown.disabled = busy || tempo <= TEMPO_MIN;
    tempoUp.disabled = busy || tempo >= TEMPO_MAX;
    updateButtons();
    applyPreviewGains();
    syncPreviewSettings();
}

function dbToPercent(db) {
    if (db === null || db === undefined) return 0;
    return Math.max(0, Math.min(100, (db - METER_FLOOR_DB) / -METER_FLOOR_DB * 100));
}

// One bar of a meter: its level now (up at once, down at METER_FALL_DB_PER_S), and the
// highest one of the last moment. True while it still shows something.
function showLevel(bar, db, now) {
    const level = db === null || db === undefined ? null : db;
    let shown = bar.shown === null ? null : bar.shown - METER_FALL_DB_PER_S * (now - bar.shownAt) / 1000;
    if (shown !== null && shown <= METER_FLOOR_DB) shown = null;
    if (level !== null && (shown === null || level > shown)) shown = level;
    bar.shown = shown;
    bar.shownAt = now;
    bar.cover.style.height = (100 - dbToPercent(shown)) + '%';
    if (level !== null && (bar.hold === null || level >= bar.hold || now - bar.heldAt > PEAK_HOLD_MS)) {
        bar.hold = level;
        bar.heldAt = now;
    } else if (level === null && now - bar.heldAt > PEAK_HOLD_MS) {
        bar.hold = null;
    }
    bar.peak.hidden = bar.hold === null;
    bar.peak.style.bottom = dbToPercent(bar.hold) + '%';
    bar.peak.classList.toggle('is-hot', bar.hold !== null && bar.hold > -3);
    return shown !== null || bar.hold !== null;
}

// `level` is one dBFS value (the server's peak) or [left, right] (live). The readout
// holds the highest peak since it was reset. True while the meter still shows something.
function setMeter(meters, readout, level) {
    const now = performance.now();
    const [left, right] = Array.isArray(level) ? level : [level, level];
    const lit = showLevel(meters.bars[0], left, now) | showLevel(meters.bars[1], right, now);
    const loudest = [left, right].filter(v => v !== null && v !== undefined);
    if (loudest.length && (meters.max === null || Math.max(...loudest) > meters.max)) {
        meters.max = Math.max(...loudest);
        readout.textContent = formatDb(meters.max);
    }
    return Boolean(lit);
}

// Peaks measured by the server for the song just processed (dBFS), or live
// ones while previewing.
function updateMeters(levels) {
    let lit = false;
    for (const stem of stripOrder()) {
        const s = strips[stem.id];
        lit = setMeter(s.meters, s.peakReadout, levels.stems[stem.id]) || lit;
    }
    return setMeter(masterMeter, masterPeak, levels.master) || lit;
}

// Nothing more to show (stopped, or another song): the bars fall away at their own pace.
let meterFall = 0;

function clearMeters() {
    cancelAnimationFrame(meterFall);
    const fall = () => {
        if (player.playing) return;  // the player's frames show the levels again
        if (updateMeters({ stems: {}, master: null })) meterFall = requestAnimationFrame(fall);
    };
    fall();
}

// --- Separating and exporting -------------------------------------------------------
//
// Two steps: "Separate" downloads and separates the pending songs into the
// server's stem cache (the slow part, once per song and model); "Export"
// mixes the ticked separated songs, each with its settings, into a ZIP
// (seconds, as often as wanted).

// --- The export dialog ----------------------------------------------------------------
//
// Exportar… opens a grid of the library: a tick per song (the library's own
// selection, song.checked) and, per song, its key, its tempo, the stems it
// keeps and the click. "Iguales para todas" gives every song the settings of
// the grid's first row and greys the songs' own; "Por canción" the other way
// round. A song's row starts from its console settings (mutes, key, tempo);
// faders don't travel: every stem goes at 0 dB. Mix (one file per song, the
// click mixed in) or stems (a file per stem chosen, the click its own), MP3 320.

// rows: by song id; inserts: whether the songs' inserts go into the files (exportInserts).
const exportPlan = { each: null, global: null, rows: new Map(), inserts: true };

const STEM_IDS = STEMS.map(stem => stem.id);

// Console settings as export settings: the stems not muted, key and tempo.
function exportSettingsFrom(s) {
    return { semitones: s.semitones, tempo: s.tempo, stems: STEM_IDS.filter(id => !exportMutedIn(s, id)), click: false };
}

function exportRowOf(song) {
    if (!exportPlan.rows.has(song.id)) exportPlan.rows.set(song.id, exportSettingsFrom(settingsOf(song)));
    return exportPlan.rows.get(song.id);
}

// The dialog's settings, from the console's the first time they are needed.
function ensureExportPlan() {
    if (exportPlan.global !== null) return;
    exportPlan.global = exportSettingsFrom(currentGlobal());
    exportPlan.each = perSong;
}

// What a song will be exported with.
function exportSettingsOf(song) {
    ensureExportPlan();
    return exportPlan.each ? exportRowOf(song) : exportPlan.global;
}

// Same rules as the server's (schemas.ExportRequest); null when the song can go.
function exportSettingsProblem(s) {
    if (mode === 'stems') return s.stems.length || s.click ? null : t('server.nothing_to_export');
    if (s.stems.length === 0) return t('plan.all_muted');
    return null;  // every stem as it is still exports: inserts, pans, the loop
}

// Why the ticked songs can't be exported: too many, or the first one whose
// settings make no sense. null when they can.
function exportProblem() {
    const chosen = checkedSongs();
    if (chosen.length > MAX_SONGS) return { song: null, problem: t('export.too_many', { max: MAX_SONGS }) };
    if (exportPlan.global === null) return null;  // never opened: nothing to say yet
    for (const song of chosen) {
        const problem = exportSettingsProblem(exportSettingsOf(song));
        if (problem) return { song, problem };
    }
    return null;
}

function openExportDialog() {
    if (exportBtn.disabled) return;
    ensureExportPlan();
    setFormat('mp3');
    renderExportDialog();
    updateButtons();
    if (!exportDialog.open) exportDialog.showModal();
    exportGo.focus();
}

// One setting changed in the grid: re-render it, keeping the focus where it was.
function exportChanged() {
    const focused = document.activeElement && exportDialog.contains(document.activeElement)
        ? document.activeElement.dataset.cell : null;
    discardResult();
    renderExportDialog();
    updateButtons();
    if (focused) {
        const again = [...exportSummary.querySelectorAll('[data-cell]')].find(e => e.dataset.cell === focused);
        if (again) again.focus();
    }
}

function exportStepper(s, field, row, off) {
    const [low, high, step, show] = field === 'semitones'
        ? [SEMITONES_MIN, SEMITONES_MAX, 1, (v) => formatSemitones(v)]
        : [TEMPO_MIN, TEMPO_MAX, 5, (v) => v + '%'];
    const cell = createElement('div', 'xgrid__stepper');
    const button = (sign, label) => {
        const b = createElement('button', 'xgrid__step', sign < 0 ? '−' : '+');
        b.type = 'button';
        b.dataset.cell = `${row}:${field}:${sign}`;
        b.setAttribute('aria-label', label);
        b.disabled = off || (sign < 0 ? s[field] <= low : s[field] >= high);
        b.addEventListener('click', () => {
            s[field] = Math.min(high, Math.max(low, s[field] + sign * step));
            exportChanged();
        });
        return b;
    };
    const names = field === 'semitones' ? ['console.pitch_down', 'console.pitch_up'] : ['console.tempo_down', 'console.tempo_up'];
    cell.append(button(-1, t(names[0])), createElement('span', 'xgrid__value', show(s[field])), button(1, t(names[1])));
    return cell;
}

function exportToggle(s, what, row, off) {
    const on = what === 'click' ? s.click : s.stems.includes(what);
    const label = what === 'click' ? t('metro.click') : stemName(what);
    const b = createElement('button', 'xgrid__toggle', what === 'click' ? '♩' : label.slice(0, 3));
    b.type = 'button';
    b.dataset.cell = `${row}:${what}`;
    b.title = label;
    b.setAttribute('aria-label', label);
    b.setAttribute('aria-pressed', String(on));
    b.disabled = off;
    const stem = STEMS.find(x => x.id === what);
    if (stem) b.style.setProperty('--stem-color', stem.color);
    b.addEventListener('click', () => {
        if (what === 'click') s.click = !s.click;
        else s.stems = on ? s.stems.filter(id => id !== what) : STEM_IDS.filter(id => id === what || s.stems.includes(id));
        exportChanged();
    });
    return b;
}

function exportGridRow(className, tick, name, s, row, off) {
    const line = createElement('div', 'xgrid__row ' + className + (off ? ' is-off' : ''));
    line.append(tick, name, exportStepper(s, 'semitones', row, off), exportStepper(s, 'tempo', row, off));
    const toggles = createElement('div', 'xgrid__toggles');
    toggles.append(...STEM_IDS.map(id => exportToggle(s, id, row, off)), exportToggle(s, 'click', row, off));
    line.append(toggles);
    return line;
}

function renderExportDialog() {
    exportMix.setAttribute('aria-pressed', String(mode === 'mix'));
    exportStems.setAttribute('aria-pressed', String(mode === 'stems'));
    exportGlobal.setAttribute('aria-pressed', String(!exportPlan.each));
    exportEach.setAttribute('aria-pressed', String(Boolean(exportPlan.each)));
    exportFx.checked = exportPlan.inserts;
    exportFx.disabled = exporting();
    if (exportPlan.global === null) return;
    const library = shownSeparated();
    const busy = exporting();
    const head = createElement('div', 'xgrid__row xgrid__head');
    head.append(createElement('span'), createElement('span', null, t('export.col_song')),
        createElement('span', null, t('console.pitch')), createElement('span', null, t('console.tempo')),
        createElement('span', null, t('export.col_stems')));
    // The first row: the settings every song takes, and the tick for all of them.
    const all = createElement('input', 'song-check');
    all.type = 'checkbox';
    all.dataset.cell = 'all:tick';
    const ticked = library.filter(song => song.checked).length;
    all.checked = library.length > 0 && ticked === library.length;
    all.indeterminate = ticked > 0 && ticked < library.length;
    all.disabled = busy;
    all.setAttribute('aria-label', t('export.tick_all'));
    all.addEventListener('change', () => {
        for (const song of library) song.checked = all.checked;
        renderSongs();
        exportChanged();
    });
    const rows = [head, exportGridRow('xgrid__global', all, createElement('span', 'xgrid__name', t('export.all_songs')),
        exportPlan.global, 'all', Boolean(exportPlan.each) || busy)];
    for (const song of library) {
        const tick = createElement('input', 'song-check');
        tick.type = 'checkbox';
        tick.checked = song.checked;
        tick.disabled = busy;
        tick.dataset.cell = `${song.id}:tick`;
        tick.setAttribute('aria-label', t('export.tick_song', { label: song.track || song.title }));
        tick.addEventListener('change', () => {
            song.checked = tick.checked;
            renderSongs();
            exportChanged();
        });
        const name = createElement('span', 'xgrid__name');
        name.append(createElement('span', 'xgrid__track', song.track || song.title));
        if (song.artist) name.append(createElement('span', 'xgrid__artist', song.artist));
        name.title = song.title;
        const s = exportPlan.each ? exportRowOf(song) : exportPlan.global;
        const line = exportGridRow('xgrid__song', tick, name, s, String(song.id), !exportPlan.each || busy);
        line.classList.toggle('is-ticked', song.checked);
        const problem = song.checked ? exportSettingsProblem(s) : null;
        if (problem) {
            line.classList.add('is-error');
            line.title = problem;
        }
        rows.push(line);
    }
    if (!library.length) rows.push(createElement('p', 'export__empty', t('export.none')));
    exportSummary.replaceChildren(...rows);
    exportCount.textContent = t('export.count', { n: checkedSongs().length });
}

function chooseExport(kind) {
    setMode(kind);
    exportChanged();
}

function chooseExportScope(each) {
    exportPlan.each = each;
    exportChanged();
}

function initExportDialog() {
    exportBtn.addEventListener('click', openExportDialog);
    exportMix.addEventListener('click', () => chooseExport('mix'));
    exportStems.addEventListener('click', () => chooseExport('stems'));
    exportGlobal.addEventListener('click', () => chooseExportScope(false));
    exportEach.addEventListener('click', () => chooseExportScope(true));
    exportFx.addEventListener('change', () => { exportPlan.inserts = exportFx.checked; });
    exportGo.addEventListener('click', () => {
        exportDialog.close();
        setFormat('mp3');
        startExport();
    });
    for (const button of [exportClose, exportCancel]) button.addEventListener('click', () => exportDialog.close());
    exportDialog.addEventListener('click', (event) => {
        if (event.target === exportDialog) exportDialog.close();
    });
}

function updateButtons() {
    const busy = exporting();
    const pending = pendingSongs().length;
    const ticked = checkedSongs().length;
    const problem = exportProblem();
    separateBtn.textContent = t('console.separate_btn', { n: pending });
    separateBtn.disabled = separating() || separationStarting || pending === 0;
    playlistAdd.disabled = ticked === 0;  // "+ Agregar" adds the library's selection
    // Exportar… opens the grid whenever the library has songs; the grid's own
    // Exportar is the one the ticks and a problem block, saying why.
    exportBtn.disabled = busy || separatedSongs().length === 0;
    exportGo.textContent = t('console.export_btn', { n: ticked });
    exportGo.disabled = busy || ticked === 0 || problem !== null;
    exportGo.title = !problem ? ''
        : problem.song ? t('export.problem', { title: problem.song.track || problem.song.title, problem: problem.problem })
            : problem.problem;
    exportProblemLine.textContent = exportGo.title;
    exportProblemLine.hidden = !problem;
    if (exportBtn.disabled && exportDialog.open) exportDialog.close();
    if (exportDialog.open) renderExportDialog();
}

// The global mute (the master's M): silences the mix (the master) and the click.
// Not kept: the sound comes back on a reload, as the click does.
let masterMuted = false;
// --- Selecting strips by number ------------------------------------------------------------
// The number row (1, 2, ... 0, by key position: any keyboard layout) selects one of the strips
// shown, left to right, the click and the master last (that one alone; again, none); with
// Shift it adds or takes away one, the others kept. S solos the selected stem, M mutes or
// unmutes the selected strips (the click's M and the master's too). Esc lets them all go.
// Not while typing (session.js).
const stripSelection = new Set();

// The strips the number row reaches, in order: [id, strip element].
function numberedStrips() {
    const shown = stripOrder().filter(stem => !strips[stem.id].strip.hidden)
        .map(stem => [stem.id, strips[stem.id].strip]);
    return [...shown, ['click', metroBtn.closest('.strip')], ['master', masterMute.closest('.strip')]]
        .filter(([, element]) => element);
}

function renderStripSelection() {
    for (const [id, element] of numberedStrips()) element.classList.toggle('is-selected', stripSelection.has(id));
    // A strip hidden since (a guitar part) lets go.
    const reachable = new Set(numberedStrips().map(([id]) => id));
    for (const id of [...stripSelection]) if (!reachable.has(id)) stripSelection.delete(id);
}

function selectStripByNumber(n, add = false) {
    const entry = numberedStrips()[n];
    if (!entry) return false;
    const [id] = entry;
    if (add) {
        if (stripSelection.has(id)) stripSelection.delete(id);
        else stripSelection.add(id);
    } else {
        const alone = stripSelection.size === 1 && stripSelection.has(id);
        stripSelection.clear();
        if (!alone) stripSelection.add(id);
    }
    renderStripSelection();
    return true;
}

function clearStripSelection() {
    if (!stripSelection.size) return false;
    stripSelection.clear();
    renderStripSelection();
    return true;
}

// S: the selected stem solo (the first one selected; one stem plays solo at a time).
function soloSelected() {
    const id = [...stripSelection].find(s => strips[s]);
    if (!id || strips[id].solo.disabled) return false;
    toggleSolo(id);
    return true;
}

// M: every selected strip muted, or all unmuted when they all were.
function muteSelected() {
    const stems = [...stripSelection].filter(id => strips[id] && !strips[id].mute.disabled);
    const others = [...stripSelection].filter(id => !strips[id]);
    if (!stems.length && !others.length) return false;
    if (stems.length) {
        const allMuted = stems.every(id => !mixer.solo && mixer.muted.has(id));
        mixer.solo = null;
        for (const id of stems) {
            if (allMuted) mixer.muted.delete(id);
            else mixer.muted.add(id);
        }
        mixerChanged();
    }
    if (others.includes('click') && !metroBtn.disabled) metroBtn.click();
    if (others.includes('master') && !masterMute.disabled) masterMute.click();
    return true;
}

function toggleMasterMute() {
    masterMuted = !masterMuted;
    applyMasterMute();
}

function applyMasterMute() {
    const { nodes, context } = player;
    if (nodes) {
        nodes.master.gain.setTargetAtTime(masterMuted ? 0 : 1, context.currentTime, 0.02);
        nodes.click.gain.value = masterMuted ? 0 : clickGain();
    }
    masterMute.setAttribute('aria-pressed', String(masterMuted));
}
