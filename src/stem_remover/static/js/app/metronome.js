'use strict';
// Part of the page's script (see app.js): the speed trainer, the metronome and the count-in.

// --- Speed trainer ---------------------------------------------------------------
//
// Practice a passage slow, then faster: with the loop on and the tempo live,
// every `reps` passes of the loop raise the tempo `step`, up to `to`. Turned
// on, it first sets the tempo to `from` (null: it starts from the one set).
// All tempos stay on the console's own grid (TEMPO_STEP, TEMPO_MIN..MAX).

const TRAINER_CHOICES = {
    from: [null, 50, 60, 70, 75, 80, 85, 90],
    step: [5, 10],
    reps: [1, 2, 3, 4],
    to: [80, 90, 100, 105, 110, 115, 120, 125],
};
const TRAINER_DEFAULTS = { from: null, step: 5, reps: 1, to: 100 };
const TRAINER_STORAGE_KEY = 'stem_remover.trainer';
const trainer = {
    on: false,
    last: null,    // the position at the previous check
    passes: 0,     // loop passes played at the current tempo
    ...TRAINER_DEFAULTS,
};

function initTrainer() {
    try {
        const saved = JSON.parse(localStorage.getItem(TRAINER_STORAGE_KEY) || '{}');
        for (const name of Object.keys(TRAINER_CHOICES)) {
            if (TRAINER_CHOICES[name].includes(saved[name])) trainer[name] = saved[name];
        }
    } catch {
        // Storage blocked or unreadable: the defaults.
    }
    const selects = { from: trainerFrom, step: trainerStep, reps: trainerReps, to: trainerTo };
    for (const [name, select] of Object.entries(selects)) {
        select.addEventListener('change', () => {
            const value = select.value === '' ? null : Number(select.value);
            if (!TRAINER_CHOICES[name].includes(value)) return;
            trainer[name] = value;
            trainer.passes = 0;
            rememberTrainer();
            renderTrainer();
        });
    }
    trainerBtn.addEventListener('click', () => {
        renderTrainer();
        if (!trainerDialog.open) trainerDialog.showModal();
        trainerStart.focus();
    });
    trainerStart.addEventListener('click', () => {
        trainerDialog.close();
        if (!trainer.on && !activeLoop()) setLooping(true);  // the stretch marked, or the next 8 s
        setTrainer(!trainer.on);
    });
    for (const button of [trainerClose, trainerCancel]) button.addEventListener('click', () => trainerDialog.close());
    trainerDialog.addEventListener('click', (event) => {
        if (event.target === trainerDialog) trainerDialog.close();
    });
}

function rememberTrainer() {
    try {
        const { from, step, reps, to } = trainer;
        localStorage.setItem(TRAINER_STORAGE_KEY, JSON.stringify({ from, step, reps, to }));
    } catch {
        // Not remembered: the next visit starts with the defaults.
    }
}

function setTrainer(on) {
    trainer.on = on;
    trainer.last = null;
    trainer.passes = 0;
    if (on && trainer.from !== null) setTempo(trainer.from);  // renders the trainer too
    renderTrainer();
}

