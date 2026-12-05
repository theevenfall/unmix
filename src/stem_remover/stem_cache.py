"""A disk cache of separated stems, so each song is separated only once per model.

Every song has a folder named after its key (a hash of the YouTube link or of
the uploaded file's bytes, and of the model that separated it, so stems of two
models never mix) with one folder per variant: "original", as the model
wrote it, and transformed ones such as "p+2" (transposed) or "p-3t85" (also
at 85% tempo). A variant holds one MP3 (320 kbps) per stem: about a
quarter of the 24-bit FLAC it used to hold, so four times the songs fit.
Measured on a cached song: the six decoded stems summed sit 35.5 dB over
their coding noise, every stem keeps its length to the sample, and both
ffmpeg and Chrome's decodeAudioData drop the encoder's delay, so the preview
plays these files as they are. Variants stored before hold FLAC (their
meta.json has no "format"); convert_old() re-encodes them.

Stems may peak above 1.0 (both models write them unclipped). Each variant is
stored divided by a `scale` (1.0 unless a stem peaks above HEADROOM) and
multiplied back when restored, so the balance between stems is kept.

Once the cache passes max_bytes(), transformed variants go first, least
recently used first: they render again in seconds, while an original costs a
separation (and maybe a download). Only then do whole songs go. A song being
read or written is never evicted. Storing is best-effort: a full disk only
means no cache.

The global lock is held only to move, delete or pin folders, never while
audio is encoded or decoded: a preview's touch() never waits for a store.
"""

import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
import unicodedata
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path

import numpy as np
import soundfile as sf

from . import atomic, audio, limits, models, names, paths
from .audio import BLOCK_FRAMES, HEADROOM, peak
from .errors import JobError
from .stems import STEMS

ORIGINAL = "original"
MAX_GB_ENV = "STEM_REMOVER_CACHE_GB"
DEFAULT_MAX_GB = 8
MAX_VARIANTS = 4  # transformed variants kept per song, besides the original
# The limit set from the page (preferences), in GB; STEM_REMOVER_CACHE_GB
# overrides it. Kept in work_dir()/settings.json.
LIMIT_GB_MIN, LIMIT_GB_MAX = 1, 1000
NAME_MAX = 200  # characters in an artist or track name given by rename()
_SETTINGS = "settings.json"

_KEY = re.compile(r"[fy][0-9a-f]{64}")
_VARIANT = re.compile(r"original|(?=.)(p[+-][1-9])?(t[0-9]{2,3})?")
_META = "meta.json"
_ANALYSIS = "analysis.json"  # beats and key (analysis.py), next to meta.json
_GUITAR_PAN = "guitar_pan.json"  # whether its guitars differ by pan (guitar_pan.py)
_TAB_WORDS = "tab_words.json"  # a tab's lyrics timed against the vocals (lyrics.py)
_HARMONY = "harmony.npz"  # pitch classes per 46 ms of its stems (chord_timing.py)
# A Guitar Pro tab imported for the song: the file as tab.<ext>, its settings
# in tab.json, both next to meta.json. Song files, not a variant: trimming
# variants leaves them, and they go with the song.
_TAB = "tab.json"
_COVER = "cover.jpg"  # the song's cover art (covers.py), next to meta.json
_LYRICS = "lyrics.json"  # the song's lyrics (lyrics.py), or a miss remembered
TAB_EXTENSIONS = ("gp3", "gp4", "gp5", "gpx", "gp")
FORMAT = "mp3"  # how variants are stored; "flac" in older ones
_MP3_BYTES_PER_SECOND = 320_000 // 8  # per stem
# A stem whose loudest second stays under this (dBFS) is bleed or silence
# (a piano stem in a rock song): stored at a variable bitrate, about a tenth
# of 320 kbps there, its coding noise under -90 dBFS. Measured on real stems:
# at -42 dBFS it saved only 22%, so louder ones keep 320 kbps.
QUIET_DB = -50

# Scratch files beside the songs, cleared at every start. Its own name: the
# library may be a folder of the user's, and a "_tmp" there once went with it.
TMP = ".stem_remover_tmp"

# Guards the folder tree (renames, deletes, eviction) and the pins below.
_lock = threading.RLock()
# Guards settings.json's read-change-write (save_setting).
_settings_lock = threading.Lock()
_render_locks = {}
_in_use = Counter()  # key -> readers and writers at work: eviction skips it


def default_root():
    """The library's folder unless the user picked another: inside the work
    dir, not named like a job (a UUID), so purging orphan job folders leaves it."""
    return paths.work_dir() / "stems"


_root_seen = {}  # settings.json's path -> (its mtime, the folder it names)


def root():
    """The library's folder: the one picked in the preferences
    (set_library_dir, kept in work_dir()/settings.json), else default_root()."""
    settings = paths.work_dir() / _SETTINGS
    try:
        stamp = settings.stat().st_mtime_ns
    except OSError:
        return default_root()
    seen = _root_seen.get(settings)
    if seen is None or seen[0] != stamp:
        saved = _read_json(settings)
        folder = saved.get("library_dir") if isinstance(saved, dict) else None
        picked = (
            Path(folder)
            if isinstance(folder, str) and folder and Path(folder).is_absolute()
            else None
        )
        _root_seen[settings] = seen = (stamp, picked)
    return seen[1] or default_root()


