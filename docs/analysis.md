# Analysis: beats, tempo, chords, sections and the chord views

What `analysis.py` computes and how it was tuned against tabs, what was tried and dropped, and how the page reads chords by bars (bar grid, chord sheet, chords from tabs).


Metronome (`analysis.py`): beats/tempo/key are computed once per song from its
cached stems (after separating, or on the first preview) into `analysis.json` next to
`meta.json`; bump `analysis.VERSION` when results change. Beat times include the measured
`_ONSET_DELAY` (34 ms); re-measure it if the onset envelope changes. The tracker's beats
are then put at quarter notes (`_quarter_beats`): kick stronger halfway between beats means
half notes (beats on the snare), every other beat weak in kick and snare at 130+ BPM means
eighths; snare 3.5x stronger on the beats than halfway with the kick no weaker halfway (a
double bass on every eighth) means half notes on 2 and 4: moved half a beat, onto 1 and 3
(song A; the only one of 34 cached songs it moves). Against 23 tabs' tempos (2026-11): 14 -> 20 right. A ternary feel (the rhythm's
autocorrelation at three tracked beats `_TRIPLE_AC` times that at one: a 6/8 ballad
2.09, every other of 34 songs at most 1.50) takes every 1.5 tracked beats (`_ternary_beats`,
the phase the kick and bass mark; tracking again at 2/3 tempo lost the beats in its drumless
intro: hits 54 -> 43%): 21 of 23 right; that song's root -0.7, two notes -2.0, hits 54 -> 47%,
odd chords 2 -> 0%, the rest untouched (2026-11-19). Still wrong, nothing tells them apart:
song B (tracked 123, eighths: its alternation 0.58 would halve it, but under
`_EIGHTHS_BPM`, and song C, right at 117, alternates 0.46) and song D (4/3:
its 4/3 autocorrelation 0.51, song E's the same, song F's 0.61, both right).
20 more songs (a library, tempo only: the middle half of each tab's quarters as the
DTW lines them up): 13 right; 2/3 too slow
(a dotted quarter taken for the beat) in song G, song H (3/4) and song I
song I, double in song J, half in song A (its tab counts the 250 BPM
pulse), x0.8 in song K (tempo changes). The autocorrelation at 2/3 of the beat marks
the first three (0.56-1.02, the others 0.22 at most) but also song F (0.80, right) and
song D (0.73): no rule taken. `_TRIPLE_AC` moves none of the 20 (at most 1.01).
Sections keep the tracker's own beats (tuned on
them). The beats are then evened out (`_even_beats`: each put where the 4 before and after
say, unless those disagree, i.e. the pulse itself jumped); chords and sections are read on
the beats as tracked and moved with them (`_moved`).
Beats (2026-11-24, `beats/`, analysis.VERSION 15): the beats clicked and each bar's first beat
come from Beat This! (CPJKU, ISMIR 2024; code vendored, MIT, final0 weights, 81 MB, downloaded on
first use and checked by size and SHA-256, kept as safetensors), heard on the six stems summed. It
runs once per song in a process of its own (`python -m stem_remover.beats`; 0.4 s on the GPU, 6 s
on the CPU for 5.4 min), so the server never imports torch. The tracker above still runs: chords
and sections are read on its beats (tuned on them: on the model's, root 73.3 -> 72.1%, song D
-26, parts F 0.546 -> 0.523), then snapped onto the model's within `_SNAP` (a quarter beat; without
it, chords lasting an odd number of beats 4.1 -> 18.4%). `beat_source` says which beats a song has.
Runs of beats under `_DOUBLED` of the pulse (the model going to eighths a while: two fast
songs) keep every other one, the stronger half; a song over `_MAX_BPM` is halved first.
Measured by ear (blind A/B, 16 songs where the two differed): the model better in 13, as good in 2
(song B, song G), worse in 1 (song I). A check with the drums' attacks as the judge
disagreed in metal with double kick (song L, song M, song N): the ear decides. Without the
weights (no network) the analysis keeps the tracker's beats and tries the model a day later
(`MODEL_RETRY`, `beat_tried`). The model is opt-in (`optin.BEAT_MODEL`: off until the user
accepts its notice, `beat_model: true` in settings.json, POST `/api/optin`); off, it is never run
nor downloaded, and each song is
analysed again when next asked for, as the switch says (`_fresh`); made while off, a song is redone
with the model at once when it is turned back on.
All of it was measured against tabs (root, two notes, sections F, tempo, how even the beats
are, beats on the pitched stems' attacks, chords of odd length), with references (24 songs'
bar chords and markers, made from tabs) kept out of the repo: measure every change here the
same way, on more than one song. 2026-11-15, evening:
typical beat-to-beat difference 1.35 -> 0.48% of a beat, beats within 20 ms of a guitar/piano/
other attack 43.8 -> 47.0%; root 73.63 -> 73.35% with the very same chords, moved by ms (one song
alone -5.8: 38 of its 70 reference instants sit within 100 ms of a chord change).
Chords lasting an odd number of beats cost `_CHORD_ODD` (0.3: changes on
the bar and half way, as a song book): 34 -> 4% of chord time in such chords, root 73.35 ->
73.28%, two notes 81.38 -> 80.97%. Tried and dropped there: folding pitch classes on each
song's own tuning (root 73.6 -> 71.9%); no chord setting in a grid beat the current ones. In `app.js`, clicks
are scheduled on the audio clock (`scheduleClicks`) with `outputLatency()` added, so they
stay with the shifter-delayed stems; beat times scale by `100 / tempo` heard.
Chords (`analysis.chords`): the triad or power chord (`QUALITIES`) of whole stretches of
beats, by segmentation DP: each beat's fit to the stretch's chord summed (an arpeggio is
its chord), each new chord costing `_CHORD_SWITCH`; touching stretches on one root join
(A, A5, A is A). Templates hold each note's fifth at `_CHORD_HARMONIC` (its third
harmonic; distortion made fifths pass for roots): +1.3 root, +2.9 compatible on 24 tabs,
thirds of triads 85 -> 91% right, but power chords now show as triads (13% -> 1% as "5").
A low-register (70-250 Hz) root cue added nothing (+0.3). Notes from every pitched stem, the bass's root adding `_BASS_ROOT`, each
beat's chroma sharpened (`_CHORD_SHARPEN`), repeats of a section blended (`_like_repeats`).
Power chords (2026-11-19, the eval's new `exact`: root and quality as the tab's, "5" where its
notes have no third; 54% of the reference bars are "5", the analysis says "5" in 1%): 30.1%.
Tried and dropped: "5" where a stretch's third is weak against its root and fifth (exact up to
44%, but it calls 30-60% of the tabs' real triads "5" as it gets the "5"s: a distorted power
chord rings its own major third, the root's 5th harmonic; two notes 80.9 -> 76.8%), and that
harmonic in the templates with the quality heard longest (root 73.3 -> 70.9%, exact 35.7%).
Chords and sections are measured against Guitar Pro tabs aligned to 23 separated songs
(bar chords from the tabs' notes, section markers; 2026-11-08: root 71%, sharing two notes
78%, section boundaries F 0.57). Tried and dropped: a key prior on chords (rock borrows
chords: worse), merging repeated label cycles and capping boundaries by length (no gain).
Tuning on one song alone made fast punk read worse: re-check against the tabs.
The page (`app/waveform.js`) names them along the waveform and under
the clock, transposed as heard; `CHORD_QUALITIES` is checked against the server's.
Sections (`analysis.sections`): beat features (pitch classes, bass, loudness, 8 beats
centred), mutual-nearest-neighbour recurrence, boundaries where the lag pattern changes
(Serrà 2012), each part labelled by the earlier stretch it repeats (`_repeated_from`).
Tuned by ear on cached songs, no ground truth: re-check real songs if you change it.
Against 23 tabs' section markers (2026-11, 3 s tolerance): P 0.50, R 0.68, F 0.54.
Hits land within 2 beats of the marker (no bias); a third of the boundaries sit far from
any marker, many 3-4 bars early (pre-choruses the tabs don't mark). Tried and dropped:
snapping to a 4-beat grid (F 0.53), keeping only boundaries a repeat confirms (0.54),
dropping boundaries inside an earlier stretch a later part repeats whole (0.41-0.53).
Tried and dropped with the lyrics (2026-11-23; 20 of the 23 reference songs, their tabs' words
timed against the vocals as lyrics, tabs' markers as truth, 3 s): the analysis' boundaries alone
F 0.537; adding where a run of repeated lines starts (a chorus) 0.561, where the voice comes back
after 4 s quiet 0.549, both 0.561; dropping boundaries inside a sung line 0.466, snapping them to
the nearest line start 0.523. The choruses helped 6 songs and hurt 5, and most of the mean came
from one song (0 -> 0.36): without it +0.006. Not built.
The page draws them as buttons under the waveform (`app/waveform.js`); a click loops one,
`,`/`.` step through them (`stepPart`). Both chord views read the song by bars (sheet.js
"The bar grid", `chordGrid`: chords changing at a chord's own
pace read badly; a song book moves by bars and beats): a bar is a run of the click's beats
(`songBeats`); with a lined-up tab each bar as many beats as its time signature (`tabBarLines`
quarters x the median beats per quarter), the alignment only setting where the count starts
(a line off the count moves it when the next `TAB_PHASE_AGREE` agree; a bar left under half
goes to the one before: Mind on The Run's tab lined its 4/4 intro two beats a bar; a count
fallen behind, the tab's bars over twice their beats a while, gets whole bars in the gap:
one song made a bar of 36 beats), else every 4 beats from where the song says its bars
start (`downbeatScores`: a chord change on a beat `DOWNBEAT_CHORD` 2, kick and bass for, half
the snare against; one count for the song, a part moving it only when its own scores
`DOWNBEAT_SWITCH` 1.5x; no cue at all: from each part's start). Counting from the analysis'
parts put every chord of one song on beat 2 (its parts found a beat or three off the
bar): now 73 of 81 changes on beat 1. Each bar's slots (preference `CHORD_GRID_KEY`: beat,
half bar by default, bar) name the chord heard longest in them (`SLOT_MIN_SHARE`), so changes
sit on beats; a held chord repeats its name each bar, the beats count from one each bar
(`barSteps`: a mark per note of the chords' pulse, bigger on the beats). That pulse is per
song (`chordPulse`, `CHORD_PULSE_KEY`: the note button over the top right chord under the
console, `#miniNote`), else the preference's, automatic by default (`AUTO_PULSE`): as many
equal marks a beat as the lined-up tab has quarter notes in it (`grid.pulse`,
`tabBeatsPerQuarter`: two punk songs have tabs at 235/210
BPM over songs at 126/119, bars of two beats: four marks), else one. Note values (metronome.js
"Note values", the click's and the chords' apart): eighth, quarter, half or whole, plain,
dotted or triplet (`NOTE_BEATS` x `NOTE_MODS`), counted in each bar from its first beat
(`noteMarks`: a dotted quarter on 1, the "and" of 2, 4), picked from `#noteMenu`.
The chord sheet (ACORDES, the user's "be creative", 2026-11-23): per part, its colour down its
side, a head (letter, name, time, bars) and its bars four a row, each a card drawn as the bars
under the console (the same slots and pulse marks, so the two always agree): bar number, the
chords side by side as wide as their beats, each tinted by its root on the circle of fifths
(`chordHue`, `--hue`: oklch over the theme's cell), the shape where the chord changes and on
each row's first bar (`chordShape`: open, else the lower E/A barre; SVG through
`createElementNS`), the words sung in that bar (`wordsBetween`, the lyrics already read, never
a lookup), the pulse; the bar playing outlined, those played in its part dimmed; a click plays
from it. Above it, sticky, the chord playing big, the next three changes
and the bar's beats; it turns by rows as the tab does (`turnSheetPage`, no gliding). Part
names belong to a letter and live per song in localStorage (`PART_NAMES_KEY`, cleaned on
read). A capo (`CAPO_KEY`, per song) makes the sheet name and draw the shapes to
play (`shapeRoot`); `suggestCapo` offers the fret that gives the most open-shape time. Chords also go above the tab's bars (`tabs.js` `tabChordMarks`, an overlay placed
from alphaTab's bounds).
Where a tab is lined up, the chords come from it (`tabSongChords`: its non-bass tracks'
notes per quarter note, each stretch judged by its notes together, bass tracks only as the
root cue; placed by the cursor's sync, held over rests up to 8 s); `chordsOfSong` keeps the
audio's where the tab doesn't reach, and a preference turns it off. Against the per-bar
tab references the eval uses they agree on 74% of covered bars: those references take one
chord per bar, wrong for songs with two, so they can't judge this; checked by eye.
An official tab's chord track comes first (tabs.js "The tab's chord track": UG's "-official-"
GPX files carry a hidden track `@$Chords$@` with the transcriber's names per beat, as a song
book; `parseChordName` reads them into maj, min, 5, 7, min7, maj7, sus2, sus4, dim and a slash
bass; names are as fingered, so `chordTrackShift` moves them to what the
other tracks sound: song D +2). Each change then goes where the stems change harmony
(`chord_timing.py`, POST `/api/library/<key>/chord-times`, pitch classes kept as the song's
`harmony.npz`). Judged by ear (2026-11-23, 10 songs, 356 changes): names right in
96%; on time 77.6% as placed, 82.7% moved. Against those tracks on 33 songs the page shows
them in 97.3% of half bars (exact quality), the notes-read chords 37%. `chordShape` has shapes
for every quality (a barre on the string that has one).
A tab without a chord track gets its chords from rules that read triads off its notes
(`chordsFromSteps`).