// Entrenar opens the trainer's settings once a song is loaded (with the
// live shifter); it trains while the loop is on.
function renderTrainer() {
    const ready = player.shifter !== null && player.buffers !== null;
    const usable = ready && activeLoop() !== null;
    const busy = exporting();
    trainerBtn.disabled = !ready || busy;
    trainerBtn.setAttribute('aria-pressed', String(trainer.on && usable));
    trainerBtn.textContent = t(trainer.on && usable ? 'trainer.label_on' : 'trainer.label');
    trainerStart.textContent = t(trainer.on ? 'trainer.stop' : 'trainer.start');
    trainerStart.disabled = busy;
    const options = {
        from: [trainerFrom, (v) => v === null ? t('trainer.from_current') : v + '%'],
        step: [trainerStep, (v) => '+' + v + '%'],
        reps: [trainerReps, (v) => '×' + v],
        to: [trainerTo, (v) => v + '%'],
    };
    for (const [name, [select, label]] of Object.entries(options)) {
        if (select.options.length !== TRAINER_CHOICES[name].length) {
            select.replaceChildren(...TRAINER_CHOICES[name].map((value) => {
                const option = createElement('option', '', label(value));
                option.value = value === null ? '' : String(value);
                return option;
            }));
        } else if (name === 'from') {
            select.options[0].textContent = label(null);  // the one text that changes language
        }
        select.value = trainer[name] === null ? '' : String(trainer[name]);
        select.disabled = busy;
    }
    trainerInfo.textContent = !(trainer.on && usable) ? ''
        : tempo >= trainer.to ? t('trainer.reached', { tempo })
        : t('trainer.progress', { tempo, to: trainer.to, pass: trainer.passes + 1, reps: trainer.reps });
}

// Called every 50 ms while playing (the click scheduler's timer): a loop
// pass ends where the position jumps back.
function checkTrainer(position) {
    const last = trainer.last;
    trainer.last = position;
    if (!trainer.on || !player.shifter || !player.playedLoop || last === null) return;
    if (position >= last - 0.05 || tempo >= trainer.to) return;
    trainer.passes += 1;
    if (trainer.passes >= trainer.reps) {
        trainer.passes = 0;
        setTempo(Math.min(trainer.to, tempo + trainer.step));  // renders the trainer too
    } else {
        renderTrainer();
    }
}

// --- Metronome and count-in ------------------------------------------------------
//
// The song's own beats (analysis.py, found once on the server) click through
// their own gain, scheduled a little ahead on the audio clock, so they follow
// loops, the preview's tempo and the shifter's latency like the stems do. The
// count-in plays COUNT_IN_BEATS clicks before the music, timed so the song's
// next beat lands where the click after them would.

const COUNT_IN_BEATS = 4;
const CLICK_AHEAD = 0.2;       // seconds of clicks scheduled ahead of the clock
const CLICK_EVERY_MS = 50;     // how often the scheduler tops them up
const KEY_CONFIDENT = 0.6;     // below this the key is shown with a "(?)"
const METRO_STORAGE_KEY = 'stem_remover.metronome';

const metronome = {
    on: false,
    countIn: false,
    db: 0,            // its strip's fader, as the stems' (0 dB: the old default level)
    timer: null,
    until: 0,         // context time beat clicks are scheduled up to
    clicks: [],       // beat clicks scheduled and not yet ended
    cache: null,      // { source, bars, tempo, note, beats }
};

// The click is a strip of the console: M turns it on and off (it starts
// muted, every time), the fader is its level, the inserts its options.
function initMetronome() {
    try {
        const saved = JSON.parse(localStorage.getItem(METRO_STORAGE_KEY) || '{}');
        metronome.countIn = saved.countIn === true;
        if (Number.isFinite(saved.db)) metronome.db = Math.min(GAIN_MAX_DB, Math.max(GAIN_MIN_DB, saved.db));
    } catch {
        // Storage blocked or unreadable: the defaults.
    }
    for (const db of FADER_MARKS) {
        const mark = createElement('span', null, String(Math.abs(db)));
        mark.style.setProperty('--at', String(faderPosition(db)));
        metroScale.append(mark);
    }
    metroBtn.addEventListener('click', () => setMetronome({ on: !metronome.on }));
    countBtn.addEventListener('click', () => setMetronome({ countIn: !metronome.countIn }));
    metroNote.addEventListener('click', () => openNoteMenu(metroNote, {
        title: t('notes.menu_click'), auto: false, chosen: clickNote, choose: setClickNote,
    }));
    initNoteMenu();
    metroLevel.addEventListener('input', () => setClickDb(faderDb(1 - Number(metroLevel.value) / FADER_STEPS)));
    metroLevel.addEventListener('dblclick', () => setClickDb(0));
    metroLevel.addEventListener('mousedown', (event) => {
        if (!(event.ctrlKey || event.metaKey)) return;
        event.preventDefault();  // Ctrl + click (Cmd on a Mac): straight to 0 dB, as every fader
        setClickDb(0);
    });
    metroLevel.addEventListener('keydown', (event) => {
        const steps = { ArrowUp: 0.5, ArrowRight: 0.5, ArrowDown: -0.5, ArrowLeft: -0.5, PageUp: 3, PageDown: -3 };
        if (!(event.key in steps)) return;
        event.preventDefault();
        setClickDb(metronome.db + steps[event.key]);
    });
}

