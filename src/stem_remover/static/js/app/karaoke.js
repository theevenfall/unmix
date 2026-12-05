'use strict';
// Part of the page's script (see app.js): KARAOKE, the lyrics full screen, to sing standing
// away from the computer (opened from LETRA's bar). Everything it shows comes from what the
// page already has: the lyrics and their timing (lyrics.js lyricLines, anchors included),
// the chords over each word (lyricRows, named as heard and with the capo), the song's parts
// (sectionsOfSong, with the names given them), its beats (songBeats) and its cover.
//
// - The whole lyrics as one column that glides up as the song goes (never jumps, never
//   blanks): the line being sung in the middle, larger and bright, filling word by word as
//   each is sung (each word's share of its time); the ones around it smaller and faint.
// - Between lines (an instrumental, or before the voice comes in): a note and how long until
//   the voice is back, over the line that comes then (already in the middle).
// - Over it: the cover, the artist and the song, the part playing; under it: the chord
//   now and the next, the song's parts along a progress bar, the time and the key.
// - Behind: the cover, blurred, and three slow glows. A look per page theme
//   (KARAOKE_STYLES; the theme's own until another is picked, kept per browser): the
//   studio's glows take the cover's colours. Nothing on the text moves but a fade as a
//   line comes in (a pulse and big size jumps made singers dizzy); + and - size the text.
//   Still with the page's "no effects" preference or reduced motion.
// Esc (or leaving full screen) closes it; Space and the arrows keep working (session.js).

const karaoke = {
    open: false,
    source: null,     // what the lines were built from (lyricsSource)
    lines: [],        // timed lines: {start, end, cells: [{text, t, chords, held}]}
    rows: [],         // per line: {element, words: [{element, text, t, end}]}
    at: -2,           // the line shown as the one sung (-1: before the first)
    words: [],        // the shown line's words: {element, t, end}
    gap: false,
    idleTimer: 0,
    partsFor: null,   // the parts the progress bar was drawn from
    key: null,        // the song it shows
};
const KARAOKE_GAP_S = 3;        // a pause between lines this long shows the countdown
const KARAOKE_LEAD_S = 0.15;    // a line takes the stage this much before it is sung
const KARAOKE_STYLES = ['studio', 'paper', 'neon', 'cubase', 'vintage', 'future', 'arcade', 'contrast'];
const KARAOKE_STYLE_KEY = 'stem_remover.karaoke_style';   // 'auto' or one of KARAOKE_STYLES
const KARAOKE_ZOOM_KEY = 'stem_remover.karaoke_zoom';
const KARAOKE_ZOOM_STEPS = [0.6, 0.7, 0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75];

function karaokeStored(key) {
    try {
        return localStorage.getItem(key);
    } catch {
        return null;
    }
}

function karaokeStore(key, value) {
    try {
        localStorage.setItem(key, value);
    } catch {
        // not kept: lasts until the page is reloaded
    }
}

// The look shown: the one picked, else the page theme's own.
function karaokeStyle() {
    const kept = karaokeStored(KARAOKE_STYLE_KEY);
    if (KARAOKE_STYLES.includes(kept)) return kept;
    const theme = document.body.dataset.appTheme;
    return KARAOKE_STYLES.includes(theme) ? theme : 'studio';
}

function karaokeZoom() {
    const kept = Number(karaokeStored(KARAOKE_ZOOM_KEY));
    return KARAOKE_ZOOM_STEPS.includes(kept) ? kept : 1;
}

function renderKaraokeLook() {
    const view = karaokeElement('karaoke');
    view.dataset.style = karaokeStyle();
    const zoom = karaokeZoom();
    view.style.setProperty('--k-zoom', String(zoom));
    karaokeElement('karaokeSmaller').disabled = zoom <= KARAOKE_ZOOM_STEPS[0];
    karaokeElement('karaokeLarger').disabled = zoom >= KARAOKE_ZOOM_STEPS[KARAOKE_ZOOM_STEPS.length - 1];
    const pick = karaokeElement('karaokeStyle');
    const auto = !KARAOKE_STYLES.includes(karaokeStored(KARAOKE_STYLE_KEY));
    pick.replaceChildren(...['auto', ...KARAOKE_STYLES].map((name) => {
        const option = document.createElement('option');
        option.value = name;
        option.textContent = name === 'auto' ? t('karaoke.style_auto', { theme: t(`prefs.app_theme_${karaokeStyle()}`) }) : t(`prefs.app_theme_${name}`);
        return option;
    }));
    pick.value = auto ? 'auto' : karaokeStyle();
}

