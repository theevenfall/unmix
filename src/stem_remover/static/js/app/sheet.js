// --- Chord sheet ---------------------------------------------------------------------
//
// A view in the mix window, beside TAB: the song part by part, like a song
// book. Each row is a part (analysis.sections): its letter (a click loops
// it), the name the user gives it, where it starts and the chords heard in
// it (analysis.chords, transposed as heard). As the song plays, its part
// and chord are marked. A song without parts is one row.
//
// Part names belong to a letter, so every A of a song shares one, and are
// kept per song in this browser (localStorage), checked when read back.

const PART_NAMES_KEY = 'stem_remover.part_names';
const PART_NAME_MAX = 24;      // characters
const PART_NAMES_SONGS = 300;  // songs remembered; the one named longest ago goes first
const PART_SONG_KEY = /^[A-Za-z0-9_-]{1,100}$/;

const sheet = {
    shown: false,   // beside the console instead of the tab (the default view)
    drawn: null,    // what the rows were drawn from (sheetSource); null: not drawn
    rows: [],       // per part: {row, part}
    bars: [],       // per bar of the grid: {box, cards, marks, bar, steps, rowStart, nextRow, partFirst, row}
    playing: [-1, -1, -1, -1],  // [part, bar, slot, mark] marked
};
let partNames = null;  // {songKey: {label: name}}, read when first needed

// --- Part names ----------------------------------------------------------------------

function cleanPartNames(data) {
    const names = {};
    if (!data || typeof data !== 'object' || Array.isArray(data)) return names;
    for (const [song, labels] of Object.entries(data).slice(-PART_NAMES_SONGS)) {
        if (!PART_SONG_KEY.test(song) || !labels || typeof labels !== 'object' || Array.isArray(labels)) continue;
        const kept = {};
        for (const [label, name] of Object.entries(labels)) {
            const number = Number(label);
            if (!/^\d{1,2}$/.test(label) || number > 25 || typeof name !== 'string') continue;
            const text = name.trim().slice(0, PART_NAME_MAX);
            if (text) kept[label] = text;
        }
        if (Object.keys(kept).length) names[song] = kept;
    }
    return names;
}

function storedPartNames() {
    if (partNames === null) partNames = cleanPartNames(readStored(localStorage, PART_NAMES_KEY));
    return partNames;
}

// The name of a part's letter in the open song, or ''.
function partName(label) {
    const names = player.key === null ? null : storedPartNames()[player.key];
    return (names && names[label]) || (typeof tabPartName === 'function' ? tabPartName(label) : '');
}

function setPartName(label, name) {
    if (player.key === null) return;
    const names = storedPartNames();
    const song = { ...names[player.key] };
    const text = name.trim().slice(0, PART_NAME_MAX);
    if (text) song[label] = text;
    else delete song[label];
    delete names[player.key];  // named last: kept longest
    if (Object.keys(song).length) names[player.key] = song;
    const songsKept = Object.keys(names);
    for (const old of songsKept.slice(0, Math.max(0, songsKept.length - PART_NAMES_SONGS))) delete names[old];
    try {
        localStorage.setItem(PART_NAMES_KEY, JSON.stringify(names));
    } catch {
        // Storage full or blocked: the name lasts until the page is left.
    }
}

// A part's letter, and its name when it has one ("A Verse").
function partTitle(label) {
    const letter = String.fromCharCode(65 + label);
    const name = partName(label);
    return name ? `${letter} ${name}` : letter;
}

// --- The view ------------------------------------------------------------------------

const CHORD_THEME_KEY = 'stem_remover.chord_theme';
const CHORD_THEMES = ['night', 'slate', 'sepia', 'light'];  // styles.css body[data-chord-theme]

function chordThemeNow() {
    let stored = null;
    try {
        stored = localStorage.getItem(CHORD_THEME_KEY);
    } catch {
        // Blocked storage: the first look.
    }
    return CHORD_THEMES.includes(stored) ? stored : CHORD_THEMES[0];
}

function setChordTheme(name) {
    if (!CHORD_THEMES.includes(name)) return;
    try {
        localStorage.setItem(CHORD_THEME_KEY, name);
    } catch {
        // Not kept: the look lasts until the page is left.
    }
    renderChordTheme(name);
}

function renderChordTheme(name = chordThemeNow()) {
    document.body.dataset.chordTheme = name;
    renderSubdivision();
    renderGridChoice();
    renderNoteNamingChoice();
    chordTheme.replaceChildren(...CHORD_THEMES.map(theme => new Option(t('chords.theme_' + theme), theme)));
    chordTheme.value = name;
}

function initChordSheet() {
    drawEmptyMini();
    chordViewBtn.addEventListener('click', () => showChordSheet(true));
    chordTheme.addEventListener('change', () => setChordTheme(chordTheme.value));
    subdivisionChoice.addEventListener('change', () => setBeatSubdivision(Number(subdivisionChoice.value)));
    chordGridChoice.addEventListener('change', () => setChordGridStep(chordGridChoice.value));
    noteNamesChoice.addEventListener('change', () => setNoteNaming(noteNamesChoice.value));
    liveFold.addEventListener('click', () => setLiveFolded(!liveFolded()));
    renderLiveFold();
    miniNote.addEventListener('click', () => openNoteMenu(miniNote, {
        title: t('notes.menu_chords'), auto: true, chosen: chordPulse, choose: setChordPulse,
    }));
    sectionsBtn.addEventListener('click', toggleSections);
    renderChordTheme();
    capoSelect.addEventListener('change', () => setSongCapo(Number(capoSelect.value)));
    renderChordSheet();
}

function showChordSheet(shown) {
    sheet.shown = shown;
    if (shown && tabs.shown) showTabView(false);
    if (shown && typeof lyricsView !== 'undefined' && lyricsView.shown) showLyrics(false);
    renderChordSheet();
}

// Parts with their bars (chordGrid): each bar in the part it starts in.
const SHEET_BARS_PER_ROW = 4;

function sheetParts(grid) {
    let parts = sectionsOfSong();
    if (!parts.length && grid.bars.length) parts = [{ start: 0, end: grid.bars[grid.bars.length - 1].end, label: null }];
    return parts.map((part, i) => ({
        part,
        bars: grid.bars.map((bar, k) => ({ bar, k })).filter(({ bar }) => {
            const start = bar.start + 0.05;
            return (start >= part.start || i === 0) && (start < part.end || i === parts.length - 1);
        }),
    }));
}

// What the rows show besides the names: redrawn only when it changes.
function sheetSource() {
    const shift = player.shifter ? semitones : (player.settings ? player.settings.semitones : 0);
    const words = typeof lyricsView !== 'undefined' && lyricsView.key === player.key ? lyricsView.data : null;
    return [player.key, player.analysis, player.buffers !== null, shift,
        player.settings ? player.settings.tempo : 100, lang, noteNaming(), songCapo(), chordGrid(), sectionsOfSong(),
        noteText(chordPulse()), words];
}

function sameSource(a, b) {
    return Boolean(a && b) && a.length === b.length && a.every((value, i) => value === b[i]);
}

