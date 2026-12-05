'use strict';
// --- Tabs ----------------------------------------------------------------------
// The song open in the preview can have a Guitar Pro tab (imported per song,
// stored by the server as is). alphaTab (vendored) reads it and draws the tab
// with its rhythm; the cursor follows the preview bar by bar: alphaTab plays
// nothing, it is told where the song is ("external media" mode).
//
// Time: the tab is lined up with the song by the pitch classes sounding in
// both (alignTab: chroma on a fixed time grid, dynamic time warping), and every
// bar played gets a sync point: the song time where it starts. Without the
// song's chroma, or when nothing lines up, bar 1 starts at the first
// detected beat and the tempo is the tab's. Either way the user can move it
// by whole beats (`nudge_beats`, saved per song). Song time is the original
// song's (100% tempo): the preview's position times the tempo it was rendered
// at, so a tempo change heard live moves the cursor slower, not elsewhere.
//
// Until the user picks a track for a song, the one shown is the one that
// sounds most like its stem (guitar or bass), once the tab is lined up.
//
// A song without a tab looks for one in the user's tab folder (server
// tab_folder.py, matched by name): a sure match is imported at once, else
// the best few are offered.
//
// Two tracks can be shown side by side (split view): each side is its own
// alphaTab view of the same score, given the same time.
//
// Dragging across beats marks them (alphaTab's playback range): that stretch
// becomes the preview's loop, on, as if marked on the waveform.
//
// Loaded before app.js and its parts (app/); uses their globals (player, postApi, seek, t...) only
// from functions called after the page is set up.

const TAB_FORMATS = ['gp3', 'gp4', 'gp5', 'gpx', 'gp'];
const TAB_BARS_PER_ROW = 4;      // at most: 4 rows of 4, about 16 bars in view
const TAB_BAR_WIDTH = 230;       // px a bar needs to stay readable: fewer per row when narrower
const TAB_CLICK_SEEK_MS = 1000;  // a seek alphaTab asks for this soon after a click is the user's
const TAB_MAX_NUDGE = 64;        // beats, as the server allows
const TAB_MAX_ANCHORS = 32;      // places put in sync by hand, as the server allows
const TAB_ANCHOR_NEAR_MS = 1500; // a new anchor this close to one replaces it
// Alignment: a step that is not one frame each costs this on top. A tab lines
// up when its best transposition fits clearly better than others do (its
// cost at most this share of theirs): another song's tab fits all as badly.
const TAB_STEP_COST = 0.05;
const TAB_MAX_CONTRAST = 0.75;
// How well a tab fits its song, measured (2026-11-19) on 46 tabs against their
// own songs and against 138 other songs' harmony (a tab of another song or
// version): the contrast alone let 62 of those 138 line up. The alignment's
// cost per frame (right tabs at most 0.187) rejects 13 more, and of those left
// a fit score of 4 x cost + contrast - 0.5 x the track's match with its stem
// over TAB_DOUBTFUL calls 43 of 49 wrong ones doubtful, and 7 of 46 right ones.
const TAB_MAX_COST = 0.19;
const TAB_DOUBTFUL = 1.1;
const TAB_TRY = 4;             // folder matches tried against the audio before importing one
const TAB_PICK_MARGIN = 0.05;  // the best fit must beat the next by this to be imported unasked
// ...and match the name nearly as well as the best named: the audio picks among
// editions of the song, never overrules the name (it preferred another band's
// version of the same title, named 0.75 against 1.00).
const TAB_PICK_NAME_SLACK = 0.15;
const TAB_TEMPO_OFF = 1.6;  // a tab this many times longer (or shorter) than the song: half (double) tempo
const TAB_MAX_ALIGN_CELLS = 4e6;  // tab frames x song frames (coarser beyond)
const TAB_TICKS_PER_QUARTER = 960;  // alphaTab's MIDI ticks
const TAB_RANGE_SNAP_TICKS = TAB_TICKS_PER_QUARTER / 8;  // a 32nd note
// The sheet's colours: dark like the rest of the window, or paper. alphaTab
// paints the music itself (these), tabs.css the sheet behind it.
const TAB_THEME_KEY = 'stem_remover.tab_theme';
const TAB_NUMBER_FONT = 'bold 15px Arial';  // fret numbers: alphaTab's 14px plain is thin on a screen
// The sheet's looks: alphaTab paints the music in these colours, tabs.css the
// sheet behind it (.tabs[data-theme]). Black read poorly; these are softer.
const TAB_THEMES = {
    theme: null,  // the page theme's colours (themeTabColours), read when drawn
    sepia: {  // warm cream, dark brown ink: easy on the eyes for a long time
        mainGlyphColor: '#2e2418', secondaryGlyphColor: 'rgba(46, 36, 24, 0.6)',
        staffLineColor: '#a8957a', barSeparatorColor: '#5a4a36', barNumberColor: '#b04a2e',
        scoreInfoColor: '#2e2418',
    },
    grey: {  // soft grey, near-black ink: no glare, still high contrast
        mainGlyphColor: '#18191c', secondaryGlyphColor: 'rgba(24, 25, 28, 0.6)',
        staffLineColor: '#8a8b90', barSeparatorColor: '#45464b', barNumberColor: '#b0302a',
        scoreInfoColor: '#18191c',
    },
    slate: {  // blue-grey, cream ink: dim like the window, not black
        mainGlyphColor: '#f3efe4', secondaryGlyphColor: 'rgba(243, 239, 228, 0.75)',
        staffLineColor: '#8d9bab', barSeparatorColor: '#c9d2dc', barNumberColor: '#ffb49c',
        scoreInfoColor: '#f3efe4',
    },
    paper: {  // white, as printed
        mainGlyphColor: '#000000', secondaryGlyphColor: 'rgba(0, 0, 0, 0.4)',
        staffLineColor: '#a5a5a5', barSeparatorColor: '#222211', barNumberColor: '#c80000',
        scoreInfoColor: '#000000',
    },
    // Three looks made for long reading (2026-11-23: the eye tires on some):
    // no pure black or white, the ink near 10:1 against its sheet (not 21:1), the staff
    // lines well under the numbers so the eye goes to the notes, bar lines between the two,
    // and the sheet a gentle gradient that stays put while the tab scrolls (tabs.css).
    parchment: {  // warm parchment, a vignette, sepia-brown ink
        mainGlyphColor: '#3a2e22', secondaryGlyphColor: 'rgba(58, 46, 34, 0.55)',
        staffLineColor: '#c9b898', barSeparatorColor: '#8c7656', barNumberColor: '#a65a3a',
        scoreInfoColor: '#3a2e22',
    },
    midnight: {  // deep blue-grey, warm off-white numbers, amber accents
        mainGlyphColor: '#e6e0d4', secondaryGlyphColor: 'rgba(230, 224, 212, 0.6)',
        staffLineColor: '#4b5564', barSeparatorColor: '#7d8898', barNumberColor: '#e3a877',
        scoreInfoColor: '#e6e0d4',
    },
    sage: {  // soft green-grey, forest ink: green sits easiest on the eye
        mainGlyphColor: '#22302a', secondaryGlyphColor: 'rgba(34, 48, 42, 0.55)',
        staffLineColor: '#a3b5a0', barSeparatorColor: '#566b5e', barNumberColor: '#b0573f',
        scoreInfoColor: '#22302a',
    },
};
const TAB_THEME_DEFAULT = 'theme';

const tabs = {
    key: null,         // the song whose tab is shown (the preview's)
    seq: 0,            // loads still in flight for another song are ignored
    settings: null,    // {source, ext, track, nudge_beats}; null: no tab
    score: null,       // alphaTab's model of the file
    track: null,       // index of the track drawn (on the left, or alone)
    second: null,      // index of the track drawn beside it, or null: one only
    instrument: 'guitar',  // the shown track's: whose stem picks a track (pickTrackByStem)
    sync: null,        // {score, analysis, points, cost}: the last alignment
    rangeLoop: null,   // {start, end}: the stretch marked (player.loop) from beats marked on the tab
    rangeTicks: null,  // {startTick, endTick}: those beats, as alphaTab gave them
    panes: [],         // per side: its alphaTab view (tabPane), reused for every song
    shown: true,       // the tab view sits beside the console (the default view)
    status: null,      // {text, error} under the toolbar
    folder: null,      // {folder, files, found}: the tab folder, once asked
    folderOpen: false, // its row is shown
    chordsOff: false,  // chord names hidden, when storage can't say so
    theme: null,       // 'dark' or 'paper', read when first needed
    suggestions: [],   // [{id, name, title, artist, score}] for the open song
    phaseOff: false,   // bar lines as the alignment put them (barPhase skipped): for measuring
    lyricsSide: null,  // Dos pistas with the lyrics on one side (0 left, 1 right): `second` is then null
    lyricGuide: null,  // {score, lines, pairs, pending}: the tab's lyrics as sung ("Lining up by the tab's lyrics")
    zooms: null,       // per side, when storage can't keep them
    transposed: null,  // {score, semitones, shown, unplaced}: the copy drawn transposed (shownScore)
    transposeFallback: null,  // {key, semitones} when storage can't keep the transposition
    tuningsFallback: null,    // {key, tunings} when storage can't keep the tunings ("Tuning")
    tuningTrack: null,        // the track the Afinación dialog edits
    bassStringsFallback: undefined,  // the preferences' bass strings when storage can't keep them
};

// One side of the view. Its alphaTab view is made the first time it draws and
// never destroyed; `output` is its external-media output, once ready.
function tabPane(sheet, scroll) {
    return { sheet, scroll, api: null, output: null, drawn: null, clickedAt: -Infinity };
}

function tabElement(id) {
    return document.getElementById(id);
}

function initTabs() {
    tabs.panes = [tabPane('tabSheet', 'tabScroll'), tabPane('tabSheet2', 'tabScroll2')];
    tabElement('tabViewBtn').addEventListener('click', () => showTabView(!tabs.shown));
    tabElement('tabTrack').addEventListener('change', (event) => {
        if (event.target.value === TAB_LYRICS) lyricsOnSide('main');
        else chooseTrack(Number(event.target.value));
    });
    tabElement('tabPrev').addEventListener('click', () => stepTrack(-1));
    tabElement('tabNext').addEventListener('click', () => stepTrack(1));
    tabElement('tabMode').addEventListener('change', (event) => setTabMode(event.target.value));
    tabElement('tabChords').addEventListener('click', toggleTabChords);
    tabElement('tabAnchorsClear').addEventListener('click', clearAnchors);
    tabElement('tabNoticeToggle').addEventListener('click', toggleTabNotice);
    tabElement('tabTheme').addEventListener('change', (event) => setTabTheme(event.target.value));
    tabElement('tabLine').addEventListener('change', (event) => setTabFlag(TAB_LINE_KEY, event.target.checked));
    tabElement('tabPulse').addEventListener('change', (event) => setTabFlag(TAB_PULSE_KEY, event.target.checked));
    tabElement('tabPulseSize').addEventListener('change', (event) => {
        if (TAB_PULSE_SIZES.includes(event.target.value)) setTabPulseLook(TAB_PULSE_SIZE_KEY, event.target.value);
    });
    tabElement('tabPulseOpacity').addEventListener('input', (event) => {
        const value = Number(event.target.value);
        if (Number.isFinite(value) && value >= 10 && value <= 100) setTabPulseLook(TAB_PULSE_OPACITY_KEY, Math.round(value));
    });
    tabElement('tabBassStrings').addEventListener('change', (event) => {
        const value = event.target.value;
        setTabBassStrings(/^\d$/.test(value) ? Number(value) : null);
    });
    tabElement('tabSectionsFrom').addEventListener('change', (event) => {
        setTabFlag(TAB_SECTIONS_FROM_KEY, event.target.checked);
        tabPartsChanged();
    });
    tabElement('tabBeatsFrom').addEventListener('change', (event) => {
        setTabFlag(TAB_BEATS_FROM_KEY, event.target.checked);
        if (typeof renderMetronome === 'function') renderMetronome();
        if (typeof renderPosition === 'function') renderPosition();
    });
    tabElement('tabChordsFrom').addEventListener('change', (event) => {
        setTabFlag(TAB_CHORDS_FROM_KEY, event.target.checked);
        if (typeof renderPosition === 'function') renderPosition();
    });
    tabElement('tabTrack2').addEventListener('change', (event) => {
        if (event.target.value === TAB_LYRICS) lyricsOnSide('second');
        else chooseSecond(Number(event.target.value));
    });
    tabs.lyricsSide = keptLyricsSide();
    tabs.panes.forEach((pane, side) => {
        const suffix = side ? '2' : '';
        tabElement('tabZoom' + suffix + 'Smaller').addEventListener('click', () => zoomTab(side, -1));
        tabElement('tabZoom' + suffix + 'Larger').addEventListener('click', () => zoomTab(side, 1));
    });
    tabElement('tabBarBack').addEventListener('click', () => nudgeTab(-4));
    tabElement('tabBeatBack').addEventListener('click', () => nudgeTab(-1));
    tabElement('tabBeatFwd').addEventListener('click', () => nudgeTab(1));
    tabElement('tabBarFwd').addEventListener('click', () => nudgeTab(4));
    tabElement('tabTransposeDown').addEventListener('click', () => setTabTranspose(tabTranspose() - 1));
    tabElement('tabTransposeUp').addEventListener('click', () => setTabTranspose(tabTranspose() + 1));
    tabElement('tabTransposeReset').addEventListener('click', () => setTabTranspose(0));
    initTuningDialog();
    tabElement('tabImport').addEventListener('click', () => tabElement('tabFile').click());
    tabElement('tabChoose').addEventListener('click', chooseAnotherTab);
    tabElement('tabInboxCheck').addEventListener('click', checkTabInbox);
    tabElement('tabFile').addEventListener('change', (event) => {
        const file = event.target.files && event.target.files[0];
        event.target.value = '';  // the same file again is a new choice
        if (file) importTab(file);
    });
    tabElement('tabDelete').addEventListener('click', deleteTab);
    // The "more" menu closes on a pick or a click elsewhere.
    const more = tabElement('tabMore');
    document.addEventListener('click', (event) => {
        if (more.open && !(event.target instanceof Node && more.contains(event.target))) more.open = false;
    });
    for (const id of ['tabFolderBtn', 'tabDelete']) {
        tabElement(id).addEventListener('click', () => { more.open = false; });
    }
    tabElement('tabFolderBtn').addEventListener('click', () => {
        tabs.folderOpen = !tabs.folderOpen;
        renderTabs();
        if (tabs.folderOpen) tabElement('tabFolderPath').focus();
    });
    tabElement('tabFolderSave').addEventListener('click', () => saveTabFolder(tabElement('tabFolderPath').value.trim()));
    tabElement('tabFolderPath').addEventListener('keydown', (event) => {
        if (event.key === 'Enter') saveTabFolder(event.target.value.trim());
    });
    tabElement('tabFolderForget').addEventListener('click', () => saveTabFolder(null));
    loadTabFolder();
    // The view's width changes with the window: the bars per row follow it.
    if (typeof ResizeObserver === 'function') new ResizeObserver(() => drawTab()).observe(tabElement('tabView'));
    // alphaTab asks to seek when a beat is clicked, but also on its own (on
    // load): only a seek right after a click moves the song.
    for (const pane of tabs.panes) {
        tabElement(pane.sheet).addEventListener('pointerdown', (event) => {
            pane.clickedAt = performance.now();
            setSideOpen(false);  // reading the tab: the search drawer gets out of the way
            // Shift+click marks from here: where from is taken before alphaTab drops its range.
            pane.shiftDown = event.shiftKey && event.button === 0;
            pane.shiftFrom = pane.shiftDown ? tabShiftFrom(pane) : null;
        }, true);
        // No browser menu: the right button puts a beat in sync, armed while held
        // down on it, at the moment it is let go (armAnchor).
        tabElement(pane.sheet).addEventListener('contextmenu', (event) => event.preventDefault());
        tabElement(pane.sheet).addEventListener('mousedown', (event) => {
            if (event.button === 2) armTabAnchor(pane, event);
        });
    }
    renderTabs();
}

function showTabView(shown) {
    tabs.shown = shown;
    // One view at a time beside the console: without the tab, the chord sheet (app/sheet.js).
    if (shown && sheet.shown) showChordSheet(false);
    if (shown && typeof lyricsView !== 'undefined' && lyricsView.shown) showLyrics(false);
    renderTabs();
    drawTab();
    if (!shown && !sheet.shown && !(typeof lyricsView !== 'undefined' && lyricsView.shown)) showChordSheet(true);
}

// --- The song's tab ---------------------------------------------------------

// The song's tab, if it has one; with `after`, read once that promise settles.
function openTabs(key, after) {
    tabs.choosing = false;
    tabs.key = key;
    tabs.seq += 1;
    tabs.settings = null;
    tabs.score = null;
    tabs.track = null;
    tabs.second = null;
    tabs.transposed = null;
    tabs.suggestions = [];
    setTabStatus(null);
    renderTabs();
    if (!after) {
        loadTab();
        return;
    }
    const seq = tabs.seq;
    after.then(() => {
        if (seq === tabs.seq) loadTab();
    });
}

function closeTabs() {
    tabs.key = null;
    tabs.seq += 1;
    tabs.settings = null;
    tabs.score = null;
    tabs.track = null;
    tabs.second = null;
    tabs.transposed = null;
    tabs.suggestions = [];
    setTabStatus(null);
    renderTabs();
}

function tabUrl(key, path = '') {
    return `/api/tabs/${encodeURIComponent(key)}${path}`;
}

async function loadTab() {
    const seq = tabs.seq;
    const key = tabs.key;
    if (key === null) return;
    setTabStatus({ text: t('tabs.loading') });
    try {
        const response = await fetch(tabUrl(key));
        if (seq !== tabs.seq) return;
        if (response.status === 404) {
            setTabStatus(null);
            renderTabs();
            findTabInFolder(key, seq);
            return;
        }
        if (!response.ok) throw new Error('tab settings ' + response.status);
        const settings = cleanTabSettings(await response.json());
        const file = await fetch(tabUrl(key, '/file'));
        if (!file.ok) throw new Error('tab file ' + file.status);
        const bytes = new Uint8Array(await file.arrayBuffer());
        if (seq !== tabs.seq) return;
        tabs.settings = settings;
        showTabFile(bytes);
    } catch {
        if (seq === tabs.seq) setTabStatus({ text: t('tabs.load_failed'), error: true });
    }
}

// The server's answer, never trusted: indexes or null, a bounded nudge.
function cleanTabSettings(data) {
    const value = data && typeof data === 'object' ? data : {};
    const index = (v) => Number.isInteger(v) && v >= 0 ? v : null;
    const track = index(value.track);
    const second = index(value.second_track);
    const nudge = Number.isInteger(value.nudge_beats)
        ? Math.max(-TAB_MAX_NUDGE, Math.min(TAB_MAX_NUDGE, value.nudge_beats)) : 0;
    const ext = TAB_FORMATS.includes(value.ext) ? value.ext : null;
    const source = value.source === 'folder' ? 'folder' : 'import';
    const finite = (v, max) => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= max;
    const anchors = Array.isArray(value.anchors) ? value.anchors.slice(0, TAB_MAX_ANCHORS)
        .filter(a => Array.isArray(a) && a.length === 2 && finite(a[0], 1e8) && finite(a[1], 1e5)) : [];
    return { source, ext, track, second_track: second, nudge_beats: nudge, anchors };
}

function showTabFile(bytes) {
    let score;
    try {
        score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(bytes);
    } catch {
        tabs.score = null;
        setTabStatus({ text: t('tabs.unreadable'), error: true });
        return;
    }
    tabs.score = score;
    const saved = tabs.settings.track;
    const track = saved !== null && saved < score.tracks.length && isStringedTrack(score.tracks[saved])
        ? saved : firstTrack(score, tabs.instrument) ?? firstTrack(score, otherInstrument(tabs.instrument));
    if (track === null || track === undefined) {
        setTabStatus({ text: t('tabs.no_tracks'), error: true });
        return;
    }
    tabs.track = track;
    tabs.second = tabs.lyricsSide === null ? validSecond(score, tabs.settings.second_track, track) : null;
    tabs.instrument = trackInstrument(score.tracks[track]);
    setTabStatus(null);
    for (const pane of tabs.panes) pane.drawn = null;
    renderTabs();
    drawTab();
    alignTabIfDue();
}

// alphaTab measures with a canvas: it draws only into a visible container,
// so a tab loaded while the console is shown waits for the tab view (and the
// right side, for the split view).
// As many bars per row as fit one pane (split: half the view), 1 to 4.
function tabBarsPerRow(side = 0) {
    const split = tabs.second !== null || tabs.lyricsSide !== null;
    const width = tabElement('tabView').clientWidth / (split ? 2 : 1);
    return Math.max(1, Math.min(TAB_BARS_PER_ROW, Math.floor(width / (TAB_BAR_WIDTH * tabScale(side)))));
}

function drawTab() {
    if (!tabs.shown || !tabs.score || tabs.track === null) return;
    const score = shownScore();
    [tabs.track, tabs.second].forEach((track, side) => {
        const pane = tabs.panes[side];
        if (track === null) return;
        const bars = tabBarsPerRow(side);
        const scale = tabScale(side);
        const drawn = pane.drawn;
        if (drawn && drawn.score === score && drawn.track === track && drawn.bars === bars
            && drawn.scale === scale) return;
        // One drawing at a time: alphaTab 1.9 keeps the pieces of a drawing it
        // was still making under the next one (a tab whose track was picked
        // by its stem right after loading showed two tracks, and the first
        // one's title, on top of each other). The next waits for this one.
        if (pane.rendering) {
            pane.redraw = true;
            return;
        }
        const api = tabsApi(pane);
        pane.rendering = true;
        if (drawn && drawn.score === score && drawn.bars === bars && drawn.scale === scale) {
            api.renderTracks([score.tracks[track]]);
        } else {
            if (api.settings.display.barsPerRow !== bars || api.settings.display.scale !== scale) {
                api.settings.display.barsPerRow = bars;
                api.settings.display.scale = scale;
                // alphaTab fits the bars to the width at any scale but centres the
                // score's title on the unscaled one: larger, the title ran off the
                // side. Resized, the header goes (the toolbar names the song).
                for (const name of TAB_HEADER) {
                    api.settings.notation.elements.set(alphaTab.NotationElement[name], scale === 1);
                }
                api.updateSettings();
            }
            // The look is read fresh for every full drawing: a colour read before the page
            // theme was set (on a first load) would stay in the score.
            api.settings.fillFromJson({ display: { resources: tabResources(tabTheme()) } });
            api.updateSettings();
            api.renderScore(score, [track]);
        }
        pane.drawn = { score, track, bars, scale };
    });
    followTab();
}

// --- Transposing what is drawn -------------------------------------------------
//
// As Guitar Pro's own transpose: every stringed track's notes move by whole
// semitones and are drawn where they are then played (to play the song a
// semitone lower, -1). Only the drawing: `tabs.score` stays as written, since
// the alignment, the tab's chords and parts read its pitches; the views draw a
// copy (`shownScore`) carrying the same sync points. Chord names and diagrams
// written in the file move too; the chords laid over the tab are the song's,
// named as heard, as everywhere else. Per song, in this browser (like the capo).

const TAB_TRANSPOSE_KEY = 'stem_remover.tab_transpose';
const TAB_TRANSPOSE_MAX = 12;   // semitones either way
const TAB_TRANSPOSE_SONGS = 300;  // songs remembered; the one set longest ago goes first
const TAB_TRANSPOSE_SONG = /^[A-Za-z0-9_-]{1,100}$/;
const TAB_MAX_FRET = 24;
const TAB_SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const TAB_FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];

// {song key: semitones} kept in this browser, never trusted.
function readTabTransposes() {
    const kept = {};
    let data = null;
    try {
        data = JSON.parse(localStorage.getItem(TAB_TRANSPOSE_KEY) || 'null');
    } catch {
        data = null;
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) return kept;
    for (const [song, shift] of Object.entries(data).slice(-TAB_TRANSPOSE_SONGS)) {
        if (TAB_TRANSPOSE_SONG.test(song) && Number.isInteger(shift) && shift !== 0
            && Math.abs(shift) <= TAB_TRANSPOSE_MAX) kept[song] = shift;
    }
    return kept;
}

// The open song's transposition (0: as written). `tabs.transposeFallback` holds
// it when storage can't.
function tabTranspose() {
    if (tabs.key === null) return 0;
    if (tabs.transposeFallback && tabs.transposeFallback.key === tabs.key) return tabs.transposeFallback.semitones;
    return readTabTransposes()[tabs.key] || 0;
}

function setTabTranspose(semitones) {
    const key = tabs.key;
    if (key === null || !TAB_TRANSPOSE_SONG.test(key) || !Number.isInteger(semitones)) return;
    const shift = Math.max(-TAB_TRANSPOSE_MAX, Math.min(TAB_TRANSPOSE_MAX, semitones));
    if (shift === tabTranspose()) return;
    const kept = readTabTransposes();
    delete kept[key];  // set again: last, the newest
    if (shift) kept[key] = shift;
    tabs.transposeFallback = null;
    try {
        localStorage.setItem(TAB_TRANSPOSE_KEY, JSON.stringify(kept));
    } catch {
        tabs.transposeFallback = { key, semitones: shift };  // kept until the page is left
    }
    renderTabs();
    drawTab();
}

// The bar's − value + group; the value goes back to the tab as written.
function renderTabTranspose(usable) {
    const shift = usable ? tabTranspose() : 0;
    tabElement('tabTransposeDown').disabled = !usable || shift <= -TAB_TRANSPOSE_MAX;
    tabElement('tabTransposeUp').disabled = !usable || shift >= TAB_TRANSPOSE_MAX;
    const reset = tabElement('tabTransposeReset');
    reset.disabled = !usable || shift === 0;
    reset.textContent = t('tabs.transpose_value', { semitones: shift });
    reset.classList.toggle('is-on', shift !== 0);
    const made = tabs.transposed;
    const unplaced = shift && made && made.score === tabs.score && made.semitones === shift ? made.unplaced : 0;
    reset.title = shift ? t('tabs.transpose_reset', { unplaced }) : t('tabs.transpose_title');
    renderTabTuningButton(usable);
}

// --- Tuning --------------------------------------------------------------------
//
// Each stringed track can be drawn for another instrument and tuning: a guitar or
// a bass (as the file says, or chosen), 4 to 8 strings, any tuning (presets, or
// string by string). The notes keep their pitch (and the song's transposition is
// added): each written string goes to the new string of the same name (counted
// from the highest, `tuningOffset`), and a note that can't stay there takes the
// nearest free string that has it, as the transposition places them. So with 7
// strings a semitone down the open low E is the B string's 4th fret, not an octave
// up; a guitar in Eb shows an E-standard tab one fret up (and, transposed -1, as
// written). Only the drawing, per song and track in this browser, as the
// transposition; the preferences give every bass a number of strings.

