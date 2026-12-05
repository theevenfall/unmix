'use strict';
// Part of the page's script (see app.js): Socket.IO, the device, the language and generic helpers.

// --- Socket.IO ---------------------------------------------------------------

function initSocket() {
    socket = io();
    socket.on('connect', () => {
        // Room membership belongs to the connection: rejoin after a reconnect.
        for (const job of runningJobs()) socket.emit('subscribe', { job_id: job.id });
    });
    socket.on('progress', handleProgress);
}

// --- Device ----------------------------------------------------------------------

// Where songs are separated, shown in the header; it also sets the RoFormer hint.
async function loadSystem() {
    try {
        const response = await fetch('/api/system');
        const data = await response.json();
        if (!response.ok || typeof data.device !== 'string') return;
        system = data;
    } catch {
        return;  // only informative: the app works without it
    }
    renderDevice();
    renderMixer();
}

function renderDevice() {
    const name = String(system.device_name || '');
    // "NVIDIA GeForce RTX 3060 Laptop GPU" -> "RTX 3060 Laptop GPU"
    const short = name.replace(/^NVIDIA (GeForce )?/, '');
    deviceTag.textContent = system.device === 'cpu' ? 'CPU' : 'GPU · ' + short;
    deviceTag.title = name + (system.forced ? t('device.forced') : '');
    const where = system.model_devices && typeof system.model_devices === 'object' ? system.model_devices : {};
    prefModels.replaceChildren(...Object.entries(where)
        .filter(([model, device]) => typeof model === 'string' && typeof device === 'string')
        .map(([model, device]) => createElement('li', null, t('prefs.model_on', {
            model: t('model.' + model), device: device === 'cpu' ? 'CPU' : 'GPU',
        }))));
    prefVersion.textContent = t('prefs.version', {
        version: typeof system.version === 'string' ? system.version : '?',
        ytdlp: typeof system.yt_dlp === 'string' ? system.yt_dlp : '?',
    });
    renderOptins();
    renderCodeVersion();
}

// Which code is running, when the app runs from a git checkout: its branch,
// commit and when it was made, and when the server started. The page's files
// follow the checkout; the server's Python is what it started with: when the
// two differ, it says to restart the server.
function renderCodeVersion() {
    const code = cleanCode(system && system.code);
    const started = cleanCode(system && system.started_code);
    prefCode.classList.toggle('is-warn', Boolean(code && started && code.commit !== started.commit));
    if (!code) {
        prefCode.textContent = '';
        prefCode.hidden = true;
        return;
    }
    prefCode.hidden = false;
    const when = (seconds) => new Date(seconds * 1000).toLocaleString(lang === 'es' ? 'es-AR' : 'en-GB',
        { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).replace(',', '');
    const startedAt = Number.isFinite(system.started_at) && system.started_at > 0 ? when(system.started_at) : '?';
    let text = t('prefs.code', { branch: code.branch || t('prefs.code_detached'), commit: code.commit,
        made: code.time ? when(code.time) : '?', started: startedAt });
    if (started && started.commit !== code.commit) {
        text += t('prefs.code_stale', { commit: started.commit, branch: started.branch || t('prefs.code_detached') });
    }
    prefCode.textContent = text;
}

// A code description from /api/system, or null: only what it should hold.
function cleanCode(value) {
    if (!value || typeof value !== 'object' || typeof value.commit !== 'string'
        || !/^[0-9a-f]{7}$/.test(value.commit)) return null;
    return {
        branch: typeof value.branch === 'string' && value.branch ? value.branch.slice(0, 80) : null,
        commit: value.commit,
        time: Number.isFinite(value.time) && value.time > 0 ? value.time : null,
    };
}

// --- Preferences --------------------------------------------------------------------
//
// The gear in the toolbar opens a dialog with what the main window doesn't
// need in sight: the language, where songs are separated, the program's
// version and the keyboard shortcuts.

// --- Theme ---------------------------------------------------------------------------
//
// The look of the whole page: styles.css body[data-app-theme] ("studio" is
// its :root, no attribute). Kept per browser; a stored name it doesn't know
// is ignored.

const APP_THEME_KEY = 'stem_remover.app_theme';
const APP_THEMES = ['studio', 'paper', 'neon', 'cubase', 'vintage', 'future', 'arcade', 'contrast'];
// The chord view's look (sheet.js CHORD_THEMES) each theme picks when chosen,
// and the tab goes to its look "from the theme" (tabs.js): either can be
// changed after.
const APP_THEME_CHORDS = {
    studio: 'night', paper: 'sepia', neon: 'slate', cubase: 'slate', vintage: 'sepia', future: 'night',
    arcade: 'night', contrast: 'night',
};

function appThemeNow() {
    let stored = null;
    try {
        stored = localStorage.getItem(APP_THEME_KEY);
    } catch {
        // Blocked storage: the first theme.
    }
    return APP_THEMES.includes(stored) ? stored : APP_THEMES[0];
}

function setAppTheme(name) {
    if (!APP_THEMES.includes(name)) return;
    try {
        localStorage.setItem(APP_THEME_KEY, name);
    } catch {
        // Not kept: the theme lasts until the page is left.
    }
    // With effects on, the old theme fades into the new one (the browser's
    // view transition: a snapshot crossfaded, nothing for the page to animate).
    if (effectsOn() && typeof document.startViewTransition === 'function'
        && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        let applied = false;
        const apply = () => {
            if (!applied) renderAppTheme(name);
            applied = true;
        };
        document.startViewTransition(apply);
        // A page not painting (in the background) never gets to the transition:
        // the theme goes on anyway.
        setTimeout(apply, 400);
    } else {
        renderAppTheme(name);
    }
    setChordTheme(APP_THEME_CHORDS[name]);
    if (typeof setTabTheme === 'function') setTabTheme('theme');
}

function renderAppTheme(name = appThemeNow()) {
    if (name === APP_THEMES[0]) delete document.body.dataset.appTheme;
    else document.body.dataset.appTheme = name;
    appTheme.replaceChildren(...APP_THEMES.map(theme => new Option(t('prefs.app_theme_' + theme), theme)));
    appTheme.value = name;
    // The app window's title bar: the toolbar's colour (Chrome reads theme-color).
    const bar = document.querySelector('.toolbar');
    const meta = document.getElementById('themeColor');
    if (bar && meta) meta.content = getComputedStyle(bar).backgroundColor;
    // The page's scrollbar is <html>'s, outside the body the theme is set on.
    document.documentElement.style.scrollbarColor = getComputedStyle(document.body).scrollbarColor;
    readWaveColours();  // the waveform is drawn on a canvas: its colours are read from the theme
    if (typeof repaintTabs === 'function' && tabTheme() === 'theme') repaintTabs();  // so is the tab
    if (typeof renderPosition === 'function' && player.context) renderPosition();
}

// --- Effects: short transitions (styles.css "Effects"), on unless turned off.

const EFFECTS_KEY = 'stem_remover.effects';

function effectsOn() {
    try {
        return localStorage.getItem(EFFECTS_KEY) !== '0';
    } catch {
        return true;
    }
}

function setEffects(on) {
    try {
        localStorage.setItem(EFFECTS_KEY, on ? '1' : '0');
    } catch {
        // Not kept: lasts until the page is left.
    }
    renderEffects();
}

function renderEffects() {
    document.body.classList.toggle('no-effects', !effectsOn());
    fxToggle.checked = effectsOn();
}

function initSettings() {
    appTheme.addEventListener('change', () => setAppTheme(appTheme.value));
    fxToggle.addEventListener('change', () => setEffects(fxToggle.checked));
    initLogoStyle();
    quitBtn.addEventListener('click', quitApp);
    renderAppTheme();
    renderEffects();
    settingsBtn.addEventListener('click', () => {
        if (!settingsDialog.open) settingsDialog.showModal();
        loadCache();
        loadLibraryFolder();
    });
    cacheLimit.addEventListener('change', setCacheLimit);
    libraryFolderSave.addEventListener('click', () => moveLibrary(libraryFolderInput.value.trim()));
    libraryFolderInput.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') moveLibrary(libraryFolderInput.value.trim());
    });
    libraryFolderDefault.addEventListener('click', () => moveLibrary(''));
    settingsClose.addEventListener('click', () => settingsDialog.close());
    // A click on the backdrop (the dialog itself, outside its content) closes it;
    // not the one that ends a drag of its head.
    settingsDialog.addEventListener('click', (event) => {
        if (event.target === settingsDialog && !dialogJustDragged(settingsDialog)) settingsDialog.close();
    });
    draggableDialog(settingsDialog, settingsDialog.querySelector('.prefs__head'));
    initPrefsPages();
    initFullscreen();
}