function renderChordSheet() {
    chordViewBtn.setAttribute('aria-pressed', String(sheet.shown));
    chordView.hidden = !sheet.shown;
    chordView.closest('.mixwindow')?.classList.toggle('is-chords', sheet.shown);
    if (sheet.shown && !sameSource(sheetSource(), sheet.drawn)) drawChordSheet();
}

// A part's head: its letter (a click loops it), its name, where it starts
// and how many bars it holds; the part's colour runs down its side.
function sheetHead(part, bars) {
    const head = createElement('div', 'sheet__head');
    const lettered = part.label !== null;
    const letter = createElement('button', 'sheet__part section--'
        + (lettered ? part.label % SECTION_COLOURS : 0), lettered ? String.fromCharCode(65 + part.label) : '–');
    letter.type = 'button';
    letter.setAttribute('aria-label', t('sheet.loop', { time: formatTime(previewSeconds(part.start)) }));
    letter.title = letter.getAttribute('aria-label');
    letter.addEventListener('click', () => loopPart(part));
    head.append(letter);
    if (lettered) {
        const name = document.createElement('input');
        name.type = 'text';
        name.className = 'sheet__name';
        name.maxLength = PART_NAME_MAX;
        name.spellcheck = false;
        name.autocomplete = 'off';
        name.value = partName(part.label);
        name.placeholder = t('sheet.name_placeholder');
        name.setAttribute('aria-label', t('sheet.name', { letter: String.fromCharCode(65 + part.label) }));
        name.dataset.label = String(part.label);
        name.addEventListener('input', () => renamePart(part.label, name));
        head.append(name);
    }
    head.append(createElement('span', 'sheet__time', formatTime(previewSeconds(part.start))),
        createElement('span', 'sheet__count', t('sheet.bar_count', { n: bars })));
    return head;
}

// A chord's colour: its root around the circle of fifths (C, G, D... a
// twelfth of the hues each), so chords a fifth apart look alike and a
// progression reads by colour too (styles.css .bar__slot, --hue).
function chordHue(chord) {
    return ((shapeRoot(chord) * 7) % 12) * 30;
}

// The words sung from `start` to `end` (song seconds), as one text; '' without lyrics.
function wordsBetween(lines, start, end) {
    const words = [];
    for (const line of lines) {
        if (line.start === null || line.end < start || line.start >= end) continue;
        for (const word of line.words) if (word.t !== null && word.t >= start && word.t < end) words.push(word.text);
    }
    return words.join(' ');
}

// A bar of the song book, as the bars under the console draw it: its chords
// side by side, each as wide as its beats (the name repeated in every bar it
// is held), the shape where the chord changes and at the start of each row,
// the words sung in it, and the pulse's marks (chordPulse) lit as they pass.
// A click plays from the bar.
function sheetBar(bar, number, previous, rowStart, steps, words) {
    const box = createElement('div', 'sheet__bar');
    box.append(createElement('span', 'bar__number', String(number)));
    const slots = createElement('div', 'bar__slots');
    let before = previous;
    const cards = bar.slots.map((slot) => {
        const card = createElement('div', 'bar__slot' + (slot.chord ? '' : ' bar__slot--none'));
        card.style.flexGrow = String(slot.count);
        if (slot.chord) card.style.setProperty('--hue', String(chordHue(slot.chord)));
        card.append(chordNameElement('sheet__chord', slot.chord ? shapeName(slot.chord) : '–'));
        if (slot.chord && (rowStart || !chordsAlike(slot.chord, before))) card.append(shapeDiagram(slot.chord));
        before = slot.chord;
        return card;
    });
    slots.append(...cards);
    box.append(slots);
    if (words) box.append(createElement('p', 'bar__words', words));
    const marks = stepMarks(steps);
    marks.classList.add('bar__beats');
    box.append(marks);
    box.addEventListener('click', () => seek(previewSeconds(bar.start)));
    return { box, cards, marks };
}

function drawChordSheet() {
    sheet.drawn = sheetSource();
    renderCapo();
    sheet.playing = [-1, -1, -1, -1];
    sheetLive.state = null;
    const grid = chordGrid();
    const parts = grid.bars.length ? sheetParts(grid) : [];
    chordSheetEmpty.hidden = parts.length > 0;
    chordSheetEmpty.textContent = t(player.key === null ? 'sheet.no_song' : 'sheet.no_chords');
    sheet.bars = [];
    const spec = chordPulse();
    const lyrics = sheet.drawn[sheet.drawn.length - 1];
    const sung = lyrics ? lyricLines(lyrics) : [];
    let previous = null;
    sheet.rows = parts.map(({ part, bars }) => {
        const row = createElement('li', 'sheet__row section-edge--' + (part.label === null ? 0 : part.label % SECTION_COLOURS));
        const lines = createElement('div', 'sheet__bars');
        bars.forEach(({ bar, k }, n) => {
            // A row of the book every SHEET_BARS_PER_ROW bars of a part: the
            // page turns on them (turnSheetPage).
            const rowStart = n % SHEET_BARS_PER_ROW === 0;
            const steps = barSteps(bar, spec, grid.pulse);
            const drawn = sheetBar(bar, k + 1, previous, rowStart, steps, wordsBetween(sung, bar.start, bar.end));
            previous = bar.slots.length ? bar.slots[bar.slots.length - 1].chord : previous;
            sheet.bars[k] = { ...drawn, bar, steps, rowStart, partFirst: n === 0, row };
            lines.append(drawn.box);
        });
        if (!bars.length) lines.append(createElement('span', 'sheet__chord sheet__chord--none', '–'));
        row.append(sheetHead(part, bars.length), lines);
        return { row, part };
    });
    // Each bar starting a row knows the next row's first bar.
    let next = -1;
    for (let k = sheet.bars.length - 1; k >= 0; k--) {
        if (!sheet.bars[k]) continue;
        sheet.bars[k].nextRow = next;
        if (sheet.bars[k].rowStart) next = k;
    }
    chordSheetRows.replaceChildren(...sheet.rows.map(r => r.row));
}

// A name typed: every row of that letter and the buttons under the waveform show it.
function renamePart(label, input) {
    setPartName(label, input.value);
    for (const other of chordSheetRows.querySelectorAll('.sheet__name')) {
        if (other !== input && other.dataset.label === String(label)) other.value = partName(label);
    }
    renderSections();
}