function zoomKaraoke(delta) {
    const at = KARAOKE_ZOOM_STEPS.indexOf(karaokeZoom());
    const next = KARAOKE_ZOOM_STEPS[Math.max(0, Math.min(KARAOKE_ZOOM_STEPS.length - 1, at + delta))];
    karaokeStore(KARAOKE_ZOOM_KEY, String(next));
    renderKaraokeLook();
    karaoke.at = -2;  // centred again at the new size
    markKaraoke(heardPosition());
}

function karaokeElement(id) {
    return document.getElementById(id);
}

function initKaraoke() {
    const view = karaokeElement('karaoke');
    const button = karaokeElement('lyricsKaraoke');
    if (!view || !button) return;
    button.addEventListener('click', openKaraoke);
    karaokeElement('karaokeClose').addEventListener('click', closeKaraoke);
    karaokeElement('karaokeSmaller').addEventListener('click', () => zoomKaraoke(-1));
    karaokeElement('karaokeLarger').addEventListener('click', () => zoomKaraoke(1));
    karaokeElement('karaokeStyle').addEventListener('change', (event) => {
        const value = event.target.value;
        karaokeStore(KARAOKE_STYLE_KEY, KARAOKE_STYLES.includes(value) ? value : 'auto');
        renderKaraokeLook();
    });
    karaokeElement('karaokeChords').addEventListener('click', () => {
        view.classList.toggle('no-chords');
        karaokeElement('karaokeChords').setAttribute('aria-pressed', String(!view.classList.contains('no-chords')));
    });
    document.addEventListener('fullscreenchange', () => {
        if (karaoke.open && document.fullscreenElement !== view) closeKaraoke();
    });
    document.addEventListener('keydown', (event) => {
        if (karaoke.open && event.key === 'Escape') {
            event.preventDefault();
            closeKaraoke();
        }
    });
    window.addEventListener('resize', () => {
        if (karaoke.open) karaoke.at = -2;  // centred again on the next frame
    });
    // The pointer and the controls fade when the mouse rests.
    view.addEventListener('pointermove', () => {
        view.classList.remove('is-idle');
        clearTimeout(karaoke.idleTimer);
        karaoke.idleTimer = setTimeout(() => view.classList.add('is-idle'), 2500);
    });
}

function openKaraoke() {
    const view = karaokeElement('karaoke');
    if (!view || player.key === null) return;
    karaoke.open = true;
    karaoke.source = null;
    karaoke.at = -2;
    karaoke.partsFor = null;
    karaoke.key = player.key;
    view.hidden = false;
    renderKaraokeLook();
    paintKaraokeSong();
    // A song never looked up: look it up now (as opening LETRA would).
    if (lyricsView.data === null && !lyricsView.busy) fetchLyrics(false);
    if (view.requestFullscreen) view.requestFullscreen().catch(() => {});  // else: the whole window
    markKaraoke(heardPosition());
}

function closeKaraoke() {
    if (!karaoke.open) return;
    karaoke.open = false;
    const view = karaokeElement('karaoke');
    view.hidden = true;
    if (document.fullscreenElement === view && document.exitFullscreen) document.exitFullscreen().catch(() => {});
}

// The cover behind, its colours in the glows, the names on top.
function paintKaraokeSong() {
    const song = songs.find(s => s.key === player.key);
    const view = karaokeElement('karaoke');
    karaokeElement('karaokeArtist').textContent = song ? (song.artist || '') : '';
    karaokeElement('karaokeTrack').textContent = song ? (song.track || song.title || '') : player.title;
    const thumb = karaokeElement('karaokeThumb');
    thumb.replaceChildren(song ? coverArt(song, 'side') : createElement('span'));
    const backdrop = karaokeElement('karaokeCover');
    backdrop.style.backgroundImage = '';
    view.style.removeProperty('--cover1');
    view.style.removeProperty('--cover2');
    view.style.removeProperty('--cover3');
    if (!song || !song.cover) return;
    const url = `/api/library/${encodeURIComponent(song.key)}/cover` + (song.coverVersion ? `?v=${song.coverVersion}` : '');
    backdrop.style.backgroundImage = `url("${url}")`;
    const img = new Image();
    img.addEventListener('load', () => {
        const colours = coverColours(img);
        if (!colours) return;
        colours.forEach((rgb, k) => view.style.setProperty(`--cover${k + 1}`, `rgb(${rgb.join(' ')})`));
    });
    img.src = url;
}

