'use strict';
// Part of the page's script (see app.js): the preview: the cached stems, mixed live by the console.

// --- Preview: the cached stems, mixed live by the console -----------------------------
//
// Each stem plays from an AudioBuffer through its own GainNode, so mute, solo
// and faders apply instantly; all sources start at the same context time, so
// they stay sample-aligned. The key changes live: the pitched stems share one
// bus through Signalsmith Stretch (an AudioWorklet), and the drums and every
// meter wait out its latency, so all stays aligned with what is heard. Tempo
// still needs Rubber Band: the server renders those stems (cached too) and the
// player swaps them in. Exports always go through Rubber Band on the server.

// Each meter reads its node's left and right channels apart.
function stereoAnalysers(context, node) {
    const split = context.createChannelSplitter(2);
    node.connect(split);
    return [0, 1].map((channel) => {
        const analyser = context.createAnalyser();
        split.connect(analyser, channel);
        return analyser;
    });
}

function ensureAudio() {
    if (player.context) return;
    const context = new AudioContext({ sampleRate: STEM_RATE });
    // The master goes straight to the output until COMP (compressor.js) is
    // attached; then its meters read what comes out of COMP.
    // master -> (its inserts, compressor.js) -> volume (its fader) -> output; the master's
    // meters read after the fader.
    const master = context.createGain();
    const volume = context.createGain();
    master.connect(volume);
    volume.connect(context.destination);
    const masterAnalysers = stereoAnalysers(context, volume);
    // Until the shifter is attached the bus goes straight to the master, and
    // these delays stay at 0.
    const pitchBus = context.createGain();
    pitchBus.connect(master);
    const delays = [];
    const delayed = (node) => {
        const delay = context.createDelay(1);
        node.connect(delay);
        delays.push(delay);
        return delay;
    };
    const stems = {};
    for (const stem of [...STEMS, ...GUITAR_PARTS]) {
        // input -> the strip's inserts (compressor.js wireStrip) -> align -> its fader -> its
        // pan; align waits out the other strips' LIMITER lookahead (alignStrips).
        const input = context.createGain();
        const align = context.createDelay(0.1);
        const gain = context.createGain();
        const panner = context.createStereoPanner();
        gain.gain.value = 0;  // until the console says (a guitar part: until it plays)
        input.connect(align);
        align.connect(gain);
        gain.connect(panner);
        if (UNPITCHED.has(stem.id)) delayed(panner).connect(master);
        else panner.connect(pitchBus);
        stems[stem.id] = { input, align, gain, panner, analysers: stereoAnalysers(context, delayed(panner)) };
    }
    // Clicks skip the console and its meters, straight to the output.
    const click = context.createGain();
    click.gain.value = clickGain();
    const clickAlign = context.createDelay(0.1);  // waits as long as the stems' inserts
    click.connect(clickAlign);
    clickAlign.connect(context.destination);
    player.context = context;
    player.nodes = { master, volume, masterAnalysers, pitchBus, delays, stems, click, clickAlign, comp: null };
    applyMasterVolume();
    player.shifterReady = attachShifter(context);
    player.insertsReady = attachInserts(context);
}

// Key and tempo change live: each stem plays from its own Signalsmith Stretch
// node in buffer mode (the stem's samples handed to the worklet), all six
// scheduled alike, so they stay sample-aligned (measured: 0 ms apart, and
// bit-identical runs). A node hears input `input` at context time `output`,
// its latency compensated (within 2 ms, measured): nothing else waits for it.
// Six nodes take ~15% of the audio thread (rendered 6.7x faster than real
// time). Without them (no AudioWorklet or WebAssembly, or a load failure) the
// server renders key and tempo, as before: slower, the same result.
async function attachShifter(context) {
    if (typeof SignalsmithStretch !== 'function' || !context.audioWorklet) return null;
    try {
        // The same vendored file runs as the worklet: no blob: script, which
        // the CSP would refuse.
        const script = document.querySelector('script[src*="SignalsmithStretch.js"]');
        if (script) SignalsmithStretch.moduleUrl = script.src;
        const made = await Promise.all(STEMS.map(() => SignalsmithStretch(context)));
        const nodes = Object.fromEntries(STEMS.map((stem, k) => [stem.id, made[k]]));
        player.latency = await nodes[STEMS[0].id].latency();
        for (const stem of STEMS) nodes[stem.id].connect(player.nodes.stems[stem.id].input);
        for (const delay of player.nodes.delays) delay.delayTime.value = 0;
        player.shifter = nodes;
        player.shiftedTo = null;
        applyShift();
        return nodes;
    } catch (error) {
        logEvent(t('preview.no_live_key', { reason: errorText(error) }), 'warn');
        return null;
    }
}

