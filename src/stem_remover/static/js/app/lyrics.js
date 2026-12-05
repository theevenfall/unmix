// --- Lyrics ---------------------------------------------------------------------------
//
// A view beside ACORDES and TAB: the song's lyrics line by line (lyrics.py:
// LRCLIB, or an imported .lrc/.txt, lined up with the vocals stem), each chord
// change written above the word sung nearest it, named as heard and with the
// capo, as the chord sheet names them. The line playing is marked and the lines
// turn by pages, never glide. A click on a line plays from it; a right click
// puts it at the time heard now (an anchor: it and the lines after it move by
// as much, until the next anchor).
//
// LRCLIB is asked the first time the view opens on a song that was never
// looked up; the server remembers a miss, and "Buscar de nuevo" asks again.
//
// Word by word: unless turned off in the preferences (kept per browser, on by
// default), the page asks the server once per song to time every word with its
// speech aligner (POST .../lyrics/words: seconds on a GPU, a minute or more on
// the CPU) and draws the lines and words at those times; lines it did not trust
// keep the times lined up from the vocals' energy. Anchors go over either.
//
// The same view is also a side of the tab's Dos pistas ("Letra (externa)" in
// either list, tabs.js "The lyrics as a side"): it is moved into that column
// while the tab view shows it, and back to its own place for LETRA.

const LYRICS_LEAD = 0.4;       // s: a chord this much before a line lands on its first word
const LYRICS_CHAR_S = 0.15;    // s sung per character, where a line has no word times
const LYRICS_LINE_MIN = 1.5;   // s: the least a line is taken to last
const LYRICS_MAX_ANCHORS = 32;
const LYRICS_MAX_LINES = 2000;
const LYRICS_ZOOM_KEY = 'stem_remover.lyrics_zoom';
const LYRICS_ZOOM_STEPS = [0.7, 0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2, 2.5];

const lyricsView = {
    shown: false,
    key: null,
    seq: 0,
    data: undefined,  // undefined: not read yet; null: never looked up; else the server's (cleaned)
    raw: undefined,   // the server's record as sent, cleaned again when the word timing is switched
    changes: 0,       // counts every new record, so a late answer never replaces a newer one
    wordsAsked: new Set(),  // songs whose words were asked to be timed on this page
    tabAsked: new Set(),    // songs whose tab's lyrics were offered on this page (useTabLyrics)
    timing: false,    // the words of the song open are being timed
    busy: false,      // a lookup or an import on its way
    status: null,     // {text, error}
    drawn: null,      // what the rows were drawn from (lyricsSource)
    rows: [],         // per row drawn: {row, start, words: [{element, t}]}
    playing: -1,      // [row, word] marked
    word: -1,
    home: null,       // where the view sits for LETRA: [parent, next sibling]
    zoom: null,       // the text's size, when storage can't keep it
    chords: null,     // chords shown over the words, when storage can't keep it (null: on)
};

function lyricsElement(id) {
    return document.getElementById(id);
}

function lyricsUrl(key, tail = '') {
    return `/api/library/${encodeURIComponent(key)}/lyrics${tail}`;
}

// --- What the server sent, checked ------------------------------------------------

function finiteTime(value) {
    return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value < 1e5;
}

// Whether lines and words go at the speech aligner's times: MMS, off until its notice
// is accepted (core.js "Consents"; the server refuses it till then).
function lyricWordsOn() {
    return optinOn('lyrics_words');
}