function setClickDb(db) {
    metronome.db = Math.min(GAIN_MAX_DB, Math.max(GAIN_MIN_DB, Math.round(db * 10) / 10));
    if (player.nodes && player.nodes.click) player.nodes.click.gain.value = masterMuted ? 0 : clickGain();
    rememberMetronome();
    renderMetronome();
}

// On or off isn't kept: the click starts muted.
function rememberMetronome() {
    try {
        localStorage.setItem(METRO_STORAGE_KEY, JSON.stringify({ countIn: metronome.countIn, db: metronome.db }));
    } catch {
        // Not remembered: the next visit starts with the defaults.
    }
}

const CLICK_UNITY = 0.36;  // the click's gain at 0 dB (what the old slider gave by default)

function clickGain() {
    return metronome.db <= GAIN_MIN_DB ? 0 : CLICK_UNITY * 10 ** (metronome.db / 20);
}

function setMetronome(change) {
    Object.assign(metronome, change);
    rememberMetronome();
    if (!metronome.on) stopBeatClicks();
    renderMetronome();
}

// --- Note values ---------------------------------------------------------------------
//
// The click and the chord views' pulse each count a note value chosen per song
// (the click's strip and a button over the chords under the console, apart):
// an eighth, a quarter, a half or a whole note, plain, dotted (half as long
// again) or a triplet (three in the time of two). Each bar counts it from its
// first beat (sheet.js songBars): a half note clicks on 1 and 3, a dotted
// quarter on 1, the "and" of 2 and 4. The click starts on plain quarters
// (the beats), the chords on the song's own pulse (Auto, sheet.js chordPulse).

const NOTE_BEATS = { sixteenth: 0.25, eighth: 0.5, quarter: 1, half: 2, whole: 4 };
const NOTE_MODS = { '': 1, dotted: 1.5, triplet: 2 / 3 };
const NOTE_MENU = ['eighth', 'quarter', 'half', 'whole'];
const NOTE_AUTO = 'auto';
const CLICK_NOTE_KEY = 'stem_remover.click_note';
const PLAIN_QUARTER = Object.freeze({ note: 'quarter', mod: '' });

// "half", "quarter:dotted", or "auto" where `auto` allows it; else null.
function cleanNote(text, auto) {
    if (typeof text !== 'string') return null;
    if (auto && text === NOTE_AUTO) return { note: NOTE_AUTO, mod: '' };
    const [note, mod = '', ...rest] = text.split(':');
    return !rest.length && Object.hasOwn(NOTE_BEATS, note) && Object.hasOwn(NOTE_MODS, mod) ? { note, mod } : null;
}

function noteText(spec) {
    return spec.mod ? `${spec.note}:${spec.mod}` : spec.note;
}

// Beats per note: a dotted quarter is 1.5, an eighth triplet 1/3.
function noteBeats(spec) {
    return NOTE_BEATS[spec.note] * NOTE_MODS[spec.mod];
}

function noteName(spec) {
    if (spec.note === NOTE_AUTO) return t('notes.auto');
    const note = t('notes.' + spec.note);
    return spec.mod ? t('notes.with_' + spec.mod, { note }) : note;
}