// The guitar's parts get stretch nodes of their own the first time a song
// plays them (three more nodes cost the audio thread while they exist).
async function ensureVoiceNodes(voices) {
    const missing = voices.filter(stem => !player.shifter[stem.id]);
    if (!missing.length) return;
    const made = await Promise.all(missing.map(() => SignalsmithStretch(player.context)));
    missing.forEach((stem, k) => {
        made[k].connect(player.nodes.stems[stem.id].input);
        made[k].schedule({ semitones: UNPITCHED.has(stem.id) ? 0 : semitones, formantCompensation: true });
        player.shifter[stem.id] = made[k];
    });
}

// What a preview answer plays: the six stems, or the guitar's three parts in
// the guitar's place when the song keeps them (cut at the key and tempo asked
// for when the server renders those: no live shifter).
function voicesFor(data) {
    const split = data.guitar_split;
    if (!split || typeof split !== 'object' || !split.stems) return STEMS;
    const at = STEMS.findIndex(stem => stem.id === 'guitar');
    return [...STEMS.slice(0, at), ...GUITAR_PARTS, ...STEMS.slice(at + 1)];
}

// The voices a song plays from now on; the nodes left out let their samples go.
function useVoices(voices, splitScale) {
    const kept = new Set(voices.map(stem => stem.id));
    for (const [id, node] of Object.entries(player.shifter || {})) {
        if (!kept.has(id)) node.dropBuffers();
    }
    player.voices = voices;
    player.voiceScale = splitScale === null ? {}
        : Object.fromEntries(GUITAR_PARTS.map(p => [p.id, splitScale]));
    renderMixer();
    renderGuitarPan();
}

// Tell the pitched stems' nodes the console's key, when it changed. Formants
// stay put, as in the export; the drums are never transposed.
function applyShift() {
    if (!player.shifter || player.shiftedTo === semitones) return;
    player.shiftedTo = semitones;
    for (const stem of player.voices) {
        if (!UNPITCHED.has(stem.id)) {
            player.shifter[stem.id].schedule({ semitones, formantCompensation: true });
        }
    }
}

// The console's tempo, live: playing on from where the song is.
function applyRate() {
    if (!player.shifter) return;
    const rate = tempo / 100;
    if (rate === player.rate) return;
    if (!player.playing) {
        player.rate = rate;
        renderPlayer();
        return;
    }
    const at = player.context.currentTime + player.latency;
    const position = positionAt(at);
    for (const stem of player.voices) player.shifter[stem.id].schedule({ input: position, output: at, rate });
    player.playFrom = position;
    player.startedAt = at - position / rate;
    player.rate = rate;
    stopBeatClicks();  // the next round clicks at the new tempo
    renderPlayer();
}

// The tempo heard: live, or the one the server rendered.
function heardTempo() {
    if (player.shifter) return tempo;
    return player.settings ? player.settings.tempo : 100;
}

// What the server renders for the preview: nothing when key and tempo are
// live; else both.
function previewRenderSettings() {
    return player.shifter ? { semitones: 0, tempo: 100 } : { semitones, tempo };
}

// Where a play's time goes, for scripts/bench_play.py (and DevTools' timeline):
// one performance mark per stage, from the click to the first sound.
function markPreview(stage, at) {
    try {
        performance.mark(`preview:${stage}`, at === undefined ? undefined : { startTime: at });
    } catch {
        // marks are only for measuring
    }
}

