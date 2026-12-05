#!/usr/bin/env python3
"""Make an "UnMIX 1.0" shortcut (paths.APP_TITLE): on Windows on the Desktop and in the
Start menu, on macOS an app in ~/Applications (mac_app).

It runs run_web.pyw through uvw (uv without a console): no console window at
all, the page in a window of its own, and a second click while it runs only
opens the page again. The server ends when no page is left (its window closed,
or hung) or with the page's power button; a server left hung is ended by the
next launch. Without uvw it falls back to run_web.bat, its console minimized.
Run it again after moving the repo.

On macOS the app runs run_web.sh's command (uv run stem-remover, with
STEM_REMOVER_OPEN=1) with no Terminal window; Finder starts it with a bare PATH,
so it adds Homebrew's and uv's usual folders.

Run from the repository root: uv run python -m scripts.make_shortcut
"""

import base64
import hashlib
import os
import plistlib
import shlex
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

from platformdirs import user_data_path

from stem_remover.paths import APP_NAME, APP_TITLE

# The shortcut's name: not another build's, which would replace it on the Desktop.
NAME = APP_TITLE
ROOT = Path(__file__).resolve().parent.parent
# The icon: unMIX's logo (static/img/unmix.svg): five faders in blue and gold on nothing
# (transparent): lines silver and blue in turn, gold knobs, each shape edged about one
# pixel wide (at every size) in a slightly darker shade of its own colour. In units of a 256 square: (x, y, w, h).
SIZES = (16, 24, 32, 48, 64, 128, 256)
INK = (0xC8, 0xCD, 0xD4)
INK_EDGE = (0xA7, 0xAD, 0xB6)
BLUE = (0x0B, 0x4F, 0xAE)
BLUE_EDGE = (0x08, 0x40, 0x8F)
KNOB = (0xF6, 0xC5, 0x00)
KNOB_EDGE = (0xCF, 0xA4, 0x00)
LINES = [(45 + 40 * i, 44, 10, 168) for i in range(5)]
KNOBS = [(31, 78), (71, 148), (111, 110), (151, 62), (191, 128)]
KNOB_W, KNOB_H = 38, 24
SUPERSAMPLE = 4
PNG_SIZE = 512


def _shape_colour(u, v, box, colours, edge):
    """colours = (fill, edge colour): fill inside box, the edge colour within `edge`
    units of its border, None outside."""
    x, y, w, h = box
    if not (
        x - edge / 2 <= u < x + w + edge / 2 and y - edge / 2 <= v < y + h + edge / 2
    ):
        return None
    inner = (
        x + edge / 2 <= u < x + w - edge / 2 and y + edge / 2 <= v < y + h - edge / 2
    )
    return colours[0] if inner else colours[1]


def _colour_at(u, v, edge=1.0):
    """RGBA at (u, v) in the 256 square, y down; `edge` is the border's width in units."""
    for x, y in KNOBS:
        colour = _shape_colour(u, v, (x, y, KNOB_W, KNOB_H), (KNOB, KNOB_EDGE), edge)
        if colour:
            return (*colour, 255)
    for n, line in enumerate(LINES):
        colour = _shape_colour(
            u, v, line, (BLUE, BLUE_EDGE) if n % 2 else (INK, INK_EDGE), edge
        )
        if colour:
            return (*colour, 255)
    return (0, 0, 0, 0)


def _pixels(size):
    """One size: RGBA rows top-down, each pixel the average of SUPERSAMPLE^2 samples."""
    rows = []
    step = 256 / size / SUPERSAMPLE
    for y in range(size):
        row = bytearray()
        for x in range(size):
            total = [0, 0, 0, 0]
            for sy in range(SUPERSAMPLE):
                for sx in range(SUPERSAMPLE):
                    r, g, b, a = _colour_at(
                        (x * SUPERSAMPLE + sx + 0.5) * step,
                        (y * SUPERSAMPLE + sy + 0.5) * step,
                        edge=256 / size,
                    )
                    total[0] += r * a
                    total[1] += g * a
                    total[2] += b * a
                    total[3] += a
            n = SUPERSAMPLE * SUPERSAMPLE
            alpha = total[3] / n
            rgb = [round(c / total[3]) for c in total[:3]] if alpha else [0, 0, 0]
            row += bytes((*rgb, round(alpha)))
        rows.append(bytes(row))
    return rows


