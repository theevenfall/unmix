'use strict';
// Part of the page's script (see app.js): the waveform, the player's status and the live meters.

// --- Waveform ----------------------------------------------------------------------
//
// The whole song (every stem summed), one
// peak per column. A click places the cursor; a drag marks the loop section.

// `weights`: a voice's level against `scale`, when its files have their own
// (the guitar's parts).
function wavePeaks(buffers, scale, weights = {}) {
    const channels = [];
    const gains = [];
    const ids = Object.keys(buffers);
    for (const id of ids) {
        const buffer = buffers[id];
        for (let c = 0; c < buffer.numberOfChannels; c++) {
            channels.push(buffer.getChannelData(c));
            gains.push(weights[id] || 1);
        }
    }
    const length = Math.min(...channels.map(data => data.length));
    const perStem = channels.length / ids.length;  // mono or stereo stems
    const weighted = gains.some(g => g !== 1);
    const peaks = new Float32Array(WAVE_COLUMNS);
    const width = length / WAVE_COLUMNS;
    for (let column = 0; column < WAVE_COLUMNS; column++) {
        const end = Math.min(length, Math.floor((column + 1) * width));
        let peak = 0;
        for (let i = Math.floor(column * width); i < end; i += WAVE_STRIDE) {
            let sum = 0;
            if (weighted) {
                for (let k = 0; k < channels.length; k++) sum += channels[k][i] * gains[k];
            } else {
                for (const data of channels) sum += data[i];
            }
            peak = Math.max(peak, Math.abs(sum / perStem));
        }
        peaks[column] = Math.min(1, peak * scale);
    }
    return peaks;
}

// How loud the guitar, the bass and the drums are, in dB, every STEM_LEVEL_HOP s of
// the stems as decoded (the guitar's parts summed): tabs.js "Where an
// instrument comes in" reads when each first sounds. Kept here because the
// samples go to the stretch nodes once decoded.
const STEM_LEVEL_HOP = 0.1;
function stemLevels(buffers) {
    const stems = {};
    let seconds = 0;
    for (const name of ['guitar', 'bass', 'drums']) {
        const parts = Object.keys(buffers).filter(id => id === name || id.startsWith(name + '_'))
            .map(id => buffers[id]).filter(buffer => buffer && buffer.getChannelData);
        if (!parts.length) continue;
        const rate = parts[0].sampleRate;
        const length = Math.min(...parts.map(buffer => buffer.length));
        seconds = length / rate;
        const step = Math.max(1, Math.round(STEM_LEVEL_HOP * rate));
        const channels = parts.map(buffer => buffer.getChannelData(0));
        const levels = new Float32Array(Math.ceil(length / step));
        for (let k = 0; k < levels.length; k++) {
            const end = Math.min(length, (k + 1) * step);
            let sum = 0;
            for (let i = k * step; i < end; i += 4) {  // every 4th sample: plenty for a level
                let x = 0;
                for (const data of channels) x += data[i];
                sum += x * x;
            }
            levels[k] = 10 * Math.log10(sum / Math.max(1, (end - k * step) / 4) + 1e-20);
        }
        stems[name] = levels;
    }
    return { seconds, hop: STEM_LEVEL_HOP, stems };
}

// Like a DAW's clip: the song's peaks, the part already played brighter, the
// loop section shaded (edged while it loops), the cursor in white. The colours
// are the theme's (styles.css --wave-*), read by readWaveColours; these are the
// studio's, for when a variable can't be read.
const WAVE_COLOURS = {
    backgroundTop: '#1b1b20', backgroundBottom: '#121215', centre: 'rgba(255, 255, 255, 0.06)',
    peaks: ['#4a3a44', '#6a4650'], core: ['#6c4b52', '#8f5a5e'],   // edge, middle
    played: ['#c0504a', '#ff8a5c'], playedCore: ['#ff9e72', '#ffd0a0'],
    loop: 'rgba(79, 143, 224, 0.16)', loopEdge: '#6fa8f0', cursor: '#ffffff', glow: 'rgba(255, 255, 255, 0.6)',
    chordName: '#e4e4e8', chordMark: 'rgba(255, 255, 255, 0.22)', chordShadow: 'rgba(0, 0, 0, 0.8)',
};
const WAVE_DEFAULTS = JSON.parse(JSON.stringify(WAVE_COLOURS));
// Each colour's variable: a name, or [edge, middle] for the two-stop ones.
const WAVE_VARIABLES = {
    backgroundTop: '--wave-top', backgroundBottom: '--wave-bottom', centre: '--wave-centre',
    peaks: ['--wave-peaks-edge', '--wave-peaks-mid'], core: ['--wave-core-edge', '--wave-core-mid'],
    played: ['--wave-played-edge', '--wave-played-mid'], playedCore: ['--wave-played-core-edge', '--wave-played-core-mid'],
    loop: '--wave-loop', loopEdge: '--wave-loop-edge', cursor: '--wave-cursor', glow: '--wave-glow',
    chordName: '--wave-chord', chordMark: '--wave-chord-mark', chordShadow: '--wave-chord-shadow',
};

