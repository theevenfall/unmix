# Tabs: alignment, sync, fit, folder and split view

Details beyond ADR 0005: alphaTab's patch and rules, DTW and beat locking, bar phase, beats and parts from the tab, anchors, fit scores, picking by audio, the tab folder index and the split view.


Tabs (ADR 0005, `static/js/tabs.js`): a Guitar Pro file per song, stored as is by
`/api/tabs/<key>` (`stem_cache` song-level `tab.<ext>` + `tab.json`); vendored alphaTab
reads and draws it in the TAB view and plays nothing (external-media mode: `followTab`
gives it the original song time from `renderPosition`). alphaTab writes CSS through
`innerHTML` into `<style>`: `js/alphatab_guard.js` turns that into a no-op (the only file
the sink test lets name it), the rules live in `css/tabs.css`; never call alphaTab's
`destroy()` (same sink: the one view is reused). Every drawing starts by emptying the sheet
(`renderer.preRender`): alphaTab's own reuse count kept growing, stacking each drawing over the
last (a second track, or the first one's title, showed through); `drawTab` also waits for a
drawing in progress (`pane.rendering`). Draw only into a visible container, and
keep `enableLazyLoading: false` (alphaTab 1.9's canvas engine fails on ties otherwise).
alphaTab is patched once (marked `stem_remover`, and in THIRD_PARTY_NOTICES.md; SRI updated):
it centred any bar holding one beat as long as the bar; now only whole rests, so a whole
note sits on beat 1 (Yellow: 0.50 -> 0.07-0.09 of the bar). Keep it when updating alphaTab.
A tab written at half or double the song's tempo (it lasts ~2x or ~0.5x the song,
`tabTimeScale`) is aligned on its clock scaled to fit. `alignTab` lines the tab up with the analysis' `chroma` (a row every `chroma_hop` s, not
per beat: tabs change tempo) by DTW, as soon as the tab and the analysis are in, drawn or not
(`alignTabIfDue`; `playedBars` falls back to `scoreBars`, the score's MIDI made without a view:
the tab's parts, chords and bars reached the page only once TAB was opened); then
`lockToBeats` ties every quarter note to a tracked
beat (Viterbi: near the DTW's time, consecutive beats, a skip costing 2: slips under ~2 bars
are pulled back, longer differences followed; tracked at twice the tab's tempo, only on the
beats the drums hit, `drumParity`: on either, Drunk Sincerity's quarters slid an eighth off
for half the song, the click on the "and") and `quarterSyncPoints` gives alphaTab a point
per quarter note (`barPosition`). Then `barPhase` moves each bar's first beat within its
bar where the audio calls another beat the first (Viterbi over bars: the analysis' per-beat
`accents`, [kick, snare, bass] 0-1, kick and bass for, snare against; a change of shift costing
`TAB_PHASE_CHANGE`), and a stretch keeps its shift only if the pitched chroma also changes more
on the new first beats (`chromaChange`). Measured (2026-11-18, 19 songs with tabs;
witness: chroma change at the bar lines over that at every beat): by the drums alone 3 songs
moved, song O 0.90 -> 1.16, song N 1.31 -> 1.23 and song P
1.79 -> 1.47 (punk's kick on every beat); with the harmony's say, only the first (93 of 162
bars), the rest untouched. It can't see a whole bar off (the accents repeat every bar). Measured (2026-11): 94% tied; tab beats
meeting a guitar-stem attack within 30 ms 14% -> 41% (moved 80 ms: 2%). An untied quarter
note keeps the alignment's time and the path ties again with no skip cost, so untied stretches
gain or lose beats (1648 of 1822 on 20 songs, 2026-11-18: where the DTW itself says two tab
quarters took ~3.4 beats, song O bar 27). Tried and dropped: charging those beats against
the quarters left untied (song I tied 76 -> 2.5%: its tab runs off the beat grid) or against
the time the alignment says passed (on a beat 93.5 -> 92.9%, bar lines on harmony changes
1.315 -> 1.327x, song O worse). Unaligned, bar 1
starts at the first beat. What is drawn follows `heardPosition()` (output latency taken off,
50 ms in Chrome); audio, seeks and loops `currentPosition()`. The cursor only moves while the
page is visible (rAF).
Where an instrument comes in (tabs.js "Where an instrument comes in", 2026-11-28): the harmony
alone can't place a tab's first bars over an intro the tab doesn't write (song Q: a whammy
noise for 23 s, the riff of bars 1-4, the band at bar 5) or over a fade-in (song R: three
bars of synth, the band fading in from 6.5 s): the DTW squeezed those bars (song Q's four into
5 s, the band 1.7 s late; song R's bar 1 at 14.5 s, the band's bar 4 at 17.5). The guitar, bass
and drums stems' levels (`stemLevels`, `player.levels`, 0.1 s, kept as they are decoded: the
samples then go to the stretch nodes) say where each first sounds after silence (`stemEntryMs`:
over max(floor + 30 dB, loud - 60 dB), held 70% of 2 s, silent before since the start); the tab's
first note of that instrument (`tabFirstNoteMs`; guitars and basses by their GM program, so a
synth written as a guitar staff doesn't count) goes there, as a guide pair like the words', for
1.5 s, and for up to 8 s before at the tab's pace where the alignment squeezed what comes before
(under 0.8 of the tab's pace). Entries the alignment put over 12 s away are not believed;
instruments entering together go by the first heard (a fade-in); nothing is guided unless one
entry is over 0.5 s off (a guide where the alignment was right still moved song S's intro 1.6 s);
an entry the guided alignment doesn't put within 1 s of it is dropped (song S's drums stem
sounds from 23 s, its tab's drums from 11 s later: the harmony wouldn't follow). The analysis' stem chroma can't
tell silence (a bass 95 dB under its loudest still has a chroma). Measured on 4 songs: song Q
bar 1 28.6 -> 24.0 s, bar 5 33.6 -> 32.0 (the band at 31.5; an anchor by hand put bar 2 at
26.0, here 26.2); song R bar 1 14.5 -> 0.4 s, bar 4 17.5 -> 6.8 (its drums come in at
6.6); song T and song S unchanged. By the stems' levels only: not checked by ear yet.
Lined up by the tab's lyrics (tabs.js "Lining up by the tab's lyrics", 2026-11-23): 54 of the
user's 85 tabs carry the lyrics on the vocal track's beats, a syllable each. Once the harmony has
lined a tab up, `tabLyricWords` reads its words as played (repeats unrolled; a pass takes its own
line of lyrics where the tab has one, else the first; "Eve-" "ry-" "thing" joined), `tabLyricLines`
cuts them at pauses over 1.5 s or 12 words, and `POST /api/library/<key>/tab-words` has the speech
aligner (wordsync/, docs/lyrics.md) look for each line within 8 s of where the harmony put it; the
answer is kept in the song's tab_words.json for that very request. The [tab ms, song ms] pairs then
guide `warp`: a tab frame holding a word costs up to `TAB_GUIDE_WEIGHT` more as the path takes it
past `TAB_GUIDE_TOLERANCE` (0.25 s) from where the word is sung; a 2:1 step pays for the frame it
passes over too (without that, a path of such steps dodged every word on alternate frames). The
fit (`TAB_MAX_COST`, `tabFitScore`) is judged by the path's harmony cost alone, totalled as an
unguided path's (counting passed-over frames had pushed good tabs over the limit). Then the beat tie
and the bar phase as before. Off with the lyrics' AI preference.
Measured (51 songs, 7554 timed words; the error at each
word between where the tab puts it and where it is sung): harmony alone median 113 ms, 55.5%
within 150 ms, 10.9% over 0.5 s, 4.3% over 1 s; guided by the words of every other line and
measured on the rest (held out) 103 ms, 57.5%, 8.7%, 3.2%; guided by all (what the page does,
measured on its own guide) 82 ms, 65%, 1% over 1 s. Most tabs were already right; the gain is in a
few (one went from 32% of its words over 1 s to 2%; song I 20 -> 14%), two read
slightly worse held out (song U 8 -> 11%). Tolerance 0.25-0.8 s and weight 0.5-3 all
measured within 0.4% of each other. Lines the harmony put over 8 s off are never timed (the
band), so errors that large can't be seen nor fixed this way.
Beats from the tab (tabs.js "Beats from the tab", `songBeats`): where a lined-up tab's tempo
(the middle half of its quarters as the DTW puts them) is 1/2, 3/2, 2/3, 4/3 or 3/4 of the
analysis', the page's beats are the analysis' resampled by it (`resampleBeats`, on the phase
whose beats carry the most kick and bass in the analysis' `accents`): the click, its BPM, the chords' pulse marks, the tab's dot and the
nudge follow them, and an export's click gets them (`/api/export` `beats`). Never x2 (tabs
written at double time: one at 252, another at 195) nor a tab in compound time
(`tabCompound`: a 6/8 ballad went 95 -> 71). Tempo right, 2026-11-19: the 23 references
21 -> 23 (song B 123 -> 62, song D 117 -> 87), 20 songs 14 -> 18
(song G, song H, song I at 2/3, song J at x2), none of the others
moved; evenness the same or better. The tab's own quarter times as beats were far less even
(12-56% of the gaps off by 8%, the analysis' 0-16%). The phase was first the one nearest the tab's
quarters: by ear (2026-11-24, 7 songs resampled, blind A/B/C against the analysis' beats and the
drums' phase) the tab's phase was right in none (song B on 2 and 4), the drums' in 3
(song B, song G, song J); in the other 4 (song D, song I, song L,
song H) none of the three was. The DTW's quarters (0.2 s chroma) are too loose to be a
beat reference: measuring the click against them flagged errors the ear didn't hear. A preference
turns it off.
Parts from the tab (tabs.js "Parts from the tab's markers", `tabSections`): a lined-up tab with
two or more section markers gives the song's parts, named so (`tabPartName`, under the user's
own names), markers alike but for a number sharing a letter (`tabPartKey`); `sectionsOfSong`
takes them over the analysis' (the waveform's buttons, the chord sheet, looping a part). 24 of
26 tabs in the reference library have markers, 12 of the user's 20 (2026-11-19); the analysis
found those markers with F 0.55. A preference turns it off.
Anchors by hand are armed on press and put on release (tabs.js "Anchoring by hand", the tab
and the lyrics alike): the right button held on a beat (or a word) marks it (`.tabs__arm`, the
word's outline, a crosshair cursor) and letting go puts it at that moment (`releaseAnchor`);
Esc or the window's blur lets it go. The user couldn't catch the moment when the anchor was
the click itself. "Elegir otra…" (`chooseAnotherTab`) offers the folder's matches for a song
that has a tab, best fitting first.
A right click on a beat anchors it to the song's time now (`anchorAt`; `anchors` in the tab
settings, [tab ms, song s], 32 at most): `applySync` lays them over the alignment (or the
tab's own clock), each shifting the tab from it on; "Quitar anclas" goes back.
Tried and dropped (2026-11-15, local branch `feat/tab-auto-sync`, 23 songs with tabs): an
auto-sync that, every 4 bars played, moved the tab (by anchors) to where the shown track's
notes met more attacks of its stem. Lenient (one check enough): 49 anchors in 735 checks; tab
quarter notes on a guitar attack (30 ms) 54.1 -> 58.1%, but the other instrument's notes
against its own stem (never looked at: the independent witness) 55.8 -> 52.8% and quarter
notes on a tracked beat 93.3 -> 82.2% (three songs pushed off their beats). Strict (the other
instrument must gain too, two checks in a row must agree): 1 anchor in 663 checks, and it
made its song slightly worse. Once tied to the beats, what is left within reach is the
guitarist playing ahead or behind, not a sync error; a real one needs hand-marked passages
to be measured.
How well a tab fits (tabs.js "How well the tab fits", 2026-11-19): 46 tabs aligned to their
own songs and to 138 other songs' harmony (a wrong song or version): `TAB_MAX_CONTRAST` alone let
62 of the 138 line up; `TAB_MAX_COST` (0.19, every right tab under 0.187) rejects 13 more, and
`tabFitScore` (4 x cost + contrast - 0.5 x the track's `stemMatch`) over `TAB_DOUBTFUL` calls 43 of
the 49 left doubtful (wrong ones lined up unsaid: 62 -> 6 of 138), and 8 of the 46 right ones.
Doubtful or not lined up (`judgeTabFit`), the status line says so and the folder's matches for
the song are offered again (an import from the folder replaces the tab).
Picking by the audio (`findTabInFolder`, tabs.js "Picking a folder's tab by the audio"): the
best `TAB_TRY` matches by name are read unimported (`GET /api/tabs/folder/file?id=`; alphaTab's
`MidiFileGenerator` gives the bars as played), lined up and scored by `tabFitScore`
(`candidateFit`, 2-4 s for four); `sureCandidate` imports unasked only the best when it fits
(`TAB_DOUBTFUL`), beats the next by `TAB_PICK_MARGIN` and is named within `TAB_PICK_NAME_SLACK`
of the best named; else the matches are offered best fitting first. On 19 songs with
a tab (2026-11-19): unasked in 8, the tab the user had in 5, another edition of the same song in
3; without the name rule it took another band's song O.
Until the user picks a track, `pickTrackByStem` shows the one whose notes best match
its stem's `stem_chroma` along the alignment (`stemMatch`).
Tab folder (`tab_folder.py`, `gp_tags.py`): the user's folder of Guitar Pro files,
indexed by title/artist from the file name when it says them (`_named`: UG's
`artist_title-official-N` in an artist folder, or `Artist - Title`; unpacking a .gpx's
header takes 0.2 s), else the header. The index is `work_dir()/tab_index.sqlite` (`files`:
size, mtime, title, artist; `keys`: the words a file is found by, its title's or its file
name's): a rescan lists the folder once with `os.scandir` (sizes and times come with the
listing on Windows) and reads only what changed; a search scores only the files sharing a
word with the song (measured on 76 824 files: rescan 4.0 -> 0.9 s, search ~0.9 s -> 1-25 ms;
the same scores as the full scan on 39 searches). An index from the old `tab_folder.json`
`files` is imported once, its tags kept. Matched by words against the song's `meta.json`
(title, plus yt-dlp's `artist`/`track` when known); the page imports a sure match on
its own (`/api/tabs/<key>/from-folder`, by index id only) and offers the rest.
The user's drop folder for tabs just downloaded is `tab_folder.INBOX` ("GP BAJADOS PARA
PROCESAR", inside the tab folder, indexed like the rest). "Chequear GP bajados" (preferences,
tabs.js `checkTabInbox`): `POST /api/tabs/folder/check` scans at once (`tab_folder.check`) and
lists it and the library's songs without a tab; each of those gets `pickTabFor` (the folder's
matches scored against its analysis, the sure one imported), the rest named for "Elegir otra…".
Files stay where they are. `_VERSION` also drops "(ver 2 by someone)" and "(by someone)".
Split view (`second_track`): a second alphaTab view (`tabs.panes[1]`) of the same score,
fed the same time; the sync points live on the score, but each view's player only takes
them through `updateSyncPoints` (`syncPaneOf`: in `applySync`, on a new MIDI, and in `followTab`
whenever the right view's tick strays from the left's: after a reload alphaTab loaded the right
view's MIDI over the points and its cursor ran a bar off while the dot stayed right). alphaTab
fires `midiLoaded` before its player takes the MIDI, then hands the player its own sync points
(none): points given in that handler were lost on every drawing after the alignment, so the
cursor and the bar's shading ran on the tab's own clock (2026-11-28: two bars ahead by bar 90
of song T, "a bit ahead" in song R, the dot right). They are handed over in a
microtask, once that load is over. The bar's
`#tabMode` select picks Una pista / Dos pistas (`setTabMode`). Each side has its own
column (`.tabs__col`, `#tabCol2`) with its track's list (`#tabTrack`, `#tabTrack2`) above
its sheet; every stringed track is in each list (a bass not named so reads "(bajo)"), and
picking on the right the track on the left swaps them. The bar: the sync group (set apart
by `.tabs__sep` lines), then, on the right, Acordes (off by default), Importar tablatura and
the "⋯" menu last. The toolbar's BUSCAR is the only button for the side panel.
Transposing (tabs.js "Transposing what is drawn", 2026-11-28): the bar's Transponer − ±0 + moves
every stringed track by whole semitones (±12), as Guitar Pro's own transpose, to play the song in
another key; only what is drawn changes. `tabs.score` stays as written (the alignment, the tab's
chords, parts and beats read its pitches); the views draw a copy (`shownScore`: alphaTab's
JsonConverter there and back, `transposeTabNotes`, there and back again so every beat's lookups
and ties follow the new strings) carrying the same sync points (`applySync` gives them to both;
checked: same 460 points and the same cursor tick at 60 s with and without a shift, Any Way You
Want It). A note keeps its string if the fret exists (0-24), else the nearest free string, else
an octave back (an open low E a semitone down is D# an octave up); a tied note follows its origin,
dead notes stay; chord names written in the file move (spelled with flats where they were) and a
diagram needing a fret under 0 is hidden. The chords laid over the tab stay as heard, as
everywhere else. Per song, in this browser (`stem_remover.tab_transpose`, like the capo; carried
by the backup). The copy takes ~90 ms for 10 tracks and 115 bars.
Tuning (tabs.js "Tuning" and "The Afinación dialog", 2026-11-29): the bar's Afinación button (it
shows the track's tuning and strings, lit when changed) opens a dialog for one track at a time: its
instrument (GUITARRA / BAJO: the file's by `trackInstrument`, or chosen), its strings (4-6 for a bass,
6-8 for a guitar, and the written count), a preset (`TAB_TUNING_PRESETS`: guitar E/Eb/D/C#/C/B
standard, drop D/C#/C/B/A, double drop D, DADGAD, open D/G/E/C/A; 7 strings B/A standard, drop A/G#;
8 strings F# standard, drop E; bass E/Eb/D/C standard, drop D/C/B; 5 strings B/Bb standard, high C,
drop A; 6 strings B standard), each string by hand (a semitone at a time, C0-C7), every string at once,
and the song's transposition (still one for every track). Every change is drawn at once.
A count's tuning (`tuningForCount`) is the instrument's standard one moved as a whole to fit the
written (`tuningFit`: the median offset, the written strings' place in it with the least stray, the
nearest to as written on a tie; a stray over `TAB_TUNING_STRAY`, 4 semitones summed, isn't read as
standard): Eb standard gets a Bb, drop D becomes B standard; a tuning no standard fits gets fourths
under its lowest, or keeps its highest strings. The notes keep their pitch: each goes to the new string
of its string's name (counted from the highest, `tuningOffset`; a written string the tuning lacks: the
nearest it has), else the nearest free one that has it, as the transposition places them, in the same
pass (`transposeTabNotes`' `retune`); unshifted, a note under the lowest string goes an octave up. With
7 strings two down, drop D's low D is the B string's 1st fret, not an octave up; a guitar in Eb shows
an E-standard tab a fret up (transposed -1, as written; the dialog says so). Chord diagrams follow the
strings' names (one needing a fret under 0 is hidden). Per song and track in this browser
(`stem_remover.tab_tunings`, {instrument?, tuning?}, only what differs from what the track would get
anyway; the older `stem_remover.tab_strings` is still read and moved over on the song's next change;
both carried by the backup); the tablet gets the tunings in the pack (`tunings`) and draws its own track
with them. The preferences' "Cuerdas del bajo en la tablatura" (`stem_remover.tab_bass_strings`, 5 or 6)
is every bass's default where it has fewer strings; a song's own choice goes over it ("as written" kept
as the written tuning). Checked with alphaTab: the copies are named by its presets ("Guitar 7 strings",
"Bass 5 Strings Tuning") and drawn on their strings, every note at the written pitch minus the shift.
Dragging across beats (alphaTab's playback range) marks the preview's stretch, never looping it
(`loopFromTabRange`; how a stretch plays: `docs/ui.md`): ticks go to tab ms by `tabTimeline`, then
to song ms straight between sync points (`tabs.sync.pairs`), as alphaTab maps its media time.
Shift+click on a beat marks from the cursor's beat, or from the far end of the stretch marked on
the tab, to it (`extendTabRange`, through alphaTab's `highlightPlaybackRange` and
`applyPlaybackRangeFromHighlight`). Where from is taken on pointerdown (capture), before alphaTab's
own click drops its range (`resetPlaybackRangeOnClick`); that drop and its seek are skipped for a
Shift+click. A plain click drops the stretch made on the tab, and seeks.
