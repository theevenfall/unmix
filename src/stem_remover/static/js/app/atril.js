// --- Atril: the tablet over the local network (docs/atril.md) --------------------------
// The preferences' ATRIL section: turn the local-network listener on or off, the
// CA's QR code (installed once on the tablet), a pairing QR code and the paired
// devices. Everything here is the computer's side; /api/atril answers loopback only.

const ATRIL_POLL_MS = 3000;  // while a pairing code waits: has a tablet used it?
const ATRIL_MOVED_MS = 60000;  // how often the page asks whether the address moved

let atrilStatus = null;
let atrilPairTimer = null;
let atrilPairUntil = 0;
let atrilQrCount = 0;  // a new src per QR code: the image is never the cached one

async function loadAtril() {
    try {
        const response = await fetch('/api/atril');
        if (!response.ok) throw new ServerError(await response.json());
        atrilStatus = await response.json();
    } catch (error) {
        atrilStatus = null;
        $('atrilState').textContent = errorText(error);
        return;
    }
    renderAtril();
}

function renderAtril() {
    const status = atrilStatus;
    if (!status) return;
    $('atrilEnabled').checked = status.enabled;
    const state = $('atrilState');
    state.classList.toggle('is-error', Boolean(status.problem));
    if (status.problem) state.textContent = serverText({ code: status.problem });
    else if (status.running) state.textContent = t('atril.running', { url: status.url + '/atril' });
    else state.textContent = t('atril.off');
    renderAtrilNetwork(status);
    const moved = $('atrilMoved');
    moved.hidden = !status.moved_from;
    if (status.moved_from) moved.textContent = t('atril.moved', { from: status.moved_from, to: status.ip });
    renderAtrilHelp();
    $('atrilSetup').hidden = !status.running;
    if (!status.running) {
        stopAtrilPairing();
        return;
    }
    const caQr = $('atrilCaQr');
    if (caQr.dataset.url !== status.url) {
        caQr.dataset.url = status.url;
        caQr.src = '/api/atril/ca.svg?n=' + (++atrilQrCount);
    }
    $('atrilFingerprint').textContent = t('atril.fingerprint', {
        start: (status.ca_fingerprint || '').slice(0, 23),
    });
    renderAtrilDevices(status.devices || []);
}

// "192.168.68.0/24" as people read it: 192.168.68.x
function atrilNetworkName(network) {
    return String(network).replace(/\.0\/24$/, '.x');
}

// Automatic, this computer's networks now, and the one picked even when it has no
// address there now (so the menu never shows a choice that was not made).
function renderAtrilNetwork(status) {
    const select = $('atrilNetwork');
    const options = [createElement('option', null, t('atril.network_auto'))];
    options[0].value = '';
    const seen = new Set();
    for (const { network, ip } of status.networks || []) {
        if (seen.has(network)) continue;
        seen.add(network);
        const option = createElement('option', null,
            t('atril.network_option', { network: atrilNetworkName(network), ip }));
        option.value = network;
        options.push(option);
    }
    if (status.network && !seen.has(status.network)) {
        const option = createElement('option', null,
            t('atril.network_absent', { network: atrilNetworkName(status.network) }));
        option.value = status.network;
        options.push(option);
    }
    select.replaceChildren(...options);
    select.value = status.network || '';
}

async function setAtrilNetwork(network) {
    const select = $('atrilNetwork');
    select.disabled = true;
    try {
        const response = await postApi('/api/atril/network', jsonBody({ network: network || null }));
        const data = await response.json();
        await loadAtril();
        if (!response.ok) {
            $('atrilState').classList.add('is-error');
            $('atrilState').textContent = serverText(data);
        }
    } catch (error) {
        $('atrilState').textContent = errorText(error);
    } finally {
        select.disabled = false;
    }
}

// The help's lines that name this computer's address now.
function renderAtrilHelp() {
    const status = atrilStatus;
    const running = Boolean(status && status.running && status.ip);
    $('atrilHelpNow').textContent = running
        ? t('atril.help_now', { url: status.url + '/atril', ip: status.ip })
        : t('atril.help_now_off');
    $('atrilHelpReserve').textContent = running
        ? t('atril.help_reserve_3', { ip: status.ip })
        : t('atril.help_reserve_3_off');
}

function openAtrilHelp() {
    renderAtrilHelp();
    $('atrilHelpDialog').showModal();
}

// Outside the preferences too: the tablets paired on an address this computer no
// longer has, so their shortcuts lead nowhere. Said once per move and page load.
let atrilMovedSaid = '';

