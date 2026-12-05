// The tablet page (templates/atril.html; docs/atril.md "The tablet page").
//
// The computer plays; this page sends it commands over the /atril namespace
// (atril/relay.py checks each one, app/atril.js runs it) and draws what the
// computer's page sends back: its state (song, transport, mixer, key, tempo,
// click, playlist), its library and the song's pack (waveform, parts, bars,
// chords, lyrics: app/atril.js atrilSongPack), all in the computer's positions.
// The position is worked out here from the computer's transport and the shared
// clock (atril-clock.js).
//
// Everything shown is set with textContent; what arrives is checked before use.

'use strict';

// The address names the instrument: /atril/<name>. Its stem is "your track".
const ATRIL_INSTRUMENTS = { guitarra: 'guitar', bajo: 'bass', bateria: 'drums', voces: 'vocals' };
// The instrument's view: drums, the karaoke, or the tab (guitar and bass: the chords
// when the song has no tab, or it can't be read).
const ATRIL_VIEWS = { guitar: 'tab', bass: 'tab', drums: 'drums', vocals: 'karaoke' };
// The stems' colours, as app.js STEMS (tests/test_atril_page.py checks they agree).
const ATRIL_STEM_COLORS = {
    guitar: '#d9483b', bass: '#e0a92e', drums: '#4b94de', vocals: '#9a6be0', piano: '#f4995e', other: '#4fbdb0',
    guitar_l: '#e8735f', guitar_c: '#d9483b', guitar_r: '#b5342a',
};
const ATRIL_STEM_IDS = Object.keys(ATRIL_STEM_COLORS);
// Ranges the server checks too (tests/frontend/contract_cases.js has them).
const ATRIL_SEMITONES = [-5, 5];
const ATRIL_TEMPO = [25, 200];
const ATRIL_GAIN = [-60, 12];
const ATRIL_SKIP_SECONDS = 10;
const ATRIL_COMMAND_TIMEOUT_MS = 3000;
const ATRIL_FADER_EVERY_MS = 80;    // a fader dragged sends at most this often
const ATRIL_TOAST_MS = 3500;
const ATRIL_CONFIRM_MS = 3000;      // a second tap within this confirms (VACIAR)
const ATRIL_MINE_KEY = 'stem_remover.atril.mine_muted';  // per instrument: is your track muted?
const ATRIL_CACHE_KEY = /^[fy][0-9a-f]{64}$/;
// The fader's travel: position (0..1000) -> dB, by these marks (more room around 0 dB).
const ATRIL_FADER_MARKS = [[0, -60], [250, -30], [500, -12], [750, 0], [1000, 12]];
const ATRIL_SECTION_COLOURS = 8;    // styles.css .section--0 ... --7, as waveform.js
const ATRIL_PAGE_BARS = 8;          // BATERÍA: bars on a page of the waveform
const ATRIL_PAGE_SECONDS = 16;      // ...or seconds, for a song without bars
const ATRIL_MAX_BEATS = 12;         // dots drawn for a bar
const ATRIL_CLICK_STEP_DB = 2;      // the click's level, a tap of − or +
const ATRIL_MASTER_STEP_DB = 1;     // the master's volume, a tap of − or +
// The click's note values at hand (metronome.js noteText), from slow to fast.
const ATRIL_CLICK_NOTES = [
    { text: 'quarter', note: 'quarter', mod: '', icon: '♩', key: 'atril.note_quarter' },
    { text: 'eighth', note: 'eighth', mod: '', icon: '♫', key: 'atril.note_eighth' },
    { text: 'eighth:triplet', note: 'eighth', mod: 'triplet', icon: '³', key: 'atril.note_triplet' },
    { text: 'sixteenth', note: 'sixteenth', mod: '', icon: '♬', key: 'atril.note_sixteenth' },
];
const KARAOKE_GAP_S = 3;            // as karaoke.js: a pause this long shows the countdown
const KARAOKE_LEAD_S = 0.15;        // a line takes the stage this much before it is sung
// The waveform's colours: the theme's (styles.css --wave-*), as waveform.js reads them.
const ATRIL_WAVE_VARIABLES = {
    top: ['--wave-top', '#1b1b20'], bottom: ['--wave-bottom', '#121215'], centre: ['--wave-centre', '#333'],
    peaksEdge: ['--wave-peaks-edge', '#4a3a44'], peaksMid: ['--wave-peaks-mid', '#6a4650'],
    playedEdge: ['--wave-played-edge', '#c0504a'], playedMid: ['--wave-played-mid', '#ff8a5c'],
    loop: ['--wave-loop', 'rgba(79, 143, 224, 0.16)'], loopEdge: ['--wave-loop-edge', '#6fa8f0'],
    cursor: ['--wave-cursor', '#ffffff'], mark: ['--wave-chord-mark', 'rgba(255, 255, 255, 0.22)'],
    label: ['--wave-label', '#ffffff'],
};

const atril = {
    instrument: null,  // 'guitarra'...; null on the picker
    stem: null,        // its stem
    view: null,        // 'drums' | 'karaoke' | 'tab' (the instrument's)
    socket: null,
    clock: null,
    connected: false,
    broken: false,     // the page did not load whole (no socket.io): only a reload helps
    host: false,
    state: null,
    library: [],
    byKey: new Map(),
    song: null,        // the song's pack, checked
    enforced: false,   // "your track" set as this instrument wants, since the engine came
    frame: null,
    dragging: null,    // the position a finger holds on the waveform, or null
    faders: {},        // stem -> its controls
    clickFader: null,  // the click's strip in MEZCLA
    wanted: { semitones: null, tempo: null, clickDb: null, master: null },  // tapped and not yet in the state
    wakeLock: null,
    toastTimer: null,
    clearArmed: 0,
    colours: null,     // the waveform's, read once per theme
    drawn: {},         // what each view last drew, so a frame redraws only changes
    karaoke: { rows: [], at: -2, gap: false, words: [], lines: null },
};

const $a = (id) => document.getElementById(id);

// --- Small helpers -----------------------------------------------------------------------

function atrilNumber(value, fallback = 0) {
    return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function atrilClamp(value, [low, high]) {
    return Math.min(high, Math.max(low, value));
}

function atrilElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
}

function atrilTime(seconds) {
    const whole = Math.max(0, Math.floor(atrilNumber(seconds)));
    return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

function atrilStemColor(element, stem) {
    if (Object.hasOwn(ATRIL_STEM_COLORS, stem)) element.style.setProperty('--stem-color', ATRIL_STEM_COLORS[stem]);
}

// The first index whose value is over `value` (a sorted list).
function atrilAfter(list, value, of = (x) => x) {
    let lo = 0;
    let hi = list.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (of(list[mid]) <= value) lo = mid + 1;
        else hi = mid;
    }
    return lo;
}

