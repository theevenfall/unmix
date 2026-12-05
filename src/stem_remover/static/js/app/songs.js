'use strict';
// Part of the page's script (see app.js): YouTube search and the songs list.

// --- Search ----------------------------------------------------------------------

// One box for both: a YouTube link is added as it is, anything else searched.
// Something that looks like a link but isn't YouTube's is refused, not searched.
const LOOKS_LIKE_LINK = /^(https?:\/\/|www\.|(m\.|music\.)?youtube\.com\/|youtu\.be\/)/i;

async function searchYouTube() {
    if (!youtubeOn()) return;  // its box is hidden then, and the server would refuse it
    const query = searchInput.value.trim();
    if (!query) return;
    if (canonicalYouTubeUrl(query) !== null || LOOKS_LIKE_LINK.test(query)) {
        addUrl();
        return;
    }

    searchBtn.disabled = true;
    showMessage(searchResults, t('search.searching'));
    try {
        const response = await postApi('/api/search', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query }),
        });
        const data = await response.json();
        if (!response.ok) throw new ServerError(data, 'search.failed');
        displaySearchResults(data.results);
    } catch (error) {
        showMessage(searchResults, errorText(error), 'error');
    } finally {
        searchBtn.disabled = false;
    }
}

// Titles, channels and thumbnails come from YouTube uploaders: they are set as
// text or attributes, never parsed as HTML.
function displaySearchResults(results) {
    if (!results || results.length === 0) {
        showMessage(searchResults, t('search.none'));
        return;
    }
    searchResults.replaceChildren(...results.map(renderSearchResult));
}

function renderSearchResult(result) {
    const item = createElement('div', 'search-result-item');
    item.addEventListener('click', () => addSearchResult(result));

    const thumbnail = createElement('img', 'search-result-thumbnail');
    thumbnail.src = httpsUrlOrEmpty(result.thumbnail);
    thumbnail.alt = result.title || '';
    thumbnail.addEventListener('error', () => { thumbnail.hidden = true; });

    const info = createElement('div', 'search-result-info');
    const meta = createElement('div', 'search-result-meta');
    meta.append(
        createElement('span', 'search-result-channel', result.channel || t('search.unknown_channel')),
        createElement('span', 'search-result-duration', result.duration),
    );
    info.append(createElement('div', 'search-result-title', result.title || t('search.untitled')), meta);

    const add = createElement('button', 'search-result-add', t('songs.add'));
    add.type = 'button';
    add.addEventListener('click', (event) => {
        event.stopPropagation();
        addSearchResult(result);
    });

    item.append(thumbnail, info, add);
    return item;
}

// A search result comes with its title: the list shows it from the start.
function addSearchResult(result) {
    const url = result.url;
    const song = newSong('youtube', result.title || url, { url });
    if (!addSong(song, listedUrl(url) ? t('songs.video_listed') : null)) return;
    showMessage(searchResults, t('search.added'), 'ok');
    checkCached(song);
}

// --- Songs list --------------------------------------------------------------------

// The canonical watch URL of a YouTube video link, or null, by the same rules
// as the server (schemas.youtube_video_url), which remains the authority.
// tests/frontend/contract_cases.js holds the links both sides must agree on.
const YOUTUBE_HOSTS = ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'];
const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

function canonicalYouTubeUrl(text) {
    const raw = String(text ?? '').trim();
    let url;
    try {
        url = new URL(raw.includes('://') ? raw : 'https://' + raw);
    } catch {
        return null;
    }
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
    const host = url.hostname.toLowerCase();
    let videoId = null;
    if (host === 'youtu.be') {
        videoId = url.pathname.slice(1);
    } else if (YOUTUBE_HOSTS.includes(host)) {
        if (url.pathname === '/watch') {
            videoId = url.searchParams.get('v');
        } else if (url.pathname.startsWith('/shorts/')) {
            videoId = url.pathname.slice('/shorts/'.length);
        }
    }
    return videoId !== null && VIDEO_ID.test(videoId) ? `https://www.youtube.com/watch?v=${videoId}` : null;
}

const isValidYouTubeUrl = (text) => canonicalYouTubeUrl(text) !== null;

const pendingSongs = () => songs.filter(s => s.key === null);
const separatedSongs = () => songs.filter(s => s.key !== null);
const checkedSongs = () => songs.filter(s => s.key !== null && s.checked);
const songById = (id) => songs.find(s => s.id === id) || null;

function newSong(kind, label, extra) {
    return {
        id: nextSongId++, kind, label, url: null, file: null, key: null, model: null,
        title: label, settings: null, checked: false, exported: false, error: null, ...extra,
    };
}

// Add one song if there is room; `problem` is a reason to refuse it.
function addSong(song, problem) {
    if (!problem && pendingSongs().length >= MAX_SONGS) {
        problem = t('songs.too_many', { max: MAX_SONGS });
    }
    if (problem) {
        hint(problem);
        return false;
    }
    songs.push(song);
    hint('');
    discardResult();
    renderSongs();
    updateButtons();
    return true;
}

const listedUrl = (url) => songs.some(s => s.url === url);

// The song keeps the canonical link, the one the server works with: any
// form of the same video ("youtu.be/…", "…/watch?v=…&t=42") is one song.
function addUrl() {
    const text = searchInput.value.trim();
    if (!text) return;
    const url = canonicalYouTubeUrl(text);
    let problem = null;
    if (url === null) problem = t('songs.not_youtube');
    else if (listedUrl(url)) problem = t('songs.link_listed');
    const song = newSong('youtube', url || text, { url });
    if (addSong(song, problem)) {
        searchInput.value = '';
        searchResults.replaceChildren();
        searchInput.focus();
        checkCached(song);
        fetchTitle(song);
    }
}

// A pasted link shows as its URL until YouTube says its title.
async function fetchTitle(song) {
    try {
        const response = await postApi('/api/youtube/info', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ link: song.url }),
        });
        const data = await response.json();
        // Separated meanwhile, the cache's title wins; removed, nothing to name.
        if (!response.ok || typeof data.title !== 'string' || !data.title
            || !songs.includes(song) || song.key !== null) return;
        song.label = data.title;
        song.title = data.title;
        renderSongs();
    } catch {
        // The URL stays: the song is separated just the same.
    }
}

// A link separated before by the chosen model needs no separating: it joins
// the separated songs right away.
async function checkCached(song) {
    const asked = model;
    try {
        const response = await postApi('/api/stems/lookup', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ links: [song.url], model: asked }),
        });
        const data = await response.json();
        const key = response.ok && Array.isArray(data.keys) ? data.keys[0] : null;
        // An answer for a model no longer chosen, a song removed meanwhile or
        // already separated, would mislabel it.
        if (typeof key !== 'string' || model !== asked || !songs.includes(song) || song.key) return;
        // Already listed (the library loaded it by its key alone): one song,
        // not two; the one listed is ticked and learns its link.
        const listed = songs.find(s => s !== song && s.key === key);
        if (listed) {
            songs = songs.filter(s => s !== song);
            listed.checked = true;
            listed.url = listed.url || song.url;
            hint(t('songs.link_listed'));
            renderSongs();
            updateButtons();
            return;
        }
        const title = Array.isArray(data.titles) ? data.titles[0] : null;
        markSeparated(song, { key, model: asked, title: typeof title === 'string' ? title : song.label });
        renderSongs();
        updateButtons();
    } catch {
        // The cache is a bonus: without it the song is separated as usual.
    }
}

// Songs separated in earlier sessions are still in the server's cache: list
// them, so reloading the page loses nothing. They start unticked.
let libraryLoaded = false;

async function loadLibrary() {
    try {
        const response = await fetch('/api/library');
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.songs)) throw new Error('no library');
        for (const entry of data.songs) {
            if (typeof entry.key !== 'string' || songs.some(s => s.key === entry.key)) continue;
            const title = typeof entry.title === 'string' ? entry.title : entry.key;
            // Cache keys start with "y" for YouTube links, "f" for files.
            const song = newSong(entry.key.startsWith('y') ? 'youtube' : 'file', title, {});
            const model = typeof entry.model === 'string' ? entry.model : null;
            markSeparated(song, { key: entry.key, model, title });
            nameFromLibrary(song, entry);
            song.duration = Number.isFinite(entry.duration) && entry.duration > 0 ? entry.duration : null;
            song.checked = false;
            songs.push(song);
        }
    } catch {
        libraryLoaded = true;
        renderSongs();
        return;  // without it the list starts empty, as before
    }
    libraryLoaded = true;
    renderSongs();
    updateButtons();
}



// Artist, track and cover as the library names them (stem_cache.song_names):
// text only, checked like network data.
function nameFromLibrary(song, entry) {
    song.artist = typeof entry.artist === 'string' && entry.artist ? entry.artist : null;
    song.track = typeof entry.track === 'string' && entry.track ? entry.track : null;
    song.cover = entry.cover === true;
    // The artist's picture (covers.py), by an id checked like any network data.
    song.artistId = typeof entry.artist_id === 'string' && /^[0-9a-f]{24}$/.test(entry.artist_id) ? entry.artist_id : null;
    song.artistPicture = entry.artist_picture === true && song.artistId !== null;
    song.artistLogo = song.artistPicture && entry.artist_logo === true;  // the band's logo, wide
    // Changes with the picture: in its address, so a logo replacing a photo isn't
    // shown as the photo this page already holds under the same address.
    song.artistVersion = Number.isSafeInteger(entry.artist_version) && entry.artist_version > 0 ? entry.artist_version : 0;
}

// After a separation the library knows the new songs' names: ask it once.
async function refreshLibraryNames() {
    try {
        const response = await fetch('/api/library');
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.songs)) return;
        for (const entry of data.songs) {
            const song = entry && songs.find(s => s.key === entry.key);
            if (song) nameFromLibrary(song, entry);
        }
        // A rename being typed is rebuilt by a render, its text and focus lost
        // (the names show once it ends).
        if (renamingId === null) renderSongs();
    } catch {
        // The titles stay until the next reload.
    }
}

function markSeparated(song, { key, model: separatedBy, title }) {
    song.key = key;
    song.model = separatedBy;
    song.title = title || song.label;
    song.checked = true;
    song.error = null;
}

// Add picked audio files, skipping ones already in the list
function addFiles() {
    for (const file of fileInput.files) {
        const duplicate = songs.some(s => s.file && s.file.name === file.name
            && s.file.size === file.size && s.file.lastModified === file.lastModified);
        if (!duplicate && !addSong(newSong('file', file.name, { file }), null)) break;
    }
    fileInput.value = '';  // picking the same file again fires 'change'
}

// A separated song's ✕ deletes it from the library (else it would come back
// on the next load), once confirmed: it has to be separated again after.
async function removeSong(song) {
    if (song.key !== null) {
        if (!window.confirm(t('songs.delete_confirm', { title: song.title }))) return;
        if (!await deleteFromLibrary(song)) return;
    }
    dropSongs([song]);
}

// Delete a separated song from the server's library; false (and a hint) if
// that failed. Gone already is as good as deleted.
async function deleteFromLibrary(song) {
    try {
        const response = await postApi(`/api/library/${encodeURIComponent(song.key)}/delete`);
        const data = await response.json().catch(() => ({}));
        if (!response.ok && response.status !== 404) throw new ServerError(data, 'songs.delete_failed');
        return true;
    } catch (error) {
        hint(errorText(error));
        return false;
    }
}

// "Borrar" over the separated songs: every ticked one, once confirmed. Stops
// at the first failure; the ones deleted until then leave the list.
async function removeChecked() {
    const chosen = checkedSongs();
    if (!chosen.length || exporting()) return;
    if (!window.confirm(t('songs.delete_checked_confirm', { n: chosen.length }))) return;
    const deleted = [];
    for (const song of chosen) {
        if (!await deleteFromLibrary(song)) break;
        deleted.push(song);
    }
    dropSongs(deleted);
}

function dropSongs(gone) {
    if (!gone.length) return;
    const leaving = new Set(gone);
    if (gone.some(s => s.id === editing)) editGlobal();
    const kept = songs.filter(s => !leaving.has(s));
    if (player.key !== null && gone.some(s => s.key === player.key)
        && !kept.some(s => s.key === player.key)) closePreview();
    songs = kept;
    discardResult();
    renderSongs();
    updateButtons();
}

// After the library's limit went down, the server may have evicted songs:
// those leave the list too.
async function dropEvicted() {
    try {
        const response = await fetch('/api/library');
        const data = await response.json();
        if (!response.ok || !Array.isArray(data.songs)) return;
        const kept = new Set(data.songs.map(entry => entry && entry.key));
        dropSongs(songs.filter(s => s.key !== null && !kept.has(s.key)));
    } catch {
        // The list is only behind until the next reload.
    }
}

// Move a pending song before the previous pending one (step -1) or after the
// next (step 1): songs are separated in list order.
function moveSong(song, step) {
    const pending = pendingSongs();
    const other = pending[pending.indexOf(song) + step];
    if (!other) return;
    const a = songs.indexOf(song), b = songs.indexOf(other);
    [songs[a], songs[b]] = [songs[b], songs[a]];
    renderSongs();
}

