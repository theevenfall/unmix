// The tablet's tab view (GUITARRA, BAJO; docs/atril.md "The tab"). The computer's page
// lines the tab up (tabs.js: the alignment, anchors, nudge) and sends, in the song's
// pack, how it shows it: its sync points, the start, the transposition and the look
// (app/atril.js atrilTab). This page loads the same Guitar Pro file, draws this
// instrument's track with alphaTab, gives it those points and follows the song's time
// with the computer's own page turn: the sheet holds still while its rows play, and
// the last row read whole goes to the top when it starts (tabs.js scrollTabPane).
// alphaTab plays nothing ("external media").
//
// tabs.js is loaded too, for what it keeps pure: the track lists (isStringedTrack,
// trackInstrument, stringedTracks), the transposition (transposeTabNotes), the looks
// (tabResources, TAB_THEMES) and the bars as played (playedFrom, scoreBars, tabTimeline).

'use strict';

const ATRIL_TAB_ZOOM_KEY = 'stem_remover.atril.tab_zoom';
const ATRIL_TAB_TRACK_KEY = 'stem_remover.atril.tab_tracks';  // {"<key>:<stem>": track index}
const ATRIL_TAB_ZOOMS = [0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];
const ATRIL_TAB_ZOOM = 1.3;      // read from a step away
const ATRIL_TAB_BAR_WIDTH = 230; // px a bar needs at scale 1 (tabs.js TAB_BAR_WIDTH)
const ATRIL_TAB_ROW_TOP = 8;     // px between a row brought to the top and the view's top
const ATRIL_TAB_TAP_MS = 1000;   // a seek alphaTab asks for this soon after a tap is the player's

const atrilTabView = {
    key: null,        // the song whose file is loaded (or loading)
    seq: 0,
    score: null,      // the file as written
    shown: null,      // what is drawn: the score, or its transposed copy, with the points
    shownFor: null,   // [score, transpose, tunings, points] it was made from
    track: null,
    api: null,
    output: null,
    drawn: null,      // {shown, track, bars, scale}
    rendering: false,
    redraw: false,
    renders: 0,
    flow: null,
    playingRow: null,
    tappedAt: -Infinity,
    failed: false,    // no file, or alphaTab could not read it: the chords instead
};

function atrilTabEl(id) {
    return document.getElementById(id);
}

function atrilTabStore(key, fallback) {
    try {
        return JSON.parse(localStorage.getItem(key) || 'null') ?? fallback;
    } catch {
        return fallback;
    }
}

function atrilTabKeep(key, value) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
    } catch {
        // Not kept: this visit only.
    }
}

function atrilTabZoom() {
    const zoom = atrilTabStore(ATRIL_TAB_ZOOM_KEY, ATRIL_TAB_ZOOM);
    return ATRIL_TAB_ZOOMS.includes(zoom) ? zoom : ATRIL_TAB_ZOOM;
}

// The tab the computer sends, checked; null without one.
function cleanTab(tab) {
    if (!tab || typeof tab !== 'object') return null;
    const points = Array.isArray(tab.points) ? tab.points.filter(p => p && Number.isInteger(p.barIndex)
        && Number.isInteger(p.barOccurence) && Number.isFinite(p.barPosition) && Number.isFinite(p.millisecondOffset)) : null;
    const pairs = Array.isArray(tab.pairs) ? tab.pairs.filter(p => Array.isArray(p) && p.length === 2
        && Number.isFinite(p[0]) && Number.isFinite(p[1])) : null;
    return {
        track: Number.isInteger(tab.track) && tab.track >= 0 ? tab.track : null,
        transpose: Number.isInteger(tab.transpose) ? Math.max(-12, Math.min(12, tab.transpose)) : 0,
        tunings: cleanTabTunings(tab.tunings),
        theme: typeof tab.theme === 'string' && Object.hasOwn(TAB_THEMES, tab.theme) ? tab.theme : TAB_THEME_DEFAULT,
        points: points && points.length >= 2 ? points : null,
        pairs: pairs && pairs.length >= 2 ? pairs : null,
        start: atrilNumber(tab.start),
        scale: atrilNumber(tab.scale, 1) || 1,
    };
}

// {track index: tuning} as the computer draws them (tabs.js "Tuning"), checked.
function cleanTabTunings(tunings) {
    const kept = {};
    if (!tunings || typeof tunings !== 'object' || Array.isArray(tunings)) return kept;
    for (const [track, tuning] of Object.entries(tunings).slice(0, 64)) {
        const clean = cleanTuning(tuning);
        if (TAB_STRINGS_TRACK.test(track) && clean) kept[track] = clean;
    }
    return kept;
}