// The server's record, cleaned (never trusted): null for none, else
// {source, synced, instrumental, lines: [{t, text, words}], anchors, times, offset, estimated,
// words: 'timed' (at the aligner's times), 'failed', or null (not timed, or turned off)}.
function cleanLyrics(data) {
    if (!data || typeof data !== 'object' || Array.isArray(data)) return null;
    const source = ['lrclib', 'import', 'tab'].includes(data.source) ? data.source : null;
    const lines = (Array.isArray(data.lines) ? data.lines : []).slice(0, LYRICS_MAX_LINES).flatMap((line) => {
        if (!line || typeof line !== 'object' || typeof line.text !== 'string') return [];
        const words = Array.isArray(line.words)
            ? line.words.filter(w => Array.isArray(w) && finiteTime(w[0]) && typeof w[1] === 'string' && w[1])
                .map(([t, text]) => ({ t, text: text.slice(0, 200) }))
            : [];
        return [{ t: finiteTime(line.t) ? line.t : null, text: line.text.slice(0, 500), words }];
    });
    const align = data.align && typeof data.align === 'object' ? data.align : {};
    const times = Array.isArray(align.times) && align.times.length === lines.length
        ? align.times.map(t => (finiteTime(t) ? t : null)) : lines.map(line => line.t);
    const anchors = (Array.isArray(data.anchors) ? data.anchors : [])
        .filter(a => Array.isArray(a) && Number.isInteger(a[0]) && a[0] >= 0 && a[0] < lines.length && finiteTime(a[1]))
        .map(a => [a[0], a[1]]).slice(-LYRICS_MAX_ANCHORS);
    const offset = typeof align.offset === 'number' && Number.isFinite(align.offset) ? align.offset : 0;
    const words = lyricWordsOn() ? useTimedWords(data.wordsync, lines, times) : null;
    return {
        source, lines, times, anchors, offset, words,
        synced: data.synced === true,
        instrumental: data.instrumental === true,
        estimated: align.estimated === true,
    };
}

// The speech aligner's times put over `lines` and `times` (in place): each
// line it trusted starts at its first word, its words at theirs. Returns
// 'timed', 'failed' or null (none sent).
function useTimedWords(sync, lines, times) {
    if (!sync || typeof sync !== 'object' || Array.isArray(sync)) return null;
    if (sync.failed === true) return 'failed';
    if (!Array.isArray(sync.times) || !Array.isArray(sync.words)) return null;
    if (sync.times.length !== lines.length || sync.words.length !== lines.length) return null;
    lines.forEach((line, i) => {
        const timed = sync.words[i];
        if (finiteTime(sync.times[i])) times[i] = sync.times[i];
        if (!Array.isArray(timed) || !timed.length || times[i] === null) return;
        const words = timed.filter(w => Array.isArray(w) && finiteTime(w[0]) && typeof w[1] === 'string' && w[1])
            .map(([t, text, end]) => ({ t, text: text.slice(0, 200), end: finiteTime(end) && end > t ? end : null }));
        if (words.length !== timed.length) return;  // something odd: the line keeps its own
        line.words = words;
        line.t = times[i];  // its words are song times already: nothing to move
    });
    return 'timed';
}

// A record from the server: kept as sent, shown cleaned.
function setLyricsData(raw) {
    lyricsView.raw = raw || null;
    lyricsView.data = raw ? cleanLyrics(raw) : null;
    lyricsView.changes += 1;
}

// The open song's words, timed by the server's speech aligner once (asked
// once per song and page; a failure is remembered by the server).
async function timeLyricWords() {
    const raw = lyricsView.raw;
    const key = lyricsView.key;
    if (!lyricWordsOn() || key === null || lyricsView.timing || lyricsView.wordsAsked.has(key)) return;
    if (!raw || !raw.source || raw.instrumental || !Array.isArray(raw.lines) || !raw.lines.length) return;
    if (raw.wordsync && typeof raw.wordsync === 'object') return;
    lyricsView.wordsAsked.add(key);
    lyricsView.timing = true;
    const changes = lyricsView.changes;
    const seq = lyricsView.seq;
    if (!lyricsView.status) lyricsView.status = { text: t('lyrics.timing_words') };
    renderLyrics();
    let failed = false;
    try {
        const response = await postApi(lyricsUrl(key, '/words'), {});
        const data = await response.json().catch(() => ({}));
        if (seq !== lyricsView.seq) {
            lyricsView.wordsAsked.delete(key);  // left meanwhile: asked again on coming back
            return;
        }
        const got = data.lyrics;
        const now = lyricsView.raw;
        if (response.ok && changes === lyricsView.changes) setLyricsData(got);
        else if (response.ok && got && now && got.tried === now.tried && got.wordsync) {
            setLyricsData({ ...now, wordsync: got.wordsync });  // anchors were saved meanwhile
        }
        failed = !response.ok;
        if (failed) lyricsView.status = { text: serverText(data, 'server.unexpected'), error: true };
    } catch {
        if (seq !== lyricsView.seq) {
            lyricsView.wordsAsked.delete(key);
            return;
        }
        failed = true;
        lyricsView.status = { text: t('lyrics.timing_failed'), error: true };
    } finally {
        if (seq === lyricsView.seq) lyricsView.timing = false;
    }
    if (!failed && lyricsView.status && lyricsView.status.text === t('lyrics.timing_words')) lyricsView.status = null;
    lyricsView.drawn = null;
    renderLyrics();
}