// Skip one song of the running separation; the others go on.
async function skipSong(song) {
    const job = jobs.separate;
    const idx = job ? job.submitted.indexOf(song) + 1 : 0;
    if (idx === 0) return;
    songProgress.set(song.id, { phase: 'skipping', percent: 0 });
    renderSongs();
    try {
        const response = await postApi(`/api/skip/${job.id}/${idx}`);
        if (!response.ok) {
            throw new ServerError(await response.json().catch(() => ({})), 'server.unexpected');
        }
    } catch (error) {
        songProgress.delete(song.id);
        renderSongs();
        logEvent(errorText(error), 'error');
    }
}

// --- The library: search and order ---------------------------------------------
//
// With many separated songs, a search box (title and artist, by words,
// ignoring case and accents) and an order (most recently used, as the server
// lists them; A-Z; length) narrow what the list shows. Hidden songs keep
// their ticks; "tick all" ticks the ones shown. The order is remembered.

const LIBRARY_TOOLS_MIN = 1;  // fewer separated songs than this: no tools
const LIBRARY_SORTS = ['artist', 'recent', 'title', 'duration'];
const LIBRARY_STORAGE_KEY = 'stem_remover.library_sort';
const LIBRARY_REVERSE_KEY = 'stem_remover.library_reverse';  // ⇅: the order chosen, backwards
// Two ways to see it: its artists, each opening onto its songs (the default),
// or every song in one list.
const LIBRARY_MODES = ['artists', 'songs'];
const LIBRARY_MODE_KEY = 'stem_remover.library_mode';
const libraryView = { query: '', sort: 'artist', mode: 'artists', reversed: false };
const openArtists = new Set();     // artists opened (artistKey), this page only
const closedInSearch = new Set();  // artists closed while a search opens them all

function initLibraryTools() {
    try {
        const saved = localStorage.getItem(LIBRARY_STORAGE_KEY);
        if (LIBRARY_SORTS.includes(saved)) libraryView.sort = saved;
        const mode = localStorage.getItem(LIBRARY_MODE_KEY);
        if (LIBRARY_MODES.includes(mode)) libraryView.mode = mode;
        libraryView.reversed = localStorage.getItem(LIBRARY_REVERSE_KEY) === '1';
    } catch {
        // Storage blocked: the default order and view.
    }
    librarySort.value = libraryView.sort;
    libraryReverse.setAttribute('aria-pressed', String(libraryView.reversed));
    libraryReverse.addEventListener('click', () => {
        libraryView.reversed = !libraryView.reversed;
        libraryReverse.setAttribute('aria-pressed', String(libraryView.reversed));
        try {
            localStorage.setItem(LIBRARY_REVERSE_KEY, libraryView.reversed ? '1' : '0');
        } catch {
            // Not remembered: the next visit lists them the usual way round.
        }
        renderSongs();
    });
    librarySearch.addEventListener('input', () => {
        libraryView.query = librarySearch.value;
        closedInSearch.clear();
        renderSongs();
    });
    libraryByArtist.addEventListener('click', () => setLibraryMode('artists'));
    libraryBySong.addEventListener('click', () => setLibraryMode('songs'));
    librarySort.addEventListener('change', () => {
        if (!LIBRARY_SORTS.includes(librarySort.value)) return;
        libraryView.sort = librarySort.value;
        try {
            localStorage.setItem(LIBRARY_STORAGE_KEY, libraryView.sort);
        } catch {
            // Not remembered: the next visit lists them by use again.
        }
        renderSongs();
    });
}

function setLibraryMode(mode) {
    if (!LIBRARY_MODES.includes(mode) || mode === libraryView.mode) return;
    libraryView.mode = mode;
    try {
        localStorage.setItem(LIBRARY_MODE_KEY, mode);
    } catch {
        // Not remembered: the next visit shows the artists.
    }
    renderSongs();
}

// Lowercase words without accents, for matching. Words of any script: splitting
// on [^a-z0-9] once made a Cyrillic or CJK search no words, which shows every song.
function searchWords(text) {
    return String(text || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '')
        .toLowerCase().split(/[^\p{L}\p{N}\p{M}]+/u).filter(Boolean);
}

// The separated songs the list shows: every word searched starts a word of
// the title or artist, in the order chosen.
function shownSeparated() {
    const wanted = searchWords(libraryView.query);
    const shown = separatedSongs().filter((song) => {
        const words = searchWords([song.title, song.artist, song.track].filter(Boolean).join(' '));
        return wanted.every(w => words.some(word => word.startsWith(w)));
    });
    if (libraryView.sort === 'artist') {
        // By artist, then track, as a music player lists them; no artist last.
        const collator = new Intl.Collator(lang, { sensitivity: 'base', numeric: true });
        shown.sort((a, b) => (!a.artist - !b.artist)
            || collator.compare(a.artist || '', b.artist || '')
            || collator.compare(a.track || a.title, b.track || b.title));
    } else if (libraryView.sort === 'title') {
        const collator = new Intl.Collator(lang, { sensitivity: 'base', numeric: true });
        shown.sort((a, b) => collator.compare(a.title, b.title));
    } else if (libraryView.sort === 'duration') {
        shown.sort((a, b) => (a.duration ?? Infinity) - (b.duration ?? Infinity));
    }
    return libraryView.reversed ? shown.reverse() : shown;
}

// URLs, file names and titles are user or uploader input: set as text, never
// parsed as HTML.
function renderSongs() {
    rememberSession();
    renderSideCover();
    libraryTools.hidden = separatedSongs().length < LIBRARY_TOOLS_MIN;
    libraryHead.hidden = separatedSongs().length === 0;
    libraryByArtist.setAttribute('aria-pressed', String(libraryView.mode === 'artists'));
    libraryBySong.setAttribute('aria-pressed', String(libraryView.mode === 'songs'));
    progressViews.clear();
    renderPendingSongs();
    if (songs.length === 0) {
        // Until the library has loaded, an empty list may only mean "not yet".
        if (libraryLoaded) showMessage(urlList, t('songs.empty'));
        else urlList.replaceChildren();
        return;
    }
    const separated = separatedSongs();
    const children = [];
    if (separated.length) {
        const shown = shownSeparated();
        const count = shown.length === separated.length ? t('songs.separated', { n: separated.length })
            : t('library.separated_shown', { shown: shown.length, n: separated.length });
        const header = [createElement('h2', 'section-head__title', count)];
        if (libraryView.mode === 'artists') {
            // "−": every artist opened, closed again (the list left open got long).
            const keys = artistGroups(shown).map(g => g.key);
            const anyOpen = keys.some(artistOpen);
            const fold = createElement('button', 'song-list__fold', '−');
            fold.type = 'button';
            fold.title = t('library.fold_all');
            fold.setAttribute('aria-label', t('library.fold_all'));
            fold.disabled = !anyOpen;
            fold.addEventListener('click', foldAllArtists);
            header.push(fold);
        }
        libraryHead.replaceChildren(...header);
        if (libraryView.mode === 'artists') children.push(...renderArtists(shown));
        else children.push(...shown.map(song => renderSeparatedSong(song)));
        if (!shown.length) {
            children.push(createElement('p', 'message', t('library.none', { query: libraryView.query.trim() })));
        }
    }
    urlList.replaceChildren(...children);
    renderPlaylist();
    // Number the songs in list order, like a clip list.
    urlList.querySelectorAll('.url-item__index').forEach((element, i) => {
        element.textContent = String(i + 1).padStart(2, '0');
    });
}

// The songs waiting to be separated sit in the side panel, under the inputs
// that add them; once separated they are in the library (renderSongs).
function renderPendingSongs() {
    const pending = pendingSongs();
    const rows = pending.length
        ? [createElement('div', 'song-list__header', t('songs.pending', { n: pending.length })),
            ...pending.map(renderPendingSong)]
        : [];
    pendingList.replaceChildren(...rows);
    pendingList.hidden = pending.length === 0;
    for (const count of [document.getElementById('topSideCount')]) {
        if (!count) continue;
        count.textContent = pending.length ? String(pending.length) : '';
        count.hidden = pending.length === 0;
    }
    pendingList.querySelectorAll('.url-item__index').forEach((element, i) => {
        element.textContent = String(i + 1).padStart(2, '0');
    });
}

// The ✕ icon, built node by node: the page never parses markup (CSP and XSS
// harness), constant or not.
function removeIcon() {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    for (const [name, value] of [['width', '12'], ['height', '12'], ['viewBox', '0 0 12 12'],
        ['fill', 'none'], ['aria-hidden', 'true']]) svg.setAttribute(name, value);
    const path = document.createElementNS(ns, 'path');
    for (const [name, value] of [['d', 'M2 2L10 10M2 10L10 2'], ['stroke', 'currentColor'],
        ['stroke-width', '1.5'], ['stroke-linecap', 'round']]) path.setAttribute(name, value);
    svg.append(path);
    return svg;
}

function removeButton(song, label) {
    const remove = createElement('button', 'url-remove');
    remove.type = 'button';
    remove.setAttribute('aria-label', t('songs.remove', { label }));
    remove.append(removeIcon());
    // A separation holds the pending songs; an export, the separated ones.
    remove.disabled = song.key === null ? separating() : exporting();
    remove.addEventListener('click', (event) => {
        event.stopPropagation();
        removeSong(song);
    });
    return remove;
}

// --- Renaming -----------------------------------------------------------------
// A separated song's menu (or F2 on its row) turns its names into two fields: Enter or leaving them saves, Esc puts them back. A field left empty
// goes back to the name the library found (stem_cache.rename).

let renamingId = null;  // the song whose names are being edited

function startRename(song) {
    if (song.key === null || exporting()) return;
    renamingId = song.id;
    renderSongs();
    const field = urlList.querySelector('.rename__field');
    if (field) {
        field.focus();
        field.select();
    }
}

function renameForm(song) {
    const form = createElement('form', 'rename');
    const field = (name, value, placeholder) => {
        const input = createElement('input', 'rename__field rename__field--' + name);
        input.type = 'text';
        input.name = name;
        input.value = value || '';
        input.maxLength = SONG_NAME_MAX;
        input.placeholder = placeholder;
        input.setAttribute('aria-label', placeholder);
        input.spellcheck = false;
        return input;
    };
    const track = field('track', song.track || song.title, t('songs.rename_track'));
    const artist = field('artist', song.artist, t('songs.rename_artist'));
    form.append(track, artist);
    let done = false;
    const finish = (save) => {
        if (done) return;
        done = true;
        renamingId = null;
        if (save) saveNames(song, artist.value, track.value);
        else renderSongs();
    };
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        finish(true);
    });
    form.addEventListener('keydown', (event) => {
        event.stopPropagation();  // not the page's shortcuts
        // Two fields and no submit button: the browser won't submit on Enter.
        if (event.key === 'Enter' || event.key === 'Escape') {
            event.preventDefault();
            finish(event.key === 'Enter');
        }
    });
    form.addEventListener('focusout', (event) => {
        if (!form.contains(event.relatedTarget)) finish(true);
    });
    for (const kind of ['click', 'dblclick', 'pointerdown']) {
        form.addEventListener(kind, (event) => event.stopPropagation());
    }
    return form;
}

// Ask the server to rename the song; the list shows the names it gives back.
async function saveNames(song, artist, track) {
    artist = artist.trim();
    track = track.trim();
    if (artist === (song.artist || '') && track === (song.track || song.title || '')) {
        renderSongs();  // nothing changed: keep the names found
        return;
    }
    try {
        const response = await postApi(`/api/library/${encodeURIComponent(song.key)}/names`, {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ artist, track }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'songs.rename_failed');
        nameFromLibrary(song, { ...data, cover: song.cover });  // a new artist brings its picture's id
    } catch (error) {
        hint(errorText(error));
    }
    renderSongs();
    renderSideCover();
}

// While its separation runs, a song's ✕ skips it instead of removing it.
function skipButton(song) {
    const skip = createElement('button', 'url-remove');
    skip.type = 'button';
    skip.setAttribute('aria-label', t('songs.skip', { label: song.label }));
    skip.title = t('songs.skip', { label: song.label });
    skip.append(removeIcon());
    const state = songProgress.get(song.id);
    skip.disabled = Boolean(state) && ['skipping', 'skipped', 'done'].includes(state.phase);
    skip.addEventListener('click', () => skipSong(song));
    return skip;
}

// Up and down within the pending songs, to choose which is separated first.
function moveButtons(song) {
    const pending = pendingSongs();
    const at = pending.indexOf(song);
    const group = createElement('div', 'url-move');
    [['songs.move_up', '↑', -1, at === 0], ['songs.move_down', '↓', 1, at === pending.length - 1]]
        .forEach(([key, arrow, step, edge]) => {
            const button = createElement('button', 'url-move__btn', arrow);
            button.type = 'button';
            button.setAttribute('aria-label', t(key, { label: song.label }));
            button.disabled = edge;
            button.addEventListener('click', () => moveSong(song, step));
            group.append(button);
        });
    return group;
}

function renderPendingSong(song) {
    const item = createElement('div', 'url-item' + (song.kind === 'file' ? ' url-item--file' : ''));
    const info = createElement('div');
    const text = createElement('span', 'url-text', song.label);
    text.title = song.url || song.label;  // the link itself, on hover
    info.append(text, createElement('span', 'url-item__kind', t('songs.kind_' + song.kind)));
    if (song.error) {
        info.append(createElement('span', 'url-item__error', serverText(song.error, 'server.unexpected')));
    }
    const inJob = jobs.separate !== null && jobs.separate.submitted.includes(song);
    if (inJob) info.append(progressRow(song));
    const actions = createElement('div', 'url-item__actions');
    if (inJob) {
        actions.append(skipButton(song));
    } else {
        if (!separating()) actions.append(moveButtons(song));
        actions.append(removeButton(song, song.label));
    }
    item.append(createElement('span', 'url-item__band'), createElement('span', 'url-item__index'), info, actions);
    return item;
}