// --- Preference pages -------------------------------------------------------------------
// One page at a time, picked on the left (a tab list: arrows and Home/End move along it).
// The page last looked at opens again, kept in this browser (read back only if it exists).

const PREFS_PAGE_KEY = 'stem_remover.prefs_page';

function prefsTabs() {
    return [...prefsNav.querySelectorAll('[role="tab"]')];
}

function showPrefsPage(page, focus = false) {
    const tabs = prefsTabs();
    const tab = tabs.find(b => b.dataset.page === page) || tabs[0];
    for (const other of tabs) {
        const on = other === tab;
        other.setAttribute('aria-selected', String(on));
        other.tabIndex = on ? 0 : -1;
        const panel = $(other.getAttribute('aria-controls'));
        if (panel) panel.hidden = !on;
    }
    if (focus) tab.focus();
    try {
        localStorage.setItem(PREFS_PAGE_KEY, tab.dataset.page);
    } catch {
        // not kept: the first page opens next time
    }
}

function initPrefsPages() {
    let kept = null;
    try {
        kept = localStorage.getItem(PREFS_PAGE_KEY);
    } catch {
        kept = null;
    }
    const tabs = prefsTabs();
    if (!tabs.length) return;
    showPrefsPage(tabs.some(b => b.dataset.page === kept) ? kept : tabs[0].dataset.page);
    for (const tab of tabs) tab.addEventListener('click', () => showPrefsPage(tab.dataset.page));
    prefsNav.addEventListener('keydown', (event) => {
        const all = prefsTabs();
        const at = all.indexOf(document.activeElement);
        if (at < 0) return;
        const moves = { ArrowDown: at + 1, ArrowRight: at + 1, ArrowUp: at - 1, ArrowLeft: at - 1, Home: 0, End: all.length - 1 };
        if (!(event.key in moves)) return;
        event.preventDefault();
        const next = (moves[event.key] + all.length) % all.length;
        showPrefsPage(all[next].dataset.page, true);
    });
}

// --- Full screen ------------------------------------------------------------------------
// The app window opens maximized (launch.py); full screen is the page's, turned on here or
// with F11 (the browser's own, which the page can't see: the box then says what it can).

function pageFullscreen() {
    return document.fullscreenElement === document.documentElement;
}

function renderFullscreen() {
    fullscreenToggle.checked = pageFullscreen();
    fullscreenToggle.disabled = !document.fullscreenEnabled;
}

async function setFullscreen(on) {
    try {
        if (on && !pageFullscreen()) await document.documentElement.requestFullscreen();
        else if (!on && document.fullscreenElement) await document.exitFullscreen();
    } catch {
        // refused (no click behind it, or not allowed here): the box shows what is so
    }
    renderFullscreen();
}