// The consent switched (or first known): the record shown again with or without
// the aligner's times, and timed now if it never was.
function lyricWordsChanged() {
    if (lyricsView.raw) lyricsView.data = cleanLyrics(lyricsView.raw);
    lyricsView.drawn = null;
    renderLyrics();
    if (typeof renderPosition === 'function') renderPosition();
    timeLyricWords();
}

// --- When each line and word is sung ---------------------------------------------------

// Each line's start (song seconds at 100% tempo): the alignment's, an anchor
// moving its line and every later one by as much, until the next anchor.
function lyricLineTimes(data) {
    const anchors = [...data.anchors].sort((a, b) => a[0] - b[0]);
    let shift = 0;
    let k = 0;
    return data.times.map((time, i) => {
        while (k < anchors.length && anchors[k][0] <= i) {
            const base = data.times[anchors[k][0]];
            if (base !== null) shift = anchors[k][1] - base;
            k += 1;
        }
        return time === null ? null : Math.max(0, time + shift);
    });
}

// The lines shown: {index, start, end, words: [{t, text, end}]} (start null:
// not timed; a word's end null: the next word's start). Words without times of
// their own share the line's time by length.
function lyricLines(data) {
    const starts = lyricLineTimes(data);
    const shown = [];
    data.lines.forEach((line, index) => {
        if (!line.text) return;  // an empty line only says where the singing stops
        const start = starts[index];
        if (start === null) {
            shown.push({ index, start: null, end: null, words: line.text.split(' ').map(text => ({ t: null, text })) });
            return;
        }
        let next = Infinity;
        for (let j = index + 1; j < starts.length; j++) {
            if (starts[j] !== null && starts[j] > start) { next = starts[j]; break; }
        }
        const moved = line.t === null ? 0 : start - line.t;
        if (line.words.length) {
            const words = line.words.map(w => ({
                t: Math.max(start, w.t + moved), text: w.text, end: w.end ? w.end + moved : null,
            }));
            const last = words[words.length - 1];
            const end = Math.min(next, Math.max(last.end || last.t + 0.6, start + LYRICS_LINE_MIN));
            shown.push({ index, start, end, words });
            return;
        }
        const end = Math.min(next, start + Math.max(LYRICS_LINE_MIN, line.text.length * LYRICS_CHAR_S));
        const parts = line.text.split(' ');
        let before = 0;
        const words = parts.map((text) => {
            const t = start + (before / line.text.length) * (end - start);
            before += text.length + 1;
            return { t, text };
        });
        shown.push({ index, start, end, words });
    });
    return shown;
}

function sameChord(a, b) {
    return a.root === b.root && a.quality === b.quality && (a.bass ?? null) === (b.bass ?? null);
}