function faderDbAt(position) {
    const marks = ATRIL_FADER_MARKS;
    for (let i = 1; i < marks.length; i++) {
        const [p0, d0] = marks[i - 1];
        const [p1, d1] = marks[i];
        if (position <= p1) return Math.round((d0 + (d1 - d0) * (position - p0) / (p1 - p0)) * 2) / 2;
    }
    return marks[marks.length - 1][1];
}

function faderPositionOf(db) {
    const marks = ATRIL_FADER_MARKS;
    const clamped = atrilClamp(db, ATRIL_GAIN);
    for (let i = 1; i < marks.length; i++) {
        const [p0, d0] = marks[i - 1];
        const [p1, d1] = marks[i];
        if (clamped <= d1) return Math.round(p0 + (p1 - p0) * (clamped - d0) / (d1 - d0));
    }
    return 1000;
}

function atrilDb(db) {
    if (db <= ATRIL_GAIN[0]) return '−∞';
    const rounded = Math.round(db * 10) / 10;
    return (rounded > 0 ? '+' : rounded < 0 ? '−' : '') + Math.abs(rounded).toFixed(1);
}

function toast(text) {
    const box = $a('atrilToast');
    box.textContent = text;
    box.hidden = false;
    clearTimeout(atril.toastTimer);
    atril.toastTimer = setTimeout(() => { box.hidden = true; }, ATRIL_TOAST_MS);
}

// --- What the computer sent, checked ------------------------------------------------------

function cleanLibrary(list) {
    if (!Array.isArray(list)) return [];
    return list.filter(s => s && typeof s.key === 'string' && ATRIL_CACHE_KEY.test(s.key)).map(s => ({
        key: s.key,
        title: typeof s.title === 'string' ? s.title : '',
        artist: typeof s.artist === 'string' ? s.artist : null,
        track: typeof s.track === 'string' ? s.track : null,
    }));
}

function cleanSpans(list, extra) {
    if (!Array.isArray(list)) return [];
    const spans = [];
    for (const item of list) {
        if (!item || !Number.isFinite(item.start) || !Number.isFinite(item.end) || !(item.end > item.start)) continue;
        spans.push({ start: item.start, end: item.end, ...extra(item) });
    }
    return spans.sort((a, b) => a.start - b.start);
}

function cleanSong(data) {
    if (!data || typeof data !== 'object' || data.v !== 1 || typeof data.key !== 'string') return null;
    const text = (value) => (typeof value === 'string' ? value : '');
    const song = {
        key: data.key,
        loaded: data.loaded === true,
        duration: atrilNumber(data.duration),
        peaks: Array.isArray(data.peaks) ? data.peaks.map(p => atrilClamp(atrilNumber(p), [0, 255]) / 255) : [],
        sections: cleanSpans(data.sections, s => ({
            label: Number.isInteger(s.label) && s.label >= 0 ? s.label : 0, name: text(s.name),
        })),
        bars: cleanSpans(data.bars, b => ({
            beats: Array.isArray(b.beats) ? b.beats.filter(Number.isFinite).slice(0, 64) : [],
        })),
        chords: cleanSpans(data.chords, c => ({ name: text(c.name) })),
        lyrics: cleanSpans(data.lyrics, l => ({
            words: Array.isArray(l.words) ? l.words.filter(w => w && typeof w.text === 'string').map(w => ({
                text: w.text,
                t: Number.isFinite(w.t) ? w.t : null,
                end: Number.isFinite(w.end) ? w.end : null,
                chord: text(w.chord),
                held: w.held === true,
            })) : [],
        })),
        tab: cleanTab(data.tab),
    };
    return song;
}

function songName(key) {
    const song = atril.byKey.get(key);
    if (!song) return { name: '', artist: '' };
    return { name: song.track || song.title, artist: song.track ? song.artist || '' : '' };
}

function stateOf(path, fallback) {
    let value = atril.state;
    for (const part of path) value = value && typeof value === 'object' ? value[part] : undefined;
    return value === undefined || value === null ? fallback : value;
}

// The pack of the song playing, or null (another song's, still on its way, is not used).
function songNow() {
    const key = stateOf(['song', 'key'], null);
    return atril.song && atril.song.loaded && atril.song.key === key ? atril.song : null;
}

// --- Commands ---------------------------------------------------------------------------

function send(name, args = {}) {
    if (!atril.socket || !atril.connected) {
        toast(t('atril.offline'));
        return;
    }
    atril.socket.timeout(ATRIL_COMMAND_TIMEOUT_MS).emit('command', { name, args }, (error, answer) => {
        if (error) toast(t('atril.no_answer'));
        else if (!answer || !answer.ok) toast(serverText(answer || {}, 'atril.no_answer'));
    });
}

// --- "Your track": the practice modes' mute on the computer, never kept ---------------------

function mineWanted() {
    try {
        const kept = JSON.parse(localStorage.getItem(ATRIL_MINE_KEY) || '{}');
        return kept[atril.instrument] !== false;  // muted unless turned on here
    } catch {
        return true;
    }
}

function keepMine(muted) {
    try {
        const kept = JSON.parse(localStorage.getItem(ATRIL_MINE_KEY) || '{}');
        kept[atril.instrument] = muted;
        localStorage.setItem(ATRIL_MINE_KEY, JSON.stringify(kept));
    } catch {
        // Not kept: muted again next time.
    }
}

function mineMuted() {
    const practice = stateOf(['mixer', 'practice'], []);
    return Array.isArray(practice) && practice.includes(atril.stem);
}

function setMine(muted) {
    keepMine(muted);
    send('practice', { stems: muted ? [atril.stem] : [] });
}

// Once per engine: the computer's practice mode becomes this instrument's.
function enforceMine() {
    if (atril.enforced || !atril.stem || !atril.state) return;
    atril.enforced = true;
    const muted = mineWanted();
    const practice = stateOf(['mixer', 'practice'], []);
    const want = muted ? [atril.stem] : [];
    if (JSON.stringify(practice) !== JSON.stringify(want)) send('practice', { stems: want });
}

// --- Where the song is --------------------------------------------------------------------

function position() {
    if (atril.dragging !== null) return atril.dragging;
    const now = atril.clock ? atril.clock.now() : null;
    const transport = stateOf(['transport'], null);
    if (!transport) return 0;
    return atrilPositionAt(transport, now === null ? AtrilClock.local() : now);
}

function duration() {
    return atrilNumber(stateOf(['transport', 'duration'], 0));
}

// {index, beat, bar} of the bar playing (as preview.js barBeatAt), or null.
function barAt(song, at) {
    if (!song || !song.bars.length) return null;
    const index = atrilAfter(song.bars, at, b => b.start) - 1;
    const bar = song.bars[index];
    if (!bar || at >= bar.end) return null;
    const beat = Math.max(0, atrilAfter(bar.beats, at + 1e-9) - 1);
    return { index, beat, bar };
}