async function checkAtrilMoved() {
    let status;
    try {
        const response = await fetch('/api/atril');
        if (!response.ok) return;
        status = await response.json();
    } catch {
        return;
    }
    const move = status.moved_from && status.running ? `${status.moved_from}>${status.ip}` : '';
    if (!move || move === atrilMovedSaid) return;
    atrilMovedSaid = move;
    const from = status.moved_from;
    const to = status.ip;
    setStatus(() => t('atril.moved_notice', { from, to }), 'error');
}

function renderAtrilDevices(devices) {
    const list = $('atrilDevices');
    list.replaceChildren();
    for (const device of devices) {
        const row = createElement('li', 'backup__row');
        const info = createElement('div', 'backup__info');
        info.append(
            createElement('span', 'backup__name', device.name),
            createElement('span', 'backup__summary', t('atril.last_seen', {
                date: new Date(device.last_seen * 1000).toLocaleString(lang),
            })),
        );
        // Paired on an address this computer no longer serves: that tablet must scan again.
        if (device.address && atrilStatus?.ip && device.address !== atrilStatus.ip) {
            info.append(createElement('span', 'backup__summary prefs__line is-warn',
                t('atril.other_address', { address: device.address })));
        }
        const forget = createElement('button', 'btn btn--small', t('atril.forget'));
        forget.type = 'button';
        forget.addEventListener('click', () => forgetAtrilDevice(device));
        const buttons = createElement('div', 'backup__buttons');
        buttons.append(forget);
        row.append(info, buttons);
        list.append(row);
    }
    $('atrilDevicesEmpty').hidden = devices.length > 0;
}

async function setAtrilEnabled(on) {
    const checkbox = $('atrilEnabled');
    checkbox.disabled = true;
    try {
        const response = await postApi('/api/atril', jsonBody({ enabled: on }));
        const data = await response.json();
        if (!response.ok) {
            await loadAtril();
            $('atrilState').classList.add('is-error');
            $('atrilState').textContent = serverText(data);
            return;
        }
        atrilStatus = data;
        renderAtril();
    } catch (error) {
        $('atrilState').textContent = errorText(error);
    } finally {
        checkbox.disabled = false;
    }
}

async function startAtrilPairing() {
    try {
        const response = await postApi('/api/atril/pairing');
        const data = await response.json();
        if (!response.ok) throw new ServerError(data);
        atrilPairUntil = Date.now() + data.expires_in * 1000;
    } catch (error) {
        $('atrilPairState').textContent = errorText(error);
        return;
    }
    const qr = $('atrilPairQr');
    qr.src = '/api/atril/pairing.svg?n=' + (++atrilQrCount);
    qr.hidden = false;
    const known = new Set((atrilStatus?.devices || []).map((device) => device.id));
    clearInterval(atrilPairTimer);
    atrilPairTimer = setInterval(() => watchAtrilPairing(known), ATRIL_POLL_MS);
    showAtrilPairState();
}

function showAtrilPairState() {
    const left = Math.max(0, Math.ceil((atrilPairUntil - Date.now()) / 60000));
    $('atrilPairState').textContent = t('atril.pair_waiting', { minutes: left });
}

async function watchAtrilPairing(known) {
    if (!settingsDialog.open || Date.now() > atrilPairUntil) {
        stopAtrilPairing();
        if (Date.now() > atrilPairUntil) $('atrilPairState').textContent = t('atril.pair_expired');
        return;
    }
    await loadAtril();
    if (!atrilStatus) return;
    if ((atrilStatus.devices || []).some((device) => !known.has(device.id))) {
        stopAtrilPairing();
        $('atrilPairState').textContent = t('atril.paired');
        return;
    }
    showAtrilPairState();
}

function stopAtrilPairing() {
    clearInterval(atrilPairTimer);
    atrilPairTimer = null;
    $('atrilPairQr').hidden = true;
    $('atrilPairState').textContent = '';
}

async function forgetAtrilDevice(device) {
    if (!window.confirm(t('atril.forget_confirm', { name: device.name }))) return;
    try {
        await postApi(`/api/atril/devices/${encodeURIComponent(device.id)}/forget`);
    } catch {
        // the list below says what the server keeps
    }
    await loadAtril();
}

function initAtril() {
    $('atrilEnabled').addEventListener('change', (event) => setAtrilEnabled(event.target.checked));
    $('atrilPair').addEventListener('click', startAtrilPairing);
    $('atrilNetwork').addEventListener('change', (event) => setAtrilNetwork(event.target.value));
    $('atrilHelp').addEventListener('click', openAtrilHelp);
    for (const id of ['atrilHelpClose', 'atrilHelpOk']) {
        $(id).addEventListener('click', () => $('atrilHelpDialog').close());
    }
    settingsBtn.addEventListener('click', loadAtril);
    settingsDialog.addEventListener('close', stopAtrilPairing);
    checkAtrilMoved();
    setInterval(checkAtrilMoved, ATRIL_MOVED_MS);
    initAtrilHost();
}

