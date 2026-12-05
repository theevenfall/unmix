'use strict';
// Part of the page's script (see app.js): keyboard shortcuts, the tab title and what a reload keeps.

// --- Keyboard shortcuts and the tab title ------------------------------------------
//
// For playing along with both hands busy: the player's keys work anywhere on
// the page except while typing, and never with Ctrl, Alt or Cmd held. Each
// presses the button it stands for, so it is off whenever that button is.
// While a job runs the tab title shows its progress; a job that ends in a
// tab out of sight marks it until it is looked at again.

const SHORTCUTS = {
    ' ': () => playBtn,
    'Home': () => rtzBtn,
    'l': () => loopBtn,
    'n': () => nextBtn,
    'k': () => metroBtn,
    'c': () => countBtn,
    '[': () => tempoDown,
    ']': () => tempoUp,
    '-': () => pitchDown,
    '+': () => pitchUp,
    '=': () => pitchUp,  // + without Shift
};
// Part before and after (the song's sections), like < and > without Shift.
const PART_KEYS = { ',': -1, '.': 1 };
// Bars: ← → one back or on, ↑ ↓ four (up goes back, down goes on), by the tab's
// bars when one is lined up, else by the analysis' (waveform.js barTimes);
// with no bars at all, ← → still jump 10 s (the −10 / +10 buttons).
const BAR_KEYS = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -4, ArrowDown: 4 };
const BAR_BACK_SLACK = 0.3;  // s into a bar: ← still goes to the one before

// The preview position `bars` bars from `now` (the start of the bar
// playing counts as here), or null without bars.
function barStep(bars, now, times) {
    if (!times || times.length < 2) return null;
    let at = lowerBound(times, now + 1e-3) - 1;  // the bar playing
    if (at < 0) at = 0;
    if (bars < 0 && now - times[at] > BAR_BACK_SLACK) at += 1;  // mid-bar: back to its own start first
    const target = Math.max(0, Math.min(times.length - 1, at + bars));
    return times[target];
}

function stepBars(bars) {
    if (!player.buffers) return false;
    const to = barStep(bars, currentPosition(), barTimes());
    if (to === null) {
        const button = Math.abs(bars) === 1 ? (bars < 0 ? backBtn : fwdBtn) : null;
        if (button && !button.disabled) button.click();
        return Boolean(button);
    }
    seek(Math.min(to, Math.max(0, player.duration - 0.05)));
    return true;
}
// --- The shortcuts, listed in the preferences ---------------------------------------------
// Grouped, each a row: its keys as keycaps (a key named in i18n when it has a name, `key.*`),
// alternatives apart, a combination joined by +; then what it does. Keep it in step with the
// handlers above (onShortcut), the library's (songs.js onSongKey) and the playlist's rows.
const SHORTCUT_GROUPS = [
    ['shortcuts.group_play', [
        [[['key.space']], 'shortcuts.play_pause'],
        [[['key.home']], 'shortcuts.start'],
        [[['N']], 'shortcuts.next'],
        [[['L']], 'shortcuts.loop'],
    ]],
    ['shortcuts.group_move', [
        [[['←'], ['→']], 'shortcuts.bar'],
        [[['↑'], ['↓']], 'shortcuts.four_bars'],
        [[[','], ['.']], 'shortcuts.part'],
    ]],
    ['shortcuts.group_practice', [
        [[['K']], 'shortcuts.click'],
        [[['C']], 'shortcuts.count_in'],
        [[['['], [']']], 'shortcuts.tempo'],
        [[['−'], ['+']], 'shortcuts.key'],
    ]],
    ['shortcuts.group_console', [
        [[['1…0']], 'shortcuts.strip'],
        [[['key.shift', '1…0']], 'shortcuts.strip_add'],
        [[['S']], 'shortcuts.solo'],
        [[['M']], 'shortcuts.mute'],
        [[['Esc']], 'shortcuts.release'],
    ]],
    ['shortcuts.group_wave', [
        [[['key.drag']], 'shortcuts.drag_loop'],
        [[['Alt', 'key.drag']], 'shortcuts.drag_free'],
        [[['Ctrl', 'key.wheel']], 'shortcuts.zoom'],
    ]],
    ['shortcuts.group_list', [
        [[['Enter']], 'shortcuts.list_play'],
        [[['Alt', '↑'], ['Alt', '↓']], 'shortcuts.list_move'],
        [[['key.delete']], 'shortcuts.list_remove'],
    ]],
    ['shortcuts.group_library', [
        [[['Enter']], 'shortcuts.song_listen'],
        [[['F2']], 'shortcuts.song_rename'],
        [[['key.delete']], 'shortcuts.song_delete'],
        [[['Ctrl', 'A']], 'shortcuts.song_all'],
    ]],
];

