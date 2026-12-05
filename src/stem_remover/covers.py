"""Cover art and artists' pictures for the library: only what the user imports.

Nothing is looked up on the network: a song's cover and an artist's picture
(or its band's logo) are images the user imports by hand (JPEG or PNG, cropped
by the page), kept for good. A song's cover sits next to its stems
(stem_cache.write_cover); an artist's picture is kept by artist, not by song,
in work_dir()/artists (<id>.jpg or .png and <id>.json, the id a hash of the
name), so every song of an artist shares one.
"""

import hashlib
import json
import logging
import re
import threading

from . import atomic, paths, stem_cache

log = logging.getLogger(__name__)

ARTIST_ID = re.compile(r"[0-9a-f]{24}")
JPEG = b"\xff\xd8\xff"
PNG = b"\x89PNG\r\n\x1a\n"


def _is_image(data):
    return data[:3] == JPEG or data[:8] == PNG


def artist_id(name):
    """The id an artist's picture is kept under: names alike ("The Evenfall",
    "THE EVENFALL ") share it. None without a name."""
    plain = " ".join(str(name or "").split()).casefold()
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()[:24] if plain else None


def _artists_dir():
    return paths.work_dir() / "artists"


def artist_picture_path(aid):
    """The artist's picture file, or None (none imported)."""
    if not (isinstance(aid, str) and ARTIST_ID.fullmatch(aid)):
        return None
    for ext in ("jpg", "png"):
        path = _artists_dir() / f"{aid}.{ext}"
        if path.is_file():
            return path
    return None


def _artist_info(aid):
    try:
        info = json.loads((_artists_dir() / f"{aid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


def artist_is_logo(aid):
    """Whether the artist's picture is its band's logo (a wide PNG), not a photo."""
    info = _artist_info(aid)
    return bool(info and info.get("logo")) and artist_picture_path(aid) is not None


_artist_writes = threading.Lock()


def write_artist(aid, name, data, logo=False):
    """Keep `data` (JPEG or PNG bytes) as the artist's picture, or its band's
    logo, replacing any."""
    with _artist_writes:
        folder = _artists_dir()
        folder.mkdir(parents=True, exist_ok=True)
        ext = "png" if data[:8] == PNG else "jpg"
        atomic.write_bytes(folder / f"{aid}.{ext}", data)
        for other in ("jpg", "png"):  # one picture per artist
            if other != ext:
                (folder / f"{aid}.{other}").unlink(missing_ok=True)
        atomic.write_json(
            folder / f"{aid}.json",
            {"name": name, "source": "manual", "logo": bool(logo), "manual": True},
        )


def artist_picture_version(aid):
    """A number that changes whenever the artist's picture does (its file's
    time), or None: the page puts it in the picture's address, so a logo that
    replaces a photo isn't hidden behind the photo the page already holds."""
    path = artist_picture_path(aid)
    return int(path.stat().st_mtime * 1000) if path else None


_carried = threading.Event()
_carrying = threading.Lock()


def carry_renamed_artists():
    """Once per process: an artist names.py now names otherwise ("The Paper
    Lanterns" as "Paper Lanterns") keeps the picture (and its "manual" mark, or
    the miss) found under the old name, copied to the new name's id, so the
    library shows it at once and no scan looks for it again. Copied, not
    moved: the old files stay for a version before names.py."""
    if _carried.is_set():
        return
    with _carrying:
        if _carried.is_set():
            return
        try:
            folder = _artists_dir()
            for old, new in stem_cache.artist_renames().items():
                _carry_artist(folder, artist_id(old), artist_id(new))
        except Exception:
            log.exception("Carrying artists' pictures over to their new names failed")
        _carried.set()


def _carry_artist(folder, old, new):
    if not (old and new) or old == new or (folder / f"{new}.json").exists():
        return
    if not (folder / f"{old}.json").is_file():
        return
    with _artist_writes:
        for ext in ("jpg", "png"):
            path = folder / f"{old}.{ext}"
            if path.is_file():
                atomic.write_bytes(folder / f"{new}.{ext}", path.read_bytes())
        # The .json last: written, it says the artist was tried.
        atomic.write_bytes(
            folder / f"{new}.json", (folder / f"{old}.json").read_bytes()
        )
    log.info("Artist picture %s carried over to %s", old, new)


def _library_artists():
    """{id: name} of the library's artists, the first spelling of each."""
    found = {}
    for song in stem_cache.library():
        aid = artist_id(song.get("artist"))
        if aid and aid not in found:
            found[aid] = " ".join(song["artist"].split())
    return found


def library_artist_name(aid):
    """The library's spelling of the artist `aid`, or None if no song has it."""
    return _library_artists().get(aid) if isinstance(aid, str) else None


UPLOAD_MAX_BYTES = 10 << 20  # an image the user imports (the page sends it cropped)


def upload_cover(key, data):
    """Keep an image the user imported (JPEG or PNG) as the song's cover, for good.
    False if it isn't one, or the song is gone."""
    if (
        not _is_image(data)
        or len(data) > UPLOAD_MAX_BYTES
        or stem_cache.lookup(key) is None
    ):
        return False
    stem_cache.write_cover(key, data)
    return True


def upload_artist(aid, data, logo):
    """Keep an image the user imported as the artist's picture (a logo when they say
    so), for good. False if it isn't one, or no song has that artist."""
    name = library_artist_name(aid)
    if not _is_image(data) or len(data) > UPLOAD_MAX_BYTES or name is None:
        return False
    write_artist(aid, name, data, logo=bool(logo))
    return True