// --- The engine: tablets drive this page (atril/relay.py) -------------------------------
// The page connected last to the /atril namespace is the active one: it runs the
// tablets' commands through the same functions as its own buttons (so changes are saved
// in the song as if made here) and sends its state while a tablet listens. "Your
// instrument" is a practice mode: never kept, never exported.

const ATRIL_STATE_MS = 250;    // how often the state is looked at (sent when it changed)
const ATRIL_LIBRARY_MS = 2000; // the library and saved lists, more seldom
const ATRIL_ORIGIN_SLACK_MS = 3;  // the start heard moves less than this: not news

const atrilHost = { socket: null, clock: null, active: false, tablets: 0, timer: null,
    sent: '', origin: null, library: '', lists: [], libraryAt: 0, packSources: null };

// name -> handler(args). The same names as atril/relay.py COMMANDS (checked both sides).
const ATRIL_HANDLERS = {
    toggle: () => togglePlay(),
    play: () => { if (!player.playing) play(metronome.countIn); },
    pause: () => { if (player.playing) pause(); },
    seek: ({ seconds }) => seek(seconds),
    skip: ({ seconds }) => seek(currentPosition() + seconds),
    previous: () => previousSong(),
    next: () => nextSong(),
    listen: ({ key }) => {
        const song = songs.find(s => s.key === key);
        if (song) listenTo(song);
    },
    playlist_play: ({ index }) => playFromPlaylist(index),
    playlist_add: ({ keys, index }) => addToPlaylist(keys, index ?? playlist.keys.length),
    playlist_remove: ({ index }) => { if (index < playlist.keys.length) removeFromPlaylist(index); },
    playlist_move: ({ source, target }) => {
        const key = playlist.keys[source];
        if (key === undefined || target >= playlist.keys.length) return;
        addToPlaylist([key], target > source ? target + 1 : target);
    },
    playlist_clear: () => clearPlaylist(),
    // A list with changes not saved is never replaced from the tablet (here it asks
    // first): the state says it is unsaved, and the tablet says so.
    playlist_load: ({ name }) => { if (!listDirty()) loadSavedList(name); },
    gain: ({ stem, db }) => setGain(stem, db),
    mute: ({ stem, on }) => { if (mixer.muted.has(stem) !== on) toggleMute(stem); },
    solo: ({ stem }) => {
        if (stem === null) {
            if (mixer.solo !== null) toggleSolo(mixer.solo);
        } else if (mixer.solo !== stem) {
            toggleSolo(stem);
        }
    },
    semitones: ({ value }) => setSemitones(value),
    tempo: ({ value }) => setTempo(value),
    click: ({ on }) => setMetronome({ on }),
    count_in: ({ on }) => setMetronome({ countIn: on }),
    click_db: ({ db }) => setClickDb(db),
    // The master's volume (listening only, as its fader here: never exported).
    master: ({ db }) => setMasterVolume(db),
    // The note value the click counts (per song, as its menu keeps it).
    click_note: ({ note, mod }) => {
        const spec = cleanNote(mod ? `${note}:${mod}` : note, false);
        if (spec && player.key !== null) setClickNote(spec);
    },
    loop: ({ on }) => setLooping(on),
    practice: ({ stems }) => {
        practice.clear();
        for (const id of stems) if (PRACTICE_STEMS.includes(id)) practice.add(id);
        renderMixer();
    },
};
const ATRIL_COMMANDS = Object.keys(ATRIL_HANDLERS).sort();

// Changes not saved, as the picker last drew them (listDirty is asked afresh before a load).
function atrilListUnsaved() {
    return playlist.dirty;
}

// Arguments arrive checked by the server; the setters clamp again. A plain object only.
function runAtrilCommand(command) {
    if (!atrilHost.active || !command || typeof command.name !== 'string') return;
    if (!Object.hasOwn(ATRIL_HANDLERS, command.name)) return;
    const args = command.args && typeof command.args === 'object' && !Array.isArray(command.args) ? command.args : {};
    try {
        ATRIL_HANDLERS[command.name](args);
    } catch (error) {
        console.warn('Atril command failed', command.name, error);
    }
    sendAtrilState();  // at once: the tablet sees its tap land
}