function spanAt(list, at) {
    const index = atrilAfter(list, at, s => s.start) - 1;
    return index >= 0 && at < list[index].end ? index : -1;
}

// --- The waveform (as waveform.js draws the toolbar's) ---------------------------------------

function waveColours() {
    const theme = document.body.dataset.appTheme || 'studio';
    if (atril.colours && atril.colours.theme === theme) return atril.colours;
    const style = getComputedStyle(document.body);
    const colours = { theme };
    for (const [name, [variable, fallback]] of Object.entries(ATRIL_WAVE_VARIABLES)) {
        colours[name] = style.getPropertyValue(variable).trim() || fallback;
    }
    atril.colours = colours;
    return colours;
}

function mirrored(g, top, height, edge, middle) {
    const fill = g.createLinearGradient(0, top, 0, top + height);
    fill.addColorStop(0, edge);
    fill.addColorStop(0.5, middle);
    fill.addColorStop(1, edge);
    return fill;
}

// Draws the song from `from` to `to` (seconds) on `canvas`, the cursor at `at`;
// `bars` adds a line and number at each bar's start.
function drawWave(canvas, song, from, to, at, bars = false) {
    const ratio = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
    const g = canvas.getContext('2d');
    if (!g) return;
    const c = waveColours();
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    const background = g.createLinearGradient(0, 0, 0, height);
    background.addColorStop(0, c.top);
    background.addColorStop(1, c.bottom);
    g.fillStyle = background;
    g.fillRect(0, 0, width, height);
    const middle = height / 2;
    g.fillStyle = c.centre;
    g.fillRect(0, Math.floor(middle), width, 1);
    const total = song ? song.duration : 0;
    if (!song || !song.peaks.length || !(total > 0) || !(to > from)) return;
    const x = (seconds) => (seconds - from) / (to - from) * width;
    const transport = stateOf(['transport'], {});
    const loop = transport.marked;
    if (loop && Number.isFinite(loop.start) && Number.isFinite(loop.end)) {
        g.fillStyle = c.loop;
        g.fillRect(x(loop.start), 0, x(loop.end) - x(loop.start), height);
        if (transport.looping) {
            g.fillStyle = c.loopEdge;
            g.fillRect(x(loop.start), 0, 2, height);
            g.fillRect(x(loop.end) - 2, 0, 2, height);
        }
    }
    const cursor = x(at);
    const span = height - 6;
    const columns = Math.max(1, Math.floor(width / 3));
    const unplayed = mirrored(g, 3, span, c.peaksEdge, c.peaksMid);
    const played = mirrored(g, 3, span, c.playedEdge, c.playedMid);
    for (let b = 0; b < columns; b++) {
        const start = from + (to - from) * b / columns;
        const end = from + (to - from) * (b + 1) / columns;
        const first = Math.floor(start / total * song.peaks.length);
        const last = Math.min(song.peaks.length, Math.max(first + 1, Math.floor(end / total * song.peaks.length)));
        let peak = 0;
        for (let i = Math.max(0, first); i < last; i++) peak = Math.max(peak, song.peaks[i]);
        const h = Math.max(1, peak * span);
        const left = b * 3;
        g.fillStyle = left < cursor ? played : unplayed;
        g.fillRect(left, middle - h / 2, 2, h);
    }
    if (bars) {
        g.fillStyle = c.mark;
        g.font = '600 15px ' + (getComputedStyle(document.body).getPropertyValue('--mono') || 'monospace');
        for (let i = atrilAfter(song.bars, from, b => b.start) - 1; i < song.bars.length; i++) {
            if (i < 0) continue;
            const bar = song.bars[i];
            if (bar.start > to) break;
            const left = x(bar.start);
            if (left < 0) continue;
            g.fillRect(left, 0, 1, height);
            g.fillStyle = c.label;
            g.fillText(String(i + 1), left + 5, 17);
            g.fillStyle = c.mark;
        }
    }
    if (cursor >= 0 && cursor <= width) {
        g.fillStyle = c.cursor;
        g.fillRect(Math.min(cursor, width - 2), 0, 2, height);
    }
}

// The parts under a waveform, as buttons in their colours; a tap goes to the part.
function drawSections(container, song, from, to) {
    const sections = song ? song.sections : [];
    const signature = JSON.stringify([song && song.key, from, to, sections.length, lang]);
    if (container.dataset.signature === signature) return;
    container.dataset.signature = signature;
    container.hidden = !sections.length;
    container.replaceChildren(...sections.filter(s => s.end > from && s.start < to).map((part) => {
        const button = atrilElement('button', `section section--${part.label % ATRIL_SECTION_COLOURS}`, part.name);
        button.type = 'button';
        const left = (Math.max(part.start, from) - from) / (to - from);
        const right = (Math.min(part.end, to) - from) / (to - from);
        button.style.left = `${left * 100}%`;
        button.style.width = `${(right - left) * 100}%`;
        button.setAttribute('aria-label', t('atril.go_part', { name: part.name }));
        button.addEventListener('click', () => send('seek', { seconds: part.start }));
        return button;
    }));
}

// --- The views ------------------------------------------------------------------------------

// The view shown now: the instrument's, the chords for a tab that isn't there.
function viewNow() {
    if (atril.view !== 'tab') return atril.view;
    const song = songNow();
    return song && song.tab && !atrilTabView.failed ? 'tab' : 'chords';
}

function showView() {
    const hasSong = stateOf(['song'], null) !== null;
    const view = viewNow();
    $a('atrilEmpty').hidden = hasSong;
    $a('atrilDrums').hidden = !hasSong || view !== 'drums';
    $a('atrilKaraoke').hidden = !hasSong || view !== 'karaoke';
    $a('atrilTab').hidden = !hasSong || view !== 'tab';
    $a('atrilChords').hidden = !hasSong || view !== 'chords';
}