const TAB_TUNINGS_KEY = 'stem_remover.tab_tunings';   // {song: {track: {instrument, tuning}}}
const TAB_STRINGS_KEY = 'stem_remover.tab_strings';   // before: {song: {track: strings}}, still read
const TAB_STRINGS_SONGS = 300;
const TAB_STRINGS_MAX = 10;
const TAB_STRINGS_TRACK = /^\d{1,3}$/;
const TAB_PITCH_MIN = 12;   // C0: the lowest open string a tuning may have
const TAB_PITCH_MAX = 96;   // C7
const TAB_INSTRUMENTS = ['guitar', 'bass'];
const TAB_STRING_COUNTS = { guitar: [6, 7, 8], bass: [4, 5, 6] };
const TAB_NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'G#', 'A', 'Bb', 'B'];
// Presets, highest string first (MIDI; E4 = 64). `kind` and `note` name them
// (tabs.tuning_<kind>): the standard and drop ones by their lowest string.
const TAB_TUNING_PRESETS = [
    ['guitar', 'standard', 'E', [64, 59, 55, 50, 45, 40]],
    ['guitar', 'standard', 'Eb', [63, 58, 54, 49, 44, 39]],
    ['guitar', 'standard', 'D', [62, 57, 53, 48, 43, 38]],
    ['guitar', 'standard', 'C#', [61, 56, 52, 47, 42, 37]],
    ['guitar', 'standard', 'C', [60, 55, 51, 46, 41, 36]],
    ['guitar', 'standard', 'B', [59, 54, 50, 45, 40, 35]],
    ['guitar', 'drop', 'D', [64, 59, 55, 50, 45, 38]],
    ['guitar', 'drop', 'C#', [63, 58, 54, 49, 44, 37]],
    ['guitar', 'drop', 'C', [62, 57, 53, 48, 43, 36]],
    ['guitar', 'drop', 'B', [61, 56, 52, 47, 42, 35]],
    ['guitar', 'drop', 'A', [59, 54, 50, 45, 40, 33]],
    ['guitar', 'double_drop', 'D', [62, 59, 55, 50, 45, 38]],
    ['guitar', 'dadgad', '', [62, 57, 55, 50, 45, 38]],
    ['guitar', 'open', 'D', [62, 57, 54, 50, 45, 38]],
    ['guitar', 'open', 'G', [62, 59, 55, 50, 43, 38]],
    ['guitar', 'open', 'E', [64, 59, 56, 52, 47, 40]],
    ['guitar', 'open', 'C', [64, 60, 55, 48, 43, 36]],
    ['guitar', 'open', 'A', [64, 61, 57, 52, 45, 40]],
    ['guitar', 'standard', 'B', [64, 59, 55, 50, 45, 40, 35]],
    ['guitar', 'standard', 'A', [62, 57, 53, 48, 43, 38, 33]],
    ['guitar', 'drop', 'A', [64, 59, 55, 50, 45, 40, 33]],
    ['guitar', 'drop', 'G#', [63, 58, 54, 49, 44, 39, 32]],
    ['guitar', 'standard', 'F#', [64, 59, 55, 50, 45, 40, 35, 30]],
    ['guitar', 'drop', 'E', [64, 59, 55, 50, 45, 40, 35, 28]],
    ['bass', 'standard', 'E', [43, 38, 33, 28]],
    ['bass', 'standard', 'Eb', [42, 37, 32, 27]],
    ['bass', 'standard', 'D', [41, 36, 31, 26]],
    ['bass', 'standard', 'C', [39, 34, 29, 24]],
    ['bass', 'drop', 'D', [43, 38, 33, 26]],
    ['bass', 'drop', 'C', [41, 36, 31, 24]],
    ['bass', 'drop', 'B', [40, 35, 30, 23]],
    ['bass', 'standard', 'B', [43, 38, 33, 28, 23]],
    ['bass', 'high', 'C', [48, 43, 38, 33, 28]],
    ['bass', 'standard', 'Bb', [42, 37, 32, 27, 22]],
    ['bass', 'drop', 'A', [43, 38, 33, 28, 21]],
    ['bass', 'standard', 'B', [48, 43, 38, 33, 28, 23]],
].map(([instrument, kind, note, tuning], id) => ({ id, instrument, kind, note, tuning }));
// How far (semitones, summed over the strings) a tab's tuning may stray from a
// standard one moved as a whole and still be read as it: a drop tuning (2) or a
// double drop (4) yes, an open tuning or a ukulele no.
const TAB_TUNING_STRAY = 4;

// "E2" for MIDI 40.
function tabNoteName(pitch) {
    return TAB_NOTE_NAMES[((pitch % 12) + 12) % 12] + String(Math.floor(pitch / 12) - 1);
}

// A tuning (highest string first) as kept: whole MIDI numbers in range, 1 to
// TAB_STRINGS_MAX strings; else null.
function cleanTuning(tuning) {
    if (!Array.isArray(tuning) || !tuning.length || tuning.length > TAB_STRINGS_MAX) return null;
    return tuning.every(p => Number.isInteger(p) && p >= TAB_PITCH_MIN && p <= TAB_PITCH_MAX) ? [...tuning] : null;
}

function sameTuning(a, b) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((p, i) => p === b[i]);
}

function writtenTuning(track) {
    const staff = track && track.staves && track.staves[0];
    return staff && Array.isArray(staff.tuning) ? staff.tuning : [];
}

// {song key: {track index: {instrument?, tuning?}}} kept in this browser, never trusted.
function readTabTunings() {
    const kept = {};
    let data = null;
    try {
        data = JSON.parse(localStorage.getItem(TAB_TUNINGS_KEY) || 'null');
    } catch {
        data = null;
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) return kept;
    for (const [song, chosen] of Object.entries(data).slice(-TAB_STRINGS_SONGS)) {
        if (!TAB_TRANSPOSE_SONG.test(song) || !chosen || typeof chosen !== 'object' || Array.isArray(chosen)) continue;
        const tracks = {};
        for (const [track, setup] of Object.entries(chosen)) {
            if (!TAB_STRINGS_TRACK.test(track) || !setup || typeof setup !== 'object') continue;
            const clean = {};
            if (TAB_INSTRUMENTS.includes(setup.instrument)) clean.instrument = setup.instrument;
            const tuning = cleanTuning(setup.tuning);
            if (tuning) clean.tuning = tuning;
            if (Object.keys(clean).length) tracks[track] = clean;
        }
        if (Object.keys(tracks).length) kept[song] = tracks;
    }
    return kept;
}

// The older key's {song key: {track index: strings}}, read for songs set before
// the tunings (a track's written count: "as written").
function readTabStrings() {
    const kept = {};
    let data = null;
    try {
        data = JSON.parse(localStorage.getItem(TAB_STRINGS_KEY) || 'null');
    } catch {
        data = null;
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) return kept;
    for (const [song, chosen] of Object.entries(data).slice(-TAB_STRINGS_SONGS)) {
        if (!TAB_TRANSPOSE_SONG.test(song) || !chosen || typeof chosen !== 'object' || Array.isArray(chosen)) continue;
        const tracks = {};
        for (const [track, strings] of Object.entries(chosen)) {
            if (TAB_STRINGS_TRACK.test(track) && Number.isInteger(strings)
                && strings > 0 && strings <= TAB_STRINGS_MAX) tracks[track] = strings;
        }
        if (Object.keys(tracks).length) kept[song] = tracks;
    }
    return kept;
}

// The preferences' strings for every bass (null: as written): a 4-string bass's
// tab on a 5-string bass without choosing it song by song. Kept in this browser.
const TAB_BASS_STRINGS_KEY = 'stem_remover.tab_bass_strings';
const TAB_BASS_STRINGS = [5, 6];

function tabBassStrings() {
    let value = null;
    try {
        value = JSON.parse(localStorage.getItem(TAB_BASS_STRINGS_KEY) || 'null');
    } catch {
        value = null;
    }
    if (value === null && tabs.bassStringsFallback !== undefined) value = tabs.bassStringsFallback;
    return TAB_BASS_STRINGS.includes(value) ? value : null;
}

function setTabBassStrings(strings) {
    const value = TAB_BASS_STRINGS.includes(strings) ? strings : null;
    tabs.bassStringsFallback = undefined;
    try {
        if (value === null) localStorage.removeItem(TAB_BASS_STRINGS_KEY);
        else localStorage.setItem(TAB_BASS_STRINGS_KEY, JSON.stringify(value));
    } catch {
        tabs.bassStringsFallback = value;  // kept until the page is left
    }
    renderTabs();
    drawTab();
}

// The best match of the written strings in `target` (both highest first):
// {offset, shift, stray}. `offset`: where the written highest string sits (new
// strings above it when positive, written ones left out when negative); `shift`:
// the median move of the matched strings; `stray`: how far they differ beyond it.
// The nearest to as written wins a tie (a 6-string bass from a 4: B E A D G C,
// the E string the E string).
function tuningFit(written, target) {
    let best = null;
    const lo = Math.min(0, target.length - written.length);
    const hi = Math.max(0, target.length - written.length);
    for (let offset = lo; offset <= hi; offset += 1) {
        const diffs = [];
        written.forEach((pitch, i) => {
            if (i + offset >= 0 && i + offset < target.length) diffs.push(pitch - target[i + offset]);
        });
        if (!diffs.length) continue;
        diffs.sort((a, b) => a - b);
        const shift = diffs[Math.floor((diffs.length - 1) / 2)];  // the median, rounded down
        const stray = diffs.reduce((sum, d) => sum + Math.abs(d - shift), 0);
        if (!best || stray < best.stray || (stray === best.stray && Math.abs(shift) < Math.abs(best.shift))) {
            best = { offset, shift, stray };
        }
    }
    return best || { offset: 0, shift: 0, stray: Infinity };
}

function tuningOffset(written, target) {
    return tuningFit(written, target).offset;
}

// The tuning for `count` strings of `instrument`: as written for its own count;
// else the instrument's standard one moved as a whole to fit the written (Eb
// standard gets a Bb; drop D becomes B standard on 7 strings); else, for a tuning
// no standard fits, its strings with fourths added under the lowest, or its
// highest ones.
function tuningForCount(written, instrument, count) {
    if (!written.length || !Number.isInteger(count) || count < 1 || count > TAB_STRINGS_MAX) return null;
    if (count === written.length) return [...written];
    const standard = TAB_TUNING_PRESETS.find(p => p.instrument === instrument && p.kind === 'standard'
        && p.tuning.length === count && (p.note === 'E' || p.note === 'B' || p.note === 'F#'));
    if (standard) {
        const fit = tuningFit(written, standard.tuning);
        const tuning = standard.tuning.map(p => p + fit.shift);
        if (fit.stray <= TAB_TUNING_STRAY && cleanTuning(tuning)) return tuning;
    }
    const tuning = written.slice(0, count);
    while (tuning.length < count) tuning.push(tuning[tuning.length - 1] - 5);
    return cleanTuning(tuning);
}

// The song's own setup per track, as stored: {track index: {instrument?, tuning?}};
// the older strings read as tunings.
function storedTabTunings() {
    const fallback = tabs.tuningsFallback;
    if (fallback && fallback.key === tabs.key) return fallback.tunings;
    const own = readTabTunings()[tabs.key] || {};
    const older = readTabStrings()[tabs.key] || {};
    const setups = { ...own };
    for (const [index, strings] of Object.entries(older)) {
        const track = tabs.score && tabs.score.tracks[Number(index)];
        if (setups[index] || !track || !isStringedTrack(track)) continue;
        const tuning = tuningForCount(writtenTuning(track), trackInstrument(track), strings);
        if (tuning) setups[index] = { tuning };
    }
    return setups;
}

// A track as drawn: {instrument, written, tuning, detected}. Its instrument is
// the one chosen for it, else the file's (`trackInstrument`); its tuning the one
// chosen, else the preferences' strings for a bass with fewer, else as written.
function trackSetup(index) {
    const track = tabs.score && Number.isInteger(index) ? tabs.score.tracks[index] : null;
    if (!track || !isStringedTrack(track)) return null;
    const own = storedTabTunings()[String(index)] || {};
    const detected = trackInstrument(track);
    const instrument = own.instrument || detected;
    const written = [...writtenTuning(track)];
    const tuning = own.tuning || defaultTrackTuning(written, instrument) || written;
    return { instrument, detected, written, tuning };
}

// What a track gets unless the song says otherwise: the preferences' strings
// for a bass with fewer (null: as written).
function defaultTrackTuning(written, instrument) {
    const strings = instrument === 'bass' ? tabBassStrings() : null;
    return strings && strings > written.length ? tuningForCount(written, instrument, strings) : null;
}

// The open song's tracks drawn in another tuning: {track index: tuning}.
function tabTunings() {
    if (tabs.key === null || !tabs.score) return {};
    const shown = {};
    for (const [index, track] of (tabs.score.tracks || []).entries()) {
        if (!isStringedTrack(track)) continue;
        const setup = trackSetup(index);
        if (setup && !sameTuning(setup.tuning, setup.written)) shown[String(index)] = setup.tuning;
    }
    return shown;
}

// Keeps a track's setup (`instrument`, `tuning`; null: the file's, as written).
// Only what differs from what it would get anyway is kept, so changing the
// preferences moves every track not set by hand.
function setTrackSetup(index, change) {
    const key = tabs.key;
    const now = trackSetup(index);
    if (key === null || !TAB_TRANSPOSE_SONG.test(key) || !now) return;
    const instrument = 'instrument' in change
        ? (TAB_INSTRUMENTS.includes(change.instrument) ? change.instrument : now.detected) : now.instrument;
    const tuning = 'tuning' in change ? (cleanTuning(change.tuning) || now.written) : now.tuning;
    if (instrument === now.instrument && sameTuning(tuning, now.tuning)) return;
    const setup = {};
    if (instrument !== now.detected) setup.instrument = instrument;
    if (!sameTuning(tuning, defaultTrackTuning(now.written, instrument) || now.written)) setup.tuning = tuning;
    const all = readTabTunings();
    const song = { ...storedTabTunings() };
    if (Object.keys(setup).length) song[String(index)] = setup;
    else delete song[String(index)];
    delete all[key];  // set again: last, the newest
    if (Object.keys(song).length) all[key] = song;
    tabs.tuningsFallback = null;
    try {
        localStorage.setItem(TAB_TUNINGS_KEY, JSON.stringify(all));
        const older = readTabStrings();
        if (older[key]) {  // the song's older strings now live among the tunings
            delete older[key];
            localStorage.setItem(TAB_STRINGS_KEY, JSON.stringify(older));
        }
    } catch {
        tabs.tuningsFallback = { key, tunings: song };  // kept until the page is left
    }
    renderTabs();
    drawTab();
}

// The new tunings for `transposeTabNotes`: (track, index) -> {tuning, offset} or null.
function tabRetunes(tunings) {
    return (track, index) => {
        const tuning = cleanTuning(tunings[String(index)]);
        const written = writtenTuning(track);
        return tuning && written.length ? { tuning, offset: tuningOffset(written, tuning) } : null;
    };
}

// A tuning's name: its preset's for its instrument ("Drop D"), else custom.
function tuningName(tuning, instrument) {
    const preset = TAB_TUNING_PRESETS.find(p => p.instrument === instrument && sameTuning(p.tuning, tuning));
    return preset ? presetName(preset) : t('tabs.tuning_custom');
}

function presetName(preset) {
    return t('tabs.tuning_' + preset.kind, { note: preset.note });
}

// The preferences' select: a bass's strings unless the song says otherwise.
function renderBassStringsChoice() {
    const select = tabElement('tabBassStrings');
    if (select.options.length !== TAB_BASS_STRINGS.length + 1 || select.dataset.lang !== lang) {
        select.replaceChildren(new Option(t('prefs.tab_bass_strings_written'), ''),
            ...TAB_BASS_STRINGS.map(count => new Option(t('tabs.strings_count', { strings: count }), String(count))));
        select.dataset.lang = lang;
    }
    const strings = tabBassStrings();
    select.value = strings ? String(strings) : '';
}

// The bar's Afinación button: the track on the left's tuning, lit when changed.
function renderTabTuningButton(usable) {
    const button = tabElement('tabTuning');
    const setup = usable ? trackSetup(tabs.track) : null;
    button.disabled = !setup;
    const changed = Boolean(setup) && (!sameTuning(setup.tuning, setup.written) || setup.instrument !== setup.detected);
    button.classList.toggle('is-on', changed);
    button.textContent = setup
        ? t('tabs.tuning_button', { name: tuningName(setup.tuning, setup.instrument), strings: setup.tuning.length })
        : t('tabs.tuning');
    if (tabElement('tuningDialog').open) renderTuningDialog();
}

// --- The Afinación dialog --------------------------------------------------------
//
// One track at a time (the one on the left, or another picked at its top): its
// instrument, strings, a preset or each string by hand, every string at once, and
// the song's transposition. Every change is drawn at once; nothing to apply.

function openTuningDialog() {
    if (!trackSetup(tabs.track)) return;
    tabs.tuningTrack = tabs.track;
    const dialog = tabElement('tuningDialog');
    renderTuningDialog();
    if (!dialog.open) dialog.showModal();
}

function tuningDialogTrack() {
    return trackSetup(tabs.tuningTrack) ? tabs.tuningTrack : tabs.track;
}

// Moves the dialog's track's tuning: every string (`string` null) or one, by
// `semitones`; a string held at the ends of the range stays.
function nudgeTuning(string, semitones) {
    const index = tuningDialogTrack();
    const setup = trackSetup(index);
    if (!setup) return;
    const tuning = setup.tuning.map((pitch, i) => (string === null || i === string ? pitch + semitones : pitch));
    if (!cleanTuning(tuning)) return;
    setTrackSetup(index, { tuning });
}

function renderTuningDialog() {
    const index = tuningDialogTrack();
    const setup = trackSetup(index);
    if (!setup) {
        tabElement('tuningDialog').close();
        return;
    }
    // The track list: every stringed track, by its name.
    const trackChoice = tabElement('tuningTrack');
    const tracks = stringedTracks(tabs.score);
    const want = tracks.map(({ track, index: i }) => [String(i), trackLabel(track, i)]);
    if (JSON.stringify([...trackChoice.options].map(o => [o.value, o.textContent])) !== JSON.stringify(want)) {
        trackChoice.replaceChildren(...want.map(([value, text]) => new Option(text, value)));
    }
    trackChoice.value = String(index);
    trackChoice.disabled = tracks.length < 2;
    for (const instrument of TAB_INSTRUMENTS) {
        tabElement(instrument === 'bass' ? 'tuningBass' : 'tuningGuitar')
            .setAttribute('aria-pressed', String(setup.instrument === instrument));
    }
    // Strings: the instrument's counts, and the written one.
    const counts = [...new Set([...TAB_STRING_COUNTS[setup.instrument], setup.written.length])].sort((a, b) => a - b);
    const countRow = tabElement('tuningCounts');
    if (countRow.dataset.counts !== counts.join()) {
        countRow.replaceChildren(...counts.map(count => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'seg';
            button.dataset.count = String(count);
            button.textContent = String(count);
            return button;
        }));
        countRow.dataset.counts = counts.join();
    }
    for (const button of countRow.children) {
        button.setAttribute('aria-pressed', String(Number(button.dataset.count) === setup.tuning.length));
    }
    // Presets for the instrument, grouped by strings; custom when none matches.
    const presets = tabElement('tuningPreset');
    const presetKey = `${setup.instrument}:${lang}`;
    if (presets.dataset.made !== presetKey) {
        const groups = [...new Set(TAB_TUNING_PRESETS.filter(p => p.instrument === setup.instrument)
            .map(p => p.tuning.length))].map(count => {
            const group = document.createElement('optgroup');
            group.label = t('tabs.tuning_group', { instrument: setup.instrument, strings: count });
            group.append(...TAB_TUNING_PRESETS.filter(p => p.instrument === setup.instrument && p.tuning.length === count)
                .map(p => new Option(`${presetName(p)} · ${p.tuning.slice().reverse().map(tabNoteName).map(n => n.replace(/-?\d+$/, '')).join(' ')}`, String(p.id))));
            return group;
        });
        presets.replaceChildren(new Option(t('tabs.tuning_custom'), ''), ...groups);
        presets.dataset.made = presetKey;
    }
    const preset = TAB_TUNING_PRESETS.find(p => p.instrument === setup.instrument && sameTuning(p.tuning, setup.tuning));
    presets.value = preset ? String(preset.id) : '';
    // The strings, highest first: the note, what the file had there, − and +.
    const offset = tuningOffset(setup.written, setup.tuning);
    const rows = tabElement('tuningStrings');
    if (rows.children.length !== setup.tuning.length) {
        rows.replaceChildren(...setup.tuning.map((_, i) => {
            const row = document.createElement('li');
            row.className = 'tuning__string';
            const number = document.createElement('span');
            number.className = 'tuning__num';
            const note = document.createElement('output');
            note.className = 'tuning__note';
            const was = document.createElement('span');
            was.className = 'tuning__was';
            const down = document.createElement('button');
            const up = document.createElement('button');
            for (const [button, step, text] of [[down, -1, '−'], [up, 1, '+']]) {
                button.type = 'button';
                button.className = 'btn btn--small tabs__step';
                button.dataset.string = String(i);
                button.dataset.step = String(step);
                button.textContent = text;
            }
            row.append(number, down, note, up, was);
            return row;
        }));
    }
    [...rows.children].forEach((row, i) => {
        const [number, down, note, up, was] = row.children;
        const pitch = setup.tuning[i];
        const before = setup.written[i - offset];
        number.textContent = String(i + 1);
        note.textContent = tabNoteName(pitch);
        note.classList.toggle('is-changed', before !== pitch);
        was.textContent = before === undefined ? t('tabs.tuning_new_string')
            : before === pitch ? '' : t('tabs.tuning_was', { note: tabNoteName(before) });
        down.disabled = pitch <= TAB_PITCH_MIN;
        up.disabled = pitch >= TAB_PITCH_MAX;
        down.setAttribute('aria-label', t('tabs.tuning_string_down', { string: i + 1 }));
        up.setAttribute('aria-label', t('tabs.tuning_string_up', { string: i + 1 }));
    });
    tabElement('tuningAllDown').disabled = setup.tuning.some(p => p <= TAB_PITCH_MIN);
    tabElement('tuningAllUp').disabled = setup.tuning.some(p => p >= TAB_PITCH_MAX);
    // The song's transposition, as in the bar.
    const shift = tabTranspose();
    tabElement('tuningShift').textContent = t('tabs.transpose_value', { semitones: shift });
    tabElement('tuningShift').classList.toggle('is-on', shift !== 0);
    tabElement('tuningShiftDown').disabled = shift <= -TAB_TRANSPOSE_MAX;
    tabElement('tuningShiftUp').disabled = shift >= TAB_TRANSPOSE_MAX;
    // Notes no string reaches, once drawn.
    shownScore();
    const made = tabs.transposed;
    const unplaced = made && made.score === tabs.score ? made.unplaced : 0;
    const warning = tabElement('tuningUnplaced');
    warning.hidden = !unplaced;
    warning.textContent = unplaced ? t('tabs.tuning_unplaced', { unplaced }) : '';
    tabElement('tuningReset').disabled = sameTuning(setup.tuning, setup.written) && setup.instrument === setup.detected;
}

// The dialog's controls, wired once (initTabs).
function initTuningDialog() {
    const dialog = tabElement('tuningDialog');
    tabElement('tabTuning').addEventListener('click', openTuningDialog);
    tabElement('tuningClose').addEventListener('click', () => dialog.close());
    tabElement('tuningDone').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', (event) => {
        if (event.target === dialog) dialog.close();
    });
    tabElement('tuningTrack').addEventListener('change', (event) => {
        const index = Number(event.target.value);
        if (trackSetup(index)) tabs.tuningTrack = index;
        renderTuningDialog();
    });
    tabElement('tuningGuitar').addEventListener('click', () => setTrackSetup(tuningDialogTrack(), { instrument: 'guitar' }));
    tabElement('tuningBass').addEventListener('click', () => setTrackSetup(tuningDialogTrack(), { instrument: 'bass' }));
    tabElement('tuningCounts').addEventListener('click', (event) => {
        const button = event.target.closest('button[data-count]');
        const setup = trackSetup(tuningDialogTrack());
        if (!button || !setup) return;
        const count = Number(button.dataset.count);
        if (count === setup.tuning.length) return;
        setTrackSetup(tuningDialogTrack(), { tuning: tuningForCount(setup.written, setup.instrument, count) });
    });
    tabElement('tuningPreset').addEventListener('change', (event) => {
        const preset = TAB_TUNING_PRESETS[Number(event.target.value)];
        if (event.target.value !== '' && preset) setTrackSetup(tuningDialogTrack(), { tuning: preset.tuning });
        else renderTuningDialog();
    });
    tabElement('tuningStrings').addEventListener('click', (event) => {
        const button = event.target.closest('button[data-string]');
        if (button) nudgeTuning(Number(button.dataset.string), Number(button.dataset.step));
    });
    tabElement('tuningAllDown').addEventListener('click', () => nudgeTuning(null, -1));
    tabElement('tuningAllUp').addEventListener('click', () => nudgeTuning(null, 1));
    tabElement('tuningShiftDown').addEventListener('click', () => setTabTranspose(tabTranspose() - 1));
    tabElement('tuningShiftUp').addEventListener('click', () => setTabTranspose(tabTranspose() + 1));
    tabElement('tuningShift').addEventListener('click', () => setTabTranspose(0));
    tabElement('tuningReset').addEventListener('click', () => {
        setTrackSetup(tuningDialogTrack(), { instrument: null, tuning: null });
    });
}

// The score the views draw: the tab as written, or its copy transposed and
// retuned (made once per score, shift and tunings). A copy alphaTab can't make
// is drawn as written.
function shownScore() {
    const shift = tabTranspose();
    const chosen = tabTunings();
    const strings = JSON.stringify(chosen);
    if (!tabs.score || (!shift && strings === '{}')) return tabs.score;
    const made = tabs.transposed;
    if (made && made.score === tabs.score && made.semitones === shift && made.strings === strings) return made.shown;
    let shown = tabs.score;
    let unplaced = 0;
    try {
        const converter = alphaTab.model.JsonConverter;
        const copy = converter.jsObjectToScore(converter.scoreToJsObject(tabs.score));
        ({ unplaced } = transposeTabNotes(copy, shift, isStringedTrack, tabRetunes(chosen)));
        // Once more through the converter: every beat's lookups and ties, by the new strings.
        shown = converter.jsObjectToScore(converter.scoreToJsObject(copy));
        const sync = tabs.sync;
        shown.applyFlatSyncPoints(sync && sync.score === tabs.score && sync.points ? sync.points : []);
    } catch {
        shown = tabs.score;
    }
    tabs.transposed = { score: tabs.score, semitones: shift, strings, shown, unplaced };
    return shown;
}

