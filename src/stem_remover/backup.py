"""Copies of the page's browser storage kept by the server, one per session.

What the page keeps in localStorage (playlists, each song's inserts and settings, part
names, capos, looks) lives in one browser, on one origin: cleared site data loses it.
The page sends it here every minute it changed (POST /api/backup) and, opened on a
browser that has none, lists the copies kept (GET /api/backup) and offers each back.

Each copy is a "session": one browser's settings, under an id the server gives
(`work_dir()/backup/sessions/<id>.json`, the copy before beside it as `<id>.prev.json`).
A browser writes only its own session, so two browsers no longer replace each other's
copy (one copy for all once lost a real one to an empty browser within two minutes).
The values are the page's own strings, kept as they came: the page cleans everything
it reads back. The single copy of before (`backup/settings.json`) becomes the first
session, marked "legacy" until a browser takes it over.
"""

import json
import re
import secrets
import threading
import time

from . import atomic, paths

# The page's keys (i18n.js's language is the second kind).
PREFIXES = ("stem_remover.", "stem-remover-")
MAX_BYTES = 8 << 20  # localStorage holds 5-10 MB per origin


def clean(items):
    """The page's own string keys and values, or None if it isn't that."""
    if not isinstance(items, dict):
        return None
    kept = {
        k: v
        for k, v in items.items()
        if isinstance(k, str) and k.startswith(PREFIXES) and isinstance(v, str)
    }
    if len(json.dumps(kept)) > MAX_BYTES:
        return None
    return kept


MAX_SESSIONS = 10
NAME_MAX = 60
SESSION_ID = re.compile(r"[0-9a-f]{16}")
LEGACY_NAME = "Principal"
_OLD_FILE = "settings.json"  # the one copy kept before sessions
_OLD_PREVIOUS = "settings.prev.json"
_lock = threading.Lock()


class SessionError(ValueError):
    """A session that can't be written; `code` says why (no_backup, backups_full)."""

    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def _folder():
    return paths.work_dir() / "backup"


def _sessions():
    return _folder() / "sessions"


def _path(sid, previous=False):
    return _sessions() / (f"{sid}.prev.json" if previous else f"{sid}.json")


def clean_name(name):
    """A session's name as kept: one line, trimmed, at most NAME_MAX characters."""
    if not isinstance(name, str):
        return ""
    return " ".join(name.split())[:NAME_MAX]


def summary(items):
    """What a session holds, counted from the page's own keys: {"lists": saved
    playlists, "songs": songs with their own settings, "inserts": songs with
    inserts}. A count it can't read is 0: the page's formats are its own."""

    def parsed(key):
        try:
            return json.loads(items.get(key, "null"))
        except ValueError:
            return None

    lists = parsed("stem_remover.playlists")
    session = parsed("stem_remover.session")
    inserts = parsed("stem_remover.strip_inserts_songs")
    return {
        "lists": len(lists["lists"])
        if isinstance(lists, dict) and isinstance(lists.get("lists"), list)
        else 0,
        "songs": len(session["songs"])
        if isinstance(session, dict) and isinstance(session.get("songs"), list)
        else 0,
        "inserts": len(inserts) if isinstance(inserts, dict) else 0,
    }


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    items = clean(data.get("items"))
    saved = data.get("saved")
    if items is None or not isinstance(saved, (int, float)):
        return None
    return {
        "saved": saved,
        "items": items,
        "name": clean_name(data.get("name")) or LEGACY_NAME,
        "legacy": data.get("legacy") is True,
    }


def _load(sid):
    """The session's copy, or the one before it when it can't be read."""
    return _read(_path(sid)) or _read(_path(sid, previous=True))


def _ids():
    if not _sessions().is_dir():
        return []
    return sorted(
        p.name[: -len(".json")]
        for p in _sessions().glob("*.json")
        if SESSION_ID.fullmatch(p.name[: -len(".json")])
    )


def _migrate():
    """Under _lock: the single copy of before becomes a session (once)."""
    old = _folder() / _OLD_FILE
    if not old.is_file():
        return
    kept = _read(old) or _read(_folder() / _OLD_PREVIOUS)
    if kept is not None:
        _sessions().mkdir(parents=True, exist_ok=True)
        atomic.write_json(
            _path(secrets.token_hex(8)),
            {
                "saved": kept["saved"],
                "items": kept["items"],
                "name": LEGACY_NAME,
                "legacy": True,
            },
        )
    for name in (_OLD_FILE, _OLD_PREVIOUS):
        (_folder() / name).unlink(missing_ok=True)


def sessions():
    """Every session, newest first: [{"id", "name", "saved", "legacy", "summary"}]."""
    with _lock:
        _migrate()
        found = []
        for sid in _ids():
            kept = _load(sid)
            if kept is not None:
                found.append(
                    {
                        "id": sid,
                        "name": kept["name"],
                        "saved": kept["saved"],
                        "legacy": kept["legacy"],
                        "summary": summary(kept["items"]),
                    }
                )
    return sorted(found, key=lambda s: s["saved"], reverse=True)


def load(sid):
    """{"id", "name", "saved", "items"} of a session, or None."""
    if not (isinstance(sid, str) and SESSION_ID.fullmatch(sid)):
        return None
    with _lock:
        _migrate()
        kept = _load(sid)
    if kept is None:
        return None
    return {
        "id": sid,
        "name": kept["name"],
        "saved": kept["saved"],
        "items": kept["items"],
    }


def save(items, sid=None, name=""):
    """Keep `items` (clean()'ed) as session `sid`, or as a new session when
    `sid` is None (named `name`). The copy it replaces stays as <id>.prev.json.

    Returns:
        (id, saved): the session's id and when it was saved (Unix seconds).
    Raises:
        SessionError: "no_backup" for an id that isn't kept (deleted from
            another browser), "backups_full" past MAX_SESSIONS.
    """
    saved = time.time()
    with _lock:
        _migrate()
        if sid is None:
            if len(_ids()) >= MAX_SESSIONS:
                raise SessionError("Too many sessions kept.", "backups_full")
            sid, kept_name = secrets.token_hex(8), clean_name(name) or LEGACY_NAME
        else:
            before = _load(sid) if SESSION_ID.fullmatch(sid) else None
            if before is None:
                raise SessionError("No such session.", "no_backup")
            kept_name = before["name"]  # a write takes a legacy session over
            if _path(sid).exists():
                atomic.replace(_path(sid), _path(sid, previous=True))
        _sessions().mkdir(parents=True, exist_ok=True)
        atomic.write_json(
            _path(sid), {"saved": saved, "items": items, "name": kept_name}
        )
    return sid, saved


def rename(sid, name):
    """Name session `sid` `name`. Raises SessionError ("no_backup")."""
    name = clean_name(name)
    with _lock:
        kept = _load(sid) if SESSION_ID.fullmatch(sid) else None
        if kept is None or not name:
            raise SessionError("No such session.", "no_backup")
        atomic.write_json(
            _path(sid),
            {
                "saved": kept["saved"],
                "items": kept["items"],
                "name": name,
                "legacy": kept["legacy"],
            },
        )


def delete(sid):
    """Remove session `sid` and the copy before it. False if it wasn't kept."""
    if not (isinstance(sid, str) and SESSION_ID.fullmatch(sid)):
        return False
    with _lock:
        found = _path(sid).exists() or _path(sid, previous=True).exists()
        _path(sid).unlink(missing_ok=True)
        _path(sid, previous=True).unlink(missing_ok=True)
    return found