// This instrument's track: the one picked here for the song, else the computer's when it
// is this instrument's, else the first of this instrument, else the first stringed one.
function atrilTabTrack(score, tab, key) {
    const tracks = stringedTracks(score);
    if (!tracks.length) return null;
    const picked = atrilTabStore(ATRIL_TAB_TRACK_KEY, {})[`${key}:${atril.stem}`];
    if (tracks.some(t => t.index === picked)) return picked;
    const own = tracks.filter(t => trackInstrument(t.track) === atril.stem);
    if (tab.track !== null && own.some(t => t.index === tab.track)) return tab.track;
    return own.length ? own[0].index : tracks[0].index;
}

function atrilTabStepTrack(step) {
    const view = atrilTabView;
    if (!view.score) return;
    const tracks = stringedTracks(view.score);
    const at = tracks.findIndex(t => t.index === view.track);
    const next = tracks[(at + step + tracks.length) % tracks.length];
    if (!next) return;
    const picked = atrilTabStore(ATRIL_TAB_TRACK_KEY, {});
    picked[`${view.key}:${atril.stem}`] = next.index;
    atrilTabKeep(ATRIL_TAB_TRACK_KEY, picked);
    view.track = next.index;
    atrilTabDraw();
}

function atrilTabStepZoom(step) {
    const at = ATRIL_TAB_ZOOMS.indexOf(atrilTabZoom());
    atrilTabKeep(ATRIL_TAB_ZOOM_KEY, ATRIL_TAB_ZOOMS[Math.max(0, Math.min(ATRIL_TAB_ZOOMS.length - 1, at + step))]);
    atrilTabDraw();
}

// The song's tab: loaded once per song, drawn again when what the computer sends changes.
async function atrilTabFor(song) {
    const view = atrilTabView;
    if (view.key === song.key) {
        if (view.score) atrilTabDraw();
        return;
    }
    view.key = song.key;
    view.score = null;
    view.shown = null;
    view.failed = false;
    view.drawn = null;
    const seq = ++view.seq;
    atrilTabEl('atrilTabStatus').textContent = t('atril.tab_loading');
    try {
        const response = await fetch(`/api/tabs/${song.key}/file`);
        if (!response.ok) throw new Error(String(response.status));
        const bytes = new Uint8Array(await response.arrayBuffer());
        if (seq !== view.seq) return;
        view.score = alphaTab.importer.ScoreLoader.loadScoreFromBytes(bytes);
    } catch {
        if (seq !== view.seq) return;
        view.failed = true;
        atrilTabEl('atrilTabStatus').textContent = '';
        renderAll();
        return;
    }
    view.track = atrilTabTrack(view.score, song.tab, song.key);
    if (view.track === null) {
        view.failed = true;
        renderAll();
        return;
    }
    atrilTabEl('atrilTabStatus').textContent = '';
    renderAll();
    atrilTabDraw();
}

// The score drawn: the file, or its copy transposed and tuned as on the computer, with the points.
function atrilTabShown(tab) {
    const view = atrilTabView;
    const made = view.shownFor;
    const tunings = JSON.stringify(tab.tunings);
    if (view.shown && made && made[0] === view.score && made[1] === tab.transpose && made[2] === tunings
        && made[3] === tab.points) {
        return view.shown;
    }
    let shown = view.score;
    if (tab.transpose || tunings !== '{}') {
        try {
            const converter = alphaTab.model.JsonConverter;
            const copy = converter.jsObjectToScore(converter.scoreToJsObject(view.score));
            transposeTabNotes(copy, tab.transpose, isStringedTrack, tabRetunes(tab.tunings));
            shown = converter.jsObjectToScore(converter.scoreToJsObject(copy));
        } catch {
            shown = view.score;
        }
    }
    shown.applyFlatSyncPoints(tab.points || []);
    view.shown = shown;
    view.shownFor = [view.score, tab.transpose, tunings, tab.points];
    view.flow = null;
    return shown;
}