def read_setting(name):
    """One value from work_dir()/settings.json (None if missing). Not
    checked: the caller decides what it accepts."""
    saved = _read_json(paths.work_dir() / _SETTINGS)
    return saved.get(name) if isinstance(saved, dict) else None


def save_setting(name, value):
    """Keep one value in work_dir()/settings.json (None removes it)."""
    _save_setting(name, value)


def _save_setting(name, value):
    path = paths.work_dir() / _SETTINGS
    with _settings_lock:  # read, change, write: two at once lost one of them
        saved = _read_json(path)
        saved = saved if isinstance(saved, dict) else {}
        if value is None:
            saved.pop(name, None)
        else:
            saved[name] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, saved)


class FolderError(ValueError):
    """A library folder that can't be used; `code` says why."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def set_library_dir(folder):
    """Make `folder` (absolute; None: the default) the library's folder and
    move every song there. A song the new folder already has is left where it
    was (counted in "kept"). Refused (FolderError) while a song is in use.

    Returns:
        dict: {"folder", "moved", "kept"}.
    """
    target = Path(folder) if folder else default_root()
    if not target.is_absolute():
        raise FolderError(f"Not an absolute path: {folder}", "folder_not_absolute")
    old = root()
    target = target.resolve()
    current = old.resolve()
    if target == current:
        return {"folder": str(old), "moved": 0, "kept": 0}
    if target.is_relative_to(current) or current.is_relative_to(target):
        raise FolderError("One folder is inside the other.", "folder_nested")
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / f".stem_remover_{uuid.uuid4().hex}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as e:
        raise FolderError(f"Can't write in {target}: {e}", "folder_unwritable") from e
    with _lock:
        if _in_use:
            raise FolderError("A song is in use.", "song_in_use")
        songs, kept = [], 0
        if old.is_dir():
            for song in sorted(old.iterdir()):
                if not (song.is_dir() and is_key(song.name)):
                    continue
                if (target / song.name).exists():
                    kept += 1
                else:
                    songs.append(song)
        _move_songs(songs, target)
        if old.is_dir():
            shutil.rmtree(old / TMP, ignore_errors=True)
            with suppress(OSError):
                old.rmdir()  # only if nothing else is left there
        _save_setting(
            "library_dir", None if target == default_root().resolve() else str(target)
        )
    moved = len(songs)
    return {"folder": str(target), "moved": moved, "kept": kept}


_PARTIAL = ".partial"  # a song still being copied to the new folder: not a key


def _same_disk(a, b):
    return a.stat().st_dev == b.stat().st_dev


def _move_songs(songs, target):
    """Move `songs` (folders) into `target`, all or none: a failure halfway
    (disk full, a locked file) leaves every song where it was and the target
    as it was, then raises FolderError. Under _lock."""
    for leftover in target.glob(f"*{_PARTIAL}"):  # an earlier move that died
        shutil.rmtree(leftover, ignore_errors=True)
    if not songs:
        return
    if _same_disk(songs[0], target):  # renames
        done = []
        try:
            for song in songs:
                os.replace(song, target / song.name)
                done.append(song)
        except OSError as e:
            for song in reversed(done):
                with suppress(OSError):
                    os.replace(target / song.name, song)
            raise FolderError(
                f"Couldn't move the songs: {e}", "folder_move_failed"
            ) from e
        return
    needed = sum(_size(song) for song in songs) + limits.DISK_MARGIN
    if limits.free_disk_bytes(target) < needed:
        raise FolderError(
            "Not enough room in that folder for the songs.", "folder_full"
        )
    # Another disk: copy every song first, so a failure loses nothing; only
    # then put the copies in place and remove the originals.
    copies = []
    try:
        for song in songs:
            copy = target / (song.name + _PARTIAL)
            copies.append(copy)
            shutil.copytree(song, copy)
    except OSError as e:
        for copy in copies:
            shutil.rmtree(copy, ignore_errors=True)
        raise FolderError(f"Couldn't copy the songs: {e}", "folder_move_failed") from e
    for song, copy in zip(songs, copies, strict=True):
        os.replace(copy, target / song.name)  # same folder: a rename
        shutil.rmtree(song, ignore_errors=True)


def limit_fixed():
    """True when STEM_REMOVER_CACHE_GB sets the limit: the page can't change it."""
    return MAX_GB_ENV in os.environ


def _saved_gb():
    saved = _read_json(paths.work_dir() / _SETTINGS)
    gb = saved.get("cache_gb") if isinstance(saved, dict) else None
    if isinstance(gb, bool) or not isinstance(gb, (int, float)):
        return None
    return gb if LIMIT_GB_MIN <= gb <= LIMIT_GB_MAX else None


