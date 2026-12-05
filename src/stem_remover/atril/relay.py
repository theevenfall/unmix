"""The Atril's Socket.IO namespace: tablets drive the computer's page.

The computer's page (role "host", loopback only) is the engine: it plays the
audio and runs every command through the same functions as its own buttons, so
what the tablet changes is saved in the song as if done there. The server keeps
no state of its own but the last ones the page sent, for a tablet that arrives:

- tablet -> server -> host: "command" {name, args}. Only the names in COMMANDS,
  each with its arguments checked here (and again by the page: it clamps).
- host -> server -> tablets: "state" (small, often), "library" and "song" (the
  song loaded, ready to draw: app/atril.js atrilSongPack), each on change.
  Only the active host's are taken: the page connected last, while it stays.
- "clock": answers the server's time, so each side can tell its offset to it and
  positions can cross the Wi-Fi as server times (docs/atril.md "The clock").

On the local network only tablets connect (paired: the guard checks before this
code runs); a loopback connection says its role in its auth.
"""

import json
import logging
import threading
import time
from typing import Annotated, Literal

from flask import request
from flask_socketio import Namespace, emit, join_room
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .. import pitch, stems
from ..schemas import CacheKey
from .guard import DEVICE, LAN

log = logging.getLogger(__name__)

NAMESPACE = "/atril"
HOSTS = "hosts"
TABLETS = "tablets"

# The page's own caps (songs.js), checked against it in tests/test_contract.py.
PLAYLIST_MAX = 200
LIST_NAME_MAX = 60
PRACTICE_STEMS = ("guitar", "bass", "drums", "vocals", "piano")
# The click's note values (metronome.js NOTE_BEATS, NOTE_MODS): a quarter, an eighth
# triplet, a dotted half...
CLICK_NOTES = ("sixteenth", "eighth", "quarter", "half", "whole")
CLICK_MODS = ("", "dotted", "triplet")
GUITAR_PARTS = ("guitar_l", "guitar_c", "guitar_r")
SEEK_MAX_SECONDS = 6 * 3600
SKIP_MAX_SECONDS = 600

# What the host may send on: past these the message is dropped (JSON bytes).
STATE_MAX_BYTES = 64 * 1024
LIBRARY_MAX_BYTES = 2 * 1024 * 1024
SONG_MAX_BYTES = 1024 * 1024  # the song's pack: waveform, parts, bars, chords, lyrics

Stem = Literal[(*stems.STEMS, *GUITAR_PARTS)]
Practice = Literal[PRACTICE_STEMS]
Index = Annotated[int, Field(ge=0, lt=PLAYLIST_MAX)]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)


class _None(_Args):
    pass


class _Seek(_Args):
    seconds: Annotated[float, Field(ge=0, le=SEEK_MAX_SECONDS)]


class _Skip(_Args):
    seconds: Annotated[float, Field(ge=-SKIP_MAX_SECONDS, le=SKIP_MAX_SECONDS)]


class _Key(_Args):
    key: CacheKey


class _Index(_Args):
    index: Index


class _Add(_Args):
    keys: Annotated[list[CacheKey], Field(min_length=1, max_length=PLAYLIST_MAX)]
    index: Index | None = None


class _Move(_Args):
    source: Index
    target: Index


class _Name(_Args):
    name: Annotated[str, Field(min_length=1, max_length=LIST_NAME_MAX)]


class _Gain(_Args):
    stem: Stem
    db: Annotated[float, Field(ge=stems.MIN_GAIN_DB, le=stems.MAX_GAIN_DB)]


class _Mute(_Args):
    stem: Stem
    on: bool


class _Solo(_Args):
    stem: Stem | None


class _Semitones(_Args):
    value: Annotated[int, Field(ge=pitch.MIN_SEMITONES, le=pitch.MAX_SEMITONES)]


class _Tempo(_Args):
    value: Annotated[int, Field(ge=pitch.TEMPO_MIN, le=pitch.TEMPO_MAX)]


class _On(_Args):
    on: bool


class _Db(_Args):
    db: Annotated[float, Field(ge=stems.MIN_GAIN_DB, le=stems.MAX_GAIN_DB)]


class _ClickNote(_Args):
    note: Literal[CLICK_NOTES]
    mod: Literal[CLICK_MODS] = ""


class _Practice(_Args):
    stems: Annotated[list[Practice], Field(max_length=len(PRACTICE_STEMS))]


# name -> its arguments. The page's handlers (app/atril.js ATRIL_COMMANDS) are the
# same names: tests/test_contract.py and the harness check both sides.
COMMANDS = {
    "toggle": _None,
    "play": _None,
    "pause": _None,
    "seek": _Seek,
    "skip": _Skip,
    "previous": _None,
    "next": _None,
    "listen": _Key,
    "playlist_play": _Index,
    "playlist_add": _Add,
    "playlist_remove": _Index,
    "playlist_move": _Move,
    "playlist_clear": _None,
    "playlist_load": _Name,
    "gain": _Gain,
    "mute": _Mute,
    "solo": _Solo,
    "semitones": _Semitones,
    "tempo": _Tempo,
    "click": _On,
    "count_in": _On,
    "click_db": _Db,
    "master": _Db,
    "click_note": _ClickNote,
    "loop": _On,
    "practice": _Practice,
}