// The part, bar, chord and pulse mark playing, marked; the bars already
// played in the part are dimmed (every frame drawn: only changes touch the page).
function markChordSheet(position) {
    if (!sheet.shown) return;
    if (!sameSource(sheetSource(), sheet.drawn)) drawChordSheet();
    const time = chordTimeAt(position);
    const grid = chordGrid();
    renderLiveChord(time, grid);
    const at = gridAt(grid, time);
    const part = sheet.rows.findIndex(({ part: p }) => p.start <= time && time < p.end);
    const k = sheet.bars[at.bar] ? at.bar : -1;
    const lit = k >= 0 ? stepAt(sheet.bars[k].steps, time) : -1;
    const [oldPart, oldBar, oldSlot, oldLit] = sheet.playing;
    if (part === oldPart && k === oldBar && at.slot === oldSlot && lit === oldLit) return;
    if (part !== oldPart) {
        if (sheet.rows[oldPart]) sheet.rows[oldPart].row.removeAttribute('aria-current');
        if (sheet.rows[part]) sheet.rows[part].row.setAttribute('aria-current', 'true');
    }
    if (k !== oldBar) {
        sheet.bars.forEach((b, n) => { if (b) b.box.classList.toggle('is-past', k >= 0 && n < k && b.row === sheet.bars[k].row); });
    }
    const before = sheet.bars[oldBar];
    if (before) {
        if (oldBar !== k) before.box.classList.remove('is-playing');
        before.cards.forEach(card => card.classList.remove('is-playing'));
        lightStep(before.marks, oldLit, -1);
    }
    const now = sheet.bars[k];
    if (now) {
        now.box.classList.add('is-playing');
        if (now.cards.length > 1 && now.cards[at.slot]) now.cards[at.slot].classList.add('is-playing');
        lightStep(now.marks, -1, lit);
    }
    sheet.playing = [part, k, at.slot, lit];
    if (k !== oldBar && k >= 0) turnSheetPage(k);
}

// The page turn, as the tab's: while playing, the rows hold still until the
// first bar of the last row read whole on the screen starts; that row then
// goes to the top, under the chord playing (which stays put). A bar off the
// screen (a seek) goes to the top too; paused, only a seek moves the sheet,
// so it can be scrolled by hand. No gliding.
const SHEET_ROW_MARGIN = 6;  // px left above the row turned to

function turnSheetPage(k) {
    const bar = sheet.bars[k];
    if (!bar || !chordView.clientHeight) return;
    const view = chordView.getBoundingClientRect();
    const top = view.top + (chordLive.hidden ? 0 : chordLive.getBoundingClientRect().height);
    const box = bar.box.getBoundingClientRect();
    let turn = box.top < top - 1 || box.bottom > view.bottom + 1;
    if (!turn && player.playing && bar.rowStart && bar.nextRow >= 0) {
        const next = sheet.bars[bar.nextRow].box.getBoundingClientRect();
        turn = next.bottom > view.bottom + 1;
    }
    if (!turn) return;
    const target = bar.partFirst ? bar.row.getBoundingClientRect().top : box.top;
    chordView.scrollTop += target - top - SHEET_ROW_MARGIN;
}

// --- Guitar shapes ---------------------------------------------------------------------
//
// The chord boxes the views draw. Shapes are the usual ones: open when there
// is one, else a barre on the E or A string, whichever sits lower on the neck.

const LIVE_NEXT = 3;
const SHAPE_FRETS = 4;  // frets a diagram shows
// Open shapes by quality and root (frets from the low E string; -1: not played).
const OPEN_SHAPES = {
    'maj:0': [-1, 3, 2, 0, 1, 0], 'maj:2': [-1, -1, 0, 2, 3, 2], 'maj:4': [0, 2, 2, 1, 0, 0],
    'maj:7': [3, 2, 0, 0, 0, 3], 'maj:9': [-1, 0, 2, 2, 2, 0],
    'min:2': [-1, -1, 0, 2, 3, 1], 'min:4': [0, 2, 2, 0, 0, 0], 'min:9': [-1, 0, 2, 2, 1, 0],
    '5:4': [0, 2, 2, -1, -1, -1], '5:9': [-1, 0, 2, 2, -1, -1],
    // The rest of a tab's chord track (tabs.js TAB_CHORD_NOTES).
    '7:0': [-1, 3, 2, 3, 1, 0], '7:2': [-1, -1, 0, 2, 1, 2], '7:4': [0, 2, 0, 1, 0, 0],
    '7:7': [3, 2, 0, 0, 0, 1], '7:9': [-1, 0, 2, 0, 2, 0], '7:11': [-1, 2, 1, 2, 0, 2],
    'min7:2': [-1, -1, 0, 2, 1, 1], 'min7:4': [0, 2, 0, 0, 0, 0], 'min7:9': [-1, 0, 2, 0, 1, 0],
    'maj7:0': [-1, 3, 2, 0, 0, 0], 'maj7:2': [-1, -1, 0, 2, 2, 2], 'maj7:4': [0, 2, 1, 1, 0, 0],
    'maj7:5': [-1, -1, 3, 2, 1, 0], 'maj7:7': [3, 2, 0, 0, 0, 2], 'maj7:9': [-1, 0, 2, 1, 2, 0],
    'sus2:2': [-1, -1, 0, 2, 3, 0], 'sus2:9': [-1, 0, 2, 2, 0, 0],
    'sus4:0': [-1, 3, 3, 0, 1, 1], 'sus4:2': [-1, -1, 0, 2, 3, 3], 'sus4:4': [0, 2, 2, 2, 0, 0],
    'sus4:9': [-1, 0, 2, 2, 3, 0],
};
// Barre shapes, frets above the barre; the barre's string sets the root. A
// quality one string has no shape for is played on the other.
const BARRE_SHAPES = {
    E: {
        root: 4, maj: [0, 2, 2, 1, 0, 0], min: [0, 2, 2, 0, 0, 0], 5: [0, 2, 2, -1, -1, -1],
        7: [0, 2, 0, 1, 0, 0], min7: [0, 2, 0, 0, 0, 0], maj7: [0, 2, 1, 1, 0, 0], sus4: [0, 2, 2, 2, 0, 0],
        dim: [0, 1, 2, 0, -1, -1],
    },
    A: {
        root: 9, maj: [-1, 0, 2, 2, 2, 0], min: [-1, 0, 2, 2, 1, 0], 5: [-1, 0, 2, 2, -1, -1],
        7: [-1, 0, 2, 0, 2, 0], min7: [-1, 0, 2, 0, 1, 0], maj7: [-1, 0, 2, 1, 2, 0], sus2: [-1, 0, 2, 2, 0, 0],
        sus4: [-1, 0, 2, 2, 3, 0], dim: [-1, 0, 1, 2, 1, -1],
    },
};

// {frets: [6, low E first, -1 not played], barre: fret or 0} for a heard root.
function chordShape(root, quality) {
    const open = OPEN_SHAPES[`${quality}:${root}`];
    if (open) return { frets: open, barre: 0 };
    const onE = (root - BARRE_SHAPES.E.root + 12) % 12;
    const onA = (root - BARRE_SHAPES.A.root + 12) % 12;
    const has = (string) => Boolean(BARRE_SHAPES[string][quality]);
    if (!has('E') && !has('A')) return chordShape(root, 'maj');
    const [string, fret] = (onA < onE && has('A')) || !has('E') ? ['A', onA] : ['E', onE];
    const frets = BARRE_SHAPES[string][quality].map(f => (f < 0 ? -1 : f + fret));
    return { frets, barre: fret };
}

// The root as heard: transposed like the chord's name.
function heardRoot(chord) {
    const shift = player.shifter ? semitones : (player.settings ? player.settings.semitones : 0);
    return ((chord.root + shift) % 12 + 12) % 12;
}

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgElement(tag, className, attributes) {
    const element = document.createElementNS(SVG_NS, tag);
    if (className) element.setAttribute('class', className);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
    return element;
}

