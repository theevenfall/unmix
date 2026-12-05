# The inserts: COMP, LIMITER and unMIX Equalizer

Design, defaults, measurements and the export side (`inserts.py`) of the master's and the strips' inserts.


The master's inserts (`app/compressor.js`, both processors in `js/comp-worklet.js`): COMP,
then LIMITER (EQ before them since 2026-11-20), each a plugin in a floating window (a click on the insert opens it, Ctrl + click
toggles its bypass), with the page's own knob and switch images (`img/comp`, keyed from the
user's assets), two VU meters (L and R; GR, OUT or IN) and one bypass switch. COMP is each
song's (`insertsForSong`, `COMP_SONGS_KEY`, the last 300 songs): on or off and its knobs, kept
per browser; a song never set starts bypassed with the settings last used. LIMITER is one for
every song, its settings kept, on every load.
COMP, laid out after the 2500 rack unit: THRESH, ATTACK, RATIO (2:1 to ALL), RELEASE, OUTPUT
(red) with AUTO GAIN. Giannoulis, Massberg & Reiss (JAES 2012): the gain computer runs on each
sample's level and its reduction (dB) goes through a smooth decoupled peak detector, so ATTACK
and RELEASE are the reduction's own times (measured 13/317 ms for 10/300; smoothing the level
first gave 31/76 and 15-23 dB more distortion on lows). AUTO GAIN is static, half the reduction
a full-scale peak gets (`compMakeup`), as Pro-C's or MATLAB's: riding the reduction, as it did
until 2026-11-20, undid the compression (a 20 dB step came out 20 dB louder; now 9.5). The
worklet still has a knee, thrust, link and sidechain shape; the window fixes them (medium knee,
peak, linked, no filter).
LIMITER: THRESHOLD raises the signal by as much as it is under 0 dB, CEILING is the most that
comes out as true peak, RELEASE (10 ms-1 s, 100 by default). Luff's design (Signalsmith 2022)
on a 4x true-peak detector (Hann-windowed sinc, `TP_HALF` 12 taps a side): the least allowed
gain over the next 5 ms and the last 10 (a monotonic queue), an exponential release, two box
filters together under the window: the gain dips smoothly before a peak and stays under every
sample's limit. Late by `limitLatency` (232 frames at 44.1 kHz), bypassed too. Measured
(2026-11-20): a 50 Hz tone 3 dB over, distortion -39 -> -112 dB; a tone at fs/4 off its peaks
+2.8 -> -0.2 dBTP; music-like noise driven 6 dB within 0.1 dB of the ceiling (FabFilter quotes
the same for 4x), full-band white noise 0.9 dB over (the gain's own sidebands; not chased).
By default 0 dB and -0.2 dB, so only stray peaks are held. The chain
is master -> EQ -> COMP -> LIMITER -> volume (the master's fader, console.js `masterVolume`, kept
per browser, for listening only: no fader travels to an export) -> output; the master's meters
read after its fader. Every plugin's switch has ON printed over it and BYPASS under it, the one
it is at lit; Ctrl + click on any knob puts it back to its default (and on a fader, to 0 dB).
Meters rise at once and fall at `METER_FALL_DB_PER_S` (20 dB/s; after a stop too, `clearMeters`);
the green readout under a fader is the highest peak since a click on it (or a song opened).
With AUTO GAIN on, COMP's OUTPUT shows and points at its makeup (compAutoMakeup, the worklet's
formula, marked AUTO). The export dialog's tick (exportPlan.inserts, on by each load) leaves the
inserts out of the files.
Each strip has two insert slots too (compressor.js "Strip inserts"): empty, COMP, LIMITER or EQ, picked
from a small menu (`#insertMenu`), pre-fader (preview.js: input -> inserts -> align -> fader,
`wireStrip`), one worklet node each, kept per song like COMP (`STRIP_SONGS_KEY`, `stripInsertsForSong`;
a song never set starts empty) and saved with the playlists (`strips`). A kind's one window shows
the insert opened last (`unit.target`, `unit.state` its settings; `unit.master` the master's).
LIMITER is `LIMIT_LOOKAHEAD_FRAMES` late, bypassed too (switching never moves a stem in time):
`alignStrips` delays every other strip, and the click, by as much (each strip's `align`).
unMIX Equalizer (compressor.js "unMIX Equalizer": the master's first insert, each song's like COMP,
`songsKey` stem_remover.eq_songs, `listField` eq in playlists; and a strip insert): low cut, five bands (bell,
low/high shelf, notch, band pass; FREQ, GAIN, Q), high cut (6-48 dB/oct, Q over 0.71 resonates),
OUTPUT; its window draws the curve (dots dragged, wheel = Q, double click = on/off) over the live spectrum
before (a fill) and after it (a line): each EQ has an inlet feeding its worklet and a 4096-point analyser
(`insert.entry`, `insert.pre`/`post`; `keepSpectrum` reconnects the after one when a chain is rewired),
redrawn every frame while open (`eqFrame`; the curves cached per settings, `eqCurves`). Filters in
`static/js/eq-math.js` (`unmixEq`, loaded by the page and into the worklet before comp-worklet.js):
bell, band pass and cuts are Vicanek's matched biquads (no cramping: a 16 kHz bell peaks at 16 kHz
at 44.1 kHz), shelves and notch the RBJ cookbook's, steep cuts Butterworth cascades. A band at
0 dB keeps its (identity) section so a glide never changes the section count; the worklet glides
the parameters (`EQ_GLIDE_SECONDS`, coefficients every 32 frames): no zipper noise.
Exports run the inserts as heard (`inserts.py`, numba: the worklet's recursions in float64, a
LIMITER's lookahead taken out): the page sends `inserts` per song (`exportInserts`: the song's
strips, its COMP and the LIMITER; bypassed ones left out; the guitar's parts not, exports take the
guitar whole); strips run before the faders, the master's on the mix before the click joins it;
stems mode runs only the strips. Measured (2026-11-20): a noise swell through EQ -> COMP ->
LIMITER in an OfflineAudioContext and in inserts.py came out sample-identical (float32).
CPU (2026-11-20, offline render, 9 strips): EQ 6.6%, COMP 4.3%, LIMITER 11.7% of the audio thread;
nine strips of EQ + LIMITER plus the master's COMP + LIMITER 17.8% (44% before the worklet's loops
stopped allocating arrays per sample: keep them allocation-free).
`CONTRACT_EQ` (contract_cases.js) holds curves both sides must match.
