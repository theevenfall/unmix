"""The demo song: "Mind on The Run" by The Evenfall, already separated.

It is not in the repository. Its pack (a zip: the six stems as MP3, its tab,
its cover and its licence, all rights reserved: DEMO-LICENSE.md) is a file of
the project's GitHub release, built by scripts.make_demo_pack. The page offers
it once, when the library is empty (GET /api/demo); the user may take it then
or later from the preferences (POST /api/demo), or never: nothing is
downloaded unless they ask. The download must be the exact file pinned here
(size and SHA-256); then its contents are checked one by one and the song goes
into the stem cache like any other, under KEY.
"""

import hashlib
import json
import logging
import math
import shutil
import threading
import uuid
import zipfile

from . import limits, models, stem_cache
from .downloads import download_verified
from .errors import SeparationError
from .stems import STEMS

log = logging.getLogger(__name__)

URL = "https://github.com/theevenfall/unmix/releases/download/demo-1/unmix-demo.zip"
SOURCE = "github.com"  # what the page tells the user it comes from
# What scripts.make_demo_pack printed for the published pack (Demucs, from the
# album's master, 2026-12-04). None of them: the demo is not offered.
SHA256 = "cb66a22ec5a6fd20dda38e62388222026fa0733e02fa232a3fb6347c9e9b6333"
SIZE = 82_108_633

KEY = "f" + hashlib.sha256(b"unmix demo: Mind on The Run (The Evenfall)").hexdigest()
FORMAT = 1  # the pack's layout, in its manifest
MANIFEST = "manifest.json"
LICENSE = "LICENSE.txt"
COVER = "cover.jpg"
_SETTING = "demo"  # "declined" or "installed": the page asked once already
_MAX_ENTRY = 64 << 20  # bytes in any one file of the pack
_MAX_TEXT = 1 << 20  # in its manifest or licence

_lock = threading.Lock()
_state = {"busy": False, "pct": 0, "error": None}


class BadPack(Exception):
    """The pack's contents are not what a demo pack holds."""


def available():
    """Whether a pack is pinned (it is offered only then)."""
    return bool(SHA256 and SIZE)


def status():
    """What the page shows: {"available", "asked", "installed", "busy", "pct",
    "error", "size", "source"}. "asked" once the user took it or said no; the
    page offers it by itself only before."""
    with _lock:
        state = dict(_state)
    return {
        "available": available(),
        "asked": stem_cache.read_setting(_SETTING) in ("declined", "installed"),
        "installed": stem_cache.lookup(KEY) is not None,
        **state,
        "size": SIZE,
        "source": SOURCE,
    }


def decline():
    """The user said no: the page does not offer it by itself again."""
    if stem_cache.read_setting(_SETTING) is None:
        stem_cache.save_setting(_SETTING, "declined")


def start():
    """Download and install it in the background, unless it is running
    already, installed, or not available. Returns status()."""
    with _lock:
        ready = available() and not _state["busy"]
        if ready and stem_cache.lookup(KEY) is None:
            _state.update(busy=True, pct=0, error=None)
            threading.Thread(target=_run, name="demo", daemon=True).start()
    return status()


def _progress(done, total):
    with _lock:
        _state["pct"] = min(99, int(done * 100 / total))


def _run():
    error = None
    tmp = stem_cache.root() / stem_cache.TMP
    pack = tmp / f"demo-{uuid.uuid4().hex}.zip"
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        # The pack, then the song unpacked from it, then the margin.
        if limits.free_disk_bytes(tmp) < 2 * SIZE + limits.DISK_MARGIN:
            error = "demo_no_space"
            return
        download_verified(URL, pack, SHA256, SIZE, "demo", progress=_progress)
        install(pack)
        stem_cache.save_setting(_SETTING, "installed")
        log.info("Demo song installed")
    except SeparationError as e:
        error = (
            "demo_mismatch" if e.code == "model_mismatch" else "demo_download_failed"
        )
        log.warning("Demo song not installed: %s", e)
    except BadPack as e:
        error = "demo_mismatch"
        log.warning("Demo pack refused: %s", e)
    except Exception:
        error = "demo_failed"
        log.exception("Installing the demo song failed")
    finally:
        pack.unlink(missing_ok=True)
        with _lock:
            _state.update(busy=False, pct=0 if error else 100, error=error)


def _read(archive, name, limit):
    info = archive.getinfo(name)
    if info.file_size > limit:
        raise BadPack(f"{name} is too large")
    with archive.open(info) as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise BadPack(f"{name} is too large")
    return data


