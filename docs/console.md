# Two-step flow, the console and jobs

Separate then export (ADR 0003), the song list state, practice modes, keys, tempo and pan, skipping a song and the two executors.


Two-step flow (ADR 0003): `/api/separate` only fills the stem cache (`separate_job`);
`/api/export` exports cache keys, each with its own settings, through `process_job`
with `CachedSource` and a `SongSettings` list. `/api/process` (one shot, same settings)
still exists. In `app.js`, `songs` is the single list state (pending: `key === null`);
settings are always per song (`perSong`; the scope buttons went 2026-11-20); practice modes (console.js
"Practice modes", PRACTICE_STEMS) silence a stem in every song while on, kept nowhere, never exported.
The number row (`event.code` Digit1-0) selects one of the strips shown, the click and the master
last (`numberedStrips`; with Shift it adds one); S solos, M mutes what is selected; Esc lets go.
A practice button practises that instrument alone; Shift + click adds one.
The tempo shows as BPM (`songBaseBpm`: the analysis' as the click counts it, whole), - and + move
it 5 BPM, a double click types one, Ctrl + click goes back; it is kept as a whole percent
(`TEMPO_STEP` 1 on both sides since 2026-11-20; it was 5).
Each strip has a pan (`mixer.pans`, -1..1, in the song's settings): a StereoPannerNode after its fader;
an export pans that stem the same way (`audio.pan`, the node's equal-power law for stereo input).
The console edits `mixer`/`semitones`/`tempo`, which hold the edited song's settings
while `editing` is set (globals saved in `globalSettings`). `GET /api/library` lists
the cache on page load; the 20-song cap is per separation and per export.
Pending songs are separated in list order (`order` in `/api/separate` says how links
and files take turns). `POST /api/skip/<job>/<n>` drops one song of a running
separation: each song's `stop` is `_EitherSet(cancel, skip)`, and a `JobCancelled`
with the job's own `cancel` unset means "skipped", not "cancelled".
Exports run on their own executor (`server._exporter`) beside separations. In
`app.js`, `jobs = {separate, export}`: a separation holds the inputs, the model and
the pending songs; an export, the console and ticks. The activity line
(stages, clock, status, Cancel) follows `shownJob`, the latest started.
