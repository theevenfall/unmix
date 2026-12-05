<p align="center">
  <img src="src/stem_remover/static/img/unmix.svg" alt="UnMIX logo" width="112">
</p>

<h1 align="center">UnMIX</h1>

<p align="center">
  <strong>Take a song apart. Play the part that's missing.</strong><br>
  Split any song into six instruments on your own computer, and practise with the rest of the band.
</p>

<p align="center">
  <a href="https://github.com/theevenfall/unmix/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/theevenfall/unmix?label=release&color=f6c500"></a>
  <a href="https://github.com/theevenfall/unmix/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/theevenfall/unmix/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0b4fae"></a>
  <img alt="Windows | macOS | Linux" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-555">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-555">
</p>

<p align="center">
  <a href="https://github.com/theevenfall/unmix/releases/latest"><strong>Download</strong></a> ·
  <a href="MANUAL.md">User manual</a> ·
  <a href="docs/API.md">API</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="README.es.md">Español</a>
</p>

<p align="center">
  <img src="docs/img/screenshot-tab.png" alt="UnMIX: the mixing console, the chords playing and the song's guitar and bass tab following the audio" width="100%">
</p>

UnMIX is a free desktop app for musicians. Give it a song you have the rights to and it
separates vocals, drums, bass, guitar, piano and everything else with
[Demucs](https://github.com/facebookresearch/demucs) (`htdemucs_6s`) or BS-RoFormer SW.
Then mute your instrument, slow the song down, change its key, follow the chords or the tab,
and export the mix you made. **Everything runs locally:** your songs are never uploaded.

## Features

| Feature | What it does |
|---|---|
| 🎚️ **Mixing console** | Mute, solo, a fader (−60 to +12 dB) and level meters per stem, with EQ, compressor and limiter inserts. |
| 🎼 **Key and tempo** | Transpose ±5 semitones (formants kept, drums untouched) and play from 25% to 200% speed, heard at once while it plays. |
| 🎸 **Chords and parts** | Chords recognised from the stems, with guitar shapes and capo hints; the song split into parts, each one a click away from a loop. |
| 📜 **Tabs** | Import a Guitar Pro file (.gp3–.gp) and it lines itself up with the audio: the bar being played stays in view, two tracks side by side. |
| 🥁 **Metronome and trainer** | A click on the song's own beats, a count-in, and a speed trainer that raises the tempo 5% each pass of a loop. |
| 🎤 **Lyrics** | Synced lyrics from LRCLIB or your own file, with optional word-by-word timing for karaoke. |
| 📦 **Export** | The mix or all six stems as MP3 320 kbps, each song with its own settings, up to 20 songs per batch. |
| 🌐 **Bilingual** | English and Spanish, following your browser's language. |

<p align="center">
  <img src="docs/img/screenshot-chords.png" alt="The chords view: the chord playing in large type with its guitar shape, the next ones, and the song laid out part by part" width="100%">
</p>

<details>
<summary><strong>Every feature in detail</strong></summary>

- **Two separation models:** Demucs (default, MIT licence), or BS-RoFormer SW, which
  scores higher on vocals, drums and bass in published benchmarks but is about 5x slower.
  RoFormer is optional and off until you accept its notice in the preferences (its
  third-party weights have an unknown licence); it then downloads them (~700 MB) the first
  time it runs and is meant for an NVIDIA GPU (fixed ~2.2 GB of VRAM).
- **Optional AI models:** beats from Beat This! (81 MB) and word-by-word lyrics from Meta's
  MMS (1.3 GB, non-commercial licence) are off too until you accept each one's notice;
  nothing is downloaded before that. See section 9 of the [legal notice](LEGAL.md).
- **Sources:** import local audio (mp3, wav, flac, ogg, opus, m4a, aac); optionally, search
  YouTube from the app or paste a link. YouTube is off until you turn it on in Preferences ›
  Program, which asks you to accept section 7 of the [legal notice](LEGAL.md) first; the
  server refuses YouTube while it is off.
- **Preview:** once a song is separated, ▶ plays it across the top of the window, with its
  waveform, its parts and a counter; the console works live. Click the waveform to jump,
  drag on it to loop a section. Key and tempo changes are heard at once (done in the
  browser, without stopping). Exports always use the server's Rubber Band, so the exported
  key can sound slightly different from the preview.
- **Keyboard:** Space plays and pauses, ←/→ move one bar, Home goes back to the start, L
  loops, K toggles the click, C the count-in, [ ] change the tempo, − + the key and , . go
  to the part before or after.
- **Chords and parts:** chords (major, minor or power chord) are named along the waveform,
  under the counter and above the tab's bars, transposed as heard. *CHORDS* shows the chord
  playing in large type with its guitar shape, the next three and the beats left until the
  change; under it, the song part by part like a song book, where you can name the parts. It
  suggests a capo when one turns barre chords into open ones. Both are guesses from the
  audio: busy passages can fool them.
- **Tabs:** drawn like Guitar Pro (tablature with rhythm), following key and tempo changes.
  Clicking a note jumps there, and ±1 beat or bar fixes the timing if needed. *Folder…*
  points the app at your Guitar Pro files: each song without a tab looks for its own there
  by title and artist.
- **Two steps:** *Separate* splits the pending songs (the slow part, once per song;
  separated songs are cached). *Export* builds a ZIP from the songs you select, in seconds,
  as often as you like.
- **Settings per song:** the console applies to every song by default; switch it to *This
  song* to give a song its own mute, solo, faders, key and tempo.
- **Library and playlists:** browse by artist or song, rename, delete, and play songs one
  after another.
- **Reload-proof:** reloading the page keeps the console, each song's settings and a running
  job, which is followed again with its progress and Cancel.
- **Atril:** an optional second screen on a tablet in your local network, as a music stand.

The [user manual](MANUAL.md) explains every screen step by step.

</details>

## Download

Get the installer from the [latest release](https://github.com/theevenfall/unmix/releases/latest).
No terminal and no administrator rights needed.

| System | File | Notes |
|---|---|---|
| **Windows 10/11** (64-bit) | `UnMIX-<version>-setup.exe` | Installs into your user folder, then downloads Python and the separation libraries (about 3 GB). |
| **macOS 14+** (Apple silicon) | `UnMIX-<version>-macOS.dmg` | Drag UnMIX to Applications. The first start downloads about 1 GB. Not tried on a real Mac yet. |
| **Linux** | — | Run it from the source code (below). |

> [!NOTE]
> The installers are not signed. On Windows, *Windows protected your PC* may appear: click
> *More info* › *Run anyway*. On macOS, the first time, go to System Settings › Privacy &
> Security and click *Open Anyway*. Uninstall from Settings › Apps (Windows) or with
> *Uninstall UnMIX* in the .dmg (macOS).

With an empty library, UnMIX offers once to download a demo song to try it with:
"Mind on The Run" by The Evenfall, already separated, with its tab (about 77 MB, checked by
SHA-256). It is © The Evenfall, all rights reserved, for use only inside UnMIX
([DEMO-LICENSE.md](DEMO-LICENSE.md)).

## Run from source

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the dependencies) and
ffmpeg on `PATH`:

| | Windows | Linux / macOS |
|---|---|---|
| uv | `winget install astral-sh.uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| ffmpeg | `winget install Gyan.FFmpeg` | `sudo apt install ffmpeg` / `brew install ffmpeg` |

```bash
git clone https://github.com/theevenfall/unmix.git
cd unmix
uv sync                # or ./install.sh on Linux/macOS
run_web.bat            # Windows; ./run_web.sh on Linux/macOS
```

`uv sync` creates `.venv/` inside the project with the exact versions in `uv.lock`
(PyTorch with CUDA on Windows/Linux); nothing is installed system-wide. The launcher opens
the page in a window of its own (Chrome or Edge in app mode, else your default browser). For
a Desktop and Start menu shortcut (`~/Applications` on macOS), run
`uv run python -m scripts.make_shortcut` once.

<details>
<summary><strong>GPU, macOS and server details</strong></summary>

**GPU (optional):** the app picks an NVIDIA GPU (CUDA), then an Apple Silicon GPU (MPS),
then the CPU, and the header shows which one it uses. NVIDIA needs an RTX 20 series or newer
with driver 580+ (CUDA 13.0). On a Mac only Demucs is offered, on the GPU (MPS). Set
`STEM_REMOVER_DEVICE=cpu` (or `cuda`, `mps`) to force one; if it is not available, the server
says so and does not start.

**macOS:** macOS 14 (Sonoma) or later on Apple silicon. A ZIP downloaded from the browser is
marked as coming from the Internet and macOS won't run its scripts: clone with git, or run
`xattr -dr com.apple.quarantine unmix` on the folder first. CI runs the tests on macOS, but
nobody on the project has a Mac: if you try it, please say how it went in an issue.

**Intel Macs** are best effort: PyTorch stopped at 2.2.2 for them, a version with known
security advisories (pip-audit lists 24, among them CVE-2025-32434 in `torch.load`). The app
verifies every model file's SHA-256 before loading it, which keeps that out of reach, but
nothing newer can be installed there.

**Server:** the launcher listens on a port of its own, picked at random the first time and
kept in `settings.json` in the work folder. `uv run stem-remover` starts the server on 5100
without opening anything: then open <http://localhost:5100>. The server only listens on
`127.0.0.1`; it is not meant to be reached from other devices.

</details>

## Performance

Measured on an RTX 5060 Ti and an i7-11700K (8 cores), per minute of song:

| | GPU (CUDA) | CPU only |
|---|---|---|
| Separate with Demucs | ~1.5 s | ~14 s |
| Separate with BS-RoFormer | ~8.5 s | ~3.5 min |
| Change key or tempo while listening | instant | instant |
| Export with a new key / tempo / both (4-minute song) | ~13 / 8 / 20 s | same |

The model loads once per job (~4–6 s), while the first song downloads. Demucs is the default;
BS-RoFormer is slower but separates more cleanly, and is worth it with an NVIDIA GPU.

## Privacy and security

- **Local only.** The server listens on `127.0.0.1`; your audio never leaves your computer.
- **Nothing downloads unasked.** YouTube, BS-RoFormer, Beat This! and word-level lyrics are
  off until you accept each one's notice, and their weights are never fetched before that.
- **Verified models.** Every model file is checked by SHA-256 before it is loaded; RoFormer's
  weights are converted to safetensors.
- **Hardened page.** A strict Content Security Policy, CSRF checks on every POST, and
  tests that run the page in a headless browser against hostile data.

## Troubleshooting

<details>
<summary><strong>Common problems and their fixes</strong></summary>

- **Check the GPU:** `uv run python -m scripts.check_gpu`.
- **`invalid peer certificate: UnknownIssuer`:** an antivirus with HTTPS scanning (Avast,
  Kaspersky…) is intercepting downloads. Use `uv sync --system-certs` or set
  `UV_SYSTEM_CERTS=1`.
- **Commands or git hooks freeze on Windows:** antivirus shields (e.g. Avast ransomware
  shield) can block freshly built executables. Exclude the project folder and
  `%USERPROFILE%\.cache\pre-commit`, then reboot to release stuck processes.
- **YouTube stopped working:** update yt-dlp with
  `uv lock --upgrade-package yt-dlp --upgrade-package yt-dlp-ejs` and `uv sync`.
- **Port in use:** the server says so and does not start (often an older one is still
  running: stop it). To use another port, set `STEM_REMOVER_PORT=5101`. The launcher picks
  another port itself when another program took its own.
- **ffmpeg not found:** the server checks for `ffmpeg` and `ffprobe` when it starts. Install
  ffmpeg (see above) and open a new terminal.
- **Limits:** 20 songs per job, 30 min per song, 100 min per job, 2 GiB per upload.
- **Disk used by the cache:** separated stems are kept (up to 8 GB) so a song is split only
  once; the server prints where when it starts. Past the cap, transposed or slowed copies go
  first, then the songs used least recently. Change the cap with `STEM_REMOVER_CACHE_GB`, or
  delete the `stems` folder to empty it.
- **Demucs weights:** downloaded once (~55 MB) on the first separation, to torch's cache
  (`~/.cache/torch/hub`, or `TORCH_HOME`), and checked by SHA-256 before the first
  separation of each run.
- **BS-RoFormer weights:** downloaded once to the `models` folder next to `stems` (or to
  `STEM_REMOVER_MODELS_DIR`). Delete the folder to free ~700 MB.
- **Logs:** the server writes to the console and to `logs/stem-remover.log` in the work
  folder (printed at startup). `STEM_REMOVER_LOG_LEVEL=DEBUG` writes more.

</details>

## Contributing

Every push and pull request runs ruff, the tests and the browser harness on Linux, Windows
and macOS (GitHub Actions).

```bash
uv run pre-commit install
uv run pytest           # the tests, browser harness included (Demucs end to end left out)
uv run pytest -m slow   # Demucs and ffmpeg end to end, a few minutes
```

Code lives in `src/stem_remover/`. [CONTRIBUTING.md](CONTRIBUTING.md) covers what a change
needs, [docs/](docs/) explains each area and [docs/adr/](docs/adr/) the design decisions.

## License

UnMIX's code is MIT ([LICENSE](LICENSE)). It uses
[Demucs](https://github.com/facebookresearch/demucs) (Meta AI Research, MIT),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense),
[pedalboard](https://github.com/spotify/pedalboard) (Spotify; GPLv3, as it bundles Rubber
Band) and [alphaTab](https://alphatab.net) (MPL-2.0, with a small patch marked
`stem_remover`); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Personal use is
unaffected; if you distribute the app bundled with its dependencies (an installer, an
executable), that bundle falls under the GPLv3.

The BS-RoFormer network code is adapted from MIT-licensed projects. Its **weights are not
included**: their license is unknown (they are a re-upload of a community model), so the app
downloads them for your local use and they must not be redistributed.

> [!IMPORTANT]
> **Legal notice.** UnMIX is free, non-profit software, provided as is, with no warranty of
> any kind, and its author takes no responsibility for how it is used. Use it only with music
> you have the rights to, and respect copyright and each website's terms of service. The full
> notice is in [LEGAL.md](LEGAL.md): by installing or using UnMIX you accept it, and the app
> asks you to accept it before its first use and whenever it changes.
