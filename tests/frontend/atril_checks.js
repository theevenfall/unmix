// Checks for the tablet page (tests/test_atril_page.py renders templates/atril.html
// with a fake Socket.IO, these checks at the end). The computer's state and library
// carry markup: it must show as text and never run.

'use strict';

window.pwned = window.pwned || [];
const atrilLines = [];
const check = (name, ok) => atrilLines.push((ok ? 'PASS ' : 'FAIL ') + name);
const HOSTILE = '<img src=x onerror="window.pwned.push(1)"><script>window.pwned.push(2)</script>';
const KEY_A = 'y' + 'a'.repeat(64);
const KEY_B = 'y' + 'b'.repeat(64);

function fire(event, data) {
    for (const handler of window.fakeSocket.handlers[event] || []) handler(data);
}

function sent(name) {
    return window.fakeSocket.commands.filter(c => c.name === name);
}

document.addEventListener('DOMContentLoaded', () => setTimeout(() => {
    try {
        lang = 'es';
        setAtrilLanguage('es');
        check('the drums page opens the stage, not the picker',
              !document.getElementById('atrilStage').hidden && document.getElementById('atrilPicker').hidden);
        check('without a connection it says so', !document.getElementById('atrilOverlay').hidden
              && document.getElementById('atrilOverlayText').textContent === t('atril.offline'));
        check('without a connection it offers a reload and says to scan again if the address moved',
              !document.getElementById('atrilRetry').hidden && !document.getElementById('atrilOverlayHint').hidden);
        fire('connect');
        check('connected but no computer: no reload offered', document.getElementById('atrilRetry').hidden
              && document.getElementById('atrilOverlayHint').hidden);
        fire('host', { present: true });
        check('connected with the computer, the overlay goes', document.getElementById('atrilOverlay').hidden);
        fire('library', [
            { key: KEY_A, title: HOSTILE, artist: HOSTILE, track: HOSTILE },
            { key: KEY_B, title: 'Plain', artist: null, track: null },
            { key: '../../etc/passwd', title: 'bad key' },
            null,
        ]);
        const state = {
            v: 1,
            song: { key: KEY_A, title: HOSTILE, loaded: true, duration: 200 },
            transport: { playing: false, origin: null, rate: 1, play_from: 0, offset: 50, duration: 200,
                         loop: null, marked: null, looping: false, counting: false },
            mixer: { muted: ['vocals'], solo: null, gains: { drums: -6, bass: 0 }, practice: [],
                     voices: ['guitar', 'bass', 'drums', 'vocals', 'piano', 'other', HOSTILE] },
            semitones: 2, tempo: 90, bpm: 120,
            click: { on: false, count_in: true, db: 0, note: 'nonsense' },
            playlist: { keys: [KEY_B, KEY_A, 'nonsense'], at: 1, name: null, unsaved: true },
            lists: [HOSTILE, 'Ensayo', 42],
            theme: 'neon',
        };
        fire('state', state);
        check('your track is muted on arriving: the practice mode is asked for',
              JSON.stringify(sent('practice').map(c => c.args)) === JSON.stringify([{ stems: ['drums'] }]));
        check('markup in titles shows as text',
              document.getElementById('atrilTitle').textContent === HOSTILE
              && document.querySelectorAll('#atrilStage img, #atrilStage script').length === 0);
        check('the facts: tempo, key and percent',
              document.getElementById('atrilFacts').textContent === '♩ 108 · +2 st · 90%');
        check('the paused position is shown', document.getElementById('atrilTime').textContent === '0:50');
        // The song's pack: parts, bars of 2 s with 4 beats, a waveform.
        const bars = [];
        for (let k = 0; k < 100; k++) bars.push({ start: k * 2, end: k * 2 + 2, beats: [0, 0.5, 1, 1.5].map(b => k * 2 + b) });
        fire('song', { v: 1, key: KEY_A, loaded: true, duration: 200, peaks: Array.from({ length: 1200 }, (_, i) => i % 256),
                       sections: [{ start: 0, end: 40, label: 0, name: 'A Intro' }, { start: 40, end: 120, label: 9, name: HOSTILE },
                                  { start: 120, end: 200, label: 2, name: 'C Chorus' }, { start: 'x', end: 3, label: 1, name: 'bad' }],
                       bars, chords: [], lyrics: [] });
        check('the counter shows bar and beat', document.getElementById('atrilBar').textContent === '26.1');
        check('drums: the part playing, as text, in its colour',
              document.getElementById('drumsPart').textContent === HOSTILE
              && document.getElementById('drumsPart').classList.contains('section--1'));
        check('drums: the next part and how many bars to it: ' + document.getElementById('drumsNext').textContent,
              document.getElementById('drumsNext').textContent === t('atril.next_part_in', { name: 'C Chorus', bars: 34 }));
        check('drums: a dot per beat, the first lit',
              document.querySelectorAll('#drumsBeats .atril-beat').length === 4
              && document.querySelector('#drumsBeats .atril-beat').classList.contains('is-on'));
        check('the parts under the waveform: a bad one left out, all as text',
              document.querySelectorAll('#atrilSections .section').length === 3
              && document.querySelectorAll('#atrilSections img, #atrilSections script').length === 0);
        window.fakeSocket.commands.length = 0;
        document.querySelector('#atrilSections .section:last-child').click();
        check('tapping a part goes there', JSON.stringify(sent('seek').map(c => c.args)) === JSON.stringify([{ seconds: 120 }]));
        check("the computer's theme is used", document.body.dataset.appTheme === 'neon');
        check('six strips and the click: an unknown voice is left out',
              document.querySelectorAll('.atril-strip').length === 7
              && document.querySelectorAll('.atril-strip.strip--click').length === 1);
        check('a fader shows its dB', [...document.querySelectorAll('.atril-strip .readout')].map(e => e.textContent)
              .join() === '0.0,0.0,−6.0,0.0,0.0,0.0,0.0');
        check('the click on the drums screen: off, its level, a quarter',
              document.getElementById('drumsClickOn').getAttribute('aria-pressed') === 'false'
              && document.getElementById('drumsClickDb').textContent === '0.0'
              && document.querySelectorAll('#drumsNotes .seg').length === 4
              && document.querySelectorAll('#drumsNotes [aria-pressed="true"]').length === 0);
        check('the muted strip is pressed, and the click strip M while the click is off',
              document.querySelectorAll('.atril-strip:not(.strip--click) .btn-mute[aria-pressed="true"]').length === 1
              && document.querySelector('.strip--click .btn-mute').getAttribute('aria-pressed') === 'true');
        check('only good keys are listed', document.querySelectorAll('#atrilPlaylist li').length === 2);
        check('the saved lists are text, numbers dropped',
              [...document.getElementById('atrilLists').options].map(o => o.textContent).join('|')
              === [t('atril.list_current'), HOSTILE, 'Ensayo'].join('|'));
        check('an unsaved list is said', !document.getElementById('atrilListNote').hidden);

        window.fakeSocket.commands.length = 0;
        document.getElementById('atrilPlay').click();
        document.getElementById('atrilFwd').click();
        document.getElementById('atrilKeyUp').click();
        document.getElementById('atrilKeyUp').click();
        document.getElementById('atrilTempoDown5').click();
        document.getElementById('atrilCountIn').click();
        document.getElementById('atrilMine').click();
        document.getElementById('drumsClickUp').click();
        document.getElementById('drumsClickUp').click();
        document.querySelectorAll('#drumsNotes .seg')[2].click();
        document.getElementById('drumsClickOn').click();
        const names = window.fakeSocket.commands.map(c => c.name + JSON.stringify(c.args)).join(' ');
        check('the buttons send their commands: ' + names, names === [
            'toggle{}', 'skip{"seconds":10}', 'semitones{"value":3}', 'semitones{"value":4}',
            'tempo{"value":85}', 'count_in{"on":false}', 'practice{"stems":["drums"]}',
            'click_db{"db":2}', 'click_db{"db":4}', 'click_note{"note":"eighth","mod":"triplet"}', 'click{"on":true}',
        ].join(' '));
        window.fakeSocket.commands.length = 0;
        document.getElementById('atrilLists').value = 'Ensayo';
        document.getElementById('atrilLists').dispatchEvent(new Event('change'));
        check('a saved list does not replace an unsaved one', sent('playlist_load').length === 0);
        document.getElementById('atrilListClear').click();
        const armed = sent('playlist_clear').length === 0;
        document.getElementById('atrilListClear').click();
        check('VACIAR asks for a second tap', armed && sent('playlist_clear').length === 1);

        document.getElementById('atrilSongsBtn').click();
        const rows = document.querySelectorAll('#atrilLibrary li');
        check('the library lists good keys only, as text', rows.length === 2
              && document.querySelectorAll('#atrilLibrary script').length === 0);
        const covers = [...document.querySelectorAll('#atrilLibrary img')].map(i => i.getAttribute('src'));
        check('covers come from the song keys', covers.every(src => /^\/api\/library\/y[ab]{64}\/cover$/.test(src)));
        document.getElementById('atrilSearch').value = 'plain';
        document.getElementById('atrilSearch').dispatchEvent(new Event('input'));
        check('searching narrows the library', document.querySelectorAll('#atrilLibrary li').length === 1);
        window.fakeSocket.commands.length = 0;
        document.querySelector('#atrilLibrary .atril-row__main').click();
        check('tapping a song plays it and closes the sheet', sent('listen').length === 1
              && sent('listen')[0].args.key === KEY_B && document.getElementById('atrilSongsSheet').hidden);

        fire('state', { ...state, transport: { ...state.transport, playing: true, origin: AtrilClock.local() - 5000,
                                               offset: null } });
        check('playing: the time runs from the shared clock',
              document.getElementById('atrilTime').textContent === '0:05'
              && document.getElementById('atrilPlay').getAttribute('aria-pressed') === 'true');
        const tunings = cleanTab({ tunings: { 0: [64, 59, 55, 50, 45, 40, 35], 1: [43, 'x'], 2: [500], x: [40], 3: '40' } }).tunings;
        check("the tab's tunings from the computer are checked",
              JSON.stringify(tunings) === '{"0":[64,59,55,50,45,40,35]}'
              && JSON.stringify(cleanTab({ tunings: [[40]] }).tunings) === '{}'
              && JSON.stringify(cleanTab({}).tunings) === '{}');
        fire('host', { present: false });
        check('the computer gone: the page says to open unMIX',
              document.getElementById('atrilOverlayText').textContent === t('atril.no_host'));
        fire('state', { v: 2 });
        check('a state of another version is ignored', atril.state === null);
    } catch (error) {
        check('the checks ran to the end: ' + error + ' ' + error.stack, false);
    }
    setTimeout(() => {
        check('no injected script ran', window.pwned.length === 0);
        document.getElementById('atrilOut').textContent = atrilLines.join('\n');
    }, 500);
}, 50));
