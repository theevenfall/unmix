'use strict';
// Part of the page's script (see app.js): a job's activity line with its log.

// What a song's result is called, built like the server builds it
// (MixPlan.suffix and pitch.label): "NO BASS+GUITAR PITCH -2", "SOLO VOCALS",
// "STEMS TEMPO 85%"...
function resultSuffix(s, section = null) {
    const tag = [s.semitones ? `PITCH ${s.semitones > 0 ? '+' : ''}${s.semitones}` : '',
        s.tempo !== 100 ? `TEMPO ${s.tempo}%` : '',
        section ? sectionLabel(section) : ''].filter(Boolean).join(' ');
    let suffix;
    if (mode === 'stems') {
        suffix = 'STEMS';
    } else {
        const excluded = planExclude(s);
        const kept = STEMS.filter(stem => !excluded.includes(stem.id));
        suffix = kept.length === 1 ? `SOLO ${kept[0].id.toUpperCase()}`
            : excluded.length ? 'NO ' + SERVER_STEM_ORDER.filter(id => excluded.includes(id))
                .map(id => id.toUpperCase()).join('+')
                : Object.keys(planGains(s)).length ? 'REMIX' : '';
    }
    return [suffix, tag].filter(Boolean).join(' ');
}

function separating() {
    return jobs.separate !== null;
}

function exporting() {
    return jobs.export !== null;
}

function runningJobs() {
    return [jobs.separate, jobs.export].filter(Boolean);
}

// What each job holds still: a separation, the songs coming in and the
// model; an export, the ticks and the console it was sent with.
function setBusy() {
    for (const element of [searchInput, searchBtn, fileInput]) {
        element.disabled = separating();
    }
    cancelBtn.hidden = runningJobs().length === 0;
    renderActivity();
    renderSongs();
    renderMixer();
}

function newJob(id, kind, sent, elapsedSeconds) {
    const job = { id, kind, submitted: sent, cancelling: false, stages: {}, stage: null,
        step: null, status: null, startedAt: Date.now() - elapsedSeconds * 1000 };
    jobs[kind] = job;
    if (kind === 'separate') songProgress = new Map();
    return job;
}

// The activity line follows one job: its stages, step, clock and status.
// Cancel stops that one (a separation's songs can also be skipped one by one).
function showJob(job) {
    shownJob = job;
    renderStages();
    setStepBar(job.step === null ? 0 : job.step);
    if (job.step === null) activityPercent.textContent = '';
    startClock((Date.now() - job.startedAt) / 1000);
    cancelBtn.disabled = job.cancelling;
    if (job.status) setStatus(job.status.text, job.status.kind);
}

// A job's status line: kept with it, shown while the activity line follows it.
function setJobStatus(job, text, kind) {
    job.status = { text, kind };
    if (job === shownJob) setStatus(text, kind);
}

async function startJob(kind, url, init, sent) {
    discardResult();
    newProcessBtn.hidden = true;
    if (runningJobs().length === 0) resetProgress();
    if (!exporting()) clearMeters();  // the meters show an export's levels
    try {
        const response = await postApi(url, init);
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'status.start_failed');

        const job = newJob(data.job_id, kind, sent, 0);
        rememberJobs();
        // Progress is only sent to clients subscribed to this job.
        socket.emit('subscribe', { job_id: job.id });
        const ahead = data.queued_ahead;
        const queued = () => (ahead > 0 ? t('status.queued', { ahead }) : t('status.started'));
        job.status = { text: queued };
        showJob(job);
        setBusy();
        logEvent(queued());
    } catch (error) {
        // A link the server refused is marked on its own song, so it is clear
        // which one to fix or remove.
        const params = error instanceof ServerError && error.data ? error.data.params : null;
        const culprit = params && typeof params.link === 'string'
            ? sent.find(s => s.url === params.link) : undefined;
        if (culprit) {
            culprit.error = error.data;
            renderSongs();
        }
        setStatus(() => errorText(error), 'error');
        logEvent(errorText(error), 'error');
    }
}