// Moves every note of the stringed tracks by `semitones`, in place: on its own
// string when the fret is there (0 to TAB_MAX_FRET), else on the nearest free
// string that has it, else an octave back toward where it was (an open low E a
// semitone down: D# an octave up, its own 11th fret, or the A string's 6th when
// another note of the beat holds the E string). Every note of a beat is placed
// in its own octave before any goes an octave back. A tied note
// follows the note it is tied to; dead notes keep their fret. `retune(track,
// index)` may give a track another tuning ({tuning, offset}, "Tuning"):
// each note then goes from its string to the new one of the same name, the
// nearest free one that has it (unshifted, a note under the lowest string: an
// octave up), and the staff takes the new tuning. Returns
// {moved, unplaced}: notes put an octave off, and notes left at the nearest
// fret on their string (no string had them).
function transposeTabNotes(score, semitones, stringed, retune = null) {
    const counts = { moved: 0, unplaced: 0 };
    const octaves = semitones ? [semitones, semitones - 12 * Math.sign(semitones)] : [0];
    for (const [index, track] of (score.tracks || []).entries()) {
        if (!stringed(track)) continue;
        const more = retune ? retune(track, index) : null;
        if (!semitones && !more) continue;
        for (const staff of track.staves || []) {
            const tuning = staff.tuning || [];
            if (staff.isPercussion || !tuning.length) continue;
            const target = more && !sameTuning(more.tuning, tuning) ? more.tuning : tuning;
            const offset = target === tuning ? 0 : more.offset;
            const from = (string) => tuning[tuning.length - string];  // string 1: the lowest
            const open = (string) => target[target.length - string];
            // The new string of the same name, counted from the highest (a written
            // string the new tuning lacks: the nearest it has).
            const home = (string) => target.length
                - Math.max(0, Math.min(target.length - 1, tuning.length - string + offset));
            const strings = target.map((_, i) => i + 1);
            const homeFret = (note) => note.fret + semitones + from(note.string) - open(home(note.string));
            const placed = new Map();  // note -> {string, fret}: where a tie's next note goes
            for (const bar of staff.bars || []) {
                for (const voice of bar.voices || []) {
                    for (const beat of voice.beats || []) {
                        const notes = beat.notes || [];
                        const used = new Set();
                        const later = [];
                        for (const note of notes) {
                            const origin = note.isTieDestination ? placed.get(note.tieOrigin) : null;
                            if (origin) {
                                note.string = origin.string;
                                note.fret = origin.fret;
                            } else if (note.isDead) {
                                // played muted: no pitch to move, on the string of its name
                                if (from(note.string) !== undefined) note.string = home(note.string);
                            } else {
                                later.push(note);
                                continue;
                            }
                            used.add(note.string);
                            placed.set(note, { string: note.string, fret: note.fret });
                        }
                        const put = (note, string, fret) => {
                            note.string = string;
                            note.fret = fret;
                            used.add(string);
                            placed.set(note, { string, fret });
                        };
                        // Notes that may stay on their string first (they keep it); every
                        // note in its octave before any goes an octave back.
                        let left = later.sort((a, b) => fretOutOfReach(homeFret(a)) - fretOutOfReach(homeFret(b)));
                        for (const [k, shift] of (target !== tuning && !semitones ? [0, 12] : octaves).entries()) {
                            left = left.filter((note) => {
                                const spot = placeNote(note, shift, strings, from, open, home, used);
                                if (!spot) return true;
                                if (k) counts.moved += 1;
                                put(note, spot.string, spot.fret);
                                return false;
                            });
                        }
                        for (const note of left) {
                            counts.unplaced += 1;
                            const known = from(note.string) !== undefined && Number.isFinite(note.fret);
                            const fret = known ? homeFret(note) : (note.fret || 0) + semitones;
                            put(note, known ? home(note.string) : note.string, Math.max(0, Math.min(TAB_MAX_FRET, fret)));
                        }
                    }
                }
            }
            if (target !== tuning) {
                retuneChordShapes(staff, tuning, target, offset);
                setStaffTuning(staff, target);
            }
            if (semitones) transposeChordShapes(staff, semitones);
        }
    }
    return counts;
}

function fretOutOfReach(fret) {  // 1 when no fret of the neck has it, else 0
    return fret >= 0 && fret <= TAB_MAX_FRET ? 0 : 1;
}

// {string, fret} for a note moved by `shift` semitones onto a free string: the
// one of its string's name (`home`: itself, unless the tuning changed) if the
// fret is there, else the nearest that has it; or null. `from` and `open` give
// a string's open pitch in the written tuning and in the drawn one.
function placeNote(note, shift, strings, from, open, home, used) {
    const written = note.string;
    if (!Number.isInteger(written) || from(written) === undefined || !Number.isFinite(note.fret)) return null;
    const pitch = note.fret + shift + from(written);
    const own = home(written);
    const byDistance = [...strings].sort((a, b) => Math.abs(a - own) - Math.abs(b - own) || a - b);
    for (const string of byDistance) {
        if (used.has(string)) continue;
        const fret = pitch - open(string);
        if (fret >= 0 && fret <= TAB_MAX_FRET) return { string, fret };
    }
    return null;
}

// A staff's tuning, highest string first: alphaTab keeps it in `stringTuning`
// (`tuning` only reads it); plain objects (the harness) in `tuning`.
function setStaffTuning(staff, tuning) {
    if (staff.stringTuning && typeof staff.stringTuning === 'object') {
        staff.stringTuning.tunings = [...tuning];
        staff.stringTuning.name = '';  // alphaTab names it again from its presets
        staff.stringTuning.isStandard = false;
    } else {
        staff.tuning = [...tuning];
    }
}

// The chord diagrams written in the staff (frets highest string first, -1 not
// played), on the new strings: each written string's fret goes to the string
// of its name, the new strings unplayed; a diagram needing a fret under 0
// there (a drop tuning's low string, now standard) is no longer drawn.
function retuneChordShapes(staff, tuning, target, offset) {
    const chords = staff.chords;
    if (!chords || typeof chords.values !== 'function') return;
    for (const chord of chords.values()) {
        if (!chord || !Array.isArray(chord.strings) || !chord.strings.length) continue;
        const frets = target.map((open, j) => {
            const i = j - offset;
            const fret = chord.strings[i];
            return i >= 0 && i < tuning.length && Number.isInteger(fret) && fret >= 0 ? fret + tuning[i] - open : -1;
        });
        if (frets.some(fret => fret !== -1 && fretOutOfReach(fret))) chord.showDiagram = false;
        else chord.strings = frets;
    }
}

// The chords written in the staff (names over the beats, diagrams): names
// move by the shift, spelled with flats where they were; a diagram that would
// need a fret under 0 or over TAB_MAX_FRET is no longer drawn.
function transposeChordShapes(staff, semitones) {
    const chords = staff.chords;
    if (!chords || typeof chords.values !== 'function') return;
    for (const chord of chords.values()) {
        if (!chord) continue;
        chord.name = transposeChordName(chord.name, semitones);
        const frets = Array.isArray(chord.strings) ? chord.strings : [];  // -1: a string not played
        const played = (f) => Number.isInteger(f) && f >= 0;
        const moved = frets.map(f => (played(f) ? f + semitones : f));
        if (frets.some((f, i) => played(f) && fretOutOfReach(moved[i]))) {
            chord.showDiagram = false;
        } else {
            chord.strings = moved;
            if (Number.isInteger(chord.firstFret)) chord.firstFret = Math.max(1, chord.firstFret + semitones);
        }
    }
}