def _image(size):
    """One size for the .ico: a BMP header, then BGRA rows bottom-up and the AND mask."""
    pixels = b"".join(
        bytes((row[i + 2], row[i + 1], row[i], row[i + 3]))
        for row in reversed(_pixels(size))
        for i in range(0, len(row), 4)
    )
    mask = bytes(((size + 31) // 32 * 4) * size)
    header = struct.pack("<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, 0, 0, 0, 0, 0)
    return header + pixels + mask


def png_bytes(size=PNG_SIZE):
    """The logo as an RGBA PNG, for whatever wants a picture rather than an .ico
    (a macro pad's key, say: they pick the .ico's smallest size and blow it up)."""

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + row for row in _pixels(size))
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def icon_bytes():
    """A 32-bit .ico with every size of SIZES (BMP images, rows bottom-up)."""
    images = [_image(size) for size in SIZES]
    offset = 6 + 16 * len(images)
    entries = b""
    for size, image in zip(SIZES, images, strict=True):
        side = 0 if size == 256 else size  # 0 means 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(image), offset)
        offset += len(image)
    return struct.pack("<HHH", 0, 1, len(images)) + entries + b"".join(images)


# Paths reach PowerShell through the environment, never inside the script text.
_POWERSHELL = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$shell = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'),
                      [Environment]::GetFolderPath('Programs'))) {
    $link = $shell.CreateShortcut((Join-Path $folder ($env:SR_NAME + '.lnk')))
    if ($env:SR_UVW) {
        $link.TargetPath = $env:SR_UVW
        $link.Arguments = 'run --directory "' + $env:SR_ROOT + '" "' + $env:SR_PYW + '"'
        $link.WindowStyle = 1
    } else {
        $link.TargetPath = $env:ComSpec
        $link.Arguments = '/c "' + $env:SR_BAT + '"'
        $link.WindowStyle = 7
    }
    $link.WorkingDirectory = $env:SR_ROOT
    $link.IconLocation = $env:SR_ICON + ',0'
    $link.Description = 'Start ' + $env:SR_NAME + ' and open it'
    $link.Save()
    Write-Output $link.FullName
}
"""


BUNDLE_ID = f"io.github.theevenfall.{APP_NAME}"
# Finder starts an app with PATH=/usr/bin:/bin:/usr/sbin:/sbin: where Homebrew (Apple
# silicon, then Intel) and uv's installer put ffmpeg and uv.
_MAC_PATH = "/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.cargo/bin"


def icns_bytes():
    """The logo as a macOS .icns: one 512 px PNG ("ic09"), which macOS scales."""
    png = png_bytes(512)
    entry = b"ic09" + struct.pack(">I", 8 + len(png)) + png
    return b"icns" + struct.pack(">I", 8 + len(entry)) + entry


def mac_launcher(root=ROOT):
    """The app's executable: a shell script that runs UnMIX from `root`."""
    lines = [
        "#!/bin/bash",
        "# Made by scripts.make_shortcut: run it again after moving the repo.",
        f'export PATH="{_MAC_PATH}:$PATH"',
        f"cd {shlex.quote(str(root))} || exit 1",
        "export STEM_REMOVER_OPEN=1",
        "exec uv run stem-remover >/dev/null 2>&1  # it logs to its own file",
    ]
    return "\n".join(lines) + "\n"


def mac_app(folder, root=ROOT):
    """Write "<NAME>.app" into `folder`, replacing one this script made before.
    Returns its path. Made here, it carries no quarantine: Gatekeeper lets it run."""
    app = folder / f"{NAME}.app"
    if app.exists():
        try:
            with open(app / "Contents" / "Info.plist", "rb") as f:
                ours = plistlib.load(f).get("CFBundleIdentifier") == BUNDLE_ID
        except (OSError, plistlib.InvalidFileException):
            ours = False
        if not ours:
            raise SystemExit(f"{app} exists and is not ours: not touching it.")
        shutil.rmtree(app)
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    info = {
        "CFBundleName": NAME,
        "CFBundleDisplayName": NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIconFile": APP_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": NAME.rsplit(" ", 1)[-1],
        "LSMinimumSystemVersion": "14.0",
    }
    with open(contents / "Info.plist", "wb") as f:
        plistlib.dump(info, f)
    launcher = contents / "MacOS" / APP_NAME
    launcher.write_bytes(mac_launcher(root).encode("utf-8"))  # \n, even on Windows
    launcher.chmod(0o755)
    (contents / "Resources" / f"{APP_NAME}.icns").write_bytes(icns_bytes())
    return app


def uvw():
    """uv's console-less twin (uvw.exe), next to uv, or None."""
    found = shutil.which("uvw")
    if found:
        return found
    uv = shutil.which("uv")
    twin = Path(uv).with_name("uvw.exe") if uv else None
    return str(twin) if twin and twin.is_file() else None


def main():
    if sys.platform == "darwin":
        print(f"✓ {mac_app(Path.home() / 'Applications')}")
        return 0
    if sys.platform != "win32":
        print("Only Windows and macOS: run ./run_web.sh, which opens the page too.")
        return 1
    folder = user_data_path(APP_NAME, appauthor=False)
    folder.mkdir(parents=True, exist_ok=True)
    # Explorer caches a shortcut's icon by path: a new logo under the same name kept
    # showing the old one. Naming the file after its content makes every logo a new path.
    data = icon_bytes()
    icon = folder / f"{APP_NAME}-{hashlib.sha256(data).hexdigest()[:8]}.ico"
    icon.write_bytes(data)
    (folder / f"{APP_NAME}.png").write_bytes(png_bytes())
    env = {
        **os.environ,
        "SR_NAME": NAME,
        "SR_BAT": str(ROOT / "run_web.bat"),
        "SR_PYW": str(ROOT / "run_web.pyw"),
        "SR_UVW": uvw() or "",
        "SR_ROOT": str(ROOT),
        "SR_ICON": str(icon),
    }
    script = base64.b64encode(_POWERSHELL.encode("utf-16-le")).decode()
    command = ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", script]
    done = subprocess.run(
        command, env=env, capture_output=True, encoding="utf-8", errors="replace"
    )
    if done.returncode != 0:
        print(done.stderr.strip() or "PowerShell failed", file=sys.stderr)
        return 1
    for line in done.stdout.splitlines():
        print(f"✓ {line}")
    for old in folder.glob(f"{APP_NAME}-*.ico"):  # no shortcut points at them any more
        if old != icon:
            old.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
