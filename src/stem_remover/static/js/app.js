// stem_remover UI: a small mixing console.
//
// This file holds the constants, the state, the page's elements and init();
// its parts are in app/ (core, songs, console, jobs, preview, session,
// metronome, compressor, waveform, sheet, lyrics, karaoke). They are classic scripts sharing one global scope,
// loaded after this one in that order (index.html, and the same in the test
// harness): a part may use another's functions only from functions called
// after the page is set up, never at its top level.
//
// Rules this file keeps:
// - Data (titles, URLs, file names, server messages) is only ever set with
//   textContent or attributes, never parsed as HTML.
// - No inline handlers or style attributes: the page's CSP forbids both.
// - Everything shown is real: meters show measured peaks from the server (or
//   live ones while previewing), the clock is the job's elapsed time, stages
//   show the server's progress.

'use strict';

// Display names are in i18n.js, as 'stem.<id>'.
const STEMS = [
    { id: 'guitar', color: '#d9483b' },
    { id: 'bass', color: '#e0a92e' },
    { id: 'drums', color: '#4b94de' },
    { id: 'vocals', color: '#9a6be0' },
    { id: 'piano', color: '#f4995e' },
    { id: 'other', color: '#4fbdb0' },
];
// The guitar cut by pan into left, centre and right (console.js "Guitar pan"):
// three strips the console plays in place of the guitar's, once made for a song.
const GUITAR_PARTS = [
    { id: 'guitar_l', color: '#e8735f' },
    { id: 'guitar_c', color: '#d9483b' },
    { id: 'guitar_r', color: '#b5342a' },
];
const MAX_SONGS = 20;
const FORMATS = ['mp3', 'wav', 'flac'];  // the export formats, as the server takes them
// Stems the key change leaves alone (stem_remover.pitch.UNPITCHED).
const UNPITCHED = new Set(['drums']);
const GAIN_MIN_DB = -60;
const GAIN_MAX_DB = 12;
const SEMITONES_MIN = -5;  // same range as the server's stem_remover.pitch
const SEMITONES_MAX = 5;
const TEMPO_MIN = 25;  // percent, same range and step as stem_remover.pitch
const TEMPO_MAX = 200;
const TEMPO_DEFAULT_BPM = 120;  // shown with no song (or no analysis) to count from
const TEMPO_STEP = 1;  // whole percents (the console steps by 5 BPM)
const TEMPO_BPM_STEP = 5;
const METER_FLOOR_DB = -60;
const STAGES = ['download', 'separate', 'join', 'complete'];
const MAX_LOG_LINES = 200;
// A preview holds every stem decoded as float32: cap it. 4 GB holds the longest song
// the server separates (limits.MAX_SONG_SECONDS, 30 min: 3.8 GB in six stems; 22 min
// with the guitar's three parts). 1.5 GB (11.8 min) refused a 13.5 min song.
const PREVIEW_MAX_BYTES = 4e9;
// A song starts playing on the first bytes of each stem (13 s of MP3 320) while
// the rest loads; the last frames of a cut file are not played from it.
const PREVIEW_HEAD_BYTES = 512 << 10;
const PREVIEW_HEAD_SPARE = 4608;  // samples: four MP3 frames
const STEM_FETCH_TRIES = 3;
// The rate of every cached stem. A context at the device's rate (often 48 kHz)
// resampled them while decoding: 8% more memory and 40% slower (measured).
const STEM_RATE = 44100;
// Chords the analysis names (stem_remover.analysis.QUALITIES); "5" is a power chord.
const CHORD_QUALITIES = ['maj', 'min', '5'];
const MAX_SECTIONS = 500;
const MAX_CHORDS = 20000;  // a 30-minute song changing chord every beat at 200 BPM is 6000
const MIN_SECTION_SECONDS = 0.5;  // the shortest section the server exports
const PREVIEW_RELOAD_DELAY_MS = 600;  // wait for the last key/tempo click
const SKIP_SECONDS = 10;
const WAVE_COLUMNS = 9600;  // enough for WAVE_ZOOM_MAX at a pixel pair per bar
const WAVE_STRIDE = 8;      // samples read per column step: enough for a picture
const MIN_LOOP_SECONDS = 0.5;
// A stretch marked and played once: play from this close to its end starts it over,
// and the stretch nodes are told when it ends this far ahead (seconds).
const RANGE_END_SLACK = 0.05;
const RANGE_STOP_AHEAD = 0.25;
// The server's stem order (stems.STEMS): result names list stems in it.
const SERVER_STEM_ORDER = ['vocals', 'drums', 'bass', 'guitar', 'piano', 'other'];