function initFullscreen() {
    fullscreenToggle.addEventListener('change', () => setFullscreen(fullscreenToggle.checked));
    document.addEventListener('fullscreenchange', renderFullscreen);
    renderFullscreen();
}

// --- Dialogs moved by their head -------------------------------------------------------
// A modal dialog sits centred; dragged by its head it goes where it is let go
// (kept on the screen), and stays there until the page is reloaded.

function draggableDialog(dialog, head) {
    if (!head) return;
    head.classList.add('is-draggable');
    head.addEventListener('pointerdown', (event) => {
        if (event.button !== 0 || event.target.closest('button, input, select, a')) return;
        const box = dialog.getBoundingClientRect();
        const start = { x: event.clientX, y: event.clientY, left: box.left, top: box.top };
        let moved = false;
        const move = (e) => {
            const dx = e.clientX - start.x;
            const dy = e.clientY - start.y;
            if (!moved && Math.hypot(dx, dy) < 3) return;
            moved = true;
            const left = Math.min(window.innerWidth - 80, Math.max(0, start.left + dx));
            const top = Math.min(window.innerHeight - 40, Math.max(0, start.top + dy));
            dialog.style.margin = '0';
            dialog.style.left = `${Math.round(left)}px`;
            dialog.style.top = `${Math.round(top)}px`;
        };
        const stop = () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', stop);
            if (moved) dialog.dataset.draggedAt = String(performance.now());
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', stop);
    });
}

function dialogJustDragged(dialog) {
    return performance.now() - Number(dialog.dataset.draggedAt || 0) < 400;
}

// --- Library size (preferences) ------------------------------------------------------
//
// How much the separated songs take, and the limit past which the least
// recently used go (the server's stem cache; STEM_REMOVER_CACHE_GB fixes it).

const GB = 1 << 30;
const CACHE_GB_MIN = 1;
const CACHE_GB_MAX = 1000;
const SONG_NAME_MAX = 200;  // characters in a renamed artist or track (songs.js)
let cacheInfo = null;  // GET /api/cache, checked by renderCache

async function loadCache() {
    try {
        const response = await fetch('/api/cache');
        const data = await response.json();
        if (!response.ok) throw new ServerError(data, 'prefs.cache_failed');
        cacheInfo = data;
    } catch {
        cacheInfo = null;
    }
    renderCache();
}

function formatGb(bytes) {
    const gb = bytes / GB;
    return gb.toLocaleString(lang, { maximumFractionDigits: gb < 10 ? 1 : 0 }) + ' GB';
}

function renderCache(problem) {
    const info = cacheInfo;
    const ok = info !== null && typeof info === 'object' && Number.isInteger(info.songs)
        && Number.isFinite(info.bytes) && Number.isFinite(info.max_bytes);
    cacheUsage.textContent = problem || (ok ? t('prefs.cache_usage', {
        n: info.songs, used: formatGb(info.bytes), max: formatGb(info.max_bytes),
    }) : '');
    if (document.activeElement !== cacheLimit) {
        cacheLimit.value = ok ? String(Math.round(info.max_bytes / GB * 10) / 10) : '';
    }
    cacheLimit.disabled = !ok || info.fixed === true;
    cacheLimit.title = ok && info.fixed === true ? t('prefs.cache_fixed') : '';
}

async function setCacheLimit() {
    const gb = Number(cacheLimit.value);
    if (!Number.isFinite(gb) || gb < CACHE_GB_MIN || gb > CACHE_GB_MAX) {
        cacheLimit.value = '';
        renderCache(t('prefs.cache_range', { min: CACHE_GB_MIN, max: CACHE_GB_MAX }));
        return;
    }
    const shrinks = cacheInfo && gb * GB < cacheInfo.bytes;
    if (shrinks && !window.confirm(t('prefs.cache_shrink_confirm', { max: formatGb(gb * GB) }))) {
        cacheLimit.blur();
        renderCache();
        return;
    }
    let problem;
    try {
        const response = await postApi('/api/cache/limit', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ gb }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'prefs.cache_failed');
        cacheInfo = data;
    } catch (error) {
        problem = errorText(error);
    }
    cacheLimit.blur();
    renderCache(problem);
    if (shrinks) dropEvicted();
}

// --- The songs' folder (preferences) ------------------------------------------------
//
// Where the separated songs are kept (the server's stem cache). Picking
// another moves them all there; "" goes back to the default folder.

let libraryFolder = null;  // GET /api/library/folder

async function loadLibraryFolder() {
    try {
        const response = await fetch('/api/library/folder');
        const data = await response.json();
        libraryFolder = response.ok && typeof data.folder === 'string' ? data : null;
    } catch {
        libraryFolder = null;
    }
    renderLibraryFolder();
}

function renderLibraryFolder(message) {
    const known = libraryFolder !== null;
    libraryFolderNow.textContent = known ? libraryFolder.folder : '';
    libraryFolderDefault.hidden = !known || libraryFolder.is_default === true;
    libraryFolderSave.disabled = !known;
    if (message !== undefined) libraryFolderHint.textContent = message;
}

