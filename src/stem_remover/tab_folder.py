"""A folder of Guitar Pro files the user keeps, searched for each song's tab.

The user downloads tabs wherever they like and points the app at the
folder. It is indexed incrementally: each file's title and artist, with its
size and mtime, kept in work_dir()/tab_index.sqlite, so only new or changed
files are read again. A table of words (each file's title, or its file name
when the title has none) finds the candidates of a search, so a search looks
at a few hundred files, not all of them. The folder's path stays in
work_dir()/tab_folder.json.

Scoring (score()): words, lowercased, without accents and without the noise
YouTube titles carry ("Official Video", "(Remastered 2011)"). A tab scores by
how much of its title the song's name has and how much of the song's name
(less the artist) its title covers, and how much of its artist the song's
name has: 1 is the same song, by the same artist.

Title and artist come from the file's name when it says them (_named: a
download site's "artist_title-official-123" in an artist's folder, or
"Artist - Title"), else from the file (gp_tags). Reading a .gpx's tags
means unpacking it, about 0.2 s each; a name costs nothing.
"""

import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path

from . import atomic, paths
from .gp_tags import read_tags

log = logging.getLogger(__name__)

EXTENSIONS = (".gp3", ".gp4", ".gp5", ".gpx", ".gp")
MAX_FILES = 100_000  # a folder of tabs, not a whole disk
RESCAN_SECONDS = 30  # a search this soon after the last scan reuses it
# The user's drop folder inside the tab folder: tabs just downloaded, indexed
# like the rest; "Chequear GP bajados" (the preferences) scans at once and lists them.
INBOX = "GP BAJADOS PARA PROCESAR"
AUTO_SCORE = 0.85  # at least this, and clearly ahead: loaded without asking
AUTO_LEAD = 0.1
MIN_SCORE = 0.3  # suggestions below this are noise
SUGGESTIONS = 5

_NOISE = {
    "official", "video", "videoclip", "audio", "lyrics", "lyric", "letra", "visualizer",
    "hd", "hq", "4k", "remastered", "remaster", "mv", "ft", "feat", "featuring", "with",
    "music", "musica", "oficial", "the", "a", "an", "el", "la", "los", "las", "and", "y",
}  # fmt: skip

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    rel TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime REAL NOT NULL,
    title TEXT, artist TEXT);
CREATE TABLE IF NOT EXISTS keys (word TEXT NOT NULL, rel TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS keys_word ON keys (word);
CREATE INDEX IF NOT EXISTS keys_rel ON keys (rel);
"""

# One lock for the index and its connection: the server answers from threads.
_lock = threading.RLock()
_scanned = {"folder": None, "at": 0.0}
_connection = {"path": None, "db": None}


def _index_path():
    return paths.work_dir() / "tab_index.sqlite"


def _connect():
    """The index's connection, opened on first use (again if the work dir moved)."""
    path = _index_path()
    if _connection["db"] is None or _connection["path"] != path:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, check_same_thread=False)
        db.executescript(_SCHEMA)
        _connection.update(path=path, db=db)
    return _connection["db"]


def _settings_path():
    return paths.work_dir() / "tab_folder.json"


def _read_settings():
    try:
        data = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def folder():
    """The folder set by the user, or None."""
    value = _read_settings().get("folder")
    return Path(value) if isinstance(value, str) and value else None


def set_folder(path):
    """Remember `path` (an existing directory, or None to forget it) and
    index it. Returns status()."""
    with _lock:
        settings = _read_settings()
        settings["folder"] = str(Path(path).resolve()) if path is not None else None
        settings.pop("files", None)  # the index is a database now (see _import)
        _write_settings(settings)
        db = _connect()
        with db:  # another folder: another index
            db.execute("DELETE FROM files")
            db.execute("DELETE FROM keys")
        _scanned.update(folder=None, at=0.0)
    return status()


def entries():
    """{relative path: {"title", "artist", "size", "mtime"}} of the folder's
    tabs, as the index holds them now ({} without a folder)."""
    if refresh() is None:
        return {}
    with _lock:
        rows = (
            _connect()
            .execute("SELECT rel, title, artist, size, mtime FROM files")
            .fetchall()
        )
    return {
        rel: {"title": t, "artist": a, "size": s, "mtime": m}
        for rel, t, a, s, m in rows
    }


def _write_settings(settings):
    target = _settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_json(target, settings, ensure_ascii=False)


def status():
    """{"folder": path or None, "files": count, "found": whether it exists}."""
    where = folder()
    if where is None:
        return {"folder": None, "files": 0, "found": False}
    found = where.is_dir()
    if not found:
        return {"folder": str(where), "files": 0, "found": False}
    refresh()
    with _lock:
        count = _connect().execute("SELECT COUNT(*) FROM files").fetchone()[0]
    return {"folder": str(where), "files": count, "found": True}