// Under a song being separated: its step's bar and percent; "queued" before.
function progressRow(song) {
    const row = createElement('div', 'song-progress');
    const bar = createElement('div', 'song-progress__bar');
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    bar.setAttribute('aria-label', t('songs.progress', { label: song.label }));
    const fill = createElement('div', 'song-progress__fill');
    bar.append(fill);
    const text = createElement('span', 'song-progress__text');
    row.append(bar, text);
    progressViews.set(song.id, { row, bar, fill, text });
    showSongProgress(song);
    return row;
}

function showSongProgress(song) {
    const view = progressViews.get(song.id);
    if (!view) return;
    const state = songProgress.get(song.id);
    const percent = state ? Math.max(0, Math.min(100, Math.round(state.percent))) : 0;
    view.row.classList.toggle('is-queued', !state);
    view.row.classList.toggle('is-done', Boolean(state) && state.phase === 'done');
    view.row.classList.toggle('is-skipped', Boolean(state) && SKIP_PHASES.includes(state.phase));
    view.fill.style.width = percent + '%';
    view.bar.setAttribute('aria-valuenow', String(percent));
    view.text.textContent = !state ? t('songs.queued')
        : state.phase === 'done' ? t('songs.separated_now')
            : state.phase === 'skipped' ? t('songs.skipped_now')
                : t('songs.' + state.phase, { percent });
}

// A separation event about one song (params.idx counts from 1, in the
// order the songs were sent).
const SONG_PHASES = {
    fetching: 'fetching', fetched: 'fetching', separating: 'separating',
    separated: 'done', cached: 'done', skipped: 'skipped',
};
const SKIP_PHASES = ['skipping', 'skipped'];

function trackSongProgress(data) {
    const phase = SONG_PHASES[data.code];
    const idx = data.params ? data.params.idx : undefined;
    if (jobs.separate === null || !phase || !Number.isInteger(idx)) return;
    const song = jobs.separate.submitted[idx - 1];
    if (!song) return;
    const percent = phase === 'done' || data.code === 'fetched' ? 100
        : typeof data.params.percent === 'number' ? data.params.percent : 0;
    // A skip asked for holds until the server confirms it: the song's own
    // progress may still arrive meanwhile.
    const before = songProgress.get(song.id);
    if (before && before.phase === 'skipping' && phase !== 'skipped') return;
    songProgress.set(song.id, { phase, percent });
    if (phase === 'skipped') {
        renderSongs();  // its ✕ is done
        return;
    }
    showSongProgress(song);
}

// `nested`: under its artist (the artists view), which then goes unsaid.
function renderSeparatedSong(song, nested = false) {
    const ownSettings = perSong && song.settings !== null;
    const item = createElement('div', 'url-item url-item--separated'
        + (editing === song.id ? ' is-selected' : '') + (song.checked ? ' is-checked' : '')
        + (perSong ? ' is-editable' : '') + (nested ? ' url-item--nested' : ''));
    item.dataset.id = String(song.id);
    item.tabIndex = 0;
    item.setAttribute('aria-haspopup', 'menu');
    if (song.checked) item.setAttribute('aria-current', 'true');

    const info = createElement('div', 'url-item__info');
    if (renamingId === song.id) {
        info.append(renameForm(song));
        item.classList.add('is-renaming');
    }
    const text = createElement('span', 'url-text url-text--track', song.track || song.title);
    // The artist, then the model (songs cached before it was recorded don't say which).
    const meta = createElement('span', 'url-item__kind');
    const parts = [];
    if (song.artist && !nested) parts.push(createElement('span', 'url-item__artist', song.artist));
    if (song.exported) parts.push(createElement('span', 'badge badge--done', t('songs.exported')));
    parts.forEach((part, i) => meta.append(...(i ? [' · ', part] : [part])));
    // Own settings: a dot right of the name, saying so on hover (a word under it read as clutter).
    const line = createElement('span', 'url-item__line');
    line.append(text);
    if (ownSettings) {
        const dot = createElement('span', 'url-item__own');
        dot.title = t('songs.own_settings');
        dot.setAttribute('role', 'img');
        dot.setAttribute('aria-label', t('songs.own_settings'));
        line.append(dot);
    }
    if (renamingId !== song.id) info.append(line, meta);
    if (song.error) {
        info.append(createElement('span', 'url-item__error', serverText(song.error, 'server.unexpected')));
    }

    item.draggable = renamingId !== song.id;  // else a drag would pick text
    item.addEventListener('dragstart', (event) => dragFromLibrary(event, song));
    item.title = song.title + '\n' + t('songs.row_title') + (perSong ? '\n' + t('songs.edit_title') : '');
    item.addEventListener('click', (event) => {
        selectSong(song, event);
        if (perSong && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
            if (editing === song.id) editGlobal();
            else editSong(song);
        }
    });
    item.addEventListener('dblclick', (event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey) return;
        listenTo(song);
    });
    item.addEventListener('contextmenu', (event) => {
        event.preventDefault();
        openSongMenu(song, event.clientX, event.clientY);
    });
    item.addEventListener('keydown', (event) => onSongKey(event, song, item));
    const length = createElement('span', 'url-item__length', song.duration ? formatTime(song.duration) : '');
    item.classList.add('url-item--player');
    // No band: a green stripe on every row only said what the whole list is (the user found it noise).
    item.append(coverArt(song), info, length);
    return item;
}

// --- The artists view -------------------------------------------------------------------
// Each artist is a row (cover, name, how many songs); a click opens its songs
// under it, another closes them. A search opens every artist it finds. A right
// click selects all the artist's songs and opens the menu on them; dragging the
// row brings them all to the playlist. Songs without an artist go together, last.

// Artists named alike ("The Evenfall", "THE EVENFALL") are one.
const artistKey = (song) => (song.artist || '').trim().toLocaleLowerCase();

// The shown songs by artist: A-Z (no artist last), or by the latest used when
// the list is in that order; each artist's songs in the order chosen.
function artistGroups(shown) {
    const groups = new Map();
    for (const song of shown) {
        const key = artistKey(song);
        if (!groups.has(key)) groups.set(key, { key, name: (song.artist || '').trim(), songs: [] });
        groups.get(key).songs.push(song);
    }
    const list = [...groups.values()];
    if (libraryView.sort !== 'recent') {
        const collator = new Intl.Collator(lang, { sensitivity: 'base', numeric: true });
        list.sort((a, b) => (!a.name - !b.name) || collator.compare(a.name, b.name));
        if (libraryView.reversed) list.reverse();
    }
    return list;  // by recent use, the songs' own order (already the right way round)
}

function artistOpen(key) {
    return libraryView.query.trim() ? !closedInSearch.has(key) : openArtists.has(key);
}

// Every artist's songs hidden again (in a search, every artist it found).
function foldAllArtists() {
    if (libraryView.query.trim()) {
        for (const group of artistGroups(shownSeparated())) closedInSearch.add(group.key);
    } else {
        openArtists.clear();
    }
    renderSongs();
}

function toggleArtist(key) {
    const set = libraryView.query.trim() ? closedInSearch : openArtists;
    if (set.has(key)) set.delete(key);
    else set.add(key);
    renderSongs();
    const row = [...urlList.querySelectorAll('.artist')].find(r => r.dataset.artist === key);
    if (row) row.focus({ preventScroll: true });
}

function renderArtists(shown) {
    const rows = [];
    for (const group of artistGroups(shown)) {
        const open = artistOpen(group.key);
        rows.push(renderArtist(group, open));
        if (open) rows.push(...group.songs.map(song => renderSeparatedSong(song, true)));
    }
    return rows;
}

function renderArtist(group, open) {
    const ticked = group.songs.filter(s => s.checked).length;
    const logo = group.songs.some(s => s.artistLogo);
    const row = createElement('button', 'artist' + (open ? ' is-open' : '') + (ticked ? ' has-checked' : '')
        + (logo ? ' artist--logo' : ''));
    row.type = 'button';
    row.dataset.artist = group.key;
    row.setAttribute('aria-expanded', String(open));
    row.title = t('library.artist_title');
    const sample = group.songs.find(s => s.cover) || group.songs[0];
    const info = createElement('span', 'artist__info');
    info.append(createElement('span', 'artist__name', group.name || t('library.no_artist')));
    row.append(artistArt(group, sample), info);
    row.addEventListener('click', () => toggleArtist(group.key));
    row.addEventListener('contextmenu', (event) => {
        event.preventDefault();
        if (exporting() || renamingId !== null) return;
        for (const s of separatedSongs()) s.checked = group.songs.includes(s);
        selectAnchor = null;
        renderSongs();
        updateButtons();
        openSongMenu(group.songs[0], event.clientX, event.clientY, group);
    });
    row.draggable = true;
    row.addEventListener('dragstart', (event) => {
        event.dataTransfer.setData(PLAYLIST_SONGS, JSON.stringify(group.songs.map(s => s.key)));
        event.dataTransfer.effectAllowed = 'copyMove';
    });
    return row;
}

// --- Selecting, and the song menu ---------------------------------------------------
// The library selects like a file list: a click picks one song, Ctrl (⌘) + click
// adds or takes one, Shift + click a stretch from the last one clicked. What is
// selected is what Exportar exports and what a drag brings to the playlist
// (song.checked, as the old ticks were). A right click (or the menu key) opens
// the actions on the selection; listening and renaming need a single song.

let selectAnchor = null;  // the id of the song a Shift + click stretches from

function selectSong(song, event) {
    if (exporting()) return;  // the selection is what the export was sent
    const add = Boolean(event.ctrlKey || event.metaKey);
    const shown = visibleSeparated();
    const from = shown.findIndex(s => s.id === selectAnchor);
    if (event.shiftKey && from >= 0 && shown.includes(song)) {
        const to = shown.indexOf(song);
        if (!add) for (const s of separatedSongs()) s.checked = false;
        for (let i = Math.min(from, to); i <= Math.max(from, to); i++) shown[i].checked = true;
    } else if (add) {
        song.checked = !song.checked;
        selectAnchor = song.id;
    } else {
        for (const s of separatedSongs()) s.checked = s === song;
        selectAnchor = song.id;
    }
    renderSongs();
    updateButtons();
    focusSongRow(song);
}

// The separated songs whose rows are on screen, top to bottom (an artist
// closed hides its own): what Shift + click and the arrows move through.
function visibleSeparated() {
    const byId = new Map(separatedSongs().map(s => [String(s.id), s]));
    return [...urlList.querySelectorAll('.url-item--separated')]
        .map(row => byId.get(row.dataset.id)).filter(Boolean);
}

// Ctrl + A on a row: every song the list shows (a search narrows it).
function selectAllShown() {
    if (exporting()) return;
    const shown = new Set(shownSeparated());
    for (const s of separatedSongs()) s.checked = shown.has(s);
    renderSongs();
    updateButtons();
}

function focusSongRow(song) {
    const row = [...urlList.querySelectorAll('.url-item--separated')]
        .find(element => element.dataset.id === String(song.id));
    if (row && document.activeElement !== row) row.focus({ preventScroll: true });
}

// Keys on a focused row: Enter plays, F2 renames, Delete deletes the
// selection, the menu key (or Shift + F10) opens the menu, arrows move.
function onSongKey(event, song, item) {
    if (event.target !== item) return;  // the rename fields take their own keys
    let handled = true;
    if (event.key === 'Enter') listenTo(song);
    else if (event.key === 'F2') startRename(song);
    else if (event.key === 'Delete') deleteSelection(song);
    else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') selectAllShown();
    else if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
        const box = item.getBoundingClientRect();
        openSongMenu(song, box.left + 24, box.bottom - 4);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        const shown = visibleSeparated();
        const next = shown[shown.indexOf(song) + (event.key === 'ArrowDown' ? 1 : -1)];
        if (next) focusSongRow(next);
    } else handled = false;
    if (handled) {
        event.preventDefault();
        event.stopPropagation();  // not the page's shortcuts
    }
}

// The songs a menu or a key acts on: the selection, if the song is in it.
function songsFor(song) {
    return song.checked ? checkedSongs() : [song];
}

function deleteSelection(song) {
    if (exporting()) return;
    if (songsFor(song).length > 1) removeChecked();
    else removeSong(song);
}

let songMenuFrom = null;  // the song the open menu was opened on