// The pending songs the library seems to hold already (another video, file
// or model of the same artist and track, stem_cache.same_songs), as lines
// "pending title → library name". Empty when none, or the server can't say:
// the check never stands in the way of a separation.
const SAME_SONGS_SHOWN = 8;

async function sameSongLines(pending) {
    try {
        const response = await postApi('/api/library/same', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ titles: pending.map(s => String(s.title || s.label || '').slice(0, 500)) }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !Array.isArray(data.matches)) return [];
        const lines = [];
        pending.forEach((song, i) => {
            const found = Array.isArray(data.matches[i]) ? data.matches[i] : [];
            const names = found.filter(m => m && typeof m.track === 'string')
                .map(m => (typeof m.artist === 'string' && m.artist ? `${m.artist} - ${m.track}` : m.track));
            if (names.length) lines.push(`• ${song.title || song.label} → ${[...new Set(names)].join(' / ')}`);
        });
        return lines;
    } catch {
        return [];
    }
}

// Asks before separating songs the library seems to hold already: true to go on.
async function confirmSameSongs(pending) {
    const lines = await sameSongLines(pending);
    if (lines.length === 0) return true;
    const more = lines.length - SAME_SONGS_SHOWN;
    const list = lines.slice(0, SAME_SONGS_SHOWN).join('\n')
        + (more > 0 ? '\n' + t('songs.same_more', { n: more }) : '');
    return window.confirm(t('songs.same_confirm', { n: lines.length, list }));
}

// Download and separate every pending song (asked first when some seem to be
// in the library already).
// True from Separar's click until its job is known (or refused): the same-songs
// check and the request take a while, and a second click there once started a
// second job that replaced the first in `jobs` and ran on, untracked and uncancellable.
let separationStarting = false;

async function startSeparation() {
    if (separationStarting || separating()) return;
    separationStarting = true;
    updateButtons();
    try {
        await separatePending();
    } finally {
        separationStarting = false;
        updateButtons();
    }
}

async function separatePending() {
    let pending = pendingSongs();
    if (pending.length === 0) return;
    if (!(await confirmSameSongs(pending))) {
        hint(t('songs.same_kept'));
        return;
    }
    pending = pendingSongs();  // as the list is now: one may have gone while asking
    if (pending.length === 0) return;
    // Separated in list order: `order` tells the server how links and files
    // take turns, so its answers match our songs.
    const links = pending.filter(s => s.kind === 'youtube');
    const uploads = pending.filter(s => s.kind === 'file');
    const order = pending.map(s => (s.kind === 'file' ? 'file' : 'link'));
    for (const song of pending) song.error = null;
    // One request for links and files: the options travel as JSON next to the
    // files (the browser sets the multipart Content-Type).
    const form = new FormData();
    form.append('options', JSON.stringify({ links: links.map(s => s.url), model, order }));
    uploads.forEach(song => form.append('files', song.file, song.file.name));
    return startJob('separate', '/api/separate', { body: form }, pending);
}

// What the server needs to export one song: its key and its settings.
function exportEntry(song) {
    const s = exportSettingsOf(song);
    // Its EQ, COMP and LIMITER inserts, as heard (unless the dialog's tick says without).
    const inserts = exportPlan.inserts ? exportInserts(song.key) : null;
    return {
        key: song.key,
        exclude: STEM_IDS.filter(id => !s.stems.includes(id)),
        stems: s.stems,
        semitones: s.semitones,
        tempo: s.tempo,
        click: s.click,
        ...(s.click && song.key === player.key ? exportClickTimes() : {}),
        ...(inserts ? { inserts } : {}),
        ...exportPans(song),
    };
}

// The open song's click as heard ({beats}, song seconds), when it isn't the
// analysis' own beats: a lined-up tab's resampling, or the song's note value
// (metronome.js clickNote). Other songs click on the analysis' beats.
const EXPORT_MAX_CLICKS = 20000;  // schemas.MAX_BEATS

function exportClickTimes() {
    if (songBeats().factor === 1 && noteText(clickNote()) === noteText(PLAIN_QUARTER)) return {};
    const times = [];
    for (const time of clickTimes()) {
        const rounded = Math.round(time * 1000) / 1000;
        if (!times.length || rounded > times[times.length - 1]) times.push(rounded);
    }
    return times.length && times.length <= EXPORT_MAX_CLICKS ? { beats: times } : {};
}