// Per song, kept in this browser: {songKey: text}, the latest PART_NAMES_SONGS.
function readSongNotes(storeKey, auto) {
    const data = readStored(localStorage, storeKey);
    const notes = {};
    if (!data || typeof data !== 'object' || Array.isArray(data)) return notes;
    for (const [song, text] of Object.entries(data).slice(-PART_NAMES_SONGS)) {
        if (PART_SONG_KEY.test(song) && cleanNote(text, auto)) notes[song] = text;
    }
    return notes;
}

function songNote(storeKey, auto, fallback) {
    const text = player.key === null ? null : readSongNotes(storeKey, auto)[player.key];
    return (text && cleanNote(text, auto)) || fallback;
}

function keepSongNote(storeKey, auto, spec, fallback) {
    if (player.key === null) return;
    const notes = readSongNotes(storeKey, auto);
    delete notes[player.key];
    if (noteText(spec) !== noteText(fallback)) notes[player.key] = noteText(spec);
    try {
        localStorage.setItem(storeKey, JSON.stringify(notes));
    } catch {
        // Not kept: lasts until the page is left.
    }
}

function clickNote() {
    return songNote(CLICK_NOTE_KEY, false, PLAIN_QUARTER);
}

function setClickNote(spec) {
    keepSongNote(CLICK_NOTE_KEY, false, spec, PLAIN_QUARTER);
    stopBeatClicks();  // the scheduler's next round clicks the new note
    renderMetronome();
}

// A note drawn small (currentColor): its head, stem and flags, a dot, a 3.
function noteIcon(spec) {
    const svg = svgElement('svg', 'note-icon', { viewBox: '0 0 24 24', 'aria-hidden': 'true' });
    if (spec.note === NOTE_AUTO) {
        svg.append(svgElement('text', 'note-icon__auto', { x: 12, y: 17, 'text-anchor': 'middle' }));
        svg.lastChild.textContent = 'A';
        return svg;
    }
    const hollow = spec.note === 'half' || spec.note === 'whole';
    svg.append(svgElement('ellipse', hollow ? 'note-icon__hollow' : 'note-icon__head',
        { cx: 9, cy: 17.5, rx: 4.3, ry: 3.1, transform: 'rotate(-22 9 17.5)' }));
    if (spec.note !== 'whole') svg.append(svgElement('line', 'note-icon__stem', { x1: 12.8, y1: 16.5, x2: 12.8, y2: 3 }));
    const flags = { eighth: 1, sixteenth: 2 }[spec.note] || 0;
    for (let f = 0; f < flags; f++) {
        svg.append(svgElement('path', 'note-icon__flag', { d: `M12.8 ${3 + f * 4} c1 3 5 4 4.4 8.5` }));
    }
    if (spec.mod === 'dotted') svg.append(svgElement('circle', 'note-icon__head', { cx: 18.5, cy: 17.5, r: 1.6 }));
    if (spec.mod === 'triplet') {
        svg.append(svgElement('text', 'note-icon__three', { x: 4.5, y: 8.5, 'text-anchor': 'middle' }));
        svg.lastChild.textContent = '3';
    }
    return svg;
}

// The menu a note button opens: Auto (the chords' only), the notes, then
// dotted and triplet. A note picked closes it; dotted and triplet toggle and
// leave it open. `chosen()` reads the song's, `choose(spec)` keeps one.
let noteMenuFor = null;

function openNoteMenu(button, options) {
    noteMenuFor = { button, options };
    drawNoteMenu();
    noteMenu.hidden = false;
    const box = button.getBoundingClientRect();
    const menu = noteMenu.getBoundingClientRect();
    noteMenu.style.left = Math.max(4, Math.min(box.right - menu.width, window.innerWidth - menu.width - 4)) + 'px';
    noteMenu.style.top = Math.max(4, Math.min(box.bottom + 2, window.innerHeight - menu.height - 4)) + 'px';
    const current = noteMenu.querySelector('.menu__item[aria-checked="true"]') || noteMenu.querySelector('.menu__item');
    if (current) current.focus();
}