// State
//
// Songs, in the order they were added. A song is pending until it is
// separated (key === null); then it can be previewed, given its own console
// settings and ticked for export:
// { id, kind: 'youtube'|'file', url, file, label, key, model, title,
//   settings: null | console settings of its own, checked, exported,
//   error: null | the server's {code, params, error} for its last failure }
let songs = [];
let nextSongId = 1;
let perSong = true;       // each song keeps its own console settings (always, since 2026-11-20)
let editing = null;       // the song whose settings the console shows, or null: the global ones
let globalSettings = null;  // the global settings while the console shows a song's
// The jobs under way, by kind: a separation and an export can run at once
// (the server queues exports apart). Each is { id, kind, submitted: its songs
// in the server's order, cancelling: Cancel was pressed (it runs until the
// server says so), stages, stage, step, status, startedAt }.
const jobs = { separate: null, export: null };
let shownJob = null;      // the job the activity line follows: the latest started
let resultJobId = null;   // the finished export whose ZIP can be downloaded
let socket = null;
let mode = 'mix';      // 'mix' | 'stems'
let format = 'mp3';    // one of FORMATS
let semitones = 0;     // every stem but the drums, both modes
let tempo = 100;       // percent, every stem, both modes
let model = 'htdemucs_6s';  // 'htdemucs_6s' (Demucs) | 'bs_roformer_sw' (BS-RoFormer: only once accepted)
let system = null;     // /api/system: where songs are separated, per model
// The console's settings: the global ones, or those of the song being edited.
const mixer = {
    muted: new Set(['vocals']),  // same default as the API: karaoke
    solo: null,
    gains: Object.fromEntries([...STEMS, ...GUITAR_PARTS].map(s => [s.id, 0])),
    pans: Object.fromEntries([...STEMS, ...GUITAR_PARTS].map(s => [s.id, 0])),  // -1 (L) .. 1 (R)
};
// Pending songs of the running separation: song id -> { phase, percent },
// phase 'fetching' | 'separating' | 'done'; absent means queued.
let songProgress = new Map();
const progressViews = new Map();  // song id -> its progress row, while listed
let jobStartedAt = null;
let clockTimer = null;
let lastLogged = null;
const strips = {};  // stem id -> its elements
const player = {
    title: '',        // the title the server gave the song loaded (renderClipTitle)
    context: null,
    nodes: null,      // { master, masterAnalysers, pitchBus, delays, stems: { id: { gain, analysers } } }
    shifter: null,    // the live pitch shifter (Signalsmith Stretch), once attached
    shifterReady: null,  // Promise of the shifter, or of null without one
    shiftedTo: null,  // the semitones the shifter was last told
    key: null,        // the song loaded, by its stem cache key
    wanted: null,     // { semitones, tempo } last asked for
    settings: null,   // { semitones, tempo } of the stems loaded
    buffers: null,    // stem id -> AudioBuffer
    scale: 1,
    duration: 0,
    sources: [],
    playing: false,
    offset: 0,        // position while paused, seconds
    startedAt: 0,     // context time at which position 0 played
    seq: 0,           // drops answers to requests that were superseded
    reloadTimer: null,
    frame: null,
    endTimer: null,   // tick() once the song should end: frames stop in a hidden window
    peaks: null,      // the whole song's peak per waveform column, 0..1
    levels: null,     // {key, seconds, hop, stems: {guitar, bass: dB per hop}} (stemLevels)
    // { start, end } in seconds: the stretch marked (on the waveform, a part, the tab).
    // Marking never loops: with loop off it plays once and stops back at its start.
    loop: null,
    looping: false,   // the loop button, and nothing else, turns this on
    autoLoop: null,   // the `loop` the loop button made itself (the next 8 s): goes with it
    playedLoop: null, // the stretch the sources loop, while playing
    playedRange: null, // the stretch the sources stop at the end of, while playing
    rangeStopAt: null, // context time the stretch nodes were told to stop at
    playFrom: 0,      // where the last play() started: shown during its count-in
    rate: 1,          // song seconds per context second (live tempo)
    latency: 0,       // the stretch nodes' latency, seconds
    analysis: null,   // { bpm, beats (s at 100% tempo), key, mode, confidence }
    guitarPan: null,  // { verdict, confidence, spans } (console.js "Guitar pan")
    voices: STEMS,    // what plays: the stems, or the guitar's parts in its place
    voiceScale: {},   // voice id -> its files' scale, when not `scale` (the guitar's parts)
    splitting: false, // the guitar is being cut by pan or put back
    countIn: null,    // { clicks: [context times], start } while counting in
};