// The song's pans (its console settings), off-centre stems only: { pans } or {}.
function exportPans(song) {
    const own = settingsOf(song).pans || {};
    const pans = Object.fromEntries(STEM_IDS.filter(id => own[id]).map(id => [id, own[id]]));
    return Object.keys(pans).length ? { pans } : {};
}

// "LOOP 1.05-1.32" for 1:05 to 1:32, as the server names it (audio.section_label).
function sectionLabel([start, end]) {
    const clock = (seconds) => {
        const whole = Math.floor(seconds);
        return `${Math.floor(whole / 60)}.${String(whole % 60).padStart(2, '0')}`;
    };
    return `LOOP ${clock(start)}-${clock(end)}`;
}

function startExport() {
    const chosen = checkedSongs();
    if (chosen.length === 0 || exportProblem()) return Promise.resolve();
    for (const song of chosen) song.error = null;
    return startJob('export', '/api/export', {
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode, format, songs: chosen.map(exportEntry) }),
    }, chosen);
}

function handleProgress(data) {
    const job = runningJobs().find(j => j.id === data.job_id);
    if (!job) return;

    if (data.stage === 'levels') {
        updateMeters(data.levels);
        return;
    }
    const text = () => serverText(data, 'server.unexpected');
    if (data.stage === 'error') {
        // Every song failed: show each one's reason next to it.
        const failed = data.params && Array.isArray(data.params.failed) ? data.params.failed : [];
        failed.forEach((failure, i) => { if (job.submitted[i]) markFailed(job.submitted[i], failure); });
        setJobStatus(job, text, 'error');
        logEvent(text(), 'error');
        finishJob(job, false);
        return;
    }
    if (data.stage === 'cancelled') {
        setJobStatus(job, text);
        logEvent(text(), 'warn');
        finishJob(job, false);
        return;
    }
    if (STAGES.includes(data.stage)) {
        job.stages[data.stage] = data.progress;
        job.stage = data.stage;
        if (job.kind === 'separate') trackSongProgress(data);
        const step = stepPercent(data);
        if (step !== null) job.step = step;
        if (job === shownJob) {
            renderStages();
            if (step !== null) setStepBar(step);
            showProgressInTitle(step !== null ? step : data.progress);
        }
        if (!job.cancelling) setJobStatus(job, text);  // "Cancelling…" stays until it stops
        // A step's percent updates the status line; the log keeps its start.
        const percent = data.params ? data.params.percent : undefined;
        if (percent === undefined || percent === 0) logEvent(text());
        if (data.stage === 'complete' && data.progress === 100) {
            if (job.kind === 'separate') applySeparation(job, data.songs);
            else applyExport(job, data);
            setJobStatus(job, text, 'ok');
            finishJob(job, job.kind === 'export');
        }
    }
}

// The separation's outcome, one entry per song sent: a cache key or an error.
function applySeparation(job, results) {
    if (!Array.isArray(results)) return;
    job.submitted.forEach((song, i) => {
        const result = results[i];
        if (!result || !songs.includes(song)) return;
        if (result.status === 'done' && typeof result.key === 'string') {
            markSeparated(song, { key: result.key, model: result.model, title: result.title });
        } else if (result.status === 'skipped') {
            song.error = null;  // stays pending, to separate later or remove
        } else {
            markFailed(song, result);
        }
    });
    // The new songs' artist, track and cover come from the library.
    if (results.some(r => r && r.status === 'done')) refreshLibraryNames();
}

// Exported songs are unticked and marked, so they aren't exported again by
// mistake; the others stay ticked. `songs` has each song's outcome, in the
// order sent: {"status": "done"} or its error.
function applyExport(job, data) {
    const outcomes = Array.isArray(data.songs) ? data.songs : [];
    job.submitted.forEach((song, i) => {
        const outcome = outcomes[i];
        if (outcome && outcome.status === 'done') {
            song.checked = false;
            song.exported = true;
            song.error = null;
        } else {
            markFailed(song, outcome && outcome.status === 'error' ? outcome : undefined);
        }
    });
}