// A chord box: six strings, four frets, a dot per fretted string, o / x
// above open and muted ones, the barre across, the first fret when not 1.
function shapeDiagram(chord) {
    const { frets, barre } = chordShape(shapeRoot(chord), chord.quality);
    const played = frets.filter(f => f > 0);
    const first = Math.max(...played) <= SHAPE_FRETS ? 1 : Math.min(...played);
    const svg = svgElement('svg', 'shape', { viewBox: '0 0 64 74', 'aria-hidden': 'true' });
    const x = (string) => 10 + string * 9;
    const y = (fret) => 16 + fret * 13;
    for (let fret = 0; fret <= SHAPE_FRETS; fret++) {
        svg.append(svgElement('line', fret === 0 && first === 1 ? 'shape__nut' : 'shape__fret',
            { x1: x(0), x2: x(5), y1: y(fret), y2: y(fret) }));
    }
    for (let string = 0; string < 6; string++) {
        svg.append(svgElement('line', 'shape__string', { x1: x(string), x2: x(string), y1: y(0), y2: y(SHAPE_FRETS) }));
        const fret = frets[string];
        if (fret <= 0) {
            const mark = svgElement('text', 'shape__mark', { x: x(string), y: 11, 'text-anchor': 'middle' });
            mark.textContent = fret === 0 ? 'o' : '×';
            svg.append(mark);
        }
    }
    if (barre > 0) {
        const strings = frets.map((f, i) => (f === barre ? i : -1)).filter(i => i >= 0);
        const from = strings[0];
        const to = strings[strings.length - 1];
        if (to > from) {
            svg.append(svgElement('rect', 'shape__dot', {
                x: x(from) - 3.5, width: x(to) - x(from) + 7, y: y(barre - first + 0.5) - 3.5, height: 7, rx: 3.5,
            }));
        }
    }
    frets.forEach((fret, string) => {
        if (fret > 0 && !(barre > 0 && fret === barre)) {
            svg.append(svgElement('circle', 'shape__dot', { cx: x(string), cy: y(fret - first + 0.5), r: 3.5 }));
        }
    });
    if (first > 1) {
        const label = svgElement('text', 'shape__first', { x: x(5) + 5, y: y(0.5) + 3 });
        label.textContent = String(first);
        svg.append(label);
    }
    return svg;
}

// A chord's name, smaller the longer it is (Lasus4 must fit where Do does).
function chordNameElement(className, text) {
    return createElement('span', className + (text.length > 5 ? ' is-longer' : text.length > 3 ? ' is-long' : ''), text);
}

function liveCard(chord, className) {
    const card = createElement('div', className);
    card.append(chordNameElement('live__name', chord ? shapeName(chord) : '–'));
    if (chord && songCapo()) card.append(createElement('span', 'live__sounds', t('sheet.sounds', { chord: chordName(chord) })));
    if (chord) card.append(shapeDiagram(chord));
    return card;
}

// --- The bar grid --------------------------------------------------------------------
//
// The chord views read the song by bars, as a song book does: a bar is a run
// of the click's beats (songBeats), starting where a lined-up tab's bar lines
// fall (each on its nearest beat), else every BEATS_PER_BAR beats from each
// part's start. Its chords sit on slots of it (a beat, half the bar or the
// bar: the preference), each slot naming the chord heard longest in it, so a
// change always falls on a beat and the views move bar by bar, beat by beat,
// never at the pace of one chord's length. A chord held repeats its name in
// every bar, and the beats count again from one.

const CHORD_GRID_KEY = 'stem_remover.chord_grid';
const CHORD_GRIDS = ['beat', 'half', 'bar'];
const CHORD_GRID_DEFAULT = 'half';
const SLOT_MIN_SHARE = 0.3;  // a slot names a chord heard at least this share of it, else none
const STEP_EARLY = 0.02;     // s: a beat is lit this much before it is heard

function chordGridStep() {
    let stored = null;
    try {
        stored = localStorage.getItem(CHORD_GRID_KEY);
    } catch {
        // Blocked storage: the default.
    }
    return CHORD_GRIDS.includes(stored) ? stored : CHORD_GRID_DEFAULT;
}

