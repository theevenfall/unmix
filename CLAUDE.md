# UnMIX

Local web app (Flask + Flask-SocketIO): takes a song (a local file, or YouTube through yt-dlp),
separates it with Demucs (`htdemucs_6s`) or BS-RoFormer SW (each run as a subprocess) and plays
it back stem by stem: a mixing console, key and tempo, click, chords, tabs, lyrics, exports.
Web UI only; no CLI. Code lives in `src/stem_remover/` (the package keeps its first name).

## Commands

- Setup: `uv sync` (Python 3.12; installs the `dev` group too), then `uv run pre-commit install`
- Tests: `uv run pytest` (about four minutes; leaves out the `slow` ones). `uv run pytest -m slow`
  runs Demucs end to end: after touching separation, mixing, pitch or tempo. The order is
  shuffled every run (pytest-randomly prints the seed; `--randomly-seed=N` replays it), a test
  over 300 s fails (pytest-timeout) and connecting beyond loopback fails (pytest-socket).
- Known CVEs in the lock: `uv export --frozen --all-groups --no-emit-project --no-hashes
  --format requirements.txt -o req.txt`, then `uv run pip-audit -r req.txt --no-deps --disable-pip`
- Lint/format: `uv run ruff check --fix .` and `uv run ruff format .`; all hooks:
  `uv run pre-commit run --all-files`
- Run the app: `uv run stem-remover` (opens nothing, port 5100) or `run_web.bat` / `run_web.sh`
  (`STEM_REMOVER_OPEN=1`: the launcher shows `splash.py`, then opens the page in a Chrome/Edge
  `--app` window). Windows shortcut: `uv run python -m scripts.make_shortcut`. Details:
  `docs/launcher.md`.
- End-to-end without network: POST a local audio file as multipart to `/api/process`
  (`-F "options=<options.json" -F "files=@song.wav"`); avoid real YouTube traffic in checks.
- Manual checks (network/GPU): `uv run python -m scripts.check_gpu`,
  `scripts.check_download URL`, `scripts.check_youtube_search`.
- Benchmarks: `uv run python -m scripts.bench_pipeline SONG [--model all]` (every stage) and
  `uv run python -m scripts.bench_play SONG` (Chrome: click to first sound). Quote their numbers
  in perf commits.
- API reference: `uv run python -m scripts.gen_api_docs` rewrites `docs/API.md` from the routes'
  docstrings and the request schemas; `tests/test_api_docs.py` fails when it is stale.

## Conventions

- Code, comments, commits and docs in English. UI is bilingual (ES/EN).
- Conventional Commits (`feat:`, `fix:`, `build:`, `style:`...); small commits, each verified.
- Keep formatting-only commits separate and list them in `.git-blame-ignore-revs`.
- New dependencies need a stated reason (what problem they solve).
- Never commit model weights, MUSDB, other people's songs, tabs or lyrics.
- Legal notice: `LEGAL.md` is the text users accept; the page shows the same words from
  `i18n.js` (`legal.<section>_title/_body`, sections in core.js `LEGAL_SECTIONS`) and asks
  again when core.js `LEGAL_VERSION` changes. Change all of them together and bump the version
  (`tests/test_legal.py` fails otherwise). A feature that sends data anywhere, downloads
  something or touches a new kind of content must be covered by it first.

## Identity

