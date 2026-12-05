# Lyrics and karaoke

LRCLIB and imports, timing against the vocals, chords over words, the LETRA view and KARAOKE, with what was measured and dropped.


Lyrics (`lyrics.py`, `app/lyrics.js`, the LETRA view beside ACORDES and TAB): from LRCLIB
(`/api/search` by track and artist, nothing else leaves the computer; an entry must match both
names and lie within `DURATION_SLACK` of the song's length, synced first) or an imported `.lrc`/
`.txt` (UTF-8, else cp1252), parsed into lines (`t`, `text`, `words` from enhanced LRC
`<mm:ss.xx>`; repeats like `[00:20][01:00]` become two lines, `[offset:]` applied) and kept in
the song's `lyrics.json` with the miss remembered (`{"source": null}`; a
rename forgets it, a delete keeps it as a miss). The page looks a song up only the first time
LETRA opens on it (`wantLyrics`), "Buscar de nuevo" asks with `retry`; an import is never
replaced by a lookup. GET never goes to the network: don't open LETRA on a copy's songs without
`lyrics.json` in checks (write `{"source": null, "tried": 0}` first).
Timing (`align`, stored as `align` with `VERSION`): the vocals stem at 8 kHz, a soft per-20-ms
activity (0 at 35 dB under its 95th percentile, 1 at 15 dB under; nothing under -60 dBFS); the
one shift (+-10 s) whose line starts best sit where singing starts (0.4 s after minus before,
plus half the singing in the next second) beats no shift by `_MIN_GAIN`, then each line moves
alone within `LINE_REACH` onto a clear entry, never past its neighbours. Measured only on
synthetic phrases and on song P's real vocals with lines put at its vocal entries and
moved 2 s (found +2.0 s): no real LRC was checked against the audio yet. A `.txt` is spread
over the singing by length (`estimated`). The page lays anchors (`anchors`: [line, song s], a
right click on a word: its line placed so that word, as timed, falls on the time heard; 32 at most)
over that: each moves its line and the later ones by as much.
Chords (`lyricRows`): each change of `chordsOfSong()` (tab's or audio's) goes over the word whose
time is nearest (word times from the LRC, else the line's time shared by length over
`LYRICS_CHAR_S` per character, at least `LYRICS_LINE_MIN`); one up to `LYRICS_LEAD` before a
line lands on its first word; between lines on a chord-only row; the chord held into a line
shows faint. Named with `shapeName` (as heard, with the capo). The line playing is marked
(`markLyrics` from `renderPosition`) and the view turns by pages (`turnLyricsPage`), no gliding.
It sits on `--panel` (vintage's view behind is dark wood, its text dark: lines read at 1:1). Other
lines `--text-dim`; the line playing `--text-strong` on a faint band of `--chord-hi` (9%) with a
thin edge, its words to come faded (62%), the sung ones full and bolder (`-webkit-text-stroke`: a
wider weight would push its line aside; the user found an underline noisy). In
all 9 themes: sung 9.8:1 or more, to come 4.0, other lines 4.2, sung against to come 2.1x (it was
1.2-1.6x); the user found a highlighter on `--chord-hi` too loud. A floating + and - set its
size (`--lyrics-zoom`, kept per browser). In the tab's Dos pistas either list offers "Letra
(externa)" (tabs.js "The lyrics as a side"): `tabs.lyricsSide` (0/1, kept per browser) with
`second` null, the same `#lyricsView` moved into `#tabCol2` (`placeLyrics`), put on the left by
CSS order (`.is-lyrics-left`). Each tab side has its own + and - too (`TAB_ZOOM_STEPS`, alphaTab's
`display.scale`, fewer bars per row when larger; resized, the score's header is hidden (`TAB_HEADER`:
alphaTab centres it on the unscaled width; narrowing the sheet to match squeezed the bars).
Timing, 2026-11-19 (song V and song O heard out of sync): song O's lines
sit on its vocal entries, but its words are spread at `LYRICS_CHAR_S` (a 23-character line takes
3.4 s, sung in 2.3); song V's LRC fits no single shift (its second verse wants -2.5 s, its bridge
about +1.9: another edit). Tried and dropped (no gain the vocals' energy could show): a shift per
stretch of lines (2-3 line stretches "gain" 0.5-1.1 by chance; song V's six asked for six shifts)
and words spread over the frames the voice sings. Onsets of a voice that hardly stops are a weak
signal: a real fix needs a speech aligner (none is installed).
Word by word (2026-11-23; `wordsync/`, `lyrics.words_for_song`, POST `.../lyrics/words`): Meta's
MMS forced aligner (wav2vec 2.0, 300M parameters, CC-BY-NC weights downloaded on first use, 1.26 GB,
SHA-256 checked, kept as safetensors) gives log-probabilities of 27 letters per 20 ms of the vocals
stem at 16 kHz, in 15 s pieces heard with 2 s on either side (30 s pieces took 0.3 GB more RAM, same
times); a CTC Viterbi pass in numpy puts every letter of the lyrics in order. Text goes to the model's
letters by NFKD (accents dropped, ñ as n; digits and symbols left out, their word takes the next one's
time). With LRC times, each line's letters may lie only from `BAND` (8 s) before its lined-up start to
8 s after the next line's, and no longer than 0.3 s per letter (at least 6 s): a line before a solo had
spread its last words 90 s over it. A line is not trusted (keeps the energy alignment's time, put
between its trusted neighbours if out of order) under a mean log-probability per letter of -3, or with
two words over 6 s apart. Kept as `wordsync` beside `align`; a crash or timeout is remembered as
`failed`, a model that could not be downloaded is not (503 `words_unavailable`, tried next time). The
page asks once per song and page while the consent is on (`optin.LYRICS_WORDS`: off until the
user accepts MMS's notice; off, the server refuses both words routes with 403 `lyrics_words_off`); trusted lines then start at their first word and take its word times (over the LRC's), and
anchors go on top as before. Measured: song O (5:05) took 2 s for the model and 0.5 s
for the path on the RTX 5060 Ti (6 s in all, the process's first CUDA start 38 s), 44 s on the CPU
with a peak of 2.17 GB (2.87 before the weights were loaded straight into an empty model). Read
greedily, the model's letters match the lyrics. Song V: the greedy reading puts two lines at 62-64 s
and 70-72 s, where the aligner put them (the energy alignment had them 4 s late); its LRC's three
repeats of one line at 164-176 s are not sung in this edit (no voice from 160 to 180 s): left untrusted. 29 of 35 lines trusted on song O (the rest empty, plus one weak
line before the solo), 25 of 28 on song V.
Lyrics without times (a .txt, LRCLIB's plain text) are aligned over the whole song (no bands):
on six synced songs with their times thrown away, every trusted line came out where the banded pass
put it (median 0.00 s, none over 2 s; 97-100% within 0.3 s). Mind on The Run (plain text) had been
spread by length up to 30 s early; the greedy reading hears one of its lines at 90 s, where the
aligner put it (the spread said 60 s).
Word ends (`wordsync.VERSION` 2: words are [start, word, end]): one frame past the word's last
letter, then on while `voice()` (the stem's level per frame, as lyrics.py's activity) stays above
0.5, at most `HOLD_MAX` (4 s) and never past the next word. In legato lines a word ends where the
next starts; song O's line ends are held 1.1-1.6 s. KARAOKE fills a word over that time (before, a
word before a pause filled slowly through the pause), the LETRA line ends there.
Lyrics from the tab (2026-11-23; `lyrics.store_tab`, POST `.../lyrics/from-tab`, app/lyrics.js
`useTabLyrics`): a song LRCLIB found nothing for (a miss, never one not looked up) takes the words
its lined-up tab sings (tabs.js `tabLyricText`, the lines the tab sync cuts), as plain text, source
"tab" ("Letra de la tablatura"): spread, then timed by the aligner over the whole song as any
text without times. Never over lyrics the song has (409 `lyrics_exist`); "Buscar de nuevo"
replaces them when LRCLIB finds some. Not offered for a tab judged doubtful or bad.
Tried and dropped: `BAND` 4 s (song V's first verse lay just past it and its lines were dropped);
torchaudio (needs torch 2.11).
The tab's own lyrics also line the tab up (docs/tabs.md "Lined up by the tab's lyrics").
KARAOKE (`app/karaoke.js`, LETRA's bar): the lyrics full screen (`#karaoke`, Fullscreen API, Esc
leaves): the line sung large, filling word by word (`--fill` per word: its share of the time to
the next word), the one before and the next two, a countdown in pauses over `KARAOKE_GAP_S`, the
part playing, chords now/next, the parts along a progress bar, + and - for the text size. The whole
lyrics are one column (`#karaokeList`) that glides (a 0.9 s transform) to put the line sung in the
middle (`centreKaraokeLine`): lines never blank or reflow, only their scale and colour change. Behind,
the cover blurred and three glows. A look per page theme (`KARAOKE_STYLES`, the theme's own until
one is picked; the studio's glows take the cover's colours, `--cover1..3`). The text never moves
but a fade as a line comes in, and the lines' sizes stay close (a beat pulse and big jumps made
the user dizzy); still under no-effects/reduced motion.