// BATERÍA: the part playing, the next and how many bars to it, the bar's beats, and the
// bars around on a page that turns when the song reaches its end (it never scrolls).
function renderDrums(at) {
    const song = songNow();
    if (!song) return;
    const now = barAt(song, at);
    const part = spanAt(song.sections, at);
    const partEl = $a('drumsPart');
    const label = part >= 0 ? song.sections[part] : null;
    const partKey = label ? `${label.name}|${label.label}` : '';
    if (atril.drawn.part !== partKey) {
        atril.drawn.part = partKey;
        partEl.className = 'section atril-drums__part' + (label ? ` section--${label.label % ATRIL_SECTION_COLOURS}` : '');
        partEl.textContent = label ? label.name : '';
    }
    const next = song.sections.find(s => s.start > at + 0.05) || null;
    let nextText = '';
    if (next) {
        const bars = now ? Math.max(1, atrilAfter(song.bars, next.start - 0.05, b => b.start) - 1 - now.index) : null;
        nextText = bars === null ? t('atril.next_part', { name: next.name })
            : t('atril.next_part_in', { name: next.name, bars });
    }
    if ($a('drumsNext').textContent !== nextText) $a('drumsNext').textContent = nextText;
    const beats = now ? Math.min(ATRIL_MAX_BEATS, Math.max(1, now.bar.beats.length)) : 0;
    const beatsKey = `${beats}|${now ? now.beat : -1}`;
    if (atril.drawn.beats !== beatsKey) {
        atril.drawn.beats = beatsKey;
        const dots = [];
        for (let i = 0; i < beats; i++) {
            const dot = atrilElement('span', 'atril-beat' + (i === 0 ? ' is-first' : '') + (now && i === now.beat ? ' is-on' : ''));
            dots.push(dot);
        }
        $a('drumsBeats').replaceChildren(...dots);
    }
    // The page: ATRIL_PAGE_BARS bars (or seconds) holding the position.
    let from;
    let to;
    if (song.bars.length) {
        const index = now ? now.index : Math.max(0, atrilAfter(song.bars, at, b => b.start) - 1);
        const first = Math.floor(index / ATRIL_PAGE_BARS) * ATRIL_PAGE_BARS;
        const last = Math.min(song.bars.length - 1, first + ATRIL_PAGE_BARS - 1);
        from = song.bars[first].start;
        to = song.bars[last].end;
        if (at < song.bars[0].start) {
            from = 0;
            to = song.bars[last].end;
        }
    } else {
        from = Math.floor(at / ATRIL_PAGE_SECONDS) * ATRIL_PAGE_SECONDS;
        to = Math.min(song.duration, from + ATRIL_PAGE_SECONDS);
    }
    drawWave($a('drumsWave'), song, from, to, at, true);
    drawSections($a('drumsSections'), song, from, to);
}

// GUITARRA / BAJO (until the tab): the part, the chord now and the next.
function renderChords(at) {
    const song = songNow();
    if (!song) return;
    const part = spanAt(song.sections, at);
    const label = part >= 0 ? song.sections[part] : null;
    const partEl = $a('chordsPart');
    partEl.className = 'section atril-chords__part' + (label ? ` section--${label.label % ATRIL_SECTION_COLOURS}` : '');
    if (partEl.textContent !== (label ? label.name : '')) partEl.textContent = label ? label.name : '';
    const [now, next] = chordsAround(song, at);
    if ($a('chordsNow').textContent !== now) $a('chordsNow').textContent = now;
    if ($a('chordsNext').textContent !== next) $a('chordsNext').textContent = next;
}

// The chord sounding ('—' between chords) and the next different one.
function chordsAround(song, at) {
    const chords = song.chords;
    const index = atrilAfter(chords, at, c => c.start) - 1;
    const now = index >= 0 && at < chords[index].end ? chords[index].name : '—';
    let next = index + 1;
    while (next < chords.length && index >= 0 && chords[next].name === chords[index].name) next++;
    return [now, next < chords.length ? chords[next].name : ''];
}

// VOCES: the app's karaoke (karaoke.js markKaraoke), over the pack's lines.
function buildKaraoke(song) {
    const k = atril.karaoke;
    k.lines = song.lyrics;
    k.rows = song.lyrics.map((line) => {
        const element = atrilElement('p', 'karaoke__line');
        const words = line.words.map((w, i) => {
            const word = atrilElement('span', 'karaoke__word');
            if (w.chord) word.append(atrilElement('span', 'karaoke__wchord' + (w.held ? ' is-held' : ''), w.chord));
            const text = atrilElement('span', 'karaoke__text', w.text);
            word.append(text);
            const nextWord = line.words[i + 1];
            const until = nextWord && nextWord.t !== null ? nextWord.t : line.end;
            const end = w.end !== null && w.end < until ? w.end : until;
            return { element: word, text, t: w.t === null ? line.start : w.t, end };
        });
        const parts = [];
        words.forEach((w, i) => {
            if (i) parts.push(document.createTextNode(' '));
            parts.push(w.element);
        });
        element.replaceChildren(...parts);
        return { element, words };
    });
    $a('karaokeList').replaceChildren(...k.rows.map(row => row.element));
    k.at = -2;
}

function renderKaraoke(at) {
    const song = songNow();
    if (!song) return;
    const k = atril.karaoke;
    const view = $a('atrilKaraoke');
    view.dataset.style = document.body.dataset.appTheme || 'studio';
    if (k.lines !== song.lyrics) buildKaraoke(song);
    const lines = song.lyrics;
    $a('karaokeEmpty').hidden = lines.length > 0;
    if (!lines.length) $a('karaokeEmpty').textContent = t('lyrics.none');
    let index = -1;
    for (let i = 0; i < lines.length; i++) if (lines[i].start - KARAOKE_LEAD_S <= at) index = i;
    const line = lines[index] || null;
    const next = lines[index + 1] || null;
    const gap = Boolean(next) && (!line || at > line.end + 0.3) && next.start - at > KARAOKE_GAP_S;
    if (index !== k.at || gap !== k.gap) {
        k.at = index;
        k.gap = gap;
        const shown = gap || index < 0 ? index + 1 : index;
        k.rows.forEach((row, i) => {
            row.element.classList.toggle('is-now', i === shown && !gap && index >= 0);
            row.element.classList.toggle('is-next', i === shown && (gap || index < 0));
            row.element.classList.toggle('is-near', Math.abs(i - shown) === 1);
            row.element.classList.toggle('is-past', i < shown);
        });
        k.words = !gap && index >= 0 && k.rows[index] ? k.rows[index].words : [];
        const row = k.rows[Math.max(0, shown)];
        if (row) {
            const stage = $a('karaokeStage');
            const target = stage.clientHeight * 0.44 - (row.element.offsetTop + row.element.offsetHeight / 2);
            $a('karaokeList').style.transform = `translateY(${Math.round(target)}px)`;
        }
        $a('karaokeGap').hidden = !gap;
    }
    if (gap) {
        const left = Math.max(0, Math.ceil(next.start - at));
        $a('karaokeGapText').textContent = t(line ? 'karaoke.voice_back' : 'karaoke.voice_in', { s: left });
    }
    for (const w of k.words) {
        const fill = Math.min(1, Math.max(0, (at - w.t) / Math.max(0.05, w.end - w.t)));
        const value = `${Math.round(fill * 1000) / 10}%`;
        if (w.text.style.getPropertyValue('--fill') !== value) w.text.style.setProperty('--fill', value);
        w.element.classList.toggle('is-sung', fill >= 1);
    }
    const part = spanAt(song.sections, at);
    const partEl = $a('karaokePart');
    partEl.hidden = part < 0;
    if (part >= 0 && partEl.textContent !== song.sections[part].name) partEl.textContent = song.sections[part].name;
    const [now, after] = chordsAround(song, at);
    if ($a('karaokeChordNow').textContent !== now) $a('karaokeChordNow').textContent = now;
    if ($a('karaokeChordNext').textContent !== after) $a('karaokeChordNext').textContent = after;
}