function readWaveColours() {
    const style = getComputedStyle(document.body);
    const read = (name, fallback) => style.getPropertyValue(name).trim() || fallback;
    for (const [key, variable] of Object.entries(WAVE_VARIABLES)) {
        WAVE_COLOURS[key] = Array.isArray(variable)
            ? variable.map((name, i) => read(name, WAVE_DEFAULTS[key][i]))
            : read(variable, WAVE_DEFAULTS[key]);
    }
}
const WAVE_TOP = 0;  // px kept clear at the top (the time marks sit over the base)
const WAVE_CORE = 0.45;  // the brighter inner part of each column: its share of the peak

// A vertical gradient mirrored about the middle: `edge` at the top and
// bottom, `middle` along the centre line.
function mirroredGradient(g, top, height, [edge, middle]) {
    const fill = g.createLinearGradient(0, top, 0, top + height);
    fill.addColorStop(0, edge);
    fill.addColorStop(0.5, middle);
    fill.addColorStop(1, edge);
    return fill;
}

// --- Zoom ---------------------------------------------------------------------------
//
// Ctrl + wheel (or a pinch) over the waveform zooms around the pointer, the
// wheel alone then moves along the song; the xN button goes back to all of it.
// While playing, the view turns the page when the cursor leaves it. Positions
// on the waveform (drawn, clicked, dragged, the ruler and the parts) all go
// through waveFraction and waveSeconds.

const WAVE_ZOOM_MAX = 16;
const WAVE_ZOOM_STEP = 1.25;
const waveView = { zoom: 1, start: 0 };  // start: preview seconds at the left edge

function waveSpan() {
    return player.duration / waveView.zoom;
}

function waveFraction(seconds) {
    return player.duration ? (seconds - waveView.start) / waveSpan() : 0;
}

function waveSeconds(fraction) {
    return waveView.start + fraction * waveSpan();
}

function setWaveView(zoom, start) {
    waveView.zoom = Math.min(WAVE_ZOOM_MAX, Math.max(1, zoom));
    waveView.start = Math.min(Math.max(0, player.duration - waveSpan()), Math.max(0, start));
    waveZoom.hidden = waveView.zoom === 1;
    waveZoom.textContent = '×' + (Math.round(waveView.zoom * 10) / 10);
    renderRuler();
    if (player.context) drawWave(heardPosition());
}

// Zoom by `factor`, keeping what is under `fraction` of the width where it is.
function zoomWave(factor, fraction = 0.5) {
    const at = waveSeconds(fraction);
    const zoom = Math.min(WAVE_ZOOM_MAX, Math.max(1, waveView.zoom * factor));
    setWaveView(zoom, at - fraction * player.duration / zoom);
}

// While playing, a cursor gone past either edge turns the page (a tenth of
// the view stays behind it).
function followWave(position) {
    if (waveView.zoom === 1 || !player.playing) return;
    const span = waveSpan();
    if (position >= waveView.start && position <= waveView.start + span) return;
    setWaveView(waveView.zoom, position - span * 0.1);
}