// Three colours of the cover (its top left, centre and bottom right, each the average of a
// patch, made lively): the glows behind the lyrics. Null if it can't be read.
function coverColours(img) {
    try {
        const canvas = document.createElement('canvas');
        canvas.width = 24;
        canvas.height = 24;
        const ctx = canvas.getContext('2d', { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, 24, 24);
        const patch = (x, y) => {
            const data = ctx.getImageData(x, y, 8, 8).data;
            const sum = [0, 0, 0];
            for (let i = 0; i < data.length; i += 4) for (let c = 0; c < 3; c++) sum[c] += data[i + c];
            const avg = sum.map(v => v / (data.length / 4));
            // More saturated and never too dark: a glow, not a stain.
            const mean = (avg[0] + avg[1] + avg[2]) / 3;
            const lifted = avg.map(v => mean + (v - mean) * 1.6);
            const top = Math.max(...lifted, 1);
            const scale = top < 140 ? 140 / top : 1;
            return lifted.map(v => Math.round(Math.min(255, Math.max(0, v * scale))));
        };
        return [patch(0, 0), patch(8, 8), patch(16, 16)];
    } catch {
        return null;
    }
}

// The timed lines with their chords (rebuilt when the lyrics, chords or capo change).
function karaokeLines() {
    const source = lyricsSource();
    if (sameSource(source, karaoke.source)) return karaoke.lines;
    karaoke.source = source;
    karaoke.at = -2;
    const data = lyricsView.data;
    if (!data || !data.source) {
        karaoke.lines = [];
        return karaoke.lines;
    }
    karaoke.lines = lyricRows(lyricLines(data), chordsOfSong())
        .filter(row => row.kind === 'line' && row.start !== null && row.cells.some(cell => cell.text));
    return karaoke.lines;
}

// One line as words, each with the chord that starts on it above.
function karaokeLine(element, line) {
    const words = line.cells.map((cell, k) => {
        const word = createElement('span', 'karaoke__word');
        const names = cell.chords.length ? cell.chords : (cell.held ? [cell.held] : []);
        if (names.length) {
            word.append(createElement('span', 'karaoke__wchord' + (cell.held && !cell.chords.length ? ' is-held' : ''),
                names.map(shapeName).join(' ')));
        }
        const text = createElement('span', 'karaoke__text', cell.text);
        word.append(text);
        const next = line.cells[k + 1];
        const until = next && next.t !== null ? next.t : line.end;  // a held word fills while held
        return { element: word, text, t: cell.t, end: cell.end && cell.end < until ? cell.end : until };
    });
    // Words with a space between (they copy as text, and wrap where a line would).
    const parts = [];
    words.forEach((w, k) => {
        if (k) parts.push(document.createTextNode(' '));
        parts.push(w.element);
    });
    element.replaceChildren(...parts);
    return words;
}

// The column of every line, built once per lyrics (and chords, and capo).
function buildKaraokeList(lines) {
    karaoke.rows = lines.map((line) => {
        const element = createElement('p', 'karaoke__line');
        return { element, words: karaokeLine(element, line) };
    });
    karaokeElement('karaokeList').replaceChildren(...karaoke.rows.map(row => row.element));
    karaoke.at = -2;
}

// The line `index` in the middle of the stage (a little over it): the column glides there.
function centreKaraokeLine(index) {
    const list = karaokeElement('karaokeList');
    const row = karaoke.rows[Math.max(0, index)];
    if (!row) return;
    const stage = karaokeElement('karaokeStage');
    const target = stage.clientHeight * 0.44 - (row.element.offsetTop + row.element.offsetHeight / 2);
    list.style.transform = `translateY(${Math.round(target)}px)`;
}

function karaokeEmptyText() {
    const data = lyricsView.data;
    if (lyricsView.busy || data === undefined) return t('karaoke.searching');
    return lyricsEmptyText(data) || t('lyrics.none');
}

// Every frame the player draws (preview.js renderPosition), and on a seek.
function markKaraoke(position) {
    if (!karaoke.open) return;
    if (karaoke.key !== player.key) {
        karaoke.key = player.key;
        karaoke.partsFor = null;
        paintKaraokeSong();
    }
    const time = chordTimeAt(position);
    const before = karaoke.lines;
    const lines = karaokeLines();
    if (lines !== before || karaoke.rows.length !== lines.length) buildKaraokeList(lines);
    karaokeElement('karaokeEmpty').hidden = lines.length > 0;
    if (!lines.length) karaokeElement('karaokeEmpty').textContent = karaokeEmptyText();
    // The line on stage: the last one begun (a little ahead, to be read in time).
    let at = -1;
    for (let i = 0; i < lines.length; i++) if (lines[i].start - KARAOKE_LEAD_S <= time) at = i;
    const line = lines[at] || null;
    const next = lines[at + 1] || null;
    // A long pause before the next line: the countdown takes the stage.
    const gap = Boolean(next) && (!line || time > line.end + 0.3) && next.start - time > KARAOKE_GAP_S;
    if (at !== karaoke.at || gap !== karaoke.gap) {
        karaoke.at = at;
        karaoke.gap = gap;
        // In a pause (or before the first line) the next line waits in the middle.
        const shown = gap || at < 0 ? at + 1 : at;
        karaoke.rows.forEach((row, i) => {
            row.element.classList.toggle('is-now', i === shown && !gap && at >= 0);
            row.element.classList.toggle('is-next', i === shown && (gap || at < 0));
            row.element.classList.toggle('is-near', Math.abs(i - shown) === 1);
            row.element.classList.toggle('is-past', i < shown);
        });
        karaoke.words = !gap && at >= 0 && karaoke.rows[at] ? karaoke.rows[at].words : [];
        centreKaraokeLine(shown);
        karaokeElement('karaokeGap').hidden = !gap;
    }
    if (gap) {
        const left = Math.max(0, Math.ceil(next.start - time));
        karaokeElement('karaokeGapText').textContent = t(line ? 'karaoke.voice_back' : 'karaoke.voice_in', { s: left });
    }
    // Each word fills as it is sung: over the time it is held (the speech aligner's
    // end), else its share of the time to the next word.
    for (const w of karaoke.words) {
        const span = Math.max(0.05, w.end - w.t);
        const fill = Math.min(1, Math.max(0, (time - w.t) / span));
        const value = `${Math.round(fill * 1000) / 10}%`;
        if (w.text.style.getPropertyValue('--fill') !== value) w.text.style.setProperty('--fill', value);
        w.element.classList.toggle('is-sung', fill >= 1);
    }
    renderKaraokeInfo(position, time);
}

// The part, the chords now and next, the progress with its parts, the time and the key.
function renderKaraokeInfo(position, time) {
    const parts = sectionsOfSong();
    const part = parts.find(p => p.start <= time && time < p.end);
    karaokeElement('karaokePart').textContent = part ? partTitle(part.label) : '';
    karaokeElement('karaokePart').hidden = !part;
    const chords = chordsOfSong();
    let now = -1;
    for (let i = 0; i < chords.length; i++) if (chords[i].start <= time) now = i;
    let next = now + 1;
    while (next < chords.length && now >= 0 && sameChord(chords[next], chords[now])) next += 1;
    karaokeElement('karaokeChordNow').textContent = now >= 0 && time < chords[now].end ? shapeName(chords[now]) : '—';
    karaokeElement('karaokeChordNext').textContent = chords[next] ? shapeName(chords[next]) : '';
    const duration = player.duration || 1;
    karaokeElement('karaokeFill').style.width = `${Math.min(100, position / duration * 100)}%`;
    if (karaoke.partsFor !== parts) {
        karaoke.partsFor = parts;
        karaokeElement('karaokeParts').replaceChildren(...parts.map((p) => {
            const seg = createElement('span', 'karaoke__seg');
            const left = previewSeconds(p.start) / duration;
            seg.style.left = `${left * 100}%`;
            seg.style.width = `${(previewSeconds(p.end) / duration - left) * 100}%`;
            seg.style.setProperty('--part-hue', String((p.label * 67) % 360));
            seg.title = partTitle(p.label);
            return seg;
        }));
    }
    karaokeElement('karaokeTime').textContent = `${formatTime(position)} / ${formatTime(duration)}`;
    karaokeElement('karaokeKey').textContent = metroInfo.textContent;
}