function openPreview(key) {
    markPreview('click');
    ensureAudio();  // created on a click: browsers only allow sound after one
    player.context.resume();
    stopSources();
    if (player.shifter) {
        // The previous song's samples go now, not once the next has decoded:
        // two long songs at once could pass the memory cap.
        for (const node of Object.values(player.shifter)) node.dropBuffers();
    }
    player.playing = false;
    player.key = key;
    player.buffers = null;
    player.settings = null;
    player.analysis = null;
    player.guitarPan = null;
    player.voices = STEMS;
    player.voiceScale = {};
    renderGuitarPan();
    player.peaks = null;
    player.loop = null;
    player.looping = false;
    player.offset = 0;
    player.duration = 0;
    Object.assign(waveView, { zoom: 1, start: 0 });
    waveZoom.hidden = true;
    const song = songs.find(s => s.key === key);
    player.title = song ? song.title : '';
    renderClipTitle();
    renderMixer();  // in stems mode, the console comes alive for listening
    // The tab is read and drawn once the song has started: drawing it keeps
    // the page busy for half a second, and the first sound would wait for it.
    let started;
    openTabs(key, new Promise((resolve) => { started = resolve; }));
    if (typeof openLyrics === 'function') openLyrics(key);
    if (typeof insertsForSong === 'function') insertsForSong(key);
    resetPeaks();
    loadPreview(true, started).finally(started);
}

function closePreview() {
    player.seq += 1;  // ignore loads still in flight
    clearTimeout(player.reloadTimer);
    stopSources();
    if (player.shifter) {
        for (const node of Object.values(player.shifter)) node.dropBuffers();  // frees the samples
    }
    player.playing = false;
    player.key = null;
    player.wanted = null;
    player.settings = null;
    player.buffers = null;
    player.analysis = null;
    player.guitarPan = null;
    player.voices = STEMS;
    player.voiceScale = {};
    renderGuitarPan();
    player.peaks = null;
    player.loop = null;
    player.looping = false;
    player.offset = 0;
    player.duration = 0;
    cancelAnimationFrame(player.frame);
    player.title = '';
    renderClipTitle();
    setPlayerStatus('');
    clearMeters();
    closeTabs();
    if (typeof openLyrics === 'function') openLyrics(null);
    if (typeof insertsForSong === 'function') insertsForSong(null);
    renderMixer();
    renderPlayer();
}

function bufferBytes(buffers) {
    return Object.values(buffers).reduce((n, b) => n + b.length * b.numberOfChannels * 4, 0);
}

// Only this server's stem files are fetched, whatever the answer says.
function isStemUrl(value) {
    return typeof value === 'string'
        && /^\/api\/stems\/[a-z0-9]+\/(guitar-split\/)?[a-z0-9+-]+\/[a-z_]+\.(mp3|flac)$/.test(value);
}

// One stem file, or only its first `head` bytes. A connection reset is tried
// again: on some machines loopback drops one large answer in a few dozen.
async function fetchStem(url, stem, head) {
    const options = head ? { headers: { Range: `bytes=0-${head - 1}` } } : undefined;
    for (let attempt = 1; ; attempt++) {
        try {
            const file = await fetch(url, options);
            if (!file.ok) throw new UiError('preview.stem_failed', { stem: stemName(stem) });
            return await file.arrayBuffer();
        } catch (error) {
            if (error instanceof UiError || attempt === STEM_FETCH_TRIES) throw error;
        }
    }
}

// Every stem's file (or head), by stem id.
async function fetchStems(urls, head) {
    const files = {};
    await Promise.all(Object.keys(urls).map(async (id) => {
        files[id] = await fetchStem(urls[id], id, head);
    }));
    return files;
}

async function decodeStems(files) {
    const buffers = {};
    await Promise.all(Object.keys(files).map(async (id) => {
        buffers[id] = await player.context.decodeAudioData(files[id]);
    }));
    return buffers;
}

// The stems' first seconds, decoded from the heads of their files, to start
// playing while the rest loads: { buffers, length } with the samples all six
// have, or null when a head can't be decoded alone (FLAC from old caches) or
// is too short to be worth it. A cut MP3 decodes to the same samples as the
// whole file (measured on 204 stems: scripts/bench_play.py --heads) but for
// its last frames, which are left out; joinWhole checks it anyway.
async function decodeHeads(files) {
    let buffers;
    try {
        buffers = await decodeStems(files);
    } catch {
        return null;
    }
    const length = Math.min(...Object.values(buffers).map(b => b.length)) - PREVIEW_HEAD_SPARE;
    return length >= player.context.sampleRate ? { buffers, length } : null;
}