// A right click on a song outside the selection selects it alone, as file lists do.
// From an artist's row (`group`), the menu also offers to pick the artist's picture.
function openSongMenu(song, x, y, group = null) {
    if (renamingId !== null) return;
    if (!song.checked && !exporting()) selectSong(song, {});
    const chosen = songsFor(song);
    const n = chosen.length;
    const one = n === 1;
    const busy = exporting();
    const entries = [
        ['songs.menu_listen', !one, () => listenTo(song)],
        ['songs.menu_rename', !one || busy, () => startRename(song)],
        ['songs.menu_playlist', false, () => addToPlaylist(chosen.map(s => s.key))],
        ['songs.menu_export', busy || exportBtn.disabled, () => exportBtn.click()],
        null,
        group ? ['songs.menu_artist_picture', !group.name || !song.artistId, () => pickArtistPicture(group)]
            : ['songs.menu_cover', !one, () => pickCover(song)],
        null,
        ['songs.menu_delete', busy, () => deleteSelection(song)],
    ];
    songMenu.replaceChildren(...entries.map((entry) => {
        if (!entry) return createElement('div', 'menu__line');
        const [key, disabled, action] = entry;
        const button = createElement('button', 'menu__item' + (key === 'songs.menu_delete' ? ' menu__item--danger' : ''),
            t(key, { n }));
        button.type = 'button';
        button.setAttribute('role', 'menuitem');
        button.disabled = disabled;
        button.addEventListener('click', () => {
            closeSongMenu(false);
            action();
        });
        return button;
    }));
    songMenu.setAttribute('aria-label', one ? (song.track || song.title) : t('songs.menu_many', { n }));
    songMenu.hidden = false;
    // Beside the pointer, inside the window.
    const box = songMenu.getBoundingClientRect();
    songMenu.style.left = Math.max(4, Math.min(x, window.innerWidth - box.width - 4)) + 'px';
    songMenu.style.top = Math.max(4, Math.min(y, window.innerHeight - box.height - 4)) + 'px';
    songMenuFrom = song;
    const first = songMenu.querySelector('.menu__item:not(:disabled)');
    if (first) first.focus();
}

function closeSongMenu(refocus = true) {
    if (songMenu.hidden) return;
    songMenu.hidden = true;
    songMenu.replaceChildren();
    const song = songMenuFrom;
    songMenuFrom = null;
    if (refocus && song) focusSongRow(song);
}

function initSongMenu() {
    songMenu.addEventListener('keydown', (event) => {
        event.stopPropagation();  // not the page's shortcuts
        const buttons = [...songMenu.querySelectorAll('.menu__item:not(:disabled)')];
        const at = buttons.indexOf(document.activeElement);
        if (event.key === 'Escape' || event.key === 'Tab') closeSongMenu();
        else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && buttons.length) {
            const step = event.key === 'ArrowDown' ? 1 : -1;
            buttons[(at + step + buttons.length) % buttons.length].focus();
        } else if (event.key === 'Home' && buttons.length) buttons[0].focus();
        else if (event.key === 'End' && buttons.length) buttons[buttons.length - 1].focus();
        else return;
        event.preventDefault();
    });
    songMenu.addEventListener('contextmenu', (event) => event.preventDefault());
    document.addEventListener('pointerdown', (event) => {
        if (!songMenu.hidden && !songMenu.contains(event.target)) closeSongMenu(false);
    }, true);
    window.addEventListener('blur', () => closeSongMenu(false));
    window.addEventListener('resize', () => closeSongMenu(false));
    document.addEventListener('scroll', (event) => {
        if (!songMenu.contains(event.target)) closeSongMenu(false);
    }, true);
}

// A song's cover: its art when the library has it (covers.py), else a square
// of a colour of its own with the artist's (or title's) initials.
// A song's cover as the server keeps it (its version busts the cache after a pick).
function coverUrl(song) {
    return `/api/library/${encodeURIComponent(song.key)}/cover` + (song.coverVersion ? `?v=${song.coverVersion}` : '');
}

// The hue a song without a cover shows (its initials' square), from its name.
function coverHue(song) {
    let hash = 0;
    for (const ch of song.artist || song.track || song.title || '') hash = (hash * 31 + ch.codePointAt(0)) % 360;
    return hash;
}

function coverArt(song, size = 'small') {
    const box = createElement('span', 'cover cover--' + size);
    box.setAttribute('aria-hidden', 'true');
    const name = song.artist || song.track || song.title || '';
    box.style.setProperty('--cover-hue', String(coverHue(song)));
    if (song.cover && song.key) {
        const img = document.createElement('img');
        img.className = 'cover__img';
        img.alt = '';
        img.loading = 'lazy';
        img.src = coverUrl(song);
        img.addEventListener('error', () => img.remove());  // the initials show through
        box.append(img);
    }
    const initials = name.split(/\s+/).filter(w => /\p{L}|\p{N}/u.test(w)).slice(0, 2)
        .map(w => [...w.replace(/^[^\p{L}\p{N}]+/u, '')][0] || '').join('').toUpperCase();
    box.prepend(createElement('span', 'cover__initials', initials));
    return box;
}

// An artist row's picture (covers.py: found by name): the band's logo, wide and
// whole on a dark plate; else a photo, round; else the
// initials of the name, on a colour of its own.
function artistArt(group, sample) {
    const box = coverArt({ artist: group.name, title: sample.title }, 'small');
    box.classList.add('artist__art');
    const pictured = group.songs.find(s => s.artistLogo) || group.songs.find(s => s.artistPicture);
    if (!pictured) return box;
    const src = `/api/artists/${encodeURIComponent(pictured.artistId)}/picture?v=${pictured.artistVersion}`;
    if (pictured.artistLogo) {
        box.classList.add('artist__art--logo');
        box.append(logoCanvas(src));
        return box;
    }
    const img = document.createElement('img');
    img.className = 'cover__img';
    img.alt = '';
    img.loading = 'lazy';
    img.src = src;
    img.addEventListener('error', () => img.remove());  // the initials show through
    box.append(img);
    return box;
}

// --- Band logos -------------------------------------------------------------------
// A logo's file keeps transparent margins of its own, often more below than above:
// shown whole, the logo sat low or to one side. It is drawn on a canvas instead,
// cut to its visible ink and centred in the box (the ink is found once per file).
const LOGO_INK_ALPHA = 24;      // of 255: fainter pixels are margin
const LOGO_PAD = { x: 8, y: 6 };  // CSS px kept clear round the ink
const LOGO_BOX = { w: 112, h: 44 };  // styles.css .artist__art--logo
const LOGO_DARK = 70;           // mean luminance (of 255) under which a logo is drawn inverted
const logoInk = new Map();      // address -> Promise of { image, x, y, w, h }

function inkOfLogo(src) {
    if (!logoInk.has(src)) {
        logoInk.set(src, new Promise((resolve, reject) => {
            const image = new Image();
            image.addEventListener('load', () => {
                const w = image.naturalWidth;
                const h = image.naturalHeight;
                const scan = document.createElement('canvas');
                scan.width = w;
                scan.height = h;
                const context = scan.getContext('2d', { willReadFrequently: true });
                context.drawImage(image, 0, 0);
                const pixels = context.getImageData(0, 0, w, h).data;  // RGBA
                let left = w, right = -1, top = h, bottom = -1, light = 0, weight = 0;
                for (let y = 0; y < h; y++) {
                    for (let x = 0; x < w; x++) {
                        const i = (y * w + x) * 4;
                        if (pixels[i + 3] <= LOGO_INK_ALPHA) continue;
                        light += (0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2]) * pixels[i + 3];
                        weight += pixels[i + 3];
                        if (x < left) left = x;
                        if (x > right) right = x;
                        if (y < top) top = y;
                        if (y > bottom) bottom = y;
                    }
                }
                // A dark logo (made for light backgrounds) would vanish on the dark ground.
                const dark = weight > 0 && light / weight < LOGO_DARK;
                resolve(right < 0 ? { image, x: 0, y: 0, w, h, dark }
                    : { image, x: left, y: top, w: right - left + 1, h: bottom - top + 1, dark });
            });
            image.addEventListener('error', reject);
            image.src = src;
        }));
    }
    return logoInk.get(src);
}

// A canvas the size of its box, the logo's ink drawn in it as large as fits, centred.
function logoCanvas(src) {
    const canvas = document.createElement('canvas');
    canvas.className = 'artist__logo';
    inkOfLogo(src).then((ink) => {
        const box = canvas.parentElement;
        if (!box) return;
        const scale = window.devicePixelRatio || 1;
        const width = box.clientWidth || LOGO_BOX.w;  // a box not laid out yet: its CSS size
        const height = box.clientHeight || LOGO_BOX.h;
        canvas.width = Math.round(width * scale);
        canvas.height = Math.round(height * scale);
        const fit = Math.min((width - 2 * LOGO_PAD.x) / ink.w, (height - 2 * LOGO_PAD.y) / ink.h);
        const w = ink.w * fit;
        const h = ink.h * fit;
        const context = canvas.getContext('2d');
        context.imageSmoothingQuality = 'high';
        // Light for dark: inverted, its hues turned back, so a black logo reads white.
        if (ink.dark) context.filter = 'invert(1) hue-rotate(180deg)';
        context.drawImage(ink.image, ink.x, ink.y, ink.w, ink.h,
            ((width - w) / 2) * scale, ((height - h) / 2) * scale, w * scale, h * scale);
        canvas.classList.add('is-drawn');
    }).catch(() => {
        // No logo after all: the initials show, as for an artist without a picture.
        const box = canvas.parentElement;
        if (box) box.classList.remove('artist__art--logo');
        canvas.remove();
    });
    return canvas;
}

// --- A cover or an artist's picture, by hand (covers.py): only an image the user
// imports from this computer, cropped here; nothing is looked up online.
let pickFor = null;  // { kind: 'cover' | 'artist', ... } while the dialog is open

function openPicker(target, title) {
    pickFor = target;
    pickTitle.textContent = title;
    pickState.textContent = t('pick.import_only');
    pickGrid.replaceChildren();
    if (!pickDialog.open) pickDialog.showModal();
    return Promise.resolve();
}

function pickCover(song) {
    if (!song || !song.key) return Promise.resolve();
    return openPicker({ kind: 'cover', song }, t('pick.cover_title', { name: song.track || song.title || '' }));
}

function pickArtistPicture(group) {
    const aid = (group.songs.find(s => s.artistId) || {}).artistId;
    if (!aid) return Promise.resolve();
    return openPicker({ kind: 'artist', aid }, t('pick.artist_title', { name: group.name }));
}

// --- Importing a picture: a file from this computer, cropped in the dialog -------------
// The image is drawn on a canvas (no blob: address, which the page's CSP refuses) with a
// crop box over it: dragged inside to move, by a corner to resize; square for a cover or a
// photo, free for a logo (kept as a transparent PNG). The crop is sent as JPEG (PNG for a
// logo), at most CROP_OUT pixels on its long side, and kept for good like a pick.
const CROP_OUT = 1000;
const CROP_HANDLE = 12;  // px around a corner that grabs it
const crop = { image: null, box: null, view: null, drag: null };

function cropSquare() {
    return !(pickFor && pickFor.kind === 'artist' && $('cropLogo').checked);
}

async function startCrop(file) {
    if (!file || !/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 30 * 1024 * 1024) {
        pickState.textContent = t('crop.bad_file');
        return;
    }
    let image;
    try {
        image = await createImageBitmap(file);
    } catch {
        pickState.textContent = t('crop.bad_file');
        return;
    }
    crop.image = image;
    const side = Math.min(image.width, image.height);
    crop.box = { x: (image.width - side) / 2, y: (image.height - side) / 2, w: side, h: side };
    $('cropLogo').checked = false;
    $('cropLogoRow').hidden = !(pickFor && pickFor.kind === 'artist');
    pickGrid.hidden = true;
    pickState.hidden = true;
    $('cropView').hidden = false;
    drawCrop();
}

function stopCrop() {
    crop.image = null;
    $('cropView').hidden = true;
    pickGrid.hidden = false;
    pickState.hidden = false;
}

// The image fitted in the canvas: its scale and offset.
function cropView(canvas) {
    const width = canvas.clientWidth || 480;
    const height = Math.round(width * 0.7);
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    canvas.style.height = `${height}px`;
    const scale = Math.min(width / crop.image.width, height / crop.image.height);
    return { width, height, ratio, scale,
        x: (width - crop.image.width * scale) / 2, y: (height - crop.image.height * scale) / 2 };
}

function drawCrop() {
    const canvas = $('cropCanvas');
    if (!crop.image) return;
    const view = crop.view = cropView(canvas);
    const ctx = canvas.getContext('2d');
    ctx.setTransform(view.ratio, 0, 0, view.ratio, 0, 0);
    ctx.clearRect(0, 0, view.width, view.height);
    ctx.drawImage(crop.image, view.x, view.y, crop.image.width * view.scale, crop.image.height * view.scale);
    const b = crop.box;
    const bx = view.x + b.x * view.scale, by = view.y + b.y * view.scale;
    const bw = b.w * view.scale, bh = b.h * view.scale;
    const style = getComputedStyle(canvas);
    // Outside the box, darkened; the box, its thirds and its corners.
    ctx.fillStyle = style.getPropertyValue('--crop-shade').trim();
    ctx.beginPath();
    ctx.rect(0, 0, view.width, view.height);
    ctx.rect(bx, by, bw, bh);
    ctx.fill('evenodd');
    ctx.strokeStyle = style.getPropertyValue('--crop-line').trim();
    ctx.lineWidth = 2;
    ctx.strokeRect(bx, by, bw, bh);
    ctx.lineWidth = 1;
    ctx.globalAlpha = 0.5;
    for (const k of [1, 2]) {
        ctx.beginPath();
        ctx.moveTo(bx + bw * k / 3, by); ctx.lineTo(bx + bw * k / 3, by + bh);
        ctx.moveTo(bx, by + bh * k / 3); ctx.lineTo(bx + bw, by + bh * k / 3);
        ctx.stroke();
    }
    ctx.globalAlpha = 1;
    ctx.fillStyle = style.getPropertyValue('--crop-line').trim();
    for (const [cx, cy] of [[bx, by], [bx + bw, by], [bx, by + bh], [bx + bw, by + bh]]) ctx.fillRect(cx - 5, cy - 5, 10, 10);
}