def max_bytes():
    if limit_fixed():
        try:
            gb = float(os.environ[MAX_GB_ENV])
        except ValueError:
            gb = DEFAULT_MAX_GB
        if not math.isfinite(gb) or gb < 0:
            gb = DEFAULT_MAX_GB
    else:
        gb = _saved_gb() or DEFAULT_MAX_GB
    return int(gb * (1 << 30))


def set_limit_gb(gb):
    """Keep `gb` as the cache's limit and evict down to it."""
    if not LIMIT_GB_MIN <= gb <= LIMIT_GB_MAX:
        raise ValueError(f"cache limit out of range: {gb!r}")
    _save_setting("cache_gb", gb)
    evict()


def usage():
    """{"songs", "bytes", "max_bytes", "fixed"}: separated songs, what the
    cache takes on disk (tabs and analyses included), its limit, and whether
    the environment sets it."""
    base = root()
    used = 0
    if base.is_dir():
        for song in base.iterdir():
            if song.is_dir() and is_key(song.name):
                with suppress(OSError):  # deleted while counting
                    used += _size(song)
    return {
        "songs": len(library()),
        "bytes": used,
        "max_bytes": max_bytes(),
        "fixed": limit_fixed(),
    }


def _salt(model):
    """What a key hashes besides the song, so each model's stems get their own
    key. Empty for Demucs: its keys stay what they were before there was a
    second model, and stems cached back then keep being found."""
    return b"" if model == models.DEMUCS else model.encode() + b"\0"


def key_for_url(url, model):
    """Key of a YouTube video separated by `model`, from its canonical link."""
    return "y" + hashlib.sha256(_salt(model) + url.encode()).hexdigest()


def key_for_file(path, model):
    """Key of an uploaded file separated by `model`, from its bytes: same
    audio and model, same stems."""
    digest = hashlib.sha256(_salt(model))
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return "f" + digest.hexdigest()


def is_key(value):
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def is_variant(value):
    return isinstance(value, str) and _VARIANT.fullmatch(value) is not None


def variant_name(semitones=0, tempo=100):
    """ "original", "p+2", "t85" or "p-3t85"."""
    name = (f"p{semitones:+d}" if semitones else "") + (
        f"t{tempo}" if tempo != 100 else ""
    )
    return name or ORIGINAL


def _song_dir(key):
    if not is_key(key):
        raise ValueError(f"invalid stem cache key: {key!r}")
    return root() / key


def _variant_dir(key, variant):
    if not is_variant(variant):
        raise ValueError(f"invalid stem cache variant: {variant!r}")
    return _song_dir(key) / variant


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    """Write whole or not at all: a crash mid-write must not leave half a file.
    A song's own files (cover, lyrics, analysis, names...) leave its last use
    as it was: see _keeping_use."""
    with _keeping_use(path.parent):
        atomic.write_json(path, data)


@contextmanager
def _keeping_use(folder):
    """Change a song folder's files without making it "just used": eviction and
    the library read its modification time as the last use, and on NTFS any
    file written, replaced or removed in it changes that time (a covers scan
    once made every song without a cover the most recent, so the songs really
    played went first). Any other folder is left to the write."""
    used = None
    if folder.parent == root() and is_key(folder.name):
        with suppress(OSError):
            used = folder.stat()
    try:
        yield
    finally:
        if used is not None:
            with suppress(OSError):
                os.utime(folder, ns=(used.st_atime_ns, used.st_mtime_ns))


def not_cached():
    return JobError(
        "That song is no longer in the cache: separate it again.", code="not_cached"
    )


@contextmanager
def pinned(key):
    """Pin a song while its files are read or written: eviction leaves it."""
    with _lock:
        _in_use[key] += 1
    try:
        yield
    finally:
        with _lock:
            _in_use[key] -= 1
            if not _in_use[key]:
                del _in_use[key]


def lookup(key):
    """The song's metadata ({"title", "duration"}) if its original stems are
    cached, else None."""
    if not has(key, ORIGINAL):
        return None
    return _read_json(_song_dir(key) / _META)


# What uploads add to a title: "(Official Audio)", "[HD]", "(Remastered 2009)".
_TITLE_EXTRAS = re.compile(
    r"\s*[\(\[][^\)\]]*\b(official|oficial|audio|video|vídeo|lyrics?|letra|remaster(ed)?|"
    r"hd|hq|4k|quality|calidad|visuali[sz]er|clip|mv)\b[^\)\]]*[\)\]]",
    re.IGNORECASE,
)
_TITLE_DASH = re.compile(r"\s+[-–—]\s+")
_AUDIO_FILE = re.compile(
    r"\.(mp3|wav|flac|ogg|opus|m4a|aac)$", re.IGNORECASE
)  # an upload's name


def song_names(meta):
    """(artist, track) of a song: what the user named it (rename()), else
    YouTube's tags when it gave them, else read from the title ("Artist -
    Track (Official Audio)"); artist "" when nothing says."""
    found = _found_names(meta)
    names = meta.get("names")
    if not isinstance(names, dict):
        return found
    return tuple(
        str(names.get(part) or "").strip() or auto
        for part, auto in zip(("artist", "track"), found, strict=True)
    )