// Hand a stem's samples from `from` on to its node (to `to`, or the end);
// from 0, in place of what it held.
async function fillNode(id, buffer, from = 0, to = buffer.length) {
    const node = player.shifter[id];
    if (from === 0) await node.dropBuffers();
    if (to <= from) return;
    const channels = [0, 1].map(
        c => buffer.getChannelData(Math.min(c, buffer.numberOfChannels - 1)).slice(from, to));
    await node.addBuffers(channels, channels.map(c => c.buffer));
}

function sameStart(head, whole, length) {
    if (head.numberOfChannels !== whole.numberOfChannels || whole.length < length) return false;
    for (let c = 0; c < head.numberOfChannels; c++) {
        const a = head.getChannelData(c);
        const b = whole.getChannelData(c);
        for (let i = 0; i < length; i++) {
            if (a[i] !== b[i]) return false;
        }
    }
    return true;
}

// The whole song is decoded while its head plays: each node gets the rest
// after the samples it holds, so nothing is heard of the join. A head that
// is not the whole file's start (never seen) is replaced instead.
async function joinWhole(head, buffers) {
    await Promise.all(Object.keys(buffers).map((id) => {
        const whole = buffers[id];
        const length = Math.min(head.length, whole.length);
        const joins = sameStart(head.buffers[id], whole, length);
        return fillNode(id, whole, joins ? length : 0);
    }));
}

// What the page keeps of stems handed to the nodes: their sizes.
function heldSizes(seconds) {
    const size = { length: Math.round(seconds * player.context.sampleRate), numberOfChannels: 2 };
    return Object.fromEntries(player.voices.map(stem => [stem.id, size]));
}

// The stems answered for are in place (`buffers`: decoded, or their sizes when
// the nodes hold them): the player shows them and plays on, or starts.
function showPreview(data, wanted, buffers, resume) {
    // Same spot in the song (and the same loop) after a tempo change.
    const ratio = player.settings ? player.settings.tempo / wanted.tempo : 1;
    const position = currentPosition() * ratio;
    resume = resume || player.playing;
    stopSources();
    player.playing = false;
    player.buffers = buffers;
    player.scale = Number(data.scale) || 1;
    player.duration = Number(data.duration) || 0;
    player.settings = wanted;
    player.offset = Math.min(position, player.duration);
    if (player.loop) {
        const auto = player.loop === player.autoLoop;
        player.loop = {
            start: Math.min(player.loop.start * ratio, player.duration),
            end: Math.min(player.loop.end * ratio, player.duration),
        };
        if (auto) player.autoLoop = player.loop;
    }
    player.title = data.title;
    renderClipTitle();
    setPlayerStatus('');
    applyPreviewGains();
    if (resume) play();
    renderRuler();
    renderPlayer();
}

// The song's beats, key, chords and sections, asked for apart from its stems:
// the song plays meanwhile (working them out takes seconds for a song last
// analysed before analysis.VERSION changed), and all that shows them follows.
async function loadAnalysis(key, seq) {
    let found = null;
    try {
        const response = await fetch(`/api/library/${key}/analysis`);
        if (response.ok) found = validAnalysis((await response.json()).analysis);
    } catch {
        // the preview works without it
    }
    if (seq !== player.seq || player.key !== key || !found) return;
    player.analysis = found;
    markPreview('analysis');
    loadGuitarPan(key, seq);
    if (!player.buffers) return;  // shown with the stems, once they are in
    renderRuler();
    renderPlayer();
}