// A pointer on the canvas, in image pixels.
function cropPoint(event) {
    const rect = $('cropCanvas').getBoundingClientRect();
    const v = crop.view;
    return { x: (event.clientX - rect.left - v.x) / v.scale, y: (event.clientY - rect.top - v.y) / v.scale };
}

function cropCorner(point) {
    const b = crop.box;
    const reach = CROP_HANDLE / crop.view.scale;
    const corners = { nw: [b.x, b.y], ne: [b.x + b.w, b.y], sw: [b.x, b.y + b.h], se: [b.x + b.w, b.y + b.h] };
    return Object.keys(corners).find(k => Math.abs(point.x - corners[k][0]) <= reach && Math.abs(point.y - corners[k][1]) <= reach) || null;
}

function moveCrop(point) {
    const d = crop.drag;
    const img = crop.image;
    const b = { ...d.box };
    if (d.corner === null) {
        b.x = Math.min(img.width - b.w, Math.max(0, d.box.x + point.x - d.from.x));
        b.y = Math.min(img.height - b.h, Math.max(0, d.box.y + point.y - d.from.y));
    } else {
        // The opposite corner stays; the dragged one follows (square when it must be).
        const fixedX = d.corner.includes('w') ? d.box.x + d.box.w : d.box.x;
        const fixedY = d.corner.includes('n') ? d.box.y + d.box.h : d.box.y;
        let w = Math.abs(point.x - fixedX);
        let h = Math.abs(point.y - fixedY);
        if (cropSquare()) w = h = Math.max(w, h);
        const maxW = d.corner.includes('w') ? fixedX : img.width - fixedX;
        const maxH = d.corner.includes('n') ? fixedY : img.height - fixedY;
        w = Math.max(16, Math.min(w, maxW));
        h = Math.max(16, Math.min(h, maxH));
        if (cropSquare()) w = h = Math.min(w, h);
        b.w = w;
        b.h = h;
        b.x = d.corner.includes('w') ? fixedX - w : fixedX;
        b.y = d.corner.includes('n') ? fixedY - h : fixedY;
    }
    crop.box = b;
    drawCrop();
}

async function saveCrop() {
    const target = pickFor;
    if (!crop.image || !target) return;
    const b = crop.box;
    const logo = target.kind === 'artist' && $('cropLogo').checked;
    const scale = Math.min(1, CROP_OUT / Math.max(b.w, b.h));
    const out = document.createElement('canvas');
    out.width = Math.max(1, Math.round(b.w * scale));
    out.height = Math.max(1, Math.round(b.h * scale));
    out.getContext('2d').drawImage(crop.image, b.x, b.y, b.w, b.h, 0, 0, out.width, out.height);
    const blob = await new Promise(resolve => out.toBlob(resolve, logo ? 'image/png' : 'image/jpeg', 0.92));
    if (!blob) return;
    const form = new FormData();
    form.append('image', blob, logo ? 'picture.png' : 'picture.jpg');
    if (logo) form.append('logo', '1');
    const address = target.kind === 'cover'
        ? `/api/library/${encodeURIComponent(target.song.key)}/cover/upload`
        : `/api/artists/${encodeURIComponent(target.aid)}/upload`;
    $('cropSave').disabled = true;
    try {
        const response = await postApi(address, { body: form });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(serverText(data, 'server.unexpected'));
        if (target.kind === 'cover') {
            target.song.cover = true;
            target.song.coverVersion = Date.now();
        } else {
            const version = Number.isSafeInteger(data.artist_version) ? data.artist_version : Date.now();
            for (const song of songs) {
                if (song.artistId !== target.aid) continue;
                song.artistPicture = true;
                song.artistLogo = data.artist_logo === true;
                song.artistVersion = version;
            }
        }
    } catch (error) {
        $('cropSave').disabled = false;
        stopCrop();
        pickState.textContent = error.message || t('pick.failed');
        return;
    }
    $('cropSave').disabled = false;
    stopCrop();
    pickDialog.close();
    sideCoverShown = null;
    renderSongs();
    renderSideCover();
}

function initCrop() {
    $('pickImport').addEventListener('click', () => $('pickFile').click());
    $('pickFile').addEventListener('change', () => {
        startCrop($('pickFile').files[0]);
        $('pickFile').value = '';
    });
    $('cropBack').addEventListener('click', stopCrop);
    $('cropSave').addEventListener('click', saveCrop);
    $('cropLogo').addEventListener('change', () => {
        // A logo is kept whole by default; a photo goes back to a centred square.
        const img = crop.image;
        if (!img) return;
        if (!cropSquare()) crop.box = { x: 0, y: 0, w: img.width, h: img.height };
        else {
            const side = Math.min(img.width, img.height);
            crop.box = { x: (img.width - side) / 2, y: (img.height - side) / 2, w: side, h: side };
        }
        drawCrop();
    });
    const canvas = $('cropCanvas');
    canvas.addEventListener('pointerdown', (event) => {
        if (!crop.image) return;
        const point = cropPoint(event);
        const corner = cropCorner(point);
        const b = crop.box;
        const inside = point.x >= b.x && point.x <= b.x + b.w && point.y >= b.y && point.y <= b.y + b.h;
        if (!corner && !inside) return;
        crop.drag = { corner, from: point, box: { ...b } };
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', (event) => {
        if (!crop.image) return;
        const point = cropPoint(event);
        if (crop.drag) moveCrop(point);
        else {
            const corner = cropCorner(point);
            canvas.style.cursor = corner ? (corner === 'nw' || corner === 'se' ? 'nwse-resize' : 'nesw-resize') : 'move';
        }
    });
    const stop = () => { crop.drag = null; };
    canvas.addEventListener('pointerup', stop);
    canvas.addEventListener('pointercancel', stop);
    pickDialog.addEventListener('close', stopCrop);
}

function initPicker() {
    initCrop();
    pickClose.addEventListener('click', () => pickDialog.close());
    pickDialog.addEventListener('click', (event) => {
        if (event.target === pickDialog && !dialogJustDragged(pickDialog)) pickDialog.close();
    });
    pickDialog.addEventListener('close', () => {
        pickFor = null;
        pickGrid.replaceChildren();
    });
    draggableDialog(pickDialog, pickDialog.querySelector('.prefs__head'));
    // The CD case under the library: a right click picks the loaded song's cover.
    sideCover.addEventListener('contextmenu', (event) => {
        event.preventDefault();
        const song = songs.find(s => s.key !== null && s.key === player.key);
        if (song) pickCover(song);
    });
}

// The loaded song's cover, in a CD case under the library. Rebuilt only
// when the song, its cover or its name changes (renderPlayer runs often).
let sideCoverShown = null;

function renderSideCover() {
    renderClipTitle();
    const song = player.key === null ? null : songs.find(s => s.key === player.key);
    const shown = song ? [song.key, song.cover, song.artist, song.track, song.title].join('|') : null;
    if (shown === sideCoverShown) return;
    sideCoverShown = shown;
    sideCover.hidden = song === null || song === undefined;
    if (sideCover.hidden) {
        sideCoverArt.replaceChildren();
        sideCoverCaption.replaceChildren();
        return;
    }
    sideCoverArt.replaceChildren(coverArt(song, 'side'));
    const caption = [];
    if (song.artist) caption.push(createElement('span', 'cd__artist', song.artist));
    caption.push(createElement('span', 'cd__track', song.track || song.title || ''));
    sideCoverCaption.replaceChildren(...caption);
}

// The song loaded, named across its waveform: artist · track in tall see-through
// capitals (styles.css .clip__title); else the title the server gave it.
let clipTitleShown = null;

function renderClipTitle() {
    const song = player.key === null ? null : songs.find(s => s.key === player.key);
    const artist = song ? (song.artist || '') : '';
    const track = song ? (song.track || song.title || '') : (player.key === null ? '' : player.title);
    const shown = artist + '\n' + track;
    if (shown === clipTitleShown) return;
    clipTitleShown = shown;
    // One line: the artist, then the track.
    const parts = [];
    if (artist) parts.push(createElement('span', 'clip__artist', artist));
    if (artist && track) parts.push(createElement('span', 'clip__dot', '·'));
    if (track) parts.push(createElement('span', 'clip__track', track));
    playerTitle.replaceChildren(...parts);
    playerTitle.title = [artist, track].filter(Boolean).join(' — ');
}

// ▶: with settings per song, the console switches to that song's settings,
// so what plays is what will be exported. Played from the library, not the list.
function listenTo(song) {
    playlist.at = -1;
    if (perSong) editSong(song);
    else openPreview(song.key);
    renderPlaylist();
}

// --- Playlist -------------------------------------------------------------------------
//
// Songs dragged from the library (a ticked one brings every ticked one) or
// added from the menu or "+ Agregar", played one after another: when a song ends,
// the next opens and plays. Reordered by dragging; kept per browser (keys only,
// checked on read), with the name of the saved list it is, if any.

const PLAYLIST_KEY = 'stem_remover.playlist';
const PLAYLIST_NAME_KEY = 'stem_remover.playlist_name';
const PLAYLIST_MAX = 200;
const PLAYLIST_SONGS = 'application/x-stem-keys';     // a drag from the library: JSON list of keys
const PLAYLIST_ROW = 'application/x-stem-playlist';   // a drag inside the list: its index
const CACHE_KEY = /^[fy][0-9a-f]{64}$/;
// at: the index playing from the list, -1 none; dirty: changed since saved (renderSavedLists)
const playlist = { keys: [], at: -1, loaded: false, name: null, dirty: false, after: 0 };  // after: s left past `at`

function loadPlaylist() {
    const stored = readStored(localStorage, PLAYLIST_KEY);
    playlist.keys = Array.isArray(stored)
        ? stored.filter(k => typeof k === 'string' && CACHE_KEY.test(k)).slice(0, PLAYLIST_MAX) : [];
    const name = cleanListName(readStored(localStorage, PLAYLIST_NAME_KEY));
    playlist.name = name && savedLists().some(l => l.name === name) ? name : null;
    playlist.loaded = true;
}

function savePlaylist() {
    try {
        localStorage.setItem(PLAYLIST_KEY, JSON.stringify(playlist.keys));
        localStorage.setItem(PLAYLIST_NAME_KEY, JSON.stringify(playlist.name));
    } catch {
        // Not kept: the list lasts until the page is left.
    }
}

// The list's songs still in the library, in order (a deleted song drops out).
function playlistSongs() {
    return playlist.keys.map(k => songs.find(s => s.key === k)).filter(Boolean);
}

// Put `keys` at `index` (the end by default); a song already listed moves there.
function addToPlaylist(keys, index = playlist.keys.length) {
    const adding = [...new Set(keys)].filter(k => CACHE_KEY.test(k) && songs.some(s => s.key === k));
    if (!adding.length) return;
    const playingKey = playlist.at >= 0 ? playlist.keys[playlist.at] : null;
    let at = index;
    const kept = [];
    playlist.keys.forEach((k, i) => {
        if (adding.includes(k)) {
            if (i < index) at--;
        } else {
            kept.push(k);
        }
    });
    kept.splice(Math.max(0, Math.min(at, kept.length)), 0, ...adding);
    playlist.keys = kept.slice(0, PLAYLIST_MAX);
    playlist.at = playingKey ? playlist.keys.indexOf(playingKey) : -1;
    savePlaylist();
    renderPlaylist();
}

function removeFromPlaylist(index) {
    if (index === playlist.at) playlist.at = -1;
    else if (index < playlist.at) playlist.at--;
    playlist.keys.splice(index, 1);
    savePlaylist();
    renderPlaylist();
}

function clearPlaylist() {
    playlist.keys = [];
    playlist.at = -1;
    savePlaylist();
    renderPlaylist();
}

// With settings per song, a song played from the list plays with its own (as ▶ in the library).
function playFromPlaylist(index) {
    // A song that left the library is passed over: Play, with the list's first
    // one gone, once did nothing at all while its button stayed enabled.
    while (index < playlist.keys.length && !songs.some(s => s.key === playlist.keys[index])) index++;
    const key = playlist.keys[index];
    const song = key ? songs.find(s => s.key === key) : null;
    if (!song) return;
    playlist.at = index;
    if (perSong) editSong(song);
    else openPreview(key);
    renderPlaylist();
}

// --- Saved playlists ----------------------------------------------------------------
// Named lists, kept in this browser (as the playlist itself). Each song keeps its own
// settings, as settings per song hold them (console, key, tempo) and its COMP; loading
// a list puts them back and turns settings per song on, so each plays as it was saved.

const PLAYLISTS_KEY = 'stem_remover.playlists';
const PLAYLISTS_VERSION = 1;
const PLAYLISTS_MAX = 50;
const LIST_NAME_MAX = 60;

function cleanListName(name) {
    if (typeof name !== 'string') return null;
    const plain = name.replace(/[\u0000-\u001f\u007f]/g, '').trim().slice(0, LIST_NAME_MAX);
    return plain || null;
}