async function moveLibrary(folder) {
    if (folder === '' && libraryFolder && libraryFolder.is_default) return;
    if (folder !== '' && !/^([A-Za-z]:[\\/]|\/|\\\\)/.test(folder)) {
        renderLibraryFolder(t('server.folder_not_absolute'));
        return;
    }
    const n = cacheInfo && Number.isInteger(cacheInfo.songs) ? cacheInfo.songs : 0;
    const size = cacheInfo && Number.isFinite(cacheInfo.bytes) ? formatGb(cacheInfo.bytes) : '';
    const where = folder || (libraryFolder ? libraryFolder.default : '');
    if (!window.confirm(t('prefs.library_folder_confirm', { n, size, folder: where }))) return;
    libraryFolderSave.disabled = true;
    renderLibraryFolder(t('prefs.library_folder_moving'));
    let message;
    try {
        const response = await postApi('/api/library/folder', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ folder }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'prefs.library_folder_failed');
        message = t('prefs.library_folder_moved', {
            n: Number.isInteger(data.moved) ? data.moved : 0, kept: Number.isInteger(data.kept) ? data.kept : 0,
        });
        libraryFolderInput.value = '';
    } catch (error) {
        message = errorText(error);
    }
    await loadLibraryFolder();
    renderLibraryFolder(message);
    loadCache();
    dropEvicted();  // songs left behind (the new folder had them) leave the list
}

// --- Language ----------------------------------------------------------------------

function setLanguage(value) {
    if (!LANGUAGES.includes(value) || value === lang) return;
    lang = value;
    rememberLanguage(value);
    renderLanguage();
}

// Redraw every text in the current language. Lines already in the event log
// stay as they were written.
function renderLanguage() {
    applyStaticText();
    langEs.setAttribute('aria-pressed', String(lang === 'es'));
    langEn.setAttribute('aria-pressed', String(lang === 'en'));
    labelStrips();
    renderSongs();
    renderMixer();
    renderStatus();
    renderStages();
    renderPlayer();
    renderChordTheme();
    renderAppTheme();
    renderLogoStyle();
    renderSidePanel();
    renderShortcuts();
    if (system) renderDevice();
    if (atrilStatus) renderAtril();  // app/atril.js: its menu and notices are drawn there
    if (legalDialog.open) renderLegal();
    if (optinDialog.open) renderOptinNotice();
    renderDemo();
}

// --- Device (continued) -------------------------------------------------------------

// BS-RoFormer on the CPU takes about ten times the song's length (measured).
function roformerOnCpu() {
    return system !== null && system.model_devices?.bs_roformer_sw === 'cpu';
}

// --- Generic helpers -----------------------------------------------------------

// Every state-changing request goes through here: the server refuses POSTs
// without this header, which an HTML form on another site can't add (CSRF).
function postApi(url, init = {}) {
    return fetch(url, {
        ...init,
        method: 'POST',
        headers: { ...(init.headers || {}), 'X-Stem-Remover': '1' },
    });
}