// The server time at which position 0 is heard while playing (heardPosition's lag),
// or null; kept when it moved by less than ATRIL_ORIGIN_SLACK_MS (clock jitter).
function atrilOrigin() {
    if (!player.playing || !player.context || !atrilHost.clock) return null;
    const best = atrilHost.clock.best();
    if (!best) return null;
    const context = player.context;
    const lag = Math.min(0.5, (context.outputLatency || 0) + (context.baseLatency || 0));
    const local = AtrilClock.local() + (player.startedAt + lag - context.currentTime) * 1000;
    const origin = Math.round(local + best.offset);
    if (atrilHost.origin !== null && Math.abs(origin - atrilHost.origin) < ATRIL_ORIGIN_SLACK_MS) return atrilHost.origin;
    atrilHost.origin = origin;
    return origin;
}

function atrilState() {
    const loaded = player.key !== null && player.buffers !== null;
    const played = player.playing && player.playedLoop ? player.playedLoop : null;
    return {
        v: 1,
        song: player.key === null ? null : {
            key: player.key, title: player.title, loaded, duration: player.duration,
        },
        transport: {
            playing: player.playing,
            origin: atrilOrigin(),
            rate: player.rate,
            play_from: player.playFrom,
            offset: player.playing ? null : player.offset,
            duration: player.duration,
            loop: played ? { start: played.start, end: played.end } : null,
            marked: player.loop ? { start: player.loop.start, end: player.loop.end } : null,
            looping: player.looping,
            counting: player.countIn !== null,
        },
        mixer: {
            muted: [...mixer.muted].sort(),
            solo: mixer.solo,
            gains: { ...mixer.gains },
            practice: [...practice].sort(),
            voices: player.voices.map(v => v.id),
            master: masterVolume,
        },
        semitones,
        tempo,
        bpm: songBaseBpm(),
        click: { on: metronome.on, count_in: metronome.countIn, db: metronome.db, note: noteText(clickNote()) },
        playlist: { keys: [...playlist.keys], at: playlist.at, name: playlist.name, unsaved: atrilListUnsaved() },
        lists: atrilHost.lists,
        theme: appThemeNow(),
    };
}

function atrilLibrary() {
    return songs.filter(s => s.key !== null).map(s => ({
        key: s.key, title: s.title, artist: s.artist || null, track: s.track || null,
    }));
}

function sendAtrilState() {
    const host = atrilHost;
    if (!host.active || host.tablets === 0 || !host.socket) return;
    const state = JSON.stringify(atrilState());
    if (state !== host.sent) {
        host.sent = state;
        host.socket.emit('state', JSON.parse(state));
    }
}

function sendAtrilLibrary(force = false) {
    const host = atrilHost;
    if (!host.active || host.tablets === 0 || !host.socket) return;
    host.lists = savedLists().map(l => l.name);
    const library = JSON.stringify(atrilLibrary());
    if (force || library !== host.library) {
        host.library = library;
        host.socket.emit('library', JSON.parse(library));
    }
}

function atrilTick() {
    if (Date.now() - atrilHost.libraryAt >= ATRIL_LIBRARY_MS) {
        atrilHost.libraryAt = Date.now();
        sendAtrilLibrary();
    }
    sendAtrilState();
    sendAtrilSong();
}

// The server says whether this page is the engine, and how many tablets listen.
function atrilRole(data) {
    const host = atrilHost;
    host.active = Boolean(data && data.active);
    host.tablets = data && Number.isInteger(data.tablets) ? data.tablets : 0;
    clearInterval(host.timer);
    host.timer = null;
    host.sent = '';
    host.packSources = null;
    if (!host.active || host.tablets === 0) return;
    sendAtrilLibrary(true);
    sendAtrilState();
    sendAtrilSong(true);
    host.timer = setInterval(atrilTick, ATRIL_STATE_MS);
}

function initAtrilHost() {
    if (typeof io !== 'function' || typeof AtrilClock !== 'function') return;
    const atrilSocket = io('/atril', { auth: { role: 'host' } });
    atrilHost.socket = atrilSocket;
    atrilHost.clock = new AtrilClock(atrilSocket);
    atrilSocket.on('connect', () => atrilHost.clock.start());
    atrilSocket.on('disconnect', () => atrilRole(null));
    atrilSocket.on('role', atrilRole);
    atrilSocket.on('command', runAtrilCommand);
}

// --- The song's pack: what the tablet's views draw ---------------------------------------
// What this page already worked out for the song loaded, ready to draw, in preview seconds
// (the tablet's positions): the waveform, the parts with their names, the bars and their
// beats, the chords as heard and the lyrics' timed words with the chord over each. Sent
// again only when one of its sources changes (by identity, as the page's own caches tell).