function markFailed(song, failure) {
    song.error = failure || { code: 'unexpected', params: {} };
    // Gone from the server's cache: it must be separated again.
    if (song.error.code === 'not_cached' && song.key !== null) {
        if (editing === song.id) editGlobal();
        song.key = null;
        song.checked = false;
    }
}

// The job's stages as chips: done ones ticked, the one under way lit.
function renderStages() {
    const job = shownJob;
    for (const stage of STAGES) {
        const value = job ? job.stages[stage] : undefined;
        const element = $('stage-' + stage);
        const done = value === 100;
        element.textContent = t('stage.' + stage) + (done ? ' ✓' : '');
        element.classList.toggle('is-done', done);
        element.classList.toggle('is-on', !done && job !== null && stage === job.stage);
        element.title = value === undefined ? '' : value + '%';
    }
}

// The activity bar shows the step under way, from 0 to 100: getting a
// song's audio, then separating it, then mixing it... The chips say which
// stages of the whole job are done.
const STEP_STARTS = new Set(['checking_songs', 'fetching', 'separating', 'applying', 'zipping']);
const STEP_ENDS = new Set(['cached', 'fetched', 'separated', 'song_ready', 'done',
    'done_partial', 'separated_all']);

function stepPercent(data) {
    const percent = data.params ? data.params.percent : undefined;
    if (typeof percent === 'number') return percent;
    if (STEP_ENDS.has(data.code)) return 100;
    if (STEP_STARTS.has(data.code)) return 0;
    return null;
}

function setStepBar(percent) {
    const value = Math.max(0, Math.min(100, Math.round(percent)));
    activityFill.style.width = value + '%';
    activityBar.setAttribute('aria-valuenow', String(value));
    activityPercent.textContent = value + '%';
}

function resetProgress() {
    shownJob = null;
    renderStages();
    setStepBar(0);
    activityPercent.textContent = '';
    stopClock();
    activityClock.textContent = '';
}

// What the job held unlocks either way. A finished export downloads its ZIP
// right away; the button stays for downloading it again. The activity line
// moves to the other job if one still runs, else keeps this one's outcome.
function finishJob(job, exported) {
    jobs[job.kind] = null;
    job.stage = null;
    rememberJobs();
    if (job.kind === 'separate') songProgress = new Map();
    const other = runningJobs()[0];
    if (other && job === shownJob) {
        showJob(other);
    } else if (!other) {
        showDoneInTitle(!job.status || job.status.kind !== 'error');
        stopClock();
        renderStages();
        cancelBtn.disabled = false;
    }
    if (exported) {
        resultJobId = job.id;
        downloadBtn.hidden = false;
        newProcessBtn.hidden = false;
    }
    setBusy();
    if (exported) downloadResults();
    // Songs a reloaded page lost track of (files) join from the cache.
    if (job.kind === 'separate') loadLibrary();
    offerYtDlpUpdate(job);
}

function discardResult() {
    if (!resultJobId) return;
    postApi(`/api/cleanup/${resultJobId}`).catch(() => {});
    resultJobId = null;
    downloadBtn.hidden = true;
}

// A running job stops at its next checkpoint (a download or a transposition
// under way finishes first): the page stays busy until the server's
// "cancelled" event, so it never says "cancelled" while the job still runs.
async function cancelJob() {
    const job = shownJob;
    if (!job || jobs[job.kind] !== job || job.cancelling) return;
    job.cancelling = true;
    cancelBtn.disabled = true;
    setJobStatus(job, () => t('status.cancelling'));
    try {
        const response = await postApi(`/api/cancel/${job.id}`);
        const data = await response.json().catch(() => ({}));
        if (jobs[job.kind] !== job) return;  // its last event arrived meanwhile
        // Still queued, or unknown to the server: no event will come.
        if ((response.ok && data.status === 'cancelled') || response.status === 404) {
            setJobStatus(job, () => t('status.cancelled'));
            logEvent(t('server.cancelled'), 'warn');
            finishJob(job, false);
        } else if (!response.ok && response.status !== 409) {
            // 409: it finished meanwhile; its own last event ends it here.
            throw new ServerError(data, 'server.unexpected');
        }
    } catch (error) {
        if (jobs[job.kind] !== job) return;
        job.cancelling = false;
        if (job === shownJob) cancelBtn.disabled = false;
        const text = t('status.cancel_failed', { reason: errorText(error) });
        setJobStatus(job, () => text, 'error');
        logEvent(text, 'error');
    }
}

