"""The jobs the server runs: their registry, progress events, and the
bookkeeping of each song's outcome.

`jobs` is shared by the routes (server.py) and the pipeline (pipeline.py),
which reach it as `jobstore.jobs` (tests swap it). Progress goes out
through the Socket.IO server that server.py binds here at import (bind()).
"""

import logging
import shutil
import threading
import time
import uuid
from dataclasses import dataclass

from . import (
    paths,
)
from .errors import UNEXPECTED, JobCancelled, JobError

log = logging.getLogger(__name__)
socketio = None  # set by server.py: bind(socketio)


def bind(server_socketio):
    """Send progress events through this Socket.IO server."""
    global socketio
    socketio = server_socketio


# Global state to track processing jobs
jobs = {}


# Orders "store + emit" against "join room + replay", so a replayed (older)
# event can never reach a subscriber after a live (newer) one of the same stage.
_progress_lock = threading.Lock()


class ProgressTracker:
    """Sends a job's progress only to the clients subscribed to that job.

    Each job has its own Socket.IO room, named after its id. The latest event
    of every stage is kept on the job so a client that subscribes late (or
    reconnects) can be brought up to date. When the job ends, the log gets
    how long each stage took ("slow" reports start there).
    """

    _ENDS = ("error", "cancelled")

    def __init__(self, job_id, socketio, job=None):
        self.job_id = job_id
        self.socketio = socketio
        self.latest = job.setdefault("progress", {}) if job is not None else {}
        self._stage = None
        self._since = time.monotonic()
        self._started = self._since
        self.durations = {}  # stage -> seconds spent in it so far

    def update(self, stage, progress, code, message, params=None, **extra):
        """
        Update progress for a specific stage

        Args:
            stage: 'download', 'separate', 'join', 'complete', 'error',
                'cancelled', or 'levels' (meters, with a `levels` field)
            progress: int 0-100
            code: what happened, e.g. "separating"; the browser shows it in
                the user's language (static/js/i18n.js)
            message: the same in English, for logs and API clients
            params: the values the text needs, e.g. {"idx": 1, "total": 3}
            extra: additional fields for the event
        """
        event = {
            "job_id": self.job_id,
            "stage": stage,
            "progress": progress,
            "code": code,
            "params": params or {},
            "message": message,
            **extra,
        }
        with _progress_lock:
            self.latest[stage] = event
            self.socketio.emit("progress", event, to=self.job_id)
            if stage != "levels":  # under the lock: several threads report
                self._clock(stage)
        if stage in self._ENDS or (stage == "complete" and progress == 100):
            self._log_durations(stage)

    def _clock(self, stage):
        now = time.monotonic()
        if self._stage is not None:
            spent = self.durations.get(self._stage, 0.0) + now - self._since
            self.durations[self._stage] = spent
        self._stage, self._since = stage, now

    def _log_durations(self, outcome):
        stages = ", ".join(
            f"{stage} {seconds:.1f} s"
            for stage, seconds in self.durations.items()
            if stage not in self._ENDS and seconds >= 0.05
        )
        total = time.monotonic() - self._started
        log.info(
            "Job %s %s after %.1f s (%s)", self.job_id, outcome, total, stages or "-"
        )


@dataclass(frozen=True)
class SongSettings:
    """How one song is exported: its MixPlan (None in stems mode), its
    transposition, its tempo, the section to keep (None: all of it), the
    stems stems mode writes (None: all six), whether a click on the song's beats
    goes in (mixed in, or its own file), the beats it clicks on (None: the
    analysis'; the page's when a lined-up tab counted them otherwise) and the
    page's inserts as (strips, master) chains (None: none; inserts.py)."""

    plan: object = None
    semitones: int = 0
    tempo: int = 100
    section: tuple | None = None
    stems: tuple | None = None
    click: bool = False
    beats: tuple | None = None
    inserts: tuple | None = None
    pans: tuple | None = None  # ((stem, -1..1), ...) off centre


JOB_TTL_SECONDS = 2 * 60 * 60  # finished results are kept this long