def _found_names(meta):
    """(artist, track) from YouTube's tags or the title, ignoring rename(),
    as plain as names.py makes them ("The Evenfall" as "Evenfall",
    "Freak Show (Remastered 2009)" as "Freak Show")."""
    artist, track = _raw_names(meta)
    return names.clean_artist(artist), names.clean_track(track)


def _raw_names(meta):
    """(artist, track) from YouTube's tags or the title, before names.py."""
    title = str(meta.get("title") or "")
    artist = str(meta.get("artist") or "").strip()
    track = str(meta.get("track") or "").strip()
    if artist and track:
        return artist, track
    clean = _AUDIO_FILE.sub("", title)
    clean = names.strip_track_number(_TITLE_EXTRAS.sub("", clean)).strip()
    clean = clean or title.strip()
    parts = _TITLE_DASH.split(clean, maxsplit=1)
    if len(parts) == 2 and parts[0] and parts[1]:
        said, rest = parts
        if (
            not artist
            or names.clean_artist(said).casefold()
            == names.clean_artist(artist).casefold()
        ):
            return artist or said.strip(), track or rest.strip()
    return artist, track or clean


def artist_renames():
    """{name before names.py: name now} of the library's artists whose name
    names.py changed (and the user didn't rename): covers.py carries their
    pictures over to the new name."""
    found = {}
    for song in library():
        meta = lookup(song["key"]) or {}
        if isinstance(meta.get("names"), dict) and meta["names"].get("artist"):
            continue
        raw = " ".join(_raw_names(meta)[0].split())
        if raw and raw != song["artist"]:
            found.setdefault(raw, song["artist"])
    return found


def _name_key(text):
    """A name as compared for "the same song": accents, case, punctuation and
    spacing left out ("Pré" and "pre!" are one)."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.findall(r"\w+", plain))


def _same_names(a, b):
    """Whether two (artist, track) name the same song: the same track, and the
    same artist unless one of them doesn't say it ("Freak Show.mp3")."""
    (artist_a, track_a), (artist_b, track_b) = (
        (_name_key(names.clean_artist(artist)), _name_key(track))
        for artist, track in (a, b)
    )
    if not track_a or track_a != track_b:
        return False
    return not artist_a or not artist_b or artist_a == artist_b


def same_songs(titles):
    """For each title (a YouTube video's or an uploaded file's name), the
    library's songs it seems to be, read as song_names() reads a title:
    [[{"key", "artist", "track", "model"}, ...], ...]. By name only: another
    video, file or model of a song separated before."""
    listed = library()
    found = []
    for title in titles:
        names = _found_names({"title": title})
        found.append(
            [
                {k: song[k] for k in ("key", "artist", "track", "model")}
                for song in listed
                if _same_names(names, (song["artist"], song["track"]))
            ]
        )
    return found


def library():
    """Every song whose original stems are cached, most recently used first:
    [{"key", "title", "duration", "model", "artist", "track", "cover"}].
    "model" is None for songs cached before it was recorded; "artist" and
    "track" are song_names() ("" for an artist the title doesn't say);
    "cover" whether the song has its cover art."""
    base = root()
    if not base.is_dir():
        return []
    songs = []
    for folder in base.iterdir():
        if not (folder.is_dir() and is_key(folder.name)):
            continue
        meta = lookup(folder.name)
        if meta is None:
            continue
        artist, track = song_names(meta)
        song = {
            "key": folder.name,
            "title": meta.get("title") or folder.name,
            "duration": meta.get("duration"),
            "model": meta.get("model"),
            "artist": artist,
            "track": track,
            "cover": (folder / _COVER).is_file(),
        }
        songs.append((folder.stat().st_mtime, song))
    return [song for _, song in sorted(songs, key=lambda s: s[0], reverse=True)]


def _format(meta):
    """The format a variant's stems are stored in, from its meta.json."""
    return meta.get("format", "flac") if isinstance(meta, dict) else "flac"


def has(key, variant):
    folder = _variant_dir(key, variant)
    meta = _read_json(folder / _META)
    return meta is not None and all(
        (folder / f"{s}.{_format(meta)}").is_file() for s in STEMS
    )


def variant_info(key, variant):
    """{"scale", "frames", "samplerate"} of a cached variant, or None."""
    return _read_json(_variant_dir(key, variant) / _META) if has(key, variant) else None


def stem_path(key, variant, stem):
    """The stem's file: <stem>.mp3, or <stem>.flac in a variant stored before."""
    if stem not in STEMS:
        raise ValueError(f"unknown stem: {stem!r}")
    folder = _variant_dir(key, variant)
    return folder / f"{stem}.{_format(_read_json(folder / _META))}"


def render_lock(key, variant):
    """A lock per variant, so two requests never render the same one at once."""
    with _lock:
        return _render_locks.setdefault((key, variant), threading.Lock())


def _touch(folder):
    """Mark as just used: eviction goes by modification time."""
    now = time.time()
    os.utime(folder, (now, now))