def check():
    """Scan the folder now, whatever the last scan's age: {"folder", "files",
    "inbox": whether INBOX is in it, "inbox_files": [{"id", "name", "title",
    "artist"}] (its tabs as indexed)}; None without a folder that exists."""
    where = folder()
    if where is None or not where.is_dir():
        return None
    with _lock:
        _scanned["at"] = 0.0
    refresh()
    prefix = INBOX.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
    with _lock:
        db = _connect()
        count = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        rows = db.execute(
            "SELECT rel, title, artist FROM files WHERE rel LIKE ? ESCAPE '\\' ORDER BY rel",
            (prefix,),
        ).fetchall()
    return {
        "folder": str(where),
        "files": count,
        "inbox": (where / INBOX).is_dir(),
        "inbox_files": [
            {"id": rel, "name": Path(rel).name, "title": title, "artist": artist}
            for rel, title, artist in rows
        ],
    }


def refresh():
    """Scan the folder unless it was scanned RESCAN_SECONDS ago (or the folder
    changed since). Returns the folder, or None without a folder that exists."""
    where = folder()
    if where is None or not where.is_dir():
        return None
    with _lock:
        now = time.monotonic()
        if _scanned["folder"] == str(where) and now - _scanned["at"] < RESCAN_SECONDS:
            return where
        db = _connect()
        _import_settings(db, where)
        _scan(where, db)
        _scanned.update(folder=str(where), at=now)
    return where


# "evenfall_freak-show-official-2030075" in "e/evenfall_1102", as Ultimate Guitar's
# official tabs come; and the common "Artist - Title".
_OFFICIAL = re.compile(r"^[^_]+_(?P<title>.+?)-official-\d+$", re.I)
_VERSION = re.compile(
    r"[\(\[]\s*(?:(?:ver(?:sion)?|v)\s*\.?\s*\d+)?\s*(?:by\s+[^\)\]]*)?[\)\]]", re.I
)  # "(ver 2)", "(ver 2 by skapador)", "(by someone)"
_DASHED = re.compile(r"^(?P<artist>.+?)\s+-\s+(?P<title>.+)$")


def _named(path):
    """{"title", "artist"} from a file's name (and its folder's), or None
    when the name doesn't say them."""
    official = _OFFICIAL.match(path.stem)
    if official:
        title = official["title"].replace("-", " ").strip()
        # The artist's folder: "the_smashing_pumpkins_504", its id last.
        folder = re.sub(r"_\d+$", "", path.parent.name).replace("_", " ").strip()
        artist = folder or official.string.split("_", 1)[0].replace("-", " ")
        return {"title": title, "artist": artist} if title else None
    dashed = _DASHED.match(path.stem)
    if dashed:
        title = _VERSION.sub(
            " ", dashed["title"]
        ).strip()  # versions tie: the user picks
        return {"title": title, "artist": dashed["artist"].strip()}
    return None


def _walk(where):
    """(relative path, size, mtime) of each Guitar Pro file under `where`, the
    folder entries listed once each: on Windows a listing carries the size and
    the time, so a file costs no further system call."""
    pending = [str(where)]
    while pending:
        current = pending.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    # A junction (or mount point) is a folder to is_dir(): one
                    # pointing at its parent looped until the path limit.
                    if not entry.is_junction():
                        pending.append(entry.path)
                    continue
                if not entry.name.lower().endswith(EXTENSIONS):
                    continue
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            rel = os.path.relpath(entry.path, where).replace(os.sep, "/")
            yield rel, info.st_size, info.st_mtime, entry.path


def _key_words(rel, title):
    """The words a search finds a file by: its title's, or its file name's when
    the title has none (what score() compares with)."""
    return set(words(title)) or set(_file_words(rel))


def _store(db, rel, size, mtime, title, artist):
    db.execute("DELETE FROM keys WHERE rel = ?", (rel,))
    db.execute(
        "INSERT OR REPLACE INTO files (rel, size, mtime, title, artist) VALUES (?, ?, ?, ?, ?)",
        (rel, size, mtime, title, artist),
    )
    db.executemany(
        "INSERT INTO keys (word, rel) VALUES (?, ?)",
        [(word, rel) for word in _key_words(rel, title)],
    )


def _import_settings(db, where):
    """Keep the index an earlier version kept in tab_folder.json (its files'
    tags, read once already), so they aren't read again."""
    settings = _read_settings()
    old = settings.get("files")
    if not isinstance(old, dict) or settings.get("folder") != str(where):
        return
    with db:
        for rel, entry in old.items():
            if isinstance(entry, dict) and isinstance(rel, str):
                _store(
                    db,
                    rel,
                    entry.get("size", 0),
                    entry.get("mtime", 0.0),
                    entry.get("title"),
                    entry.get("artist"),
                )
    settings.pop("files", None)
    _write_settings(settings)