// Rows to draw: a line with a chord over each word where one starts
// ({kind: 'line', line, start, cells: [{text, t, chords, held}]}), and the
// chords played between lines on a row of their own ({kind: 'chords', start,
// cells}). A line starting under a chord begun before it shows that one, held.
function lyricRows(lines, chords) {
    const rows = lines.map(line => ({
        kind: 'line', line, start: line.start, end: line.end,
        cells: line.words.map(w => ({ text: w.text, t: w.t, end: w.end || null, chords: [], held: null })),
    }));
    const timed = rows.filter(r => r.start !== null);
    const between = new Map();  // a line row -> the chords before it
    const after = [];
    chords.forEach((chord, j) => {
        if (j > 0 && sameChord(chords[j - 1], chord) && chords[j - 1].end >= chord.start - 0.01) return;
        const t = chord.start;
        const row = timed.find(r => r.start - LYRICS_LEAD <= t && t < r.end);
        if (row) {
            let best = 0;
            row.cells.forEach((cell, k) => {
                if (Math.abs(cell.t - t) < Math.abs(row.cells[best].t - t)) best = k;
            });
            row.cells[best].chords.push(chord);
            return;
        }
        const next = timed.find(r => r.start > t);
        if (!next) after.push(chord);
        else if (between.has(next)) between.get(next).push(chord);
        else between.set(next, [chord]);
    });
    for (const row of timed) {
        if (row.cells.length && !row.cells[0].chords.length) {
            row.cells[0].held = chords.find(c => c.start <= row.start && row.start < c.end) || null;
        }
    }
    const chordRow = list => ({
        kind: 'chords', start: list[0].start,
        cells: list.map(chord => ({ text: '', t: chord.start, chords: [chord], held: null })),
    });
    const out = [];
    for (const row of rows) {
        if (between.has(row)) out.push(chordRow(between.get(row)));
        out.push(row);
    }
    if (after.length) out.push(chordRow(after));
    return out;
}

// --- The view ------------------------------------------------------------------------

function initLyrics() {
    const button = lyricsElement('lyricsViewBtn');
    if (!button) return;
    const view = lyricsElement('lyricsView');
    lyricsView.home = [view.parentElement, view.nextSibling];
    lyricsElement('lyricsZoomSmaller').addEventListener('click', () => zoomLyrics(-1));
    lyricsElement('lyricsZoomLarger').addEventListener('click', () => zoomLyrics(1));
    button.addEventListener('click', () => showLyrics(!lyricsView.shown));
    lyricsElement('lyricsImport').addEventListener('click', () => lyricsElement('lyricsFile').click());
    lyricsElement('lyricsFile').addEventListener('change', (event) => {
        const file = event.target.files && event.target.files[0];
        event.target.value = '';  // the same file again is a new choice
        if (file) importLyrics(file);
    });
    lyricsElement('lyricsRetry').addEventListener('click', () => fetchLyrics(true));
    lyricsElement('lyricsDelete').addEventListener('click', deleteLyrics);
    lyricsElement('lyricsAnchorsClear').addEventListener('click', () => saveLyricAnchors([]));
    lyricsElement('lyricsChords').addEventListener('click', () => showLyricChords(!lyricChordsShown()));
    renderLyrics();
}

// --- Chords over the words: shown or not (the bar's Acordes) ------------------------
// Off, the lyrics are drawn without them (no chord rows between lines either);
// kept per browser, on by default.
const LYRICS_CHORDS_KEY = 'stem_remover.lyrics_chords';

function lyricChordsShown() {
    try {
        const kept = localStorage.getItem(LYRICS_CHORDS_KEY);
        if (kept !== null) return kept !== '0';
    } catch {
        // Unreadable: as last set on this page.
    }
    return lyricsView.chords !== false;
}

function showLyricChords(shown) {
    lyricsView.chords = shown;
    try {
        localStorage.setItem(LYRICS_CHORDS_KEY, shown ? '1' : '0');
    } catch {
        // Not kept: lasts until the page is left (lyricsView.chords).
    }
    renderLyrics();
    const row = lyricsView.rows[lyricsView.playing];
    if (row) turnLyricsPage(row.row, true);  // the line playing stays in sight
}

function showLyrics(shown) {
    lyricsView.shown = shown;
    // One view at a time beside the console; without this one, the chord sheet.
    if (shown && sheet.shown) showChordSheet(false);
    if (shown && tabs.shown) showTabView(false);
    renderLyrics();
    if (shown) wantLyrics();
    if (!shown && !sheet.shown && !tabs.shown) showChordSheet(true);
}

