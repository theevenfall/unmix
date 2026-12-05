"""Build UnMIX's installer for this platform, into build/installer/:

- Windows: UnMIX-<version>-setup.exe (Inno Setup, installer/windows/unmix.iss).
- macOS (Apple silicon): UnMIX-<version>-macOS.dmg, holding UnMIX.app.

Both are light: they carry the app's code, uv and ffmpeg, and download Python and the
locked packages (uv sync) when installing (Windows) or on the first start (macOS).
uv and ffmpeg are pinned here by URL, size and SHA-256 (PINS); a pin whose file is
gone (ffmpeg's builds are rolling) fails the build: move it to a newer build.

    uv run --no-project --with platformdirs python -m scripts.build_installer

Inno Setup's compiler (ISCC.exe) is looked for on PATH, in $ISCC and where its
installer puts it. Details: docs/installers.md.
"""

import hashlib
import io
import os
import plistlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# stem_remover.paths and scripts.make_shortcut, without syncing torch (--no-project).
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from scripts.make_shortcut import BUNDLE_ID, icns_bytes, icon_bytes, png_bytes  # noqa: E402
from stem_remover.paths import APP_NAME, APP_TITLE  # noqa: E402

VERSION = APP_TITLE.rsplit(" ", 1)[-1]
NAME = APP_TITLE.rsplit(" ", 1)[0]
OUT = ROOT / "build" / "installer"
INSTALLER = ROOT / "installer"

# What the installed copy holds from the repo: the code, the lock, the texts users read.
APP_FILES = [
    ".python-version",
    "pyproject.toml",
    "uv.lock",
    "run_web.pyw",
    "LICENSE",
    "LEGAL.md",
    "DEMO-LICENSE.md",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
    "README.es.md",
    "MANUAL.md",
    "MANUAL.es.md",
]
APP_TREES = ["src"]


@dataclass(frozen=True)
class Pin:
    url: str
    size: int
    sha256: str
    # Archive member (by its last path part) -> where it goes in the staged app.
    members: dict


_BTBN = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-12-03-12-48"
)
_RIEDL = "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1"
_UV = "https://github.com/astral-sh/uv/releases/download/0.13.12"

PINS = {
    "win32": [
        Pin(
            f"{_UV}/uv-x86_64-pc-windows-msvc.zip",
            15_723_714,
            "12c4aa5774d2924cbc8b9b7a6b351951f9dfc5d7f11995742ed558434114bd1d",
            {"uv.exe": "uv/uv.exe", "uvw.exe": "uv/uvw.exe"},
        ),
        # LGPL v3 (no --enable-gpl), with libmp3lame: the exports are MP3.
        Pin(
            f"{_BTBN}/ffmpeg-n8.1.4-win64-lgpl-8.1.zip",
            171_084_773,
            "d81f1df9a5a09e246d64e8b92e9f674bb05bde97765f7a2e4c138c0c1f6d003b",
            {
                "ffmpeg.exe": "tools/ffmpeg.exe",
                "ffprobe.exe": "tools/ffprobe.exe",
                "LICENSE.txt": "tools/FFMPEG-LICENSE.txt",
            },
        ),
    ],
    "darwin": [
        Pin(
            f"{_UV}/uv-aarch64-apple-darwin.tar.gz",
            14_648_604,
            "d905e1a64548255c3ed1235fc933e5f7d0d5b7351d2b458c715d47577fe1412c",
            {"uv": "uv/uv"},
        ),
        # Signed by its builder; GPL (its x264/x265): THIRD_PARTY_NOTICES.md says where
        # its source is.
        Pin(
            f"{_RIEDL}/ffmpeg.zip",
            28_623_086,
            "1f66e9a690a7f1c9e60b012379f8869c11818d1797f45b21dbb2f2564ba61ae1",
            {"ffmpeg": "tools/ffmpeg"},
        ),
        Pin(
            f"{_RIEDL}/ffprobe.zip",
            28_541_295,
            "6ef2df5f575042923a28537ab37adf936f28bf3e7b85de23a1447ed447ec1dbd",
            {"ffprobe": "tools/ffprobe"},
        ),
    ],
}


def fetch(pin, cache):
    """The pinned file's bytes, from `cache` or downloaded; refused unless its size and
    SHA-256 are the pinned ones."""
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / pin.sha256
    if path.is_file():
        data = path.read_bytes()
    else:
        print(f"Downloading {pin.url}")
        request = urllib.request.Request(pin.url, headers={"User-Agent": "unmix-build"})
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
            data = response.read(pin.size + 1)
    if len(data) != pin.size or hashlib.sha256(data).hexdigest() != pin.sha256:
        raise SystemExit(f"{pin.url} is not the pinned file: move the pin (PINS).")
    path.write_bytes(data)
    return data