def _number(value, low, integer=False):
    kinds = (int,) if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, kinds):
        raise BadPack(f"not a number: {value!r}")
    if not (math.isfinite(value) and value >= low):
        raise BadPack(f"out of range: {value!r}")
    return value


def _text(value):
    if not (isinstance(value, str) and 0 < len(value) <= stem_cache.NAME_MAX):
        raise BadPack(f"not a name: {value!r}")
    return value


def read_manifest(data):
    """The manifest's fields, checked: {"title", "artist", "track",
    "duration", "model", "stems": {"scale", "frames", "samplerate"}, "tab":
    {"ext", "second_track"} or None}.

    Raises:
        BadPack: Anything missing, of the wrong kind or out of range.
    """
    try:
        manifest = json.loads(data)
    except ValueError:
        raise BadPack("the manifest is not JSON") from None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise BadPack("not a demo pack this version reads")
    stems = manifest.get("stems")
    tab = manifest.get("tab")
    if not isinstance(stems, dict) or not (tab is None or isinstance(tab, dict)):
        raise BadPack("the manifest lacks its stems")
    if manifest.get("model") not in models.LABELS:
        raise BadPack("unknown model")
    checked = {
        "title": _text(manifest.get("title")),
        "artist": _text(manifest.get("artist")),
        "track": _text(manifest.get("track")),
        "duration": _number(manifest.get("duration"), 0),
        "model": manifest["model"],
        "stems": {
            "scale": _number(stems.get("scale"), 1),
            "frames": _number(stems.get("frames"), 1, integer=True),
            "samplerate": _number(stems.get("samplerate"), 8000, integer=True),
        },
        "tab": None,
    }
    if tab is not None:
        second = tab.get("second_track")
        if tab.get("ext") not in stem_cache.TAB_EXTENSIONS:
            raise BadPack("unknown tab format")
        if second is not None:
            _number(second, 0, integer=True)
        checked["tab"] = {"ext": tab["ext"], "second_track": second}
    return checked


def install(pack):
    """Unpack the demo pack at `pack` into the stem cache under KEY. Only the
    files a pack holds are taken, each checked; nothing is written outside a
    scratch folder until all of them are.

    Raises:
        BadPack: The pack is not one.
    """
    folder = stem_cache.scratch_dir()
    try:
        try:
            archive = zipfile.ZipFile(pack)
        except zipfile.BadZipFile:
            raise BadPack("not a zip") from None
        with archive:
            manifest = read_manifest(_read(archive, MANIFEST, _MAX_TEXT))
            tab = manifest["tab"]
            wanted = {MANIFEST, LICENSE, COVER} | {f"stems/{s}.mp3" for s in STEMS}
            if tab is not None:
                wanted.add(f"tab.{tab['ext']}")
            names = set(archive.namelist())
            if names != wanted:
                raise BadPack(f"unexpected files: {sorted(names ^ wanted)}")
            _unpack(archive, folder, manifest)
        stem_cache.adopt(KEY, folder)
    except KeyError as e:  # ZipFile.getinfo: a file named twice, or missing
        raise BadPack(f"missing {e}") from None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _unpack(archive, folder, manifest):
    original = folder / stem_cache.ORIGINAL
    original.mkdir()
    for stem in STEMS:
        data = _read(archive, f"stems/{stem}.mp3", _MAX_ENTRY)
        if not (data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3")):
            raise BadPack(f"{stem} is not an MP3")
        (original / f"{stem}.mp3").write_bytes(data)
    stem_cache._write_json(
        original / stem_cache._META, {**manifest["stems"], "format": "mp3"}
    )
    cover = _read(archive, COVER, _MAX_ENTRY)
    if cover[:3] != b"\xff\xd8\xff":
        raise BadPack("the cover is not a JPEG")
    (folder / stem_cache._COVER).write_bytes(cover)
    (folder / LICENSE).write_bytes(_read(archive, LICENSE, _MAX_TEXT))
    tab = manifest["tab"]
    if tab is not None:
        data = _read(archive, f"tab.{tab['ext']}", _MAX_ENTRY)
        (folder / f"tab.{tab['ext']}").write_bytes(data)
        settings = {**stem_cache._new_tab_settings(tab["ext"])}
        settings["second_track"] = tab["second_track"]
        stem_cache._write_json(folder / stem_cache._TAB, settings)
    song = {k: manifest[k] for k in ("title", "duration", "model", "artist", "track")}
    stem_cache._write_json(folder / stem_cache._META, song)