function renderShortcuts() {
    const keyName = key => (key.startsWith('key.') ? t(key) : key);
    shortcutsList.replaceChildren(...SHORTCUT_GROUPS.map(([title, rows]) => {
        const group = createElement('section', 'shortcuts__group');
        const list = createElement('dl', 'shortcuts__list');
        for (const [combos, what] of rows) {
            const keys = createElement('dt', 'shortcuts__keys');
            combos.forEach((combo, i) => {
                if (i) keys.append(createElement('span', 'shortcuts__or', '/'));
                combo.forEach((key, j) => {
                    if (j) keys.append(createElement('span', 'shortcuts__plus', '+'));
                    keys.append(createElement('kbd', 'shortcuts__key', keyName(key)));
                });
            });
            list.append(keys, createElement('dd', 'shortcuts__what', t(what)));
        }
        group.append(createElement('h4', 'shortcuts__title', t(title)), list);
        return group;
    }));
}

const BASE_TITLE = document.title || 'UnMIX';
// Inputs Space does nothing useful in; in any other, it types a space.
const UNTYPED_INPUTS = ['button', 'checkbox', 'color', 'file', 'radio', 'range', 'reset', 'submit'];

function isTyping(target) {
    if (!target) return false;
    if (target.isContentEditable || target.closest('textarea')) return true;
    const input = target.closest('input');
    return Boolean(input) && !UNTYPED_INPUTS.includes(input.type);
}

function onShortcut(event) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
    const target = event.target instanceof Element ? event.target : null;
    // Space is always play/pause, even on the last button or box clicked
    // (which would otherwise press itself again); held down, it presses once.
    if (event.key === ' ') {
        if (isTyping(target)) return;
        event.preventDefault();  // no scroll, no click on the focused control
        if (!event.repeat && !playBtn.disabled) playBtn.click();
        return;
    }
    if (target && (target.closest('input, textarea, select') || target.isContentEditable)) return;
    // The number row selects a strip (by position, whatever the layout; with Shift, adds one);
    // S and M solo and mute what is selected; Esc lets the selection go.
    const digit = /^Digit([0-9])$/.exec(event.code);
    if (digit) {
        if (selectStripByNumber((Number(digit[1]) + 9) % 10, event.shiftKey)) event.preventDefault();
        return;
    }
    if (!event.shiftKey && stripSelection.size && (event.code === 'KeyS' || event.code === 'KeyM')) {
        if (event.code === 'KeyS' ? soloSelected() : muteSelected()) event.preventDefault();
        return;
    }
    if (event.key === 'Escape' && clearStripSelection()) {
        event.preventDefault();
        return;
    }
    // Then Esc lets the stretch marked go (not while a dialog or the karaoke takes it).
    if (event.key === 'Escape' && !(target && target.closest('dialog'))
        && !document.querySelector('dialog[open]') && !document.fullscreenElement && !karaoke.open
        && clearStretch()) {
        event.preventDefault();
        return;
    }
    // The waveform and faders take arrows.
    if (event.key.startsWith('Arrow') && target && target.closest('[role="slider"]')) return;
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    if (PART_KEYS[key]) {
        if (player.buffers && stepPart(PART_KEYS[key])) event.preventDefault();
        return;
    }
    if (BAR_KEYS[key]) {
        if (stepBars(BAR_KEYS[key])) event.preventDefault();
        return;
    }
    const button = SHORTCUTS[key] && SHORTCUTS[key]();
    if (!button || button.disabled) return;
    event.preventDefault();
    button.click();
}

// Buttons and boxes act on Space's keyup: stop that too, or they would still be pressed.
function onShortcutUp(event) {
    if (event.key !== ' ' || event.ctrlKey || event.metaKey || event.altKey) return;
    if (!isTyping(event.target instanceof Element ? event.target : null)) event.preventDefault();
}