// The open song's lyrics, read from the server (never the network there).
async function openLyrics(key) {
    lyricsView.key = key;
    lyricsView.seq += 1;
    lyricsView.data = undefined;
    lyricsView.raw = undefined;
    lyricsView.status = null;
    lyricsView.busy = false;
    lyricsView.timing = false;
    lyricsView.drawn = null;
    renderLyrics();
    if (key === null) return;
    const seq = lyricsView.seq;
    try {
        const response = await fetch(lyricsUrl(key));
        const data = await response.json().catch(() => ({}));
        if (seq !== lyricsView.seq) return;
        if (!response.ok) throw new Error('lyrics ' + response.status);
        setLyricsData(data.lyrics);
    } catch {
        if (seq !== lyricsView.seq) return;
        lyricsView.data = undefined;
        lyricsView.status = { text: t('lyrics.load_failed'), error: true };
    }
    renderLyrics();
    wantLyrics();
    timeLyricWords();
    useTabLyrics();
}

// Lyrics from the tab: a song LRCLIB found none for (a miss, not one never
// looked up) takes the words its tab's vocal track sings, when the tab has
// lined up (tabs.js tabLyricText). Asked once per song and page; LRCLIB's,
// when "Buscar de nuevo" finds them later, replace them.
function useTabLyrics() {
    const data = lyricsView.data;
    const key = lyricsView.key;
    if (key === null || lyricsView.busy || !data || data.source || lyricsView.tabAsked.has(key)) return;
    const lines = typeof tabLyricText === 'function' ? tabLyricText(key) : null;
    if (!lines || lines.length < 2) return;
    lyricsView.tabAsked.add(key);
    lyricsRequest('/from-tab', jsonBody({ lines }), t('lyrics.from_tab_busy'));
}

// The lyrics as a side of the tab's Dos pistas, shown now.
function lyricsInTab() {
    return typeof tabs !== 'undefined' && tabs.shown && typeof tabSplit === 'function'
        && tabSplit() && tabs.lyricsSide !== null;
}

// On the screen: LETRA, or a side of the tab.
function lyricsOnScreen() {
    return lyricsView.shown || lyricsInTab();
}

// The view where it is shown: in the tab's right column (put on either side by
// CSS) or at its own place.
function placeLyrics() {
    const view = lyricsElement('lyricsView');
    if (!view || !lyricsView.home) return;
    const inTab = lyricsInTab();
    const column = lyricsElement('tabCol2');
    if (inTab && view.parentElement !== column) {
        column.append(view);
    } else if (!inTab && view.parentElement !== lyricsView.home[0]) {
        lyricsView.home[0].insertBefore(view, lyricsView.home[1]);
    }
    view.classList.toggle('lyrics--side', inTab);
    renderLyrics();
    if (inTab) wantLyrics();
}

// --- The text's size: the floating + and - ------------------------------------------

function lyricsZoom() {
    try {
        const kept = Number(localStorage.getItem(LYRICS_ZOOM_KEY));
        if (LYRICS_ZOOM_STEPS.includes(kept)) return kept;
    } catch {
        // Unreadable: the default size.
    }
    return lyricsView.zoom || 1;
}

function zoomLyrics(delta) {
    const now = lyricsZoom();
    const at = LYRICS_ZOOM_STEPS.indexOf(now);
    const next = LYRICS_ZOOM_STEPS[Math.max(0, Math.min(LYRICS_ZOOM_STEPS.length - 1, (at < 0 ? 3 : at) + delta))];
    if (next === now) return;
    lyricsView.zoom = next;
    try {
        localStorage.setItem(LYRICS_ZOOM_KEY, String(next));
    } catch {
        // Not kept: lasts until the page is left (lyricsView.zoom).
    }
    renderLyrics();
    const row = lyricsView.rows[lyricsView.playing];
    if (row) turnLyricsPage(row.row, true);  // the line playing stays in sight
}

// Shown on a song never looked up: look it up (once; the server keeps the answer).
function wantLyrics() {
    if (lyricsOnScreen() && lyricsView.key !== null && lyricsView.data === null && !lyricsView.busy) fetchLyrics(false);
}

