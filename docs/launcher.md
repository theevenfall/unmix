# Launchers, the splash and the app window

How `run_web.*`, `launch.py`, `splash.py` and the Windows shortcut start, show and end the app.


Run the app: `uv run stem-remover` (opens nothing) or `run_web.bat` / `run_web.sh`, which set
`STEM_REMOVER_OPEN=1` (run_web.bat starts itself again minimized: the console stays out of the
way): `launch.py` opens the page in a Chrome/Edge `--app` window, maximized
(full screen only by hand since 2026-11-29: the preferences' General page or F11; `APP_WINDOW_FLAGS`; Chrome honours them only when it starts that process), once the port
answers, or only opens it when a stem-remover already serves it. Launchers listen on a port
picked once (`LAUNCH_PORTS`, settings.json `port`; localStorage is per origin, so it must not
change); plain runs stay on `DEFAULT_PORT` (5100). Both are apart from another build's (5000,
20000-59999), and the work dir is the app's own (`paths.APP_NAME`): two builds on one machine
share no cache, library, backup or localStorage. A server counts as already running only when its
`/api/system` names this app (`"app"`). The shortcut and the window are named `paths.APP_TITLE`. The entry
point is `launch.main` (the quit button also closes the page's window from the server: the page
sets a one-off title, `_close_window`, since a script may not close it): for the launchers it first starts `splash.py` (its own process, stdlib
tkinter, draggable, kept on top until it closes and shown again if minimised, never takes the focus;
a dark plate with a blue glow after Pro Tools' splash, the logo's knobs moving, a progress bar whose
percentage is only a sense of progress by stage, `PROGRESS`; its wordmark in Nunito Sans
ExtraBold, `nunito-sans-800.ttf` registered for that process only) before importing the server, tells it the stages on
stdin (`launch.splash_stage`), and closes it when the page asks for `/api/library`
(`page_loaded`); a startup failure turns it into an error with the log's path. A launcher
finding a stem-remover on the saved port opens it without importing the server. Windows shortcut:
`uv run python -m scripts.make_shortcut` ("unMIX": `uvw run run_web.pyw`, no console window at
all; `quiet.hide_child_windows` starts every child, ffmpeg included, with CREATE_NO_WINDOW, and
`logs.setup` writes only the file without a console). Without a console the launchers' server
ends itself once no page is connected (`server._watch_pages`: Socket.IO connections counted,
`PAGE_GONE_TICKS` 45 s, ticks of a sleeping thread so a sleeping computer doesn't count), and
it writes `work_dir()/server.pid`: a launcher finding that port taken but not answering ends that
process only (`launch.end_stale_server`). Code lives in `src/stem_remover/`

## A newer yt-dlp than the lock's

YouTube changes and yt-dlp follows it within days, so the version uv.lock pins falls behind
between releases and downloads start failing. The preferences' "Actualizar yt-dlp" (shown, and
allowed by the server, only while YouTube is turned on: `optin.py`) (and a dialog
after a separation whose YouTube download failed with `download_failed` or `youtube_blocked`)
calls `POST /api/yt-dlp/update`: `ytdlp_update.update` runs `uv pip install --no-config
--system-certs --no-deps --upgrade --target <work_dir>/yt-dlp/.staging-<hex> yt-dlp yt-dlp-ejs`
(uv from `$UV`, which `uv run` sets, else the PATH; the shortcut's `uvw` works the same) and,
when what it got is newer than the running version, renames that folder to the version. Nothing
from the request reaches the command; one update at a time (409 otherwise).

Not the venv: `uv run` (every launcher) syncs the lock's version back on each start. Not uv.lock:
a modified lock in the main checkout stops the next `git pull`. Each version has its own folder,
so the files the running server imported never change under it; the new one is used from the
next start (the dialog offers to close unMIX). `launch._serve` calls `ytdlp_update.activate()`
before the server imports yt_dlp: the newest folder whose name matches the version inside goes
first on sys.path, only while it is newer than the venv's (once a lock catches up, the venv's
wins); every other folder there is removed. The server logs the folder it uses. Deleting
`work_dir()/yt-dlp` undoes it all. Without dependencies on purpose: the venv has yt-dlp's
(`[default]`); a yt-dlp needing newer ones would wait for a lock update.

## macOS (2026-12-04, untried on a real Mac)

Demucs only: `models.available()` leaves BS-RoFormer out on `darwin` (it would run on the
CPU: MPS lacks its complex STFT), `/api/system` sends `"models"`, the page hides the model
choice and RoFormer's switch, and the server refuses it (400 `model_unavailable`). The lock
installs there as is: every package has an arm64 or universal2 wheel; torch 2.15.0 needs
macOS 14, so `install.sh` stops below it (Intel Macs get torch 2.2.2, best effort).
`launch.find_browser` looks for Chrome, Chromium and Edge in `/Applications` and
`~/Applications`, else the default browser. The splash is the same tkinter window
(`UI_FONT`: Helvetica Neue; the wordmark's font is registered only on Windows). Every
Windows-only call (`CREATE_NO_WINDOW`, `ctypes.windll`) sits behind `sys.platform`.
`scripts.make_shortcut` makes `~/Applications/UnMIX 1.0.app`: Info.plist, an `.icns` with
one 512 px PNG (`ic09`), and a bash launcher that adds Homebrew's and uv's folders to PATH
(Finder gives a bare one), `cd`s to the repo and runs `uv run stem-remover` with
`STEM_REMOVER_OPEN=1`; the server ends with the page (`_watch_pages`). Made locally, it has
no quarantine flag, so Gatekeeper lets it run; a repo downloaded as a ZIP needs
`xattr -dr com.apple.quarantine`. It never replaces an app with another bundle id. CI runs
the tests on `macos-15` and the slow ones weekly there; the conftest has the tests see both
models (`_every_model`) but test_models.py. The `.sh` files need the executable bit in git:
Windows doesn't record it (`git add --chmod=+x`).
