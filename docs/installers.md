# Installers

What `scripts/build_installer.py` makes, how each installer works and what was decided.

## What they are

Light installers (2026-12-05): they carry the app's code (the git-tracked files of
`APP_FILES` and `src/`), uv and ffmpeg, and download Python and the locked packages with
`uv sync --frozen --no-dev` on the user's machine. A full bundle would weigh about 3 GB on
Windows (CUDA torch) and would need Python and torch packed per platform; this way the
installer is ~95 MB (Windows, almost all ffmpeg) and the lock stays the single source.

uv and ffmpeg are pinned in `PINS` by URL, size and SHA-256; downloads are cached in
`build/installer/downloads` by hash. BtbN's ffmpeg builds are rolling (old ones are
deleted): when a pin's file is gone the build fails, and the pin moves to a newer build
(check `--enable-libmp3lame` and no `--enable-gpl` in the binary's strings, then update
THIRD_PARTY_NOTICES.md). The app finds the bundled ffmpeg through `paths.TOOLS_DIR`
(`tools/` beside `src/`), put first on PATH by `paths.use_bundled_tools()` in
`launch.main`; a checkout has no `tools/` and uses the PATH's.

Build on the platform itself:

    uv run --no-project --with platformdirs python -m scripts.build_installer

(`--no-project`: it needs only `stem_remover.paths` and `scripts.make_shortcut`'s icons,
not torch). The `Installers` workflow builds both, installs each as a user would and
checks the app imports and finds its ffmpeg with the MP3 encoder; on a tag `v*` it puts
them in a draft release.

## Windows (`installer/windows/unmix.iss`, Inno Setup 6.7)

- Per user, no administrator: `%LOCALAPPDATA%\Programs\UnMIX`, fixed (no folder page),
  because uninstalling deletes that folder whole: the environment, uv's cache
  (`UV_CACHE_DIR`) and Python (`UV_PYTHON_INSTALL_DIR`), both set only for the install's
  sync; the environment remembers its Python. Not a `uv.toml`: one beside
  `pyproject.toml` makes uv ignore its `[tool.uv]` (the CUDA index), and it has no Python
  folder setting. The library (the user's cache folder) stays.
- `RedirectionGuard=no`: Inno 6.7 turns that mitigation on by default, and uv's Python
  folder holds junctions it then refuses (error 448). It guards elevated installers; this
  one runs as the user.
- After copying, a page with a moving bar runs `uv sync` and shows uv's lines; its output
  goes to `install.log`. A failure offers Retry/Cancel; a silent install that failed ends
  with exit code 10.
- Shortcuts (Start menu, optional desktop) run `uv\uvw.exe run --frozen --no-dev
  run_web.pyw`: no console. `--no-dev` because `uv run` would otherwise install the dev
  group.
- The uninstaller then asks whether to delete the library too (`%LOCALAPPDATA%\unmix`,
  where `paths.work_dir()` lives), No being the default; a silent uninstall keeps it.
  Demucs' weights stay in torch hub's shared cache.
- Setup and the uninstaller end UnMIX's processes running from that folder first
  (`StopRunningCopy`). An update reinstalls `src` whole (`[InstallDelete]`) and syncs
  again; the same `AppId` finds it.
- `WizardStyle=modern dark`, Spanish and English (picked from Windows' language).
- Not signed: SmartScreen warns (More info › Run anyway). Signing needs a certificate.

## macOS (`installer/macos/launcher.sh`, a .dmg)

- A .dmg with `UnMIX.app` and an Applications link: drag to install. The app holds the
  code, uv and ffmpeg in `Contents/Resources/app`; its executable is `launcher.sh`.
- The bundle is read-only and quarantined, so the launcher runs from a copy in
  `~/Library/Application Support/UnMIX/app`, made again when the bundle's `BUILD` (version
  and commit) changes, quarantine removed, the old `.venv` kept. Python and uv's cache
  live beside it (`UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR`, set on every start).
- The first start (and the first after an update) runs `uv sync` with a dialog whose only
  button cancels it; a failure shows an alert with `install.log`'s path.
  `UNMIX_SETUP_ONLY=1` does that without dialogs and exits (the workflow's check).
- `Uninstall UnMIX.app` in the .dmg (`uninstaller.sh`): dragging the app to the Trash
  would leave the downloads in Application Support. It asks, ends the processes running
  from that copy, deletes it and the app (only a bundle with our id, in /Applications or
  ~/Applications), and the library (`~/Library/Caches/unmix`) only if the user says so.
  `UNMIX_UNINSTALL_YES=1` (and `UNMIX_UNINSTALL_LIBRARY=1`) runs it without dialogs: the
  workflow's check. It is quarantined too: it needs Open Anyway like the app.
- Apple silicon only (Intel was never tried), macOS 14+. Not signed nor notarized (that
  needs a paid Apple developer account): the first open is refused until System Settings
  › Privacy & Security › Open Anyway. The macOS ffmpeg comes signed by its builder.
- Never tried on a real Mac: only the workflow's install check.

## Dropped ideas

- PyInstaller/briefcase bundles: gigabytes, and torch's CUDA libraries per platform.
- ffmpeg downloaded at install time: one more site the install depends on.
- A .pkg for macOS: it installs as root, and the environment must belong to the user.