// --- Backup of what this browser keeps ---------------------------------------------------
// Playlists, each song's inserts and settings, part names, capos, looks: localStorage, one
// browser's. Every minute they changed they are copied to the server (backup.py) as this
// browser's own session (BACKUP_ID): each browser writes only its own, so two never replace
// each other's copy (one copy for all once lost a real one to an empty browser in two
// minutes). A browser that has none of the page's settings (cleared, or new) is shown the
// sessions kept, each summed up, to bring one back or start its own; one that starts its own
// is asked whether to keep it as a session apart (no: BACKUP_DECLINED, nothing is sent). The
// preferences list the sessions (bring back, rename, delete), download the settings as a
// file and import one. What comes back is written as it was kept: every reader cleans it.
const BACKUP_PREFIXES = ['stem_remover.', 'stem-remover-'];
const BACKUP_ID = 'stem_remover.backup_id';  // this browser's session on the server
const BACKUP_DECLINED = 'stem_remover.backup_declined';  // asked, and not to be kept
const BACKUP_SKIP = new Set(['stem_remover.job', BACKUP_ID, BACKUP_DECLINED]);
const BACKUP_SESSION_ID = /^[0-9a-f]{16}$/;  // backup.SESSION_ID
const BACKUP_EVERY_MS = 60_000;
const BACKUP_MAX_BYTES = 8 << 20;  // the server's limit (backup.MAX_BYTES)
const BACKUP_NAME_MAX = 60;  // backup.NAME_MAX
// Keys only a browser that has used unMIX has: none of them, nothing to lose.
const BACKUP_SIGNS = ['stem_remover.session', 'stem_remover.playlists', 'stem_remover.strip_inserts_songs',
    'stem_remover.comp_songs', 'stem_remover.part_names'];
const backupFresh = (() => {
    try {
        return !BACKUP_SIGNS.some(key => localStorage.getItem(key) !== null);
    } catch {
        return false;
    }
})();
let backupSent = null;
let backupSavedAt = null;
let backupSessions = [];  // what GET /api/backup listed, cleaned (cleanBackupSessions)
let backupTimer = null;

function isBackupKey(key) {
    return typeof key === 'string' && BACKUP_PREFIXES.some(p => key.startsWith(p)) && !BACKUP_SKIP.has(key);
}

function storedSettings() {
    const items = {};
    try {
        for (let i = 0; i < localStorage.length; i++) {
            const key = localStorage.key(i);
            if (isBackupKey(key)) items[key] = localStorage.getItem(key);
        }
    } catch {
        // storage blocked: nothing to copy
    }
    return items;
}

// What a file or the server holds, as items: only the page's keys, string values.
function backupItems(data) {
    const source = data && typeof data === 'object' && data.items && typeof data.items === 'object' ? data.items : data;
    if (!source || typeof source !== 'object' || Array.isArray(source)) return null;
    const items = Object.fromEntries(Object.entries(source).filter(([k, v]) => isBackupKey(k) && typeof v === 'string'));
    return Object.keys(items).length ? items : null;
}

function readBackupMark(key) {
    try {
        return localStorage.getItem(key);
    } catch {
        return null;
    }
}

function writeBackupMark(key, value) {
    try {
        if (value === null) localStorage.removeItem(key);
        else localStorage.setItem(key, value);
    } catch {
        // storage blocked: nothing is sent anyway
    }
}

function backupId() {
    const id = readBackupMark(BACKUP_ID);
    return id && BACKUP_SESSION_ID.test(id) ? id : null;
}

function backupDeclined() {
    return readBackupMark(BACKUP_DECLINED) !== null;
}

function cleanBackupName(name) {
    return typeof name === 'string' ? name.split(/\s+/).filter(Boolean).join(' ').slice(0, BACKUP_NAME_MAX) : '';
}

// The list the server sent, every field checked: [{id, name, saved, legacy, summary}].
function cleanBackupSessions(data) {
    const listed = data && Array.isArray(data.sessions) ? data.sessions : [];
    const count = (n) => (Number.isInteger(n) && n >= 0 ? n : 0);
    return listed.filter(s => s && typeof s.id === 'string' && BACKUP_SESSION_ID.test(s.id)
        && Number.isFinite(s.saved)).map(s => ({
        id: s.id,
        name: cleanBackupName(s.name) || t('backup.unnamed'),
        saved: s.saved,
        legacy: s.legacy === true,
        summary: {
            lists: count(s.summary && s.summary.lists),
            songs: count(s.summary && s.summary.songs),
            inserts: count(s.summary && s.summary.inserts),
        },
    }));
}