function atrilTabApi() {
    const view = atrilTabView;
    if (view.api) return view.api;
    const scroll = atrilTabEl('atrilTabScroll');
    const api = new alphaTab.AlphaTabApi(atrilTabEl('atrilTabSheet'), {
        core: { engine: 'html5', useWorkers: false, enableLazyLoading: false, logLevel: 'warning' },
        display: {
            layoutMode: alphaTab.LayoutMode.Page,
            staveProfile: alphaTab.StaveProfile.Tab,
            barsPerRow: 4,
            resources: { ...tabResources(TAB_THEME_DEFAULT), tablatureFont: TAB_NUMBER_FONT },
        },
        notation: { rhythmMode: alphaTab.TabRhythmMode.ShowWithBars },
        player: {
            playerMode: alphaTab.PlayerMode.EnabledExternalMedia,
            enableCursor: true,
            enableAnimatedBeatCursor: false,
            scrollElement: scroll,
            scrollMode: alphaTab.ScrollMode.Off,  // the page turn is ours (atrilTabScroll)
        },
    });
    api.playerReady.on(() => {
        const output = api.player && api.player.output;
        if (!output || typeof output.updatePosition !== 'function') return;
        output.handler = {
            get backingTrackDuration() { return Math.max(1, duration() * 1000); },
            get playbackRate() { return 1; },
            set playbackRate(value) { /* the computer's tempo */ },
            get masterVolume() { return 1; },
            set masterVolume(value) { /* alphaTab plays nothing */ },
            seekTo(ms) {
                // A tap on a beat asks for it: the computer goes there.
                if (performance.now() - view.tappedAt > ATRIL_TAB_TAP_MS || !Number.isFinite(ms)) return;
                view.tappedAt = -Infinity;
                const tab = songNow() && songNow().tab;
                if (tab) send('seek', { seconds: Math.max(0, (ms / 1000 + tab.start) / tab.scale) });
            },
            play() { /* the transport plays */ },
            pause() { /* and pauses */ },
        };
        view.output = output;
    });
    // As tabs.js: a new drawing starts on a clean sheet, and the points reach the player
    // once its MIDI is in.
    api.renderer.preRender.on(() => {
        const surface = atrilTabEl('atrilTabSheet').querySelector('.at-surface');
        if (surface) surface.replaceChildren();
    });
    api.midiLoaded.on(() => queueMicrotask(() => {
        if (api.tickCache) api.updateSyncPoints();
    }));
    api.postRenderFinished.on(() => {
        view.renders += 1;
        view.rendering = false;
        view.flow = null;
        view.playingRow = null;
        if (view.redraw) {
            view.redraw = false;
            atrilTabDraw();
        }
    });
    api.error.on(() => {
        view.rendering = false;
        view.failed = true;
        renderAll();
    });
    scroll.addEventListener('pointerdown', () => { view.tappedAt = performance.now(); });
    view.api = api;
    return api;
}

// Draws the track (only into a shown view: alphaTab measures with a canvas).
function atrilTabDraw() {
    const view = atrilTabView;
    const song = songNow();
    if (!view.score || !song || !song.tab || atrilTabEl('atrilTab').hidden) return;
    const tab = song.tab;
    const shown = atrilTabShown(tab);
    const scale = atrilTabZoom();
    const width = atrilTabEl('atrilTabScroll').clientWidth;
    if (!width) return;
    const bars = Math.max(1, Math.min(4, Math.floor(width / (ATRIL_TAB_BAR_WIDTH * scale))));
    const drawn = view.drawn;
    if (drawn && drawn.shown === shown && drawn.track === view.track && drawn.bars === bars
        && drawn.scale === scale && drawn.theme === tab.theme) return;
    if (view.rendering) {
        view.redraw = true;
        return;
    }
    const api = atrilTabApi();
    view.rendering = true;
    atrilTabEl('atrilTab').dataset.theme = tab.theme;
    api.settings.display.barsPerRow = bars;
    api.settings.display.scale = scale;
    for (const name of TAB_HEADER) api.settings.notation.elements.set(alphaTab.NotationElement[name], false);
    api.settings.fillFromJson({ display: { resources: tabResources(tab.theme) } });
    api.updateSettings();
    api.renderScore(shown, [view.track]);
    view.drawn = { shown, track: view.track, bars, scale, theme: tab.theme };
    const track = view.score.tracks[view.track];
    atrilTabEl('atrilTabTrack').textContent = track ? String(track.name || '').trim() || t('atril.tab_track', { n: view.track + 1 }) : '';
    atrilTabEl('atrilTabPrev').disabled = stringedTracks(view.score).length < 2;
    atrilTabEl('atrilTabNext').disabled = stringedTracks(view.score).length < 2;
    atrilTabEl('atrilTabNote').textContent = [
        tab.transpose ? t('atril.tab_transposed', { semitones: tab.transpose }) : '',
        tab.points ? '' : t('atril.tab_unaligned'),
    ].filter(Boolean).join(' · ');
}

// The tab's own time of a time given to alphaTab (tabs.js tabOwnMs, over the sent pairs).
function atrilTabOwn(mediaMs, tab) {
    const pairs = tab.pairs;
    if (!pairs) return mediaMs;
    let i = 0;
    while (i + 2 < pairs.length && pairs[i + 1][1] <= mediaMs) i++;
    const [[fromTab, fromSong], [toTab, toSong]] = [pairs[i], pairs[i + 1]];
    return toSong === fromSong ? fromTab : fromTab + (mediaMs - fromSong) * (toTab - fromTab) / (toSong - fromSong);
}