// Answers of the lookup, import, delete and settings routes: what GET gives.
async function lyricsRequest(tail, init, busyText, doneText = null) {
    const key = lyricsView.key;
    if (key === null) return;
    const seq = lyricsView.seq;
    lyricsView.busy = true;
    lyricsView.status = busyText ? { text: busyText } : null;
    renderLyrics();
    try {
        const response = await postApi(lyricsUrl(key, tail), init);
        const data = await response.json().catch(() => ({}));
        if (seq !== lyricsView.seq) return;
        lyricsView.busy = false;
        if (!response.ok) {
            lyricsView.status = { text: serverText(data, 'server.unexpected'), error: true };
        } else {
            setLyricsData(data.lyrics);
            lyricsView.status = doneText ? { text: doneText } : null;
        }
    } catch {
        if (seq !== lyricsView.seq) return;
        lyricsView.busy = false;
        lyricsView.status = { text: t('lyrics.load_failed'), error: true };
    }
    lyricsView.drawn = null;
    renderLyrics();
    timeLyricWords();
    useTabLyrics();
}

function fetchLyrics(retry) {
    return lyricsRequest('/fetch', jsonBody({ retry }), t('lyrics.searching'));
}

function importLyrics(file) {
    const body = new FormData();
    body.append('file', file);
    return lyricsRequest('', { body }, t('lyrics.importing'));
}

function deleteLyrics() {
    if (!lyricsView.data || !lyricsView.data.source) return;
    return lyricsRequest('/delete', {}, null);
}

function saveLyricAnchors(anchors, doneText = null) {
    if (!lyricsView.data || !lyricsView.data.source) return;
    lyricsView.data = { ...lyricsView.data, anchors };  // moved now; the server's answer follows
    renderLyrics();
    return lyricsRequest('/settings', jsonBody({ anchors }), doneText, doneText);
}

// A right click on a word: that word is sung now. Its line is anchored so
// that the word, as the line's words are timed, falls on the time heard (an
// anchor stays one per line: [line, song s of its start]).
function anchorLyric(index, into = 0, word = null) {
    if (!lyricsView.data || !player.buffers) return;
    const heard = songSeconds(heardPosition());
    const now = Math.round(Math.max(0, heard - into) * 1000) / 1000;
    const anchors = lyricsView.data.anchors.filter(a => a[0] !== index);
    anchors.push([index, now]);
    anchors.sort((a, b) => a[0] - b[0]);
    const done = word ? t('lyrics.anchored_word', { word, line: index + 1 }) : t('lyrics.anchored', { line: index + 1 });
    saveLyricAnchors(anchors.slice(-LYRICS_MAX_ANCHORS), done);
}

// What the rows show: redrawn only when it changes.
function lyricsSource() {
    return [lyricsView.data, lyricChordsShown(), ...sheetSource()];
}

function lyricsInfo(data) {
    if (!data || !data.source) return '';
    const parts = [t({ import: 'lyrics.source_import', tab: 'lyrics.source_tab' }[data.source] || 'lyrics.source_lrclib')];
    if (data.words === 'timed') parts.push(t('lyrics.words_timed'));
    else if (data.estimated) parts.push(t('lyrics.estimated'));
    else if (data.synced && Math.abs(data.offset) >= 0.05) {
        parts.push(t('lyrics.offset', { seconds: (data.offset > 0 ? '+' : '') + data.offset.toFixed(1) }));
    }
    if (data.anchors.length) parts.push(t('lyrics.anchors', { count: data.anchors.length }));
    const capo = songCapo();
    if (capo) parts.push(t('sheet.capo_fret', { fret: capo }));
    return parts.join(' · ');
}