// --- Drawing ----------------------------------------------------------------------------

function renderLink() {
    const link = $a('atrilLink');
    const ok = atril.connected && atril.host;
    link.classList.toggle('is-off', !ok);
    link.title = ok ? t('atril.linked') : t(atril.connected ? 'atril.no_host' : 'atril.offline');
    $a('atrilOverlay').hidden = ok || !atril.instrument;
    // No link to the server at all: a reload is the way out (a page left half loaded,
    // or the computer on another address, where only a new scan helps: the hint says so).
    const lost = !atril.connected;
    $a('atrilOverlayText').textContent = atril.broken ? t('atril.broken')
        : atril.connected ? t('atril.no_host') : t('atril.offline');
    $a('atrilOverlayHint').hidden = !lost;
    $a('atrilRetry').hidden = !lost;
}

function renderTop() {
    const song = stateOf(['song'], null);
    const key = song && typeof song.key === 'string' ? song.key : null;
    const named = key ? songName(key) : { name: '', artist: '' };
    $a('atrilTitle').textContent = key ? named.name || (typeof song.title === 'string' ? song.title : '') : '';
    $a('atrilArtist').textContent = named.artist;
    $a('atrilTotal').textContent = key ? atrilTime(duration()) : '';
    const semitones = atrilNumber(stateOf(['semitones'], 0));
    const tempo = atrilNumber(stateOf(['tempo'], 100), 100);
    const bpm = atrilNumber(stateOf(['bpm'], 0));
    const facts = [];
    if (key && bpm > 0) facts.push(`♩ ${Math.round(bpm * tempo / 100)}`);
    if (semitones !== 0) facts.push(t('atril.semitones', { value: semitones }));
    if (tempo !== 100) facts.push(`${tempo}%`);
    $a('atrilFacts').textContent = facts.join(' · ');
}

function renderTransport() {
    const transport = stateOf(['transport'], {});
    const click = stateOf(['click'], {});
    const playing = transport.playing === true;
    $a('atrilPlay').setAttribute('aria-pressed', String(playing));
    $a('atrilPlay').setAttribute('aria-label', t(playing ? 'atril.pause' : 'atril.play'));
    $a('atrilCountIn').setAttribute('aria-pressed', String(click.count_in === true));
    $a('atrilClick').setAttribute('aria-pressed', String(click.on === true));
    $a('atrilLoop').setAttribute('aria-pressed', String(transport.looping === true));
    const mine = $a('atrilMine');
    const muted = mineMuted();
    mine.setAttribute('aria-pressed', String(muted));
    mine.textContent = t(muted ? 'atril.mine_muted' : 'atril.mine_on', { stem: stemName(atril.stem) });
    const hasSong = stateOf(['song'], null) !== null;
    for (const id of ['atrilPlay', 'atrilPrev', 'atrilBack', 'atrilFwd', 'atrilNext', 'atrilLoop']) {
        $a(id).disabled = !hasSong;
    }
}

function renderPosition() {
    const at = position();
    const song = songNow();
    const time = atrilTime(at);
    if ($a('atrilTime').textContent !== time) $a('atrilTime').textContent = time;
    const now = barAt(song, at);
    const bar = now ? `${now.index + 1}.${now.beat + 1}` : '–';
    if ($a('atrilBar').textContent !== bar) {
        $a('atrilBar').textContent = bar;
        $a('atrilBar').dataset.ghost = bar.replace(/\d/g, '8');
    }
    const total = duration();
    const wave = $a('atrilWave');
    wave.setAttribute('aria-valuenow', String(total ? Math.round(at / total * 100) : 0));
    drawWave(wave, song, 0, song ? song.duration || total : total, at);
    drawSections($a('atrilSections'), song, 0, song ? song.duration || total : total);
    const view = viewNow();
    if (view === 'drums') renderDrums(at);
    else if (view === 'karaoke') renderKaraoke(at);
    else if (view === 'tab') renderTab(at);
    else if (view === 'chords') renderChords(at);
}

// While playing, the time is drawn every frame (as the computer's clock is).
function followPosition() {
    cancelAnimationFrame(atril.frame);
    renderPosition();
    if (stateOf(['transport', 'playing'], false) === true || atril.dragging !== null) {
        atril.frame = requestAnimationFrame(followPosition);
    }
}

function renderMixer() {
    const container = $a('atrilStrips');
    const mixer = stateOf(['mixer'], {});
    const voices = Array.isArray(mixer.voices) ? mixer.voices.filter(id => ATRIL_STEM_IDS.includes(id)) : [];
    if (voices.join() !== Object.keys(atril.faders).join() || !atril.clickFader) {
        atril.faders = {};
        container.replaceChildren(...voices.map(buildStrip), buildClickStrip());
    }
    const muted = Array.isArray(mixer.muted) ? mixer.muted : [];
    const practice = Array.isArray(mixer.practice) ? mixer.practice : [];
    const gains = mixer.gains && typeof mixer.gains === 'object' ? mixer.gains : {};
    for (const [id, fader] of Object.entries(atril.faders)) {
        const db = atrilNumber(gains[id]);
        if (!fader.dragging) {
            fader.input.value = String(faderPositionOf(db));
            fader.db.textContent = atrilDb(db);
        }
        fader.mute.setAttribute('aria-pressed', String(muted.includes(id)));
        fader.solo.setAttribute('aria-pressed', String(mixer.solo === id));
        const stem = id.startsWith('guitar_') ? 'guitar' : id;
        const silent = practice.includes(stem) || (mixer.solo ? mixer.solo !== id : muted.includes(id));
        fader.strip.classList.toggle('is-silent', silent);
    }
    const semitones = atrilNumber(stateOf(['semitones'], 0));
    const tempo = atrilNumber(stateOf(['tempo'], 100), 100);
    if (atril.wanted.semitones === semitones) atril.wanted.semitones = null;
    if (atril.wanted.tempo === tempo) atril.wanted.tempo = null;
    $a('atrilKeyValue').textContent = semitones > 0 ? `+${semitones}` : semitones < 0 ? `−${-semitones}` : '0';
    $a('atrilTempoValue').textContent = `${tempo}%`;
    renderClick();
    renderMaster();
}

// The master's volume, on the drums' screen: the computer's own master fader (listening only).
function renderMaster() {
    const db = atrilNumber(stateOf(['mixer', 'master'], 0));
    if (atril.wanted.master === db) atril.wanted.master = null;
    $a('drumsMasterDb').textContent = atrilDb(db);
}

function stepMaster(delta) {
    const now = atril.wanted.master ?? atrilNumber(stateOf(['mixer', 'master'], 0));
    const next = atrilClamp(Math.round((now + delta) * 10) / 10, ATRIL_GAIN);
    atril.wanted.master = next;
    send('master', { db: next });
}