// The master's inserts kept per song (compressor.js: EQ and COMP), each saved in a list
// under its `listField`.
const songMasterUnits = () => MASTER_INSERTS.filter(unit => unit.perSong);
const plainObject = value => (value && typeof value === 'object' && !Array.isArray(value) ? value : null);

// The saved lists, cleaned (never trusted): [{ name, songs: [{ key, settings, comp, eq, strips }] }];
// `strips` is the song's strip inserts (compressor.js), null in lists saved before them.
function savedLists() {
    const stored = readStored(localStorage, PLAYLISTS_KEY);
    if (!stored || stored.v !== PLAYLISTS_VERSION || !Array.isArray(stored.lists)) return [];
    const lists = [];
    for (const list of stored.lists) {
        const name = list && cleanListName(list.name);
        if (!name || lists.some(l => l.name === name) || !Array.isArray(list.songs)) continue;
        const entries = list.songs.filter(e => e && typeof e.key === 'string' && CACHE_KEY.test(e.key))
            .slice(0, PLAYLIST_MAX)
            .map(e => ({ key: e.key, settings: cleanSettings(e.settings),
                comp: plainObject(e.comp), eq: plainObject(e.eq),
                strips: e.strips && typeof e.strips === 'object' && !Array.isArray(e.strips) ? cleanStrips(e.strips) : null }));
        lists.push({ name, songs: entries });
        if (lists.length >= PLAYLISTS_MAX) break;
    }
    return lists;
}

function storeLists(lists) {
    try {
        localStorage.setItem(PLAYLISTS_KEY, JSON.stringify({ v: PLAYLISTS_VERSION, lists }));
        return true;
    } catch {
        return false;
    }
}

// The list as it is now, each song with its settings (own ones only while settings per song
// are on); the song being edited with the console's, which it keeps until it is left.
function currentListEntries() {
    return playlist.keys.map((key) => {
        const song = songs.find(s => s.key === key);
        const own = song && song.id === editing ? snapshot() : song && song.settings;
        const settings = song && perSong && own ? cleanSettings(own) : null;
        const entry = { key, settings, strips: songStrips(key) || {} };
        for (const unit of songMasterUnits()) entry[unit.listField] = songUnitSettings(unit, key);
        return entry;
    });
}

// An entry as one text, both sides cleaned alike, so a list read back compares equal to the
// one saved (muted in any order, strips missing or empty, COMP as loading would put it back).
function listEntryText(entry) {
    const settings = entry.settings ? cleanSettings(entry.settings) : null;
    if (settings) settings.muted = [...settings.muted].sort();
    const units = songMasterUnits().map((unit) => {
        const kept = plainObject(entry[unit.listField]);
        return kept ? { ...cleanUnit(unit, kept), bypass: kept.bypass !== false } : null;
    });
    const strips = cleanStrips(entry.strips);
    return JSON.stringify([entry.key, settings, units, Object.keys(strips).length ? strips : null]);
}

// Has the list shown changed since it was saved (songs, their order, their settings)?
// A new list counts as changed once it holds a song. A song that left the library is
// passed over: it can't be compared, and its saved entry is kept as it was.
function listDirty() {
    const saved = playlist.name === null ? null : savedLists().find(l => l.name === playlist.name);
    if (!saved) return playlist.keys.length > 0;
    if (saved.songs.length !== playlist.keys.length || saved.songs.some((e, i) => e.key !== playlist.keys[i])) return true;
    return currentListEntries().some((entry, i) => songs.some(s => s.key === entry.key)
        && listEntryText(entry) !== listEntryText(saved.songs[i]));
}

function askListName(start) {
    const answer = window.prompt(t('playlist.save_prompt'), start);
    return answer === null ? null : cleanListName(answer);
}

// Store the list shown under `name`, replacing a list of that name (asked first when
// `ask`). Songs that left the library keep their saved entries. True when stored.
function storeCurrentList(name, ask) {
    const lists = savedLists();
    const at = lists.findIndex(l => l.name === name);
    if (at >= 0 && ask && !window.confirm(t('playlist.replace_confirm', { name }))) return false;
    if (at < 0 && lists.length >= PLAYLISTS_MAX) {
        window.alert(t('playlist.too_many', { n: PLAYLISTS_MAX }));
        return false;
    }
    const before = at >= 0 ? lists[at].songs : [];
    const entries = currentListEntries().map(entry => (songs.some(s => s.key === entry.key)
        ? entry : before.find(e => e.key === entry.key) || entry));
    const list = { name, songs: entries };
    if (at >= 0) lists[at] = list;
    else lists.push(list);
    if (!storeLists(lists)) {
        window.alert(t('playlist.save_failed'));
        return false;
    }
    playlist.name = name;
    savePlaylist();
    renderPlaylist();
    return true;
}

// "Guardar": onto the list shown; a new list asks for its name first. True when saved.
function saveList() {
    if (playlist.name !== null) return storeCurrentList(playlist.name, false);
    if (!playlist.keys.length) return false;
    const name = askListName('');
    return name !== null && storeCurrentList(name, true);
}

// "Guardar como…" (the lists' window): a copy under another name, which becomes the one shown.
function saveListCopy() {
    if (!playlist.keys.length) return;
    const name = askListName(playlist.name ? t('playlist.copy_name', { name: playlist.name }) : '');
    if (name !== null && storeCurrentList(name, true)) renderListsManager();
}

// Put a saved list on show: its songs, each with the settings it was saved with.
function loadSavedList(name) {
    const list = savedLists().find(l => l.name === name);
    if (!list) return;
    applyListSettings(list);
    playlist.keys = list.songs.map(e => e.key);
    playlist.at = -1;
    playlist.name = list.name;
    savePlaylist();
    renderSongs();
    renderPlaylist();
}

// Each song of a saved list back to the settings it was saved with (loading it, or its
// changes discarded).
function applyListSettings(list) {
    if (editing !== null) editGlobal();
    let own = false;
    for (const entry of list.songs) {
        const song = songs.find(s => s.key === entry.key);
        if (!song) continue;  // left the library meanwhile
        if (entry.settings) {
            song.settings = entry.settings;
            own = true;
        }
        for (const unit of songMasterUnits()) {
            const kept = entry[unit.listField];
            if (kept) rememberSongUnit(unit, entry.key, { ...cleanUnit(unit, kept), bypass: kept.bypass !== false });
        }
        if (entry.strips) rememberSongStrips(entry.key, entry.strips);
    }
    if (player.key !== null && list.songs.some(e => e.key === player.key && (e.comp || e.eq || e.strips))) insertsForSong(player.key);
    if (own) setPerSong(true);
}

function startNewList() {
    playlist.name = null;
    clearPlaylist();
}

// Save, discard or stay: the three answers when the list shown has changes and another is picked.
function askListChanges() {
    return new Promise((resolve) => {
        listChangesText.textContent = playlist.name === null
            ? t('playlist.changes_new') : t('playlist.changes_named', { name: playlist.name });
        listChangesDialog.returnValue = '';
        listChangesDialog.addEventListener('close', () => resolve(listChangesDialog.returnValue || 'cancel'), { once: true });
        listChangesDialog.showModal();
    });
}

// The picker: a saved list's name, or null for a new, empty list. Changes not saved are
// asked about first (saved, dropped, or the switch called off).
let listSwitching = false;
async function switchList(target) {
    const same = target === playlist.name && (target !== null || playlist.keys.length === 0);
    if (same || listSwitching) {
        renderPlaylist();
        return;
    }
    listSwitching = true;
    try {
        if (listDirty()) {
            const answer = await askListChanges();
            if (answer === 'cancel' || (answer === 'save' && !saveList())) {
                renderPlaylist();  // the picker goes back to the list shown
                return;
            }
            const saved = answer === 'discard' && savedLists().find(l => l.name === playlist.name);
            if (saved) {
                applyListSettings(saved);
                renderSongs();
            }
        }
        if (target === null) startNewList();
        else loadSavedList(target);
    } finally {
        listSwitching = false;
    }
}

// --- The lists' window: rename, delete, save a copy -----------------------------------

function renameSavedList(name) {
    const answer = window.prompt(t('playlist.rename_prompt'), name);
    const next = answer === null ? null : cleanListName(answer);
    if (next === null || next === name) return;
    const lists = savedLists();
    if (lists.some(l => l.name === next)) {
        window.alert(t('playlist.name_taken', { name: next }));
        return;
    }
    const list = lists.find(l => l.name === name);
    if (!list) return;
    list.name = next;
    if (!storeLists(lists)) return;
    if (playlist.name === name) {
        playlist.name = next;
        savePlaylist();
    }
    renderPlaylist();
    renderListsManager();
}

function deleteSavedList(name) {
    if (!window.confirm(t('playlist.delete_confirm', { name }))) return;
    if (!storeLists(savedLists().filter(l => l.name !== name))) return;
    if (playlist.name === name) {
        playlist.name = null;  // its songs stay on show, as a new list not saved
        savePlaylist();
    }
    renderPlaylist();
    renderListsManager();
}

function renderListsManager() {
    const lists = savedLists();
    listsEmpty.hidden = lists.length > 0;
    listsSaveCopy.disabled = playlist.keys.length === 0;
    listsRows.replaceChildren(...lists.map((list) => {
        const row = createElement('li', 'backup__row');
        const info = createElement('div', 'backup__info');
        info.append(createElement('span', 'backup__name', list.name),
            createElement('span', 'backup__summary', t('playlist.songs_count', { n: list.songs.length })));
        if (list.name === playlist.name) info.append(createElement('span', 'backup__own', t('playlist.shown')));
        const buttons = createElement('div', 'backup__buttons');
        const rename = createElement('button', 'btn btn--small', t('playlist.rename'));
        rename.type = 'button';
        rename.addEventListener('click', () => renameSavedList(list.name));
        const remove = createElement('button', 'btn btn--small', t('playlist.delete'));
        remove.type = 'button';
        remove.addEventListener('click', () => deleteSavedList(list.name));
        buttons.append(rename, remove);
        row.append(info, buttons);
        return row;
    }));
}

function openListsManager() {
    renderListsManager();
    if (!listsDialog.open) listsDialog.showModal();
}

// "+ Agregar": the library's selected songs, at the end.
function addSelectedToPlaylist() {
    addToPlaylist(shownSeparated().filter(s => s.checked).map(s => s.key));
}

// The picker (the saved lists, and a new one) and Guardar, lit while there are changes.
// Settings change elsewhere (the console, the inserts), so this is also drawn again a
// moment after they are kept (`renderListStateSoon`).
const NEW_LIST = '\u0000new';  // the picker's value for a new list: no name can be it
function renderSavedLists() {
    const lists = savedLists();
    const dirty = listDirty();
    playlist.dirty = dirty;
    const shown = playlist.name !== null && lists.some(l => l.name === playlist.name) ? playlist.name : null;
    const options = lists.map((list) => {
        const option = document.createElement('option');
        option.value = list.name;
        option.textContent = list.name === shown && dirty ? `${list.name} •` : list.name;
        return option;
    });
    const fresh = document.createElement('option');
    fresh.value = NEW_LIST;
    fresh.textContent = shown === null && playlist.keys.length ? t('playlist.unsaved') : t('playlist.new_list');
    if (shown === null) options.unshift(fresh);
    else options.push(fresh);
    playlistPick.replaceChildren(...options);
    playlistPick.value = shown === null ? NEW_LIST : shown;
    playlistSave.disabled = !dirty;
    playlistSave.classList.toggle('btn--primary', dirty);
    playlistSave.title = t(dirty ? 'playlist.save_dirty_title' : 'playlist.save_title');
    playlistAdd.disabled = checkedSongs().length === 0;
}

let listStateTimer = null;
function renderListStateSoon() {
    clearTimeout(listStateTimer);
    listStateTimer = setTimeout(() => {
        if (playlist.loaded) renderSavedLists();
    }, 300);
}

// The index of the list's next song still in the library, when the song
// loaded came from the list; -1 otherwise.
function nextInPlaylist() {
    if (playlist.at < 0 || playlist.keys[playlist.at] !== player.key) return -1;
    let next = playlist.at + 1;
    while (next < playlist.keys.length && !songs.some(s => s.key === playlist.keys[next])) next++;
    return next < playlist.keys.length ? next : -1;
}

// A song played to its end: the list's next one, if this one came from it.
function songEnded() {
    if (playlist.at < 0 || playlist.keys[playlist.at] !== player.key || player.looping) return;
    const next = nextInPlaylist();
    if (next >= 0) {
        playFromPlaylist(next);
    } else {
        playlist.at = -1;
        renderPlaylist();
    }
}

// ⏭ (or N): the list's next song when this one came from it; else this
// song ends here, as if it had played out (stopped, back at the start).
function nextSong() {
    if (!player.buffers) return;
    const next = nextInPlaylist();
    if (next >= 0) {
        playFromPlaylist(next);
        return;
    }
    stopSources();
    player.playing = false;
    player.offset = 0;
    clearMeters();
    if (playlist.at >= 0 && playlist.keys[playlist.at] === player.key) playlist.at = -1;
    renderPlayer();
    renderPosition();
    renderPlaylist();
}