// A new session's name: this browser and today, renamed in the preferences if wanted.
function newBackupName() {
    const agent = navigator.userAgent || '';
    const browser = /Edg\//.test(agent) ? 'Edge' : /Firefox\//.test(agent) ? 'Firefox'
        : /Chrome\//.test(agent) ? 'Chrome' : /Safari\//.test(agent) ? 'Safari' : t('backup.browser');
    return `${browser} · ${new Date().toLocaleDateString(lang, { day: 'numeric', month: 'short' })}`;
}

async function backupToServer() {
    if (backupDeclined()) return;
    const items = storedSettings();
    const text = JSON.stringify(items);
    if (text === backupSent || text.length > BACKUP_MAX_BYTES || !Object.keys(items).length) return;
    const id = backupId();
    try {
        const response = await postApi('/api/backup', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items, id, name: id ? '' : newBackupName() }),
        });
        const data = await response.json().catch(() => ({}));
        if (response.status === 404) {
            // Deleted from another browser: this one stops, and says why.
            writeBackupMark(BACKUP_ID, null);
            writeBackupMark(BACKUP_DECLINED, 'gone');
        }
        if (!response.ok || typeof data.id !== 'string' || !BACKUP_SESSION_ID.test(data.id)) {
            showBackupState();
            return;
        }
        writeBackupMark(BACKUP_ID, data.id);
        backupSent = text;
        backupSavedAt = data.saved;
        if (!backupSessions.some(s => s.id === data.id)) await listBackups();
        showBackupState();
    } catch {
        // offline for a moment: the next minute tries again
    }
}

function startBackups() {
    clearInterval(backupTimer);
    backupToServer();
    backupTimer = setInterval(backupToServer, BACKUP_EVERY_MS);
}

async function listBackups() {
    try {
        const response = await fetch('/api/backup');
        backupSessions = response.ok ? cleanBackupSessions(await response.json()) : [];
    } catch {
        backupSessions = [];
    }
    return backupSessions;
}

async function fetchBackup(id) {
    try {
        const response = await fetch(`/api/backup/${encodeURIComponent(id)}`);
        return response.ok ? backupItems(await response.json()) : null;
    } catch {
        return null;
    }
}

function backupDate(seconds) {
    return new Date(seconds * 1000).toLocaleString(lang, { dateStyle: 'medium', timeStyle: 'short' });
}

// "28 nov 2026, 14:10 · 3 lists · 12 songs with settings · 5 with inserts"
function backupSummary(session) {
    const { lists, songs, inserts } = session.summary;
    const parts = [backupDate(session.saved), t('backup.lists', { n: lists }), t('backup.songs', { n: songs })];
    if (inserts) parts.push(t('backup.inserts', { n: inserts }));
    return parts.join(' · ');
}

function showBackupState() {
    const state = $('backupState');
    if (!state) return;
    const own = backupSessions.find(s => s.id === backupId());
    if (readBackupMark(BACKUP_DECLINED) === 'gone') state.textContent = t('backup.gone');
    else if (backupDeclined()) state.textContent = t('backup.declined');
    else if (own) state.textContent = t('backup.saved_as', { name: own.name, when: backupDate(backupSavedAt || own.saved) });
    else state.textContent = t('backup.none');
    renderBackupSessions();
}

// Writes `items` in place of what this browser keeps, then reloads (asked first). `id`:
// the session they came from, which this browser goes on writing; null for a file's.
function restoreSettings(items, question, id = null) {
    if (!items || !window.confirm(question)) return false;
    try {
        for (const key of Object.keys(storedSettings())) localStorage.removeItem(key);
        localStorage.removeItem(BACKUP_DECLINED);  // a copy picked: this browser backs up again
        if (id) localStorage.setItem(BACKUP_ID, id);
        else localStorage.removeItem(BACKUP_ID);  // a file's: kept as a session of its own
        for (const [key, value] of Object.entries(items)) localStorage.setItem(key, value);
    } catch {
        window.alert(t('backup.failed'));
        return false;
    }
    backupSent = null;
    window.location.reload();
    return true;
}