function drawNoteMenu() {
    const { options } = noteMenuFor;
    const spec = options.chosen();
    const auto = spec.note === NOTE_AUTO;
    const item = (icon, label, checked, pick, disabled = false) => {
        const entry = createElement('button', 'menu__item menu__item--note');
        entry.type = 'button';
        entry.setAttribute('role', 'menuitemradio');
        entry.setAttribute('aria-checked', String(checked));
        entry.disabled = disabled;
        entry.append(icon, createElement('span', null, label));
        entry.addEventListener('click', pick);
        return entry;
    };
    const notes = [
        ...(options.auto ? [{ note: NOTE_AUTO, mod: '' }] : []),
        ...NOTE_MENU.map(note => ({ note, mod: auto ? '' : spec.mod })),
    ];
    const pickNote = (next) => () => {
        options.choose(next);
        closeNoteMenu(true);
    };
    const pickMod = (mod) => () => {
        options.choose({ note: spec.note, mod: spec.mod === mod ? '' : mod });
        drawNoteMenu();
        const again = noteMenu.querySelector(`[data-mod="${mod}"]`);
        if (again) again.focus();
    };
    const mods = ['dotted', 'triplet'].map((mod) => {
        const entry = item(noteIcon({ note: auto ? 'quarter' : spec.note, mod }), t('notes.' + mod),
            !auto && spec.mod === mod, pickMod(mod), auto);
        entry.setAttribute('role', 'menuitemcheckbox');
        entry.dataset.mod = mod;
        return entry;
    });
    noteMenu.replaceChildren(
        createElement('div', 'menu__title', options.title),
        ...notes.map(n => item(noteIcon(n), noteName({ note: n.note, mod: '' }), n.note === spec.note, pickNote(n))),
        createElement('div', 'menu__line'),
        ...mods,
    );
    noteMenu.setAttribute('aria-label', options.title);
}

function closeNoteMenu(refocus = false) {
    if (noteMenu.hidden) return;
    const button = noteMenuFor && noteMenuFor.button;
    noteMenu.hidden = true;
    noteMenu.replaceChildren();
    noteMenuFor = null;
    if (refocus && button) button.focus();
}

function initNoteMenu() {
    noteMenu.addEventListener('keydown', (event) => {
        event.stopPropagation();  // not the page's shortcuts
        const buttons = [...noteMenu.querySelectorAll('.menu__item:not(:disabled)')];
        const at = buttons.indexOf(document.activeElement);
        if (event.key === 'Escape' || event.key === 'Tab') closeNoteMenu(true);
        else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && buttons.length) {
            const step = event.key === 'ArrowDown' ? 1 : -1;
            buttons[(at + step + buttons.length) % buttons.length].focus();
        } else return;
        event.preventDefault();
    });
    noteMenu.addEventListener('contextmenu', (event) => event.preventDefault());
    document.addEventListener('pointerdown', (event) => {
        if (!noteMenu.hidden && !noteMenu.contains(event.target)
            && !(noteMenuFor && noteMenuFor.button.contains(event.target))) closeNoteMenu();
    }, true);
    window.addEventListener('blur', () => closeNoteMenu());
    window.addEventListener('resize', () => closeNoteMenu());
}

// A note button: its icon, and the note in words for a title.
function renderNoteButton(button, spec, titleKey) {
    button.replaceChildren(noteIcon(spec));
    const label = t(titleKey, { note: noteName(spec) });
    button.title = label;
    button.setAttribute('aria-label', label);
}