// "F#m7/C#" moved by n semitones: its root and bass letters, the rest as
// written; text that isn't a chord name stays.
function transposeChordName(name, semitones) {
    const text = String(name || '');
    const m = /^(\s*)([A-Ga-g])([#b]*)([^/]*?)(?:\/([A-Ga-g])([#b]*))?(\s*)$/.exec(text.slice(0, TAB_CHORD_NAME_MAX));
    if (!m || text.length > TAB_CHORD_NAME_MAX) return text;
    const flats = (m[3] || '').includes('b') || (m[6] || '').includes('b');
    const names = flats ? TAB_FLAT_NAMES : TAB_SHARP_NAMES;
    const move = (letter, signs) => names[(notePc(letter + signs) + semitones % 12 + 12) % 12];
    const bass = m[5] ? '/' + move(m[5], m[6] || '') : '';
    return m[1] + move(m[2], m[3] || '') + m[4] + bass + m[7];
}

// --- Tracks: guitar or bass -------------------------------------------------

// A track drawn as a tab. Guitar Pro 7 gives every track a tuning, keyboards
// too: an organ written as notes alone (showTablature off) has nothing for the
// tab view to draw, and alphaTab threw drawing it (Black Night's organ, which
// plays the riff, was picked by the guitar stem: "could not read the file").
// The file's hidden tracks (`@$Chords$@`, `@$Strumming$@`) are no one's part.
function isStringedTrack(track) {
    const staff = track && track.staves && track.staves[0];
    return Boolean(staff && !staff.isPercussion && staff.tuning && staff.tuning.length > 0
        && staff.showTablature !== false && !/^@\$.*\$@$/.test(String(track.name || '')));
}

// A bass: named so, or tuned below any guitar's lowest string (8-string
// guitars reach F#1, MIDI 30; basses start at E1, 28, or B0, 23).
function trackInstrument(track) {
    if (/\b(bass|bajo)\b/i.test(String(track.name || ''))) return 'bass';
    return Math.min(...track.staves[0].tuning) < 30 ? 'bass' : 'guitar';
}

function otherInstrument(instrument) {
    return instrument === 'bass' ? 'guitar' : 'bass';
}

function tracksOf(score, instrument) {
    return score.tracks
        .map((track, index) => ({ track, index }))
        .filter(({ track }) => isStringedTrack(track) && trackInstrument(track) === instrument);
}

function firstTrack(score, instrument) {
    const found = tracksOf(score, instrument);
    return found.length ? found[0].index : null;
}

// Every track that can be drawn as a tab, guitars and basses alike, in the
// file's order: [{track, index}].
function stringedTracks(score) {
    return score.tracks.map((track, index) => ({ track, index })).filter(({ track }) => isStringedTrack(track));
}

// The track on the left (or alone). Choosing the one on the right swaps them.
function chooseTrack(index) {
    if (!tabs.score || !Number.isInteger(index) || !isStringedTrack(tabs.score.tracks[index])) return;
    if (tabs.second === index) tabs.second = tabs.track;
    tabs.track = index;
    tabs.instrument = trackInstrument(tabs.score.tracks[index]);
    if (tabs.settings) Object.assign(tabs.settings, { track: index, second_track: tabs.second });
    renderTabs();
    drawTab();
    saveTabSettings({ track: index, second_track: tabs.second });
}

// The previous or next track (the arrows), or null.
function neighbourTrack(delta) {
    if (!tabs.score) return null;
    const found = stringedTracks(tabs.score).map(({ index }) => index);
    const at = found.indexOf(tabs.track);
    return at < 0 ? null : found[at + delta] ?? null;
}

function stepTrack(delta) {
    const index = neighbourTrack(delta);
    if (index !== null) chooseTrack(index);
}

// `index` if it can be shown beside `main`: another stringed track.
function validSecond(score, index, main) {
    return Number.isInteger(index) && index !== main && index < score.tracks.length
        && isStringedTrack(score.tracks[index]) ? index : null;
}

// The track the split view starts with: the next of the same instrument as
// `main` (rhythm 1 and 2), else any other stringed one; null if none.
function defaultSecond(score, main) {
    const others = score.tracks.map((_, index) => index).filter(index => validSecond(score, index, main) !== null);
    const instrument = trackInstrument(score.tracks[main]);
    const same = others.filter(index => trackInstrument(score.tracks[index]) === instrument);
    const after = (list) => list.find(index => index > main) ?? list[0];
    return after(same) ?? after(others) ?? null;
}

// Una pista (second: none) or Dos pistas (the track beside the one shown).
function setTabMode(mode) {
    if (!tabs.score || tabs.track === null) return;
    if (mode !== 'two' && tabs.lyricsSide !== null) {
        setLyricsSide(null);
        renderTabs();
        drawTab();
        return;
    }
    if (mode === 'two' && tabs.lyricsSide !== null) return;
    const wanted = mode === 'two' ? (tabs.second !== null ? tabs.second : defaultSecond(tabs.score, tabs.track)) : null;
    if (mode === 'two' && wanted === null) {
        lyricsOnSide('second');  // a tab of one track: the lyrics beside it
        return;
    }
    if (wanted === tabs.second) {
        renderTabs();
        return;
    }
    tabs.second = wanted;
    if (tabs.settings) tabs.settings.second_track = wanted;
    renderTabs();
    drawTab();
    saveTabSettings({ second_track: wanted });
}

// The track on the right. Choosing the one on the left swaps them.
function chooseSecond(index) {
    if (!tabs.score) return;
    if (tabs.lyricsSide !== null) {
        leaveLyrics(index);
        return;
    }
    if (index === tabs.track && tabs.second !== null) {
        const left = tabs.second;
        tabs.second = tabs.track;
        tabs.track = left;
        tabs.instrument = trackInstrument(tabs.score.tracks[left]);
        if (tabs.settings) Object.assign(tabs.settings, { track: left, second_track: tabs.second });
        renderTabs();
        drawTab();
        saveTabSettings({ track: left, second_track: tabs.second });
        return;
    }
    const second = validSecond(tabs.score, index, tabs.track);
    if (second === null) return;
    tabs.second = second;
    if (tabs.settings) tabs.settings.second_track = second;
    renderTabs();
    drawTab();
    saveTabSettings({ second_track: second });
}

// --- The lyrics as a side ---------------------------------------------------
// In Dos pistas, either side can show the lyrics (app/lyrics.js, moved into the
// right column, which CSS puts on the left when `lyricsSide` is 0) in place of
// a track. The choice is the browser's, for every song.

const TAB_LYRICS = 'lyrics';  // the lists' value for "Letra (externa)"
const TAB_LYRICS_SIDE_KEY = 'stem_remover.tab_lyrics_side';

function keptLyricsSide() {
    try {
        const kept = localStorage.getItem(TAB_LYRICS_SIDE_KEY);
        return kept === '0' ? 0 : kept === '1' ? 1 : null;
    } catch {
        return null;
    }
}

function setLyricsSide(side) {
    tabs.lyricsSide = side;
    try {
        if (side === null) localStorage.removeItem(TAB_LYRICS_SIDE_KEY);
        else localStorage.setItem(TAB_LYRICS_SIDE_KEY, String(side));
    } catch {
        // Not kept: lasts until the page is left.
    }
}

// "Letra (externa)" picked in a list: 'main' is the track's own list, 'second'
// the right one's. The lyrics take that list's side; the other keeps a track.
function lyricsOnSide(list) {
    if (!tabs.score || tabs.track === null) return;
    if (tabs.lyricsSide === null) {
        if (list === 'main' && tabs.second !== null) {
            tabs.track = tabs.second;  // the right one stays, now alone
            tabs.instrument = trackInstrument(tabs.score.tracks[tabs.track]);
        }
        setLyricsSide(list === 'main' ? 0 : 1);
    } else if (list === 'main') {
        setLyricsSide(1 - tabs.lyricsSide);  // the track's list: the two swap sides
    } else {
        return;
    }
    tabs.second = null;
    if (tabs.settings) Object.assign(tabs.settings, { track: tabs.track, second_track: null });
    renderTabs();
    drawTab();
    saveTabSettings({ track: tabs.track, second_track: null });
}

// A track picked in the lyrics' list: two tracks again, that one on the lyrics' side.
function leaveLyrics(index) {
    if (!Number.isInteger(index) || !isStringedTrack(tabs.score.tracks[index])) return;
    const side = tabs.lyricsSide;
    setLyricsSide(null);
    const other = index === tabs.track ? defaultSecond(tabs.score, tabs.track) : tabs.track;
    if (side === 0 && other !== null) {
        tabs.track = index;
        tabs.second = other;
    } else {
        tabs.second = index === tabs.track ? other : index;
    }
    tabs.instrument = trackInstrument(tabs.score.tracks[tabs.track]);
    if (tabs.settings) Object.assign(tabs.settings, { track: tabs.track, second_track: tabs.second });
    renderTabs();
    drawTab();
    saveTabSettings({ track: tabs.track, second_track: tabs.second });
}

// --- Zoom ---------------------------------------------------------------------
// Each side's + and - (floating at its bottom right) scale its drawing; fewer
// bars fit a row when larger. Kept per side in the browser.

const TAB_ZOOM_KEY = 'stem_remover.tab_zoom';
// The score's header, shown only at its own size (drawTab).
const TAB_HEADER = ['ScoreTitle', 'ScoreSubTitle', 'ScoreArtist', 'ScoreAlbum', 'ScoreWords', 'ScoreMusic',
    'ScoreWordsAndMusic', 'ScoreCopyright'];
const TAB_ZOOM_STEPS = [0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.4, 1.6, 1.8, 2];

function tabZooms() {
    try {
        const kept = JSON.parse(localStorage.getItem(TAB_ZOOM_KEY) || 'null');
        if (Array.isArray(kept)) return [0, 1].map(k => (TAB_ZOOM_STEPS.includes(kept[k]) ? kept[k] : 1));
    } catch {
        // Unreadable: the default size.
    }
    return tabs.zooms ? [...tabs.zooms] : [1, 1];
}

function tabScale(side) {
    return tabZooms()[side] || 1;
}

function zoomTab(side, delta) {
    const zooms = tabZooms();
    const at = TAB_ZOOM_STEPS.indexOf(zooms[side]);
    const next = TAB_ZOOM_STEPS[Math.max(0, Math.min(TAB_ZOOM_STEPS.length - 1, (at < 0 ? 4 : at) + delta))];
    if (next === zooms[side]) return;
    zooms[side] = next;
    tabs.zooms = zooms;
    try {
        localStorage.setItem(TAB_ZOOM_KEY, JSON.stringify(zooms));
    } catch {
        // Not kept: lasts until the page is left (tabs.zooms).
    }
    renderTabs();
    drawTab();
}

function renderTabZoom() {
    tabs.panes.forEach((pane, side) => {
        const suffix = side ? '2' : '';
        tabElement('tabZoom' + suffix).hidden = !(tabs.score && [tabs.track, tabs.second][side] !== null);
        const scale = tabScale(side);
        tabElement('tabZoom' + suffix + 'Smaller').disabled = scale <= TAB_ZOOM_STEPS[0];
        tabElement('tabZoom' + suffix + 'Larger').disabled = scale >= TAB_ZOOM_STEPS[TAB_ZOOM_STEPS.length - 1];
    });
}

// --- Sync -------------------------------------------------------------------

function nudgeTab(beats) {
    if (!tabs.settings) return;
    const nudge = Math.max(-TAB_MAX_NUDGE, Math.min(TAB_MAX_NUDGE, tabs.settings.nudge_beats + beats));
    if (nudge === tabs.settings.nudge_beats) return;
    tabs.settings.nudge_beats = nudge;
    applySync();
    followTab();
    saveTabSettings({ nudge_beats: nudge });
}

// Seconds between beats, at 100% tempo: the median of the detected ones.
function tabBeatPeriod() {
    const beats = songBeats().beats;
    if (beats.length < 2) return 0.5;
    const gaps = beats.slice(1).map((beat, i) => beat - beats[i]).sort((a, b) => a - b);
    return gaps[Math.floor(gaps.length / 2)];
}

function tabAligned() {
    return Boolean(tabs.sync && tabs.sync.points && tabs.sync.score === tabs.score);
}

// --- Beats from the tab -----------------------------------------------------
// The analysis' beats are even and sit on the drums, but the tracker can take
// the wrong pulse (twice the tempo, half, a dotted quarter: 3 of the user's 20
// songs with tabs at 2/3). A tab lined up says how many quarter notes pass:
// where its tempo is a simple multiple of the analysis', the beats are the
// analysis' resampled by it (still even), on the phase where the kick and bass
// hit hardest. The tab's own quarter times, as the click, were far less even
// (12-56% of the gaps off by over 8%, the analysis' 0-16%), and too loose to
// pick the phase: the one nearest them put a slow song on 2 and 4 (by
// ear, 2026-11-24: of 7 songs resampled, the drums' phase was right in 3, the
// tab's in none).
// Never twice the analysis' tempo: tabs written at double time (one
// at 252, another at 195) count a pulse nobody feels. Never a tab in compound time
// (6/8, 12/8): its beat is the dotted quarter (a 6/8 ballad went 95 -> 71).

const TAB_BEAT_RATIOS = [[1, 2], [3, 2], [2, 3], [4, 3], [3, 4]];  // tab quarters per beat
const TAB_BEAT_SLACK = 0.06;

// [quarters, beats]: how many of the tab's quarter notes pass per analysis
// beat, from the middle half of its quarters as the alignment puts them; null
// when it is about one, or no simple ratio.
function tabBeatRatio(estimates, beats) {
    const n = estimates ? estimates.length : 0;
    if (n < 16 || !beats || beats.length < 16) return null;
    const lo = Math.floor(n / 4);
    const hi = Math.floor(3 * n / 4);
    const quarter = (estimates[hi] - estimates[lo]) / (hi - lo) / 1000;
    const beat = medianOf(beats.slice(1).map((b, i) => b - beats[i]));
    if (!(quarter > 0 && beat > 0)) return null;
    const ratio = beat / quarter;
    return TAB_BEAT_RATIOS.find(([q, b]) => Math.abs(ratio / (q / b) - 1) <= TAB_BEAT_SLACK) || null;
}

// The beats resampled by [q, b] (q new beats per b old ones), on the phase
// whose beats that fall on an analysis beat have the most kick and bass
// (`accents`, the analysis' [kick, snare, bass] per beat): 1 and 3, not the
// snare's 2 and 4. Without accents, from the first beat.
function resampleBeats(beats, [q, b], accents) {
    const step = b / q;
    const last = beats.length - 1;
    const at = (x) => {
        const i = Math.min(last - 1, Math.floor(x));
        return beats[i] + (x - i) * (beats[i + 1] - beats[i]);
    };
    let best = null;
    for (let j = 0; j < b; j++) {
        const times = [];
        let weight = 0;
        let count = 0;
        for (let m = 0; (j + m * b) / q <= last + 1e-9; m++) {
            times.push(at((j + m * b) / q));
            if (accents && (j + m * b) % q === 0) {
                const [kick, , bass] = accents[(j + m * b) / q];
                weight += kick + bass;
                count += 1;
            }
        }
        const strength = count ? weight / count : 0;
        if (!best || strength > best.strength + 1e-9) best = { times, strength };
    }
    return best ? best.times : beats;
}

// Whether most of the tab's bars are in compound time (6/8, 9/8, 12/8...).
function tabCompound(score) {
    const bars = score && score.masterBars ? score.masterBars : [];
    const compound = bars.filter(b => b.timeSignatureDenominator === 8 && b.timeSignatureNumerator % 3 === 0
        && b.timeSignatureNumerator > 3).length;
    return bars.length > 0 && compound * 2 > bars.length;
}

// The song's beats (seconds at 100%): the analysis', resampled as the lined-up
// tab says (and the preference allows). {beats, factor}: factor, the new tempo
// over the analysis' (1 when they are its own).
function songBeats() {
    const analysis = player.analysis;
    if (!analysis) return { beats: [], factor: 1 };
    const sync = tabs.sync;
    const cache = tabs.beatsCache;
    const on = tabFlag(TAB_BEATS_FROM_KEY);
    if (cache && cache.analysis === analysis && cache.sync === sync && cache.pairs === (sync && sync.pairs)
        && cache.on === on) {
        return cache.result;
    }
    let result = { beats: analysis.beats, factor: 1 };
    if (on && tabAligned() && sync.analysis === analysis && sync.lock && sync.pairs && !tabCompound(tabs.score)) {
        const ratio = tabBeatRatio(sync.lock.estimates, analysis.beats);
        if (ratio) {
            result = { beats: resampleBeats(analysis.beats, ratio, analysis.accents), factor: ratio[0] / ratio[1] };
        }
    }
    tabs.beatsCache = { analysis, sync, pairs: sync && sync.pairs, on, result };
    return result;
}

// How far the song time given to alphaTab is behind the song's, in seconds:
// the nudge, plus (unaligned) the first beat, where bar 1 then starts.
function tabStartSeconds() {
    const beats = player.analysis ? player.analysis.beats : [];
    const first = beats.length && !tabAligned() ? beats[0] : 0;
    const nudge = tabs.settings ? tabs.settings.nudge_beats : 0;
    return first + nudge * tabBeatPeriod();
}

// The preview's position in the original song (100% tempo), in seconds.
function songSeconds(position) {
    return position * (player.settings ? player.settings.tempo : 100) / 100;
}

// The tab time (ms from its first bar) at a preview position; 0 before it.
function tabTimeAt(position) {
    return Math.max(0, (songSeconds(position) - tabStartSeconds()) * 1000);
}

// The preview position of a tab time: the inverse of tabTimeAt.
function previewPositionOf(tabMs) {
    const original = tabMs / 1000 + tabStartSeconds();
    return original * 100 / (player.settings ? player.settings.tempo : 100);
}

// Called with every frame drawn (renderPosition) and on changes.
function followTab() {
    alignTabIfDue();
    const main = tabs.panes[0];
    if (!main || !main.output || !tabs.score || tabs.key !== player.key) return;
    // A loop marked on the tab, changed or turned off elsewhere: unmark it.
    const loop = tabs.rangeLoop;
    if (loop && !(player.loop && Math.abs(player.loop.start - loop.start) < 0.01
        && Math.abs(player.loop.end - loop.end) < 0.01)) {
        clearTabRange();
    }
    const ms = tabTimeAt(heardPosition());
    const pulseMs = tabPulseMs(ms);
    tabs.panes.forEach((pane, side) => {
        if (!pane.output || (side > 0 && tabs.second === null)) return;
        if (tabs.shown) drawTabChords(pane);
        // A view that missed the latest sync points (drawn or loaded after they changed) gets them now.
        if (pane.syncedPoints !== (tabs.sync ? tabs.sync.points : null)) syncPaneOf(pane);
        pane.output.updatePosition(ms);
        // Both views read the same score and sync points, so their cursors must agree.
        // alphaTab can still load a view's MIDI over the points it was given (seen on
        // the right view after a reload, a bar off): the right view is then synced again.
        const main = tabs.panes[0].api;
        if (side > 0 && main && Math.abs(pane.api.tickPosition - main.tickPosition) > TAB_TICK_SLACK) {
            pane.api.updateSyncPoints();
            pane.output.updatePosition(ms);
        }
        if (tabs.shown) {
            scrollTabPane(pane, ms);
            drawTabPulse(pane, pulseMs);
        }
        // alphaTab's player follows the preview's state (its cursor jumps either way).
        const playing = pane.api.playerState === 1;
        if (player.playing && !playing) pane.api.play();
        else if (!player.playing && playing) pane.api.pause();
    });
}

// The tab's flow, from the song's time rather than from the cursor (which
// moves a beat at a time and steps back at each new row):
// - The sheet holds still while its rows play. When the row playing is the
//   second to last on the screen, the sheet turns the page: the last row
//   goes to the top at once (scrollTabPane). A seek to a row off the screen
//   brings that row to the top.
// - A dot in the bar playing, just above its first string, jumps quarter
//   note by quarter note (1, 2, 3, 4 in 4/4) to where each falls in the bar.
// alphaTab's own scrolling is off.
const TAB_ROW_TOP = 6;  // px between a row brought to the top and the view's top
const TAB_TICK_SLACK = 240;  // ticks (a sixteenth) the two views' cursors may differ by
// The cursor line: off unless turned on (the dot and the bar's shading say where the
// song is; a new key, so a line left on before starts off too).
const TAB_LINE_KEY = 'stem_remover.tab_line_on';
const TAB_PULSE_KEY = 'stem_remover.tab_pulse';
const TAB_CHORDS_FROM_KEY = 'stem_remover.tab_chords_from';  // the tab's chords over the audio's
const TAB_BEATS_FROM_KEY = 'stem_remover.tab_beats_from';    // the tab says how many beats
const TAB_SECTIONS_FROM_KEY = 'stem_remover.tab_sections_from';  // the tab's markers are the parts

function tabFlag(key) {
    const fallback = key !== TAB_LINE_KEY;
    try {
        const kept = localStorage.getItem(key);
        return kept === null ? fallback : kept !== '0';
    } catch {
        return fallback;
    }
}

function setTabFlag(key, on) {
    try {
        localStorage.setItem(key, on ? '1' : '0');
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderTabs();
    followTab();
}

// The tab time (ms on its own clock) of a time given to alphaTab: the
// inverse of tabMediaMs.
function tabOwnMs(mediaMs) {
    const pairs = tabAligned() ? tabs.sync.pairs : null;
    if (!pairs || pairs.length < 2) return mediaMs;
    let i = 0;
    while (i + 2 < pairs.length && pairs[i + 1][1] <= mediaMs) i++;
    const [[fromTab, fromSong], [toTab, toSong]] = [pairs[i], pairs[i + 1]];
    return fromTab + (mediaMs - fromSong) * (toTab - fromTab) / (toSong - fromSong);
}

// Per bar played: its time span, where it is drawn, its quarter notes, and
// the span of the row it is drawn in; worked out once per layout.
function tabFlow(pane) {
    const lookup = pane.api && pane.api.renderer ? pane.api.renderer.boundsLookup : null;
    const played = playedBars();
    if (!lookup || !played || !tabs.score) return null;
    if (pane.flow && pane.flow.renders === pane.renders && pane.flow.score === tabs.score) return pane.flow;
    const timeline = tabTimeline(tabs.score.tempo, played);
    const bars = timeline.bars.map((bar, k) => {
        const bounds = lookup.findMasterBarByIndex(bar.barIndex);
        const master = tabs.score.masterBars[bar.barIndex];
        const quarters = master ? Math.max(1, Math.round(master.timeSignatureNumerator * 4 / master.timeSignatureDenominator)) : 4;
        return {
            ms: bar.ms, end: k + 1 < timeline.bars.length ? timeline.bars[k + 1].ms : timeline.end,
            box: bounds ? bounds.visualBounds : null, row: bounds ? bounds.realBounds.y : null, quarters,
            // Where the row's staves end: a row is read whole when this is in view.
            bottom: bounds ? bounds.visualBounds.y + bounds.visualBounds.h : null,
            // The tab staff's own box: its top is the first string.
            line: bounds && bounds.bars && bounds.bars[0] ? bounds.bars[0].visualBounds.y : (bounds ? bounds.visualBounds.y : null),
            // The middle of the tab staff, from its first string to its last (the big dot's height).
            middle: tabStaffMiddle(bounds, pane),
        };
    });
    // Each bar's row: from the first bar played on it to the next row's.
    bars.forEach((bar, k) => {
        if (bar.row === null) return;
        let first = k;
        while (first > 0 && bars[first - 1].row === bar.row && bars[first - 1].ms < bar.ms) first--;
        let next = k + 1;
        while (next < bars.length && bars[next].row === bar.row) next++;
        bar.rowStart = bars[first].ms;
        bar.rowEnd = next < bars.length ? bars[next].ms : timeline.end;
        bar.nextRow = next < bars.length && bars[next].row !== null ? bars[next].row : bar.row;
    });
    pane.flow = { renders: pane.renders, score: tabs.score, bars, starts: bars.map(b => b.ms) };
    return pane.flow;
}

// The tab staff's strings: alphaTab draws them as the staff's first lines,
// TAB_STRING_GAP apart at scale 1; its box also holds the rhythm under them.
const TAB_STRING_GAP = 10;
function tabStaffMiddle(bounds, pane) {
    const staff = bounds && bounds.bars && bounds.bars[0];
    if (!staff) return bounds ? bounds.visualBounds.y + bounds.visualBounds.h / 2 : null;
    const track = pane.api && pane.api.tracks ? pane.api.tracks[0] : null;
    const strings = track && track.staves[0] && track.staves[0].tuning ? track.staves[0].tuning.length : 6;
    return staff.visualBounds.y + Math.max(0, strings - 1) * TAB_STRING_GAP / 2;
}

function tabBarAt(flow, ms) {
    const k = Math.max(0, lowerBound(flow.starts, ms + 1e-6) - 1);
    return flow.bars[k] && flow.bars[k].row !== null ? flow.bars[k] : null;
}

function tabSurfaceOffset(pane) {
    const scroll = tabElement(pane.scroll);
    const sheetBox = tabElement(pane.sheet);
    const surface = sheetBox.querySelector('.at-surface') || sheetBox;
    const outer = scroll.getBoundingClientRect();
    const inner = surface.getBoundingClientRect();
    return { left: inner.left - outer.left + scroll.scrollLeft, top: inner.top - outer.top + scroll.scrollTop };
}

// The sheet's rows, in order: {top, bottom} in the scroll's own coordinates.
function tabRowTops(pane, flow) {
    const origin = tabSurfaceOffset(pane).top;
    const rows = new Map();
    for (const bar of flow.bars) {
        if (bar.row === null) continue;
        const bottom = Math.max(rows.get(bar.row) || 0, bar.bottom === null ? bar.row : bar.bottom);
        rows.set(bar.row, bottom);
    }
    return [...rows.keys()].sort((a, b) => a - b).map(row => ({ top: origin + row, bottom: origin + rows.get(row) }));
}

// The page turn (see the notes above): while playing, the bar playing decides.
// Off the screen below, or a seek back to a row above it: that row goes to the
// top. When the first bar of the last row on the screen starts: that row goes
// to the top. Otherwise nothing moves, so the sheet holds still. Paused, only
// a row that changed (a seek) moves it, so the view can be scrolled by hand.
function scrollTabPane(pane, mediaMs) {
    const scroll = tabElement(pane.scroll);
    const flow = tabFlow(pane);
    if (!flow || !scroll.clientHeight) return;
    const bar = tabBarAt(flow, tabOwnMs(mediaMs));
    if (!bar) return;
    const rows = tabRowTops(pane, flow);
    const playing = rows.findIndex(row => Math.abs(row.top - (tabSurfaceOffset(pane).top + bar.row)) < 0.5);
    if (playing < 0) return;
    const changed = playing !== pane.playingRow;
    const previous = pane.playingRow;
    pane.playingRow = playing;
    if (!player.playing && !changed) return;
    const top = scroll.scrollTop;
    const bottom = top + scroll.clientHeight;
    // The rows read whole on the screen: a row cut at the bottom is not the last one.
    const shown = rows.map((row, index) => index).filter(index => rows[index].top >= top - 1 && rows[index].bottom <= bottom);
    const at = shown.indexOf(playing);
    let turnTo = null;
    if (at < 0) {
        if (rows[playing].top >= bottom || (previous !== undefined && previous !== null && playing < previous)) turnTo = playing;
    } else if (at === shown.length - 1 && bar.ms === bar.rowStart) {
        turnTo = playing;  // the last row read whole on the screen starts: it turns to the top
    }
    if (turnTo !== null) scroll.scrollTop = Math.max(0, rows[turnTo].top - TAB_ROW_TOP);
}

// The dot moves with the click: on to the next quarter note when the click's
// beat (the analysis' beat) is heard, not when the tab's own clock says. The
// tab's time of the last beat heard, just past it; `ms` itself with no beat near.
function tabPulseMs(ms) {
    const beats = player.analysis ? songBeats().beats : null;
    if (!beats || beats.length < 2 || !tabAligned()) return ms;
    const start = tabStartSeconds();
    const now = ms / 1000 + start;
    const k = lowerBound(beats, now + 1e-4) - 1;
    if (k < 0 || k + 1 >= beats.length || now - beats[k] > 2 * (beats[k + 1] - beats[k])) return ms;
    const past = Math.max(TAB_PULSE_PAST_MS, TAB_PULSE_REACH * (beats[k + 1] - beats[k]) * 1000);
    return Math.max(0, (beats[k] - start) * 1000 + past);
}
const TAB_PULSE_PAST_MS = 2;  // past the beat, so rounding never puts the dot a quarter back
// A quarter note starting this much of a beat after the beat heard is that beat's
// (one left untied sits a few ms off its beat: the dot waited a whole beat for it).
const TAB_PULSE_REACH = 0.3;

// The quarter-note dot: in the bar playing, at the middle of the quarter note
// playing; small, just above its first string, or (a preference) three times
// as big, centred on the strings and behind them (css .tabs__pulse--big), so
// it doesn't hide what is read. Its opacity is a preference too.
const TAB_PULSE_ABOVE = 9;  // px from the first string up to the small dot's centre
const TAB_PULSE_SIZE_KEY = 'stem_remover.tab_pulse_size';        // 'small' or 'big'
const TAB_PULSE_OPACITY_KEY = 'stem_remover.tab_pulse_opacity';  // 10-100 (%)
const TAB_PULSE_SIZES = ['small', 'big'];

function tabPulseSize() {
    try {
        const kept = localStorage.getItem(TAB_PULSE_SIZE_KEY);
        return TAB_PULSE_SIZES.includes(kept) ? kept : 'small';
    } catch {
        return 'small';
    }
}

// The dot's opacity in %, 10-100 (100 unless set).
function tabPulseOpacity() {
    try {
        const kept = Number(localStorage.getItem(TAB_PULSE_OPACITY_KEY));
        return Number.isFinite(kept) && kept >= 10 && kept <= 100 ? Math.round(kept) : 100;
    } catch {
        return 100;
    }
}

function setTabPulseLook(key, value) {
    try {
        localStorage.setItem(key, String(value));
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderTabs();
    followTab();
}

function drawTabPulse(pane, mediaMs) {
    const scroll = tabElement(pane.scroll);
    if (!pane.pulseDot) {
        pane.pulseDot = document.createElement('div');
        pane.pulseDot.className = 'tabs__pulse';
        pane.pulseDot.setAttribute('aria-hidden', 'true');
        scroll.append(pane.pulseDot);
    }
    const big = tabPulseSize() === 'big';
    pane.pulseDot.classList.toggle('tabs__pulse--big', big);
    pane.pulseDot.style.opacity = String(tabPulseOpacity() / 100);
    const flow = tabFlag(TAB_PULSE_KEY) ? tabFlow(pane) : null;
    const bar = flow ? tabBarAt(flow, tabOwnMs(mediaMs)) : null;
    pane.pulseDot.hidden = !bar || !bar.box;
    if (pane.pulseDot.hidden) return;
    const ms = tabOwnMs(mediaMs);
    const quarter = Math.min(bar.quarters - 1, Math.max(0, Math.floor((ms - bar.ms) / Math.max(1, bar.end - bar.ms) * bar.quarters)));
    const offset = tabSurfaceOffset(pane);
    pane.pulseDot.style.left = `${Math.round(offset.left + bar.box.x + (quarter + 0.5) / bar.quarters * bar.box.w)}px`;
    const top = big && bar.middle !== null ? bar.middle : bar.line - TAB_PULSE_ABOVE;
    pane.pulseDot.style.top = `${Math.round(offset.top + top)}px`;
}

// --- A loop marked on the tab ------------------------------------------------
// alphaTab gives the marked beats as MIDI ticks of the bars as played. A tick
// becomes tab time by the tab's own tempo map (tabTimeline), then song time
// as alphaTab itself maps it to its media: straight between the sync points
// around it (on the tab's own clock when there are none).

// The beats marked become the stretch marked (markStretch): looping stays as
// the loop button left it. A plain click on the tab lets alphaTab drop its
// range (resetPlaybackRangeOnClick), and with it the stretch made here.
function loopFromTabRange(range, pane) {
    if (!player.buffers) return;
    if (!range) {
        if (pane && pane.shiftDown) return;  // a Shift+click: its own range follows
        if (!tabs.rangeLoop || performance.now() - (pane ? pane.clickedAt : -Infinity) > TAB_CLICK_SEEK_MS) return;
        tabs.rangeLoop = null;
        tabs.rangeTicks = null;
        player.loop = null;
        // The click's own seek comes next and plays on; without one, play on here.
        queueMicrotask(() => {
            if (player.playing && player.playedRange && !player.loop) seek(currentPosition());
            else renderPlayer();
        });
        return;
    }
    if (!(range.endTick > range.startTick)) return;
    const start = tabTickToMs(range.startTick);
    const end = tabTickToMs(range.endTick);
    if (start === null || end === null) return;
    const loop = {
        start: Math.max(0, Math.min(player.duration, previewPositionOf(start))),
        end: Math.max(0, Math.min(player.duration, previewPositionOf(end))),
    };
    if (loop.end - loop.start < MIN_LOOP_SECONDS) return;
    tabs.rangeLoop = loop;
    tabs.rangeTicks = { startTick: range.startTick, endTick: range.endTick };
    markStretch({ ...loop });
}

// Shift+click on a beat marks from where the cursor is (or, with a stretch
// marked on the tab, from its far end) to that beat, either way round.
// `pane.shiftFrom` was taken when the button went down, before alphaTab's own
// click dropped its range.
function tabShiftFrom(pane) {
    const ticks = tabs.rangeTicks;
    const marked = tabs.rangeLoop && player.loop && Math.abs(player.loop.start - tabs.rangeLoop.start) < 0.01
        && Math.abs(player.loop.end - tabs.rangeLoop.end) < 0.01;
    if (marked && ticks) return { range: { ...ticks } };
    return pane.api ? { tick: pane.api.tickPosition } : null;
}

// The beat to mark from, for a Shift+click on `beat` at tick `at`, or null.
function tabShiftAnchorTick(from, at) {
    if (!from) return null;
    if (!from.range) return Number.isFinite(from.tick) ? from.tick : null;
    const { startTick, endTick } = from.range;
    // The far end stays: the near one moves to the beat clicked.
    return Math.abs(at - startTick) >= Math.abs(at - endTick) ? startTick : Math.max(startTick, endTick - 1);
}

function extendTabRange(pane, beat) {
    const api = pane.api;
    const cache = api && api.tickCache;
    if (!cache || !beat || !player.buffers) return;
    const at = cache.getBeatStart(beat);
    const anchorTick = tabShiftAnchorTick(pane.shiftFrom, at);
    if (anchorTick === null) return;
    const found = cache.findBeat(new Set(api.tracks.map(track => track.index)), anchorTick);
    const anchor = found ? found.beat : null;
    if (!anchor || anchor === beat) return;
    api.highlightPlaybackRange(anchor, beat);
    api.applyPlaybackRangeFromHighlight();  // playbackRangeChanged: loopFromTabRange
}

// The bars as alphaTab plays them (repeats unrolled), in ticks, or null.
function playedBars() {
    if (!tabs.score) return null;
    const api = tabs.panes[0] && tabs.panes[0].api;
    const lookups = api && api.score === shownScore() && api.tickCache ? api.tickCache.masterBars : null;
    if (lookups && lookups.length) return playedFrom(lookups);
    return scoreBars(tabs.score);
}

function playedFrom(lookups) {
    return lookups.map(l => ({
        index: l.masterBar.index, start: l.start, end: l.end,
        tempoChanges: l.tempoChanges.map(c => ({ tick: c.tick, tempo: c.tempo })),
    }));
}

// The bars as played (repeats unrolled) straight from the score, as the
// view's MIDI would give them: the tab lines up, and lends the song its parts,
// chords and bar lines, before (or without) the TAB view ever drawing it.
const scoreBarsCache = new WeakMap();

function scoreBars(score) {
    if (scoreBarsCache.has(score)) return scoreBarsCache.get(score);
    let played = null;
    try {
        const midi = new alphaTab.midi.MidiFile();
        const generator = new alphaTab.midi.MidiFileGenerator(score, new alphaTab.Settings(),
            new alphaTab.midi.AlphaSynthMidiFileHandler(midi));
        generator.generate();
        played = playedFrom(generator.tickLookup.masterBars);
    } catch {
        played = null;
    }
    const bars = played && played.length ? played : null;
    scoreBarsCache.set(score, bars);
    return bars;
}

// --- Parts from the tab's markers ------------------------------------------
// A lined-up tab's section markers ("Intro", "Verse 1", "Chorus") are the
// song's parts, named so, in place of the analysis' (which found the tabs'
// markers with F 0.55, a third of its boundaries far from any): the buttons
// under the waveform, the chord sheet's parts and looping a part follow them.
// Markers alike but for a number ("Verse 1", "Verse 2") share a letter.

const TAB_PART_NAME_MAX = 40;

function tabPartKey(name) {
    return name.toLowerCase().replace(/[\s\d.#()-]+$/, '').trim() || name.toLowerCase();
}

// [{start, end, label, name}] in song seconds, or null (no tab lined up, fewer
// than two markers, or the preference off).
function tabSections() {
    if (!tabFlag(TAB_SECTIONS_FROM_KEY) || !tabAligned() || tabs.key !== player.key) return null;
    const sync = tabs.sync;
    const nudge = tabs.settings ? tabs.settings.nudge_beats : 0;
    const cache = tabs.partsCache;
    if (cache && cache.sync === sync && cache.pairs === sync.pairs && cache.nudge === nudge) return cache.parts;
    const played = playedBars();
    if (!played) return null;
    const timeline = tabTimeline(tabs.score.tempo, played);
    const at = ms => tabMediaMs(ms) / 1000 + tabStartSeconds();
    const marks = [];
    for (const bar of timeline.bars) {
        const master = tabs.score.masterBars[bar.barIndex];
        const section = master && master.section;
        const name = section ? String(section.text || section.marker || '').trim().slice(0, TAB_PART_NAME_MAX) : '';
        const start = at(bar.ms);
        if (name && (!marks.length || start > marks[marks.length - 1].start)) marks.push({ start: Math.max(0, start), name });
    }
    let parts = null;
    if (marks.length >= 2) {
        const end = at(timeline.end);
        const labels = new Map();
        parts = [];
        marks.forEach((mark, i) => {
            const key = tabPartKey(mark.name);
            if (!labels.has(key) && labels.size < 26) labels.set(key, { label: labels.size, name: mark.name.replace(/[\s\d.#()-]+$/, '') || mark.name });
            const found = labels.get(key) || { label: 25, name: mark.name };
            const stop = i + 1 < marks.length ? marks[i + 1].start : Math.max(end, mark.start + 1);
            parts.push({ start: mark.start, end: stop, label: found.label, name: found.name });
        });
    }
    tabs.partsCache = { sync, pairs: sync.pairs, nudge, parts };
    return parts;
}

// The name the tab gives a part's letter, or ''.
function tabPartName(label) {
    const parts = tabSections();
    const part = parts && parts.find(p => p.label === label);
    return part ? part.name : '';
}

// The parts changed source: what draws them, again.
function tabPartsChanged() {
    if (typeof renderSections === 'function') renderSections();
    if (typeof renderChordSheet === 'function') renderChordSheet();
}

// The tab's bar lines (repeats unrolled, then its end) in preview seconds,
// once it is lined up with this song; else null (waveform.js snaps loops to them).
function tabBarTimes() {
    if (!tabAligned() || tabs.key !== player.key) return null;
    const played = playedBars();
    if (!played) return null;
    const timeline = tabTimeline(tabs.score.tempo, played);
    return [...timeline.bars.map(bar => bar.ms), timeline.end]
        .map(ms => previewPositionOf(tabMediaMs(ms))).sort((a, b) => a - b);
}

// The bars played as the chords' bar grid reads them (sheet.js barStarts):
// {lines, quarters}: each bar's start, then the tab's end, in song seconds
// (100% tempo), and each bar's quarter notes (its time signature). The same
// object until the sync or the nudge changes; null when no tab is lined up.
function tabBarLines() {
    if (!tabAligned() || tabs.key !== player.key) return null;
    const sync = tabs.sync;
    const nudge = tabs.settings ? tabs.settings.nudge_beats : 0;
    const cache = tabs.barLinesCache;
    if (cache && cache.sync === sync && cache.pairs === sync.pairs && cache.nudge === nudge) return cache.bars;
    const played = playedBars();
    if (!played) return null;
    const timeline = tabTimeline(tabs.score.tempo, played);
    const songAt = ms => tabMediaMs(ms) / 1000 + tabStartSeconds();
    const lines = [...timeline.bars.map(bar => songAt(bar.ms)), songAt(timeline.end)];
    const masters = tabs.score.masterBars || [];
    const quarters = timeline.bars.map((bar) => {
        const master = masters[bar.barIndex];
        return master ? Math.max(1, Math.round(master.timeSignatureNumerator * 4 / master.timeSignatureDenominator)) : 4;
    });
    const bars = lines.every((line, i) => i === 0 || line >= lines[i - 1]) ? { lines, quarters } : null;
    tabs.barLinesCache = { sync, pairs: sync.pairs, nudge, bars };
    return bars;
}

// Tab time to the time of its media (what followTab gives alphaTab): straight
// between the sync points around it, the same when there are none.
function tabMediaMs(tabMs) {
    const pairs = tabAligned() ? tabs.sync.pairs : null;
    if (!pairs || pairs.length < 2) return tabMs;
    let i = 0;
    while (i + 2 < pairs.length && pairs[i + 1][0] <= tabMs) i++;
    const [[fromTab, fromSong], [toTab, toSong]] = [pairs[i], pairs[i + 1]];
    return fromSong + (tabMs - fromTab) * (toSong - fromSong) / (toTab - fromTab);
}

// The tab time (ms of its media, as followTab gives it) of a tick, or null.
function tabTickToMs(tick) {
    const played = playedBars();
    if (!played) return null;
    const timeline = tabTimeline(tabs.score.tempo, played);
    // alphaTab ends a range a little before its last beat ends: a tick that
    // close to a bar's end is that end.
    const near = played.find(bar => bar.end - tick > 0 && bar.end - tick <= TAB_RANGE_SNAP_TICKS);
    if (near) tick = near.end;
    let k = played.findIndex(bar => tick >= bar.start && tick < bar.end);
    if (k < 0) k = tick >= played[played.length - 1].end ? played.length - 1 : 0;
    const tabMs = tick >= played[k].end ? timeline.end : timeline.msAt(k, tick);
    return tabMediaMs(tabMs);
}

// --- Chords over the tab -----------------------------------------------------
// The chords the analysis heard (app/waveform.js) are named above the tab,
// each where it starts within its bar, by the same mapping the cursor
// follows. A bar played more than once (a repeat) shows its first time.

const TAB_CHORDS_KEY = 'stem_remover.tab_chords';
const TAB_CHORD_ABOVE = 15;  // px from the label's top to the bar's
const TAB_CHORD_GAP = 4;     // px between names on one line
const TAB_CHORD_FIRST_ROW_LIFT = 16;  // px more on the first row, over the tuning text
const TAB_CHORD_SNAP = 0.1;  // of a bar: a change this close before a bar line starts that bar

// [{barIndex, fraction, chord}]: the chord changes in each bar's first time
// played, fraction 0-1 of the way through it. `bars` are tabTimeline's,
// `songSecondsOf` gives a tab time's original song time.
function tabChordMarks(bars, end, chords, songSecondsOf) {
    const marks = [];
    bars.forEach((bar, k) => {
        if (bar.occurrence !== 0) return;
        const from = songSecondsOf(bar.ms);
        const to = songSecondsOf(k + 1 < bars.length ? bars[k + 1].ms : end);
        if (!(to > from)) return;
        // A change heard just before a bar line (the last TAB_CHORD_SNAP of
        // the bar) is the next bar's: chords tend to land a hair early.
        const early = TAB_CHORD_SNAP * (to - from);
        for (const chord of chords) {
            const opening = k === 0 && chord.start + early < from && chord.end > from;  // already sounding
            if (!opening && !(chord.start + early >= from && chord.start + early < to)) continue;
            marks.push({ barIndex: bar.barIndex, fraction: Math.max(0, (chord.start - from) / (to - from)), chord });
        }
    });
    return marks;
}

// The colours alphaTab paints a look in; "theme" reads the page theme's
// (styles.css --tab-*), so the tab matches whatever theme is on.
function tabResources(name) {
    return name === 'theme' ? themeTabColours() : { ...TAB_THEMES[name] };
}

function themeTabColours() {
    const style = getComputedStyle(document.body);
    const read = (variable, fallback) => style.getPropertyValue(variable).trim() || fallback;
    const ink = read('--tab-ink', TAB_THEMES.sepia.mainGlyphColor);
    return {
        mainGlyphColor: ink,
        secondaryGlyphColor: read('--tab-ink-soft', ink),
        staffLineColor: read('--tab-staff', TAB_THEMES.sepia.staffLineColor),
        barSeparatorColor: read('--tab-bar', TAB_THEMES.sepia.barSeparatorColor),
        barNumberColor: read('--tab-number', TAB_THEMES.sepia.barNumberColor),
        scoreInfoColor: ink,
    };
}

// Repaint the panes in the current look (after the page theme changed, the
// "theme" look's colours did too).
function repaintTabs() {
    for (const pane of tabs.panes) {
        if (!pane.api) continue;
        pane.api.settings.fillFromJson({ display: { resources: tabResources(tabTheme()) } });
        pane.api.updateSettings();
        // A full drawing, not a repaint: alphaTab lays out some texts (the tuning,
        // the score's words) once, in the colours of that time, and a repaint keeps them.
        pane.drawn = null;
    }
    drawTab();
}

function tabTheme() {
    if (tabs.theme === null) {
        let stored = null;
        try {
            stored = localStorage.getItem(TAB_THEME_KEY);
        } catch {
            // Blocked storage: the default look.
        }
        tabs.theme = Object.hasOwn(TAB_THEMES, stored) ? stored : TAB_THEME_DEFAULT;
    }
    return tabs.theme;
}

// A look picked: alphaTab repaints every pane drawn with its colours.
function setTabTheme(name) {
    if (!Object.hasOwn(TAB_THEMES, name) || name === tabTheme()) return;
    tabs.theme = name;
    try {
        localStorage.setItem(TAB_THEME_KEY, tabs.theme);
    } catch {
        // The choice lasts as long as the page.
    }
    repaintTabs();
    renderTabs();
}

function tabChordsShown() {
    try {
        return localStorage.getItem(TAB_CHORDS_KEY) === '1';  // off until asked for
    } catch {
        return false;
    }
}

function toggleTabChords() {
    try {
        localStorage.setItem(TAB_CHORDS_KEY, tabChordsShown() ? '0' : '1');
    } catch {
        // Blocked storage: the choice lasts as long as the page.
        tabs.chordsOff = !tabs.chordsOff;
    }
    renderTabs();
    followTab();
}

// What the names depend on: redrawn when any of it changes.
function tabChordSource(pane) {
    const shift = player.shifter ? semitones : (player.settings ? player.settings.semitones : 0);
    return [pane.renders, tabs.sync, tabs.settings && tabs.settings.nudge_beats, player.analysis,
        shift, lang, tabChordsShown() && !tabs.chordsOff];
}

function drawTabChords(pane) {
    const source = tabChordSource(pane);
    if (pane.chordSource && pane.chordSource.every((value, i) => value === source[i])) return;
    pane.chordSource = source;
    const scroll = tabElement(pane.scroll);
    if (!pane.chordLayer) {
        pane.chordLayer = document.createElement('div');
        pane.chordLayer.className = 'tabs__chords';
        pane.chordLayer.setAttribute('aria-hidden', 'true');
        scroll.append(pane.chordLayer);
    }
    const layer = pane.chordLayer;
    const lookup = pane.api && pane.api.renderer ? pane.api.renderer.boundsLookup : null;
    const played = playedBars();
    const chords = typeof chordsOfSong === 'function' ? chordsOfSong() : [];
    if (!source[source.length - 1] || !lookup || !played || !chords.length) {
        layer.replaceChildren();
        return;
    }
    const timeline = tabTimeline(tabs.score.tempo, played);
    const marks = tabChordMarks(timeline.bars, timeline.end, chords,
        (tabMs) => tabMediaMs(tabMs) / 1000 + tabStartSeconds());
    const sheetBox = tabElement(pane.sheet);
    const surface = sheetBox.querySelector('.at-surface') || sheetBox;
    const outer = scroll.getBoundingClientRect();
    const inner = surface.getBoundingClientRect();
    const left = inner.left - outer.left + scroll.scrollLeft;
    const top = inner.top - outer.top + scroll.scrollTop;
    const firstRow = lookup.staffSystems && lookup.staffSystems[0] ? lookup.staffSystems[0].realBounds.y : null;
    const freeFrom = new Map();  // per line (its top): where the next name may start
    const labels = [];
    for (const mark of marks) {
        const bar = lookup.findMasterBarByIndex(mark.barIndex);
        if (!bar || !bar.visualBounds) continue;
        const box = bar.visualBounds;
        const x = left + box.x + mark.fraction * box.w;
        // The first row has the tuning text over its bars: names go above it.
        const lift = bar.realBounds && bar.realBounds.y === firstRow ? TAB_CHORD_FIRST_ROW_LIFT : 0;
        const y = Math.round(top + box.y - TAB_CHORD_ABOVE - lift);
        if (x < (freeFrom.get(y) ?? -Infinity)) continue;
        const name = chordName(mark.chord);
        const label = createElement('span', 'tabs__chord', name);
        label.style.left = `${Math.round(x)}px`;
        label.style.top = `${y}px`;
        labels.push(label);
        freeFrom.set(y, x + name.length * 8 + TAB_CHORD_GAP);  // 8 px: a character of its 12 px mono
    }
    layer.replaceChildren(...labels);
}

function clearTabRange() {
    tabs.rangeLoop = null;
    tabs.rangeTicks = null;
    for (const pane of tabs.panes) {
        if (pane.api && pane.api.playbackRange) pane.api.playbackRange = null;
        if (pane.api) pane.api.clearPlaybackRangeHighlight();
    }
}

// --- Chords from the tab ------------------------------------------------------
// A tab lined up with the song says its chords better than the audio can: they
// are read from its notes (every pitched track) on its quarter notes, and
// placed in the song by the sync the cursor follows. As analysis.chords does,
// a chord is chosen for whole stretches, each change costing TAB_CHORD_SWITCH;
// but a stretch is judged by all its notes together (tab notes stop dead, so
// an arpeggio's are never heard at once, beat by beat), and a bass note on the
// root adds TAB_CHORD_BASS per beat. Bass tracks only give that: a held bass
// note would outweigh the chord, and a fifth's root (A over D) pass for D5. Where the tab doesn't reach, the audio's
// chords stay (chordsOfSong, app/waveform.js).

const TAB_CHORD_SWITCH = 0.15;  // analysis._CHORD_SWITCH
const TAB_CHORD_BASS = 0.2;     // analysis._BASS_ROOT
const TAB_CHORD_BASS_BELOW = 55;  // MIDI: a lowest note under G3 is a bass note
const TAB_CHORD_REST_MS = 2000;   // a rest this short between two stretches on one root joins them
const TAB_CHORD_HOLD = 8;         // seconds: a chord stays shown over a rest this long, to the next
const TAB_CHORD_MAX_STEPS = 16; // analysis._CHORD_MAX_STEPS
const TAB_CHORD_INTERVALS = { maj: [0, 4, 7], min: [0, 3, 7], '5': [0, 7] };  // analysis.QUALITIES
// Every chord as a unit vector: the tab's notes are notes, no harmonics to allow for.
const TAB_CHORD_TEMPLATES = Array.from({ length: 12 }, (_, root) => Object.entries(TAB_CHORD_INTERVALS)
    .map(([quality, intervals]) => {
        const row = new Array(12).fill(0);
        for (const i of intervals) row[(root + i) % 12] = 1 / Math.sqrt(intervals.length);
        return { root, quality, row };
    })).flat();

// Per quarter note of every bar played: {from, to} in tab ms, the pitch
// classes the other tracks sound (overlap-weighted ticks) and the bass note's
// (the lowest of all, if under TAB_CHORD_BASS_BELOW), or null.
function tabChordSteps(score, played, timeline) {
    const isBass = (track) => isStringedTrack(track) && trackInstrument(track) === 'bass';
    const basses = score.tracks.filter(isBass);
    const others = score.tracks.filter(track => !isBass(track));
    const cache = new Map();
    const steps = [];
    played.forEach((bar, k) => {
        if (!cache.has(bar.index)) {
            cache.set(bar.index, [
                ...pitchClassesOf(score, bar.index, others),
                ...pitchClassesOf(score, bar.index, basses).map(note => ({ ...note, bass: true })),
            ]);
        }
        const notes = cache.get(bar.index);
        const length = bar.end - bar.start;
        for (let from = 0; from < length; from += TAB_TICKS_PER_QUARTER) {
            const to = Math.min(length, from + TAB_TICKS_PER_QUARTER);
            const row = new Array(12).fill(0);
            let lowest = null;
            for (const note of notes) {
                const overlap = Math.min(to, note.end) - Math.max(from, note.start);
                if (overlap <= 0) continue;
                if (!note.bass) row[note.pc] += overlap;
                if (lowest === null || note.midi < lowest.midi) lowest = note;
            }
            steps.push({
                from: timeline.msAt(k, bar.start + from), to: timeline.msAt(k, bar.start + to),
                row, lowest: lowest && lowest.midi < TAB_CHORD_BASS_BELOW ? lowest.pc : null,
            });
        }
    });
    return steps;
}

// The chords of the steps: [{from, to, root, quality}] in tab ms, by the
// segmentation analysis.chords uses; stretches on one root join (across a rest
// up to TAB_CHORD_REST_MS: strums with a breath between are one chord), named
// by the triad heard longest, else the power chord.
function chordsFromSteps(steps) {
    const n = steps.length;
    // Running sums: a stretch's notes, and per root its beats with that bass.
    const notes = [new Array(12).fill(0)];
    const basses = [new Array(12).fill(0)];
    for (const step of steps) {
        notes.push(notes[notes.length - 1].map((v, i) => v + step.row[i]));
        basses.push(basses[basses.length - 1].map((v, i) => v + (step.lowest === i ? 1 : 0)));
    }
    const best = new Array(n + 1).fill(-Infinity);
    best[0] = 0;
    const came = new Array(n + 1).fill(0);
    const pick = new Array(n + 1).fill(-1);
    let run = 0;
    for (let j = 1; j <= n; j++) {
        if (!steps[j - 1].row.some(v => v > 0)) {  // nothing sounds: no chord
            [best[j], came[j], pick[j], run] = [best[j - 1], j - 1, -1, 0];
            continue;
        }
        run += 1;
        for (let len = 1; len <= Math.min(run, TAB_CHORD_MAX_STEPS); len++) {
            const a = j - len;
            const sum = notes[j].map((v, i) => v - notes[a][i]);
            const norm = Math.hypot(...sum);
            for (let c = 0; c < TAB_CHORD_TEMPLATES.length; c++) {
                const t = TAB_CHORD_TEMPLATES[c];
                const fit = len * t.row.reduce((acc, v, i) => acc + v * sum[i], 0) / norm
                    + TAB_CHORD_BASS * (basses[j][t.root] - basses[a][t.root]);
                const total = best[a] + fit - TAB_CHORD_SWITCH;
                if (total > best[j]) [best[j], came[j], pick[j]] = [total, a, c];
            }
        }
    }
    const stretches = [];
    for (let j = n; j > 0; j = came[j]) stretches.push([came[j], j, pick[j]]);
    const runs = [];
    for (const [a, b, c] of stretches.reverse()) {
        if (c < 0) continue;
        const { root, quality } = TAB_CHORD_TEMPLATES[c];
        const last = runs[runs.length - 1];
        const from = steps[a].from;
        const to = steps[b - 1].to;
        if (last && last.root === root && from - last.to < TAB_CHORD_REST_MS) {
            last.to = to;
        } else {
            runs.push({ from, to, root, time: {} });
        }
        const heard = runs[runs.length - 1].time;
        heard[quality] = (heard[quality] || 0) + to - from;
    }
    return runs.map(r => {
        const triads = Object.entries(r.time).filter(([q]) => q !== '5');
        const quality = triads.length ? triads.sort((x, y) => y[1] - x[1])[0][0] : '5';
        return { from: r.from, to: r.to, root: r.root, quality };
    });
}

// --- The tab's chord track ---------------------------------------------------
// Official tabs (Ultimate Guitar's "-official-" GPX files) carry a hidden
// track, TAB_CHORD_TRACK, with the transcriber's chord name on each beat a
// chord starts, as a song book writes them: shown in place of the chords read
// off the notes. Names are as fingered: a capo or a tuning down moves what
// sounds (written Em7, heard F#m7 with a capo on 2), so they are moved by
// the semitones that let their notes take most of what the other tracks play
// (chordTrackShift). Each change then goes where the stems change harmony
// (POST /api/library/<key>/chord-times, chord_timing.py). Measured against the
// user's ear (2026-11-23, 10 songs, 356 changes): names right in 96% of those
// judged; on time 78% as the alignment placed them, 83% once moved.
// Changes next to a chord under a beat long stay (chord_timing.MIN_SPAN_BEATS).
const TAB_CHORD_TRACK = '@$Chords$@';
// Each quality's notes from the root (chord_timing.NOTES).
const TAB_CHORD_NOTES = {
    maj: [0, 4, 7], min: [0, 3, 7], 5: [0, 7], 7: [0, 4, 7, 10], min7: [0, 3, 7, 10],
    maj7: [0, 4, 7, 11], sus2: [0, 2, 7], sus4: [0, 5, 7], dim: [0, 3, 6],
};
const TAB_NOTE_PCS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const TAB_CHORD_NAME_MAX = 40;  // characters of a chord name read

function notePc(text) {
    let pc = TAB_NOTE_PCS[text[0].toUpperCase()];
    for (const sign of text.slice(1)) pc += sign === '#' ? 1 : -1;
    return ((pc % 12) + 12) % 12;
}

// A chord track's name -> {root, quality, bass (a pitch class, or null)} in
// the page's chords (9, 11 and 13 read as 7; 6, add9 and
// aug as major; m7b5 as dim), or null when it names none ("N.C.").
function parseChordName(name) {
    const text = String(name || '').slice(0, TAB_CHORD_NAME_MAX);
    const m = /^\s*([A-Ga-g][#b]*)([^/]*?)(?:\/([A-Ga-g][#b]*))?\s*$/.exec(text);
    if (!m) return null;
    const rest = m[2].replace(/[()]/g, '');
    let quality = 'maj';
    if (/^(maj7|7M|M7|Maj7|ma7|Δ)/.test(rest)) quality = 'maj7';
    else if (/^(m7b5|ø|dim|°|o7)/.test(rest)) quality = 'dim';
    else if (/^(m7|min7|-7)/.test(rest)) quality = 'min7';
    else if (/^(m|min|-)(?!aj)/.test(rest)) quality = 'min';
    else if (rest.includes('sus2')) quality = 'sus2';
    else if (rest.includes('sus')) quality = 'sus4';
    else if (/^5/.test(rest)) quality = '5';
    else if (/^(7|9|11|13)/.test(rest)) quality = '7';
    return { root: notePc(m[1]), quality, bass: m[3] ? notePc(m[3]) : null };
}

// [{ms, name}] of the chord track's names in the order played (tab ms), or
// null without one.
function tabChordTrackEvents(score, played, timeline) {
    const track = score.tracks.find(t => String(t.name || '') === TAB_CHORD_TRACK);
    if (!track) return null;
    const events = [];
    played.forEach((bar, k) => {
        for (const staff of track.staves) {
            const notes = staff.bars[bar.index];
            if (!notes || !staff.chords) continue;
            for (const voice of notes.voices) {
                for (const beat of voice.beats) {
                    const chord = beat.chordId ? staff.chords.get(beat.chordId) : null;
                    if (chord) {
                        events.push({ ms: timeline.msAt(k, bar.start + beat.playbackStart), name: String(chord.name || '') });
                    }
                }
            }
        }
    });
    events.sort((a, b) => a.ms - b.ms);
    return events.length ? events : null;
}

// The semitones a chord track's names sit from what sounds (a capo, a tuning
// down): the shift whose chords' notes take the largest share of the notes
// the tab's other tracks play under them (vocals left out), weighed by length.
function chordTrackShift(score, played, timeline, spans) {
    const tracks = score.tracks.filter(t => !/vocal|voice|@\$/i.test(String(t.name || '')));
    const notes = tabNotes(score, played, timeline, (s, index) => pitchClassesOf(s, index, tracks));
    const fits = new Array(12).fill(0);
    for (const span of spans) {
        const heard = new Array(12).fill(0);
        for (const n of notes) {
            const overlap = Math.min(span.to, n.end) - Math.max(span.from, n.start);
            if (overlap > 0) heard[n.pc] += overlap;
        }
        const total = heard.reduce((a, b) => a + b, 0);
        if (!total) continue;
        for (let k = 0; k < 12; k++) {
            const share = TAB_CHORD_NOTES[span.quality].reduce((a, i) => a + heard[(span.root + k + i) % 12], 0);
            fits[k] += (share / total) * (span.to - span.from);
        }
    }
    return fits.indexOf(Math.max(...fits));
}

// The chord track's chords in song seconds, as heard: [{start, end, root,
// quality, bass}], each held until the next name; null without a track.
function tabTrackChords(sync, songAt) {
    const events = tabChordTrackEvents(tabs.score, sync.played, sync.timeline);
    if (!events) return null;
    const spans = [];
    events.forEach((e, i) => {
        const to = i + 1 < events.length ? events[i + 1].ms : sync.timeline.end;
        const chord = parseChordName(e.name);
        if (!chord || !(to > e.ms)) return;
        const last = spans[spans.length - 1];
        if (last && last.to === e.ms && last.root === chord.root && last.quality === chord.quality
            && last.bass === chord.bass) {
            last.to = to;
        } else {
            spans.push({ from: e.ms, to, ...chord });
        }
    });
    if (!spans.length) return null;
    const shift = chordTrackShift(tabs.score, sync.played, sync.timeline, spans);
    const chords = [];
    for (const span of spans) {
        const start = Math.round(Math.max(0, songAt(span.from)) * 1000) / 1000;
        const end = Math.round(songAt(span.to) * 1000) / 1000;
        const last = chords[chords.length - 1];
        if (!(end > start) || (last && start < last.end)) continue;
        chords.push({
            start, end, root: (span.root + shift) % 12, quality: span.quality,
            bass: span.bass === null ? null : (span.bass + shift) % 12,
        });
    }
    return chords.length ? chords : null;
}

// Ask the server where the stems change at each of the track's changes; the
// cache's chords are replaced by the moved ones if it still holds them.
function retimeTabChords(cache, key) {
    const chords = cache.chords;
    const body = { chords: chords.map(c => [c.start, c.root, c.quality]) };
    postApi(`/api/library/${encodeURIComponent(key)}/chord-times`, jsonBody(body))
        .then(response => (response.ok ? response.json() : null))
        .then((data) => {
            const starts = data && Array.isArray(data.starts) ? data.starts : null;
            if (!starts || tabs.chordCache !== cache || cache.chords !== chords || starts.length !== chords.length) return;
            if (!starts.every((s, i) => Number.isFinite(s) && s >= 0 && (i === 0 || s > starts[i - 1]))) return;
            cache.chords = chords.map((c, i) => ({
                ...c, start: starts[i], end: i + 1 < chords.length ? starts[i + 1] : c.end,
            }));
        })
        .catch(() => {});
}

// The tab's chords in song seconds (100% tempo), as analysis.chords gives
// them, each held over a rest up to TAB_CHORD_HOLD (a song book shows the
// chord until the next); null while the tab isn't lined up with this song,
// or when the preferences say to show the audio's.
function tabSongChords() {
    const sync = tabs.sync;
    if (!tabFlag(TAB_CHORDS_FROM_KEY)) return null;
    if (!tabs.score || tabs.key !== player.key || !tabAligned() || !sync.played || !sync.timeline) return null;
    const nudge = tabs.settings ? tabs.settings.nudge_beats : 0;
    const cached = tabs.chordCache;
    if (cached && cached.sync === sync && cached.pairs === sync.pairs && cached.nudge === nudge) return cached.chords;
    const songAt = (ms) => tabMediaMs(ms) / 1000 + tabStartSeconds();
    const named = tabTrackChords(sync, songAt);
    if (named) {
        tabs.chordCache = { sync, pairs: sync.pairs, nudge, chords: named };
        retimeTabChords(tabs.chordCache, player.key);
        return tabs.chordCache.chords;
    }
    // Without a chord track: the rules that read triads off the notes.
    const found = chordsFromSteps(tabChordSteps(tabs.score, sync.played, sync.timeline));
    const chords = [];
    for (const c of found) {
        const start = Math.max(0, songAt(c.from));
        const end = songAt(c.to);
        const last = chords[chords.length - 1];
        if (!(end > start) || (last && start < last.end)) continue;
        chords.push({ start: Math.round(start * 1000) / 1000, end: Math.round(end * 1000) / 1000,
            root: c.root, quality: c.quality });
    }
    chords.forEach((chord, i) => {
        const next = chords[i + 1];
        if (next && next.start - chord.end < TAB_CHORD_HOLD) chord.end = next.start;
    });
    tabs.chordCache = { sync, pairs: sync.pairs, nudge, chords: chords.length ? chords : null };
    return tabs.chordCache.chords;
}

// --- Alignment --------------------------------------------------------------
// The song's chroma comes every `chroma_hop` seconds (analysis.py); the tab's
// is made on the same grid from its notes, timed by its own tempo map. DTW
// lines the two up: on a time grid the tab and the song keep about the same
// pace everywhere, even where a tab changes tempo. Each bar played then gets
// a sync point: the song time its first tick lines up with.

// Line the drawn tab up with the song, once alphaTab knows the order its bars
// play in (repeats included) and their tempos. The sync points are the
// score's: a side drawn later reads them as it is drawn.
// The tab lined up once its song's analysis is in: whether or not the TAB
// view is shown (the parts, chords and bars come from it everywhere).
function alignTabIfDue() {
    if (tabs.score && tabs.key === player.key && player.analysis
        && (!tabs.sync || tabs.sync.score !== tabs.score || tabs.sync.analysis !== player.analysis
            || (!tabs.sync.heard && stemSounds(player.analysis)))) {
        alignTab();  // once more when the stems' audio is in (see "Where an instrument comes in")
    }
}

function alignTab() {
    const bars = playedBars();
    if (!bars) return;
    const analysis = player.analysis;
    let points = null;
    let result = null;
    let played = null;
    let timeline = null;
    let locked = null;
    const hop = analysis.chromaHop;
    const guide = tabs.lyricGuide && tabs.lyricGuide.score === tabs.score && tabs.lyricGuide.pairs
        ? tabs.lyricGuide : null;
    if (analysis.chroma) {
        played = bars;
        timeline = tabTimeline(tabs.score.tempo, played);
        ({ result, points, locked } = lineUpTab(tabs.score, analysis, played, timeline, guide && guide.pairs));
    }
    if (!timeline) {
        played = bars;
        timeline = tabTimeline(tabs.score.tempo, played);
    }
    // [tab ms, song ms] per sync point: how alphaTab maps tab time to the song's.
    const base = points ? (locked ? locked.base : pointPairs(points, timeline)) : null;
    tabs.sync = { score: tabs.score, analysis, points: null, pairs: null, base, aligned: Boolean(points),
        result, played, timeline, hop, guide, heard: Boolean(stemSounds(analysis)),
        // What the tie did, for measuring it: song ms per quarter, before and after.
        lock: locked ? { quarters: locked.times.length, tied: locked.tied, moved: locked.moved,
            times: locked.times, estimates: locked.estimates,
            phase: locked.phase ? { moved: locked.phase.moved, shifts: locked.phase.shifts } : null } : null };
    applySync();
    pickTrackByStem();
    judgeTabFit();
    if (!guide && analysis.chroma) timeTabLyrics(tabs.sync);
}

// The tab lined up with the song: its harmony against the analysis' chroma
// by DTW (guided, when `guidePairs` [tab ms, song ms] are given, toward where
// the tab's words are sung), then every quarter note tied to a tracked beat
// and the bar lines put on the first beats. {result, points, locked}; points
// null when it did not line up.
function lineUpTab(score, analysis, played, timeline, guidePairs = null, {
    tolerance = TAB_GUIDE_TOLERANCE, weight = TAB_GUIDE_WEIGHT } = {}) {
    const hop = analysis.chromaHop;
    // A tab written at half (or double) the song's tempo lasts about
    // twice (half) as long: aligned on its clock scaled to fit.
    const scale = tabTimeScale(timeline.end / 1000, analysis.chroma.length * hop);
    const notes = tabNotes(score, played, timeline)
        .map(n => ({ pc: n.pc, start: n.start * scale, end: n.end * scale }));
    const rows = frameRows(notes, Math.ceil(timeline.end * scale / 1000 / hop), hop);
    const tabFrameOf = ms => ms * scale / 1000 / hop;
    const guide = guideRows(guidePairs, rows.length, tabFrameOf, ms => ms / 1000 / hop);
    let result = alignFrames(rows, analysis.chroma, guide, tolerance / hop, weight);
    // Where a stem comes in after silence, the tab's first note for it is there.
    let entries = result ? tabEntries(score, analysis, played, timeline, result.positions, tabFrameOf) : [];
    while (entries.length) {
        const pairs = [...(guidePairs || []), ...entryPairs(entries, hop, tabFrameOf)];
        const steered = alignFrames(rows, analysis.chroma, guideRows(pairs, rows.length, tabFrameOf, ms => ms / 1000 / hop),
            tolerance / hop, weight);
        if (!steered) break;
        const kept = entries.filter(entry => Math.abs(songTimeOf(steered.positions, tabFrameOf(entry.tab)) * hop * 1000
            - entry.song) <= TAB_ENTRY_HONORED_MS);
        if (kept.length === entries.length) {
            result = steered;
            break;
        }
        // The harmony would not have one there: it was not believed. The rest
        // guide only while one of them is off.
        entries = kept.some(entry => Math.abs(entry.guessed - entry.song) > TAB_ENTRY_OFF_MS) ? kept : [];
    }
    let points = null;
    let locked = null;
    if (result && result.contrast <= TAB_MAX_CONTRAST && result.cost <= TAB_MAX_COST) {
        points = syncPoints(timeline.bars, ms => songTimeOf(result.positions, ms * scale / 1000 / hop) * hop);
    }
    if (points) {
        // Every quarter note: where the alignment puts it, then tied to the
        // song's tracked beats (lockToBeats).
        const quarters = tabQuarters(played, timeline);
        const estimates = quarters.map(ms => songTimeOf(result.positions, ms * scale / 1000 / hop) * hop * 1000);
        const beatsMs = analysis.beats.map(b => b * 1000);
        locked = lockToBeats(estimates, beatsMs, drumParity(analysis));
        locked.phase = tabs.phaseOff ? null
            : barPhase(locked.times, quarterCounts(played), beatsMs, analysis.accents, analysis.chroma, hop);
        if (locked.phase) locked.times = locked.phase.times;
        locked.base = quarters.map((ms, i) => [ms, locked.times[i]]);
    }
    return { result, points, locked };
}

// --- Lining up by the tab's lyrics ---------------------------------------------
// A tab whose vocal track carries the lyrics (a syllable on each sung beat, as
// most of Ultimate Guitar's do) is lined up by them too. Once the harmony has
// lined it up, its words go to the server in lines, each with the song time
// the alignment gives it (POST /api/library/<key>/tab-words): the speech
// aligner looks for each line within 8 s of there and says when every word is
// sung. Those [tab ms, song ms] pairs then guide the DTW (`warp`): a tab frame
// holding a word costs more the further the path takes it from where the word
// is sung, past `TAB_GUIDE_TOLERANCE`. The harmony still rules between words
// and where nobody sings; the beat tie and the bar phase follow as before.
// Asked once per tab; the server keeps the answer. Off with the lyrics' AI
// preference (lyricWordsOn).

const TAB_LYRIC_GAP_MS = 1500;   // a new line where the tab's words pause this long
const TAB_LYRIC_LINE_WORDS = 12; // and at most this many words a line
const TAB_LYRIC_MIN_PAIRS = 12;  // fewer words timed: lined up by the harmony alone
const TAB_GUIDE_TOLERANCE = 0.25; // s a word may sit from where it is sung at no cost (0.4, 0.8: worse)
const TAB_GUIDE_WEIGHT = 1;      // cost of a tab frame with words, wholly off where they are sung

// The track with the most syllables on its beats, or null.
function tabLyricTrack(score) {
    let best = null;
    let most = 0;
    for (const track of score.tracks) {
        let count = 0;
        for (const staff of track.staves) {
            for (const bar of staff.bars) {
                for (const voice of bar.voices) {
                    for (const beat of voice.beats) if (lyricOf(beat.lyrics, 0)) count += 1;
                }
            }
        }
        if (count > most) {
            best = track;
            most = count;
        }
    }
    return best;
}

// A beat's syllable on the `occurrence`-th time its bar is played: that pass's
// line of lyrics where the tab has one, else its first.
function lyricOf(lyrics, occurrence) {
    if (!Array.isArray(lyrics)) return '';
    const own = lyrics[occurrence];
    if (typeof own === 'string' && own.trim()) return own.trim();
    const first = lyrics.find(text => typeof text === 'string' && text.trim());
    return first ? first.trim() : '';
}

// The tab's words as played (repeats unrolled): [{ms (tab time), text}],
// syllables ending in "-" joined to the next.
function tabLyricWords(score, played, timeline) {
    const track = tabLyricTrack(score);
    if (!track) return [];
    const syllables = [];
    played.forEach((bar, k) => {
        const occurrence = timeline.bars[k].occurrence;
        for (const staff of track.staves) {
            const notes = staff.bars[bar.index];
            if (!notes) continue;
            for (const voice of notes.voices) {
                for (const beat of voice.beats) {
                    const text = lyricOf(beat.lyrics, occurrence);
                    if (text) syllables.push({ ms: timeline.msAt(k, bar.start + beat.playbackStart), text });
                }
            }
        }
    });
    syllables.sort((a, b) => a.ms - b.ms);
    const words = [];
    let open = false;
    for (const syllable of syllables) {
        syllable.text.split(/\s+/).filter(Boolean).forEach((part, i) => {
            const joined = part.endsWith('-');
            const text = (joined ? part.slice(0, -1) : part).slice(0, 100);
            if (open && i === 0 && words.length) words[words.length - 1].text += text;
            else if (text) words.push({ ms: syllable.ms, text });
            open = joined;
        });
    }
    return words.filter(w => w.text);
}

// The words in lines: a new one at a pause or past `TAB_LYRIC_LINE_WORDS`.
function tabLyricLines(words) {
    const lines = [];
    for (const word of words) {
        const line = lines[lines.length - 1];
        if (!line || word.ms - line.words[line.words.length - 1].ms > TAB_LYRIC_GAP_MS
            || line.words.length >= TAB_LYRIC_LINE_WORDS) {
            lines.push({ words: [word] });
        } else {
            line.words.push(word);
        }
    }
    return lines.slice(0, 2000);
}

// The open tab's lyrics as plain lines (app/lyrics.js useTabLyrics), for the
// song `key`, once lined up with it; else null.
function tabLyricText(key) {
    const guide = tabs.lyricGuide;
    if (tabs.key !== key || !guide || guide.score !== tabs.score || !tabs.sync || !tabs.sync.aligned) return null;
    if (tabs.sync.fit === 'bad' || tabs.sync.fit === 'doubtful') return null;
    return guide.lines.map(line => line.words.map(w => w.text).join(' ').slice(0, 500)).filter(Boolean);
}

// The server's answer as [tab ms, song ms, line] per word of the lines it trusted.
function tabLyricPairs(lines, timed) {
    if (!timed || typeof timed !== 'object' || !Array.isArray(timed.words)) return [];
    if (timed.words.length !== lines.length) return [];
    const pairs = [];
    lines.forEach((line, i) => {
        const words = timed.words[i];
        if (!Array.isArray(words) || words.length !== line.words.length) return;
        words.forEach((word, j) => {
            const at = Array.isArray(word) ? word[0] : null;
            if (typeof at === 'number' && Number.isFinite(at) && at >= 0 && at < 1e5) {
                pairs.push([line.words[j].ms, at * 1000, i]);
            }
        });
    });
    return pairs;
}

// Ask the server when the tab's words are sung (once per tab), then line the
// tab up again guided by them.
async function timeTabLyrics(sync) {
    if (typeof lyricWordsOn === 'function' && !lyricWordsOn()) return;
    const score = sync.score;
    if (tabs.lyricGuide && tabs.lyricGuide.score === score) return;
    const key = tabs.key;
    const seq = tabs.seq;
    const lines = tabLyricLines(tabLyricWords(score, sync.played, sync.timeline));
    tabs.lyricGuide = { score, lines, pairs: null, pending: true };
    if (typeof useTabLyrics === 'function') setTimeout(useTabLyrics, 0);  // a song without lyrics takes these
    const settle = () => {
        if (tabs.lyricGuide && tabs.lyricGuide.score === score) tabs.lyricGuide.pending = false;
    };
    if (lines.reduce((n, line) => n + line.words.length, 0) < TAB_LYRIC_MIN_PAIRS) {
        settle();
        return;
    }
    // Where the harmony put each line, to a tenth of a second (the server keeps
    // its answer for this very request).
    const at = ms => (sync.base ? Math.max(0, Math.round(mapPairs(sync.base, ms) / 100) / 10) : null);
    const body = { lines: lines.map(line => ({ text: line.words.map(w => w.text).join(' '), t: at(line.words[0].ms) })) };
    try {
        const response = await postApi(`/api/library/${encodeURIComponent(key)}/tab-words`, jsonBody(body));
        const data = await response.json().catch(() => ({}));
        if (seq !== tabs.seq || tabs.score !== score || !response.ok) return;
        const pairs = tabLyricPairs(lines, data.words);
        if (pairs.length < TAB_LYRIC_MIN_PAIRS) return;
        tabs.lyricGuide = { score, lines, pairs, pending: false };
        alignTab();
    } catch {
        // Lined up by the harmony alone.
    } finally {
        settle();
    }
}

// --- Where an instrument comes in --------------------------------------------
// The harmony alone can't place a tab's first bars over an intro it doesn't
// write down, nor over a fade-in. One song: a guitar's whammy noise for 23 s,
// then the riff the tab opens with, the band at bar 5: the DTW squeezed the 4
// bars of the riff into 5 s and put the band 1.7 s late. Overture 1928: three
// bars of synth, then the band fading in from 6.5 s: bar 1 went to 14.5 s, the
// band's bar 4 to 17.5. A stem silent from the start that comes in and stays
// (the drums, the bass) says where its instrument's first note is: the tab's
// first note of that instrument goes there, as a guide (the words' guide,
// `warp`) for TAB_ENTRY_GUIDE_MS on; and where the alignment squeezed what
// plays before it (under TAB_ENTRY_SQUEEZED of the tab's pace: nothing else
// holds it), for up to TAB_ENTRY_BEFORE_MS before, at the tab's own pace. As I
// Am's bass came in where the alignment had it already, and guiding its keys'
// intro at the tab's pace moved its first bars 1.6 s for no reason heard. Instruments coming in together (within TAB_ENTRY_TOGETHER_MS of
// tab time) go by the first one heard: in a fade-in the others pass the
// threshold later. Only where the alignment already put the note within
// TAB_ENTRY_REACH_MS of there (a bass the tab writes and the song gives to the
// keys, entering elsewhere, is not believed; Overture's drums were 10.9 s off),
// and only when one entry is over TAB_ENTRY_OFF_MS off: a guide where the
// alignment was right still moves its path elsewhere. An entry the guided
// alignment doesn't put within TAB_ENTRY_HONORED_MS of there is dropped (the
// harmony says otherwise: As I Am's drums stem sounds from 23 s, its tab's
// drums from 11 s later, and the guide only moved the keys' intro).
// Silence is read off the stems' own audio (`player.levels`, kept as they are
// decoded), against each stem's own floor: the analysis' stem chroma marks a
// bass 95 dB under its loudest as sounding. Until they are in, the tab is lined
// up without; then once more.

const TAB_ENTRY_STEMS = ['guitar', 'bass', 'drums'];
const TAB_ENTRY_SILENT_MS = 2000;   // the stem silent from the start at least this long
const TAB_ENTRY_QUIET = 0.1;        // share of the frames before the entry that may sound (bleed)
const TAB_ENTRY_HOLD_MS = 2000;     // after the entry, the stem sounds in
const TAB_ENTRY_HELD = 0.7;         // at least this share of the frames
const TAB_ENTRY_FLOOR_DB = 30;      // sounding: this far over the stem's floor
const TAB_ENTRY_RANGE_DB = 60;      // or this far under its loud frames, whichever is higher
const TAB_ENTRY_GUIDE_MS = 1500;    // tab time after the first note guided
const TAB_ENTRY_BEFORE_MS = 8000;   // and before it, at the tab's pace, if squeezed:
const TAB_ENTRY_SQUEEZED = 0.8;     // song time under this share of the tab's
const TAB_ENTRY_TOGETHER_MS = 1000; // first notes this near: one entry
const TAB_ENTRY_REACH_MS = 12000;   // the alignment's own guess must be this near
const TAB_ENTRY_OFF_MS = 500;       // and this far, for one entry at least
const TAB_ENTRY_HONORED_MS = 1000;  // guided, each entry lands this near or is dropped

// Per stem of TAB_ENTRY_STEMS, whether it sounds in each `hop` seconds of the
// song (from `player.levels`), or null without them. Only for the song loaded:
// `analysis` must be the preview's.
const tabStemSounds = new WeakMap();
function stemSounds(analysis) {
    const levels = player.levels;
    if (!levels || levels.key !== player.key || analysis !== player.analysis || !analysis.chroma
        || !(levels.seconds > 0) || !levels.stems) return null;
    if (tabStemSounds.has(levels)) return tabStemSounds.get(levels);
    const hop = analysis.chromaHop;
    // The stems may be rendered at another tempo: frames by the song's length.
    const per = levels.seconds / (analysis.chroma.length * hop) * hop / levels.hop;
    const found = {};
    for (const id of TAB_ENTRY_STEMS) {
        const own = levels.stems[id];
        if (!own || !own.length || !(per > 0)) continue;
        const sorted = [...own].sort((a, b) => a - b);
        const floor = Math.max(-120, sorted[Math.floor(sorted.length * 0.01)]);  // drums play nearly throughout
        const loud = sorted[Math.floor(sorted.length * 0.9)];
        const threshold = Math.max(floor + TAB_ENTRY_FLOOR_DB, loud - TAB_ENTRY_RANGE_DB);
        if (threshold > loud - 10) continue;  // hardly ever quiet: no entry to see
        const sounds = [];
        for (let k = 0; k * per < own.length; k++) {
            let level = -Infinity;  // the frame's loudest stretch
            for (let i = Math.floor(k * per); i < Math.min(own.length, Math.floor((k + 1) * per)); i++) {
                level = Math.max(level, own[i]);
            }
            sounds.push(level > threshold);
        }
        found[id] = sounds;
    }
    tabStemSounds.set(levels, found);
    return found;
}

// The song ms where a stem (`sounds`, a boolean per `hop` s) first sounds and
// keeps sounding, silent before since the start; null if none.
function stemEntryMs(sounds, hop) {
    const ms = hop * 1000;
    const hold = Math.max(1, Math.round(TAB_ENTRY_HOLD_MS / ms));
    let heard = 0;  // frames sounding before j
    for (let j = 0; j + hold <= sounds.length; j++) {
        if (sounds[j] && j * ms >= TAB_ENTRY_SILENT_MS) {
            if (heard > TAB_ENTRY_QUIET * j) return null;  // not silent before: no entry to see
            let held = 0;
            for (let k = j; k < j + hold; k++) held += sounds[k] ? 1 : 0;
            if (held >= TAB_ENTRY_HELD * hold) return j * ms;
        }
        if (sounds[j]) heard += 1;
    }
    return null;
}

// The tab ms of the first note of `tracks` (drums too), or null.
function tabFirstNoteMs(tracks, played, timeline) {
    for (let k = 0; k < played.length; k++) {
        let first = Infinity;
        for (const track of tracks) {
            for (const staff of track.staves) {
                const bar = staff.bars[played[k].index];
                if (!bar) continue;
                for (const voice of bar.voices) {
                    for (const beat of voice.beats) {
                        if (!beat.isRest && beat.notes.length) first = Math.min(first, beat.playbackStart);
                    }
                }
            }
        }
        if (first < Infinity) return timeline.msAt(k, played[k].start + first);
    }
    return null;
}

// Whether a stringed track's sound (its General MIDI program) is the
// instrument's: tabs write synths, pianos and strings as guitar staves too
// (Overture 1928's "Synth 1", from bar 1, passed for the guitar coming in).
const TAB_ENTRY_PROGRAMS = { guitar: [24, 31], bass: [32, 39] };
function soundsLike(track, instrument) {
    const program = track.playbackInfo ? track.playbackInfo.program : undefined;
    const [low, high] = TAB_ENTRY_PROGRAMS[instrument];
    return !Number.isInteger(program) || (program >= low && program <= high);
}

// The instruments' entries (see above): [{tab, song, guessed, back}] in ms,
// `back` the tab time before guided at the tab's pace; [] when none is off.
function tabEntries(score, analysis, played, timeline, positions, tabFrameOf) {
    const stems = stemSounds(analysis);
    if (!stems) return [];
    const hop = analysis.chromaHop;
    const entries = [];
    for (const instrument of TAB_ENTRY_STEMS) {
        if (!stems[instrument]) continue;
        const tracks = instrument === 'drums'
            ? score.tracks.filter(track => track.staves.some(staff => staff.isPercussion))
            : tracksOf(score, instrument).map(({ track }) => track).filter(track => soundsLike(track, instrument));
        if (!tracks.length) continue;
        const song = stemEntryMs(stems[instrument], hop);
        const tab = song === null ? null : tabFirstNoteMs(tracks, played, timeline);
        if (tab === null) continue;
        const songOf = ms => songTimeOf(positions, tabFrameOf(ms)) * hop * 1000;
        const guessed = songOf(tab);
        const back = Math.min(tab, TAB_ENTRY_BEFORE_MS);
        const squeezed = back > 0 && guessed - songOf(tab - back) < TAB_ENTRY_SQUEEZED * tabFrameOf(back) * hop * 1000;
        if (Math.abs(guessed - song) <= TAB_ENTRY_REACH_MS) entries.push({ tab, song, guessed, back: squeezed ? back : 0 });
    }
    // Coming in together: the first one heard.
    const kept = entries.filter(entry => !entries.some(other => other !== entry
        && Math.abs(other.tab - entry.tab) <= TAB_ENTRY_TOGETHER_MS && other.song < entry.song));
    return kept.some(entry => Math.abs(entry.guessed - entry.song) > TAB_ENTRY_OFF_MS) ? kept : [];
}

// [tab ms, song ms] guide pairs for `entries` (tabEntries).
function entryPairs(entries, hop, tabFrameOf) {
    const rate = tabFrameOf(1000) * hop;  // song s per tab s (a tab at half tempo: 2)
    const pairs = [];
    for (const { tab, song, back } of entries) {
        for (let d = -back; d <= TAB_ENTRY_GUIDE_MS; d += hop * 1000) {
            if (song + d * rate >= 0) pairs.push([tab + d, song + d * rate]);
        }
    }
    return pairs;
}

// Per tab frame, the song frame its words are sung at (their mean), or -1.
function guideRows(pairs, count, tabFrameOf, songFrameOf) {
    if (!pairs || !pairs.length) return null;
    const sums = new Float64Array(count);
    const counts = new Float64Array(count);
    for (const [tabMs, songMs] of pairs) {
        const i = Math.round(tabFrameOf(tabMs));
        if (i < 0 || i >= count) continue;
        sums[i] += songFrameOf(songMs);
        counts[i] += 1;
    }
    const guide = new Float64Array(count).fill(-1);
    for (let i = 0; i < count; i++) if (counts[i]) guide[i] = sums[i] / counts[i];
    return guide;
}

// A guide for rows halved (halveRows): the two rows' targets, averaged, halved.
function halveGuide(guide) {
    if (!guide) return null;
    const out = new Float64Array(Math.ceil(guide.length / 2)).fill(-1);
    for (let i = 0; i < out.length; i++) {
        const own = [guide[2 * i], guide[2 * i + 1]].filter(v => v !== undefined && v >= 0);
        if (own.length) out[i] = own.reduce((a, b) => a + b, 0) / own.length / 2;
    }
    return out;
}

// --- How well the tab fits ----------------------------------------------------
// After lining up: 'good', 'doubtful' (the fit score over TAB_DOUBTFUL) or
// 'bad' (it didn't line up: another song's or version's tab). Doubtful or bad,
// the page says so and offers the folder's other matches for the song.

function tabFitScore(result, stem) {
    return 4 * result.cost + result.contrast - 0.5 * (Number.isFinite(stem) ? stem : 0.3);
}

function tabFit() {
    const sync = tabs.sync;
    if (!sync || sync.score !== tabs.score || !sync.result) return null;
    if (!sync.aligned) return 'bad';
    const ranked = rankTracks(tabs.instrument);
    const own = ranked.find(r => r.index === tabs.track) || ranked[0];
    return tabFitScore(sync.result, own ? own.score : NaN) > TAB_DOUBTFUL ? 'doubtful' : 'good';
}

async function judgeTabFit() {
    const fit = tabFit();
    if (tabs.sync) tabs.sync.fit = fit;
    if (fit !== 'bad' && fit !== 'doubtful') return;
    setTabStatus({ text: t(fit === 'bad' ? 'tabs.fit_bad' : 'tabs.fit_doubtful'), error: fit === 'bad' });
    const key = tabs.key;
    const seq = tabs.seq;
    if (!tabs.folder || !tabs.folder.folder) return;
    try {
        const response = await fetch(tabUrl(key, '/matches'));
        if (!response.ok) return;
        const found = cleanMatches(await response.json());
        if (seq !== tabs.seq) return;
        tabs.suggestions = found.matches;
    } catch {
        return;
    }
    renderTabs();
}

function pointPairs(points, timeline) {
    return points.map(p => [p.tabMs ?? timeline.bars.find(b => b.barIndex === p.barIndex
        && b.occurrence === p.barOccurence).ms, p.millisecondOffset]);
}

// The sync alphaTab plays by: the alignment (or the tab's own clock from
// the first beat), then each anchor put by hand, in tab order: from an
// anchor on, the tab is shifted so the anchor falls where the user said,
// and the stretch before it eases into it.
function applySync() {
    if (typeof renderMetronome === 'function') setTimeout(renderMetronome, 0);  // the BPM, as the tab counts it
    setTimeout(tabPartsChanged, 0);  // the parts, as its markers name them
    const sync = tabs.sync;
    if (!sync || sync.score !== tabs.score || !sync.timeline) return;
    const anchors = (tabs.settings && tabs.settings.anchors) || [];
    let pairs = sync.base ? sync.base.slice() : null;
    if (!pairs && anchors.length) {
        const beats = player.analysis ? player.analysis.beats : [];
        const first = (beats.length ? beats[0] : 0) * 1000;
        pairs = [[0, first], [sync.timeline.end, sync.timeline.end + first]];
    }
    const nudge = (tabs.settings ? tabs.settings.nudge_beats : 0) * tabBeatPeriod();
    for (const [tabMs, songSeconds] of [...anchors].sort((a, b) => a[0] - b[0])) {
        const target = (songSeconds - nudge) * 1000;
        const delta = target - mapPairs(pairs, tabMs);
        pairs = [
            ...pairs.filter(p => p[0] < tabMs && p[1] < target),
            [tabMs, target],
            ...pairs.filter(p => p[0] > tabMs).map(p => [p[0], p[1] + delta]),
        ];
    }
    const songOf = ms => mapPairs(pairs, ms) / 1000;
    // A point per quarter note where the bars played are known (alphaTab then
    // follows the song inside a bar too), else one per bar.
    const points = !pairs ? null : sync.played && sync.timeline.msAt
        ? quarterSyncPoints(sync.played, sync.timeline, songOf) : syncPoints(sync.timeline.bars, songOf);
    sync.points = points;
    sync.pairs = points ? pointPairs(points, sync.timeline) : null;
    tabs.score.applyFlatSyncPoints(points || []);
    const shown = shownScore();  // the transposed copy the views draw, if any
    if (shown !== tabs.score) shown.applyFlatSyncPoints(points || []);
    for (const pane of tabs.panes) {
        syncPaneOf(pane);
        pane.flow = null;
    }
    renderTabs();
    // The chords may come from the tab now: the waveform and the sheet show them.
    if (typeof renderPosition === 'function') setTimeout(renderPosition, 0);
}

// Straight between the pairs around x (beyond them, at the nearest
// stretch's rate); x itself without pairs.
function mapPairs(pairs, x) {
    if (!pairs || pairs.length < 2) return x;
    let i = 0;
    while (i + 2 < pairs.length && pairs[i + 1][0] <= x) i++;
    const [[fromX, fromY], [toX, toY]] = [pairs[i], pairs[i + 1]];
    return fromY + (x - fromX) * (toY - fromY) / (toX - fromX);
}

// A right click on a beat: that beat is where the song is now. Of the times
// the bar is played (repeats), the one nearest the tab's current place.
// --- Anchoring by hand: armed on press, put on release --------------------------
// The right button held down on a beat (or a lyric's word) arms an anchor there:
// the place is marked and the cursor changes; let go, it is put at that very
// moment of the song. Aiming happens before, only the release must be on time
// (an anchor put at the click was hard to catch: the user had to guess the
// delay from the press). Esc, or the window losing the focus, lets it go.

const anchorArm = { commit: null, mark: null };

function armAnchor(mark, commit) {
    disarmAnchor();
    anchorArm.commit = commit;
    anchorArm.mark = mark;
    if (mark) mark.classList.add('is-armed');
    document.body.classList.add('anchor-armed');
}

function disarmAnchor() {
    if (anchorArm.mark) anchorArm.mark.classList.remove('is-armed');
    document.body.classList.remove('anchor-armed');
    anchorArm.commit = null;
    anchorArm.mark = null;
}

// Let go: the anchor is put now, and its place flashes.
function releaseAnchor() {
    const { commit, mark } = anchorArm;
    if (!commit) return;
    disarmAnchor();
    commit();
    if (mark) {
        mark.classList.add('is-anchored');
        setTimeout(() => mark.classList.remove('is-anchored'), 700);
    }
}

document.addEventListener('mouseup', (event) => {
    if (event.button === 2) releaseAnchor();
});
document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && anchorArm.commit) disarmAnchor();
});
window.addEventListener('blur', disarmAnchor);

// The beat under the pointer on a side's sheet, with its bounds, or null.
function tabBeatAt(pane, event) {
    const lookup = pane.api && pane.api.renderer ? pane.api.renderer.boundsLookup : null;
    if (!lookup) return null;
    const sheetBox = tabElement(pane.sheet);
    const surface = sheetBox.querySelector('.at-surface') || sheetBox;
    const box = surface.getBoundingClientRect();
    const beat = lookup.getBeatAtPos(event.clientX - box.left, event.clientY - box.top);
    if (!beat || !beat.voice || !beat.voice.bar) return null;
    const bounds = typeof lookup.findBeat === 'function' ? lookup.findBeat(beat) : null;
    return { beat, bounds, surface };
}

// The right button down on a beat: a mark over it, the anchor put on release.
function armTabAnchor(pane, event) {
    const sync = tabs.sync;
    if (!sync || !sync.timeline || !tabs.settings || !player.buffers) return;
    const found = tabBeatAt(pane, event);
    if (!found) return;
    event.preventDefault();
    armAnchor(tabArmMark(pane, found), () => anchorAt(pane, found.beat));
}

// A slim marker over the beat (in its sheet's scroll box), or null.
function tabArmMark(pane, { bounds, surface }) {
    const scroll = tabElement(pane.scroll);
    const beatBox = bounds && bounds.visualBounds;
    const barBox = bounds && bounds.barBounds && bounds.barBounds.visualBounds;
    if (!scroll || !beatBox) return null;
    let mark = scroll.querySelector('.tabs__arm');
    if (!mark) {
        mark = createElement('div', 'tabs__arm');
        scroll.append(mark);
    }
    const s = surface.getBoundingClientRect();
    const c = scroll.getBoundingClientRect();
    const left = s.left - c.left + scroll.scrollLeft + beatBox.x;
    const top = s.top - c.top + scroll.scrollTop + (barBox ? barBox.y : beatBox.y);
    mark.style.left = `${Math.round(left - 3)}px`;
    mark.style.top = `${Math.round(top)}px`;
    mark.style.height = `${Math.round(barBox ? barBox.h : beatBox.h)}px`;
    return mark;
}

function anchorAt(pane, beat) {
    const sync = tabs.sync;
    if (!sync || !sync.timeline || !tabs.settings || !player.buffers) return;
    if (!beat || !beat.voice || !beat.voice.bar) return;
    const barIndex = beat.voice.bar.index;
    const now = tabOwnMs(tabTimeAt(heardPosition()));
    let best = null;
    sync.timeline.bars.forEach((bar, k) => {
        if (bar.barIndex !== barIndex) return;
        const ms = sync.timeline.msAt(k, sync.played[k].start + beat.playbackStart);
        if (best === null || Math.abs(ms - now) < Math.abs(best - now)) best = ms;
    });
    if (best === null) return;
    const song = songSeconds(heardPosition());
    const anchors = (tabs.settings.anchors || []).filter(a => Math.abs(a[0] - best) > TAB_ANCHOR_NEAR_MS);
    anchors.push([Math.round(best), Math.round(song * 1000) / 1000]);
    anchors.sort((a, b) => a[0] - b[0]);
    tabs.settings.anchors = anchors.slice(-TAB_MAX_ANCHORS);
    applySync();
    followTab();
    setTabStatus({ text: t('tabs.anchored', { bar: barIndex + 1 }) });
    saveTabSettings({ anchors: tabs.settings.anchors });
}

function clearAnchors() {
    if (!tabs.settings || !(tabs.settings.anchors || []).length) return;
    tabs.settings.anchors = [];
    applySync();
    followTab();
    setTabStatus(null);
    saveTabSettings({ anchors: [] });
}

// 1, or ½ / 2 when the tab lasts about twice / half the song (written at
// half or double its tempo): what to scale the tab's clock by to align it.
function tabTimeScale(tabSeconds, songSeconds) {
    if (!(tabSeconds > 0) || !(songSeconds > 0)) return 1;
    const ratio = tabSeconds / songSeconds;
    if (ratio > TAB_TEMPO_OFF) return 0.5;
    if (ratio < 1 / TAB_TEMPO_OFF) return 2;
    return 1;
}

// No track chosen for this song yet: show the one most like its stem.
function pickTrackByStem() {
    if (!tabs.settings || tabs.settings.track !== null) return;
    const best = rankTracks(tabs.instrument)[0];
    if (!best || !(best.score > 0) || best.index === tabs.track) return;
    if (tabs.second === best.index) tabs.second = tabs.track;
    tabs.track = best.index;
    renderTabs();
    drawTab();
}

// How much like its stem each track of `instrument` sounds, once the tab is
// lined up: [{index, score}], best first; empty when it can't be told (no
// stem chroma, or the tab did not line up).
function rankTracks(instrument) {
    const sync = tabs.sync;
    const stems = player.analysis ? player.analysis.stemChroma : null;
    const stem = stems ? stems[instrument] : null;
    if (!stem || !tabs.score || !sync || sync.score !== tabs.score || !sync.points || !sync.result) return [];
    const { positions, shift } = sync.result;
    return tracksOf(tabs.score, instrument).map(({ track, index }) => {
        const notes = tabNotes(tabs.score, sync.played, sync.timeline,
            (score, barIndex) => pitchClassesOf(score, barIndex, [track]));
        const rows = transposeRows(frameRows(notes, positions.length, sync.hop), shift);
        return { index, score: stemMatch(rows, positions, stem) };
    }).sort((a, b) => b.score - a.score);
}

// A track's frames against the stem frames they line up with (`positions`):
// their correlation, summed over the frames where the stem sounds and
// divided by how many: a track playing what the stem plays, all along,
// scores near 1; silent where the stem plays, or playing something else,
// less.
function stemMatch(rows, positions, stemRows) {
    let sum = 0;
    let heard = 0;
    rows.forEach((row, k) => {
        const j = Math.round(positions[k]);
        const stem = j >= 0 && j < stemRows.length ? centeredRow(stemRows[j]) : null;
        if (!stem) return;
        heard += 1;
        const own = centeredRow(row);
        if (own) for (let c = 0; c < 12; c++) sum += own[c] * stem[c];
    });
    return heard ? sum / heard : 0;
}

// When each bar played starts on the tab's own clock, from its tempo
// changes (ticks: 960 a quarter note): {bars: [{barIndex, occurrence, ms}],
// msAt(k, tick) within played bar k, end}.
function tabTimeline(firstTempo, played) {
    const seen = new Map();
    const bars = [];
    const segments = [];  // per bar played: [{tick, ms, tempo}]
    let ms = 0;
    let tempo = firstTempo > 0 ? firstTempo : 120;
    const msPerTick = (bpm) => 60000 / bpm / TAB_TICKS_PER_QUARTER;
    for (const bar of played) {
        const occurrence = seen.get(bar.index) || 0;
        seen.set(bar.index, occurrence + 1);
        bars.push({ barIndex: bar.index, occurrence, ms });
        const own = [{ tick: bar.start, ms, tempo }];
        const changes = bar.tempoChanges.filter(c => c.tempo > 0 && c.tick >= bar.start && c.tick < bar.end)
            .sort((a, b) => a.tick - b.tick);
        for (const change of changes) {
            const last = own[own.length - 1];
            const at = last.ms + (change.tick - last.tick) * msPerTick(last.tempo);
            if (change.tick === last.tick) own.pop();
            own.push({ tick: change.tick, ms: at, tempo: change.tempo });
        }
        const last = own[own.length - 1];
        tempo = last.tempo;
        ms = last.ms + (bar.end - last.tick) * msPerTick(tempo);
        segments.push(own);
    }
    const msAt = (k, tick) => {
        const own = segments[k];
        let s = own[0];
        for (const segment of own) if (segment.tick <= tick) s = segment;
        return s.ms + (tick - s.tick) * msPerTick(s.tempo);
    };
    return { bars, msAt, end: ms };
}

function pitchClassesOf(score, barIndex, tracks = score.tracks) {
    const notes = [];
    for (const track of tracks) {
        for (const staff of track.staves) {
            const bar = !staff.isPercussion && staff.bars[barIndex];
            if (!bar) continue;
            for (const voice of bar.voices) {
                for (const beat of voice.beats) {
                    if (beat.isRest) continue;
                    for (const note of beat.notes) {
                        if (note.isDead || !Number.isFinite(note.realValue)) continue;
                        const start = beat.playbackStart;
                        notes.push({
                            pc: ((note.realValue % 12) + 12) % 12, midi: note.realValue,
                            start, end: start + beat.playbackDuration,
                        });
                    }
                }
            }
        }
    }
    return notes;
}

// Every note the tab plays, of all its pitched tracks, on its own clock:
// [{pc, start, end}] in ms. `notesOf(score, barIndex)`: ticks from the bar's
// start.
function tabNotes(score, played, timeline, notesOf = pitchClassesOf) {
    const cache = new Map();
    const notes = [];
    played.forEach((bar, k) => {
        if (!cache.has(bar.index)) cache.set(bar.index, notesOf(score, bar.index));
        for (const note of cache.get(bar.index)) {
            notes.push({
                pc: note.pc,
                start: timeline.msAt(k, bar.start + note.start),
                end: timeline.msAt(k, bar.start + Math.min(note.end, bar.end - bar.start)),
            });
        }
    });
    return notes;
}

// The pitch classes sounding in each `hop` seconds, overlap-weighted, the
// largest of a row 1 (like the song's).
function frameRows(notes, count, hop) {
    const rows = Array.from({ length: count }, () => new Array(12).fill(0));
    const size = hop * 1000;
    for (const note of notes) {
        const first = Math.max(0, Math.floor(note.start / size));
        const last = Math.min(count - 1, Math.floor(note.end / size));
        for (let k = first; k <= last; k++) {
            const overlap = Math.min(note.end, (k + 1) * size) - Math.max(note.start, k * size);
            if (overlap >= 1) rows[k][note.pc] += overlap;  // under 1 ms: rounding
        }
    }
    return rows.map(row => {
        const peak = Math.max(...row);
        return peak > 0 ? row.map(v => v / peak) : row;
    });
}

// A row minus its mean, scaled to length 1 (null for silence or a flat
// row): the dot product of two such rows is their correlation.
function centeredRow(row) {
    const mean = row.reduce((a, b) => a + b, 0) / 12;
    const centered = row.map(v => v - mean);
    const norm = Math.hypot(...centered);
    return norm > 1e-6 ? centered.map(v => v / norm) : null;
}

// The tab's pitch classes moved up `semitones`.
function transposeRows(rows, semitones) {
    return rows.map(row => row.map((_, k) => row[(k - semitones + 12) % 12]));
}

// Two consecutive rows averaged into one, until both sides fit the budget.
function halveRows(rows) {
    const out = [];
    for (let i = 0; i < rows.length; i += 2) {
        const next = rows[i + 1] || rows[i];
        out.push(rows[i].map((v, k) => (v + next[k]) / 2));
    }
    return out;
}

// Where each tab frame plays in the song (a fractional song frame), with the
// cost per tab frame, the transposition and its contrast: the cost over
// the median cost of the other eleven transpositions (a tab of another song
// fits any of them about as badly). A tab is often written in standard
// tuning for a band tuned a half step down: the shift finds it. Null if it
// cannot be worked out.
function alignFrames(tabRows, songRows, guide = null, tolerance = 0, weight = TAB_GUIDE_WEIGHT) {
    let factor = 1;
    let a = tabRows;
    let b = songRows;
    let g = guide;
    while (a.length * b.length > TAB_MAX_ALIGN_CELLS) {
        a = halveRows(a);
        b = halveRows(b);
        g = halveGuide(g);
        factor *= 2;
    }
    // Every transposition is tried: guessing the key from the notes' totals
    // first picked a fourth or a third off for two real songs (the tab
    // sounding as written fit far better).
    const warps = Array.from({ length: 12 }, (_, d) => warp(transposeRows(a, d), b, g, tolerance / factor, weight));
    if (!warps.some(Boolean)) return null;
    const shift = warps.reduce((bestAt, w, d) => (w && (!warps[bestAt] || w.cost < warps[bestAt].cost) ? d : bestAt), 0);
    const best = warps[shift];
    const others = warps.filter((w, d) => w && d !== shift).map(r => r.cost).sort((x, y) => x - y);
    const median = others.length ? others[Math.floor(others.length / 2)] : 0;
    // Back to full-size frames: tab frame k sits in the coarse frame k / factor.
    const positions = tabRows.map((_, k) => songTimeOf(best.positions, k / factor) * factor);
    return { positions, cost: best.cost, shift, contrast: median > 0 ? best.cost / median : 1 };
}

// The song frame of a fractional tab frame, between the frames placed.
function songTimeOf(positions, frame) {
    const last = positions.length - 1;
    if (frame <= 0) return positions[0] + frame;
    if (frame >= last) return positions[last] + (frame - last);
    const k = Math.floor(frame);
    return positions[k] + (positions[k + 1] - positions[k]) * (frame - k);
}

// Dynamic time warping of tab frames (rows) onto song frames (columns), with
// free start and end in the song. Steps: one frame each, two song frames
// for one tab frame, or two tab frames for one song frame (both a little
// dearer, so steady pace wins ties). With a `guide` (a song frame per tab
// frame, -1 for none: where its words are sung), a frame costs up to
// `TAB_GUIDE_WEIGHT` more as the path takes it past `tolerance` frames from
// there. {positions: a song frame per tab frame, cost: per tab frame, the
// harmony's alone} or null.
function warp(tabRows, songRows, guide = null, tolerance = 0, weight = TAB_GUIDE_WEIGHT) {
    const n = tabRows.length;
    const m = songRows.length;
    if (n < 2 || m < 2 || n > 2 * m) return null;
    const a = tabRows.map(centeredRow);
    const b = songRows.map(centeredRow);
    const harmony = (i, j) => {
        if (!a[i] && !b[j]) return 0.1;  // both quiet: a fair match
        if (!a[i] || !b[j]) return 0.6;
        let dot = 0;
        for (let k = 0; k < 12; k++) dot += a[i][k] * b[j][k];
        return (1 - dot) / 2;  // 0 alike, 0.5 unrelated, 1 opposite
    };
    const reach = Math.max(1, tolerance);
    const away = (i, j) => {  // the guide's cost of tab frame i at song frame j
        const target = guide ? guide[i] : -1;
        if (!(target >= 0)) return 0;
        const off = Math.abs(j - target) - tolerance;
        return off > 0 ? weight * Math.min(1, off / reach) : 0;
    };
    const cost = !guide ? harmony : (i, j) => harmony(i, j) + away(i, j);
    const total = new Float64Array(n * m).fill(Infinity);
    const step = new Uint8Array(n * m);
    for (let j = 0; j < m; j++) total[j] = cost(0, j);
    for (let i = 1; i < n; i++) {
        for (let j = 1; j < m; j++) {
            let value = total[(i - 1) * m + j - 1];
            let kind = 1;
            if (j >= 2 && total[(i - 1) * m + j - 2] + TAB_STEP_COST < value) {
                value = total[(i - 1) * m + j - 2] + TAB_STEP_COST;
                kind = 2;
            }
            // Two tab frames in one song frame: the one passed over (i - 1) still
            // answers to the guide, or a path of such steps would dodge every word.
            const passed = i >= 2 ? total[(i - 2) * m + j - 1] + TAB_STEP_COST + away(i - 1, j - 0.5) : Infinity;
            if (passed < value) {
                value = passed;
                kind = 3;
            }
            if (value === Infinity) continue;
            total[i * m + j] = value + cost(i, j);
            step[i * m + j] = kind;
        }
    }
    let end = 0;
    for (let j = 1; j < m; j++) if (total[(n - 1) * m + j] < total[(n - 1) * m + end]) end = j;
    if (total[(n - 1) * m + end] === Infinity) return null;
    const positions = new Array(n);
    let i = n - 1;
    let j = end;
    // The harmony's own cost along the path (what an unguided path totals:
    // the cells it lands on and its dearer steps), to judge the fit by.
    let alone = 0;
    while (i > 0) {
        positions[i] = j;
        alone += harmony(i, j);
        const kind = step[i * m + j];
        if (kind === 3) {
            positions[i - 1] = j - 0.5;  // two tab frames in one song frame
            alone += TAB_STEP_COST;
            i -= 2;
            j -= 1;
        } else {
            if (kind === 2) alone += TAB_STEP_COST;
            i -= 1;
            j -= kind === 2 ? 2 : 1;
        }
    }
    if (i === 0) {
        positions[0] = j;
        alone += harmony(0, j);
    }
    return { positions, cost: (guide ? alone : total[(n - 1) * m + end]) / n };
}

// alphaTab's sync points: each bar played starts at the song time its first
// tick lines up with (`songMs(tab ms)`); they must keep going forward.
function syncPoints(bars, songSecondsOf) {
    const points = [];
    let last = -Infinity;
    for (const bar of bars) {
        const ms = songSecondsOf(bar.ms) * 1000;
        if (!(ms > last)) continue;
        points.push({ barIndex: bar.barIndex, barOccurence: bar.occurrence, barPosition: 0, millisecondOffset: ms });
        last = ms;
    }
    return points.length >= 2 ? points : null;
}

// A sync point at every quarter note of every bar played (barPosition its
// share of the bar), each with its tab time (`tabMs`, for pointPairs); they
// must keep going forward.
function quarterSyncPoints(played, timeline, songSecondsOf) {
    const points = [];
    let last = -Infinity;
    played.forEach((bar, k) => {
        const length = bar.end - bar.start;
        if (!(length > 0)) return;
        const occurrence = timeline.bars[k].occurrence;
        for (let tick = 0; tick < length; tick += TAB_TICKS_PER_QUARTER) {
            const tabMs = timeline.msAt(k, bar.start + tick);
            const ms = songSecondsOf(tabMs) * 1000;
            if (!(ms > last)) continue;
            points.push({ barIndex: bar.index, barOccurence: occurrence, barPosition: tick / length,
                millisecondOffset: ms, tabMs });
            last = ms;
        }
    });
    return points.length >= 2 ? points : null;
}

// The tab time (ms, its own clock) of every quarter note of the bars played.
function tabQuarters(played, timeline) {
    const quarters = [];
    played.forEach((bar, k) => {
        for (let tick = bar.start; tick < bar.end; tick += TAB_TICKS_PER_QUARTER) quarters.push(timeline.msAt(k, tick));
    });
    return quarters;
}

// --- Bar lines from the audio -------------------------------------------------
// Tied to the beats, the tab's quarter notes sit on the pulse, but which beat
// is the bar's first rests on the chroma alignment, which can't tell 1 from 2
// (a riff repeating every beat looks the same either way). The drums and the
// bass can: a bar's first beat is where the kick and the bass hit, the snare
// mostly on 2 and 4 (analysis "accents"). Each bar's first beat may move
// within its bar (to 2, 3 or 4, or back to the last of the bar before),
// chosen for the whole song at once (Viterbi over the bars): its kick and bass
// on the new first beat gained, its snare there lost, a change of shift between
// two bars costing TAB_PHASE_CHANGE and a bar shifted at all TAB_PHASE_OFF, so
// only a shift that holds for bars on end is believed, and only where the
// harmony changes more on the new first beats too.

const TAB_PHASE_CHANGE = 3;    // cost of a new shift between two bars
const TAB_PHASE_OFF = 0.15;    // cost per bar of any shift at all
const TAB_PHASE_SNARE = 0.5;   // weight of the snare against a first beat

// How much the beat at song ms `t` sounds like a bar's first: its kick and
// bass, less some of its snare; 0 where no tracked beat is within a sixth of
// a quarter (or the analysis has no accents).
function downbeatness(beatsMs, accents, t, quarter) {
    if (!accents) return 0;
    const k = lowerBound(beatsMs, t);
    let best = -1;
    for (const j of [k - 1, k]) {
        if (j >= 0 && j < beatsMs.length && Math.abs(beatsMs[j] - t) <= quarter / 6
            && (best < 0 || Math.abs(beatsMs[j] - t) < Math.abs(beatsMs[best] - t))) best = j;
    }
    if (best < 0) return 0;
    const [kick, snare, bass] = accents[best];
    return kick + bass - TAB_PHASE_SNARE * snare;
}

// {times, shifts: quarters each bar's first beat moved, moved: bars moved}.
// `times`: song ms per quarter note (tied to the beats); `counts`: quarter
// notes per bar played, in order.
function barPhase(times, counts, beatsMs, accents, chroma = null, hop = 0) {
    const bars = counts.length;
    const none = { times, shifts: new Array(bars).fill(0), moved: 0 };
    if (!accents || bars < 4 || times.length < 8) return none;
    const quarter = medianOf(times.slice(1).map((v, k) => v - times[k]).filter(v => v > 0));
    if (!(quarter > 0)) return none;
    const firsts = [];
    let at = 0;
    for (const n of counts) {
        firsts.push(at);
        at += n;
    }
    const most = Math.max(...counts);
    // Shifts from -1 (the bar's first beat a beat earlier) to most - 2.
    const states = [];
    for (let s = -1; s <= Math.max(0, most - 2); s++) states.push(s);
    const emit = (b, s) => {
        const k = firsts[b] + s;
        if (s >= counts[b] || k < 0 || k >= times.length) return -Infinity;
        return downbeatness(beatsMs, accents, times[k], quarter) - (s ? TAB_PHASE_OFF : 0);
    };
    let score = states.map(s => emit(0, s));
    const back = [];
    for (let b = 1; b < bars; b++) {
        const from = [];
        score = states.map((s, i) => {
            let best = -Infinity;
            let arg = i;
            states.forEach((_, j) => {
                const v = score[j] - (j === i ? 0 : TAB_PHASE_CHANGE);
                if (v > best) [best, arg] = [v, j];
            });
            from.push(arg);
            return best + emit(b, s);
        });
        back.push(from);
    }
    let i = score.indexOf(Math.max(...score));
    const shifts = new Array(bars);
    for (let b = bars - 1; b >= 0; b--) {
        shifts[b] = states[i];
        if (b) i = back[b - 1][i];
    }
    // A stretch keeps its shift only if the harmony agrees: the pitched stems'
    // chroma changes more on the new first beats than on the old ones (chords
    // change on the bar). The drums alone moved bars wrongly in 2 of 3 songs
    // (punk's kick on every beat; measured, CLAUDE.md).
    if (chroma) {
        let b = 0;
        while (b < bars) {
            let end = b;
            while (end + 1 < bars && shifts[end + 1] === shifts[b]) end++;
            if (shifts[b] !== 0) {
                let gain = 0;
                for (let c = b; c <= end; c++) {
                    const k = firsts[c] + shifts[c];
                    if (k < 0 || k >= times.length) continue;
                    gain += chromaChange(chroma, hop, times[k] / 1000, 2 * quarter / 1000)
                        - chromaChange(chroma, hop, times[firsts[c]] / 1000, 2 * quarter / 1000);
                }
                if (!(gain > 0)) for (let c = b; c <= end; c++) shifts[c] = 0;
            }
            b = end + 1;
        }
    }
    const moved = shifts.filter(s => s !== 0).length;
    if (!moved) return none;
    // Quarter note k of a bar shifted by s plays where quarter k + s did.
    const out = times.slice();
    counts.forEach((n, b) => {
        for (let q = 0; q < n; q++) {
            const k = firsts[b] + q;
            const from = k + shifts[b];
            out[k] = from >= 0 && from < times.length ? times[from] : times[k] + shifts[b] * quarter;
        }
    });
    for (let k = 1; k < out.length; k++) if (!(out[k] > out[k - 1])) out[k] = out[k - 1] + 1;
    return { times: out, shifts, moved };
}

// How much the chroma changes at song second t: the cosine distance between
// its mean over `span` seconds before and after (0 where either is empty).
function chromaChange(chroma, hop, t, span) {
    const mean = (from, to) => {
        const a = Math.max(0, Math.floor(from / hop));
        const b = Math.min(chroma.length, Math.floor(to / hop));
        if (b <= a) return null;
        const sum = new Array(12).fill(0);
        for (let i = a; i < b; i++) for (let p = 0; p < 12; p++) sum[p] += chroma[i][p];
        return sum;
    };
    const x = mean(t - span, t);
    const y = mean(t, t + span);
    if (!x || !y) return 0;
    let dot = 0, nx = 0, ny = 0;
    for (let p = 0; p < 12; p++) {
        dot += x[p] * y[p];
        nx += x[p] * x[p];
        ny += y[p] * y[p];
    }
    return nx && ny ? 1 - dot / Math.sqrt(nx * ny) : 0;
}

// Quarter notes per bar played (tabQuarters' order).
function quarterCounts(played) {
    return played.map(bar => Math.max(0, Math.ceil((bar.end - bar.start) / TAB_TICKS_PER_QUARTER)));
}

// --- Tied to the beats ------------------------------------------------------
// The alignment says roughly where the tab is (its chroma grid is 0.2 s:
// about +-100 ms, measured); the beats the analysis
// tracked say exactly where the song's pulse is (within a few ms). Each
// quarter note gets the tracked beat nearest to where the alignment puts it,
// but chosen for the whole song at once: consecutive quarter notes on
// consecutive beats, a beat skipped or used twice costing TAB_LOCK_SKIP, and
// each quarter's distance from the alignment's time TAB_LOCK_NEAR (squared, in
// quarters). So a slip of the alignment by a beat for up to about two bars is
// pulled back onto the pulse; held longer, it is believed (the band and the
// tab really part there: a held beat, a bar the tab lacks). A quarter note
// with no beat within TAB_LOCK_REACH of a quarter keeps the alignment's time.

const TAB_LOCK_REACH = 1.1;  // of a quarter note: tracked beats this close are candidates
const TAB_LOCK_NEAR = 0.3;   // weight of the distance from the alignment's time
const TAB_LOCK_SKIP = 2;     // cost of a beat skipped or doubled between two quarter notes
const TAB_LOCK_FREE = 1.5;   // cost of a quarter note left untied

function medianOf(values) {
    const sorted = [...values].sort((a, b) => a - b);
    const n = sorted.length;
    return n ? (n % 2 ? sorted[(n - 1) / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2) : NaN;
}

// {times: song ms per quarter note, tied: how many sit on a tracked beat,
// moved: how many the beats moved by over a third of a quarter}.
// Which of every other tracked beat the drums hit harder (kick and snare):
// 0 or 1, or null when neither clearly. Where the tracker took twice the
// tab's tempo (eighths), those are the quarter notes.
const TAB_PARITY_CLEAR = 1.15;

function drumParity(analysis) {
    if (!analysis || !analysis.accents) return null;
    const sums = [0, 0];
    analysis.accents.forEach(([kick, snare], i) => { sums[i % 2] += kick + snare; });
    if (sums[0] > TAB_PARITY_CLEAR * sums[1]) return 0;
    if (sums[1] > TAB_PARITY_CLEAR * sums[0]) return 1;
    return null;
}

// `estimates`: the alignment's song ms per quarter note, in order; `beats`:
// tracked beat times (ms). Where the tracker took half the tab's tempo its
// grid gets the beats between; where it took double, quarter notes step two,
// only on the beats the drums hit (`parity`, drumParity) when they say so:
// on any, the quarters slid an eighth off in stretches (Bad Religion's Drunk
// Sincerity, 284 BPM tracked: half its bars a beat late, the click on the "and").
function lockToBeats(estimates, beats, parity = null) {
    const n = estimates.length;
    const none = { times: estimates.slice(), tied: 0, moved: 0 };
    if (n < 2 || beats.length < 2) return none;
    const quarter = medianOf(estimates.slice(1).map((v, k) => v - estimates[k]).filter(v => v > 0));
    const period = medianOf(beats.slice(1).map((v, k) => v - beats[k]));
    if (!(quarter > 0 && period > 0)) return none;
    let grid = beats;
    let step = 1;
    if (period / quarter > 1.6) {
        grid = beats.flatMap((b, k) => (k + 1 < beats.length ? [b, (b + beats[k + 1]) / 2] : [b]));
    } else if (period / quarter < 0.6) {
        if (parity === null) step = 2;
        else grid = beats.filter((_, k) => k % 2 === parity);
    }
    const reach = TAB_LOCK_REACH * quarter;
    // Candidates per quarter note: grid indices within reach.
    const candidates = [];
    let lo = 0;
    for (const e of estimates) {
        while (lo < grid.length && grid[lo] < e - reach) lo++;
        const here = [];
        for (let j = lo; j < grid.length && grid[j] <= e + reach; j++) here.push(j);
        candidates.push(here);
    }
    // Viterbi: per quarter note, the best cost ending on each candidate, or untied.
    const cost = [];
    const back = [];
    const free = [];
    const freeBack = [];
    for (let k = 0; k < n; k++) {
        const local = candidates[k].map(j => TAB_LOCK_NEAR * ((grid[j] - estimates[k]) / quarter) ** 2);
        const prevBest = k ? Math.min(free[k - 1], ...cost[k - 1]) : 0;
        cost.push(local.map(() => Infinity));
        back.push(local.map(() => -1));  // -1: from untied (or the start)
        candidates[k].forEach((j, c) => {
            let best = (k ? free[k - 1] : 0) + local[c];
            let from = -1;
            if (k) {
                candidates[k - 1].forEach((jPrev, cPrev) => {
                    if (jPrev >= j) return;
                    const total = cost[k - 1][cPrev] + TAB_LOCK_SKIP * Math.abs(j - jPrev - step) + local[c];
                    if (total < best) [best, from] = [total, cPrev];
                });
            }
            cost[k][c] = best;
            back[k][c] = from;
        });
        free.push(prevBest + TAB_LOCK_FREE);
        freeBack.push(k ? (free[k - 1] <= Math.min(...cost[k - 1], Infinity) ? -1 : cost[k - 1].indexOf(Math.min(...cost[k - 1]))) : -1);
    }
    // Back from the cheapest end.
    const picks = new Array(n).fill(-1);
    let c = cost[n - 1].length && Math.min(...cost[n - 1]) < free[n - 1] ? cost[n - 1].indexOf(Math.min(...cost[n - 1])) : -1;
    for (let k = n - 1; k >= 0; k--) {
        picks[k] = c;
        c = c >= 0 ? back[k][c] : freeBack[k];
    }
    const times = estimates.slice();
    let tied = 0;
    let moved = 0;
    picks.forEach((p, k) => {
        if (p < 0) return;
        const t = grid[candidates[k][p]];
        if (Math.abs(t - estimates[k]) > quarter / 3) moved++;
        times[k] = t;
        tied++;
    });
    // Strictly forward: an untied note squeezed between tied ones keeps between them.
    for (let k = 1; k < n; k++) if (!(times[k] > times[k - 1])) times[k] = times[k - 1] + 1;
    return { times, tied, moved, estimates };
}

// --- The view ---------------------------------------------------------------

function tabsApi(pane) {
    if (pane.api) return pane.api;
    const api = new alphaTab.AlphaTabApi(tabElement(pane.sheet), {
        // No lazy loading: with it, alphaTab 1.9's canvas engine measures ties
        // before it has a canvas to measure with, and the layout fails.
        core: { engine: 'html5', useWorkers: false, enableLazyLoading: false, logLevel: 'warning' },
        display: {
            layoutMode: alphaTab.LayoutMode.Page,
            staveProfile: alphaTab.StaveProfile.Tab,
            barsPerRow: TAB_BARS_PER_ROW,
            resources: { ...tabResources(tabTheme()), tablatureFont: TAB_NUMBER_FONT },
        },
        notation: { rhythmMode: alphaTab.TabRhythmMode.ShowWithBars },
        player: {
            playerMode: alphaTab.PlayerMode.EnabledExternalMedia,
            enableCursor: true,
            // The line jumps from note to note as each is played, as Guitar Pro's
            // does; gliding read as running ahead.
            enableAnimatedBeatCursor: false,
            scrollElement: tabElement(pane.scroll),
            scrollMode: alphaTab.ScrollMode.Off,  // tabs.js scrolls it (scrollTabPane)
        },
    });
    api.playerReady.on(() => {
        const output = api.player && api.player.output;
        if (!output || typeof output.updatePosition !== 'function') return;
        output.handler = {
            get backingTrackDuration() { return Math.max(1, player.duration * 1000); },
            get playbackRate() { return 1; },
            set playbackRate(value) { /* tempo is the preview's */ },
            get masterVolume() { return 1; },
            set masterVolume(value) { /* alphaTab plays nothing */ },
            seekTo(ms) {
                if (performance.now() - pane.clickedAt > TAB_CLICK_SEEK_MS) return;
                if (pane.shiftDown) return;  // a Shift+click marks; the stretch's start is the seek
                pane.clickedAt = -Infinity;
                if (!player.buffers || !Number.isFinite(ms)) return;
                const to = previewPositionOf(ms);
                // A click outside the stretch marked (on the waveform or a part) lets it go.
                const loop = player.loop;
                if (loop && !tabs.rangeLoop && (to < loop.start - 0.01 || to > loop.end)) player.loop = null;
                seek(to);
            },
            play() { /* the preview's buttons play */ },
            pause() { /* and pause */ },
        };
        pane.output = output;
        followTab();
    });
    // A new drawing starts on a clean sheet. alphaTab reuses its pieces (one
    // <div> per stretch of bars) by a count it resets before drawing, but here
    // that count kept growing: every drawing stacked a whole copy over the last,
    // and a different track (or the first drawing's title) showed through.
    api.renderer.preRender.on(() => {
        const surface = tabElement(pane.sheet).querySelector('.at-surface');
        if (surface) surface.replaceChildren();
    });
    api.playbackRangeChanged.on((event) => loopFromTabRange(event && event.playbackRange, pane));
    // Shift+click: alphaTab fires beatMouseUp after its own click handling.
    api.beatMouseDown.on((beat) => { pane.downBeat = beat; });
    api.beatMouseUp.on((beat) => {
        const shift = pane.shiftDown;
        pane.shiftDown = false;
        if (shift && beat && beat === pane.downBeat) extendTabRange(pane, beat);
    });
    // Each view keeps its own player and tick cache: the score's sync points reach a
    // view only through updateSyncPoints. A view that loaded its MIDI after applySync
    // ran (the right one, drawn second) kept the old points and ran a bar off.
    // alphaTab fires midiLoaded before its player takes the MIDI, and then hands the
    // player its own sync points, none: points given here were lost on every drawing
    // after the alignment, and the cursor and the bar's shading ran on the tab's own
    // clock (two bars ahead by bar 90 of one song) while the dot stayed right.
    // Once that load is over, followTab hands them over.
    api.midiLoaded.on(() => {
        pane.syncedPoints = undefined;
        queueMicrotask(() => syncPaneOf(pane));
    });
    api.postRenderFinished.on(() => {
        pane.renders = (pane.renders || 0) + 1;
        pane.rendering = false;
        if (pane.redraw) {
            pane.redraw = false;
            drawTab();
        }
        followTab();
    });
    api.error.on(() => {
        pane.rendering = false;
        pane.redraw = false;
        setTabStatus({ text: t('tabs.unreadable'), error: true });
    });
    pane.api = api;
    return api;
}

function setTabStatus(status) {
    tabs.status = status;
    renderTabStatus();
}

// A message (loading, an error) or, without one, what to do next.
function renderTabStatus() {
    const line = tabElement('tabStatus');
    if (!line) return;
    let text = tabs.status ? tabs.status.text : '';
    if (!tabs.status) {
        if (tabs.key === null) text = t('tabs.no_song');
        else if (tabs.settings === null) {
            text = t('tabs.none', { formats: TAB_FORMATS.map(f => '.' + f).join(' ') });
        }
    }
    line.textContent = text;
    line.classList.toggle('is-error', Boolean(tabs.status && tabs.status.error));
    renderTabNotice();
}

// --- The notice: minimised or not --------------------------------------------
// The status line with the tabs offered under it ("doesn't fit... is it one of
// these?") can be minimised to one line and opened again at any time; how it
// was left is kept per browser.
const TAB_NOTICE_MIN_KEY = 'stem_remover.tab_notice_min';
let tabNoticeMinFallback = false;  // when storage can't keep it

function tabNoticeMin() {
    try {
        const kept = localStorage.getItem(TAB_NOTICE_MIN_KEY);
        return kept === null ? tabNoticeMinFallback : kept === '1';
    } catch {
        return tabNoticeMinFallback;
    }
}

function toggleTabNotice() {
    const min = !tabNoticeMin();
    tabNoticeMinFallback = min;
    try {
        localStorage.setItem(TAB_NOTICE_MIN_KEY, min ? '1' : '0');
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderTabNotice();
}

function renderTabNotice() {
    const notice = tabElement('tabNotice');
    const toggle = tabElement('tabNoticeToggle');
    if (!notice || !toggle) return;
    const suggest = tabElement('tabSuggest');
    const status = tabElement('tabStatus');
    // Only something long enough to be in the way gets the button: offers, or a message.
    const worth = Boolean((suggest && !suggest.hidden) || (status && tabs.status && status.textContent));
    const min = worth && tabNoticeMin();
    toggle.hidden = !worth;
    notice.classList.toggle('is-min', min);
    toggle.textContent = min ? '▸' : '▾';
    toggle.setAttribute('aria-expanded', String(!min));
    const label = t(min ? 'tabs.notice_open' : 'tabs.notice_min');
    toggle.title = label;
    toggle.setAttribute('aria-label', label);
}

function renderTabs() {
    const view = tabElement('tabView');
    if (!view) return;
    const viewBtn = tabElement('tabViewBtn');
    viewBtn.setAttribute('aria-pressed', String(tabs.shown));
    view.hidden = !tabs.shown;
    view.closest('.mixwindow')?.classList.toggle('is-tabs', tabs.shown);

    const open = tabs.key !== null;
    const has = tabs.settings !== null;
    tabElement('tabImport').disabled = !open;
    const choose = tabElement('tabChoose');
    choose.hidden = !(open && tabs.folder && tabs.folder.folder);
    choose.setAttribute('aria-pressed', String(Boolean(tabs.choosing)));
    choose.disabled = tabs.choosing === 'busy';
    tabElement('tabDelete').hidden = !has;
    tabElement('tabScroll').hidden = !(has && tabs.score);
    tabElement('tabScroll2').hidden = !(has && tabs.score && tabs.second !== null);
    for (const id of ['tabBarBack', 'tabBeatBack', 'tabBeatFwd', 'tabBarFwd']) {
        tabElement(id).disabled = !(has && tabs.score);
    }
    tabElement('tabChords').setAttribute('aria-pressed', String(tabChordsShown() && !tabs.chordsOff));
    tabElement('tabAnchorsClear').hidden = !(has && (tabs.settings.anchors || []).length);
    const themeChoice = tabElement('tabTheme');
    if (themeChoice.options.length !== Object.keys(TAB_THEMES).length || themeChoice.dataset.lang !== lang) {
        themeChoice.replaceChildren(...Object.keys(TAB_THEMES).map(name =>
            new Option(t('tabs.theme_' + name), name)));
        themeChoice.dataset.lang = lang;
    }
    themeChoice.value = tabTheme();
    view.dataset.theme = tabTheme();
    view.classList.toggle('no-line', !tabFlag(TAB_LINE_KEY));
    tabElement('tabLine').checked = tabFlag(TAB_LINE_KEY);
    tabElement('tabPulse').checked = tabFlag(TAB_PULSE_KEY);
    const sizeChoice = tabElement('tabPulseSize');
    if (sizeChoice.options.length !== TAB_PULSE_SIZES.length || sizeChoice.dataset.lang !== lang) {
        sizeChoice.replaceChildren(...TAB_PULSE_SIZES.map(size => new Option(t('prefs.tab_pulse_' + size), size)));
        sizeChoice.dataset.lang = lang;
    }
    sizeChoice.value = tabPulseSize();
    tabElement('tabPulseOpacity').value = String(tabPulseOpacity());
    // Size and opacity only matter while the dot is shown.
    sizeChoice.disabled = !tabFlag(TAB_PULSE_KEY);
    tabElement('tabPulseOpacity').disabled = !tabFlag(TAB_PULSE_KEY);
    tabElement('tabChordsFrom').checked = tabFlag(TAB_CHORDS_FROM_KEY);
    tabElement('tabBeatsFrom').checked = tabFlag(TAB_BEATS_FROM_KEY);
    tabElement('tabSectionsFrom').checked = tabFlag(TAB_SECTIONS_FROM_KEY);
    renderBassStringsChoice();
    tabElement('tabChords').disabled = !(has && tabs.score);
    const nudge = has ? tabs.settings.nudge_beats : 0;
    tabElement('tabNudge').textContent = has && tabs.score
        ? t(tabs.sync && tabs.sync.aligned ? 'tabs.sync_auto' : 'tabs.sync_first_beat', { nudge: t('tabs.nudge_value', { beats: nudge }) })
        : '';
    renderTabTranspose(has && Boolean(tabs.score));
    renderTrackChoice();
    renderSecondChoice();
    renderTabZoom();
    if (typeof placeLyrics === 'function') placeLyrics();
    renderTabFolder();
    renderSuggestions();

    renderTabStatus();
}

// A list of every track to pick from, `chosen` selected.
function trackOptions(chosen, lyrics = false) {
    const options = stringedTracks(tabs.score).map(({ track, index }) => {
        const option = createElement('option', '', trackLabel(track, index));
        option.value = String(index);
        option.selected = index === chosen;
        return option;
    });
    if (lyrics) {
        const option = createElement('option', '', t('tabs.lyrics_track'));
        option.value = TAB_LYRICS;
        option.selected = chosen === TAB_LYRICS;
        options.push(option);
    }
    return options;
}

// Dos pistas, with two tracks or with the lyrics on one side.
function tabSplit() {
    return Boolean(tabs.score) && (tabs.second !== null || tabs.lyricsSide !== null);
}

function renderTrackChoice() {
    const select = tabElement('tabTrack');
    const options = tabs.score ? trackOptions(tabs.track, tabSplit()) : [];
    select.replaceChildren(...options);
    select.disabled = options.length < 2;
    select.hidden = !tabs.score;
    for (const [id, delta] of [['tabPrev', -1], ['tabNext', 1]]) {
        tabElement(id).hidden = !tabs.score;
        tabElement(id).disabled = neighbourTrack(delta) === null;
    }
}

// A track's name, or its number; and whether it is a bass when its name doesn't
// say (in the list, guitars and basses side by side).
function trackLabel(track, index) {
    const name = String(track.name || '').trim() || t('tabs.track_number', { n: index + 1 });
    const bass = trackInstrument(track) === 'bass';
    return bass && !/\b(bass|bajo)\b/i.test(name) ? t('tabs.track_bass', { name }) : name;
}

// Faint over each side's sheet: the name of the track drawn there.
// The split view's switch, and its track: any other stringed one.
function renderSecondChoice() {
    const mode = tabElement('tabMode');
    mode.hidden = !tabs.score;
    mode.disabled = !(tabs.score && tabs.track !== null);  // one track: the lyrics go beside it
    mode.value = tabSplit() ? 'two' : 'one';
    const select = tabElement('tabTrack2');
    tabElement('tabCol2').hidden = !tabSplit();
    tabElement('tabPanes').classList.toggle('is-lyrics-left', tabs.lyricsSide === 0 && tabSplit());
    if (tabElement('tabCol2').hidden) {
        select.replaceChildren();
        return;
    }
    // Every track: the one on the left too, which then swaps sides (chooseSecond).
    const options = trackOptions(tabs.lyricsSide !== null ? TAB_LYRICS : tabs.second, true);
    select.replaceChildren(...options);
    select.disabled = options.length < 2;
}

// --- The tab folder ---------------------------------------------------------

// The server's answer, never trusted.
function cleanTabFolder(data) {
    const value = data && typeof data === 'object' ? data : {};
    return {
        folder: typeof value.folder === 'string' && value.folder ? value.folder : null,
        files: Number.isInteger(value.files) && value.files >= 0 ? value.files : 0,
        found: value.found === true,
    };
}

function cleanMatches(data) {
    const value = data && typeof data === 'object' ? data : {};
    const text = (v) => typeof v === 'string' && v ? v : null;
    const matches = (Array.isArray(value.matches) ? value.matches : [])
        .filter(m => m && typeof m === 'object' && text(m.id) && Number.isFinite(m.score))
        .slice(0, 5)
        .map(m => ({ id: m.id, name: text(m.name) || m.id, title: text(m.title), artist: text(m.artist),
                     score: Math.max(0, Math.min(1, m.score)) }));
    return { folder: value.folder === true, matches, auto: value.auto === true && matches.length > 0 };
}

async function loadTabFolder() {
    try {
        const response = await fetch('/api/tabs/folder');
        if (!response.ok) throw new Error('tab folder ' + response.status);
        tabs.folder = cleanTabFolder(await response.json());
    } catch {
        tabs.folder = null;
    }
    const input = tabElement('tabFolderPath');
    if (tabs.folder && tabs.folder.folder && !input.value) input.value = tabs.folder.folder;
    renderTabs();
}

async function saveTabFolder(path) {
    if (path === '') return;
    const info = tabElement('tabFolderInfo');
    info.textContent = t('tabs.folder_saving');
    info.classList.remove('is-error');
    try {
        const response = await postApi('/api/tabs/folder', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ folder: path }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            info.textContent = serverText(data, 'tabs.folder_failed');
            info.classList.add('is-error');
            return;
        }
        tabs.folder = cleanTabFolder(data);
    } catch {
        info.textContent = t('tabs.folder_failed');
        info.classList.add('is-error');
        return;
    }
    if (path === null) tabElement('tabFolderPath').value = '';
    renderTabs();
    // The open song may be in the new folder.
    if (tabs.key !== null && tabs.settings === null) findTabInFolder(tabs.key, tabs.seq);
}

// --- Picking a folder's tab by the audio ---------------------------------------
// The folder's matches go by name; several files often share it (editions of
// one tab, other songs of the same name). Before one is imported, the best few
// are lined up with the song as the view would (unrendered: alphaTab's MIDI
// gives the bars as played) and scored like a tab shown (tabFitScore). The
// best is imported unasked only when it fits well and clearly beats the next;
// else they are offered, best fitting first.

// {score (lower fits better; Infinity: it doesn't line up), stem} of a parsed
// score against the song's analysis.
function candidateFit(score, analysis) {
    if (!analysis || !analysis.chroma) return null;
    const midi = new alphaTab.midi.MidiFile();
    const generator = new alphaTab.midi.MidiFileGenerator(score, new alphaTab.Settings(),
        new alphaTab.midi.AlphaSynthMidiFileHandler(midi));
    generator.generate();
    const played = playedFrom(generator.tickLookup.masterBars);
    if (!played.length) return null;
    const hop = analysis.chromaHop;
    const timeline = tabTimeline(score.tempo, played);
    const scale = tabTimeScale(timeline.end / 1000, analysis.chroma.length * hop);
    const stretch = list => list.map(n => ({ pc: n.pc, start: n.start * scale, end: n.end * scale }));
    const frames = Math.ceil(timeline.end * scale / 1000 / hop);
    const result = alignFrames(frameRows(stretch(tabNotes(score, played, timeline)), frames, hop), analysis.chroma);
    if (!result) return null;
    if (!(result.contrast <= TAB_MAX_CONTRAST && result.cost <= TAB_MAX_COST)) return { score: Infinity, result };
    let stem = NaN;
    const stems = analysis.stemChroma || {};
    for (const instrument of ['guitar', 'bass']) {
        if (!stems[instrument]) continue;
        for (const { track } of tracksOf(score, instrument)) {
            const notes = tabNotes(score, played, timeline, (s, barIndex) => pitchClassesOf(s, barIndex, [track]));
            const rows = transposeRows(frameRows(stretch(notes), result.positions.length, hop), result.shift);
            const match = stemMatch(rows, result.positions, stems[instrument]);
            if (!(match <= stem)) stem = match;
        }
    }
    return { score: tabFitScore(result, stem), result, stem };
}

// The matches tried, best fitting first: [{match, fit}] (fit null: not read).
async function rankCandidates(matches, analysis) {
    const ranked = [];
    for (const match of matches.slice(0, TAB_TRY)) {
        let fit = null;
        try {
            const response = await fetch('/api/tabs/folder/file?id=' + encodeURIComponent(match.id));
            if (response.ok) {
                const score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(new Uint8Array(await response.arrayBuffer()));
                fit = candidateFit(score, analysis);
            }
        } catch {
            fit = null;  // unreadable: last
        }
        ranked.push({ match, fit });
        await new Promise(resolve => setTimeout(resolve, 0));  // the page stays responsive
    }
    const value = r => (r.fit ? r.fit.score : Infinity);
    return ranked.sort((a, b) => value(a) - value(b));
}

// The one to import unasked, or null: fits well, clearly better than the next,
// and named nearly as well as the best named.
function sureCandidate(ranked) {
    const [best, next] = ranked;
    if (!best || !best.fit || !(best.fit.score <= TAB_DOUBTFUL)) return null;
    const second = next && next.fit ? next.fit.score : Infinity;
    const named = Math.max(...ranked.map(r => r.match.score));
    if (best.match.score < named - TAB_PICK_NAME_SLACK) return null;
    return second - best.fit.score >= TAB_PICK_MARGIN ? best.match : null;
}

// The song's analysis, once in (null after `ms` without it, or another song).
async function analysisFor(key, ms = 30000) {
    for (let waited = 0; waited < ms; waited += 250) {
        if (player.key !== key) return null;
        if (player.analysis && player.analysis.chroma) return player.analysis;
        await new Promise(resolve => setTimeout(resolve, 250));
    }
    return null;
}

// "Elegir otra…": the folder's matches for the song, best fitting first, to
// pick from whatever tab it has (a pick replaces it); again, the list goes.
async function chooseAnotherTab() {
    if (tabs.choosing) {
        tabs.choosing = false;
        renderTabs();
        return;
    }
    const key = tabs.key;
    const seq = tabs.seq;
    if (key === null || !tabs.folder || !tabs.folder.folder) return;
    tabs.choosing = 'busy';
    renderTabs();
    let matches = [];
    try {
        const response = await fetch(tabUrl(key, '/matches'));
        if (response.ok) matches = cleanMatches(await response.json()).matches;
        if (seq !== tabs.seq) return;
        setTabStatus({ text: t('tabs.trying', { count: Math.min(TAB_TRY, matches.length) }) });
        const analysis = await analysisFor(key, 5000);
        if (seq !== tabs.seq) return;
        if (analysis && matches.length) {
            const ranked = await rankCandidates(matches, analysis);
            if (seq !== tabs.seq) return;
            matches = [...ranked.map(r => r.match), ...matches.slice(TAB_TRY)];
        }
    } catch {
        matches = [];
    }
    tabs.suggestions = matches;
    tabs.choosing = true;
    setTabStatus(matches.length ? null : { text: t('tabs.not_found') });
    renderTabs();
}

// --- "Chequear GP bajados" (the preferences) ----------------------------------
// The tab folder scanned now (its drop folder, tab_folder.INBOX, listed), then
// every song of the library without a tab gets the folder's best fitting one
// when it is sure (sureCandidate, as a song opened would); the rest are named,
// for "Elegir otra…".

const tabInbox = { running: false };

async function checkTabInbox() {
    if (tabInbox.running) return;
    tabInbox.running = true;
    const state = tabElement('tabInboxState');
    const list = tabElement('tabInboxList');
    const button = tabElement('tabInboxCheck');
    button.disabled = true;
    list.replaceChildren();
    state.textContent = t('prefs.tab_inbox_scanning');
    try {
        const response = await postApi('/api/tabs/folder/check');
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            state.textContent = serverText(data, 'server.unexpected');
            return;
        }
        const files = Array.isArray(data.inbox_files) ? data.inbox_files : [];
        const untabbed = (Array.isArray(data.untabbed) ? data.untabbed : []).filter(k => typeof k === 'string');
        const head = data.inbox ? t('prefs.tab_inbox_found', { count: files.length }) : t('prefs.tab_inbox_none');
        const placed = [];
        const open = [];
        for (const [i, key] of untabbed.entries()) {
            const song = songs.find(s => s.key === key);
            const title = song ? song.title : key;
            state.textContent = `${head} ${t('prefs.tab_inbox_trying', { title, n: i + 1, of: untabbed.length })}`;
            const picked = await pickTabFor(key);
            if (picked === null) continue;  // nothing in the folder by that name
            (picked ? placed : open).push(picked ? `${title} ← ${picked.name}` : title);
            if (picked && key === tabs.key) openTabs(key);
        }
        state.textContent = `${head} ${t('prefs.tab_inbox_done', { placed: placed.length, open: open.length })}`;
        list.replaceChildren(
            ...placed.map(text => createElement('li', 'prefs__ok', text)),
            ...open.map(text => createElement('li', '', t('prefs.tab_inbox_choose', { title: text }))));
    } catch {
        state.textContent = t('tabs.folder_failed');
    } finally {
        tabInbox.running = false;
        button.disabled = false;
    }
}

// One song without a tab: its folder matches scored against its analysis, the
// sure one imported. The match imported; false when none is sure; null when
// the folder has nothing by its name (or it has no analysis yet).
async function pickTabFor(key) {
    const response = await fetch(tabUrl(key, '/matches'));
    if (!response.ok) return null;
    const found = cleanMatches(await response.json());
    if (!found.matches.length) return null;
    const answer = await fetch(`/api/library/${encodeURIComponent(key)}/analysis`);
    const analysis = answer.ok ? validAnalysis((await answer.json()).analysis) : null;
    if (!analysis || !analysis.chroma) return null;
    const sure = sureCandidate(await rankCandidates(found.matches, analysis));
    if (!sure) return false;
    const imported = await postApi(tabUrl(key, '/from-folder'), {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: sure.id }),
    });
    return imported.ok ? sure : false;
}

// The open song has no tab: look for it in the folder.
async function findTabInFolder(key, seq) {
    tabs.suggestions = [];
    if (!tabs.folder || !tabs.folder.folder) {
        renderTabs();
        return;
    }
    setTabStatus({ text: t('tabs.searching') });
    let found;
    try {
        const response = await fetch(tabUrl(key, '/matches'));
        if (!response.ok) throw new Error('matches ' + response.status);
        found = cleanMatches(await response.json());
    } catch {
        found = { matches: [], auto: false };
    }
    if (seq !== tabs.seq) return;
    if (found.matches.length) {
        setTabStatus({ text: t('tabs.trying', { count: Math.min(TAB_TRY, found.matches.length) }) });
        const analysis = await analysisFor(key);
        if (seq !== tabs.seq) return;
        if (analysis) {
            const ranked = await rankCandidates(found.matches, analysis);
            if (seq !== tabs.seq) return;
            const sure = sureCandidate(ranked);
            if (sure) {
                importFromFolder(sure.id);
                return;
            }
            // Best fitting first; the ones not tried after them, as named.
            found = { ...found, auto: false, matches: [...ranked.map(r => r.match), ...found.matches.slice(TAB_TRY)] };
        }
    }
    if (found.auto) {
        importFromFolder(found.matches[0].id);
        return;
    }
    tabs.suggestions = found.matches;
    setTabStatus(found.matches.length ? null : { text: t('tabs.not_found') });
    renderTabs();
}

async function importFromFolder(id) {
    const key = tabs.key;
    if (key === null) return;
    setTabStatus({ text: t('tabs.importing') });
    try {
        const response = await postApi(tabUrl(key, '/from-folder'), {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id }),
        });
        const data = await response.json().catch(() => ({}));
        if (key !== tabs.key) return;
        if (!response.ok) {
            setTabStatus({ text: serverText(data, 'server.unexpected'), error: true });
            return;
        }
        openTabs(key);
    } catch {
        if (key === tabs.key) setTabStatus({ text: t('tabs.load_failed'), error: true });
    }
}

function renderTabFolder() {
    const open = tabs.folderOpen;
    tabElement('tabFolderBtn').setAttribute('aria-expanded', String(open));
    tabElement('tabFolderRow').hidden = !open;
    const folder = tabs.folder;
    const set = Boolean(folder && folder.folder);
    tabElement('tabFolderForget').hidden = !set;
    const info = tabElement('tabFolderInfo');
    if (info.classList.contains('is-error') && open) return;  // until the next try
    info.classList.toggle('is-error', set && !folder.found);
    info.textContent = !set ? t('tabs.folder_none')
        : !folder.found ? t('tabs.folder_gone') : t('tabs.folder_info', { files: folder.files });
}

function renderSuggestions() {
    const box = tabElement('tabSuggest');
    const list = tabElement('tabSuggestList');
    const misfit = tabs.sync && tabs.sync.score === tabs.score && (tabs.sync.fit === 'bad' || tabs.sync.fit === 'doubtful');
    const shown = (tabs.settings === null || misfit || tabs.choosing === true) && tabs.key !== null
        && tabs.suggestions.length > 0;
    box.hidden = !shown;
    if (!shown) {
        list.replaceChildren();
        renderTabNotice();
        return;
    }
    list.replaceChildren(...tabs.suggestions.map(match => {
        const named = [match.title, match.artist].filter(Boolean).join(' — ');
        const label = named ? `${named} (${match.name})` : match.name;
        const button = createElement('button', 'btn btn--small',
            t('tabs.suggestion', { name: label, score: Math.round(match.score * 100) }));
        button.type = 'button';
        button.addEventListener('click', () => importFromFolder(match.id));
        const item = createElement('li', '');
        item.append(button);
        return item;
    }));
    renderTabNotice();
}

// --- Import, delete, save -----------------------------------------------------

async function importTab(file) {
    const key = tabs.key;
    if (key === null) return;
    const body = new FormData();
    body.append('file', file);
    setTabStatus({ text: t('tabs.importing') });
    try {
        const response = await postApi(tabUrl(key), { body });
        const data = await response.json().catch(() => ({}));
        if (key !== tabs.key) return;
        if (!response.ok) {
            setTabStatus({ text: serverText(data, 'server.unexpected'), error: true });
            return;
        }
        openTabs(key);
    } catch {
        if (key === tabs.key) setTabStatus({ text: t('tabs.load_failed'), error: true });
    }
}

async function deleteTab() {
    const key = tabs.key;
    if (key === null || !tabs.settings) return;
    try {
        const response = await postApi(tabUrl(key, '/delete'));
        if (!response.ok) throw new Error('delete ' + response.status);
    } catch {
        if (key === tabs.key) setTabStatus({ text: t('tabs.delete_failed'), error: true });
        return;
    }
    if (key !== tabs.key) return;
    tabs.settings = null;
    tabs.score = null;
    tabs.transposed = null;
    tabs.track = null;
    tabs.second = null;
    setTabStatus(null);
    renderTabs();
}

async function saveTabSettings(changes) {
    const key = tabs.key;
    try {
        const response = await postApi(tabUrl(key, '/settings'), {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(changes),
        });
        if (!response.ok) throw new Error('settings ' + response.status);
    } catch {
        if (key === tabs.key) setTabStatus({ text: t('tabs.save_failed'), error: true });
    }
}

// Hands a view the score's sync points (applySync, a new MIDI, and followTab when a
// view missed them): without them its cursor follows the tab's own clock.
function syncPaneOf(pane) {
    if (!pane.api || !tabs.score || !pane.api.tickCache || pane.api.score !== shownScore()) return;
    pane.api.updateSyncPoints();
    pane.syncedPoints = tabs.sync ? tabs.sync.points : null;
}