// The index of the list's previous song still in the library, when the song
// loaded came from the list; -1 when there is none.
function previousInPlaylist() {
    if (playlist.at < 0 || playlist.keys[playlist.at] !== player.key) return -1;
    let previous = playlist.at - 1;
    while (previous >= 0 && !songs.some(s => s.key === playlist.keys[previous])) previous--;
    return previous;
}

// ⏮ (or Home): within the first second, the list's previous song (on the
// list's first song, or outside a list, the music stops); after it, the song
// starts again (at the stretch marked, if one is).
const PREVIOUS_WITHIN_SECONDS = 1;
function previousSong() {
    if (!player.buffers) return;
    if (currentPosition() >= PREVIOUS_WITHIN_SECONDS) {
        seek(player.loop ? player.loop.start : 0);
        return;
    }
    const previous = previousInPlaylist();
    if (previous >= 0) {
        playFromPlaylist(previous);
        return;
    }
    stopSources();
    player.playing = false;
    player.offset = 0;
    clearMeters();
    renderPlayer();
    renderPosition();
}

// What a drop carries: the library's keys, or a row of the list moved.
function droppedKeys(event) {
    try {
        const keys = JSON.parse(event.dataTransfer.getData(PLAYLIST_SONGS) || '[]');
        return Array.isArray(keys) ? keys.filter(k => typeof k === 'string' && CACHE_KEY.test(k)) : [];
    } catch {
        return [];
    }
}

function acceptsDrop(event) {
    const types = [...(event.dataTransfer ? event.dataTransfer.types : [])];
    return types.includes(PLAYLIST_SONGS) || types.includes(PLAYLIST_ROW);
}

function dropOnPlaylist(event, index) {
    event.preventDefault();
    playlistBox.classList.remove('is-target');
    const row = event.dataTransfer.getData(PLAYLIST_ROW);
    if (/^\d{1,3}$/.test(row)) {
        const from = Number(row);
        const key = playlist.keys[from];
        if (key) addToPlaylist([key], index);
        return;
    }
    addToPlaylist(droppedKeys(event), index);
}

// The library's row being dragged: it, or every ticked song if it is ticked.
function dragFromLibrary(event, song) {
    const keys = song.checked ? shownSeparated().filter(s => s.checked).map(s => s.key) : [song.key];
    event.dataTransfer.setData(PLAYLIST_SONGS, JSON.stringify(keys));
    event.dataTransfer.effectAllowed = 'copyMove';
}

function initPlaylist() {
    playlistBox.addEventListener('dragover', (event) => {
        if (!acceptsDrop(event)) return;
        event.preventDefault();
        playlistBox.classList.add('is-target');
    });
    playlistBox.addEventListener('dragleave', (event) => {
        if (!playlistBox.contains(event.relatedTarget)) playlistBox.classList.remove('is-target');
    });
    playlistBox.addEventListener('drop', (event) => {
        if (acceptsDrop(event)) dropOnPlaylist(event, playlist.keys.length);
    });
    playlistPlay.addEventListener('click', () => playFromPlaylist(Math.max(0, playlist.at)));
    playlistAdd.addEventListener('click', addSelectedToPlaylist);
    playlistSave.addEventListener('click', saveList);
    playlistManage.addEventListener('click', openListsManager);
    playlistPick.addEventListener('change', () => {
        switchList(playlistPick.value === NEW_LIST ? null : playlistPick.value);
    });
    listsSaveCopy.addEventListener('click', saveListCopy);
    listsClose.addEventListener('click', () => listsDialog.close());
    listsDialog.addEventListener('click', (event) => {
        if (event.target === listsDialog) listsDialog.close();
    });
    initPlaylistWindow();
}

function renderPlaylist() {
    if (!playlist.loaded) loadPlaylist();
    const listed = playlistSongs();
    playlistCount.textContent = String(listed.length);
    playlistPlay.disabled = listed.length === 0;
    renderSavedLists();
    playlistEmpty.hidden = listed.length > 0;
    playlistRows.replaceChildren(...playlist.keys.map((key, index) => {
        const song = songs.find(s => s.key === key);
        if (!song) return null;
        const row = createElement('li', 'playlist__row');
        const playing = index === playlist.at && player.key === key;
        row.classList.toggle('is-playing', playing);
        if (playing) row.setAttribute('aria-current', 'true');
        row.dataset.index = String(index);
        row.tabIndex = 0;  // Alt + ↑ ↓ move it, Enter plays from it, Delete takes it out
        row.addEventListener('keydown', event => onPlaylistRowKey(event, index));
        row.draggable = true;
        row.addEventListener('dragstart', (event) => {
            event.dataTransfer.setData(PLAYLIST_ROW, String(index));
            event.dataTransfer.effectAllowed = 'move';
        });
        row.addEventListener('dragover', (event) => {
            if (!acceptsDrop(event)) return;
            event.preventDefault();
            event.stopPropagation();
            row.classList.add('is-before');
        });
        row.addEventListener('dragleave', () => row.classList.remove('is-before'));
        row.addEventListener('drop', (event) => {
            if (!acceptsDrop(event)) return;
            event.stopPropagation();
            row.classList.remove('is-before');
            dropOnPlaylist(event, index);
        });
        row.addEventListener('dblclick', () => playFromPlaylist(index));
        // One line a song (more of them on screen): number, name, artist, length.
        // The number gives way to a grip under the pointer: the row can be dragged.
        const number = createElement('span', 'playlist__index');
        number.append(createElement('span', 'playlist__number', playing ? '▶' : String(index + 1)),
            createElement('span', 'playlist__grip', '⋮⋮'));
        const info = createElement('span', 'playlist__info');
        info.append(createElement('span', 'playlist__track', song.track || song.title),
            createElement('span', 'playlist__artist', song.artist || ''));
        const length = createElement('span', 'playlist__length', song.duration ? formatTime(song.duration) : '');
        const remove = createElement('button', 'url-remove');
        remove.type = 'button';
        remove.setAttribute('aria-label', t('playlist.remove', { label: song.track || song.title }));
        remove.append(removeIcon());
        remove.addEventListener('click', () => removeFromPlaylist(index));
        row.title = t('playlist.play_song', { label: song.track || song.title });  // a double click plays it
        row.append(number, info, length, remove);
        return row;
    }).filter(Boolean));
    playlist.after = secondsAfter(playlist.at);
    renderPlaylistTotal();
    playlistWindow.nowKey = undefined;  // names may have changed: the song playing is drawn again
    renderPlaylistNow();
}

// --- Totals, and the rows from the keyboard ---------------------------------------------
// Under the rows: how many songs and how long (lengths at 100 %), and while the list plays
// from one of them, what is left of it (redrawn as the song moves, only when the text changes).
function secondsAfter(index) {
    if (index < 0) return 0;
    let total = 0;
    for (const key of playlist.keys.slice(index + 1)) {
        const song = songs.find(s => s.key === key);
        if (song && song.duration) total += song.duration;
    }
    return total;
}

function renderPlaylistTotal(position = null) {
    const listed = playlistSongs();
    const total = listed.reduce((sum, song) => sum + (song.duration || 0), 0);
    let text = t('playlist.total', { n: listed.length, time: formatTime(total) });
    if (playlist.at >= 0 && playlist.keys[playlist.at] === player.key && player.buffers && player.duration) {
        const left = Math.max(0, player.duration - (position ?? heardPosition())) + playlist.after;
        text += ' · ' + t('playlist.left', { time: formatTime(left) });
    }
    playlistCount.hidden = listed.length === 0;
    if (playlistCount.textContent !== text) playlistCount.textContent = text;
}

// A row moved one place up or down (Alt + ↑ ↓), keeping the focus on it.
function movePlaylistRow(index, step) {
    const target = index + step;
    if (target < 0 || target >= playlist.keys.length) return;
    addToPlaylist([playlist.keys[index]], step > 0 ? target + 1 : target);
    const row = playlistRows.querySelector(`[data-index="${target}"]`);
    if (row) row.focus();
}

function onPlaylistRowKey(event, index) {
    if (event.target !== event.currentTarget) return;  // its ✕ takes its own keys
    if (event.altKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
        movePlaylistRow(index, event.key === 'ArrowUp' ? -1 : 1);
    } else if (!event.altKey && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
        const rows = [...playlistRows.children];
        const next = rows[rows.indexOf(event.currentTarget) + (event.key === 'ArrowUp' ? -1 : 1)];
        if (next) next.focus();
    } else if (event.key === 'Enter') {
        playFromPlaylist(index);
    } else if (event.key === 'Delete') {
        removeFromPlaylist(index);
        const row = playlistRows.querySelector(`[data-index="${index}"]`) || playlistRows.lastElementChild;
        if (row) row.focus();
    } else {
        return;
    }
    event.preventDefault();  // and the page's own shortcuts (arrows: bars) stay out of it
    event.stopPropagation();
}

// --- The divider (docked) ---------------------------------------------------------------
// Dragged (or ↑ ↓ on it) it gives the rows a height of their own, between a couple of
// rows and most of the window; a double click goes back to the default (its content, up
// to a third of the window). Kept with the window's place.
const PLAYLIST_ROWS_MIN = 56;
const PLAYLIST_ROWS_STEP = 26;   // one row
function rowsHeightLimit() {
    return Math.max(PLAYLIST_ROWS_MIN, Math.round(window.innerHeight * 0.75));
}

function setPlaylistRowsHeight(height, keep = true) {
    playlistWindow.rows = height === null ? null
        : Math.round(Math.min(rowsHeightLimit(), Math.max(PLAYLIST_ROWS_MIN, height)));
    if (playlistWindow.rows === null) playlistBox.style.removeProperty('--playlist-rows');
    else playlistBox.style.setProperty('--playlist-rows', `${playlistWindow.rows}px`);
    playlistBox.classList.toggle('has-rows-height', playlistWindow.rows !== null);
    if (keep) savePlaylistWindow();
}

function initPlaylistSplit() {
    playlistSplit.addEventListener('pointerdown', (event) => {
        if (playlistWindow.floating || event.button !== 0) return;
        event.preventDefault();
        const start = { y: event.clientY, height: playlistRows.offsetHeight };
        playlistSplit.classList.add('is-dragging');
        const move = moved => setPlaylistRowsHeight(start.height + moved.clientY - start.y, false);
        const stop = () => {
            window.removeEventListener('pointermove', move);
            window.removeEventListener('pointerup', stop);
            playlistSplit.classList.remove('is-dragging');
            savePlaylistWindow();
        };
        window.addEventListener('pointermove', move);
        window.addEventListener('pointerup', stop);
    });
    playlistSplit.addEventListener('dblclick', () => setPlaylistRowsHeight(null));
    playlistSplit.addEventListener('keydown', (event) => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
        event.preventDefault();
        event.stopPropagation();
        const step = event.key === 'ArrowUp' ? -PLAYLIST_ROWS_STEP : PLAYLIST_ROWS_STEP;
        setPlaylistRowsHeight((playlistWindow.rows ?? playlistRows.offsetHeight) + step);
    });
}

// --- Floating playlist ------------------------------------------------------------------
// The playlist's section can leave the songs' column and float over the page like an
// insert's window: dragged by its head, resized by its corner, with the song playing, where
// it is (a click on the bar goes there) and a transport of its own. It is the same section
// moved, so its rows, drops and buttons keep working. Where it sits is kept in this browser
// (cleaned on read); its dock button takes it back, so it is always in one place or the other.
const PLAYLIST_WINDOW_KEY = 'stem_remover.playlist_window';
const PLAYLIST_WINDOW_SIZE = { width: 360, minWidth: 280, minHeight: 240 };
const PLAYLIST_WINDOW_EDGE = 16;      // px kept free around a window placed for the first time
const playlistWindow = {
    floating: false, left: null, top: null, width: null, height: null, rows: null,  // rows: the divider's height
    nowKey: undefined, saveTimer: null, waveFor: null, partAt: -1,
};

function loadPlaylistWindow() {
    const stored = readStored(localStorage, PLAYLIST_WINDOW_KEY);
    if (!stored || typeof stored !== 'object' || Array.isArray(stored)) return;
    playlistWindow.floating = stored.floating === true;
    for (const name of ['left', 'top', 'width', 'height', 'rows']) {
        const value = stored[name];
        playlistWindow[name] = Number.isFinite(value) && value >= 0 && value <= 20000 ? Math.round(value) : null;
    }
}

function savePlaylistWindow() {
    const { floating, left, top, width, height, rows } = playlistWindow;
    try {
        localStorage.setItem(PLAYLIST_WINDOW_KEY, JSON.stringify({ floating, left, top, width, height, rows }));
    } catch {
        // storage full or blocked: it stays where it is until the page reloads
    }
}

