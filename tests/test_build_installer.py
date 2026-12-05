"""scripts.build_installer: its pins, how it unpacks them, and the installers' sources.

Building needs Inno Setup or macOS and the network: the Installers workflow does that.
"""

import importlib.util
import io
import re
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_installer", ROOT / "scripts" / "build_installer.py"
)
b = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(b)


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_each_platform_pins_uv_ffmpeg_and_ffprobe(platform):
    targets = [t for pin in b.PINS[platform] for t in pin.members.values()]
    names = {Path(t).stem for t in targets}
    assert {"uv", "ffmpeg", "ffprobe"} <= names
    assert all(t.startswith(("uv/", "tools/")) for t in targets)
    for pin in b.PINS[platform]:
        assert pin.url.startswith("https://")
        assert re.fullmatch(r"[0-9a-f]{64}", pin.sha256)
        assert pin.size > 0


def test_the_app_files_are_in_the_repo():
    for name in b.APP_FILES + b.APP_TREES:
        assert (ROOT / name).exists(), name


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _tar(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_unpack_takes_the_wanted_members_by_their_last_part(tmp_path):
    pin = b.Pin("https://x/a.zip", 1, "0" * 64, {"ffmpeg.exe": "tools/ffmpeg.exe"})
    data = _zip({"build-1/bin/ffmpeg.exe": b"exe", "build-1/bin/ffplay.exe": b"no"})
    b.unpack(pin, data, tmp_path)
    assert (tmp_path / "tools" / "ffmpeg.exe").read_bytes() == b"exe"
    assert not (tmp_path / "tools" / "ffplay.exe").exists()


def test_unpack_reads_tarballs(tmp_path):
    pin = b.Pin("https://x/uv.tar.gz", 1, "0" * 64, {"uv": "uv/uv"})
    b.unpack(pin, _tar({"uv-aarch64-apple-darwin/uv": b"bin"}), tmp_path)
    assert (tmp_path / "uv" / "uv").read_bytes() == b"bin"


def test_unpack_refuses_an_archive_missing_a_member(tmp_path):
    pin = b.Pin("https://x/a.zip", 1, "0" * 64, {"ffprobe.exe": "tools/ffprobe.exe"})
    with pytest.raises(SystemExit, match="ffprobe.exe"):
        b.unpack(pin, _zip({"ffmpeg.exe": b"exe"}), tmp_path)


def test_fetch_refuses_a_file_that_is_not_the_pinned_one(tmp_path):
    pin = b.Pin("https://x/a.zip", 4, "0" * 64, {})
    (tmp_path / pin.sha256).write_bytes(b"evil")  # right size, wrong hash
    with pytest.raises(SystemExit, match="not the pinned file"):
        b.fetch(pin, tmp_path)


def test_fetch_uses_a_cached_file_that_matches(tmp_path):
    import hashlib

    pin = b.Pin("https://x/a.zip", 2, hashlib.sha256(b"ok").hexdigest(), {})
    (tmp_path / pin.sha256).write_bytes(b"ok")
    assert b.fetch(pin, tmp_path) == b"ok"  # no network: pytest-socket would fail it


def test_the_shortcuts_run_the_locked_environment_without_dev_tools():
    iss = (ROOT / "installer" / "windows" / "unmix.iss").read_text(encoding="utf-8")
    assert '#define Launch "run --frozen --no-dev run_web.pyw"' in iss
    assert "sync --frozen --no-dev" in iss
    assert "PrivilegesRequired=lowest" in iss
    assert "DisableDirPage=yes" in iss  # uninstalling deletes the folder whole


def test_the_mac_launcher_is_a_unix_script():
    data = (ROOT / "installer" / "macos" / "launcher.sh").read_bytes()
    assert data.startswith(b"#!/bin/bash\n")
    assert b"\r" not in data
    for setting in (
        b"UV_NO_DEV=1",
        b"UV_FROZEN=1",
        b"UV_PYTHON_INSTALL_DIR",
        b"UNMIX_SETUP_ONLY",
    ):
        assert setting in data


def test_the_mac_uninstaller_deletes_the_apps_own_folders():
    from platformdirs.macos import MacOS

    from stem_remover.paths import APP_NAME

    data = (ROOT / "installer" / "macos" / "uninstaller.sh").read_text(encoding="utf-8")
    assert data.startswith("#!/bin/bash\n") and "\r" not in data
    assert f'bundle_id="{b.BUNDLE_ID}"' in data  # removes only our app
    # paths.work_dir()'s parent there: songs, settings, backups, logs.
    library = MacOS(APP_NAME, appauthor=False).user_cache_dir
    assert Path(library).parts[-3:] == ("Library", "Caches", APP_NAME)
    assert f'library="$HOME/Library/Caches/{APP_NAME}"' in data
    launcher = (ROOT / "installer" / "macos" / "launcher.sh").read_text(
        encoding="utf-8"
    )
    assert 'data="$HOME/Library/Application Support/UnMIX"' in data
    assert 'data="$HOME/Library/Application Support/UnMIX"' in launcher


def test_the_windows_uninstaller_offers_to_delete_the_library_folder():
    from platformdirs.windows import Windows

    from stem_remover.paths import APP_NAME

    iss = (ROOT / "installer" / "windows" / "unmix.iss").read_text(encoding="utf-8")
    assert f"DelTree(ExpandConstant('{{localappdata}}\\{APP_NAME}')" in iss
    if sys.platform == "win32":  # platformdirs asks Windows itself for the folder
        # paths.work_dir() is <LOCALAPPDATA>\unmix\Cache\jobs: all of it under that folder.
        cache = Path(Windows(APP_NAME, appauthor=False).user_cache_dir)
        assert cache.parent.name == APP_NAME and cache.name == "Cache"
    assert "MB_DEFBUTTON2" in iss  # No is the default