function drawWave(position) {
    const ratio = window.devicePixelRatio || 1;
    const width = wave.clientWidth;
    const height = wave.clientHeight;
    if (!width || !height) return;
    const g = waveCanvas.getContext('2d');
    if (!g) return;
    if (waveCanvas.width !== Math.round(width * ratio)) waveCanvas.width = Math.round(width * ratio);
    if (waveCanvas.height !== Math.round(height * ratio)) waveCanvas.height = Math.round(height * ratio);
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    const background = g.createLinearGradient(0, 0, 0, height);
    background.addColorStop(0, WAVE_COLOURS.backgroundTop);
    background.addColorStop(1, WAVE_COLOURS.backgroundBottom);
    g.fillStyle = background;
    g.fillRect(0, 0, width, height);
    const top = Math.min(WAVE_TOP, height / 3);
    const middle = top + (height - top) / 2;
    g.fillStyle = WAVE_COLOURS.centre;
    g.fillRect(0, Math.floor(middle), width, 1);
    if (!player.peaks || !player.duration) return;
    const x = (seconds) => waveFraction(seconds) * width;
    if (player.loop) {
        g.fillStyle = WAVE_COLOURS.loop;
        g.fillRect(x(player.loop.start), 0, x(player.loop.end) - x(player.loop.start), height);
        if (player.looping) {
            g.fillStyle = WAVE_COLOURS.loopEdge;
            g.fillRect(x(player.loop.start), 0, 1, height);
            g.fillRect(x(player.loop.end) - 1, 0, 1, height);
        }
    }
    const cursor = x(position);
    // One bar per pixel pair (peaks merged to fit), mirrored about the
    // centre: a soft outer part, a brighter core, played ones warm.
    const span = height - top - 4;
    const bars = Math.max(1, Math.floor(width / 2));
    const per = player.peaks.length / waveView.zoom / bars;
    const from = waveView.start / player.duration * player.peaks.length;
    const fills = {
        peaks: mirroredGradient(g, top + 2, span, WAVE_COLOURS.peaks),
        core: mirroredGradient(g, top + 2, span, WAVE_COLOURS.core),
        played: mirroredGradient(g, top + 2, span, WAVE_COLOURS.played),
        playedCore: mirroredGradient(g, top + 2, span, WAVE_COLOURS.playedCore),
    };
    for (let b = 0; b < bars; b++) {
        let peak = 0;
        const first = Math.floor(from + b * per);
        const last = Math.min(player.peaks.length, Math.max(first + 1, Math.floor(from + (b + 1) * per)));
        for (let i = first; i < last; i++) {
            peak = Math.max(peak, player.peaks[i]);
        }
        const h = Math.max(1, peak * span);
        const left = b * 2;
        const played = left < cursor;
        g.fillStyle = played ? fills.played : fills.peaks;
        g.fillRect(left, middle - h / 2, 1.4, h);
        const core = h * WAVE_CORE;
        g.fillStyle = played ? fills.playedCore : fills.core;
        g.fillRect(left, middle - core / 2, 1.4, core);
    }
    const at = Math.min(cursor, width - 1);
    if (cursor < 0 || cursor > width) return;  // out of the zoomed view
    g.save();
    g.shadowColor = WAVE_COLOURS.glow;
    g.shadowBlur = 6;
    g.fillStyle = WAVE_COLOURS.cursor;
    g.fillRect(at, top, 1.5, height - top);
    g.restore();
}

// --- Chords ------------------------------------------------------------------------
//
// The analysis names a chord per stretch of beats (analysis.py: major, minor
// or power chord). Under the clock, the one sounding and the next ones (not on
// the waveform: names along its top read as noise to the user). Names follow
// the key heard (a transposition moves them) and the language's notes.

const CHORDS_AHEAD = 3;  // chords shown after the one sounding

// The chord's name, transposed as heard.
function chordName(chord) {
    const shift = player.shifter ? semitones : (player.settings ? player.settings.semitones : 0);
    return chordLabel(chord, ((chord.root + shift) % 12 + 12) % 12, shift);
}

// A chord's name from the note its root is named (heard, or as played with a
// capo), with its bass after a slash when a tab's chord track names one
// (`bass` moved by `shift` semitones, as the root was).
function chordLabel(chord, rootPc, shift) {
    const notes = noteNames();
    const name = t(chord.quality === '5' ? 'chord.fifth' : 'chord.' + chord.quality, { note: notes[rootPc] });
    if (!Number.isInteger(chord.bass) || chord.bass === chord.root) return name;
    return t('chord.bass', { name, bass: notes[((chord.bass + shift) % 12 + 12) % 12] });
}