// Puts the window where it was, kept on the page (its head at least on screen).
function placePlaylistWindow() {
    const view = { width: window.innerWidth, height: window.innerHeight };
    const width = Math.max(PLAYLIST_WINDOW_SIZE.minWidth,
        Math.min(playlistWindow.width ?? PLAYLIST_WINDOW_SIZE.width, view.width - PLAYLIST_WINDOW_EDGE));
    const height = Math.max(PLAYLIST_WINDOW_SIZE.minHeight,
        Math.min(playlistWindow.height ?? Math.round(view.height * 0.7), view.height - PLAYLIST_WINDOW_EDGE));
    const left = Math.min(Math.max(0, playlistWindow.left ?? view.width - width - PLAYLIST_WINDOW_EDGE * 2),
        Math.max(0, view.width - 80));
    const top = Math.min(Math.max(0, playlistWindow.top ?? 72), Math.max(0, view.height - 40));
    Object.assign(playlistBox.style, { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` });
}

function setPlaylistFloating(floating) {
    playlistWindow.floating = floating;
    if (floating) {
        document.body.append(playlistBox);
        placePlaylistWindow();
    } else {
        libraryHead.before(playlistBox);  // back atop the songs' column
        for (const name of ['left', 'top', 'width', 'height']) playlistBox.style.removeProperty(name);
    }
    playlistBox.classList.toggle('is-floating', floating);
    playlistFloat.setAttribute('aria-pressed', String(floating));
    const label = floating ? 'playlist.dock' : 'playlist.float';
    playlistFloat.dataset.i18nAriaLabel = label;  // a change of language keeps the right one
    playlistFloat.dataset.i18nTitle = label;
    playlistFloat.setAttribute('aria-label', t(label));
    playlistFloat.title = t(label);
    savePlaylistWindow();
    playlistWindow.nowKey = undefined;
    playlistWindow.waveFor = null;
    renderPlaylistTransport();
    renderPlaylistParts();
}

// The window moved or resized by hand: kept (saved once it settles).
function keepPlaylistWindow() {
    if (!playlistWindow.floating) return;
    playlistWindow.left = playlistBox.offsetLeft;
    playlistWindow.top = playlistBox.offsetTop;
    playlistWindow.width = playlistBox.offsetWidth;
    playlistWindow.height = playlistBox.offsetHeight;
    clearTimeout(playlistWindow.saveTimer);
    playlistWindow.saveTimer = setTimeout(savePlaylistWindow, 250);
}

// The song playing, drawn when it changes; where it is, every frame (renderPosition).
function renderPlaylistNow(position = null) {
    if (playlist.loaded && playlist.at >= 0) renderPlaylistTotal(position);
    if (!playlistWindow.floating) return;
    const song = player.key === null ? null : songs.find(s => s.key === player.key) || null;
    if (playlistWindow.nowKey !== player.key) {
        playlistWindow.nowKey = player.key;
        playlistNowCover.replaceChildren(song ? coverArt(song, 'now') : createElement('span', 'cover cover--now', '♪'));
        playlistNowTrack.textContent = song ? (song.track || song.title) : t('playlist.now_empty');
        playlistNowArtist.textContent = song ? (song.artist || '') : '';
        tintFromCover(song);
        renderPlaylistParts();
    }
    const ready = player.buffers !== null && player.duration > 0;
    const at = ready ? Math.min(player.duration, Math.max(0, position ?? heardPosition())) : 0;
    if (playlistWindow.waveFor !== waveDrawKey()) drawPlaylistWave();
    playlistNowFill.style.width = ready ? `${(at / player.duration * 100).toFixed(2)}%` : '0%';
    playlistNowTime.textContent = ready ? formatTime(at) : '';
    playlistNowTotal.textContent = ready ? formatTime(player.duration) : '';
    markPlaylistPart(at);
}

// --- The floating window's waveform and parts ------------------------------------------
// The song's peaks (player.peaks) drawn twice, dim and in the theme's colour: the bright one
// sits in the fill, cut at where the song is. Always the whole song (the page's waveform may
// be zoomed: this one is not, so its fractions are of the duration, not waveFraction's).
// Drawn again when the song, its size or the theme changes.
const PLAYLIST_WAVE_BAR = 3;  // px a column: 2 of bar, 1 of gap
function waveDrawKey() {
    return `${player.key}|${player.peaks ? player.peaks.length : 0}|${playlistNowBar.clientWidth}|${document.body.dataset.appTheme || ''}`;
}

function drawPlaylistWave() {
    playlistWindow.waveFor = waveDrawKey();
    const width = playlistNowBar.clientWidth;
    const height = playlistNowBar.clientHeight;
    const ratio = window.devicePixelRatio || 1;
    // The theme's colours, resolved: the bar's own and the fill's (styles.css).
    const colours = [getComputedStyle(playlistNowBar).color, getComputedStyle(playlistNowFill).color];
    [playlistNowWave, playlistNowPlayed].forEach((canvas, layer) => {
        canvas.width = Math.max(1, Math.round(width * ratio));
        canvas.height = Math.max(1, Math.round(height * ratio));
        canvas.style.width = `${width}px`;
        canvas.style.height = `${height}px`;
        const g = canvas.getContext('2d');
        if (!g) return;
        g.setTransform(ratio, 0, 0, ratio, 0, 0);
        g.clearRect(0, 0, width, height);
        const peaks = player.peaks;
        if (!peaks || !peaks.length || !width || !height) return;
        g.fillStyle = colours[layer];
        const columns = Math.floor(width / PLAYLIST_WAVE_BAR);
        for (let c = 0; c < columns; c++) {
            const first = Math.floor(c / columns * peaks.length);
            const last = Math.max(first + 1, Math.floor((c + 1) / columns * peaks.length));
            let peak = 0;
            for (let i = first; i < last && i < peaks.length; i++) peak = Math.max(peak, peaks[i]);
            const bar = Math.max(1, peak * (height - 2));
            g.fillRect(c * PLAYLIST_WAVE_BAR, (height - bar) / 2, PLAYLIST_WAVE_BAR - 1, bar);
        }
    });
}

// The song's parts under it (the analysis', or the tab's), coloured like the page's; a click
// goes to a part's start (the loop is the page's business). The one playing is marked.
function renderPlaylistParts() {
    if (!playlistWindow.floating) return;
    const parts = player.duration > 0 ? sectionsOfSong() : [];
    playlistWindow.partAt = -1;
    playlistNowParts.hidden = parts.length === 0;
    playlistNowParts.replaceChildren(...parts.map((part) => {
        const start = Math.min(player.duration, previewSeconds(part.start));
        const end = Math.min(player.duration, previewSeconds(part.end));
        const name = partTitle(part.label);
        const button = createElement('button', 'playlist__part section--' + (part.label % SECTION_COLOURS), name);
        button.type = 'button';
        button.dataset.start = String(start);
        button.dataset.end = String(end);
        button.style.left = `${start / player.duration * 100}%`;
        button.style.width = `${Math.max(0, end - start) / player.duration * 100}%`;
        const label = t('playlist.part', { name, start: formatTime(start) });
        button.title = label;
        button.setAttribute('aria-label', label);
        button.addEventListener('click', () => seek(start));
        return button;
    }));
}

function markPlaylistPart(at) {
    const buttons = playlistNowParts.children;
    let now = -1;
    for (let i = 0; i < buttons.length; i++) {
        if (at >= Number(buttons[i].dataset.start) && at < Number(buttons[i].dataset.end)) now = i;
    }
    if (now === playlistWindow.partAt) return;
    playlistWindow.partAt = now;
    for (let i = 0; i < buttons.length; i++) buttons[i].classList.toggle('is-now', i === now);
}

// --- The cover's colour -------------------------------------------------------------------
// The window's top takes the colour of the song's cover: its dominant hue (the hue band
// holding most vivid pixels, so a red and cyan cover reads red or cyan, never the grey their
// average makes), held to a middle lightness and a calm saturation so the names over it stay
// as readable as on the plain panel. A grey cover stays grey; without one, its initials' hue.
const TINT_SIZE = 24;                       // px the cover is shrunk to before reading it
const TINT_BANDS = 12;                      // hue bands of 30 degrees
const TINT_VIVID = 0.15;                    // a pixel's chroma (0-1) under this counts as grey
const TINT_SATURATION = [30, 62];           // %: a coloured cover's tint held between
const TINT_LIGHTNESS = [36, 50];            // %
function tintFromCover(song) {
    playlistBox.style.removeProperty('--now-tint');
    if (!song) return;
    playlistBox.style.setProperty('--now-tint', `hsl(${coverHue(song)} 40% 42%)`);
    if (!song.cover || !song.key) return;
    const image = new Image();
    image.decoding = 'async';
    image.addEventListener('load', () => {
        if (playlistWindow.nowKey !== song.key) return;  // another song by now
        const tint = averageTint(image);
        if (tint) playlistBox.style.setProperty('--now-tint', tint);
    });
    image.src = coverUrl(song);
}

function averageTint(image) {
    try {
        const canvas = document.createElement('canvas');
        canvas.width = TINT_SIZE;
        canvas.height = TINT_SIZE;
        const g = canvas.getContext('2d', { willReadFrequently: true });
        g.drawImage(image, 0, 0, TINT_SIZE, TINT_SIZE);
        const data = g.getImageData(0, 0, TINT_SIZE, TINT_SIZE).data;
        // Each band sums its vivid pixels (weighted by their chroma); all of them, for a grey cover.
        const bands = Array.from({ length: TINT_BANDS }, () => ({ r: 0, g: 0, b: 0, w: 0 }));
        const all = { r: 0, g: 0, b: 0, w: 0 };
        const add = (into, i, w) => {
            into.r += data[i] * w;
            into.g += data[i + 1] * w;
            into.b += data[i + 2] * w;
            into.w += w;
        };
        for (let i = 0; i < data.length; i += 4) {
            add(all, i, 1);
            const chroma = (Math.max(data[i], data[i + 1], data[i + 2]) - Math.min(data[i], data[i + 1], data[i + 2])) / 255;
            if (chroma < TINT_VIVID) continue;
            const [hue] = rgbToHsl(data[i], data[i + 1], data[i + 2]);
            add(bands[Math.floor(hue / 360 * TINT_BANDS) % TINT_BANDS], i, chroma);
        }
        const best = bands.reduce((a, b) => (b.w > a.w ? b : a));
        const vivid = best.w > TINT_SIZE * TINT_SIZE * 0.02;  // a few vivid pixels do not make a colour
        const pick = vivid ? best : all;
        if (!pick.w) return null;
        const [h, s, l] = rgbToHsl(pick.r / pick.w, pick.g / pick.w, pick.b / pick.w);
        const hold = (value, [low, high]) => Math.round(Math.min(high, Math.max(low, value)));
        const saturation = vivid ? hold(s, TINT_SATURATION) : Math.round(Math.min(s, TINT_SATURATION[0]));
        return `hsl(${Math.round(h)} ${saturation}% ${hold(l, TINT_LIGHTNESS)}%)`;
    } catch {
        return null;  // a cover the canvas may not read: the initials' hue stays
    }
}

function rgbToHsl(r, g, b) {
    const [rn, gn, bn] = [r / 255, g / 255, b / 255];
    const max = Math.max(rn, gn, bn);
    const min = Math.min(rn, gn, bn);
    const l = (max + min) / 2;
    if (max === min) return [0, 0, l * 100];
    const d = max - min;
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    let h;
    if (max === rn) h = (gn - bn) / d + (gn < bn ? 6 : 0);
    else if (max === gn) h = (bn - rn) / d + 2;
    else h = (rn - gn) / d + 4;
    return [h * 60, s * 100, l * 100];
}

// Its transport follows the page's (renderPlayer).
function renderPlaylistTransport() {
    const ready = player.buffers !== null;
    for (const button of [playlistPrev, playlistBack, playlistToggle, playlistFwd, playlistNext]) button.disabled = !ready;
    playlistToggle.setAttribute('aria-pressed', String(player.playing));
    playlistToggle.setAttribute('aria-label', t(player.playing ? 'player.pause' : 'player.play'));
    playlistToggleIcon.setAttribute('d', player.playing ? 'M2 0h4v14H2zM8 0h4v14H8z' : 'M2 0l11 7-11 7z');
    renderPlaylistNow();
}

function initPlaylistWindow() {
    playlistFloat.addEventListener('click', () => setPlaylistFloating(!playlistWindow.floating));
    for (const handle of [$('playlistTitleBar'), playlistHead]) {
        handle.addEventListener('pointerdown', (event) => {
            if (playlistWindow.floating && event.button === 0 && !event.target.closest('select')) {
                event.preventDefault();  // no text picked while it moves
                dragPluginWindow(playlistBox, event, keepPlaylistWindow);
            }
        });
    }
    // Resized by its corner (CSS resize): kept once the size settles.
    if (typeof ResizeObserver === 'function') {
        new ResizeObserver(() => {
            if (playlistWindow.floating && playlistBox.style.width) keepPlaylistWindow();
        }).observe(playlistBox);
    }
    initPlaylistSplit();
    window.addEventListener('resize', () => { if (playlistWindow.floating) placePlaylistWindow(); });
    playlistPrev.addEventListener('click', previousSong);
    playlistBack.addEventListener('click', () => seek(currentPosition() - SKIP_SECONDS));
    playlistToggle.addEventListener('click', togglePlay);
    playlistFwd.addEventListener('click', () => seek(currentPosition() + SKIP_SECONDS));
    playlistNext.addEventListener('click', nextSong);
    playlistNowBar.addEventListener('pointerdown', (event) => {
        if (player.buffers === null || !player.duration) return;
        const box = playlistNowBar.getBoundingClientRect();
        if (box.width > 0) seek((event.clientX - box.left) / box.width * player.duration);
    });
    loadPlaylistWindow();
    if (playlistWindow.rows !== null) setPlaylistRowsHeight(playlistWindow.rows, false);
    if (playlistWindow.floating) setPlaylistFloating(true);
}
