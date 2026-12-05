# Guitar pan and the L/C/R split

How the guitar stem is judged mono/same/different, the split into three parts and how the page plays and exports them.


Guitar pan (`guitar_pan.py`, RePAN-like): whether the guitar stem holds different guitars
across the stereo field. Per STFT bin (22.05 kHz, 2048/256), a coherent bin (in-phase over
+-4 frames) not hard to one side is C, the rest stays in its channel as L and R; per two bars
(8 analysis beats) the streams with a real share are compared pairwise (per-beat pitch
classes 0.75, onsets 0.25). Verdict `mono` / `same` (double tracking or a stereo effect:
nothing to split) / `different`, a confidence and the spans; `guitar_pan.json` next to
meta.json (`VERSION`), `GET /api/library/<key>/guitar-pan` after the analysis (it reads the
beats). Measured (2026-11) on 4 songs' real guitar stems made into cases: L/R as a copy under
a wandering 0-40 ms delay 0.90-0.96, another stretch of the song 0.28-0.40, another song
0.13-0.20, a centre lead over such a double 0.05-0.19 against the sides; all synthetic cases
right. On 23 songs: 14 `same`, 9 `different`: no ground truth, judged by ear knowledge only. Dropped: hard L/R/C masks by pan
alone (a double's balanced bins went to C: every song read `different`); a 0.5-0.9 coherence
ramp (two takes put 15-20% in C, a phantom third guitar). C pairs are judged lower (0.55
against 0.6): a lead's stereo delay puts its echoes in the sides.
`split()` cuts the stem into L/C/R (masks summing to 1, exact reconstruction);
`POST /api/library/<key>/guitar-split` makes three MP3 320 (~18 s for 7 min) kept as song
files (`guitar_l/c/r.mp3` + `guitar_split.json` with their scale, beside meta.json: not a
variant, so LRU sizes don't count them), `.../guitar-split/delete` drops them. The page: the
guitar strip's `L·C·R` (console.js "Guitar pan", over its INSERTS heading so the strip keeps
its height) shows the verdict as a title; a click asks, makes them and reloads the song where
it was. `/api/preview` then lists `guitar_split` (original variant only) and the page plays
`player.voices` (preview.js `voicesFor`): the three parts in the guitar's place, each with its
own Stretch node (`ensureVoiceNodes`, made the first time), gain, strip (`stripOrder`,
`GUITAR_PARTS` in app.js) and meters; the centre strip's `L·C·R` puts the guitar back. Without
a live shifter, `/api/preview` cuts the variant's own guitar the first time (`_guitar_split_for`,
~18 s for 5 min; kept in the variant's folder, going with it) and the page plays its parts as
buffer sources like the stems. Exports take the guitar
whole, in while any part is heard (`exportMutedIn`: a part soloed is the guitar soloed, all
three muted leave it out); the guitar's mute moves to the parts and back (`carryGuitarMute`).