function downloadResults() {
    if (!resultJobId) return;
    window.location.href = `/api/download/${resultJobId}`;
}

// Forget everything and start over with an empty list.
function resetApp() {
    discardResult();
    closePreview();
    editGlobal();
    songs = [];
    newProcessBtn.hidden = true;
    resetProgress();
    clearMeters();
    setStatus(() => t('status.ready'));
    setBusy(false);
}

// --- Activity line and log ---------------------------------------------------------------

// The status line. `text` is a function, so a language change can redraw it.
let statusText = () => '';
let statusKind = null;

// The activity card floats in only while there's something to say: a job
// running, or how one ended (a success for a few seconds, a failure until
// closed). Idle, the window has nothing at its foot.
const ACTIVITY_OK_MS = 6000;
let activityHeld = false;  // shown after a job, until closed or timed out
let activityTimer = null;

function setStatus(text, kind) {
    statusText = text;
    statusKind = kind;
    if (kind === 'ok' || kind === 'error') {
        activityHeld = true;
        clearTimeout(activityTimer);
        if (kind === 'ok') activityTimer = setTimeout(() => { activityHeld = false; renderActivity(); }, ACTIVITY_OK_MS);
    }
    renderStatus();
}

function renderStatus() {
    const text = statusText();
    activityStatus.textContent = text;
    activityStatus.title = text;
    activityStatus.classList.toggle('is-error', statusKind === 'error');
    activityStatus.classList.toggle('is-ok', statusKind === 'ok');
    renderActivity();
}

function renderActivity() {
    activity.hidden = !(runningJobs().length > 0 || activityHeld);
}

function closeActivity() {
    activityHeld = false;
    clearTimeout(activityTimer);
    renderActivity();
}

// The job's elapsed time, small: the LCD is the big counter now.
// A job's elapsed time, H:MM:SS.t: a separation can run for hours (the player's counter is M:SS.t).
function formatElapsed(seconds) {
    const tenths = Math.floor(Math.max(0, seconds) * 10);
    const s = Math.floor(tenths / 10);
    return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:`
        + `${String(s % 60).padStart(2, '0')}.${tenths % 10}`;
}

function startClock(elapsedSeconds = 0) {
    stopClock();
    jobStartedAt = Date.now() - elapsedSeconds * 1000;
    const show = () => { activityClock.textContent = formatElapsed((Date.now() - jobStartedAt) / 1000); };
    show();
    clockTimer = setInterval(show, 100);
}

function stopClock() {
    if (clockTimer) clearInterval(clockTimer);
    clockTimer = null;
}

// The log opens over the activity line, apart from the work.
function setLogOpen(open) {
    logPanel.hidden = !open;
    logBtn.setAttribute('aria-expanded', String(open));
    if (open) {
        eventLog.scrollTop = eventLog.scrollHeight;
        logClose.focus();
    } else if (logPanel.contains(document.activeElement) || document.activeElement === document.body) {
        logBtn.focus();
    }
}

function logEvent(text, kind) {
    if (text === lastLogged) return;  // progress repeats the same message per stage
    lastLogged = text;
    // What the log keeps (a step's start, not each percent) is what a screen
    // reader announces.
    $('announcer').textContent = text;
    const time = new Date().toTimeString().slice(0, 8);
    const line = createElement('li', kind ? 'is-' + kind : null, `${time}  ${text}`);
    eventLog.append(line);
    while (eventLog.children.length > MAX_LOG_LINES) eventLog.firstChild.remove();
    eventLog.scrollTop = eventLog.scrollHeight;
}