def _scan(where, db):
    known = {
        rel: (size, mtime)
        for rel, size, mtime in db.execute("SELECT rel, size, mtime FROM files")
    }
    seen = set()
    changed = []
    for rel, size, mtime, path in _walk(where):
        if len(seen) >= MAX_FILES:
            log.warning("Tab folder: more than %s files, the rest left out", MAX_FILES)
            break
        seen.add(rel)
        if known.get(rel) != (size, mtime):
            changed.append((rel, path, size, mtime))
    gone = [rel for rel in known if rel not in seen]
    if not changed and not gone:
        return
    read = 0
    with db:
        for rel in gone:
            db.execute("DELETE FROM keys WHERE rel = ?", (rel,))
            db.execute("DELETE FROM files WHERE rel = ?", (rel,))
        for rel, path, size, mtime in changed:
            tags = _named(Path(path)) or read_tags(Path(path))
            _store(db, rel, size, mtime, tags.get("title"), tags.get("artist"))
            read += 1
    if read:
        log.info(
            "Tab folder: read %s new or changed files (%s in all)", read, len(seen)
        )


def file_path(rel):
    """The absolute path of an indexed file, or None if `rel` is not one
    (never a path outside the folder)."""
    where = refresh()
    if where is None:
        return None
    with _lock:
        known = (
            _connect().execute("SELECT 1 FROM files WHERE rel = ?", (rel,)).fetchone()
        )
    if known is None:
        return None
    path = (where / rel).resolve()
    try:
        path.relative_to(where.resolve())
    except ValueError:
        return None
    return path if path.is_file() else None


# --- Matching -------------------------------------------------------------------


def words(text):
    """Lowercase words of `text`, without accents, brackets' noise and filler."""
    if not text:
        return []
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in _NOISE]


def _file_words(rel):
    """A file's name as words, without "(ver 2)"-style version marks."""
    stem = Path(rel).stem
    stem = _VERSION.sub(" ", stem)
    return [w for w in words(stem) if not re.fullmatch(r"(ver|v)\d*|\d", w)]


def _share(part, whole):
    """How much of `part` (words) is in `whole` (a set)."""
    part = set(part)
    return len(part & whole) / len(part) if part else 0.0


def score(song, entry, rel):
    """How surely the tab `entry` (its "title" and "artist", at `rel`) is `song`
    ({"title", "artist"?, "track"?}): 0 to 1."""
    heard = (
        set(words(song.get("title")))
        | set(words(song.get("artist")))
        | set(words(song.get("track")))
    )
    if not heard:
        return 0.0
    title = words(entry.get("title"))
    artist = words(entry.get("artist"))
    if not title:  # no tags: the file name is all there is
        named = _file_words(rel)
        return round(min(_share(named, heard), _share(heard, set(named)) + 0.5), 3)
    core = heard - set(artist)  # the song's name, less who plays it
    if song.get("track"):
        core = set(words(song["track"]))
    title_score = (_share(title, heard) + _share(core, set(title))) / 2
    artist_score = _share(artist, heard) if artist else 0.5
    return round(0.75 * title_score + 0.25 * artist_score, 3)


def match(song):
    """The folder's tabs most likely to be `song`: {"matches": [{"id",
    "name", "title", "artist", "score"}] best first (at most SUGGESTIONS, each
    at least MIN_SCORE), "auto": the first is surely it}.

    Only the files that share a word with the song are scored: a file with
    no word in common scores below MIN_SCORE anyway (score() needs the title
    or the file name to share one)."""
    empty = {"matches": [], "auto": False}
    if refresh() is None:
        return empty
    heard = (
        set(words(song.get("title")))
        | set(words(song.get("artist")))
        | set(words(song.get("track")))
    )
    if not heard:
        return empty
    marks = ",".join("?" * len(heard))
    with _lock:
        rows = (
            _connect()
            .execute(
                f"SELECT DISTINCT f.rel, f.title, f.artist FROM keys k JOIN files f ON f.rel = k.rel "
                f"WHERE k.word IN ({marks})",
                sorted(heard),
            )
            .fetchall()
        )
    found = []
    for rel, title, artist in rows:
        value = score(song, {"title": title, "artist": artist}, rel)
        if value >= MIN_SCORE:
            found.append((value, rel, title, artist))
    found.sort(key=lambda f: (-f[0], f[1]))
    best = [
        {
            "id": rel,
            "name": Path(rel).name,
            "title": title,
            "artist": artist,
            "score": value,
        }
        for value, rel, title, artist in found[:SUGGESTIONS]
    ]
    auto = (
        bool(best)
        and best[0]["score"] >= AUTO_SCORE
        and (len(best) == 1 or best[0]["score"] - best[1]["score"] >= AUTO_LEAD)
    )
    return {"matches": best, "auto": auto}