// Only numbers make it in: the beats are sorted times in seconds.
function validAnalysis(data) {
    if (!data || typeof data !== 'object' || !Array.isArray(data.beats)) return null;
    const beats = data.beats.filter(b => Number.isFinite(b) && b >= 0).sort((a, b) => a - b);
    // Per beat, [kick, snare, bass] from 0 to 1 (tabs.js "Bar lines from the
    // audio"): kept only when every beat has one, in the order sent.
    const sorted = beats.length === data.beats.length && beats.every((b, i) => b === data.beats[i]);
    const accents = sorted && Array.isArray(data.accents) && data.accents.length === beats.length
        && data.accents.every(row => Array.isArray(row) && row.length === 3
            && row.every(v => Number.isFinite(v) && v >= 0 && v <= 1))
        ? data.accents.map(row => row.slice()) : null;
    const bpm = Number(data.bpm);
    if (beats.length < 2 || !(bpm > 0)) return null;
    const key = Number.isInteger(data.key) && data.key >= 0 && data.key < 12 ? data.key : null;
    const mode = data.mode === 'minor' ? 'minor' : 'major';
    // Chroma (tabs.js lines tabs up with it): rows of 12 numbers from 0 to 1,
    // one every chroma_hop seconds; all valid or none kept.
    const hop = Number(data.chroma_hop);
    const validRow = (row) => Array.isArray(row) && row.length === 12
        && row.every(v => Number.isFinite(v) && v >= 0 && v <= 1);
    const chroma = hop >= 0.05 && hop <= 2 && Array.isArray(data.chroma) && data.chroma.length > 1
        && data.chroma.every(validRow) ? data.chroma.map(row => row.slice()) : null;
    // The guitar and bass stems' own, on the same grid (tabs.js picks the
    // track most like its stem).
    const stems = data.stem_chroma && typeof data.stem_chroma === 'object' ? data.stem_chroma : {};
    const stemRows = (rows) => chroma && Array.isArray(rows) && rows.length === chroma.length
        && rows.every(validRow) ? rows.map(row => row.slice()) : null;
    const guitar = stemRows(stems.guitar);
    const bass = stemRows(stems.bass);
    return {
        bpm, beats, accents, key, mode, confidence: Number(data.key_confidence) || 0,
        chroma, chromaHop: chroma ? hop : null,
        stemChroma: guitar || bass ? { guitar, bass } : null,
        chords: validChords(data.chords),
        sections: validSections(data.sections),
    };
}

// The song's chords (analysis.chords): [{start, end, root, quality}] in
// order, not overlapping; any entry out of shape drops them all.
function validChords(data) {
    if (!Array.isArray(data) || data.length > MAX_CHORDS) return [];
    const chords = [];
    for (const entry of data) {
        if (!Array.isArray(entry) || entry.length !== 4) return [];
        const [start, end, root, quality] = entry;
        if (!(Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end > start)
            || !Number.isInteger(root) || root < 0 || root > 11 || !CHORD_QUALITIES.includes(quality)
            || (chords.length && start < chords[chords.length - 1].end)) return [];
        chords.push({ start, end, root, quality });
    }
    return chords;
}

// The song's parts (analysis.sections): [{start, end, label}] in order,
// not overlapping, label 0-25 (shown A-Z); anything out of shape drops them.
function validSections(data) {
    if (!Array.isArray(data) || data.length > MAX_SECTIONS) return [];
    const parts = [];
    for (const entry of data) {
        if (!Array.isArray(entry) || entry.length !== 3) return [];
        const [start, end, label] = entry;
        if (!(Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end > start)
            || !Number.isInteger(label) || label < 0 || label > 25
            || (parts.length && start < parts[parts.length - 1].end)) return [];
        parts.push({ start, end, label });
    }
    return parts;
}

// The click's times in song seconds (100%): the beats for plain quarters, else
// the note counted in each bar from its first beat (songBars).
function clickTimes(spec = clickNote()) {
    const beats = songBeats().beats;  // the analysis', or resampled as a lined-up tab says
    const step = noteBeats(spec);
    if (step === 1 || beats.length < 2) return beats;
    const times = [];
    for (const bar of songBars()) {
        for (const mark of noteMarks(bar, step)) {
            if (!times.length || mark.time > times[times.length - 1] + 1e-6) times.push(mark.time);
        }
    }
    return times;
}