// The chords' song time (100% tempo) at a preview position.
function chordTimeAt(position) {
    return position * (player.settings ? player.settings.tempo : 100) / 100;
}

// The song's chords: from its tab where one is lined up (tabs.js reads them
// off its notes), else as the analysis heard them. The same array until
// either changes, so what is drawn from it can tell.
const songChords = { heard: null, fromTab: null, chords: [] };

function chordsOfSong() {
    if (!player.analysis || !player.buffers) return [];
    const heard = player.analysis.chords;
    const fromTab = typeof tabSongChords === 'function' ? tabSongChords() : null;
    if (!fromTab) return heard;
    if (songChords.heard !== heard || songChords.fromTab !== fromTab) {
        const first = fromTab[0].start;
        const last = fromTab[fromTab.length - 1].end;
        // The audio's chords before and after the stretch the tab covers; a
        // sliver cut off at its edge (under a second) goes.
        const before = heard.filter(c => c.start < first).map(c => ({ ...c, end: Math.min(c.end, first) }))
            .filter(c => c.end - c.start >= 1);
        const after = heard.filter(c => c.end > last).map(c => ({ ...c, start: Math.max(c.start, last) }))
            .filter(c => c.end - c.start >= 1);
        songChords.heard = heard;
        songChords.fromTab = fromTab;
        songChords.chords = [...before, ...fromTab, ...after];
    }
    return songChords.chords;
}

// True while the chords shown come from the tab.
function chordsFromTab() {
    return chordsOfSong() === songChords.chords && songChords.fromTab !== null
        && typeof tabSongChords === 'function' && tabSongChords() === songChords.fromTab;
}

// Their names along the waveform's top, each where its chord starts, unless
// it would run into the one before.
// Time marks under the clip, at a round interval that fits about six.
function renderRuler() {
    renderSections();
    waveRuler.replaceChildren();
    if (!player.duration) return;
    const span = waveSpan();
    const every = [1, 2, 5, 10, 15, 30, 60, 120, 300].find(s => span / s <= 6) || 600;
    const end = waveView.start + span;
    // Not too close to the right edge, where the label would be cut off.
    for (let s = Math.ceil(waveView.start / every) * every; s < end - every / 3; s += every) {
        const mark = createElement('span', 'clip__mark', formatTime(s));
        mark.style.left = `${waveFraction(s) * 100}%`;
        waveRuler.append(mark);
    }
}

// --- Loops by bars ---------------------------------------------------------------
//
// A loop dragged on the waveform starts and ends on bar lines (Alt held: where
// dragged). The bars are the tab's when one is lined up; else the chord views'
// (sheet.js songBars: every BEATS_PER_BAR beats, counted where the song says
// its bars start).

const BEATS_PER_BAR = 4;

// Bar line times in preview seconds, sorted (empty: nothing to snap to).
function barTimes() {
    const fromTab = tabBarTimes();
    if (fromTab && fromTab.length > 1) return fromTab;
    const bars = player.analysis ? songBars() : [];
    if (!bars.length) return [];
    const stretch = 100 / (player.settings ? player.settings.tempo : 100);
    return [...bars.map(bar => bar.start), bars[bars.length - 1].end].map(time => time * stretch);
}

// The loop on the nearest bar lines, at least one bar long.
function snapLoop(loop, bars) {
    if (bars.length < 2) return loop;
    const nearest = (time) => {
        const k = lowerBound(bars, time);
        if (k <= 0) return 0;
        if (k >= bars.length) return bars.length - 1;
        return time - bars[k - 1] <= bars[k] - time ? k - 1 : k;
    };
    const first = nearest(loop.start);
    let last = nearest(loop.end);
    if (last <= first) last = Math.min(bars.length - 1, first + 1);
    if (last <= first) return loop;
    return { start: bars[first], end: Math.min(player.duration, bars[last]) };
}