// postApi's init for a JSON object (most routes read one: without it they answer 400).
function jsonBody(body) {
    return { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

// Create an element whose text is set with textContent (never parsed as HTML)
function createElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
}

// An element whose text follows the language (data-i18n, see i18n.js)
function createTextElement(tag, className, key) {
    const element = createElement(tag, className, t(key));
    element.dataset.i18n = key;
    return element;
}

// An error to show the user, worded in the language of the moment it's shown.
class UiError extends Error {
    constructor(key, params) {
        super(t(key, params));
        this.key = key;
        this.params = params;
    }

    text() {
        return t(this.key, this.params);
    }
}

// An error answer from the server: {error, code, params}.
class ServerError extends Error {
    constructor(data, fallbackKey) {
        super(serverText(data, fallbackKey));
        this.data = data;
        this.fallbackKey = fallbackKey;
    }

    text() {
        return serverText(this.data, this.fallbackKey);
    }
}

// The text of any error caught: ours are translated, others (a network
// failure) come with the browser's own message.
function errorText(error) {
    return typeof error.text === 'function' ? error.text() : error.message;
}

// Replace a container's content with a one-line message (kind: '', 'ok', 'error')
function showMessage(container, text, kind) {
    const message = createElement('p', 'message' + (kind ? ' message--' + kind : ''), text);
    container.replaceChildren(message);
}

// Only https: URLs may be used as image sources
function httpsUrlOrEmpty(value) {
    try {
        return new URL(value).protocol === 'https:' ? value : '';
    } catch {
        return '';
    }
}

function formatDb(db) {
    if (db === null || db === undefined) return '—';
    return (db > 0 ? '+' : '') + db.toFixed(1);
}

function formatSemitones(n) {
    return n === 0 ? '0' : `${n > 0 ? '+' : '−'}${Math.abs(n)} st`;
}

// What went wrong adding or changing songs: it shows under the search, so the
// side panel opens to show it.
function hint(text) {
    inputHint.textContent = text || '';
    if (text) setSideOpen(true);
}

// --- Side panel -----------------------------------------------------------------------
//
// The right panel (searching, practice, export) is a drawer: closed it is only
// its tab at the window's edge, open it is twice the old column (styles.css).
// Closed by default; this browser remembers it open. Narrow windows, where the
// panel sits under the console, always show it (the tab is hidden there).

const SIDE_KEY = 'stem_remover.side_open';
let sideOpen = false;

function initSidePanel() {
    try {
        sideOpen = localStorage.getItem(SIDE_KEY) === '1';
    } catch {
        // Storage blocked: closed, the default.
    }
    for (const button of sideButtons()) button.addEventListener('click', () => setSideOpen(!sideOpen));
    renderSidePanel();
}

function setSideOpen(open) {
    if (open === sideOpen) return;
    sideOpen = open;
    try {
        localStorage.setItem(SIDE_KEY, open ? '1' : '0');
    } catch {
        // Not remembered: the next visit starts closed.
    }
    renderSidePanel();
}

// The button that opens it, in the top bar.
function sideButtons() {
    return ['topSideBtn'].map(id => document.getElementById(id)).filter(Boolean);
}

function renderSidePanel() {
    sidePanel.classList.toggle('is-collapsed', !sideOpen);
    const label = t(sideOpen ? 'side.close' : 'side.open');
    for (const button of sideButtons()) {
        button.setAttribute('aria-expanded', String(sideOpen));
        button.classList.toggle('is-open', sideOpen);
        button.title = label;
        button.setAttribute('aria-label', label);
    }
}

// --- Splitters: drag the edge between the songs and the mixer, or between the faders
// and the chords/tabs, to give one side more room. The widths are kept per browser.
const LAYOUT_KEY = 'stem_remover.layout';
const LAYOUT_LIMITS = { songs: { min: 240, max: 640 }, mix: { min: 420 } };

function readLayout() {
    try {
        const saved = JSON.parse(localStorage.getItem(LAYOUT_KEY) || 'null');
        return saved && typeof saved === 'object' ? saved : {};
    } catch {
        return {};  // storage blocked or unreadable: the defaults
    }
}

function rememberLayout(layout) {
    try {
        localStorage.setItem(LAYOUT_KEY, JSON.stringify(layout));
    } catch {
        // not kept: the widths last until the page is reloaded
    }
}

// Sets the songs' or the mixer's width (px), within its limits, and keeps it.
function setPanelWidth(name, px) {
    const songs = document.querySelector('.songs');
    const mixleft = document.querySelector('.mixleft');
    const mixbody = document.querySelector('.mixbody');
    if (!songs || !mixleft || !mixbody) return;
    const layout = readLayout();
    if (name === 'songs') {
        const width = Math.round(Math.min(LAYOUT_LIMITS.songs.max, Math.max(LAYOUT_LIMITS.songs.min, px)));
        songs.style.flex = `0 0 ${width}px`;
        songs.style.maxWidth = 'none';
        layout.songs = width;
    } else {
        const max = mixbody.clientWidth - 240;
        const width = Math.round(Math.min(max, Math.max(LAYOUT_LIMITS.mix.min, px)));
        mixleft.style.flex = `0 0 ${width}px`;
        layout.mix = width;
    }
    rememberLayout(layout);
}

function initSplitters() {
    const songs = document.getElementById('splitSongs');
    const views = document.getElementById('splitViews');
    if (!songs || !views) return;
    const saved = readLayout();
    if (Number.isFinite(saved.songs)) setPanelWidth('songs', saved.songs);
    if (Number.isFinite(saved.mix)) setPanelWidth('mix', saved.mix);
    const drag = (splitter, name, edge) => {
        splitter.addEventListener('pointerdown', (event) => {
            event.preventDefault();
            splitter.setPointerCapture(event.pointerId);
            splitter.classList.add('is-dragging');
            const move = (moved) => setPanelWidth(name, edge(moved.clientX));
            const stop = () => {
                splitter.classList.remove('is-dragging');
                splitter.removeEventListener('pointermove', move);
                splitter.removeEventListener('pointerup', stop);
                splitter.removeEventListener('pointercancel', stop);
            };
            splitter.addEventListener('pointermove', move);
            splitter.addEventListener('pointerup', stop);
            splitter.addEventListener('pointercancel', stop);
        });
        splitter.addEventListener('keydown', (event) => {
            const step = { ArrowLeft: -16, ArrowRight: 16 }[event.key];
            if (!step) return;
            event.preventDefault();
            const panel = name === 'songs' ? document.querySelector('.songs') : document.querySelector('.mixleft');
            setPanelWidth(name, panel.getBoundingClientRect().width + step);
        });
    };
    drag(songs, 'songs', x => x - document.querySelector('.songs').getBoundingClientRect().left);
    drag(views, 'mix', x => x - document.querySelector('.mixleft').getBoundingClientRect().left);
}

// --- Logo look: how the band logos sit in the artists' rows (styles.css "Band logos"),
// floating by default; kept per browser.
const LOGO_STYLE_KEY = 'stem_remover.logo_style';
const LOGO_STYLES = ['float', 'raised', 'metal', 'glass', 'plate'];  // the first is the default

function logoStyleNow() {
    let stored = null;
    try {
        stored = localStorage.getItem(LOGO_STYLE_KEY);
    } catch {
        // Blocked storage: the first look.
    }
    return LOGO_STYLES.includes(stored) ? stored : LOGO_STYLES[0];
}

function renderLogoStyle() {
    const name = logoStyleNow();
    document.body.dataset.logoStyle = name;
    logoStyle.replaceChildren(...LOGO_STYLES.map(look => new Option(t('prefs.logo_style_' + look), look)));
    logoStyle.value = name;
}

function setLogoStyle(name) {
    if (!LOGO_STYLES.includes(name)) return;
    try {
        localStorage.setItem(LOGO_STYLE_KEY, name);
    } catch {
        // Not kept: the look lasts until the page is left.
    }
    renderLogoStyle();
}

function initLogoStyle() {
    logoStyle.addEventListener('change', () => setLogoStyle(logoStyle.value));
    renderLogoStyle();
}

// --- Quitting: the toolbar's power button closes unMIX. The server stops (the launcher's
// console closes with it) and this window closes, or, where the browser won't let a page
// close its window, says it can be closed. A running job asks first.
async function quitApp() {
    if ((jobs.separate || jobs.export) && !window.confirm(t('quit.busy'))) return;
    quitBtn.disabled = true;
    // A one-off title the server finds the window by: a script may not close a
    // window it didn't open, so the server closes it (Windows).
    const windowId = Array.from(crypto.getRandomValues(new Uint8Array(8)),
        (byte) => byte.toString(16).padStart(2, '0')).join('');
    document.title = `${BASE_TITLE} · ${windowId}`;
    try {
        await postApi('/api/quit', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ window: windowId }),
        });
    } catch {
        // The server may be gone already: close anyway.
    }
    if (player.playing) pause();
    if (socket) socket.disconnect();
    quitOverlay.hidden = false;
    window.close();
}

