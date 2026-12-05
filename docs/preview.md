# The live preview: key, tempo and a fast start

Signalsmith Stretch nodes, starting on each stem's head, the vendored patch and the play benchmark.


Preview key and tempo changes are live: each stem plays from its own vendored Signalsmith
Stretch node in buffer mode (AudioWorklet + WASM, hence `'wasm-unsafe-eval'` in the CSP;
`moduleUrl` points at the same file, so no `blob:` script), the six scheduled alike
(measured: 0 ms apart; a node plays input `input` at context time `output`, latency
compensated within 2 ms). Drums never get semitones. `player.rate` is song seconds per
context second: positions, clicks and the count-in divide by it. The server then renders
nothing for the preview (`previewRenderSettings` is 0/100). Without the worklet the old
path works: buffer sources, server-rendered key and tempo. Exports always use Rubber Band.
A song starts on the first `PREVIEW_HEAD_BYTES` of each stem (a Range request: 13 s of MP3 320,
the same samples the whole file decodes to, checked again at the join) while the whole files
load; `joinWhole` then hands each node the rest as a second buffer. The vendored worklet read
a second buffer wrong (threw, the node went silent): patched, marked `stem_remover` in the file
and in THIRD_PARTY_NOTICES.md; keep the patch when updating it. The audio graph is built at
page load (suspended until a click), the tab is read once the song has started (drawing it
held the first sound 0.5 s) and the analysis comes from `GET /api/library/<key>/analysis`,
not from `/api/preview`: playing never waits for it. `scripts.bench_play SONG` times it
(song W, 4:00, click to first sound: 1452 -> 244 ms cold, 1298 -> 262 ms warm; 120 ms of
what is left is the Stretch nodes' latency), `--sync` checks the six stems and the join
(identical samples), `--heads` the head decoding. Not tried: starting under that latency,
preloading on hover (at most ~110 ms more) or keeping decoded songs (0.5 GB each).