// Per bar played: its time, its row and where the row ends (tabs.js tabFlow), once per layout.
function atrilTabFlow() {
    const view = atrilTabView;
    const api = view.api;
    const lookup = api && api.renderer ? api.renderer.boundsLookup : null;
    const lookups = api && api.tickCache ? api.tickCache.masterBars : null;
    if (!lookup || !view.shown) return null;
    if (view.flow && view.flow.renders === view.renders) return view.flow;
    const played = lookups && lookups.length ? playedFrom(lookups) : scoreBars(view.shown);
    const timeline = tabTimeline(view.shown.tempo, played);
    const bars = timeline.bars.map((bar) => {
        const bounds = lookup.findMasterBarByIndex(bar.barIndex);
        return {
            ms: bar.ms,
            row: bounds ? bounds.realBounds.y : null,
            bottom: bounds ? bounds.visualBounds.y + bounds.visualBounds.h : null,
        };
    });
    bars.forEach((bar, k) => {
        if (bar.row === null) return;
        let first = k;
        while (first > 0 && bars[first - 1].row === bar.row && bars[first - 1].ms < bar.ms) first--;
        bar.rowStart = bars[first].ms;
    });
    view.flow = { renders: view.renders, bars, starts: bars.map(b => b.ms) };
    return view.flow;
}

// The page turn (tabs.js scrollTabPane): while playing, the bar playing decides. Off the
// screen below, or a seek back to a row above: that row goes to the top. When the first
// bar of the last row read whole on the screen starts: that row goes to the top.
// Otherwise nothing moves. Paused, only a row that changed (a seek) moves it.
function atrilTabScroll(mediaMs, tab, playing) {
    const view = atrilTabView;
    const scroll = atrilTabEl('atrilTabScroll');
    const flow = atrilTabFlow();
    if (!flow || !scroll.clientHeight) return;
    const own = atrilTabOwn(mediaMs, tab);
    const k = Math.max(0, atrilAfter(flow.starts, own + 1e-6) - 1);
    const bar = flow.bars[k];
    if (!bar || bar.row === null) return;
    const surface = atrilTabEl('atrilTabSheet').querySelector('.at-surface') || atrilTabEl('atrilTabSheet');
    const origin = surface.getBoundingClientRect().top - scroll.getBoundingClientRect().top + scroll.scrollTop;
    const bottoms = new Map();
    for (const b of flow.bars) {
        if (b.row !== null) bottoms.set(b.row, Math.max(bottoms.get(b.row) || 0, b.bottom ?? b.row));
    }
    const rows = [...bottoms.keys()].sort((a, b) => a - b).map(row => ({ row, top: origin + row, bottom: origin + bottoms.get(row) }));
    const index = rows.findIndex(r => r.row === bar.row);
    if (index < 0) return;
    const changed = index !== view.playingRow;
    const previous = view.playingRow;
    view.playingRow = index;
    if (!playing && !changed) return;
    const top = scroll.scrollTop;
    const bottom = top + scroll.clientHeight;
    const shown = rows.map((_, i) => i).filter(i => rows[i].top >= top - 1 && rows[i].bottom <= bottom);
    const at = shown.indexOf(index);
    let turnTo = null;
    if (at < 0) {
        if (rows[index].top >= bottom || (previous !== null && index < previous) || rows[index].top < top) turnTo = index;
    } else if (at === shown.length - 1 && bar.ms === bar.rowStart) {
        turnTo = index;
    }
    if (turnTo !== null) scroll.scrollTop = Math.max(0, rows[turnTo].top - ATRIL_TAB_ROW_TOP);
}

// Every frame: the song's time to alphaTab's (tabs.js tabTimeAt), the cursor, the page.
function renderTab(at) {
    const song = songNow();
    if (!song || !song.tab) return;
    if (atrilTabView.key !== song.key) {
        atrilTabFor(song);
        return;
    }
    atrilTabDraw();
    const view = atrilTabView;
    if (!view.output || !view.shown) return;
    const tab = song.tab;
    const ms = Math.max(0, (at * tab.scale - tab.start) * 1000);
    view.output.updatePosition(ms);
    const playing = stateOf(['transport', 'playing'], false) === true;
    const api = view.api;
    if (playing && api.playerState !== 1) api.play();
    else if (!playing && api.playerState === 1) api.pause();
    atrilTabScroll(ms, tab, playing);
}

function wireTab() {
    atrilTabEl('atrilTabPrev').addEventListener('click', () => atrilTabStepTrack(-1));
    atrilTabEl('atrilTabNext').addEventListener('click', () => atrilTabStepTrack(1));
    atrilTabEl('atrilTabSmaller').addEventListener('click', () => atrilTabStepZoom(-1));
    atrilTabEl('atrilTabLarger').addEventListener('click', () => atrilTabStepZoom(1));
}