The app's name is `paths.APP_TITLE` ("UnMIX 1.0": window, shortcut, splash) and its id
`paths.APP_NAME` ("unmix": the work dir, and the `"app"` that `/api/system` answers, which the
launcher checks before treating a server as already running). Its ports (`launch.DEFAULT_PORT`
5100, `launch.LAUNCH_PORTS` 10000-19999, the Atril's 46100-46199) are its own: the page's
localStorage belongs to the origin, port included, so they must not change nor meet another
build's.

## Gotchas

Longer notes per area live in `docs/` (analysis, tabs, inserts, lyrics, library, ui, console,
preview, stem-cache, separation, guitar-pan, launcher, installers, atril; ADRs in `docs/adr/`): read the
one for the area before changing it, and keep its measurements and dropped ideas up to date.

- Layout: `server.py` is the Flask app, its routes, previews and startup; `pipeline.py` what a
  job does (`process_job`, `separate_job`); `jobstore.py` the job registry (`jobstore.jobs`,
  reached as a module attribute so tests can swap it), progress events and per-song outcomes.
  Patch pipeline internals on `pipeline`, not `server`.
- Frontend script: `static/js/app.js` holds constants, state, elements and `init()`; its parts
  live in `static/js/app/`. Classic scripts, one global scope, loaded in order by `index.html`
  and the harness (a test checks both match): a part's top level must not call functions from a
  later part, and two scripts must not declare the same top-level name.
- CSP: no inline scripts or styles. No `style="…"` or `on…=` attributes; set dynamic values with
  `element.style` and data with `textContent` (never `innerHTML`). `tests/test_frontend.py` runs
  the page in headless Chrome against hostile data (`STEM_REMOVER_TEST_BROWSER` overrides it).
  Rules and constants the page repeats from the server are checked on both sides from
  `tests/frontend/contract_cases.js` (harness) and `tests/test_contract.py` (server).
- CSRF: the server refuses POSTs that are cross-site or lack `X-Stem-Remover: 1`
  (`security.refuse_cross_site_requests`). In `app.js`, send every POST through `postApi()`.
- Text (ADR 0002): the server sends codes, never display text. A user-facing failure is
  `JobError(english_message, code="...", **params)`; progress is
  `tracker.update(stage, pct, code, english_message, params)`. Every visible string lives in
  `static/js/i18n.js` (`es` and `en`, server codes under `server.<code>`); `tests/test_i18n.py`
  fails if one lacks a text. Server-side text (logs, messages) is English.
- Two-step flow (ADR 0003, `docs/console.md`): `/api/separate` only fills the stem cache;
  `/api/export` exports cache keys, each with its own settings. `/api/process` (one shot) still
  exists. Practice modes are never kept nor exported; faders never travel to an export.
- Separation runs in a worker subprocess (`worker.py`) that loads the model once per job;
  cancel kills it. Output goes through `logging` (`logs.setup()`); no `print()` in the server.
- Device (`devices.py`): CUDA, then MPS, then CPU; `STEM_REMOVER_DEVICE` forces one.
  BS-RoFormer never runs on MPS (complex STFT): `devices.for_model` sends it to the CPU.
- macOS (`docs/launcher.md`): Demucs only (`models.available()`); keep Windows-only calls
  behind `sys.platform`. No one has a Mac: the `macos-15` CI job is the check.
- Demucs must write `--float32 --clip-mode none`; peaks are handled once, after mixing
  (`audio.limit`, `audio.gain_for`).
- Transposition (`pitch.py`): Rubber Band R2 "crisp" offline with the measured `_LATE_MS` table;
  don't switch to R3 nor ffmpeg's `rubberband` filter. Tempo runs after the shift.
- BS-RoFormer (`roformer/`, ADR 0001): `model.py` is vendored, its names are the checkpoint's
  keys (don't rename). Weights are downloaded on first use (pinned revision, SHA-256), loaded with
  `weights_only=True`, never committed nor redistributed. Demucs weights are verified by SHA-256
  before the first separation (`demucs_weights.separator()`: build Demucs only through it).
  Tests fake `urlopen`.
- Stem cache (`stem_cache.py`, `docs/stem-cache.md`): MP3 320, LRU past the size limit; keys
  include the model. `_lock` guards only folder moves, deletes and pins.
- Job files live in `paths.work_dir()`, never in the repo or CWD (`STEM_REMOVER_WORK_DIR`
  overrides it); `tests/conftest.py` gives every test a throwaway one.
- Inserts (`docs/inserts.md`): the page's worklets and `inserts.py` are measured
  sample-identical; change both sides together (`CONTRACT_EQ`). Keep worklet loops
  allocation-free.
- Preview (`docs/preview.md`): each stem plays through a vendored, patched Signalsmith Stretch
  worklet (marked `stem_remover`, in THIRD_PARTY_NOTICES.md): keep the patch when updating it.
- Analysis (`analysis.py`, `docs/analysis.md`): beats, tempo, key, chords and sections computed
  once per song into `analysis.json`; bump `analysis.VERSION` when results change. Beat This!
  (`beats/`) runs in its own process; tests never run it. Measure changes on several songs:
  tuning on one has made others read worse.
- Tabs (ADR 0005, `docs/tabs.md`): vendored, patched alphaTab (marked `stem_remover`, SRI
  updated); `js/alphatab_guard.js` neutralises its `innerHTML` CSS; never call `destroy()`. A
  tab's chords come from its official chord track, else from rules over its notes.
- Lyrics (`docs/lyrics.md`): LRCLIB or an imported file; GET never goes to the network. Word
  timing runs Meta's MMS aligner in its own process (weights CC-BY-NC, never redistributed).
- Atril (ADR 0006, `docs/atril.md`): off by default; a second HTTPS listener on the private
  address behind `AtrilGuard`. The CA's name constraints allow private IPv4 only: keep them. A
  route the tablet needs goes in `ROUTES` with a test.
- Themes (`APP_THEMES` in core.js): every colour lives in a variable; `tests/test_styles.py`
  fails on a colour written elsewhere or a theme missing one. Nothing moves on its own and
  nothing glides (motion made people dizzy).
- `stream_large_bodies` (server.py) sends bodies over 64 KB in pieces: an antivirus reset large
  loopback writes. Keep large JSON answers going through it.
- Windows lets a second server bind the same port (SO_REUSEADDR), so `main()` refuses to start
  when something already answers on it. It also refuses without `ffmpeg`/`ffprobe` on PATH.
- Demucs 4.1.0 doesn't declare numpy; we declare it ourselves. The ruff `rev` in
  `.pre-commit-config.yaml` must match the ruff version in `uv.lock`.
- Set `PYTHONUTF8=1` on Windows when redirecting output. Antivirus HTTPS inspection: add
  `--system-certs` to uv; yt-dlp verifies with the system store.
- Consents (`optin.py`): YouTube (LEGAL.md 7), BS-RoFormer SW, Beat This! and MMS (LEGAL.md 9)
  are off until the user accepts each one's notice in the page (core.js "Consents", POST
  `/api/optin`); Demucs is the default and needs none. While one is off the server refuses
  what needs it (403 `youtube_off`, `roformer_off`, `lyrics_words_off`:
  `server._refused_while_off`) and its weights are never downloaded. A new route that needs one
  asks it first. Tests read them as on (conftest), but the beat model, except `test_optin.py`.
- Demo song (`demo.py`, `docs/library.md`): a zip in the GitHub release, pinned by SHA-256 and
  size, built by `scripts.make_demo_pack`; never commit it nor its audio. All rights reserved
  (`DEMO-LICENSE.md`). Offered once to an empty library; nothing downloads unasked.
- Installers (`docs/installers.md`): `scripts.build_installer` makes the Windows .exe (Inno
  Setup) and the macOS .dmg; light: code, uv and ffmpeg pinned by SHA-256 (`PINS`), Python
  and the lock downloaded by `uv sync` on install. The bundled ffmpeg is `paths.TOOLS_DIR`.
  The `Installers` workflow builds and installs both; a tag `v*` drafts a release.
- Updating yt-dlp by hand (`ytdlp_update.py`): installed into `work_dir()/yt-dlp/<version>`,
  never into the venv nor uv.lock; delete the folder to undo it.