// --- Consents: what is off until the user accepts its own notice (optin.py): YouTube
// (LEGAL.md 7) and the models with terms of their own (LEGAL.md 9): BS-RoFormer SW, Beat
// This! and MMS, whose weights are never downloaded before. The dialog shows the
// feature's notice (i18n "optin.<name>_notice") and the legal notice's section on it,
// the same words. The server keeps each choice and refuses what needs one while it is
// off, so hiding the page's parts is only its half. Turning one on goes through its
// notice every time; turning it off doesn't ask.

const OPTIN_LEGAL = { youtube: 'youtube', roformer: 'models', beat_model: 'models', lyrics_words: 'models' };
let optinAsking = null;  // { name, resolve } while the dialog asks
let optinWordsShown = false;  // the lyrics as last drawn: with the aligner's times or not

function optinOn(name) {
    return Boolean(system && system.optin && system.optin[name] === true);
}

// Whether this computer may use `name` (GET /api/system "models"); yes until known.
function modelAvailable(name) {
    return !(system && Array.isArray(system.models)) || system.models.includes(name);
}

function youtubeOn() {
    return optinOn('youtube');
}

function renderOptins() {
    const youtube = youtubeOn();
    youtubeInputs.hidden = !youtube;
    youtubeOff.hidden = youtube;
    ytdlpBox.hidden = !youtube;
    youtubeSwitch.checked = youtube;
    roformerSwitch.checked = optinOn('roformer');
    beatModel.checked = optinOn('beat_model');
    lyricsWords.checked = optinOn('lyrics_words');
    // A Mac has Demucs only (models.available): nothing to pick, nothing to turn on.
    const roformer = modelAvailable('bs_roformer_sw');
    for (const part of [modelChoice, roformerChoice, roformerDesc]) part.hidden = !roformer;
    // RoFormer turned off (or never on, or not here): Demucs, which needs no consent.
    if (system !== null && model === 'bs_roformer_sw' && !(roformer && optinOn('roformer'))) setModel('htdemucs_6s');
    const words = optinOn('lyrics_words');
    if (words !== optinWordsShown) {
        optinWordsShown = words;
        lyricWordsChanged();
    }
}

function paragraphs(text) {
    return text.split('\n\n').map((line) => {
        const paragraph = document.createElement('p');
        paragraph.className = 'prefs__line';
        paragraph.textContent = line;
        return paragraph;
    });
}

function renderOptinNotice() {
    if (!optinAsking) return;
    const { name } = optinAsking;
    const section = OPTIN_LEGAL[name];
    optinTitle.textContent = t(`optin.${name}_title`);
    const legalTitle = document.createElement('h3');
    legalTitle.className = 'legal__title';
    legalTitle.textContent = t(`legal.${section}_title`);
    optinText.replaceChildren(...paragraphs(t(`optin.${name}_notice`)), legalTitle,
        ...paragraphs(t(`legal.${section}_body`)));
}

// Resolves true once `name` is on (at once if it was), false if the user said no.
function askOptin(name) {
    if (optinOn(name)) return Promise.resolve(true);
    if (optinAsking) optinAsking.resolve(false);
    return new Promise((resolve) => {
        optinAsking = { name, resolve };
        renderOptinNotice();
        optinStatus.hidden = true;
        optinAccept.disabled = false;
        if (!optinDialog.open) optinDialog.showModal();
        optinText.scrollTop = 0;
        optinText.focus();
    });
}

// POST /api/optin; the page follows what the server answers, not what was asked.
async function setOptin(name, on) {
    const response = await postApi('/api/optin', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, on: Boolean(on) }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.optin || typeof data.optin[name] !== 'boolean') {
        throw new ServerError(data, 'optin.failed');
    }
    const kept = {};
    for (const key of Object.keys(OPTIN_LEGAL)) kept[key] = data.optin[key] === true;
    system = { ...(system || {}), optin: kept };
    renderOptins();
}

// A preference's checkbox: ticking it asks (it stays unticked until accepted),
// unticking it turns the thing off.
function bindOptin(checkbox, name) {
    checkbox.addEventListener('change', async () => {
        const label = checkbox.closest('label');
        if (checkbox.checked) {
            checkbox.checked = false;
            askOptin(name);
            return;
        }
        try {
            await setOptin(name, false);
            if (label) label.removeAttribute('title');
        } catch (error) {
            renderOptins();  // as the server kept it
            if (label) label.title = errorText(error);
        }
    });
}

function closeOptin(accepted) {
    const asking = optinAsking;
    optinAsking = null;
    if (optinDialog.open) optinDialog.close();
    if (asking) asking.resolve(accepted);
}

function initOptins() {
    bindOptin(youtubeSwitch, 'youtube');
    bindOptin(roformerSwitch, 'roformer');
    bindOptin(beatModel, 'beat_model');
    bindOptin(lyricsWords, 'lyrics_words');
    youtubeOffBtn.addEventListener('click', () => askOptin('youtube'));
    optinAccept.addEventListener('click', async () => {
        if (!optinAsking) return;
        optinAccept.disabled = true;
        try {
            await setOptin(optinAsking.name, true);
            closeOptin(true);
        } catch (error) {
            optinStatus.textContent = errorText(error);
            optinStatus.hidden = false;
        } finally {
            optinAccept.disabled = false;
        }
    });
    for (const button of [optinCancel, optinDialogClose]) button.addEventListener('click', () => closeOptin(false));
    // Esc. The event comes as a task, maybe after the dialog was opened again for the
    // next notice: then it is not about that one.
    optinDialog.addEventListener('close', () => {
        if (!optinDialog.open) closeOptin(false);
    });
    renderOptins();
}