function initWave() {
    let down = null;  // { x, seconds, bars } where the pointer went down, and the bar lines
    const at = (event) => {
        const box = wave.getBoundingClientRect();
        const fraction = box.width ? Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)) : 0;
        return { x: event.clientX, seconds: Math.min(player.duration, waveSeconds(fraction)) };
    };
    const dragged = (here) => Math.abs(here.x - down.x) >= 4;
    wave.addEventListener('pointerdown', (event) => {
        // The close button sits over the waveform: its clicks are its own.
        if (!player.buffers || (event.target instanceof Element && event.target.closest('button'))) return;
        down = { ...at(event), bars: barTimes() };
        wave.setPointerCapture(event.pointerId);
    });
    wave.addEventListener('pointermove', (event) => {
        if (!down) return;
        const here = at(event);
        if (!dragged(here)) return;
        const span = { start: Math.min(down.seconds, here.seconds), end: Math.max(down.seconds, here.seconds) };
        player.loop = event.altKey ? span : snapLoop(span, down.bars);
        renderPlayer();
    });
    wave.addEventListener('pointerup', (event) => {
        if (!down) return;
        const here = at(event);
        const moved = dragged(here);
        down = null;
        // Marking never turns the loop on: that is the loop button's alone.
        if (!moved) {
            // A click outside the stretch marked lets it go; inside, it only moves there.
            const loop = player.loop;
            if (loop && (here.seconds < loop.start || here.seconds > loop.end)) player.loop = null;
            seek(here.seconds);
        } else if (player.loop.end - player.loop.start < MIN_LOOP_SECONDS) {
            markStretch(null);
        } else {
            markStretch(player.loop);
        }
    });
    wave.addEventListener('pointercancel', () => { down = null; });
    wave.addEventListener('wheel', (event) => {
        if (!player.buffers || !player.duration) return;
        const box = wave.getBoundingClientRect();
        if (event.ctrlKey || event.metaKey) {
            event.preventDefault();  // not the page's zoom
            const fraction = box.width ? Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)) : 0.5;
            zoomWave(event.deltaY < 0 ? WAVE_ZOOM_STEP : 1 / WAVE_ZOOM_STEP, fraction);
        } else if (waveView.zoom > 1) {
            event.preventDefault();
            const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
            setWaveView(waveView.zoom, waveView.start + delta / Math.max(1, box.width) * waveSpan());
        }
    }, { passive: false });
    waveZoom.addEventListener('click', () => setWaveView(1, 0));
    wave.addEventListener('keydown', (event) => {
        if (!player.buffers) return;
        const moves = { ArrowLeft: -5, ArrowRight: 5, PageDown: -30, PageUp: 30 };
        if (event.key in moves) seek(currentPosition() + moves[event.key]);
        else if (event.key === 'Home') seek(0);
        else if (event.key === 'End') seek(player.duration);
        else return;
        event.preventDefault();
    });
    if (typeof ResizeObserver === 'function') new ResizeObserver(() => renderPosition()).observe(wave);
}

function setPlayerStatus(text, isError) {
    playerStatus.textContent = text;
    playerStatus.title = text;
    playerStatus.classList.toggle('is-error', Boolean(isError));
}

const meterSamples = new Float32Array(2048);  // AnalyserNode's default fftSize

function analyserDb(analyser) {
    analyser.getFloatTimeDomainData(meterSamples);
    let peak = 0;
    for (const sample of meterSamples) peak = Math.max(peak, Math.abs(sample));
    return peak > 0 ? Math.round(200 * Math.log10(peak)) / 10 : null;
}

// Live peaks of what is playing, post-fader, like the server's meters.
function updatePreviewMeters() {
    const stereo = (analysers) => analysers.map(analyserDb);
    const stems = {};
    for (const stem of player.voices) stems[stem.id] = stereo(player.nodes.stems[stem.id].analysers);
    updateMeters({ stems, master: stereo(player.nodes.masterAnalysers) });
}

// --- Sections ----------------------------------------------------------------------
//
// The song's parts as the analysis found them (where its pattern of repeats
// changes), each a button under the waveform lettered like the part it
// repeats (A B A B C B: a chorus is the letter that comes back). A click
// loops that part, as if marked on the waveform.

const SECTION_COLOURS = 8;  // .section--0 ... --7 in styles.css, then again