def _members(data, url):
    """(last path part, bytes, is executable) of every file in a .zip or .tar.gz."""
    if url.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if not info.is_dir():
                    executable = bool((info.external_attr >> 16) & 0o111)
                    yield (
                        info.filename.rsplit("/", 1)[-1],
                        archive.read(info),
                        executable,
                    )
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for info in archive.getmembers():
                if info.isfile():
                    data = archive.extractfile(info).read()
                    yield info.name.rsplit("/", 1)[-1], data, bool(info.mode & 0o111)


def unpack(pin, data, dest):
    """Write the pin's wanted members into `dest`; every one must be there."""
    wanted = dict(pin.members)
    for name, content, _ in _members(data, pin.url):
        target = wanted.pop(name, None)
        if target is None:
            continue
        path = dest / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        if not name.endswith((".txt", ".exe")):
            path.chmod(0o755)  # macOS binaries; a zip may not keep the bit
    if wanted:
        raise SystemExit(f"{pin.url} lacks {', '.join(wanted)}")


def tracked(paths):
    """The files git tracks under `paths` (no caches, nothing ignored)."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", *paths],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return [name for name in out.split("\0") if name]


def stage_app(dest):
    """Copy the app's files into `dest` (a fresh folder)."""
    if dest.exists():
        shutil.rmtree(dest)
    for name in tracked(APP_FILES + APP_TREES):
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    for pin in PINS[sys.platform]:
        unpack(pin, fetch(pin, OUT / "downloads"), dest)
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    # The macOS launcher copies the app again when this changes.
    (dest / "BUILD").write_text(f"{VERSION} {commit}\n", encoding="utf-8")


def iscc():
    """Inno Setup's compiler, or exit saying how to get it."""
    candidates = [os.environ.get("ISCC"), shutil.which("ISCC")]
    for base, below in (
        ("LOCALAPPDATA", "Programs"),
        ("ProgramFiles(x86)", ""),
        ("ProgramFiles", ""),
    ):
        if os.environ.get(base):
            candidates.append(Path(os.environ[base], below, "Inno Setup 6", "ISCC.exe"))
    for candidate in filter(None, candidates):
        if Path(candidate).is_file():
            return Path(candidate)
    raise SystemExit("Inno Setup 6 not found: winget install JRSoftware.InnoSetup")


def build_windows():
    work = OUT / "windows"
    stage = work / "stage"
    stage_app(stage)
    (stage / f"{APP_NAME}.ico").write_bytes(icon_bytes())
    (work / "wizard-small.png").write_bytes(png_bytes(128))
    (work / "wizard.png").write_bytes(png_bytes(256))
    subprocess.run(
        [
            str(iscc()),
            "/Qp",
            f"/DAppVersion={VERSION}",
            f"/DAppName={NAME}",
            f"/DStage={stage}",
            f"/DWork={work}",
            f"/DOut={OUT}",
            f"/DIcon={APP_NAME}.ico",
            str(INSTALLER / "windows" / "unmix.iss"),
        ],
        check=True,
    )
    return OUT / f"{NAME}-{VERSION}-setup.exe"


UNINSTALLER_ID = f"{BUNDLE_ID}.uninstall"


def mac_bundle(app, name, bundle_id, script):
    """An .app at `app` whose executable is installer/macos/`script`. Returns `app`."""
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    executable = contents / "MacOS" / APP_NAME
    executable.write_bytes((INSTALLER / "macos" / script).read_bytes())
    executable.chmod(0o755)
    (contents / "Resources" / f"{APP_NAME}.icns").write_bytes(icns_bytes())
    info = {
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": bundle_id,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIconFile": APP_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "LSMinimumSystemVersion": "14.0",
        "LSArchitecturePriority": ["arm64"],
    }
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(info, f)
    return app


def build_macos():
    work = OUT / "macos"
    if work.exists():
        shutil.rmtree(work)
    dmg_folder = work / "dmg"
    app = mac_bundle(dmg_folder / f"{NAME}.app", NAME, BUNDLE_ID, "launcher.sh")
    stage_app(app / "Contents" / "Resources" / "app")
    # Dragging the app to the Trash leaves its downloads and the library behind.
    mac_bundle(
        dmg_folder / f"Uninstall {NAME}.app",
        f"Uninstall {NAME}",
        UNINSTALLER_ID,
        "uninstaller.sh",
    )
    (dmg_folder / "Applications").symlink_to("/Applications")
    dmg = OUT / f"{NAME}-{VERSION}-macOS.dmg"
    dmg.unlink(missing_ok=True)
    subprocess.run(
        ["hdiutil", "create", "-volname", NAME, "-srcfolder", str(work / "dmg")]
        + ["-ov", "-format", "UDZO", str(dmg)],
        check=True,
    )
    return dmg


def main():
    if sys.platform == "win32":
        made = build_windows()
    elif sys.platform == "darwin":
        made = build_macos()
    else:
        raise SystemExit(
            "Installers are built on Windows or macOS (Linux: install.sh)."
        )
    digest = hashlib.sha256(made.read_bytes()).hexdigest()
    print(f"{made}\n  {made.stat().st_size:,} bytes, SHA-256 {digest}")


if __name__ == "__main__":
    main()