// --- Demo song: "Mind on The Run" by The Evenfall, separated, with its tab (demo.py). Not
// in the program: a file of its GitHub release, downloaded only when the user asks. An
// empty library offers it once, after the legal notice; the preferences' Programa page
// offers it always. The server keeps whether the user was asked, and checks the file.

const DEMO_POLL_MS = 1000;
let demo = null;  // GET /api/demo's answer, checked; null until known
let demoFollowing = false;

function readDemo(data) {
    if (!data || typeof data !== 'object' || typeof data.available !== 'boolean') return null;
    return {
        available: data.available,
        asked: data.asked === true,
        installed: data.installed === true,
        busy: data.busy === true,
        pct: Number.isInteger(data.pct) ? Math.min(100, Math.max(0, data.pct)) : 0,
        error: typeof data.error === 'string' ? data.error : null,
        size: Number.isFinite(data.size) && data.size > 0 ? data.size : 0,
        source: typeof data.source === 'string' ? data.source : '',
    };
}

function demoStatusText() {
    if (!demo) return '';
    if (demo.busy) return t('demo.downloading', { pct: demo.pct });
    if (demo.installed) return t('demo.installed');
    if (demo.error) return serverText({ code: demo.error }, 'demo.failed');
    return '';
}

function renderDemo() {
    const shown = demo !== null && (demo.available || demo.installed);
    demoBox.hidden = !shown;
    if (!demo) return;
    const offer = t('demo.offer', { size: formatMb(demo.size), source: demo.source });
    demoOffer.textContent = offer;
    demoDesc.textContent = offer;
    const text = demoStatusText();
    for (const status of [demoStatus, demoDialogStatus]) {
        status.textContent = text;
        status.hidden = !text;
        status.classList.toggle('is-error', Boolean(demo.error) && !demo.busy);
    }
    demoGet.disabled = demo.busy || demo.installed || !demo.available;
    demoAccept.disabled = demo.busy || demo.installed;
    demoDecline.textContent = t(demo.busy || demo.installed ? 'prefs.close' : 'demo.decline');
}

function formatMb(bytes) {
    return Math.round(bytes / (1024 * 1024)).toLocaleString(lang) + ' MB';
}

async function fetchDemo() {
    try {
        const response = await fetch('/api/demo');
        demo = response.ok ? readDemo(await response.json()) : null;
    } catch {
        demo = null;
    }
    renderDemo();
}