async function bringBackup(session) {
    const items = await fetchBackup(session.id);
    if (!items) {
        window.alert(t('backup.unreadable'));
        return false;
    }
    return restoreSettings(items, t('backup.restore_confirm', { name: session.name, when: backupDate(session.saved) }), session.id);
}

// The sessions as rows: name, what it holds, and its buttons (`actions`: [label key, handler]).
function backupRows(list, actions) {
    list.replaceChildren();
    for (const session of backupSessions) {
        const row = createElement('li', 'backup__row');
        const info = createElement('div', 'backup__info');
        info.append(createElement('span', 'backup__name', session.name),
            createElement('span', 'backup__summary', backupSummary(session)));
        if (session.id === backupId()) info.append(createElement('span', 'backup__own', t('backup.this_browser')));
        const buttons = createElement('div', 'backup__buttons');
        for (const [key, handler] of actions) {
            const button = createElement('button', 'btn btn--small', t(key));
            button.type = 'button';
            button.addEventListener('click', () => handler(session));
            buttons.append(button);
        }
        row.append(info, buttons);
        list.append(row);
    }
}

function renderBackupSessions() {
    const list = $('backupSessions');
    if (!list) return;
    backupRows(list, [
        ['backup.bring', bringBackup],
        ['backup.rename', renameBackup],
        ['backup.delete', deleteBackup],
    ]);
    $('backupSessionsEmpty').hidden = backupSessions.length > 0;
}

async function renameBackup(session) {
    const name = cleanBackupName(window.prompt(t('backup.rename_prompt'), session.name));
    if (!name || name === session.name) return;
    try {
        await postApi(`/api/backup/${encodeURIComponent(session.id)}/rename`, {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name }),
        });
    } catch {
        // the list below says what the server keeps
    }
    await listBackups();
    showBackupState();
}

async function deleteBackup(session) {
    if (!window.confirm(t('backup.delete_confirm', { name: session.name }))) return;
    try {
        await postApi(`/api/backup/${encodeURIComponent(session.id)}/delete`);
    } catch {
        // the list below says what the server keeps
    }
    if (session.id === backupId()) {
        writeBackupMark(BACKUP_ID, null);
        writeBackupMark(BACKUP_DECLINED, '1');  // this browser stops: its copy was deleted
    }
    await listBackups();
    showBackupState();
}

// A browser with none of the page's settings: the sessions kept, to bring one back,
// or a new one of its own. Resolves 'brought' (the page reloads) or 'new'.
function offerBackups() {
    return new Promise((resolve) => {
        const dialog = $('backupDialog');
        let settled = false;
        const done = (choice) => {
            if (settled) return;
            settled = true;
            if (dialog.open) dialog.close();
            resolve(choice);
        };
        backupRows($('backupChoices'), [['backup.bring', async (session) => {
            if (await bringBackup(session)) done('brought');
        }]]);
        $('backupStartNew').onclick = () => done('new');
        dialog.onclose = () => done('new');
        dialog.showModal();
    });
}

// A new session apart, or none at all (BACKUP_DECLINED): asked once.
function keepApart() {
    const apart = window.confirm(t('backup.keep_apart'));
    writeBackupMark(BACKUP_DECLINED, apart ? null : '1');
    return apart;
}