def _copy(src, dst, factor, **fmt):
    """Copy an audio file times factor, block by block, as fmt (soundfile args)."""
    with sf.SoundFile(str(src)) as reader:
        out = sf.SoundFile(
            str(dst), "w", samplerate=reader.samplerate, channels=reader.channels, **fmt
        )
        with out:
            for block in reader.blocks(BLOCK_FRAMES, dtype="float32"):
                out.write(block * np.float32(factor))


def loudest_second_db(path):
    """The level (dBFS, RMS over both channels) of a WAV's loudest second."""
    loudest = 0.0
    with sf.SoundFile(str(path)) as f:
        for block in f.blocks(f.samplerate, dtype="float32", always_2d=True):
            loudest = max(loudest, float(np.mean(block.astype(np.float64) ** 2)))
    return 10 * np.log10(max(loudest, 1e-20))


def _encode(src, dst, scale):
    quiet = loudest_second_db(src) - 20 * np.log10(scale) < QUIET_DB
    audio.encode(src, dst, FORMAT, gain=1 / scale, variable=quiet)


def _decode(src, dst, scale):
    if src.suffix == ".flac":  # stored before MP3
        _copy(src, dst, scale, format="WAV", subtype="FLOAT")
    else:
        audio.to_float_wav(src, dst, gain=scale)


def _each_stem(fn, *args):
    """Run fn(stem, *args) for every stem in parallel (libsndfile releases the GIL)."""
    with ThreadPoolExecutor(len(STEMS)) as pool:
        for future in [pool.submit(fn, s, *args) for s in STEMS]:
            future.result()


def store(key, variant, stems_dir, title=None, duration=None, model=None, tags=None):
    """Copy <stem>.wav (float32) from stems_dir into the cache as `variant`.
    The original's title, duration, model and tags ({"artist"?, "track"?})
    describe the song (lookup()); they also repair a song whose description
    was lost.

    Returns:
        bool: True if stored; False if the disk is too full to bother.
    """
    song = _song_dir(key)
    if has(key, variant):  # rendered meanwhile by someone else: same stems
        with _lock:
            _describe(song, title, duration, model, tags)
        return True
    wavs = [stems_dir / f"{s}.wav" for s in STEMS]
    info = sf.info(str(wavs[0]))
    seconds = info.frames / info.samplerate
    estimate = int(seconds * _MP3_BYTES_PER_SECOND) * len(STEMS)
    with pinned(key):
        _evict(max_bytes() - estimate)  # never this song: it is pinned
        # The library may sit on another disk than the job files.
        if limits.free_disk_bytes(root()) < estimate + limits.DISK_MARGIN:
            return False
        scale = max(1.0, peak(wavs) / HEADROOM)
        tmp = scratch_dir()
        try:
            _each_stem(
                lambda s: _encode(stems_dir / f"{s}.wav", tmp / f"{s}.{FORMAT}", scale)
            )
            meta = {
                "scale": scale,
                "frames": info.frames,
                "samplerate": info.samplerate,
                "format": FORMAT,
            }
            _write_json(tmp / _META, meta)
            with _lock:
                if not has(key, variant):  # else stored meanwhile: same stems
                    dest = _variant_dir(key, variant)
                    shutil.rmtree(dest, ignore_errors=True)
                    song.mkdir(parents=True, exist_ok=True)
                    os.replace(tmp, dest)
                _describe(song, title, duration, model, tags)
                _touch(song)
                _trim_variants(song)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return True


def adopt(key, folder):
    """Move `folder`, a whole song prepared under scratch_dir() (meta.json,
    original/ with its meta.json and stems, maybe a cover or a tab), into the
    cache as `key`, unless that song is cached already; then `folder` is left
    to the caller. Older songs make room for it as for any song stored."""
    with pinned(key):
        _evict(max_bytes() - _size(folder))  # never this song: it is pinned
        with _lock:
            if has(key, ORIGINAL):
                return
            song = _song_dir(key)
            shutil.rmtree(song, ignore_errors=True)
            os.replace(folder, song)
            _touch(song)


def _describe(song, title, duration, model, tags=None):
    """Write the song's meta.json if it is missing or unreadable (else the song
    would stay out of lookup() and the library for good)."""
    if title is not None and _read_json(song / _META) is None:
        song_meta = {"title": title, "duration": duration, "model": model}
        song_meta.update(
            {t: v for t, v in (tags or {}).items() if t in ("artist", "track")}
        )
        _write_json(song / _META, song_meta)


def restore(key, variant, dest_dir):
    """Write the cached variant as float32 <stem>.wav files into dest_dir,
    exactly as they were stored (times their scale).

    Raises:
        JobError: "not_cached" if the variant was evicted meanwhile.
    """
    folder = _variant_dir(key, variant)
    dest_dir.mkdir(parents=True, exist_ok=True)
    with pinned(key):
        info = variant_info(key, variant)
        if info is None:
            raise not_cached()
        scale, fmt = info["scale"], _format(info)
        _each_stem(
            lambda s: _decode(folder / f"{s}.{fmt}", dest_dir / f"{s}.wav", scale)
        )
    touch(key, variant)
    return dest_dir


def cover_path(key):
    """The song's cover art file, or None."""
    path = _song_dir(key) / _COVER
    return path if path.is_file() else None