function renderLyrics() {
    const view = lyricsElement('lyricsView');
    if (!view) return;
    const button = lyricsElement('lyricsViewBtn');
    button.setAttribute('aria-pressed', String(lyricsView.shown));
    view.hidden = !lyricsOnScreen();
    document.querySelector('.mixwindow')?.classList.toggle('is-lyrics', lyricsView.shown);
    const zoom = lyricsZoom();
    view.style.setProperty('--lyrics-zoom', String(zoom));
    lyricsElement('lyricsZoomSmaller').disabled = zoom <= LYRICS_ZOOM_STEPS[0];
    lyricsElement('lyricsZoomLarger').disabled = zoom >= LYRICS_ZOOM_STEPS[LYRICS_ZOOM_STEPS.length - 1];
    const data = lyricsView.data;
    const open = lyricsView.key !== null;
    const has = Boolean(data && data.source);
    lyricsElement('lyricsImport').disabled = !open || lyricsView.busy;
    lyricsElement('lyricsRetry').disabled = !open || lyricsView.busy;
    lyricsElement('lyricsRetry').hidden = data !== undefined && data !== null && data.source === 'import';
    lyricsElement('lyricsDelete').hidden = !has;
    lyricsElement('lyricsAnchorsClear').hidden = !(has && data.anchors.length);
    lyricsElement('lyricsChords').setAttribute('aria-pressed', String(lyricChordsShown()));
    view.classList.toggle('no-chords', !lyricChordsShown());
    lyricsElement('lyricsInfo').textContent = lyricsInfo(data);
    const status = lyricsElement('lyricsStatus');
    status.textContent = lyricsView.status ? lyricsView.status.text : '';
    status.classList.toggle('is-error', Boolean(lyricsView.status && lyricsView.status.error));
    if (lyricsOnScreen() && !sameSource(lyricsSource(), lyricsView.drawn)) drawLyrics();
}

function lyricsEmptyText(data) {
    if (lyricsView.key === null) return t('sheet.no_song');
    if (data === undefined || lyricsView.busy) return '';
    if (data === null || !data.source) return t('lyrics.none');
    if (data.instrumental) return t('lyrics.instrumental');
    return data.lines.some(line => line.text) ? '' : t('lyrics.none');
}

function drawLyrics() {
    lyricsView.drawn = lyricsSource();
    lyricsView.playing = -1;
    lyricsView.word = -1;
    const data = lyricsView.data;
    lyricsElement('lyricsInfo').textContent = lyricsInfo(data);  // the capo may have changed
    const empty = lyricsEmptyText(data);
    lyricsElement('lyricsEmpty').textContent = empty;
    const list = lyricsElement('lyricsLines');
    if (empty || !data || !data.source) {
        lyricsView.rows = [];
        list.replaceChildren();
        return;
    }
    const rows = lyricRows(lyricLines(data), lyricChordsShown() ? chordsOfSong() : []);
    paintLyricsSong();
    lyricsView.rows = rows.map((r) => {
        const row = createElement('li', 'lyrics__line' + (r.kind === 'chords' ? ' lyrics__line--chords' : ''));
        const words = r.cells.map((cell, k) => {
            const word = createElement('span', 'lyrics__word');
            const names = cell.chords.length ? cell.chords : (cell.held ? [cell.held] : []);
            const chord = createElement('span', 'lyrics__chord' + (cell.held && !cell.chords.length ? ' is-held' : ''),
                names.map(shapeName).join(' '));
            // A real space after each word: the line copies as text.
            const text = cell.text && k < r.cells.length - 1 ? cell.text + ' ' : cell.text;
            word.append(chord, createElement('span', 'lyrics__text', text));
            row.append(word);
            return { element: word, t: cell.t };
        });
        if (r.start !== null) {
            row.title = t('lyrics.line_title');
            row.addEventListener('click', () => {
                if (player.buffers) seek(previewSeconds(r.start));
            });
        }
        if (r.kind === 'line') {
            // No browser menu: the right button held down on a word arms it, and
            // let go, that word is sung now (tabs.js "Anchoring by hand").
            row.addEventListener('contextmenu', event => event.preventDefault());
            row.addEventListener('mousedown', (event) => {
                if (event.button !== 2) return;
                event.preventDefault();
                const target = event.target instanceof Element ? event.target.closest('.lyrics__word') : null;
                const k = words.findIndex(w => w.element === target);
                const word = k >= 0 && words[k].t !== null && r.start !== null ? words[k] : null;
                const text = word ? r.cells[k].text.trim() : '';
                const into = word ? word.t - r.start : 0;
                armAnchor(word ? word.element : row, () => anchorLyric(r.line.index, into, text || null));
            });
        }
        return { row, start: r.start, words };
    });
    list.replaceChildren(...withPartHeads(lyricsView.rows));
}