def _export_result(song):
    """One exported song's outcome, for the page: done, or its error."""
    if song["status"] == "done":
        return {"status": "done"}
    return {
        "status": "error",
        "title": song.get("title") or song["source"],
        **song.get("error", UNEXPECTED),
    }


def _separation_result(song):
    """One song's outcome, for the page: its cache key, its error, or skipped."""
    if song["status"] == "done":
        return {
            "status": "done",
            "key": song["key"],
            "title": song["title"],
            "model": song["model"],
        }
    if song["status"] == "skipped":
        return {"status": "skipped", "title": song.get("title") or song["source"]}
    return {
        "status": "error",
        "title": song.get("title") or song["source"],
        **song["error"],
    }


def _zip_name(songs, started):
    """The ZIP's download name, so downloads don't all pile up as copies of one
    name: for one song, the name of the result inside ("Song NO VOCALS.zip",
    "Song STEMS PITCH -2.zip"); for several, the job's start time
    ("stem_remover 2026-10-30 14.05.zip"). Titles are already filename-safe."""
    results = [s["result"] for s in songs if s["status"] == "done"]
    if len(results) == 1:
        return f"{results[0]}.zip"
    return time.strftime("stem_remover %Y-%m-%d %H.%M.zip", started)


def _discard_job_files(job_id):
    shutil.rmtree(paths.job_dir(job_id), ignore_errors=True)


def _sweep_finished_jobs(now=None):
    """Forget finished jobs older than JOB_TTL_SECONDS and delete their files,
    so results nobody downloaded or cleaned up don't pile up in the cache."""
    now = time.monotonic() if now is None else now
    for job_id, job in list(jobs.items()):
        finished_at = job.get("finished_at")
        if finished_at is not None and now - finished_at > JOB_TTL_SECONDS:
            _discard_job_files(job_id)
            jobs.pop(job_id, None)


def purge_orphan_job_dirs():
    """Delete job folders that no job in memory owns, e.g. left by a previous
    run of the server (job state lives in memory, so nobody can download them).
    Only UUID-named folders are touched, in case the work dir is shared."""
    work = paths.work_dir()
    if not work.is_dir():
        return
    for entry in work.iterdir():
        if entry.is_dir() and _is_uuid(entry.name) and entry.name not in jobs:
            shutil.rmtree(entry, ignore_errors=True)


def _is_uuid(name):
    try:
        uuid.UUID(name)
    except ValueError:
        return False
    return True


def _check_cancel(cancel):
    if cancel.is_set():
        raise JobCancelled()


class _EitherSet:
    """Looks like a threading.Event that is set while any of `events` is."""

    def __init__(self, *events):
        self._events = events

    def is_set(self):
        return any(event.is_set() for event in self._events)


def _skip_song(song, idx, total, tracker):
    """Mark one song as skipped by the user: no error, the others go on."""
    song["status"] = "skipped"
    title = song.get("title") or song["source"]
    log.info("Song %s/%s (%s): skipped", idx, total, song["source"])
    tracker.update(
        "separate",
        int(idx * 100 / total),
        "skipped",
        f"Skipped {idx}/{total}: {title}",
        {"idx": idx, "total": total, "title": title},
    )


def _fail_song(song, idx, total, exc):
    """Mark one song as failed; a JobError is shown to the user as is."""
    if isinstance(exc, JobError):
        log.error("Song %s/%s (%s): %s", idx, total, song["source"], exc)
        error = exc.to_dict()
    else:
        log.error(
            "Song %s/%s (%s): unexpected", idx, total, song["source"], exc_info=exc
        )
        error = UNEXPECTED
    song["status"] = "error"
    song["error"] = error


def _failures(songs):
    """The failed songs, as the browser shows them: title and error."""
    return [
        {"title": s.get("title") or s["source"], **s["error"]}
        for s in songs
        if s["status"] == "error"
    ]


def _failure_summary(failed):
    """One English line for the log: "title: error; title: error"."""
    return "; ".join(f"{f['title']}: {f['error']}" for f in failed)