def write_cover(key, data):
    """Keep `data` (the image bytes the user imported) as the song's cover,
    replacing any, unless the song left the cache meanwhile."""
    song = _song_dir(key)
    tmp = root() / TMP / f"{uuid.uuid4().hex}.cover"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp.write_bytes(data)  # outside the lock: only the move needs it
        with _lock:
            if not song.is_dir():
                return
            with _keeping_use(song):
                os.replace(tmp, song / _COVER)
    finally:
        tmp.unlink(missing_ok=True)


def rename(key, artist, track):
    """Name the song `artist` and `track` from now on (song_names()); a part
    left "" goes back to the name found for it. Kept apart from YouTube's
    tags and the title, which stay as they were. Lyrics not found under the
    old name may be looked for again under the new one.

    Returns:
        (artist, track) as song_names() now gives them, or None if the song
        is no longer cached.
    """
    names = {
        part: value.strip()
        for part, value in (("artist", artist), ("track", track))
        if value.strip()
    }
    with _lock:
        meta = lookup(key)
        if meta is None:
            return None
        before = song_names(meta)
        if names:
            meta["names"] = names
        else:
            meta.pop("names", None)
        _write_json(_song_dir(key) / _META, meta)
        after = song_names(meta)
    if after != before:
        forget_lyrics_miss(key)
    return after


def read_lyrics(key):
    """The song's lyrics as lyrics.py stored them ({"source", "tried",
    "lines", ...}; "source" null: looked for, none found), or None if they
    were never looked for."""
    data = _read_json(_song_dir(key) / _LYRICS)
    return data if isinstance(data, dict) else None


def write_lyrics(key, data):
    """Keep `data` as the song's lyrics, replacing any. False if the song
    left the cache meanwhile."""
    with _lock:
        song = _song_dir(key)
        if not song.is_dir():
            return False
        _write_json(song / _LYRICS, data)
        return True


def update_lyrics(key, changes, tried=None):
    """Merge `changes` into the song's stored lyrics: the new dict, or None if
    it has none (a miss counts as none) or, with `tried`, if they are no
    longer the lyrics stored then."""
    with _lock:
        data = read_lyrics(key)
        if data is None or not data.get("source"):
            return None
        if tried is not None and data.get("tried") != tried:
            return None
        data.update(changes)
        _write_json(_song_dir(key) / _LYRICS, data)
        return data


def forget_lyrics_miss(key):
    """A song whose lyrics weren't found may be looked for again."""
    with _lock:
        data = read_lyrics(key)
        if data is not None and not data.get("source"):
            (_song_dir(key) / _LYRICS).unlink(missing_ok=True)


def read_analysis(key):
    """The song's stored analysis (analysis.py), or None."""
    return _read_json(_song_dir(key) / _ANALYSIS)


def write_analysis(key, data):
    """Store the song's analysis, unless the song left the cache meanwhile."""
    with _lock:
        song = _song_dir(key)
        if song.is_dir():
            _write_json(song / _ANALYSIS, data)


def read_harmony(key, version):
    """The song's stored (times, harmony rows, bass rows) (chord_timing.py), or
    None, also when they were worked out by another `version` of the analysis
    (its chroma settings: without one, a change kept the old rows forever)."""
    try:
        with np.load(_song_dir(key) / _HARMONY) as data:
            if "version" not in data or int(data["version"]) != version:
                return None
            return data["times"], data["harmony"], data["bass"]
    except (OSError, ValueError, KeyError):
        return None


def write_harmony(key, times, harmony, bass, version):
    """Store the song's harmony rows, worked out by the analysis' `version`,
    unless the song left the cache meanwhile."""
    with _lock:
        song = _song_dir(key)
        if song.is_dir():
            with _keeping_use(song):
                _save_harmony(song, times, harmony, bass, version)


def _save_harmony(song, times, harmony, bass, version):
    tmp = song / (_HARMONY + ".tmp.npz")
    np.savez(
        tmp,
        version=version,
        times=times,
        harmony=harmony.astype(np.float32),
        bass=bass.astype(np.float32),
    )
    os.replace(tmp, song / _HARMONY)


def read_guitar_pan(key):
    """The song's stored guitar pan verdict (guitar_pan.py), or None."""
    return _read_json(_song_dir(key) / _GUITAR_PAN)


def write_guitar_pan(key, data):
    """Store the song's guitar pan verdict, unless the song left the cache."""
    with _lock:
        song = _song_dir(key)
        if song.is_dir():
            _write_json(song / _GUITAR_PAN, data)


def read_tab_words(key):
    """The song's tab lyrics as last timed (lyrics.words_for_tab), or None."""
    return _read_json(_song_dir(key) / _TAB_WORDS)


def write_tab_words(key, data):
    """Keep the song's timed tab lyrics, unless the song left the cache."""
    with _lock:
        song = _song_dir(key)
        if song.is_dir():
            _write_json(song / _TAB_WORDS, data)