// The click, in MEZCLA and on the drums' screen: on or off, its level, its note value.
function renderClick() {
    const click = stateOf(['click'], {});
    const db = atrilNumber(click.db);
    if (atril.wanted.clickDb === db) atril.wanted.clickDb = null;
    const fader = atril.clickFader;
    if (fader) {
        if (!fader.dragging) {
            fader.input.value = String(faderPositionOf(db));
            fader.db.textContent = atrilDb(db);
        }
        fader.mute.setAttribute('aria-pressed', String(click.on !== true));
        fader.strip.classList.toggle('is-silent', click.on !== true);
    }
    $a('drumsClickOn').setAttribute('aria-pressed', String(click.on === true));
    $a('drumsClickDb').textContent = atrilDb(db);
    for (const button of $a('drumsNotes').children) {
        button.setAttribute('aria-pressed', String(button.dataset.note === click.note));
    }
}

function buildClickNotes() {
    $a('drumsNotes').replaceChildren(...ATRIL_CLICK_NOTES.map((value) => {
        const button = atrilElement('button', 'seg');
        button.type = 'button';
        button.dataset.note = value.text;
        button.append(atrilElement('span', 'atril-note__icon', value.icon), document.createTextNode(t(value.key)));
        button.setAttribute('aria-pressed', 'false');
        button.addEventListener('click', () => send('click_note', { note: value.note, mod: value.mod }));
        return button;
    }));
}

function stepClick(delta) {
    const now = atril.wanted.clickDb ?? atrilNumber(stateOf(['click', 'db'], 0));
    const next = atrilClamp(Math.round((now + delta) * 10) / 10, ATRIL_GAIN);
    atril.wanted.clickDb = next;
    send('click_db', { db: next });
}

// The console's click strip: its level, its fader, M (it starts muted) and its name.
function buildClickStrip() {
    const strip = atrilElement('div', 'atril-strip strip--click');
    const db = atrilElement('output', 'readout', '0.0');
    const input = atrilElement('input', 'atril-strip__fader');
    Object.assign(input, { type: 'range', min: '0', max: '1000', step: '5' });
    input.setAttribute('aria-label', t('atril.click_fader'));
    const mute = atrilElement('button', 'btn-sm btn-mute atril-strip__solo-row', 'M');
    mute.type = 'button';
    mute.setAttribute('aria-label', t('atril.click_off'));
    const buttons = atrilElement('div', 'atril-strip__buttons');
    buttons.append(mute);
    strip.append(db, input, buttons, atrilElement('span', 'strip__name', t('atril.click_group')));
    const fader = { strip, input, db, mute, dragging: false, sentAt: 0, timer: null };
    atril.clickFader = fader;
    const sendLevel = () => {
        clearTimeout(fader.timer);
        fader.sentAt = Date.now();
        send('click_db', { db: faderDbAt(Number(input.value)) });
    };
    input.addEventListener('input', () => {
        fader.dragging = true;
        db.textContent = atrilDb(faderDbAt(Number(input.value)));
        const wait = ATRIL_FADER_EVERY_MS - (Date.now() - fader.sentAt);
        clearTimeout(fader.timer);
        if (wait <= 0) sendLevel();
        else fader.timer = setTimeout(sendLevel, wait);
    });
    input.addEventListener('change', () => {
        sendLevel();
        fader.dragging = false;
    });
    input.addEventListener('dblclick', () => send('click_db', { db: 0 }));
    mute.addEventListener('click', () => send('click', { on: stateOf(['click', 'on'], false) !== true }));
    return strip;
}

// A console strip: its level, fader, M and S, and its name in its colour (as console.js).
function buildStrip(id) {
    const strip = atrilElement('div', 'atril-strip');
    atrilStemColor(strip, id);
    const db = atrilElement('output', 'readout', '0.0');
    const input = atrilElement('input', 'atril-strip__fader');
    Object.assign(input, { type: 'range', min: '0', max: '1000', step: '5' });
    input.setAttribute('aria-label', t('atril.fader', { stem: stemName(id) }));
    const solo = atrilElement('button', 'btn-sm btn-solo', 'S');
    const mute = atrilElement('button', 'btn-sm btn-mute', 'M');
    for (const [button, label] of [[mute, 'atril.mute'], [solo, 'atril.solo']]) {
        button.type = 'button';
        button.setAttribute('aria-label', t(label, { stem: stemName(id) }));
    }
    const buttons = atrilElement('div', 'atril-strip__buttons');
    buttons.append(solo, mute);
    const name = atrilElement('span', 'strip__name', stemName(id));
    strip.append(db, input, buttons, name);
    const fader = { strip, input, db, mute, solo, dragging: false, sentAt: 0, timer: null };
    atril.faders[id] = fader;
    const sendGain = () => {
        clearTimeout(fader.timer);
        fader.sentAt = Date.now();
        send('gain', { stem: id, db: faderDbAt(Number(input.value)) });
    };
    input.addEventListener('input', () => {
        fader.dragging = true;
        fader.db.textContent = atrilDb(faderDbAt(Number(input.value)));
        const wait = ATRIL_FADER_EVERY_MS - (Date.now() - fader.sentAt);
        clearTimeout(fader.timer);
        if (wait <= 0) sendGain();
        else fader.timer = setTimeout(sendGain, wait);
    });
    input.addEventListener('change', () => {
        sendGain();
        fader.dragging = false;
    });
    input.addEventListener('dblclick', () => send('gain', { stem: id, db: 0 }));
    mute.addEventListener('click', () => {
        const mutedNow = stateOf(['mixer', 'muted'], []);
        send('mute', { stem: id, on: !(Array.isArray(mutedNow) && mutedNow.includes(id)) });
    });
    solo.addEventListener('click', () => send('solo', { stem: stateOf(['mixer', 'solo'], null) === id ? null : id }));
    return strip;
}

function songRow(key, buttons, current, onMain) {
    const row = atrilElement('li', 'atril-row' + (current ? ' is-current' : ''));
    const named = songName(key);
    const initial = atrilElement('span', 'atril-row__cover atril-row__cover--none',
        (named.artist || named.name || '?').trim().charAt(0).toLocaleUpperCase());
    initial.setAttribute('aria-hidden', 'true');
    const cover = atrilElement('img', 'atril-row__cover');
    cover.alt = '';
    cover.loading = 'lazy';
    cover.decoding = 'async';
    cover.addEventListener('error', () => cover.replaceWith(initial), { once: true });
    if (ATRIL_CACHE_KEY.test(key)) cover.src = `/api/library/${key}/cover`;
    const main = atrilElement('button', 'atril-row__main');
    main.type = 'button';
    main.append(atrilElement('span', 'atril-row__title', named.name || key.slice(0, 8)),
        atrilElement('span', 'atril-row__artist', named.artist));
    main.addEventListener('click', onMain);
    row.append(cover, main, ...buttons);
    return row;
}