function setChordGridStep(value) {
    if (!CHORD_GRIDS.includes(value)) return;
    try {
        localStorage.setItem(CHORD_GRID_KEY, value);
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderGridChoice();
    renderChordSheet();
}

// --- The live panel folded -----------------------------------------------------------
//
// The chord playing and the next ones sit over the song book; a button folds
// them up to a strip (and back), kept per browser.

const LIVE_FOLDED_KEY = 'stem_remover.live_folded';

function liveFolded() {
    try {
        return localStorage.getItem(LIVE_FOLDED_KEY) === '1';
    } catch {
        return false;
    }
}

function setLiveFolded(folded) {
    try {
        if (folded) localStorage.setItem(LIVE_FOLDED_KEY, '1');
        else localStorage.removeItem(LIVE_FOLDED_KEY);
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderLiveFold();
}

function renderLiveFold() {
    const folded = liveFolded();
    chordLive.classList.toggle('is-folded', folded);
    liveFold.setAttribute('aria-expanded', String(!folded));
    const label = t(folded ? 'sheet.live_unfold' : 'sheet.live_fold');
    liveFold.setAttribute('aria-label', label);
    liveFold.title = label;
}

// --- Note names ----------------------------------------------------------------------
//
// Chords and keys are named in letters (C D E...) unless the preferences pick
// solfège (Do Re Mi...), whatever the page's language.

const NOTE_NAMES_KEY = 'stem_remover.note_names';
const NOTE_NAMINGS = ['letters', 'solfege'];

function noteNaming() {
    let stored = null;
    try {
        stored = localStorage.getItem(NOTE_NAMES_KEY);
    } catch {
        // Blocked storage: the default.
    }
    return NOTE_NAMINGS.includes(stored) ? stored : NOTE_NAMINGS[0];
}

// The twelve pitch classes' names, C first.
function noteNames() {
    return t('key.notes_' + noteNaming()).split(',');
}

function setNoteNaming(value) {
    if (!NOTE_NAMINGS.includes(value)) return;
    try {
        localStorage.setItem(NOTE_NAMES_KEY, value);
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderLanguage();  // redraws every view that names a note
    if (typeof renderLyrics === 'function') renderLyrics();
}

function renderNoteNamingChoice() {
    noteNamesChoice.replaceChildren(...NOTE_NAMINGS.map(value => new Option(t('prefs.note_names_' + value), value)));
    noteNamesChoice.value = noteNaming();
}

function renderGridChoice() {
    chordGridChoice.replaceChildren(...CHORD_GRIDS.map(value => new Option(t('prefs.chord_grid_' + value), value)));
    chordGridChoice.value = chordGridStep();
}

// The beat index nearest a time, or null when none is within half a beat of it.
function nearbyBeat(beats, time) {
    const k = lowerBound(beats, time);
    const best = k > 0 && (k >= beats.length || time - beats[k - 1] <= beats[k] - time) ? k - 1 : k;
    if (best >= beats.length) return null;
    const gap = best + 1 < beats.length ? beats[best + 1] - beats[best] : beats[best] - beats[best - 1];
    return Math.abs(beats[best] - time) <= gap / 2 ? best : null;
}

// The beat indices bars start on. Without a tab: every BEATS_PER_BAR beats,
// from the beat the song says its bars start on (`scores`, downbeatScores:
// chord changes, kick and bass), kept through the parts unless one says
// another clearly; without scores, from each part's start (`anchors`, beat
// indices). One song changes chord on every bar's first beat, its
// parts were found a beat or three off it: counted from them, every chord
// came on beat 2. With a tab (`tab`:
// tabBarLines), each bar is as many beats as its time signature says; the
// alignment only sets where the count starts: a bar line off the count moves
// it only when the next ones agree with it (TAB_PHASE_AGREE), so a stretch the
// alignment squeezed or stretched (Mind on The Run's intro: its 4/4 bars
// lined up two beats apart; elsewhere lines a beat early or late) never makes
// bars of 2, 5 or 7 beats.
const TAB_PHASE_AGREE = 3;

function barStarts(beats, tab, anchors, scores = null) {
    if (tab && tab.lines.length > 1) {
        const starts = tabBarStarts(beats, tab);
        if (starts.length) return starts;
    }
    const marks = [...new Set(anchors)].filter(k => k >= 0 && k < beats.length).sort((a, b) => a - b);
    if (!marks.length) marks.push(0);
    if (scores && scores.length === beats.length && scores.some(v => v > 0)) return countedBars(scores, marks, BEATS_PER_BAR);
    const starts = everyBar(marks[0], BEATS_PER_BAR);
    marks.forEach((mark, i) => {
        const next = i + 1 < marks.length ? marks[i + 1] : beats.length;
        for (let k = mark; k < next; k += BEATS_PER_BAR) starts.push(k);
    });
    return starts;
}

// How much each beat sounds like a bar's first: a chord changing on it
// (DOWNBEAT_CHORD: the strongest cue, chords change on the bar), its kick and
// bass for, its snare against (tabs.js downbeatness). `beats`: the click's;
// the accents are the analysis' own beats', taken where one is within 50 ms.
const DOWNBEAT_CHORD = 2;
const DOWNBEAT_SWITCH = 1.5;  // a part's own count must score this many times the one running

function downbeatScores(beats, chords, analysis) {
    const scores = new Array(beats.length).fill(0);
    if (analysis && analysis.accents) {
        const own = analysis.beats;
        beats.forEach((beat, i) => {
            const k = nearbyBeat(own, beat);
            if (k === null || Math.abs(own[k] - beat) > 0.05) return;
            const [kick, snare, bass] = analysis.accents[k];
            scores[i] += kick + bass - TAB_PHASE_SNARE * snare;
        });
    }
    for (const chord of chords || []) {
        const k = nearbyBeat(beats, chord.start);
        if (k !== null) scores[k] += DOWNBEAT_CHORD;
    }
    return scores;
}

// Summed scores of the beats from `from` to `to` on count `phase` (k % size).
function phaseScore(scores, from, to, phase, size) {
    let sum = 0;
    for (let k = from + ((phase - from) % size + size) % size; k < to; k += size) sum += scores[k];
    return sum;
}

function bestPhase(scores, from, to, size) {
    let best = 0;
    for (let phase = 1; phase < size; phase++) {
        if (phaseScore(scores, from, to, phase, size) > phaseScore(scores, from, to, best, size)) best = phase;
    }
    return best;
}

// Bars of `size` beats on the song's best count; a part (from `marks`, the
// parts' first beats) moves the count only when its own scores it
// DOWNBEAT_SWITCH times higher, the bar before it then left short or long.
function countedBars(scores, marks, size) {
    let phase = bestPhase(scores, 0, scores.length, size);
    const starts = [];
    const ends = [...marks.slice(1), scores.length];
    marks.forEach((mark, i) => {
        const own = bestPhase(scores, mark, ends[i], size);
        const ownScore = phaseScore(scores, mark, ends[i], own, size);
        let switched = false;
        if (own !== phase && ownScore > 0 && ownScore > DOWNBEAT_SWITCH * phaseScore(scores, mark, ends[i], phase, size)) {
            phase = own;
            switched = true;
        }
        let k = mark + ((phase - mark) % size + size) % size;
        // A count moved here starts a bar on the part's first beat when the
        // stretch before its new count is half a bar or more.
        if (switched && k - mark >= size / 2) starts.push(mark);
        for (; k < ends[i]; k += size) starts.push(k);
    });
    if (!starts.length || starts[0] > 0) starts.unshift(0);
    return starts.filter((k, n) => n === 0 || k > starts[n - 1]);
}

// Bars before beat `first`, `size` beats each, back to a pickup from beat 0.
function everyBar(first, size) {
    const starts = [];
    for (let k = first - size; k > 0; k -= size) starts.push(k);
    if (first > 0) starts.push(0);
    return starts.reverse();
}

// The click's beats per quarter note of the tab: 1 when the click counts its
// quarters, 2/3 for a dotted-quarter pulse in 6/8, 1/2 for a tab written at
// double time (one at 235 BPM, the song at 126): the
// median over the bars lined up, or null.
function tabBeatsPerQuarter(beats, tab) {
    const marks = tab.lines.map(line => nearbyBeat(beats, line));
    const ratios = [];
    marks.forEach((mark, i) => {
        const quarters = tab.quarters[Math.min(i, tab.quarters.length - 1)];
        if (i + 1 < marks.length && mark !== null && marks[i + 1] !== null) ratios.push((marks[i + 1] - mark) / quarters);
    });
    if (!ratios.length) return null;
    ratios.sort((a, b) => a - b);
    return ratios[Math.floor(ratios.length / 2)];
}

function tabBarStarts(beats, tab) {
    const marks = tab.lines.map(line => nearbyBeat(beats, line));
    const quarters = (i) => tab.quarters[Math.min(i, tab.quarters.length - 1)];
    const ratio = tabBeatsPerQuarter(beats, tab);
    if (!ratio) return [];
    const size = (i) => Math.max(1, Math.round(quarters(i) * ratio));
    // Whether the next lines fall where bar `i` starting on beat `beat` puts them.
    const agrees = (i, beat) => {
        let at = beat;
        let seen = 0;
        for (let j = i + 1; j < marks.length && seen < TAB_PHASE_AGREE; j++) {
            at += size(j - 1);
            if (marks[j] === null) continue;
            if (marks[j] !== at) return false;
            seen += 1;
        }
        return seen > 0;
    };
    // Each tab bar as long as its time signature says, one after the other;
    // a line off the count moves it (both ways) only when the lines after
    // it agree, and a bar it leaves under half its length goes to the one before.
    const starts = [];
    let at = null;  // where the next bar starts
    marks.forEach((beat, i) => {
        if (at === null) {
            if (beat === null) return;
            starts.push(...everyBar(beat, size(i)));
            at = beat;
        } else if (beat !== null && beat !== at && agrees(i, beat)) {
            while (starts.length && starts[starts.length - 1] >= beat) starts.pop();
            const last = starts[starts.length - 1];
            if (last !== undefined && 2 * (beat - last) < size(Math.max(0, i - 1)) && starts.length > 1) starts.pop();
            // The count fell behind (the tab's bars took twice their beats for a
            // while: Another Time's slow stretch): whole bars fill the gap.
            const step = size(Math.max(0, i - 1));
            if (starts.length) {
                for (let k = starts[starts.length - 1] + step; beat - k >= step / 2; k += step) starts.push(k);
            }
            at = beat;
        }
        if (i < marks.length - 1) {
            starts.push(at);
            at += size(i);
        }
    });
    // Past the tab, on in its last bar's length.
    for (const length = size(marks.length - 1); at !== null && at < beats.length; at += length) starts.push(at);
    return starts.filter((k, n) => k < beats.length && (n === 0 || k > starts[n - 1]));
}

// The slots of a bar: [{first, count, start, end}], `first` its first beat in the bar.
function barSlots(bar, step) {
    const n = bar.beats.length;
    let cuts = [0];
    if (step === 'beat') cuts = bar.beats.map((_, k) => k);
    else if (step === 'half' && n >= 4 && n % 2 === 0) cuts = [0, n / 2];
    return cuts.map((first, i) => {
        const to = i + 1 < cuts.length ? cuts[i + 1] : n;
        return { first, count: to - first, start: bar.beats[first], end: to < n ? bar.beats[to] : bar.end };
    });
}

function chordsAlike(a, b) {
    if (!a || !b) return a === b;
    return a.root === b.root && a.quality === b.quality && (a.bass ?? null) === (b.bass ?? null);
}

// The chord heard longest from `start` to `end`, if it fills SLOT_MIN_SHARE of it.
function chordHeldMost(chords, ends, start, end) {
    let best = null;
    let most = 0;
    for (let i = lowerBound(ends, start + 1e-6); i < chords.length && chords[i].start < end; i++) {
        const heard = Math.min(end, chords[i].end) - Math.max(start, chords[i].start);
        if (heard > most + 1e-9) [best, most] = [chords[i], heard];
    }
    return most >= SLOT_MIN_SHARE * (end - start) ? best : null;
}

// {bars: [{start, end, beats, slots, cells}], starts (the bars'), changes:
// [{start, chord}] where the chord changes, pulse}. A bar's `cells` are its
// slots as the preference cuts it ({first, count, start, end, chord}), the
// sheet's boxes; its `slots` the same with a chord held over joined. `pulse`:
// the song's pulse per beat (PULSES), 2 where a tab counts two quarter notes
// in each beat. Pure: the views call chordGrid(), which feeds it the song's.
const PULSES = [1, 2, 4];
const EMPTY_GRID = { bars: [], starts: [], changes: [], changeStarts: [], pulse: 1 };

// The bars from their first beats: [{start, end, beats}].
function barsFrom(beats, starts) {
    const gaps = beats.slice(1).map((beat, i) => beat - beats[i]).sort((a, b) => a - b);
    const gap = gaps[Math.floor(gaps.length / 2)];
    return starts.map((first, i) => {
        const last = i + 1 < starts.length ? starts[i + 1] : beats.length;
        const times = beats.slice(first, last);
        return { start: times[0], end: last < beats.length ? beats[last] : times[times.length - 1] + gap, beats: times };
    });
}

function buildChordGrid(beats, chords, tab, anchors, step, scores = null) {
    if (beats.length < 2) return EMPTY_GRID;
    const ends = chords.map(c => c.end);
    const bars = barsFrom(beats, barStarts(beats, tab, anchors, scores)).map((bar) => {
        bar.cells = barSlots(bar, step).map(slot => ({ ...slot, chord: chordHeldMost(chords, ends, slot.start, slot.end) }));
        const slots = [];
        for (const cell of bar.cells) {
            const before = slots[slots.length - 1];
            if (before && chordsAlike(before.chord, cell.chord)) Object.assign(before, { count: before.count + cell.count, end: cell.end });
            else slots.push({ ...cell });
        }
        bar.slots = slots;
        return bar;
    });
    const changes = [];
    for (const bar of bars) {
        for (const slot of bar.slots) {
            const last = changes[changes.length - 1];
            if (!last || !chordsAlike(last.chord, slot.chord)) changes.push({ start: slot.start, chord: slot.chord });
        }
    }
    const ratio = tab && tab.lines.length > 1 ? tabBeatsPerQuarter(beats, tab) : null;
    // Two or four quarter notes a beat, closely (a dotted-quarter pulse, 2/3, stays one).
    const per = ratio ? Math.round(1 / ratio) : 1;
    const pulse = PULSES.includes(per) && Math.abs(per * ratio - 1) < 0.2 ? per : 1;
    return { bars, starts: bars.map(b => b.start), changes, changeStarts: changes.map(c => c.start), pulse };
}

const gridCache = { inputs: null, grid: EMPTY_GRID, bars: [] };

// The open song's grid, the same object until what it is made from changes.
function chordGrid() {
    refreshGrid();
    return gridCache.grid;
}

// The open song's bars, with or without chords ([{start, end, beats}]): what
// the click counts its notes in (metronome.js clickTimes).
function songBars() {
    refreshGrid();
    return gridCache.bars;
}

const NO_CHORDS = Object.freeze([]);

function refreshGrid() {
    const chords = chordsOfSong() || NO_CHORDS;
    const beats = player.analysis && player.buffers ? songBeats().beats : [];
    const sections = sectionsOfSong();
    const tab = typeof tabBarLines === 'function' ? tabBarLines() : null;
    const inputs = [chords, beats, sections, tab, chordGridStep(), player.analysis];
    if (sameSource(inputs, gridCache.inputs)) return;
    const anchors = (sections.length ? sections.map(s => s.start) : [beats[0]])
        .map(start => Math.min(beats.length - 1, lowerBound(beats, start - 0.05)));
    const scores = beats.length ? downbeatScores(beats, chords, player.analysis) : null;
    gridCache.inputs = inputs;
    gridCache.grid = chords.length ? buildChordGrid(beats, chords, tab, anchors, inputs[4], scores) : EMPTY_GRID;
    gridCache.bars = gridCache.grid.bars.length ? gridCache.grid.bars
        : (beats.length > 1 ? barsFrom(beats, barStarts(beats, tab, anchors, scores)) : []);
}

// Where a song time falls: {bar, slot, beat} (indices; bar -1 before the
// first bar or past the last, slot and beat -1 with it).
function gridAt(grid, time) {
    const k = lowerBound(grid.starts, time + STEP_EARLY + 1e-9) - 1;
    const bar = grid.bars[k];
    if (!bar || time + STEP_EARLY >= bar.end) return { bar: -1, slot: -1, beat: -1 };
    const beat = Math.max(0, lowerBound(bar.beats, time + STEP_EARLY + 1e-9) - 1);
    const slot = bar.slots.findIndex(s => beat >= s.first && beat < s.first + s.count);
    return { bar: k, slot, beat };
}

// A note every `step` beats of a bar, counted from its first beat:
// [{time, onBeat, slot}], each time between the beats around it; onBeat where
// it falls on a beat (every mark with `allOn`); `slot`, the bar's slot it is
// in (bars without slots: 0). The click's notes (metronome.js) and the pulse's
// marks both come from here.
function noteMarks(bar, step, allOn = false) {
    const n = bar.beats.length;
    const marks = [];
    for (let m = 0; m * step < n - 1e-6; m++) {
        const x = m * step;
        const k = Math.min(n - 1, Math.floor(x + 1e-6));
        const next = k + 1 < n ? bar.beats[k + 1] : bar.end;
        const slot = bar.slots ? bar.slots.findIndex(s => k >= s.first && k < s.first + s.count) : 0;
        marks.push({ time: bar.beats[k] + (next - bar.beats[k]) * Math.max(0, x - k),
            onBeat: allOn || Math.abs(x - Math.round(x)) < 1e-6, slot });
    }
    return marks;
}

// The pulse's marks for a bar: the note chosen (chordPulse), or with Auto the
// song's pulse (`pulse` marks a beat, every one a beat's: a tab at double time
// counts four in a bar of two beats); notes twice as long when the bar would
// draw over PULSE_MAX_STEPS marks.
const PULSE_MAX_STEPS = 16;

function barSteps(bar, spec, pulse = 1) {
    const auto = spec.note === NOTE_AUTO;
    let step = auto ? 1 / pulse : noteBeats(spec);
    while (bar.beats.length / step > PULSE_MAX_STEPS + 1e-9) step *= 2;
    return noteMarks(bar, step, auto);
}

// The marks drawn: a dot per step, a beat's bigger, a gap where a slot starts.
function stepMarks(steps) {
    const marks = createElement('div', 'live__beats');
    marks.append(...steps.map((step, k) => createElement('span', 'live__beat'
        + (step.onBeat ? ' live__beat--on' : '')
        + (k > 0 && step.slot !== steps[k - 1].slot ? ' live__beat--slot' : ''))));
    return marks;
}

// The step playing in a bar's marks: the last one heard, -1 before them.
function stepAt(steps, time) {
    let lit = -1;
    steps.forEach((step, k) => { if (step.time <= time + STEP_EARLY) lit = k; });
    return lit;
}

function lightStep(marks, from, to) {
    if (!marks) return;
    if (marks.children[from]) marks.children[from].classList.remove('is-now');
    if (marks.children[to]) marks.children[to].classList.add('is-now');
}

// --- The chord playing, large, above the sheet ----------------------------------------
//
// The chord sounding (its slot's), big, with its shape; the next three chord
// changes a little smaller; under it the bar playing, a dot per beat (small
// ones between for the subdivision), lit as they go and back to one each bar.

function liveView(box, now, next, beats) {
    return { box, now, next, beats, state: null };
}

const sheetLive = liveView(chordLive, liveNow, liveNext, liveBeats);

function renderLiveChord(time, grid) {
    drawLive(sheetLive, time, grid);
}

function drawLive(view, time, grid) {
    view.box.hidden = grid.bars.length === 0;
    if (!grid.bars.length) return;
    const at = gridAt(grid, time);
    const bar = at.bar >= 0 ? grid.bars[at.bar] : null;
    const slot = bar ? bar.slots[at.slot] : null;
    const key = `${at.bar}:${at.slot}`;
    if (!view.state || view.state.grid !== grid || view.state.key !== key) {
        const sounding = slot ? slot.chord : null;
        const n = lowerBound(grid.changeStarts, time + STEP_EARLY + 1e-9);
        const upcoming = grid.changes.slice(n, n + LIVE_NEXT).map(c => c.chord).filter(Boolean);
        view.now.replaceChildren(liveCard(sounding, 'live__card live__card--now'));
        view.next.replaceChildren(...upcoming.map(c => liveCard(c, 'live__card')));
        const barKept = view.state && view.state.grid === grid && view.state.bar === at.bar;
        const steps = barKept ? view.state.steps : (bar ? barSteps(bar, chordPulse(), grid.pulse) : []);
        if (!barKept) view.beats.replaceChildren(...stepMarks(steps).children);
        view.state = { grid, key, bar: at.bar, steps, lit: barKept ? view.state.lit : -1 };
    }
    const lit = stepAt(view.state.steps, time);
    if (lit !== view.state.lit) {
        lightStep(view.beats, view.state.lit, lit);
        view.state.lit = lit;
    }
}

// --- Under the console ---------------------------------------------------------------
//
// Four cells, a bar each, by pages of two: the top cells are the pair of bars
// being played (the one playing outlined, its beat lit), the bottom ones the
// next pair, which moves up once the top pair is over. A bar with two chords
// shows both, side by side over their beats.

const mini = { source: null, page: -1, cells: [], playing: -1, slot: -1, lit: -1 };

function renderMiniChord(position) {
    const grid = chordGrid();
    if (!grid.bars.length) {
        if (mini.page !== null) drawEmptyMini();
        return;
    }
    const time = chordTimeAt(position);
    const at = gridAt(grid, time);
    const k = at.bar >= 0 ? at.bar : (time < grid.bars[0].start ? 0 : grid.bars.length - 1);
    const page = k - (k % 2);
    const source = sheetSource();
    if (page !== mini.page || !sameSource(source, mini.source)) drawMiniPage(grid, page, source);
    const playing = at.bar >= 0 ? at.bar - page : -1;
    const cell = mini.cells[playing];
    if (playing !== mini.playing || at.slot !== mini.slot) {
        mini.cells.forEach((other, n) => {
            other.box.classList.toggle('is-playing', n === playing);
            other.cards.forEach((card, s) => card.classList.toggle('is-playing', n === playing && s === at.slot && other.cards.length > 1));
        });
        if (mini.cells[mini.playing]) lightStep(mini.cells[mini.playing].marks, mini.lit, -1);
        mini.lit = -1;
        mini.playing = playing;
        mini.slot = at.slot;
    }
    const lit = cell ? stepAt(cell.steps, time) : -1;
    if (cell && lit !== mini.lit) {
        lightStep(cell.marks, mini.lit, lit);
        mini.lit = lit;
    }
}

// No song, or no chords found yet: the four cells, empty.
function drawEmptyMini() {
    Object.assign(mini, { page: null, source: null, playing: -1, slot: -1, lit: -1 });
    renderMiniNote();
    mini.cells = [0, 1, 2, 3].map((k) => {
        const box = createElement('div', 'mini__cell mini__cell--empty' + (k < 2 ? ' mini__cell--now' : ''));
        box.append(createElement('div', 'live__card'));
        return { box, cards: [], steps: [], marks: null };
    });
    miniChord.replaceChildren(...mini.cells.map(cell => cell.box));
}

function drawMiniPage(grid, page, source) {
    Object.assign(mini, { page, source, playing: -1, slot: -1, lit: -1 });
    renderMiniNote();
    const spec = chordPulse();
    mini.cells = [0, 1, 2, 3].map((k) => {
        const bar = grid.bars[page + k] || null;
        const box = createElement('div', 'mini__cell' + (k < 2 ? ' mini__cell--now' : '') + (bar ? '' : ' mini__cell--empty'));
        const slots = createElement('div', 'mini__slots');
        const cards = bar ? bar.slots.map(slot => liveCard(slot.chord, 'live__card')) : [createElement('div', 'live__card')];
        cards.forEach((card, s) => { if (bar) card.style.flexGrow = String(bar.slots[s].count); });
        slots.append(...cards);
        box.append(slots);
        const steps = bar ? barSteps(bar, spec, grid.pulse) : [];
        const marks = bar ? stepMarks(steps) : null;
        if (marks) box.append(marks);
        return { box, cards, steps, marks };
    });
    miniChord.replaceChildren(...mini.cells.map(cell => cell.box));
}

// The pulse's subdivision (AUTO_PULSE the song's pulse, 1 quarter notes,
// 2 eighths, 4 sixteenths), chosen in the preferences and kept in this
// browser: the chords' pulse for every song not given one of its own
// (chordPulse, the button over the chords under the console).
const SUBDIVISION_KEY = 'stem_remover.subdivision';
const AUTO_PULSE = 0;
const SUBDIVISIONS = [AUTO_PULSE, 1, 2, 4];
const SUBDIVISION_NAMES = { 0: 'auto', 1: 'quarter', 2: 'eighth', 4: 'sixteenth' };  // texts' keys
const SUBDIVISION_DEFAULT = AUTO_PULSE;

function beatSubdivision() {
    let stored = null;
    try {
        const text = localStorage.getItem(SUBDIVISION_KEY);
        stored = text === null ? null : Number(text);
    } catch {
        // Blocked storage: the default.
    }
    return SUBDIVISIONS.includes(stored) ? stored : SUBDIVISION_DEFAULT;
}

function setBeatSubdivision(value) {
    if (!SUBDIVISIONS.includes(value)) return;
    try {
        localStorage.setItem(SUBDIVISION_KEY, String(value));
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderSubdivision();
    repaintPulse();
}

// The views redrawn with new marks.
function repaintPulse() {
    sheetLive.state = null;
    mini.page = -1;
    sheet.drawn = null;
    renderMiniNote();
    renderChordSheet();
    if (typeof renderPosition === 'function') renderPosition();
}

// The chords' pulse for the open song: its own (metronome.js "Note values"),
// else the preference's.
const CHORD_PULSE_KEY = 'stem_remover.chord_pulse';
const SUBDIVISION_SPECS = { 0: NOTE_AUTO, 1: 'quarter', 2: 'eighth', 4: 'sixteenth' };

function pulseDefault() {
    return { note: SUBDIVISION_SPECS[beatSubdivision()], mod: '' };
}

function chordPulse() {
    return songNote(CHORD_PULSE_KEY, true, pulseDefault());
}

function setChordPulse(spec) {
    keepSongNote(CHORD_PULSE_KEY, true, spec, pulseDefault());
    repaintPulse();
}

function renderMiniNote() {
    renderNoteButton(miniNote, chordPulse(), 'notes.chords_title');
}

function renderSubdivision() {
    subdivisionChoice.replaceChildren(...SUBDIVISIONS.map(value =>
        new Option(t('prefs.subdivision_' + SUBDIVISION_NAMES[value]), String(value))));
    subdivisionChoice.value = String(beatSubdivision());
}

// --- Capo --------------------------------------------------------------------------
//
// With a capo on fret n, a chord is played with the shape n semitones below
// it: B with the capo on 2 is an A shape. The sheet suggests the capo that
// lets the song be played with open shapes for longest (OPEN_SHAPES), and,
// once one is chosen (per song, in this browser), names and draws the shapes
// to play, each with the chord it sounds as. Elsewhere chords stay as heard.

const CAPO_KEY = 'stem_remover.capo';
const CAPO_MAX = 7;
const CAPO_GAIN = 0.15;  // suggest a capo only if it adds this share of open-shape time

function readCapos() {
    const data = readStored(localStorage, CAPO_KEY);
    const capos = {};
    if (!data || typeof data !== 'object' || Array.isArray(data)) return capos;
    for (const [song, fret] of Object.entries(data).slice(-PART_NAMES_SONGS)) {
        if (PART_SONG_KEY.test(song) && Number.isInteger(fret) && fret >= 1 && fret <= CAPO_MAX) capos[song] = fret;
    }
    return capos;
}

// The capo chosen for the open song: 0 for none.
function songCapo() {
    return player.key === null ? 0 : (readCapos()[player.key] || 0);
}

function setSongCapo(fret) {
    if (player.key === null || !Number.isInteger(fret) || fret < 0 || fret > CAPO_MAX) return;
    const capos = readCapos();
    delete capos[player.key];
    if (fret) capos[player.key] = fret;
    try {
        localStorage.setItem(CAPO_KEY, JSON.stringify(capos));
    } catch {
        // Not kept: the capo lasts until the page is left.
    }
    sheet.drawn = null;  // redraw with the shapes
    renderChordSheet();
}

// The root of the shape played for a chord (as heard), with the song's capo.
function shapeRoot(chord, capo = songCapo()) {
    return (heardRoot(chord) - capo + 12) % 12;
}

function shapeName(chord) {
    return chordLabel(chord, shapeRoot(chord), heardRoot(chord) - chord.root - songCapo());
}

// {fret, open, without}: the capo that plays the song with open shapes for
// longest (the lower one on a tie), the share of its time they cover, and
// the share without a capo; fret 0 when a capo gains too little.
function suggestCapo(chords) {
    const total = chords.reduce((sum, c) => sum + (c.end - c.start), 0);
    if (!total) return { fret: 0, open: 0, without: 0 };
    const openShare = (capo) => chords.reduce((sum, c) =>
        sum + (OPEN_SHAPES[`${c.quality}:${shapeRoot(c, capo)}`] ? c.end - c.start : 0), 0) / total;
    const without = openShare(0);
    let fret = 0;
    let open = without;
    for (let capo = 1; capo <= CAPO_MAX; capo++) {
        const share = openShare(capo);
        if (share > open + 1e-9) [fret, open] = [capo, share];
    }
    return open - without >= CAPO_GAIN ? { fret, open, without } : { fret: 0, open: without, without };
}

function renderCapo() {
    const chords = chordsOfSong();
    capoRow.hidden = chords.length === 0;
    if (!chords.length) return;
    chordSource.textContent = t(chordsFromTab() ? 'sheet.source_tab' : 'sheet.source_audio');
    const suggestion = suggestCapo(chords);
    const chosen = songCapo();
    capoSelect.replaceChildren(...Array.from({ length: CAPO_MAX + 1 }, (_, fret) => {
        const label = fret === 0 ? t('sheet.capo_none') : t('sheet.capo_fret', { fret });
        return new Option(fret && fret === suggestion.fret ? t('sheet.capo_suggested', { label }) : label, String(fret));
    }));
    capoSelect.value = String(chosen);
    capoHint.textContent = suggestion.fret && suggestion.fret !== chosen
        ? t('sheet.capo_hint', { fret: suggestion.fret, open: Math.round(suggestion.open * 100),
            without: Math.round(suggestion.without * 100) })
        : '';
}