# The guitar cut by pan (guitar_pan.store_split), next to meta.json: song files,
# not a variant (variants are folders). guitar_split.json holds the level the
# files are played at: real level = file x "scale". A variant's own cut (its
# key or tempo, for a page that plays variants rendered here) sits in the
# variant's folder: it goes with the variant, and its size counts with it.
GUITAR_PARTS = ("guitar_l", "guitar_c", "guitar_r")
_GUITAR_SPLIT = "guitar_split.json"


def _split_dir(key, variant):
    return _song_dir(key) if variant == ORIGINAL else _variant_dir(key, variant)


def guitar_part_path(key, part, variant=ORIGINAL):
    if part not in GUITAR_PARTS:
        raise ValueError(f"unknown guitar part: {part!r}")
    return _split_dir(key, variant) / f"{part}.mp3"


def read_guitar_split(key, variant=ORIGINAL):
    """{"scale": x} when the song's guitar (of `variant`) is kept cut by pan,
    else None. A variant's cut counts only while the song's own one is kept."""
    if variant != ORIGINAL and read_guitar_split(key) is None:
        return None
    meta = _read_json(_split_dir(key, variant) / _GUITAR_SPLIT)
    if meta is None or not all(
        guitar_part_path(key, p, variant).is_file() for p in GUITAR_PARTS
    ):
        return None
    return meta


def write_guitar_split(key, files, scale, variant=ORIGINAL):
    """Move the parts' files ({part: path}) in with the song (or its variant):
    False if it left the cache meanwhile."""
    with _lock:
        folder = _split_dir(key, variant)
        if not folder.is_dir():
            return False
        for part, path in files.items():
            shutil.move(str(path), guitar_part_path(key, part, variant))
        _write_json(folder / _GUITAR_SPLIT, {"scale": float(scale)})
    return True


def drop_guitar_split(key):
    """Forget the song's guitar cut by pan, its variants' too (the guitar stem
    plays again)."""
    with _lock:
        song = _song_dir(key)
        folders = [song] + (
            [p for p in song.iterdir() if p.is_dir()] if song.is_dir() else []
        )
        for folder in folders:
            (folder / _GUITAR_SPLIT).unlink(missing_ok=True)
            for part in GUITAR_PARTS:
                (folder / f"{part}.mp3").unlink(missing_ok=True)


def read_tab(key):
    """The song's tab settings ({"source", "ext", "track", "second_track",
    "nudge_beats", "anchors"}), or None if it has no tab. Settings saved before a field
    existed get its default."""
    song = _song_dir(key)
    settings = _read_json(song / _TAB)
    if not isinstance(settings, dict) or settings.get("ext") not in TAB_EXTENSIONS:
        return None
    if not (song / f"tab.{settings['ext']}").is_file():
        return None
    return {**_new_tab_settings(settings["ext"]), **settings}


def _new_tab_settings(ext):
    return {
        "source": "import",
        "ext": ext,
        "track": None,
        "second_track": None,
        "nudge_beats": 0,
        "anchors": [],
    }


def tab_path(key):
    """The song's tab file, or None if it has no tab."""
    settings = read_tab(key)
    return None if settings is None else _song_dir(key) / f"tab.{settings['ext']}"


def _drop_tab(song):
    """Delete a song's tab: settings first, so a file left over by a crash is
    never read as the tab."""
    (song / _TAB).unlink(missing_ok=True)
    for ext in TAB_EXTENSIONS:
        (song / f"tab.{ext}").unlink(missing_ok=True)


def write_tab(key, data, ext, source="import"):
    """Store `data` (a Guitar Pro file's bytes) as the song's tab, replacing
    any previous one, with fresh settings; `source` says where it came from
    ("import": uploaded, "folder": the tab folder).

    Returns:
        dict | None: the settings, or None if the song left the cache.
    """
    if ext not in TAB_EXTENSIONS:
        raise ValueError(f"not a tab extension: {ext!r}")
    song = _song_dir(key)
    tmp = root() / TMP / f"{uuid.uuid4().hex}.tab"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp.write_bytes(data)  # outside the lock: only the moves need it
        with _lock:
            if not song.is_dir():
                return None
            _drop_tab(song)
            os.replace(tmp, song / f"tab.{ext}")
            settings = {**_new_tab_settings(ext), "source": source}
            _write_json(song / _TAB, settings)
            return settings
    finally:
        tmp.unlink(missing_ok=True)


def update_tab(key, changes):
    """Merge `changes` into the song's tab settings.

    Returns:
        dict | None: the new settings, or None if the song has no tab.
    """
    with _lock:
        settings = read_tab(key)
        if settings is None:
            return None
        settings.update(changes)
        _write_json(_song_dir(key) / _TAB, settings)
        return settings


def remove_tab(key):
    """Delete the song's tab. Returns False if it had none."""
    with _lock:
        found = read_tab(key) is not None
        song = _song_dir(key)
        if song.is_dir():
            _drop_tab(song)
        return found


def touch(key, variant):
    """Mark a variant as just used (e.g. its stems were served for a preview)."""
    with _lock:
        folder = _variant_dir(key, variant)
        if folder.is_dir():
            _touch(folder)
            _touch(folder.parent)