def check_command(data):
    """{"name", "args"} -> the command to relay, or raises ValueError."""
    if not isinstance(data, dict) or set(data) - {"name", "args"}:
        raise ValueError("a command is {name, args}")
    name = data.get("name")
    model = COMMANDS.get(name) if isinstance(name, str) else None
    if model is None:
        raise ValueError("unknown command")
    args = data.get("args", {})
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    try:
        checked = model.model_validate(args)
    except ValidationError as e:
        raise ValueError(f"bad arguments for {name}") from e
    return {"name": name, "args": checked.model_dump(exclude_none=False)}


def _size(data):
    try:
        return len(json.dumps(data, separators=(",", ":"), allow_nan=False))
    except (TypeError, ValueError):
        return None


def server_ms():
    return time.time() * 1000.0


class AtrilNamespace(Namespace):
    def __init__(self, namespace=NAMESPACE):
        super().__init__(namespace)
        self._lock = threading.Lock()
        self._hosts = []  # sids, the active one last
        self._tablets = set()
        self._network = set()  # the tablets connected over the local network
        self._state = None
        self._library = None
        self._song = None

    # -- who is connected ----------------------------------------------------------

    def _role(self, auth):
        """ "host", "tablet" or None (refused) for the connecting request."""
        environ = request.environ
        if environ.get(LAN) is True:
            return "tablet" if environ.get(DEVICE) else None
        wanted = auth.get("role") if isinstance(auth, dict) else None
        return wanted if wanted in ("host", "tablet") else None

    def on_connect(self, auth=None):
        role = self._role(auth)
        if role is None:
            return False
        sid = request.sid
        with self._lock:
            if role == "host":
                self._hosts.append(sid)
            else:
                self._tablets.add(sid)
                if request.environ.get(LAN) is True:
                    self._network.add(sid)
            state, library, song = self._state, self._library, self._song
        if role == "host":
            join_room(HOSTS)
        else:
            join_room(TABLETS)  # _announce below says whether there is an engine
            if library is not None:
                emit("library", library)
            if state is not None:
                emit("state", state)
            if song is not None:
                emit("song", song)
        self._announce()  # the hosts learn of a new tablet: they start sending
        log.info("Atril: a %s connected", role)
        return True

    def on_disconnect(self, *_):
        sid = request.sid
        with self._lock:
            was_active = bool(self._hosts) and self._hosts[-1] == sid
            if sid in self._hosts:
                self._hosts.remove(sid)
            self._tablets.discard(sid)
            self._network.discard(sid)
            if was_active:
                # The next page's state comes when it hears it is active.
                self._state = None
                self._library = None
                self._song = None
        self._announce()

    def drop_network_tablets(self):
        """The Atril was turned off: the tablets connected over the network go."""
        with self._lock:
            dropped = list(self._network)
        for sid in dropped:
            self.socketio.server.disconnect(sid, namespace=self.namespace)
        if dropped:
            log.info("Atril: %d tablet(s) disconnected", len(dropped))
        return len(dropped)

    def active_host(self):
        with self._lock:
            return self._hosts[-1] if self._hosts else None

    def _announce(self):
        """Tell every host whether it is the engine and how many tablets listen
        (none: it sends nothing), and the tablets whether there is an engine."""
        with self._lock:
            hosts = list(self._hosts)
            tablets = len(self._tablets)
        for sid in hosts:
            self.emit(
                "role", {"active": sid == hosts[-1], "tablets": tablets}, room=sid
            )
        self.emit("host", {"present": bool(hosts)}, room=TABLETS)

    # -- messages --------------------------------------------------------------------

    def on_clock(self, *_):
        """The ack is the server's time in ms."""
        return {"server": server_ms()}

    def on_command(self, data):
        """A tablet's command, to the active host. The ack says whether it went."""
        if request.sid not in self._tablets:
            return {"ok": False, "code": "atril_not_tablet"}
        try:
            command = check_command(data)
        except ValueError as e:
            return {"ok": False, "code": "atril_bad_command", "error": str(e)}
        host = self.active_host()
        if host is None:
            return {"ok": False, "code": "atril_no_host"}
        self.emit("command", command, room=host)
        return {"ok": True}

    def _from_active_host(self):
        return self.active_host() == request.sid

    def on_state(self, data):
        if not self._from_active_host() or not isinstance(data, dict):
            return
        size = _size(data)
        if size is None or size > STATE_MAX_BYTES:
            log.warning("Atril: a state of %s bytes was dropped", size)
            return
        with self._lock:
            self._state = data
        self.emit("state", data, room=TABLETS)

    def on_library(self, data):
        if not self._from_active_host() or not isinstance(data, list):
            return
        size = _size(data)
        if size is None or size > LIBRARY_MAX_BYTES:
            log.warning("Atril: a library of %s bytes was dropped", size)
            return
        with self._lock:
            self._library = data
        self.emit("library", data, room=TABLETS)

    def on_song(self, data):
        if not self._from_active_host() or not isinstance(data, dict):
            return
        size = _size(data)
        if size is None or size > SONG_MAX_BYTES:
            log.warning("Atril: a song pack of %s bytes was dropped", size)
            return
        with self._lock:
            self._song = data
        self.emit("song", data, room=TABLETS)