// `onStart` is called once the song plays from its first seconds, the rest of
// it still loading.
async function loadPreview(autoplay, onStart) {
    const seq = ++player.seq;
    await player.shifterReady;  // whether the key changes live decides what to ask for
    if (seq !== player.seq) return;
    markPreview('audio');
    const wanted = previewRenderSettings();
    player.wanted = wanted;
    const transformed = wanted.semitones !== 0 || wanted.tempo !== 100;
    setPlayerStatus(t(transformed ? 'preview.applying' : 'preview.loading'));
    renderPlayer();
    if (!player.analysis) loadAnalysis(player.key, seq);
    let started = false;  // playing from the heads, the rest still loading
    try {
        const response = await postApi('/api/preview', {
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ key: player.key, ...wanted }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new ServerError(data, 'preview.failed');
        if (seq !== player.seq) return;
        markPreview('answer');
        const voices = voicesFor(data);
        const bytes = data.duration * player.context.sampleRate * 2 * 4 * voices.length;
        if (!(bytes <= PREVIEW_MAX_BYTES)) throw new UiError('preview.too_long');
        const urls = {};
        const split = voices === STEMS ? null : data.guitar_split;
        for (const stem of voices) {
            urls[stem.id] = (split && split.stems[stem.id]) || (data.stems && data.stems[stem.id]);
            if (!isStemUrl(urls[stem.id])) throw new UiError('preview.bad_answer');
        }
        const scale = Number(data.scale) || 1;
        const splitScale = split ? Number(split.scale) || 1 : null;
        const weights = split ? Object.fromEntries(GUITAR_PARTS.map(p => [p.id, splitScale / scale])) : {};
        if (player.shifter) await ensureVoiceNodes(voices);
        if (seq !== player.seq) return;
        // The playing stems go on until the new ones are decoded, so a tempo
        // change has no gap: both sets in memory at once. When both would pass
        // the cap, the old ones go first and the preview is silent meanwhile.
        let resume = autoplay;
        if (player.buffers && bytes + bufferBytes(player.buffers) > PREVIEW_MAX_BYTES) {
            resume = resume || player.playing;
            pause();
            player.buffers = null;
            player.peaks = null;
            renderPlayer();
        }
        // A song just opened, key and tempo live: it starts on the stems'
        // heads. They are asked for first: the whole files would hold the
        // connections meanwhile.
        const early = player.shifter !== null && player.buffers === null;
        const heads = early ? await fetchStems(urls, PREVIEW_HEAD_BYTES).catch(() => null) : null;
        if (seq !== player.seq) return;
        const whole = fetchStems(urls).then((files) => {
            if (!started) markPreview('fetched');
            return decodeStems(files);
        });
        whole.catch(() => {});  // reported below, where it is awaited
        const head = heads ? await decodeHeads(heads) : null;
        if (seq !== player.seq) return;
        if (head) {
            markPreview('fetched');
            markPreview('decoded');
            useVoices(voices, splitScale);
            await Promise.all(voices.map(
                stem => fillNode(stem.id, head.buffers[stem.id], 0, head.length)));
            if (seq !== player.seq) return;
            markPreview('loaded');
            started = true;
            showPreview(data, wanted, heldSizes(data.duration), resume);
            if (onStart) onStart();
        }
        const buffers = await whole;
        if (seq !== player.seq) return;
        if (!head) markPreview('decoded');
        player.levels = { key: player.key, ...stemLevels(buffers) };
        const peaks = wavePeaks(buffers, scale, weights);
        if (head) {
            await joinWhole(head, buffers);
            if (seq !== player.seq) return;
            player.peaks = peaks;
            markPreview('complete');
            renderPlayer();
            return;
        }
        let shown = buffers;
        useVoices(voices, splitScale);
        if (player.shifter) {
            // The samples move to the worklets; the page keeps only the sizes.
            await Promise.all(voices.map(stem => fillNode(stem.id, buffers[stem.id])));
            if (seq !== player.seq) return;
            shown = heldSizes(data.duration);
        }
        markPreview('loaded');
        player.peaks = peaks;
        showPreview(data, wanted, shown, resume);
        markPreview('complete');
    } catch (error) {
        if (seq !== player.seq) return;
        if (started) {
            // The rest of the song never came: what plays would run out.
            stopSources();
            player.playing = false;
            player.buffers = null;
        }
        setPlayerStatus(errorText(error), true);
        renderPlayer();
    }
}

// A key change applies live; the stems are reloaded when what the server
// renders changed (the tempo, or the key without the shifter), once clicks settle.
function syncPreviewSettings() {
    applyShift();
    applyRate();
    if (!player.key || !player.wanted) return;
    const want = previewRenderSettings();
    if (player.wanted.semitones === want.semitones && player.wanted.tempo === want.tempo) return;
    clearTimeout(player.reloadTimer);
    player.reloadTimer = setTimeout(() => loadPreview(false), PREVIEW_RELOAD_DELAY_MS);
}

// The console drives the preview: mute/solo and faders.
function applyPreviewGains() {
    if (!player.nodes) return;
    const now = player.context.currentTime;
    const playing = new Set(player.voices.map(stem => stem.id));
    for (const [id, node] of Object.entries(player.nodes.stems)) {
        const db = mixer.gains[id] || 0;
        const scale = player.voiceScale[id] || player.scale;
        const gain = !playing.has(id) || isMuted(id) ? 0 : scale * 10 ** (db / 20);
        node.gain.gain.setTargetAtTime(gain, now, 0.01);
        if (node.panner) node.panner.pan.setTargetAtTime(panOf(id), now, 0.01);
    }
}

// The loop that plays: the marked section, while loop is on.
function activeLoop() {
    return player.looping && player.loop ? player.loop : null;
}

// The stretch played once and stopped at: the one marked, while loop is off.
function activeRange() {
    return !player.looping && player.loop ? player.loop : null;
}

// Only the loop button turns looping on or off: marking a stretch never does.
function setLooping(on) {
    if (on && !player.loop) {
        // Nothing marked yet: loop the next eight seconds.
        const start = currentPosition();
        const end = Math.min(player.duration, start + 8);
        player.loop = end - start >= MIN_LOOP_SECONDS ? { start, end } : null;
        player.autoLoop = player.loop;
    }
    // Those eight seconds were the button's own, not a stretch marked: they go with it.
    if (!on && player.loop && player.loop === player.autoLoop) player.loop = null;
    player.looping = on && player.loop !== null;
    if (player.playing) play();
    else renderPlayer();
}

// Mark a stretch ({start, end} in preview seconds) and go to its start;
// null lets it go and the song plays on. Looping stays as the button left it.
function markStretch(stretch) {
    player.loop = stretch;
    if (stretch) seek(stretch.start);  // and, if playing, play it from its start
    else if (player.playing) seek(currentPosition());  // played on past where it ended
    else renderPlayer();
}

// Esc: let the stretch marked go. True when there was one.
function clearStretch() {
    if (!player.loop) return false;
    markStretch(null);
    return true;
}

function play(countIn = false) {
    if (!player.buffers) return;
    const position = currentPosition();
    stopSources();
    const context = player.context;
    context.resume();
    const loop = activeLoop();
    const range = activeRange();
    let offset = position >= player.duration ? 0 : position;
    if (loop && (offset < loop.start || offset >= loop.end)) offset = loop.start;
    if (range && (offset < range.start || offset >= range.end - RANGE_END_SLACK)) offset = range.start;
    player.playedRange = range;
    player.rangeStopAt = null;
    player.rate = player.shifter ? tempo / 100 : 1;
    // A node needs its latency ahead to start on time.
    let when = context.currentTime + (player.shifter ? Math.max(0.05, player.latency) : 0.05);
    const count = countIn ? countInPlan(offset, loop) : null;
    if (count) when += count.wait;
    markPreview('sound', performance.now() + (when - context.currentTime) * 1000);
    if (player.shifter) {
        for (const stem of player.voices) {
            player.shifter[stem.id].schedule({
                active: true, input: offset, output: when, rate: player.rate,
                semitones: UNPITCHED.has(stem.id) ? 0 : semitones, formantCompensation: true,
                loopStart: loop ? loop.start : 0, loopEnd: loop ? loop.end : 0,
            });
        }
        player.shiftedTo = semitones;
        player.sources = [];
        player.startedAt = when - offset / player.rate;
        player.playFrom = offset;
        player.playedLoop = loop;
        player.playing = true;
        if (count) startCountIn(when, count);
        startClicks();
        tick();
        renderPlayer();
        return;
    }
    const sources = player.voices.map((stem) => {
        const source = context.createBufferSource();
        source.buffer = player.buffers[stem.id];
        if (loop) {
            source.loop = true;
            source.loopStart = loop.start;
            source.loopEnd = loop.end;
        }
        source.connect(player.nodes.stems[stem.id].input);
        // A stretch marked ends on the audio clock, to the sample.
        if (range) source.start(when, offset, range.end - offset);
        else source.start(when, offset);
        return source;
    });
    sources[0].addEventListener('ended', () => {
        if (player.sources !== sources) return;  // stopped, not finished
        if (range) {
            finishRange();
            return;
        }
        player.sources = [];
        player.playing = false;
        player.offset = 0;
        clearMeters();
        renderPlayer();
        songEnded();
    });
    player.sources = sources;
    player.startedAt = when - offset;
    player.playFrom = offset;
    player.playedLoop = loop;
    player.playing = true;
    if (count) startCountIn(when, count);
    startClicks();
    tick();
    renderPlayer();
}

function pause() {
    player.offset = currentPosition();
    stopSources();
    player.playing = false;
    renderPlayer();
}

// Space and ▶: with a stretch marked, stopping goes back to its start (to
// play it again from there); without one, a plain pause and go on.
function togglePlay() {
    if (!player.playing) {
        setSideOpen(false);  // playing is listening: the search drawer gets out of the way
        play(metronome.countIn);
    } else if (player.loop) stopAtStretch();
    else pause();
}

function stopAtStretch() {
    stopSources();
    player.playing = false;
    player.offset = player.loop ? player.loop.start : currentPosition();
    clearMeters();
    renderPlayer();
}

// The stretch played to its end: stopped there, back at its start.
function finishRange() {
    const range = player.playedRange;
    stopSources();
    player.playing = false;
    player.offset = player.loop ? player.loop.start : range ? range.start : 0;
    clearMeters();
    renderPlayer();
}

function stopSources() {
    stopClicks();
    if (player.shifter && player.playing) {
        for (const node of Object.values(player.shifter)) node.stop();
    }
    const sources = player.sources;
    player.sources = [];
    for (const source of sources) {
        try {
            source.stop();
        } catch {
            // never started
        }
    }
}

// Where playback is; past a loop's end it wraps, as the sources do.
function currentPosition() {
    if (!player.playing) return player.offset;
    return positionAt(player.context.currentTime);
}

// The position heard now: the speakers play what the context scheduled
// outputLatency + baseLatency ago (50 ms in Chrome, measured; more over
// Bluetooth). What is drawn (the clock, the waveform, the chords, the tab's
// cursor) and what a right click anchors follow this; the audio itself,
// seeks and loops keep currentPosition().
function heardPosition() {
    if (!player.playing || !player.context) return currentPosition();
    const context = player.context;
    const lag = Math.min(0.5, (context.outputLatency || 0) + (context.baseLatency || 0));
    return positionAt(context.currentTime - lag);
}

// The song position heard at a context time while playing (before the music
// starts, e.g. during a count-in: where it will start).
function positionAt(time) {
    let position = Math.max(player.playFrom, (time - player.startedAt) * player.rate);
    const loop = player.playedLoop;
    if (loop && position >= loop.end && loop.end > loop.start) {
        position = loop.start + (position - loop.start) % (loop.end - loop.start);
    }
    const range = player.playedRange;
    if (range) position = Math.min(range.end, position);
    return Math.min(player.duration, position);
}

function seek(seconds) {
    player.offset = Math.max(0, Math.min(player.duration, seconds));
    if (player.playing) {
        // play() starts where currentPosition() says: stop the clock there first.
        player.playing = false;
        play();
    } else {
        renderPlayer();
    }
}

function tick() {
    cancelAnimationFrame(player.frame);
    clearTimeout(player.endTimer);
    if (!player.playing) return;
    const range = player.playedRange;
    if (range && currentPosition() >= range.end) {
        finishRange();
        return;
    }
    // The stretch nodes are told when the stretch ends a little ahead: on the
    // audio clock it ends to the sample, not when a frame or a timer comes.
    if (range && player.shifter && player.rangeStopAt === null) {
        const at = player.startedAt + range.end / player.rate;
        if (at - player.context.currentTime < RANGE_STOP_AHEAD) {
            for (const node of Object.values(player.shifter)) node.stop(at);
            player.rangeStopAt = at;
        }
    }
    // Buffer sources end by themselves; the nodes play silence past the end.
    if (player.shifter && !player.playedLoop && currentPosition() >= player.duration) {
        stopSources();
        player.playing = false;
        player.offset = 0;
        clearMeters();
        renderPlayer();
        songEnded();
        return;
    }
    renderPosition();
    updatePreviewMeters();
    player.frame = requestAnimationFrame(tick);
    // Frames stop in a hidden or minimized window, and with them this check:
    // the playlist stalled at the song's end. A timer still comes, if late.
    if (player.shifter && range) {
        const left = (range.end - currentPosition()) / Math.max(player.rate, 0.01);
        const wait = player.rangeStopAt === null ? left - RANGE_STOP_AHEAD / 2 : left;
        player.endTimer = setTimeout(tick, Math.max(0, wait * 1000) + 10);
    } else if (player.shifter && !player.playedLoop) {
        const left = (player.duration - currentPosition()) / Math.max(player.rate, 0.01);
        player.endTimer = setTimeout(tick, Math.max(0, left * 1000) + 50);
    }
}

function renderPlayer() {
    const ready = player.buffers !== null;
    if (!ready && !waveSections.hidden) renderSections();
    markLoopedSection();
    playBtn.disabled = !ready;
    playBtn.setAttribute('aria-pressed', String(player.playing));
    playBtn.setAttribute('aria-label', t(player.playing ? 'player.pause' : 'player.play'));
    playIcon.setAttribute('d', player.playing ? 'M2 0h4v14H2zM8 0h4v14H8z' : 'M2 0l11 7-11 7z');
    sideCover.classList.toggle('is-spinning', player.playing);  // the disc turns while the song plays
    for (const button of [rtzBtn, backBtn, fwdBtn, loopBtn, nextBtn, masterMute]) button.disabled = !ready;
    renderPlaylistTransport();  // the floating playlist's transport too
    loopBtn.setAttribute('aria-pressed', String(player.looping));
    playerClose.hidden = player.key === null;
    playerEmpty.hidden = player.key !== null;
    wave.classList.toggle('is-ready', ready);
    renderMetronome();
    renderTrainer();
    renderSideCover();
    updateButtons();
    playerTotal.textContent = ready ? formatClock(player.duration) : '';
    if (!ready) waveRuler.replaceChildren();
    renderPosition();
}


function renderPosition() {
    const position = heardPosition();
    const count = countInNumber();
    playerTime.textContent = count === null ? formatClock(position) : String(count);
    playerTime.dataset.ghost = playerTime.textContent.replace(/\d/g, '8');
    playerTime.classList.toggle('is-counting', count !== null);
    renderBarCounter(position);
    const percent = player.duration ? Math.round(position / player.duration * 100) : 0;
    wave.setAttribute('aria-valuenow', String(percent));
    wave.setAttribute('aria-valuetext', `${formatTime(position)} / ${formatTime(player.duration)}`);
    followWave(position);
    drawWave(position);
    markChordSheet(position);
    if (typeof markLyrics === 'function') markLyrics(position);
    if (typeof markKaraoke === 'function') markKaraoke(position);
    renderMiniChord(position);
    renderPlaylistNow(position);
    followTab();
}

// The counter's bar and beat ("42.3", both from 1) where the song's bars are
// known (sheet.js songBars), and how far into the song it is, along its foot.
function renderBarCounter(position) {
    const at = player.buffers ? barBeatAt(chordTimeAt(position)) : null;
    const text = at ? `${at.bar}.${at.beat}` : '–';
    if (playerBar.textContent !== text) {
        playerBar.textContent = text;
        playerBar.dataset.ghost = text.replace(/\d/g, '8');
    }
    const share = player.duration ? Math.min(1, Math.max(0, position / player.duration)) : 0;
    playerProgress.style.transform = `scaleX(${share})`;
}

// {bar, beat} (from 1) at a song time, or null before the first bar or past the last.
function barBeatAt(time) {
    const bars = typeof songBars === 'function' ? songBars() : [];
    let lo = 0;
    let hi = bars.length;
    while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (bars[mid].start <= time) lo = mid + 1;
        else hi = mid;
    }
    const bar = bars[lo - 1];
    if (!bar || time >= bar.end) return null;
    const beat = Math.max(0, lowerBound(bar.beats, time + 1e-9) - 1);
    return { bar: lo, beat: beat + 1 };
}

function formatTime(seconds) {
    const s = Math.floor(seconds);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

// The counter's M:SS.t: minutes keep counting past 59 (60, 61...).
function formatClock(seconds) {
    const tenths = Math.floor(Math.max(0, seconds) * 10);
    const s = Math.floor(tenths / 10);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}.${tenths % 10}`;
}