// DOM
const $ = (id) => document.getElementById(id);
const searchInput = $('searchInput');
const searchBtn = $('searchBtn');
const searchResults = $('searchResults');
const fileInput = $('fileInput');
const inputHint = $('inputHint');
const urlList = $('urlList');
const playlistBox = $('playlist');
const playlistCount = $('playlistCount');
const playlistPlay = $('playlistPlay');
const playlistPick = $('playlistPick');
const playlistAdd = $('playlistAdd');
const playlistSave = $('playlistSave');
const playlistManage = $('playlistManage');
const listChangesDialog = $('listChangesDialog');
const listChangesText = $('listChangesText');
const listsDialog = $('listsDialog');
const listsRows = $('listsRows');
const listsEmpty = $('listsEmpty');
const listsSaveCopy = $('listsSaveCopy');
const listsClose = $('listsClose');
const playlistEmpty = $('playlistEmpty');
const playlistRows = $('playlistRows');
const playlistHead = $('playlistHead');
const playlistFloat = $('playlistFloat');
const playlistNowCover = $('playlistNowCover');
const playlistNowTrack = $('playlistNowTrack');
const playlistNowArtist = $('playlistNowArtist');
const playlistNowBar = $('playlistNowBar');
const playlistNowFill = $('playlistNowFill');
const playlistNowWave = $('playlistNowWave');
const playlistNowPlayed = $('playlistNowPlayed');
const playlistNowParts = $('playlistNowParts');
const playlistSplit = $('playlistSplit');
const shortcutsList = $('shortcutsList');
const playlistNowTime = $('playlistNowTime');
const playlistNowTotal = $('playlistNowTotal');
const playlistPrev = $('playlistPrev');
const playlistBack = $('playlistBack');
const playlistToggle = $('playlistToggle');
const playlistToggleIcon = $('playlistToggleIcon');
const playlistFwd = $('playlistFwd');
const playlistNext = $('playlistNext');
const songMenu = $('songMenu');
const insertMenu = $('insertMenu');
const pickDialog = $('pickDialog');
const pickTitle = $('pickTitle');
const pickClose = $('pickClose');
const pickState = $('pickState');
const pickGrid = $('pickGrid');
const sidePanel = $('side');
const pendingList = $('pendingList');
const libraryByArtist = $('libraryByArtist');
const libraryBySong = $('libraryBySong');
const libraryTools = $('libraryTools');
const librarySearch = $('librarySearch');
const libraryReverse = $('libraryReverse');
const libraryHead = $('libraryHead');
const librarySort = $('librarySort');
const stripsContainer = $('strips');
const trainerBtn = $('trainerBtn');
const trainerFrom = $('trainerFrom');
const trainerStep = $('trainerStep');
const trainerReps = $('trainerReps');
const trainerTo = $('trainerTo');
const trainerInfo = $('trainerInfo');
const modelDemucs = $('modelDemucs');
const modelRoformer = $('modelRoformer');
const modelHint = $('modelHint');
const deviceTag = $('deviceTag');
const langEs = $('langEs');
const langEn = $('langEn');
const settingsBtn = $('settingsBtn');
const quitBtn = $('quitBtn');
const quitOverlay = $('quitOverlay');
const activity = $('activity');
const activityClose = $('activityClose');
const settingsDialog = $('settingsDialog');
const prefsNav = $('prefsNav');
const fullscreenToggle = $('fullscreenToggle');
const settingsClose = $('settingsClose');
const prefModels = $('prefModels');
const prefVersion = $('prefVersion');
const prefCode = $('prefCode');
const ytdlpUpdate = $('ytdlpUpdate');
const ytdlpRestart = $('ytdlpRestart');
const ytdlpStatus = $('ytdlpStatus');
const ytdlpDialog = $('ytdlpDialog');
const ytdlpOffer = $('ytdlpOffer');
const ytdlpDialogStatus = $('ytdlpDialogStatus');
const ytdlpDialogClose = $('ytdlpDialogClose');
const ytdlpDialogCancel = $('ytdlpDialogCancel');
const ytdlpDialogRestart = $('ytdlpDialogRestart');
const ytdlpDialogUpdate = $('ytdlpDialogUpdate');
const donateBtn = $('donateBtn');
const donateDialog = $('donateDialog');
const donateClose = $('donateClose');
const donateCancel = $('donateCancel');
const donateLink = $('donateLink');
const demoDialog = $('demoDialog');
const demoDialogClose = $('demoDialogClose');
const demoOffer = $('demoOffer');
const demoDialogStatus = $('demoDialogStatus');
const demoDecline = $('demoDecline');
const demoAccept = $('demoAccept');
const demoBox = $('demoBox');
const demoDesc = $('demoDesc');
const demoGet = $('demoGet');
const demoStatus = $('demoStatus');
const optinDialog = $('optinDialog');
const optinDialogClose = $('optinDialogClose');
const optinTitle = $('optinTitle');
const optinText = $('optinText');
const optinStatus = $('optinStatus');
const optinCancel = $('optinCancel');
const optinAccept = $('optinAccept');
const roformerSwitch = $('roformerSwitch');
const modelChoice = $('modelChoice');
const roformerChoice = $('roformerChoice');
const roformerDesc = $('roformerDesc');
const lyricsWords = $('lyricsWords');
const youtubeSwitch = $('youtubeSwitch');
const youtubeInputs = $('youtubeInputs');
const youtubeOff = $('youtubeOff');
const youtubeOffBtn = $('youtubeOffBtn');
const ytdlpBox = $('ytdlpBox');
const legalDialog = $('legalDialog');
const legalClose = $('legalClose');
const legalFirst = $('legalFirst');
const legalText = $('legalText');
const legalVersion = $('legalVersion');
const legalAccept = $('legalAccept');
const legalDecline = $('legalDecline');
const legalOpen = $('legalOpen');
const cacheUsage = $('cacheUsage');
const cacheLimit = $('cacheLimit');
const beatModel = $('beatModel');
const libraryFolderNow = $('libraryFolderNow');
const libraryFolderInput = $('libraryFolderInput');
const libraryFolderSave = $('libraryFolderSave');
const libraryFolderDefault = $('libraryFolderDefault');
const libraryFolderHint = $('libraryFolderHint');
const chordTheme = $('chordTheme');
const appTheme = $('appTheme');
const logoStyle = $('logoStyle');
const fxToggle = $('fxToggle');
const subdivisionChoice = $('subdivisionChoice');
const chordGridChoice = $('chordGridChoice');
const noteNamesChoice = $('noteNamesChoice');
const liveFold = $('liveFold');
const sectionsBtn = $('sectionsBtn');
const pitchDown = $('pitchDown');
const pitchUp = $('pitchUp');
const pitchValue = $('pitchValue');
const tempoDown = $('tempoDown');
const tempoUp = $('tempoUp');
const tempoValue = $('tempoValue');
const tempoChange = $('tempoChange');
const masterMeters = $('masterMeters');
const masterPeak = $('masterPeak');
const masterGain = $('masterGain');
const masterMute = $('masterMute');
const separateBtn = $('separateBtn');
const exportBtn = $('exportBtn');
const practiceModes = $('practiceModes');
const exportSummary = $('exportSummary');
const exportGlobal = $('exportGlobal');
const exportFx = $('exportFx');
const exportEach = $('exportEach');
const exportCount = $('exportCount');
const cancelBtn = $('cancelBtn');
const downloadBtn = $('downloadBtn');
const newProcessBtn = $('newProcessBtn');
const activityStatus = $('activityStatus');
const activityPercent = $('activityPercent');
const activityBar = $('activityBar');
const activityFill = $('activityFill');
const activityClock = $('activityClock');
const logBtn = $('logBtn');
const logPanel = $('logPanel');
const logClose = $('logClose');
const eventLog = $('eventLog');
const playBtn = $('playBtn');
const playIcon = $('playIcon');
const playerTitle = $('playerTitle');
const waveZoom = $('waveZoom');
const wave = $('wave');
const waveCanvas = $('waveCanvas');
const waveRuler = $('waveRuler');
const waveSections = $('waveSections');
const playerEmpty = $('playerEmpty');
const playerTime = $('playerTime');
const playerTotal = $('playerTotal');
const playerBar = $('playerBar');
const playerProgress = $('playerProgress');
const chordViewBtn = $('chordViewBtn');
const chordView = $('chordView');
const chordSheetRows = $('chordSheetRows');
const chordSheetEmpty = $('chordSheetEmpty');
const chordLive = $('chordLive');
const capoRow = $('capoRow');
const capoSelect = $('capoSelect');
const capoHint = $('capoHint');
const chordSource = $('chordSource');
const liveNow = $('liveNow');
const liveNext = $('liveNext');
const liveBeats = $('liveBeats');
const miniChord = $('miniChord');
const miniNote = $('miniNote');
const playerStatus = $('playerStatus');
const playerClose = $('playerClose');
const rtzBtn = $('rtzBtn');
const backBtn = $('backBtn');
const fwdBtn = $('fwdBtn');
const loopBtn = $('loopBtn');
const nextBtn = $('nextBtn');
const metroBtn = $('metroBtn');
const countBtn = $('countBtn');
const metroNote = $('metroNote');
const noteMenu = $('noteMenu');
const metroLevel = $('metroLevel');
const metroInfo = $('metroInfo');
const metroScale = $('metroScale');
const metroGain = $('metroGain');
const metroBpm = $('metroBpm');
const exportDialog = $('exportDialog');
const exportClose = $('exportClose');
const exportCancel = $('exportCancel');
const exportGo = $('exportGo');
const exportProblemLine = $('exportProblemLine');
const trainerDialog = $('trainerDialog');
const trainerClose = $('trainerClose');
const trainerCancel = $('trainerCancel');
const trainerStart = $('trainerStart');
const sideCover = $('sideCover');
const sideCoverArt = $('sideCoverArt');
const sideCoverCaption = $('sideCoverCaption');
const exportMix = $('exportMix');
const exportStems = $('exportStems');