def _size(folder):
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def _trim_variants(song):
    """Keep the original and the MAX_VARIANTS most recently used variants."""
    variants = sorted(
        (d for d in song.iterdir() if d.is_dir() and d.name != ORIGINAL),
        key=lambda d: d.stat().st_mtime,
        reverse=True,
    )
    for old in variants[MAX_VARIANTS:]:
        shutil.rmtree(old, ignore_errors=True)


def _scan():
    """{(key, variant): (last used, bytes)} for every variant in the cache.
    Read without the lock: sizes only steer eviction, which checks again."""
    base = root()
    found = {}
    if not base.is_dir():
        return found
    for song in base.iterdir():
        if not (song.is_dir() and is_key(song.name)):
            continue
        with suppress(OSError):  # deleted while scanning
            for folder in song.iterdir():
                if folder.is_dir() and is_variant(folder.name):
                    found[song.name, folder.name] = (
                        folder.stat().st_mtime,
                        _size(folder),
                    )
    return found


def _song_mtime(key):
    try:
        return (root() / key).stat().st_mtime
    except OSError:
        return 0.0


def _evict(budget):
    """Delete least recently used variants, then songs, until the cache fits
    in budget. Never a song in use (being read or stored)."""
    found = _scan()
    total = sum(size for _, size in found.values())
    if total <= budget:
        return
    variants = sorted(
        (item for item in found.items() if item[0][1] != ORIGINAL),
        key=lambda item: item[1][0],
    )
    for (key, variant), (_, size) in variants:
        if total <= budget:
            return
        with _lock:
            if key in _in_use:
                continue
            shutil.rmtree(_variant_dir(key, variant), ignore_errors=True)
        total -= size
        del found[key, variant]
    song_bytes = Counter()
    for (key, _), (_, size) in found.items():
        song_bytes[key] += size
    for key in sorted(song_bytes, key=_song_mtime):
        if total <= budget:
            return
        with _lock:
            if key in _in_use:
                continue
            shutil.rmtree(_song_dir(key), ignore_errors=True)
            _forget_render_locks(key)
        total -= song_bytes[key]


def remove(key):
    """Delete a song and all its variants from the cache.

    Returns:
        bool: False if it is in use (being restored or stored) and was kept.
    """
    with _lock:
        if key in _in_use:
            return False
        shutil.rmtree(_song_dir(key), ignore_errors=True)
        _forget_render_locks(key)
        return True


def _forget_render_locks(key):
    """Under _lock: the song is gone, and so are its render locks (one per
    variant, analysis, lyrics...; only the original's went, which no caller
    takes, so the dict grew with every song ever rendered)."""
    for held in [k for k in _render_locks if k[0] == key]:
        del _render_locks[held]


def evict():
    _evict(max_bytes())


def convert_old():
    """Re-encode every variant still stored as FLAC as MP3, one at a time;
    run in the background at startup. A song in use waits for the next start.

    Returns:
        int: variants converted.
    """
    base = root()
    if not base.is_dir():
        return 0
    converted = 0
    for song in sorted(base.iterdir()):
        if not (song.is_dir() and is_key(song.name)):
            continue
        with suppress(OSError):  # deleted meanwhile
            for folder in [d for d in song.iterdir() if is_variant(d.name)]:
                converted += _convert(song.name, folder)
    return converted


def _convert(key, folder):
    meta = _read_json(folder / _META)
    if not isinstance(meta, dict):
        return 0
    if _format(meta) == FORMAT:  # converted: FLACs a preview held open then
        for s in STEMS:
            with suppress(OSError):
                (folder / f"{s}.flac").unlink(missing_ok=True)
        return 0
    with _lock:
        if key in _in_use:
            return 0
        _in_use[key] += 1  # pinned(), checked and taken at once
    tmp = scratch_dir()
    try:
        if not has(key, folder.name):
            return 0
        # The FLACs hold the stems divided by scale already: same scale.
        _each_stem(
            lambda s: audio.encode(folder / f"{s}.flac", tmp / f"{s}.mp3", FORMAT)
        )
        with _lock:
            if not folder.is_dir():
                return 0
            used = folder.stat()  # replacing files moves the folder's time
            for s in STEMS:
                os.replace(tmp / f"{s}.mp3", folder / f"{s}.mp3")
            _write_json(folder / _META, {**meta, "format": FORMAT})
            for s in STEMS:
                with suppress(OSError):  # open in a preview: the next start
                    (folder / f"{s}.flac").unlink()
            os.utime(folder, (used.st_atime, used.st_mtime))
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        with _lock:
            _in_use[key] -= 1
            if not _in_use[key]:
                del _in_use[key]


def clear_tmp():
    """Drop half-written variants left by a previous run of the server."""
    shutil.rmtree(root() / TMP, ignore_errors=True)
    # Before TMP had its own name it was "_tmp": only the default folder's is
    # surely ours, a picked folder may hold the user's own "_tmp".
    shutil.rmtree(default_root() / TMP, ignore_errors=True)


def scratch_dir():
    """A fresh folder for float32 stems being worked on; the caller deletes it."""
    path = root() / TMP / uuid.uuid4().hex
    path.mkdir(parents=True)
    return path