function sectionsOfSong() {
    if (!player.analysis || !player.buffers) return [];
    const fromTab = typeof tabSections === 'function' ? tabSections() : null;
    return fromTab || player.analysis.sections;
}

// Song seconds (100% tempo) to preview seconds, and back.
function previewSeconds(songSeconds) {
    return songSeconds * 100 / (player.settings ? player.settings.tempo : 100);
}

// Whether the parts show under the waveform (SECCIONES), kept in this browser.
const SECTIONS_SHOWN_KEY = 'stem_remover.sections_shown';

function sectionsShown() {
    try {
        return localStorage.getItem(SECTIONS_SHOWN_KEY) === '1';
    } catch {
        return false;
    }
}

function toggleSections() {
    try {
        localStorage.setItem(SECTIONS_SHOWN_KEY, sectionsShown() ? '0' : '1');
    } catch {
        // Blocked storage: nothing to toggle with.
    }
    renderSections();
}

function renderSections() {
    const parts = sectionsOfSong();
    sectionsBtn.setAttribute('aria-pressed', String(sectionsShown()));
    sectionsBtn.hidden = parts.length === 0;
    waveSections.hidden = parts.length === 0 || !sectionsShown();
    renderPlaylistParts();  // the floating playlist's little waveform shows them too
    if (!parts.length) {
        waveSections.replaceChildren();
        return;
    }
    waveSections.replaceChildren(...parts.map((part) => {
        const button = createElement('button', 'section section--' + (part.label % SECTION_COLOURS),
            partTitle(part.label));
        button.type = 'button';
        const left = waveFraction(previewSeconds(part.start));
        button.style.left = `${left * 100}%`;
        button.style.width = `${(waveFraction(previewSeconds(part.end)) - left) * 100}%`;
        const label = t('sections.part', {
            name: partTitle(part.label),
            start: formatTime(previewSeconds(part.start)), end: formatTime(previewSeconds(part.end)),
        });
        button.title = label;
        button.setAttribute('aria-label', label);
        button.addEventListener('click', () => loopPart(part));
        return button;
    }));
    markLoopedSection();
}

function loopPart(part) {
    const start = Math.min(player.duration, previewSeconds(part.start));
    const end = Math.min(player.duration, previewSeconds(part.end));
    if (end - start < MIN_LOOP_SECONDS) return;
    // The part becomes the loop's stretch; whether it loops is the loop
    // button's to say, never a click on a part.
    player.loop = { start, end };
    seek(start);
}

// The index of the part marked as the loop's stretch (looping or not), or -1.
function loopedPartIndex() {
    const loop = player.loop;
    if (!loop) return -1;
    return sectionsOfSong().findIndex(part => Math.abs(loop.start - previewSeconds(part.start)) < 0.01
        && Math.abs(loop.end - Math.min(player.duration, previewSeconds(part.end))) < 0.01);
}

// The part being looped, pressed.
function markLoopedSection() {
    const looped = loopedPartIndex();
    waveSections.querySelectorAll('.section').forEach((button, i) => {
        button.setAttribute('aria-pressed', String(i === looped));
    });
}

// The part before or after (direction -1 or 1), from the keyboard. Looping
// a part, the loop moves to that one; otherwise the song jumps to its start
// (back: to the start of the part playing, unless just past it, as players
// do). True when the song has parts, even at either end.
const PART_BACK_GRACE = 1.5;  // song seconds into a part where "back" still goes to the one before

function stepPart(direction) {
    const parts = sectionsOfSong();
    if (!parts.length) return false;
    const looped = loopedPartIndex();
    if (looped >= 0) {
        const next = Math.max(0, Math.min(parts.length - 1, looped + direction));
        if (next !== looped) loopPart(parts[next]);
        return true;
    }
    const time = chordTimeAt(currentPosition());
    let playing = -1;
    parts.forEach((part, i) => { if (part.start <= time) playing = i; });
    let next = playing + direction;
    if (direction < 0 && playing >= 0 && time - parts[playing].start > PART_BACK_GRACE) next = playing;
    if (next >= 0 && next < parts.length) seek(previewSeconds(parts[next].start));
    else if (next < 0) seek(0);
    return true;
}