// The clicks as heard (preview seconds): at the preview's tempo, on the song's note.
function heardBeats() {
    const analysis = player.analysis;
    if (!analysis || !player.settings) return [];
    const tempoHeard = player.settings.tempo;
    const cache = metronome.cache;
    const source = songBeats().beats;
    const bars = songBars();
    const note = noteText(clickNote());
    if (cache && cache.source === source && cache.bars === bars && cache.tempo === tempoHeard && cache.note === note) {
        return cache.beats;
    }
    const stretch = 100 / tempoHeard;
    const beats = clickTimes(cleanNote(note, false)).map(b => b * stretch);
    metronome.cache = { source, bars, tempo: tempoHeard, note, beats };
    return beats;
}

// The song's beats as heard, whatever the click counts (the count-in's).
function heardSongBeats() {
    if (!player.analysis || !player.settings) return [];
    const stretch = 100 / player.settings.tempo;
    return songBeats().beats.map(b => b * stretch);
}

// The first index of a sorted list whose value is >= value.
function lowerBound(list, value) {
    let lo = 0;
    let hi = list.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (list[mid] < value) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

// What the shifter delays every stem by: clicks wait as long.
function outputLatency() {
    const delays = player.nodes && player.nodes.delays;
    return delays && delays.length ? delays[0].delayTime.value : 0;
}

// One click at a context time, kept in `list` until it has played.
function clickAt(time, accent, list) {
    if (!player.nodes || !player.nodes.click) return;
    const context = player.context;
    const tone = context.createOscillator();
    const envelope = context.createGain();
    tone.frequency.value = accent ? 1760 : 1320;
    envelope.gain.setValueAtTime(0, time);
    envelope.gain.linearRampToValueAtTime(1, time + 0.001);
    envelope.gain.exponentialRampToValueAtTime(0.001, time + 0.05);
    tone.connect(envelope);
    envelope.connect(player.nodes.click);
    tone.start(time);
    tone.stop(time + 0.06);
    list.push(tone);
    tone.addEventListener('ended', () => {
        const at = list.indexOf(tone);
        if (at >= 0) list.splice(at, 1);
    });
}

function silence(tones) {
    for (const tone of tones.splice(0)) {
        try {
            tone.stop();
        } catch {
            // already stopped
        }
    }
}

// How a count-in fits before `offset`: the song's next beat, the beat length
// there, and how long the music must wait for all the clicks to fit before it.
function countInPlan(offset, loop) {
    const beats = heardSongBeats();
    if (beats.length < 2) return null;
    const next = lowerBound(beats, offset - 0.02);
    if (next >= beats.length || (loop && beats[next] >= loop.end)) return null;
    const around = beats.slice(Math.max(0, next - 2), next + 3);
    const gaps = around.slice(1).map((b, i) => b - around[i]).sort((a, b) => a - b);
    const period = gaps[gaps.length >> 1];
    // In context seconds: the song plays at player.rate (live tempo).
    const rate = player.rate || 1;
    const lead = Math.max(0, beats[next] - offset) / rate;  // music before that beat
    return { period: period / rate, lead, wait: Math.max(0, COUNT_IN_BEATS * period / rate - lead) };
}

function startCountIn(start, plan) {
    const beat = start + plan.lead;
    const latency = outputLatency();
    const times = [];
    const tones = [];
    for (let k = COUNT_IN_BEATS; k >= 1; k--) {
        const time = beat - k * plan.period;
        times.push(time);
        clickAt(time + latency, k === COUNT_IN_BEATS, tones);
    }
    player.countIn = { times, tones, start: beat };
}

// 4, 3, 2, 1 while counting in (as heard); null otherwise.
function countInNumber() {
    const count = player.countIn;
    if (!count || !player.playing || !player.context) return null;
    const now = player.context.currentTime - outputLatency();
    if (now >= count.start) return null;
    const passed = count.times.filter(time => time <= now).length;
    return COUNT_IN_BEATS - Math.max(passed, 1) + 1;
}

function startClicks() {
    clearInterval(metronome.timer);
    metronome.until = 0;
    scheduleClicks();
    metronome.timer = setInterval(scheduleClicks, CLICK_EVERY_MS);
}

// Stop every click: the beats' and a count-in's (playback stopped).
function stopClicks() {
    clearInterval(metronome.timer);
    metronome.timer = null;
    stopBeatClicks();
    if (player.countIn) silence(player.countIn.tones);
    player.countIn = null;
}

// Stop the beat clicks scheduled; the scheduler goes on if it runs.
function stopBeatClicks() {
    metronome.until = 0;
    silence(metronome.clicks);
}

// Schedule the clicks due in the next CLICK_AHEAD seconds, walking song time
// from the context clock (a loop's end jumps back to its start).
function scheduleClicks() {
    // The trainer rides this timer: unlike animation frames, it keeps
    // running while the tab is out of sight.
    if (player.playing && player.context) checkTrainer(currentPosition());
    if (!player.playing || !metronome.on || !player.context) return;
    const beats = heardBeats();
    if (!beats.length) return;
    const now = player.context.currentTime;
    const until = now + CLICK_AHEAD;
    const latency = outputLatency();
    const rate = player.rate || 1;
    let from = Math.max(metronome.until, now, player.startedAt + player.playFrom / rate);
    while (from < until) {
        const position = positionAt(from);
        if (position >= player.duration) break;
        const loop = player.playedLoop;
        // `span` in context seconds; the song moves `rate` times as fast.
        const span = loop ? Math.min(until - from, Math.max((loop.end - position) / rate, 1e-4))
            : until - from;
        for (let i = lowerBound(beats, position); i < beats.length && beats[i] < position + span * rate; i++) {
            clickAt(from + (beats[i] - position) / rate + latency, false, metronome.clicks);
        }
        from += span;
    }
    metronome.until = Math.max(metronome.until, until);
}

// The key heard: the one found, moved by the transposition playing.
function heardKey() {
    const analysis = player.analysis;
    if (!analysis || analysis.key === null) return '';
    const shift = player.shifter ? semitones : (player.settings ? player.settings.semitones : 0);
    const note = noteNames()[((analysis.key + shift) % 12 + 12) % 12];
    const name = t(analysis.mode === 'minor' ? 'key.minor' : 'key.major', { note });
    return analysis.confidence >= KEY_CONFIDENT ? name : t('key.unsure', { key: name });
}

function renderMetronome() {
    renderTempoValue();  // the console's BPM counts from the analysis just read
    const found = player.analysis !== null && player.buffers !== null;
    metroBtn.setAttribute('aria-pressed', String(!metronome.on));  // M: muted
    countBtn.setAttribute('aria-pressed', String(metronome.countIn));
    metroBtn.disabled = !found;
    countBtn.disabled = !found;
    metroNote.disabled = !found;
    renderNoteButton(metroNote, clickNote(), 'notes.click_title');
    metroLevel.disabled = !found || !metronome.on;
    metroLevel.value = String(Math.round((1 - faderPosition(metronome.db)) * FADER_STEPS));
    metroLevel.setAttribute('aria-valuetext', formatDb(metronome.db) + ' dB');
    metroGain.textContent = formatDb(metronome.db);
    metroLevel.closest('.strip').classList.toggle('is-excluded', !metronome.on);
    if (!found) {
        metroInfo.textContent = player.buffers !== null ? t('metro.none') : '';
        metroBpm.textContent = '—';
        return;
    }
    const bpm = Math.round(player.analysis.bpm * songBeats().factor * heardTempo() / 100 / noteBeats(clickNote()));
    metroInfo.textContent = t('metro.info', { bpm, key: heardKey() });
    metroBpm.textContent = String(bpm);
}