function init() {
    initSocket();
    loadSystem();
    initSidePanel();
    initLegal();
    // The legal notice is accepted before the backups may offer a session (both are modal).
    loadLibrary().then(restoreSession).then(resumeJob).then(askLegal).then(offerDemo).then(initBackup);
    // The audio graph and its six worklets are built before the first click
    // (0.4 s of a cold start, measured); the context stays suspended until one.
    ensureAudio();
    window.addEventListener('beforeunload', warnBeforeLeaving);
    buildMixer();
    renderLanguage();
    setStatus(() => t('status.ready'));

    langEs.addEventListener('click', () => setLanguage('es'));
    langEn.addEventListener('click', () => setLanguage('en'));
    initSettings();
    initAtril();

    searchBtn.addEventListener('click', searchYouTube);
    searchInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') searchYouTube(); });
    fileInput.addEventListener('change', addFiles);
    initLibraryTools();
    initPlaylist();
    initSongMenu();
    initPicker();

    modelDemucs.addEventListener('click', () => setModel('htdemucs_6s'));
    modelRoformer.addEventListener('click', async () => {
        if (await askOptin('roformer')) setModel('bs_roformer_sw');
    });
    pitchDown.addEventListener('click', () => setSemitones(semitones - 1));
    pitchUp.addEventListener('click', () => setSemitones(semitones + 1));
    tempoDown.addEventListener('click', () => stepTempo(-1));
    tempoUp.addEventListener('click', () => stepTempo(1));
    initTempoValue();

    separateBtn.addEventListener('click', startSeparation);
    initExportDialog();
    initPracticeModes();
    cancelBtn.addEventListener('click', cancelJob);
    logBtn.addEventListener('click', () => {
        if (settingsDialog.open) settingsDialog.close();  // the log opens over the window
        setLogOpen(logPanel.hidden);
    });
    activityClose.addEventListener('click', closeActivity);
    logClose.addEventListener('click', () => setLogOpen(false));
    logPanel.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') setLogOpen(false);
    });
    downloadBtn.addEventListener('click', downloadResults);
    newProcessBtn.addEventListener('click', resetApp);

    playBtn.addEventListener('click', togglePlay);
    playerClose.addEventListener('click', closePreview);
    rtzBtn.addEventListener('click', previousSong);
    backBtn.addEventListener('click', () => seek(currentPosition() - SKIP_SECONDS));
    fwdBtn.addEventListener('click', () => seek(currentPosition() + SKIP_SECONDS));
    loopBtn.addEventListener('click', () => setLooping(!player.looping));
    nextBtn.addEventListener('click', nextSong);
    masterMute.addEventListener('click', toggleMasterMute);
    initSplitters();
    initMetronome();
    initTrainer();
    initOptins();
    initDemo();
    initYtDlp();
    initDonate();
    initChordSheet();
    initLyrics();
    initKaraoke();
    initWave();
    initMasterInserts();
    initTabs();
    document.addEventListener('keydown', onShortcut);
    document.addEventListener('keyup', onShortcutUp);
    document.addEventListener('visibilitychange', onVisible);

    renderSongs();
    renderMixer();
    resetProgress();
}

document.addEventListener('DOMContentLoaded', init);