// POST /api/demo; null if the server didn't answer as expected.
async function postDemo(action) {
    const response = await postApi('/api/demo', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new ServerError(data, 'demo.failed');
    return readDemo(data);
}

// Follows the download until it ends; the library lists the song once it is in.
async function followDemo() {
    if (demoFollowing) return;
    demoFollowing = true;
    try {
        while (demo && demo.busy) {
            await new Promise((resolve) => setTimeout(resolve, DEMO_POLL_MS));
            await fetchDemo();
        }
        if (demo && demo.installed) await loadLibrary();
    } finally {
        demoFollowing = false;
    }
}

async function startDemo() {
    try {
        demo = await postDemo('install') || demo;
    } catch (error) {
        demo = demo && { ...demo, busy: false, error: null };
        renderDemo();
        for (const status of [demoStatus, demoDialogStatus]) {
            status.textContent = errorText(error);
            status.hidden = false;
            status.classList.add('is-error');
        }
        return;
    }
    renderDemo();
    followDemo();
}

// Once the legal notice is accepted: an empty library that was never asked is offered
// the demo. Resolves when the dialog closes (at once when not asked).
async function offerDemo() {
    await fetchDemo();
    if (!demo || !demo.available || demo.asked || demo.installed || demo.busy || songs.length > 0) return;
    renderDemo();
    await new Promise((resolve) => {
        demoDialog.addEventListener('close', resolve, { once: true });
        demoDialog.showModal();
    });
}

function initDemo() {
    demoGet.addEventListener('click', startDemo);
    demoAccept.addEventListener('click', startDemo);
    demoDecline.addEventListener('click', () => demoDialog.close());
    demoDialogClose.addEventListener('click', () => demoDialog.close());
    // Closed without taking it (No, Esc, the ×): not offered by itself again.
    demoDialog.addEventListener('close', () => {
        if (demo && !demo.busy && !demo.installed) postDemo('decline').catch(() => {});
    });
    if (demo === null) fetchDemo();
}

// --- yt-dlp: what downloads from YouTube, and falls behind it often. The preferences
// fetch its latest version (POST /api/yt-dlp/update: into the work dir, used from the
// next start), and a separation whose YouTube download failed in a way a newer one may
// fix offers it. Not offered again while one is fetched, once one waits for the
// restart, or once the latest is known to be the one running.

const YTDLP_OFFER_CODES = new Set(['download_failed', 'youtube_blocked']);
let ytdlpState = 'idle';  // 'busy' fetching, 'restart' a newer one waits, 'latest'

function initYtDlp() {
    for (const button of [ytdlpUpdate, ytdlpDialogUpdate]) button.addEventListener('click', updateYtDlp);
    for (const button of [ytdlpRestart, ytdlpDialogRestart]) {
        button.addEventListener('click', () => {
            if (ytdlpDialog.open) ytdlpDialog.close();
            quitApp();
        });
    }
    for (const button of [ytdlpDialogClose, ytdlpDialogCancel]) button.addEventListener('click', () => ytdlpDialog.close());
}

// --- Donate: unMIX is free; the brand's small "donar" opens a dialog that offers the
// author's album on Bandcamp as a thank-you (the preferences' Programa page offers it too).
// The link opens in the browser (target _blank, noopener, no referrer): nothing is sent
// from here.

function initDonate() {
    donateBtn.addEventListener('click', () => {
        if (!donateDialog.open) donateDialog.showModal();
    });
    for (const button of [donateClose, donateCancel, donateLink]) {
        button.addEventListener('click', () => donateDialog.close());
    }
}

// --- Legal notice: LEGAL.md's text (i18n.js "legal.*", kept equal by tests/test_legal.py),
// accepted once per version before the page is used: until then the dialog can't be
// dismissed (Esc and its close are refused); declining closes UnMIX. The preferences'
// Programa page opens it again to read. A new LEGAL_VERSION asks again.

const LEGAL_VERSION = '2026-12-05';  // LEGAL.md's "Version"
const LEGAL_KEY = 'stem_remover.legal_accepted';
const LEGAL_SECTIONS = ['intro', 'who', 'licence', 'warranty', 'liability', 'use', 'copyright', 'youtube',
    'services', 'models', 'tabs', 'health', 'privacy', 'security', 'donate', 'marks', 'notices', 'changes', 'general'];
let legalWaiting = null;  // while the first use waits: what accepting resolves
let legalDeclining = false;

function legalAccepted() {
    try {
        return localStorage.getItem(LEGAL_KEY) === LEGAL_VERSION;
    } catch {
        return false;
    }
}

function renderLegal() {
    legalText.replaceChildren(...LEGAL_SECTIONS.map((id) => {
        const section = document.createElement('section');
        section.className = 'prefs__section';
        const title = document.createElement('h3');
        title.className = 'legal__title';
        title.textContent = t(`legal.${id}_title`);
        section.append(title);
        for (const text of t(`legal.${id}_body`).split('\n\n')) {
            const paragraph = document.createElement('p');
            paragraph.className = 'prefs__line';
            paragraph.textContent = text;
            section.append(paragraph);
        }
        return section;
    }));
    legalVersion.textContent = t('legal.version', { date: LEGAL_VERSION });
}

function openLegal(asking) {
    renderLegal();
    legalFirst.hidden = !asking;
    legalAccept.hidden = !asking;
    legalDecline.hidden = !asking;
    legalClose.hidden = asking;
    if (!legalDialog.open) legalDialog.showModal();
    legalText.scrollTop = 0;
    legalText.focus();
}

// Resolves once the notice in force is accepted (at once if it already was).
function askLegal() {
    if (legalAccepted()) return Promise.resolve();
    return new Promise((resolve) => {
        legalWaiting = resolve;
        openLegal(true);
    });
}

function initLegal() {
    legalOpen.addEventListener('click', () => openLegal(false));
    legalClose.addEventListener('click', () => legalDialog.close());
    legalDialog.addEventListener('cancel', (event) => {
        if (legalWaiting) event.preventDefault();
    });
    // Chrome lets a second Esc close a dialog that refused the first: shown again.
    legalDialog.addEventListener('close', () => {
        if (legalWaiting && !legalDeclining) legalDialog.showModal();
    });
    legalAccept.addEventListener('click', () => {
        try {
            localStorage.setItem(LEGAL_KEY, LEGAL_VERSION);
        } catch {
            // Storage refused: accepted for this page only, asked again next time.
        }
        const resolve = legalWaiting;
        legalWaiting = null;
        legalDialog.close();
        if (resolve) resolve();
    });
    legalDecline.addEventListener('click', async () => {
        legalDeclining = true;
        legalDialog.close();
        legalDeclining = false;
        await quitApp();
        if (quitOverlay.hidden && legalWaiting) openLegal(true);  // the quit was called off
    });
}

// A separation ended: if a song's YouTube download failed, offer a newer yt-dlp.
function offerYtDlpUpdate(job) {
    if (job.kind !== 'separate' || ytdlpState !== 'idle' || ytdlpDialog.open) return;
    if (!job.submitted.some(song => song.error && YTDLP_OFFER_CODES.has(song.error.code))) return;
    ytdlpOffer.textContent = t('ytdlp.offer', {
        version: system && typeof system.yt_dlp === 'string' ? system.yt_dlp : '?',
    });
    renderYtDlp('', '');
    ytdlpDialog.showModal();
}

async function updateYtDlp() {
    if (ytdlpState === 'busy') return;
    ytdlpState = 'busy';
    renderYtDlp(t('ytdlp.updating'), '');
    try {
        const response = await postApi('/api/yt-dlp/update');
        const data = await response.json().catch(() => ({}));
        if (!response.ok || typeof data.version !== 'string') throw new ServerError(data, 'ytdlp.failed');
        ytdlpState = data.restart === true ? 'restart' : 'latest';
        const version = data.version.slice(0, 40);
        renderYtDlp(t(ytdlpState === 'restart' ? 'ytdlp.fetched' : 'ytdlp.latest', { version }), 'ok');
    } catch (error) {
        ytdlpState = 'idle';
        renderYtDlp(error instanceof ServerError ? errorText(error) : t('ytdlp.failed'), 'error');
    }
}

// Both places say the same: the preferences' line and the dialog's.
function renderYtDlp(text, kind) {
    for (const line of [ytdlpStatus, ytdlpDialogStatus]) {
        line.textContent = text;
        line.hidden = !text;
        line.classList.toggle('is-error', kind === 'error');
        line.classList.toggle('prefs__dim', kind !== 'error');
    }
    const busy = ytdlpState === 'busy';
    const restart = ytdlpState === 'restart';
    for (const button of [ytdlpUpdate, ytdlpDialogUpdate]) button.disabled = busy;
    ytdlpDialogUpdate.hidden = restart || ytdlpState === 'latest';
    for (const button of [ytdlpRestart, ytdlpDialogRestart]) button.hidden = !restart;
    ytdlpDialogCancel.textContent = t(restart || ytdlpState === 'latest' ? 'prefs.close' : 'ytdlp.not_now');
}