const ATRIL_PEAKS = 1200;  // waveform columns sent (the page keeps WAVE_COLUMNS)

function atrilRound(seconds) {
    return Math.round(seconds * 1000) / 1000;
}

function atrilPeaks() {
    const peaks = player.peaks;
    if (!peaks || !peaks.length) return [];
    const out = new Array(ATRIL_PEAKS);
    const per = peaks.length / ATRIL_PEAKS;
    for (let c = 0; c < ATRIL_PEAKS; c++) {
        let peak = 0;
        const last = Math.min(peaks.length, Math.max(Math.floor(c * per) + 1, Math.floor((c + 1) * per)));
        for (let i = Math.floor(c * per); i < last; i++) peak = Math.max(peak, peaks[i]);
        out[c] = Math.round(Math.min(1, peak) * 255);
    }
    return out;
}

function atrilLyrics() {
    if (typeof karaokeLines !== 'function') return [];
    return karaokeLines().map((line) => ({
        start: atrilRound(previewSeconds(line.start)),
        end: atrilRound(previewSeconds(line.end)),
        words: line.cells.map((cell, k) => {
            const next = line.cells[k + 1];
            const until = next && next.t !== null ? next.t : line.end;
            const end = cell.end && cell.end < until ? cell.end : until;
            const names = cell.chords.length ? cell.chords : (cell.held ? [cell.held] : []);
            return {
                text: cell.text,
                t: cell.t === null ? null : atrilRound(previewSeconds(cell.t)),
                end: end === null ? null : atrilRound(previewSeconds(end)),
                chord: names.map(shapeName).join(' '),
                held: Boolean(cell.held && !cell.chords.length),
            };
        }),
    }));
}

function atrilSongPack() {
    const loaded = player.key !== null && player.buffers !== null;
    if (!loaded) return { v: 1, key: player.key, loaded: false };
    return {
        v: 1,
        key: player.key,
        loaded: true,
        duration: player.duration,
        peaks: atrilPeaks(),
        sections: sectionsOfSong().map(part => ({
            start: atrilRound(previewSeconds(part.start)), end: atrilRound(previewSeconds(part.end)),
            label: part.label, name: partTitle(part.label),
        })),
        bars: songBars().map(bar => ({
            start: atrilRound(previewSeconds(bar.start)), end: atrilRound(previewSeconds(bar.end)),
            beats: bar.beats.map(beat => atrilRound(previewSeconds(beat))),
        })),
        chords: chordsOfSong().map(chord => ({
            start: atrilRound(previewSeconds(chord.start)), end: atrilRound(previewSeconds(chord.end)),
            name: chordName(chord),
        })),
        lyrics: atrilLyrics(),
        tab: atrilTab(),
    };
}

// The song's tab as this page shows it: the tablet loads the same file and follows it
// with these sync points (tabs.js lines it up: the alignment, anchors and nudge are this
// page's), from the same start, at the same transposition, tunings and look. Null without one.
function atrilTab() {
    if (typeof tabs === 'undefined' || tabs.key !== player.key || !tabs.score || !tabs.settings) return null;
    const aligned = tabAligned();
    return {
        ext: tabs.settings.ext,
        track: tabs.track,
        transpose: tabTranspose(),
        tunings: tabTunings(),
        theme: tabTheme(),
        points: aligned ? tabs.sync.points : null,
        pairs: aligned && Array.isArray(tabs.sync.pairs) ? tabs.sync.pairs : null,
        start: tabStartSeconds(),
        scale: (player.settings ? player.settings.tempo : 100) / 100,
    };
}

// What the pack is made from: when none of these changed, neither did it.
function atrilPackSources() {
    if (player.key === null || player.buffers === null) return [player.key, player.buffers];
    return [player.key, player.buffers, player.peaks, player.settings, player.analysis, semitones,
        sectionsOfSong(), songBars(), chordsOfSong(),
        typeof karaokeLines === 'function' ? karaokeLines() : null, lang,
        ...(typeof tabs === 'undefined' ? [] : [tabs.key, tabs.score, tabs.settings, tabs.sync, tabs.track,
            tabTranspose(), JSON.stringify(tabTunings()), tabTheme(), tabs.settings ? tabs.settings.nudge_beats : null])];
}

function sendAtrilSong(force = false) {
    const host = atrilHost;
    if (!host.active || host.tablets === 0 || !host.socket) return;
    const sources = atrilPackSources();
    if (!force && sameSource(sources, host.packSources)) return;
    host.packSources = sources;
    host.socket.emit('song', atrilSongPack());
}