function rowButton(text, label, onClick, disabled = false) {
    const button = atrilElement('button', 'btn', text);
    button.type = 'button';
    button.setAttribute('aria-label', label);
    button.disabled = disabled;
    button.addEventListener('click', onClick);
    return button;
}

function renderPlaylist() {
    const playlist = stateOf(['playlist'], {});
    const keys = Array.isArray(playlist.keys) ? playlist.keys.filter(k => typeof k === 'string' && ATRIL_CACHE_KEY.test(k)) : [];
    const playing = stateOf(['song', 'key'], null);
    const rows = keys.map((key, index) => songRow(key, [
        rowButton('↑', t('atril.move_up'), () => send('playlist_move', { source: index, target: index - 1 }), index === 0),
        rowButton('↓', t('atril.move_down'), () => send('playlist_move', { source: index, target: index + 1 }), index === keys.length - 1),
        rowButton('✕', t('atril.remove'), () => send('playlist_remove', { index })),
    ], index === playlist.at && key === playing, () => {
        send('playlist_play', { index });
        closeSheets();
    }));
    $a('atrilPlaylist').replaceChildren(...rows);
    $a('atrilListEmpty').hidden = keys.length > 0;
    $a('atrilListPlay').disabled = keys.length === 0;
    $a('atrilListClear').disabled = keys.length === 0;
    const note = $a('atrilListNote');
    note.hidden = playlist.unsaved !== true;
    note.classList.toggle('is-warning', playlist.unsaved === true);
    note.textContent = t('atril.list_unsaved');
    const lists = stateOf(['lists'], []);
    const names = Array.isArray(lists) ? lists.filter(n => typeof n === 'string') : [];
    const select = $a('atrilLists');
    const current = typeof playlist.name === 'string' ? playlist.name : '';
    const signature = JSON.stringify([lang, names, current]);
    if (select.dataset.signature !== signature) {
        select.dataset.signature = signature;
        const options = [new Option(t('atril.list_current'), '')];
        for (const name of names) options.push(new Option(name, name));
        select.replaceChildren(...options);
    }
    select.value = names.includes(current) ? current : '';
}

function searchWords(text) {
    return String(text || '').toLocaleLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
        .split(/\s+/).filter(Boolean);
}

function renderLibrary() {
    const words = searchWords($a('atrilSearch').value);
    const playing = stateOf(['song', 'key'], null);
    const shown = atril.library.filter((song) => {
        if (!words.length) return true;
        const text = searchWords(`${song.title} ${song.artist || ''} ${song.track || ''}`).join(' ');
        return words.every(word => text.includes(word));
    }).sort((a, b) => {
        const nameA = songName(a.key);
        const nameB = songName(b.key);
        return (nameA.artist + nameA.name).localeCompare(nameB.artist + nameB.name, lang);
    });
    $a('atrilLibrary').replaceChildren(...shown.map(song => songRow(song.key, [
        rowButton(t('atril.add_short'), t('atril.add'), () => {
            send('playlist_add', { keys: [song.key] });
            toast(t('atril.added', { name: songName(song.key).name }));
        }),
    ], song.key === playing, () => {
        send('listen', { key: song.key });
        closeSheets();
    })));
}

function renderTheme() {
    const theme = stateOf(['theme'], 'studio');
    const name = typeof theme === 'string' && /^[a-z]{1,20}$/.test(theme) && theme !== 'studio' ? theme : null;
    if ((document.body.dataset.appTheme || null) === name) return;
    if (name) document.body.dataset.appTheme = name;
    else delete document.body.dataset.appTheme;
    atril.colours = null;
}

function renderAll() {
    renderLink();
    if (!atril.instrument) return;
    renderTheme();
    renderTop();
    renderTransport();
    renderMixer();
    renderPlaylist();
    showView();
    followPosition();
}

// --- Sheets -----------------------------------------------------------------------------

function openSheet(id) {
    closeSheets();
    $a(id).hidden = false;
    $a(id === 'atrilSongsSheet' ? 'atrilSongsBtn' : 'atrilMixBtn').setAttribute('aria-pressed', 'true');
    if (id === 'atrilSongsSheet') renderLibrary();
}

function closeSheets() {
    $a('atrilMixSheet').hidden = true;
    $a('atrilSongsSheet').hidden = true;
    $a('atrilSongsBtn').setAttribute('aria-pressed', 'false');
    $a('atrilMixBtn').setAttribute('aria-pressed', 'false');
}

// --- The screen stays on while the page is shown (Wake Lock: HTTPS only) -----------------

async function keepAwake() {
    if (!('wakeLock' in navigator) || document.visibilityState !== 'visible' || atril.wakeLock) return;
    try {
        atril.wakeLock = await navigator.wakeLock.request('screen');
        atril.wakeLock.addEventListener('release', () => { atril.wakeLock = null; });
    } catch {
        // Refused (battery saver, no gesture yet): asked again on the next tap.
    }
}

// --- Wiring -----------------------------------------------------------------------------

function stepKey(delta) {
    const now = atril.wanted.semitones ?? atrilNumber(stateOf(['semitones'], 0));
    const next = atrilClamp(now + delta, ATRIL_SEMITONES);
    atril.wanted.semitones = next;
    send('semitones', { value: next });
}

function stepTempo(delta) {
    const now = atril.wanted.tempo ?? atrilNumber(stateOf(['tempo'], 100), 100);
    const next = atrilClamp(now + delta, ATRIL_TEMPO);
    atril.wanted.tempo = next;
    send('tempo', { value: next });
}

// The waveform along the bottom: a finger put down and moved shows where it is, and
// lifting it goes there.
function wireWave() {
    const wave = $a('atrilWave');
    const at = (event) => {
        const box = wave.getBoundingClientRect();
        const total = songNow() ? songNow().duration || duration() : duration();
        return atrilClamp((event.clientX - box.left) / box.width, [0, 1]) * total;
    };
    wave.addEventListener('pointerdown', (event) => {
        if (!(duration() > 0)) return;
        wave.setPointerCapture(event.pointerId);
        atril.dragging = at(event);
        followPosition();
    });
    wave.addEventListener('pointermove', (event) => {
        if (atril.dragging !== null) atril.dragging = at(event);
    });
    const finish = (event) => {
        if (atril.dragging === null) return;
        const seconds = event.type === 'pointerup' ? at(event) : null;
        atril.dragging = null;
        if (seconds !== null) send('seek', { seconds });
        followPosition();
    };
    wave.addEventListener('pointerup', finish);
    wave.addEventListener('pointercancel', finish);
}