function downloadSettings() {
    const body = JSON.stringify({ app: 'unMIX', kind: 'settings', v: 1, saved: new Date().toISOString(), items: storedSettings() });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([body], { type: 'application/json' }));
    link.download = `unmix-ajustes-${new Date().toISOString().slice(0, 10)}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function importSettings(file) {
    if (!file) return;
    let items = null;
    try {
        if (file.size <= BACKUP_MAX_BYTES) items = backupItems(JSON.parse(await file.text()));
    } catch {
        items = null;
    }
    if (!items) {
        window.alert(t('backup.bad_file'));
        return;
    }
    restoreSettings(items, t('backup.import_confirm', { n: Object.keys(items).length }));
}

async function initBackup() {
    await listBackups();
    showBackupState();
    $('backupDownload').addEventListener('click', downloadSettings);
    $('backupImport').addEventListener('click', () => $('backupFile').click());
    $('backupFile').addEventListener('change', () => {
        importSettings($('backupFile').files[0]);
        $('backupFile').value = '';
    });
    if (backupId() || backupDeclined()) {
        if (backupId()) startBackups();
        return;
    }
    if (backupFresh) {
        // Nothing of unMIX's here: the sessions kept, to bring one back or start anew.
        if (backupSessions.length && (await offerBackups()) === 'brought') return;
        if (!backupSessions.length || keepApart()) startBackups();
        showBackupState();
        return;
    }
    // Settings here but no session yet: the one copy of before is this browser's (the
    // one that wrote it), else a session of its own, asked when others are kept.
    const legacy = backupSessions.find(s => s.legacy);
    if (legacy) writeBackupMark(BACKUP_ID, legacy.id);
    if (legacy || !backupSessions.length || keepApart()) startBackups();
    showBackupState();
}

function showProgressInTitle(percent) {
    document.title = `${Math.round(percent)}% · ${BASE_TITLE}`;
}

function showDoneInTitle(ok) {
    document.title = document.hidden ? `${ok ? '✓' : '✕'} ${BASE_TITLE}` : BASE_TITLE;
}

function onVisible() {
    if (!document.hidden && runningJobs().length === 0) document.title = BASE_TITLE;
}

// --- Session: what a reload must not lose ----------------------------------------
//
// The console, the export settings, each separated song's tick and own
// settings, and pending links are kept in localStorage (this browser); a
// running job's id in sessionStorage (this tab), so a reload follows it
// again: subscribing replays the latest event of each of its stages. Pending
// files can't be kept (the browser won't hand them back): leaving with some
// asks first. Whatever is read back is checked like data from the network.

const SESSION_KEY = 'stem_remover.session';
const JOB_KEY = 'stem_remover.job';
const SESSION_VERSION = 1;
const SESSION_SAVE_DELAY_MS = 300;
let sessionTimer = null;
let sessionRestored = false;  // nothing is saved before the saved one is read

function rememberSession() {
    if (!sessionRestored) return;
    clearTimeout(sessionTimer);
    sessionTimer = setTimeout(saveSession, SESSION_SAVE_DELAY_MS);
}

function saveSession() {
    const kept = songs.filter(s => s.key !== null || (s.kind === 'youtube' && s.url));
    const session = {
        v: SESSION_VERSION,
        console: currentGlobal(),
        mode, model, perSong,  // not the format: MP3 unless picked again
        songs: kept.map(s => ({
            key: s.key, url: s.url, title: s.title,
            checked: s.checked, exported: s.exported, settings: s.settings,
        })),
    };
    try {
        localStorage.setItem(SESSION_KEY, JSON.stringify(session));
    } catch {
        // Storage full or blocked: a reload starts from the library alone.
    }
    renderListStateSoon();  // a song's settings may have left the list as it was saved
}

function readStored(storage, key) {
    try {
        return JSON.parse(storage.getItem(key) || 'null');
    } catch {
        return null;
    }
}

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const stemIds = new Set([...STEMS, ...GUITAR_PARTS].map(s => s.id));

// Console settings from storage, or null if they don't make sense.
function cleanSettings(s) {
    if (!s || typeof s !== 'object' || !Array.isArray(s.muted)) return null;
    if (!Number.isInteger(s.semitones) || !Number.isInteger(s.tempo)) return null;
    const gains = {};
    for (const stem of [...STEMS, ...GUITAR_PARTS]) {
        const db = s.gains && Number(s.gains[stem.id]);
        gains[stem.id] = Number.isFinite(db) ? clamp(db, GAIN_MIN_DB, GAIN_MAX_DB) : 0;
    }
    const pans = {};
    for (const stem of [...STEMS, ...GUITAR_PARTS]) {
        const pan = s.pans && Number(s.pans[stem.id]);
        pans[stem.id] = Number.isFinite(pan) ? clamp(pan, -1, 1) : 0;
    }
    return {
        muted: s.muted.filter(id => stemIds.has(id)),
        solo: stemIds.has(s.solo) ? s.solo : null,
        gains,
        pans,
        semitones: clamp(s.semitones, SEMITONES_MIN, SEMITONES_MAX),
        tempo: clamp(Math.round(s.tempo / TEMPO_STEP) * TEMPO_STEP, TEMPO_MIN, TEMPO_MAX),
    };
}

// Put back the saved session over the library just loaded.
function restoreSession() {
    const saved = readStored(localStorage, SESSION_KEY);
    sessionRestored = true;
    if (!saved || saved.v !== SESSION_VERSION) return;
    const global = cleanSettings(saved.console);
    if (global) loadSettings(global);
    if (saved.mode === 'mix' || saved.mode === 'stems') mode = saved.mode;
    // RoFormer only while it is on (not known yet: renderOptins checks once it is).
    if (saved.model === 'htdemucs_6s'
        || (saved.model === 'bs_roformer_sw' && (system === null || (optinOn('roformer') && modelAvailable('bs_roformer_sw'))))) model = saved.model;
    for (const entry of Array.isArray(saved.songs) ? saved.songs : []) {
        if (!entry || typeof entry !== 'object') continue;
        if (typeof entry.key === 'string') {
            const song = songs.find(s => s.key === entry.key);
            if (!song) continue;  // evicted from the cache meanwhile
            song.checked = entry.checked === true;
            song.exported = entry.exported === true;
            song.settings = cleanSettings(entry.settings);
        } else if (typeof entry.url === 'string' && pendingSongs().length < MAX_SONGS) {
            const url = canonicalYouTubeUrl(entry.url);
            if (url === null || listedUrl(url)) continue;
            const title = typeof entry.title === 'string' && entry.title ? entry.title : url;
            const song = newSong('youtube', title, { url, title });
            songs.push(song);
            checkCached(song);  // separated elsewhere meanwhile?
        }
    }
    renderSongs();
    renderMixer();
    updateButtons();
}

// The running job's songs, by what survives a reload: a cache key or a link.
function songRef(song) {
    if (song.key !== null) return { key: song.key };
    if (song.url) return { url: song.url };
    return { title: song.title };
}

function refSong(ref) {
    const found = ref && typeof ref === 'object'
        ? songs.find(s => (typeof ref.key === 'string' && s.key === ref.key)
            || (typeof ref.url === 'string' && s.key === null && s.url === ref.url))
        : null;
    // A pending file is gone after a reload: a stand-in keeps the order.
    return found || newSong('file', ref && typeof ref.title === 'string' ? ref.title : '', {});
}

// The running jobs, as a list: [{ id, kind, songs }].
function rememberJobs() {
    const running = runningJobs().map(job => ({ id: job.id, kind: job.kind, songs: job.submitted.map(songRef) }));
    try {
        if (running.length) sessionStorage.setItem(JOB_KEY, JSON.stringify(running));
        else sessionStorage.removeItem(JOB_KEY);
    } catch {
        // Not remembered: a reload loses track of the jobs, as before.
    }
}

// After a reload: follow the jobs this tab started, if the server has them.
async function resumeJob() {
    const stored = readStored(sessionStorage, JOB_KEY);
    // One job, as pages kept it before exports could run beside a separation.
    const saved = Array.isArray(stored) ? stored : stored ? [stored] : [];
    for (const entry of saved) {
        if (!entry || typeof entry.id !== 'string' || !['separate', 'export'].includes(entry.kind)) continue;
        let data;
        try {
            const response = await fetch(`/api/jobs/${encodeURIComponent(entry.id)}`);
            data = await response.json().catch(() => ({}));
            if (!response.ok) continue;  // the server no longer has it
        } catch {
            return;  // the server is unreachable: try again on the next load
        }
        if (jobs[entry.kind] !== null) continue;  // a new one started meanwhile
        const sent = (Array.isArray(entry.songs) ? entry.songs : []).map(refSong);
        const job = newJob(entry.id, entry.kind, sent, Number(data.elapsed) || 0);
        job.status = { text: () => t('status.resumed') };
        showJob(job);
        setBusy();
        logEvent(t('status.resumed'));
        if (socket && socket.connected) socket.emit('subscribe', { job_id: job.id });
    }
    rememberJobs();
}

// Pending files can't come back after leaving: ask first.
function warnBeforeLeaving(event) {
    const sent = jobs.separate ? jobs.separate.submitted : [];
    if (!pendingSongs().some(s => s.kind === 'file' && s.file && !sent.includes(s))) return;
    event.preventDefault();
    event.returnValue = '';
}