// --- The view's look -------------------------------------------------------------------
//
// Between the bare list it was and the karaoke: the cover blurred and faint behind,
// the song's cover and names over the lines, each part's name (as the chord sheet
// calls it, in its colour) where its first line starts, and the lines already sung
// dimmed. The words stay what matters: nothing moves but the page turning.

function paintLyricsSong() {
    const song = songs.find(s => s.key === player.key);
    lyricsElement('lyricsTrack').textContent = song ? (song.track || song.title || '') : (player.title || '');
    lyricsElement('lyricsArtist').textContent = song ? (song.artist || '') : '';
    lyricsElement('lyricsThumb').replaceChildren(song ? coverArt(song, 'side') : createElement('span'));
    const url = song && song.cover
        ? `/api/library/${encodeURIComponent(song.key)}/cover` + (song.coverVersion ? `?v=${song.coverVersion}` : '')
        : '';
    lyricsElement('lyricsBackdrop').style.backgroundImage = url ? `url("${url}")` : '';
}

// The rows' elements with a head before the first line of each part (lines
// without a time get none).
function withPartHeads(rows) {
    const parts = typeof sectionsOfSong === 'function' ? sectionsOfSong() : [];
    const out = [];
    let next = 0;
    for (const r of rows) {
        if (r.start !== null) {
            let part = null;
            while (next < parts.length && parts[next].start <= r.start + LYRICS_LEAD) part = parts[next++];
            if (part) out.push(partHead(part));
        }
        out.push(r.row);
    }
    return out;
}

function partHead(part) {
    const lettered = part.label !== null && part.label !== undefined;
    const head = createElement('li', 'lyrics__part section-edge--' + (lettered ? part.label % SECTION_COLOURS : 0));
    head.setAttribute('aria-hidden', 'true');
    head.append(createElement('span', 'lyrics__letter', lettered ? String.fromCharCode(65 + part.label) : '–'),
        createElement('span', 'lyrics__partname', (lettered && partName(part.label)) || t('lyrics.part')));
    return head;
}

// The line and word playing, marked (every frame drawn: only changes touch the
// page); the lines turn by pages when the one playing reaches the screen's end.
function markLyrics(position) {
    if (!lyricsOnScreen()) return;
    if (!sameSource(lyricsSource(), lyricsView.drawn)) drawLyrics();
    const time = chordTimeAt(position);
    let playing = -1;
    lyricsView.rows.forEach((r, i) => {
        if (r.start !== null && r.start <= time) playing = i;
    });
    const words = playing >= 0 ? lyricsView.rows[playing].words : [];
    let word = -1;
    words.forEach((w, k) => {
        if (w.t !== null && w.t <= time) word = k;
    });
    if (playing === lyricsView.playing && word === lyricsView.word) return;
    const before = lyricsView.rows[lyricsView.playing];
    if (playing !== lyricsView.playing) {
        lyricsView.rows.forEach((r, i) => r.row.classList.toggle('is-past', playing >= 0 && i < playing));
        if (before) {
            before.row.removeAttribute('aria-current');
            for (const w of before.words) w.element.classList.remove('is-sung');
        }
        if (playing >= 0) {
            lyricsView.rows[playing].row.setAttribute('aria-current', 'true');
            turnLyricsPage(lyricsView.rows[playing].row);
        }
    }
    words.forEach((w, k) => w.element.classList.toggle('is-sung', k <= word));
    lyricsView.playing = playing;
    lyricsView.word = word;
}

// The line playing at the top of the view when it is the last one on the
// screen or off it; otherwise the view holds still (and can be scrolled by hand).
function turnLyricsPage(row, always = false) {
    const view = lyricsElement('lyricsScroll');
    if (!view || typeof row.getBoundingClientRect !== 'function') return;
    const box = view.getBoundingClientRect();
    const own = row.getBoundingClientRect();
    if (!box.height) return;
    const last = own.bottom + own.height > box.bottom;
    if (always || own.top < box.top || last) view.scrollTop += own.top - box.top - 4;
}