function wireStage() {
    const on = (id, handler) => $a(id).addEventListener('click', handler);
    on('atrilPlay', () => send('toggle'));
    on('atrilPrev', () => send('previous'));
    on('atrilNext', () => send('next'));
    on('atrilBack', () => send('skip', { seconds: -ATRIL_SKIP_SECONDS }));
    on('atrilFwd', () => send('skip', { seconds: ATRIL_SKIP_SECONDS }));
    on('atrilMine', () => setMine(!mineMuted()));
    on('atrilCountIn', () => send('count_in', { on: stateOf(['click', 'count_in'], false) !== true }));
    on('atrilClick', () => send('click', { on: stateOf(['click', 'on'], false) !== true }));
    on('atrilLoop', () => send('loop', { on: stateOf(['transport', 'looping'], false) !== true }));
    on('atrilMixBtn', () => ($a('atrilMixSheet').hidden ? openSheet('atrilMixSheet') : closeSheets()));
    on('atrilSongsBtn', () => ($a('atrilSongsSheet').hidden ? openSheet('atrilSongsSheet') : closeSheets()));
    on('atrilMixClose', closeSheets);
    on('atrilSongsClose', closeSheets);
    on('drumsClickOn', () => send('click', { on: stateOf(['click', 'on'], false) !== true }));
    on('drumsClickDown', () => stepClick(-ATRIL_CLICK_STEP_DB));
    on('drumsClickUp', () => stepClick(ATRIL_CLICK_STEP_DB));
    on('drumsMasterDown', () => stepMaster(-ATRIL_MASTER_STEP_DB));
    on('drumsMasterUp', () => stepMaster(ATRIL_MASTER_STEP_DB));
    buildClickNotes();
    on('atrilKeyDown', () => stepKey(-1));
    on('atrilKeyUp', () => stepKey(1));
    on('atrilKeyReset', () => { atril.wanted.semitones = 0; send('semitones', { value: 0 }); });
    on('atrilTempoDown5', () => stepTempo(-5));
    on('atrilTempoDown', () => stepTempo(-1));
    on('atrilTempoUp', () => stepTempo(1));
    on('atrilTempoUp5', () => stepTempo(5));
    on('atrilTempoReset', () => { atril.wanted.tempo = 100; send('tempo', { value: 100 }); });
    on('atrilListPlay', () => {
        send('playlist_play', { index: 0 });
        closeSheets();
    });
    on('atrilListClear', () => {
        const button = $a('atrilListClear');
        if (Date.now() - atril.clearArmed < ATRIL_CONFIRM_MS) {
            atril.clearArmed = 0;
            button.textContent = t('atril.clear');
            send('playlist_clear');
            return;
        }
        atril.clearArmed = Date.now();
        button.textContent = t('atril.clear_confirm');
        setTimeout(() => {
            if (Date.now() - atril.clearArmed >= ATRIL_CONFIRM_MS) button.textContent = t('atril.clear');
        }, ATRIL_CONFIRM_MS);
    });
    $a('atrilLists').addEventListener('change', (event) => {
        const name = event.target.value;
        if (!name) return;
        if (stateOf(['playlist', 'unsaved'], false) === true) {
            toast(t('atril.list_unsaved'));
            renderPlaylist();
            return;
        }
        send('playlist_load', { name });
    });
    $a('atrilSearch').addEventListener('input', renderLibrary);
    wireWave();
    window.addEventListener('resize', () => {
        atril.karaoke.at = -2;  // centred again at the new size
        atrilTabDraw();         // as many bars per row as fit now
        renderPosition();
    });
    const chip = $a('atrilInstrument');
    chip.textContent = stemName(atril.stem);
    atrilStemColor(chip, atril.stem);
    atrilStemColor($a('atrilMine'), atril.stem);
}

function connect() {
    if (typeof io !== 'function') {  // socket.io's file never came: say so, offer a reload
        atril.broken = true;
        return;
    }
    const socket = io('/atril', { auth: { role: 'tablet' } });
    atril.socket = socket;
    atril.clock = new AtrilClock(socket);
    socket.on('connect', () => {
        atril.connected = true;
        atril.clock.start();
        renderAll();
    });
    socket.on('disconnect', () => {
        atril.connected = false;
        atril.host = false;
        renderAll();
    });
    socket.on('host', (data) => {
        const present = Boolean(data && data.present);
        if (!present || !atril.host) atril.enforced = false;  // a new engine: set your track again
        atril.host = present;
        if (!present) {
            atril.state = null;
            atril.song = null;
        }
        renderAll();
    });
    socket.on('state', (data) => {
        if (!data || typeof data !== 'object' || data.v !== 1) return;
        atril.state = data;
        enforceMine();
        renderAll();
    });
    socket.on('library', (data) => {
        atril.library = cleanLibrary(data);
        atril.byKey = new Map(atril.library.map(song => [song.key, song]));
        renderAll();
        if (!$a('atrilSongsSheet').hidden) renderLibrary();
    });
    socket.on('song', (data) => {
        atril.song = cleanSong(data);
        atril.drawn = {};
        atril.karaoke.lines = null;
        renderAll();
    });
}

function setAtrilLanguage(language) {
    if (!LANGUAGES.includes(language)) return;
    lang = language;
    try {
        localStorage.setItem(LANG_STORAGE_KEY, language);
    } catch {
        // Not kept: this visit only.
    }
    applyStaticText();
    for (const [id, code] of [['atrilLangEs', 'es'], ['atrilLangEn', 'en']]) {
        $a(id).setAttribute('aria-pressed', String(lang === code));
    }
    if (atril.instrument) {
        $a('atrilInstrument').textContent = stemName(atril.stem);
        atril.faders = {};
        atril.clickFader = null;
        $a('atrilStrips').replaceChildren();
        atril.drawn = {};
        buildClickNotes();
    }
    renderAll();
}

function initAtrilPage() {
    const name = document.body.dataset.instrument || '';
    atril.instrument = Object.hasOwn(ATRIL_INSTRUMENTS, name) ? name : null;
    atril.stem = atril.instrument ? ATRIL_INSTRUMENTS[atril.instrument] : null;
    atril.view = atril.stem ? ATRIL_VIEWS[atril.stem] : null;
    for (const card of document.querySelectorAll('.atril-card')) atrilStemColor(card, card.dataset.stem);
    $a('atrilLangEs').addEventListener('click', () => setAtrilLanguage('es'));
    $a('atrilLangEn').addEventListener('click', () => setAtrilLanguage('en'));
    $a('atrilRetry').addEventListener('click', () => window.location.reload());
    $a('atrilPicker').hidden = atril.instrument !== null;
    $a('atrilStage').hidden = atril.instrument === null;
    if (atril.instrument) {
        wireStage();
        wireTab();
        connect();
    }
    document.addEventListener('pointerdown', keepAwake);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') keepAwake();
    });
    setAtrilLanguage(lang);
}

document.addEventListener('DOMContentLoaded', initAtrilPage);
