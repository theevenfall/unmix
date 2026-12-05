"""The web server: the page, the HTTP API and Socket.IO, and startup checks.

Jobs run on one worker thread (pipeline.py) and are tracked in jobstore.py.
"""

import importlib.metadata
import json
import logging
import mimetypes
import os
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from concurrent.futures import CancelledError, ThreadPoolExecutor
from pathlib import Path

import yt_dlp
from flask import Flask, jsonify, render_template, request, send_file, url_for
from flask_socketio import SocketIO, emit, join_room
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from . import (
    analysis,
    backup,
    chord_timing,
    covers,
    demo,
    devices,
    gitinfo,
    guitar_pan,
    jobstore,
    launch,
    limits,
    logs,
    lyrics,
    models,
    optin,
    paths,
    pitch,
    schemas,
    stem_cache,
    tab_folder,
    ytdlp_update,
)
from .atril import listener as atril_listener
from .atril import routes as atril_routes
from .atril.guard import LAN as ATRIL_LAN
from .atril.relay import AtrilNamespace
from .errors import UNEXPECTED, JobError
from .jobstore import (
    SongSettings,
    _discard_job_files,
    _progress_lock,
    _sweep_finished_jobs,
    purge_orphan_job_dirs,
)
from .pipeline import process_job, separate_job
from .schemas import (
    ExportRequest,
    InfoRequest,
    LookupRequest,
    LyricsFetchRequest,
    LyricsSettingsRequest,
    PreviewRequest,
    ProcessRequest,
    SameSongsRequest,
    SearchRequest,
    SeparateRequest,
    TabFolderRequest,
    TabFromFolderRequest,
    TabLyricsRequest,
    TabSettingsRequest,
    TabWordsRequest,
)
from .security import (
    LoopbackHostGuard,
    add_security_headers,
    refuse_cross_site_requests,
)
from .sources import (
    AUDIO_EXTENSIONS,
    CachedSource,
    LocalFileSource,
    YouTubeSource,
    safe_title,
)
from .stems import STEMS
from .yt_downloader import SYSTEM_CERTIFICATES, YtDownloader, yt_dlp_version

log = logging.getLogger(__name__)

app = Flask(__name__)
# No sessions are used; a per-process random key just avoids shipping a fixed one.
app.config["SECRET_KEY"] = secrets.token_hex(32)
# Uploads above this are cut off by Flask with a 413 before being read.
app.config["MAX_CONTENT_LENGTH"] = limits.MAX_UPLOAD_BYTES
# Default CORS policy: only the page served by this server may connect.
socketio = SocketIO(app)
jobstore.bind(socketio)  # progress events go out through it
# The Atril's local-network listener serves the app behind its own guard
# (atril/guard.py), never through the loopback one: it wraps this inner app.
atril = atril_listener.Listener(app.wsgi_app)
atril_routes.listener = atril
app.register_blueprint(atril_routes.bp)
atril_relay = AtrilNamespace()
socketio.on_namespace(atril_relay)
atril.on_stop = atril_relay.drop_network_tablets
app.wsgi_app = LoopbackHostGuard(app.wsgi_app)  # after SocketIO, to cover /socket.io/
app.after_request(add_security_headers)


# Large bodies go out in pieces. On the author's Windows machine (antivirus
# watching loopback, most likely), Werkzeug's one write of a large body was
# reset after 19 s in 6 of 12 tries at 280 KB and 1 of 12 at 100 KB; in 16 KB
# pieces, none of 12. A preview's analysis is that large (chroma rows). Files
# already go out in pieces (send_file).
STREAM_ABOVE = 64 * 1024
STREAM_PIECE = 16 * 1024


@app.after_request
def stream_large_bodies(response):
    """Flask after_request hook: a body over STREAM_ABOVE bytes is sent in
    STREAM_PIECE pieces (chunked) instead of one write."""
    if response.is_streamed or response.direct_passthrough:
        return response
    body = response.get_data()
    if len(body) <= STREAM_ABOVE:
        return response
    response.response = (
        body[i : i + STREAM_PIECE] for i in range(0, len(body), STREAM_PIECE)
    )
    response.headers.pop("Content-Length", None)
    return response


app.before_request(refuse_cross_site_requests)  # CSRF

# One separation at a time: two models in parallel would double RAM and VRAM use.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job-worker")
# Exports never run a model (cached stems, Rubber Band, ffmpeg): they queue
# apart, so one can run while a separation does.
_exporter = ThreadPoolExecutor(max_workers=1, thread_name_prefix="export-worker")
# Preview renders (Rubber Band, CPU only) one at a time, beside the job worker.
_previewer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview")
_renders = {}  # (key, variant) -> its render's Future, while queued or running
_renders_lock = threading.RLock()  # RLock: cancel() runs done-callbacks inline


# --- No page left: the server ends -------------------------------------------
# Started by a launcher (no console to close it by: run_web.pyw), the server
# must not outlive the page: every page holds a Socket.IO connection, and once
# none is left for PAGE_GONE_TICKS seconds (its window closed, or a page hung
# past Socket.IO's ping timeout), it ends as the power button ends it. Counted
# in ticks of a sleeping thread, not by the clock: a computer put to sleep with
# the page open doesn't find the server gone on waking.

PAGE_GONE_TICKS = 45  # seconds without a page (a reload takes one or two)
FIRST_PAGE_TICKS = 180  # seconds for the first page to come, after starting
_pages = {"open": 0, "ever": False}
_pages_lock = threading.Lock()


@socketio.on("connect")
def _page_connected(*_):
    if request.environ.get(ATRIL_LAN):
        return False  # a tablet has only the /atril namespace (atril/relay.py)
    with _pages_lock:
        _pages["open"] += 1
        _pages["ever"] = True


@socketio.on("disconnect")
def _page_left(*_):
    if request.environ.get(ATRIL_LAN):
        return
    with _pages_lock:
        _pages["open"] = max(0, _pages["open"] - 1)


def _watch_pages(ticks=None, tick_s=1.0):
    """In a thread: end the process once no page has been connected for
    PAGE_GONE_TICKS seconds (FIRST_PAGE_TICKS before the first one). `ticks`:
    how many to watch at most (tests); None, for good."""
    idle = 0
    watched = 0
    while ticks is None or watched < ticks:
        time.sleep(tick_s)
        watched += 1
        with _pages_lock:
            open_now, ever = _pages["open"], _pages["ever"]
        idle = 0 if open_now else idle + 1
        if idle >= (PAGE_GONE_TICKS if ever else FIRST_PAGE_TICKS):
            log.info("No page left for %s s: closing unMIX", idle)
            for job in list(jobstore.jobs.values()):
                if job.get("status") in ("queued", "running"):
                    job["cancel"].set()
            _quit_soon()
            return


@socketio.on("subscribe")
def subscribe(data):
    """Join a job's room and receive its latest state, one event per stage."""
    job_id = data.get("job_id") if isinstance(data, dict) else None
    job = jobstore.jobs.get(job_id) if isinstance(job_id, str) else None
    if job is None:
        return
    with _progress_lock:
        join_room(job_id)
        for event in list(job.get("progress", {}).values()):
            emit("progress", event)  # to this client only


def _error(http_status, code, message, **params):
    """An error response the browser can translate: {"error", "code", "params"}."""
    return jsonify({"error": message, "code": code, "params": params}), http_status


def _parse(model, data=None):
    """Validate a JSON object (the request body by default):
    (instance, None) or (None, 400 response)."""
    if data is None:
        data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, _error(400, "body_not_object", "The body must be a JSON object.")
    try:
        return model.model_validate(data), None
    except ValidationError as e:
        return None, (jsonify(schemas.error_payload(e)), 400)


@app.route("/")
def index():
    """Render the main page"""
    return render_template("index.html", app_title=paths.APP_TITLE)


@app.route("/api/backup", methods=["GET"])
def list_backups():
    """The sessions the server keeps of the page's browser storage (backup.py),
    newest first: {"sessions": [{"id", "name", "saved": Unix seconds, "legacy":
    the one copy of before, not yet taken over by a browser, "summary": {"lists",
    "songs", "inserts"}}], "max": how many may be kept}."""
    return jsonify({"sessions": backup.sessions(), "max": backup.MAX_SESSIONS})


@app.route("/api/backup/<sid>", methods=["GET"])
def get_backup(sid):
    """One session: {"id", "name", "saved", "items": {key: value}}; 404 when it
    isn't kept."""
    kept = backup.load(sid)
    if kept is None:
        return _error(404, "no_backup", "No such session.")
    return jsonify(kept)


@app.route("/api/backup", methods=["POST"])
def post_backup():
    """Body: {"items": {key: value}, the page's own keys (stem_remover.*), strings,
    8 MB at most; "id": the session they are, or null for a new one; "name": a new
    session's name}. Returns {"id", "saved": Unix seconds}. 404 for an id no longer
    kept (deleted from another browser), 409 past the sessions' limit."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    items = backup.clean(body.get("items"))
    sid = body.get("id")
    if items is None or not (sid is None or isinstance(sid, str)):
        return _error(400, "bad_storage", "Not the page's storage.")
    try:
        sid, saved = backup.save(items, sid, body.get("name", ""))
    except backup.SessionError as e:
        status = 409 if e.code == "backups_full" else 404
        return _error(status, e.code, str(e), max=backup.MAX_SESSIONS)
    return jsonify({"id": sid, "saved": saved})


@app.route("/api/backup/<sid>/rename", methods=["POST"])
def rename_backup(sid):
    """Body: {"name"}. Names the session; returns {"id", "name"}."""
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    try:
        backup.rename(sid, name)
    except backup.SessionError as e:
        return _error(404, e.code, str(e))
    return jsonify({"id": sid, "name": backup.clean_name(name)})


@app.route("/api/backup/<sid>/delete", methods=["POST"])
def delete_backup(sid):
    """Remove a session and the copy before it: {"deleted": true}, or 404."""
    if not backup.delete(sid):
        return _error(404, "no_backup", "No such session.")
    return jsonify({"deleted": True})


SEARCH_RESULTS = 7  # YouTube results a search lists
_STARTED_CODE = gitinfo.code()  # the code this process loaded
_STARTED_AT = time.time()


@app.route("/api/system")
def system():
    """Which app this is ("app": paths.APP_NAME, what the launchers recognise);
    where songs are separated, for the page to show it: the selected device
    and, per model, the one it really runs on (BS-RoFormer can't use MPS);
    the program's version; the yt-dlp version, which YouTube failures are
    worth checking against; when it runs from a git checkout, the code there
    now ("code": what the page's files come from) and when the server started
    ("started_code": the Python running), each {"branch", "commit" (7
    characters), "time" (Unix seconds or null)} or null; when the server
    started ("started_at", Unix seconds); and what the user turned on by
    accepting its notice ("optin": {"youtube", "roformer", "beat_model",
    "lyrics_words"}: true or false, POST /api/optin). "models" lists the
    separation models this computer may use (models.available(): on macOS
    only Demucs), and "model_devices" where each runs."""
    device = devices.current()
    try:
        version = importlib.metadata.version("stem-remover")
    except importlib.metadata.PackageNotFoundError:
        version = None
    return jsonify(
        {
            "app": paths.APP_NAME,
            "version": version,
            "device": device.type,
            "device_name": device.name,
            "forced": device.forced,
            "models": list(models.available()),
            "model_devices": {
                model: devices.for_model(model, device.type)
                for model in models.available()
            },
            "yt_dlp": yt_dlp_version(),
            "code": gitinfo.code(),
            "started_code": _STARTED_CODE,
            "started_at": round(_STARTED_AT),
            "optin": optin.every(),
        }
    )


_OFF = {
    optin.YOUTUBE: ("youtube_off", "YouTube is turned off"),
    optin.ROFORMER: ("roformer_off", "BS-RoFormer SW is turned off"),
    optin.LYRICS_WORDS: ("lyrics_words_off", "Word timing (MMS) is turned off"),
}


def _refused_while_off(name):
    """403 (_OFF's code) while `name` is turned off (optin.py), else None:
    every route that needs it asks first, so nothing of it runs or is
    downloaded before the user accepted its notice."""
    if optin.is_on(name):
        return None
    code, what = _OFF[name]
    return _error(403, code, f"{what}; turn it on in the preferences.")


def _youtube_off():
    return _refused_while_off(optin.YOUTUBE)


@app.route("/api/optin", methods=["POST"])
def optin_switch():
    """Turn on or off what needs the user's consent, kept across restarts
    (optin.py): "youtube" (LEGAL.md 7), and the models with terms of their
    own (LEGAL.md 9): "roformer" (BS-RoFormer SW), "beat_model" (Beat This!)
    and "lyrics_words" (MMS). All off by default: the page turns one on only
    after the user accepts its notice. Off, what needs it is refused (403
    "youtube_off", "roformer_off", "lyrics_words_off"); the analyses track
    the beats themselves.

    Expects JSON: {"name": one of those, "on": true or false}. Returns
    {"optin": {name: true or false, ...}} for every one.
    """
    body, error = _parse(schemas.OptinRequest)
    if error:
        return error
    if body.name == optin.BEAT_MODEL:
        analysis.set_beat_model(body.on)  # each song is analysed again
    else:
        optin.set_on(body.name, body.on)
    log.info("%s turned %s", body.name, "on" if body.on else "off")
    return jsonify({"optin": optin.every()})


@app.route("/api/demo")
def demo_status():
    """The demo song (demo.py): {"available": whether a pack is pinned,
    "asked": the user took it or said no, so the page does not offer it by
    itself again, "installed", "busy": downloading or unpacking, "pct",
    "error": a code ("demo_download_failed", "demo_mismatch", "demo_no_space",
    "demo_failed") or null, "size": the download's bytes, "source": where it
    comes from}. Never goes to the network."""
    return jsonify(demo.status())


@app.route("/api/demo", methods=["POST"])
def demo_action():
    """Take the demo song or turn down the page's offer.

    Expects JSON: {"action": "install" (download it from the project's GitHub
    release in the background, LEGAL.md 6 and 8; GET /api/demo follows it) or
    "decline"}. Returns what GET /api/demo does.
    """
    body, error = _parse(schemas.DemoRequest)
    if error:
        return error
    if body.action == "install":
        return jsonify(demo.start())
    demo.decline()
    return jsonify(demo.status())


@app.route("/api/yt-dlp/update", methods=["POST"])
def update_yt_dlp():
    """Fetch the latest yt-dlp (and yt-dlp-ejs) from PyPI, for when YouTube
    downloads fail: it goes to a folder of its own in the work dir, never into
    the checkout, and is used from the next start (ytdlp_update.py). Takes
    no body; it may take a minute. Returns {"before": the version running,
    "version": the latest, "restart": true when that one is newer and the
    server must be restarted to use it}. 409 "ytdlp_update_busy" while one is
    under way; 500 "ytdlp_no_uv" or "ytdlp_update_failed" (with "detail");
    403 "youtube_off" while YouTube is turned off."""
    if error := _youtube_off():
        return error
    try:
        result = ytdlp_update.update(yt_dlp_version())
    except ytdlp_update.UpdateError as e:
        status = 409 if e.code == "ytdlp_update_busy" else 500
        return _error(status, e.code, str(e), **e.params)
    return jsonify(result)


@app.route("/api/search", methods=["POST"])
def search_youtube():
    """
    Search YouTube videos

    Expects JSON:
    {
        "query": "search text"
    }

    Returns JSON:
    {
        "results": [
            {
                "video_id": "...",
                "url": "https://www.youtube.com/watch?v=...",
                "title": "...",
                "channel": "...",
                "duration": "...",
                "thumbnail": "..."
            },
            ...
        ]
    }

    403 "youtube_off" while YouTube is turned off.
    """
    if error := _youtube_off():
        return error
    body, error = _parse(SearchRequest)
    if error:
        return error
    query = body.query

    try:
        # Use yt-dlp to search YouTube
        ydl_opts = {
            **SYSTEM_CERTIFICATES,
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "force_generic_extractor": False,
            "skip_download": True,
        }

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # The top SEARCH_RESULTS results
            search_results = ydl.extract_info(
                f"ytsearch{SEARCH_RESULTS}:{query}", download=False
            )

            results = []
            if search_results and "entries" in search_results:
                for entry in search_results["entries"]:
                    if entry:
                        video_id = entry.get("id", "")

                        # Format duration
                        duration_sec = entry.get("duration", 0)
                        if duration_sec:
                            duration_sec = int(duration_sec)  # Convert to int first
                            mins = duration_sec // 60
                            secs = duration_sec % 60
                            duration_str = f"{mins}:{secs:02d}"
                        else:
                            duration_str = "N/A"

                        # Build URLs from the id instead of trusting metadata URLs:
                        # the page's CSP only allows thumbnails from i.ytimg.com.
                        if not schemas.is_video_id(video_id):
                            continue
                        thumbnail = f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg"

                        results.append(
                            {
                                "video_id": video_id,
                                "url": f"https://www.youtube.com/watch?v={video_id}",
                                # Empty when unknown: the page shows its own fallback.
                                "title": entry.get("title") or "",
                                "channel": entry.get(
                                    "channel", entry.get("uploader") or ""
                                ),
                                "duration": duration_str,
                                "thumbnail": thumbnail,
                            }
                        )

            return jsonify({"results": results})

    except Exception:
        # The details (paths, library internals) go to the server log only.
        log.exception("YouTube search failed")
        return _error(
            502, "search_failed", "Could not search YouTube. Try again in a while."
        )


@app.route("/api/process", methods=["POST"])
def process():
    """
    Start a job from YouTube links and/or uploaded audio files.

    Either a JSON body, or multipart/form-data with the same JSON in an
    "options" field plus audio files in "files":
    {
        "links": ["url1", "url2", ...] (optional when files are sent),
        "mode": "mix" (one file from the stems) or "stems" (every stem),
        "exclude": ["guitar", ...] (mix: muted stems; all but one = solo),
        "gains": {"vocals": -6.0, ...} (mix: fader dB per stem, -60..+12),
        "format": "mp3", "wav" or "flac" (optional, default "mp3"),
        "semitones": -5..5 (every stem but the drums, default 0),
        "tempo": 25..200 percent, whole (every stem, default 100),
        "model": "htdemucs_6s" (default) or "bs_roformer_sw" (403
        "roformer_off" until the user turns it on)
    }
    """
    _sweep_finished_jobs()
    body, files, error = _job_request(ProcessRequest)
    if error:
        return error
    job_id = str(uuid.uuid4())
    local_sources = _save_uploads(job_id, files)
    sources = [YouTubeSource(link) for link in body.links] + local_sources
    plan = body.mix_plan()
    info = {
        "links": body.links,
        "files": [src.title for src in local_sources],
        "mode": body.mode,
        "plan": plan,
        "format": body.format,
        "semitones": body.semitones,
        "tempo": body.tempo,
        "model": body.model,
    }
    return _enqueue(
        job_id,
        info,
        process_job,
        sources,
        body.mode,
        plan,
        body.format,
        body.semitones,
        body.tempo,
        body.model,
    )


@app.route("/api/separate", methods=["POST"])
def separate():
    """
    Download and separate songs into the stem cache, exporting nothing: the
    first step before exporting each song with its own settings.

    The same body as /api/process (JSON, or multipart with "options" and
    "files"), where "links", "model" and "order" count. The final progress
    event ("separated_all") lists every song's cache key, error or skip, in
    the order separated.
    """
    _sweep_finished_jobs()
    body, files, error = _job_request(SeparateRequest)
    if error:
        return error
    if body.order is not None and (
        body.order.count("link") != len(body.links)
        or body.order.count("file") != len(files)
    ):
        return _error(
            400, "order_mismatch", "order must name each link and each file once."
        )
    job_id = str(uuid.uuid4())
    local_sources = _save_uploads(job_id, files)
    sources = _in_order(
        [YouTubeSource(link) for link in body.links], local_sources, body.order
    )
    info = {
        "kind": "separate",
        "links": body.links,
        "files": [src.title for src in local_sources],
        "model": body.model,
        # One per song: set by /api/skip to drop that song alone.
        "skips": [threading.Event() for _ in sources],
    }
    return _enqueue(job_id, info, separate_job, sources, body.model)


def _in_order(links, files, order):
    """Links and files taking turns as `order` says; by default links first."""
    if order is None:
        return links + files
    queues = {"link": iter(links), "file": iter(files)}
    return [next(queues[kind]) for kind in order]


@app.route("/api/export", methods=["POST"])
def export():
    """
    Export separated songs, each with its own settings, into one ZIP:
    {
        "songs": [{"key": "...", "exclude": [...], "gains": {...},
                   "semitones": 0, "tempo": 100,
                   "section": [start, end] (optional: seconds of the song),
                   "stems": [...] (optional, stems mode: the stems to write; all six by default),
                   "click": false (optional: a click on the song's beats, mixed in
                   or as click.<format>),
                   "inserts": {"strips": {stem: [insert, ...]}, "master": [...]}
                   (optional: the page's COMP, LIMITER and EQ inserts, run as in
                   the preview; master in mix mode only),
                   "pans": {stem: -1..1} (optional: each stem's pan, as the preview's)}, ...],
        "mode": "mix" or "stems", "format": "mp3", "wav" or "flac"
    }
    Keys come from /api/separate. A song the cache dropped since then fails
    on its own with "not_cached".
    """
    _sweep_finished_jobs()
    if error := _queue_full():
        return error
    body, error = _parse(ExportRequest)
    if error:
        return error
    job_id = str(uuid.uuid4())
    sources = [CachedSource(song.key) for song in body.songs]
    settings = [
        SongSettings(
            plan,
            song.semitones,
            song.tempo,
            song.section,
            tuple(song.stems) if song.stems is not None else None,
            song.click,
            tuple(song.beats) if song.beats is not None else None,
            song.inserts.chains() if song.inserts is not None else None,
            tuple(sorted(song.pans.items())) or None,
        )  # fmt: skip
        for song, plan in zip(body.songs, body.plans(), strict=True)
    ]
    info = {
        "kind": "export",
        "keys": [song.key for song in body.songs],
        "mode": body.mode,
        "format": body.format,
    }
    return _enqueue(
        job_id,
        info,
        process_job,
        sources,
        body.mode,
        None,
        body.format,
        0,
        100,
        models.DEFAULT,  # unused: cached songs are not separated again
        settings,
    )


def _job_request(schema):
    """Read a request that brings songs: a JSON body, or multipart with that
    JSON in an "options" field and audio files in "files".

    Returns (body, files, None), or (None, None, an error response) unless
    there is at least one song, within the limit, every file of a known type.
    """
    if error := _queue_full():
        return None, None, error  # before any upload is read or stored
    files = []
    data = None
    if request.mimetype == "multipart/form-data":
        try:
            data = json.loads(request.form.get("options", "{}"))
        except ValueError:
            return (
                None,
                None,
                _error(400, "options_not_object", "options must be a JSON object."),
            )
        files = [f for f in request.files.getlist("files") if f and f.filename]
    body, error = _parse(schema, data)
    if error:
        return None, None, error
    if body.links and (error := _youtube_off()):
        return None, None, error
    if body.model not in models.available():
        return (
            None,
            None,
            _error(
                400,
                "model_unavailable",
                f"{models.LABELS[body.model]} is not available on this computer.",
                model=models.LABELS[body.model],
            ),
        )
    if body.model == models.ROFORMER and (error := _refused_while_off(optin.ROFORMER)):
        return None, None, error
    if not body.links and not files:
        return (
            None,
            None,
            _error(400, "nothing_to_process", "Add at least one link or file."),
        )
    try:
        limits.check_song_count(len(body.links) + len(files))
    except JobError as e:
        return None, None, (jsonify(e.to_dict()), 400)
    unsupported = [f.filename for f in files if not _audio_extension(f.filename)]
    if unsupported:
        files_list, formats = ", ".join(unsupported), ", ".join(AUDIO_EXTENSIONS)
        return (
            None,
            None,
            _error(
                400,
                "unsupported_files",
                f"Unsupported format: {files_list}. Formats: {formats}.",
                files=files_list,
                formats=formats,
            ),
        )
    return body, files, None


def _active_jobs():
    """The jobs queued or running. A copy: request threads add and remove jobs
    while another iterates (a "dictionary changed size" 500)."""
    return [
        j
        for j in list(jobstore.jobs.values())
        if j.get("status") in ("queued", "running")
    ]


def _queue_full():
    """A 429 when MAX_ACTIVE_JOBS jobs are queued or running, else None: the
    page runs two jobs at most, so only scripted requests get there."""
    active = len(_active_jobs())
    if active < limits.MAX_ACTIVE_JOBS:
        return None
    return _error(
        429,
        "queue_full",
        f"{active} jobs are already queued or running; wait for one to finish.",
        max=limits.MAX_ACTIVE_JOBS,
    )


def _save_uploads(job_id, files):
    """Store uploads in the job's folder under generated names: no path
    tricks, no odd characters. The original name only becomes the title
    results are named after."""
    uploads = paths.job_dir(job_id) / "uploads"
    sources = []
    if files:
        uploads.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(files, 1):
        path = uploads / f"{i:02d}{_audio_extension(f.filename)}"
        f.save(path)
        sources.append(
            LocalFileSource(path, safe_title(f.filename, fallback=f"Audio {i}"))
        )
    return sources


def _enqueue(job_id, info, target, *args):
    """Queue a job, exports apart from the rest: {"job_id", "queued_ahead"},
    the jobs ahead of it in its own queue."""
    exporting = info.get("kind") == "export"
    ahead = sum(1 for j in _active_jobs() if (j.get("kind") == "export") == exporting)
    jobstore.jobs[job_id] = {
        "status": "queued",
        **info,
        "cancel": threading.Event(),
        "created": time.monotonic(),
    }
    queue = _exporter if exporting else _worker
    future = queue.submit(target, job_id, *args)
    jobstore.jobs[job_id]["future"] = future
    future.add_done_callback(lambda _future: _forget_if_asked(job_id))
    return jsonify({"job_id": job_id, "queued_ahead": ahead})


def _audio_extension(filename):
    """The file's lowercase extension if it is a supported audio format, else None."""
    ext = os.path.splitext(filename or "")[1].lower()
    return ext if ext in AUDIO_EXTENSIONS else None


@app.route("/api/youtube/info", methods=["POST"])
def youtube_info():
    """A YouTube video's title and duration, so the page can show a pasted
    link by its name: {"link": "..."} -> {"title", "duration"}. Asks
    YouTube (metadata only, no download). 403 "youtube_off" while YouTube is
    turned off."""
    if error := _youtube_off():
        return error
    body, error = _parse(InfoRequest)
    if error:
        return error
    try:
        info = YtDownloader().probe(body.link)
    except JobError as e:
        log.warning("No info for %s: %s", body.link, e)
        return jsonify(e.to_dict()), 502
    return jsonify({"title": info["title"], "duration": info["duration"]})


@app.route("/api/library")
def library():
    """Every separated song in the stem cache, most recently used first, so
    the page can list them after a reload:
    {"songs": [{"key", "title", "duration", "model", "artist"?, "artist_id",
    "artist_picture", "artist_logo", "artist_version"}]}: "artist_id" names the
    artist's picture (null without an artist), "artist_picture" whether one
    was found, "artist_logo" whether it is the band's logo (a wide PNG) rather
    than a photo, "artist_version" a number that changes with the picture (put
    in its address; null without one) (covers.py)."""
    launch.page_loaded()  # asked on load: the launchers' splash can go
    covers.carry_renamed_artists()  # before the artists' ids are given out
    songs = stem_cache.library()
    for song in songs:
        aid = covers.artist_id(song.get("artist"))
        song["artist_id"] = aid
        song["artist_picture"] = covers.artist_picture_path(aid) is not None
        song["artist_logo"] = covers.artist_is_logo(aid) if aid else False
        song["artist_version"] = covers.artist_picture_version(aid) if aid else None
    return jsonify({"songs": songs})


@app.route("/api/artists/<aid>/picture")
def artist_picture(aid):
    """An artist's picture (covers.py, by "artist_id" from /api/library): a
    JPEG or PNG, or 404 when there is none."""
    path = covers.artist_picture_path(aid)
    if path is None:
        return _error(404, "no_picture", "That artist has no picture.")
    return send_file(
        path, mimetype="image/png" if path.suffix == ".png" else "image/jpeg",
        conditional=True,
    )  # fmt: skip


@app.route("/api/library/folder", methods=["GET"])
def library_folder():
    """Where the separated songs are kept: {"folder", "default": the
    folder used unless another is picked, "is_default": bool}."""
    folder = stem_cache.root()
    default = stem_cache.default_root()
    return jsonify(
        {
            "folder": str(folder),
            "default": str(default),
            "is_default": folder == default,
        }
    )


@app.route("/api/library/folder", methods=["POST"])
def move_library():
    """Keep the songs in another folder from now on, moving them there.

    Expects JSON: {"folder": absolute path, or "" for the default one}.
    Returns {"folder", "moved", "kept": songs the new folder already had,
    left where they were}. 409 while a separation or export runs or a song
    is in use; 400 for a folder that can't be used.
    """
    body, error = _parse(schemas.LibraryFolderRequest)
    if error:
        return error
    if _active_jobs():
        return _error(
            409, "jobs_running", "Wait for the separation or export to finish."
        )
    try:
        result = stem_cache.set_library_dir(body.folder.strip() or None)
    except stem_cache.FolderError as e:
        return _error(409 if e.code == "song_in_use" else 400, e.code, str(e))
    log.info(
        "Library folder: %s (%d moved, %d kept)",
        result["folder"],
        result["moved"],
        result["kept"],
    )
    return jsonify(result)


@app.route("/api/library/<key>/cover")
def song_cover(key):
    """A song's cover art (covers.py): a JPEG or PNG, or 404 when it has none."""
    path = stem_cache.cover_path(key) if stem_cache.is_key(key) else None
    if path is None:
        return _error(404, "no_cover", "That song has no cover art.")
    with open(path, "rb") as f:
        png = f.read(8) == b"\x89PNG\r\n\x1a\n"
    return send_file(
        path, mimetype="image/png" if png else "image/jpeg", conditional=True
    )


@app.route("/api/library/<key>/analysis")
def song_analysis(key):
    """A song's beats, tempo, key, chords and sections (analysis.py), worked
    out now (seconds) if they never were or analysis.VERSION changed since:
    {"analysis": {"bpm", "beats" (seconds at 100% tempo), "key", "mode",
    "key_confidence", "chords", "sections", "chroma", ...} or null when the
    analysis failed}."""
    if error := _cached_song(key):
        return error
    return jsonify({"analysis": analysis.for_song(key)})


@app.route("/api/library/<key>/guitar-pan")
def song_guitar_pan(key):
    """Whether splitting the song's guitar stem by pan (left, centre, right)
    gives different guitars (guitar_pan.py), worked out now (seconds) if it
    never was: {"guitar_pan": {"verdict": "mono" | "same" | "different",
    "confidence" (0.5-1; 0 for a stem too short or silent to judge), "spans" ([start s, end s, pairs differing]), ...}
    or null when it failed}."""
    if error := _cached_song(key):
        return error
    return jsonify({"guitar_pan": guitar_pan.for_song(key)})


@app.route("/api/library/<key>/chord-times", methods=["POST"])
def song_chord_times(key):
    """Where the song's stems change harmony at each change of a tab's chord
    track (chord_timing.py; seconds the first time, its pitch classes are then
    kept with the song).

    Expects JSON: {"chords": [[start s, root 0-11, quality], ...]}, rising,
    quality one of maj, min, 5, 7, min7, maj7, sus2, sus4, dim. Returns
    {"starts": [s, ...]}: each start moved or left, the first one left.
    """
    body, error = _parse(schemas.ChordTimesRequest)
    if error:
        return error
    if error := _cached_song(key):
        return error
    starts = chord_timing.for_song(key, body.chords)
    if starts is None:
        return _error(500, "chord_times_failed", "Timing the chords failed.")
    return jsonify({"starts": starts})


@app.route("/api/library/<key>/guitar-split", methods=["POST"])
def song_guitar_split(key):
    """Cut the song's guitar stem by pan into left, centre and right and keep
    them with the song (seconds: ~15 s for 7 min), for the console to play as
    three strips in place of the guitar: {"guitar_split": true}. /api/preview
    then lists them (key and tempo unchanged)."""
    if error := _cached_song(key):
        return error
    try:
        if not guitar_pan.store_split(key):  # it left the cache meanwhile
            return _error(404, "not_cached", "That song is no longer in the cache.")
    except Exception:
        log.exception("Splitting the guitar of %s failed", key)
        return _error(500, "guitar_split_failed", "Splitting the guitar failed.")
    return jsonify({"guitar_split": True})


@app.route("/api/library/<key>/guitar-split/delete", methods=["POST"])
def song_guitar_unsplit(key):
    """Drop the song's guitar cut by pan: the guitar stem plays again.
    {"guitar_split": false}."""
    if error := _cached_song(key):
        return error
    stem_cache.drop_guitar_split(key)
    return jsonify({"guitar_split": False})


@app.route("/api/stems/<key>/guitar-split/<part>.mp3")
@app.route("/api/stems/<key>/guitar-split/<variant>/<part>.mp3")
def guitar_part_file(key, part, variant=stem_cache.ORIGINAL):
    """One part of a song's guitar cut by pan (MP3), of the song as stored or
    of one of its variants, divided by the split's scale (see /api/preview)."""
    if not (
        stem_cache.is_key(key)
        and stem_cache.is_variant(variant)
        and part in stem_cache.GUITAR_PARTS
    ):
        return _error(404, "stem_not_found", "Stem not found")
    if stem_cache.read_guitar_split(key, variant) is None:
        return _error(404, "stem_not_found", "Stem not found")
    path = stem_cache.guitar_part_path(key, part, variant)
    if variant != stem_cache.ORIGINAL:
        stem_cache.touch(key, variant)
    return send_file(path, mimetype=_STEM_TYPES["mp3"], conditional=True)


def _uploaded_image():
    """The multipart "image" file's bytes, or None (absent, or over the limit)."""
    request.max_content_length = covers.UPLOAD_MAX_BYTES + _FORM_OVERHEAD
    try:
        upload = request.files.get("image")
        data = upload.stream.read(covers.UPLOAD_MAX_BYTES + 1) if upload else None
    except RequestEntityTooLarge:
        return None
    if data is None:
        return None
    return data if len(data) <= covers.UPLOAD_MAX_BYTES else None


@app.route("/api/library/<key>/cover/upload", methods=["POST"])
def cover_upload(key):
    """Keep an image the user imported (and cropped) as the song's cover (the
    only way a song gets one: nothing is looked up online). Multipart: "image", a JPEG or PNG, 10 MB at most."""
    data = _uploaded_image()
    if not (stem_cache.is_key(key) and data and covers.upload_cover(key, data)):
        return _error(400, "bad_image", "That isn't a JPEG or PNG image of this song.")
    log.info("Cover imported for %s", key)
    return jsonify({"ok": True})


@app.route("/api/artists/<aid>/upload", methods=["POST"])
def artist_upload(aid):
    """Keep an image the user imported (and cropped) as the artist's picture (the
    only way an artist gets one). Multipart: "image" (JPEG or PNG, 10 MB at most) and "logo"
    ("1": a band's logo). Returns {"artist_version", "artist_logo"}."""
    data = _uploaded_image()
    logo = request.form.get("logo") == "1"
    if not (
        covers.ARTIST_ID.fullmatch(aid)
        and data
        and covers.upload_artist(aid, data, logo)
    ):
        return _error(
            400, "bad_image", "That isn't a JPEG or PNG image of this artist."
        )
    log.info("Artist picture imported for %s", aid)
    return jsonify(
        {
            "artist_version": covers.artist_picture_version(aid),
            "artist_logo": covers.artist_is_logo(aid),
        }
    )


@app.route("/api/library/<key>/names", methods=["POST"])
def rename_song(key):
    """Name a separated song otherwise in the library: its artist and track,
    which also look for its tab. YouTube's tags and the title stay.

    Expects JSON: {"artist": str, "track": str}, each up to 200 characters;
    "" goes back to the name found for it. Returns {"artist", "track"} as
    the library now lists them.
    """
    body, error = _parse(schemas.SongNamesRequest)
    if error:
        return error
    names = (
        stem_cache.rename(key, body.artist, body.track)
        if stem_cache.is_key(key)
        else None
    )
    if names is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    log.info("Renamed %s: %s - %s", key, *names)
    aid = covers.artist_id(names[0])
    return jsonify(
        {
            "artist": names[0],
            "track": names[1],
            "artist_id": aid,
            "artist_picture": covers.artist_picture_path(aid) is not None,
        }
    )


@app.route("/api/library/<key>/delete", methods=["POST"])
def delete_song(key):
    """Delete a separated song from the library (the stem cache), with every
    transposed or stretched copy of it."""
    if not stem_cache.is_key(key) or stem_cache.lookup(key) is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    if not stem_cache.remove(key):
        return _error(409, "song_in_use", "That song is in use; try again soon.")
    log.info("Deleted %s from the library", key)
    return jsonify({"deleted": key})


@app.route("/api/cache")
def cache_usage():
    """How full the library is, for the preferences: {"songs": separated
    songs, "bytes": what they take on disk, "max_bytes": the limit past which
    the least recently used go, "fixed": true when STEM_REMOVER_CACHE_GB sets
    it (the page can't change it then)}."""
    return jsonify(stem_cache.usage())


@app.route("/api/cache/limit", methods=["POST"])
def cache_limit():
    """Set the library's size limit, kept across restarts; songs past it go
    at once, least recently used first.

    Expects JSON: {"gb": number, 1 to 1000}. Returns what GET /api/cache does.
    """
    body, error = _parse(schemas.CacheLimitRequest)
    if error:
        return error
    if stem_cache.limit_fixed():
        return _error(
            409,
            "cache_limit_fixed",
            f"{stem_cache.MAX_GB_ENV} sets the cache limit.",
            env=stem_cache.MAX_GB_ENV,
        )
    stem_cache.set_limit_gb(body.gb)
    log.info("Cache limit set to %s GB", body.gb)
    return jsonify(stem_cache.usage())


@app.route("/api/stems/lookup", methods=["POST"])
def lookup_stems():
    """Which YouTube links are already separated by the chosen model:
    {"keys": [key or null, ...], "titles": [title or null, ...]}. 403
    "youtube_off" while YouTube is turned off."""
    if error := _youtube_off():
        return error
    body, error = _parse(LookupRequest)
    if error:
        return error
    keys, titles = [], []
    for link in body.links:
        try:
            key = stem_cache.key_for_url(schemas.youtube_video_url(link), body.model)
        except ValueError:
            key = None
        meta = stem_cache.lookup(key) if key else None
        keys.append(key if meta else None)
        titles.append(meta["title"] if meta else None)
    return jsonify({"keys": keys, "titles": titles})


@app.route("/api/library/same", methods=["POST"])
def same_songs():
    """Which library songs each title seems to be, by artist and track (another
    video, file or model of a song separated before), so the page can ask
    before separating it again. Expects JSON: {"titles": ["Artist - Track
    (Official Video)", "song.mp3", ...]}. Returns {"matches": [[{"key",
    "artist", "track", "model"}, ...], ...]}, one list per title."""
    body, error = _parse(SameSongsRequest)
    if error:
        return error
    return jsonify({"matches": stem_cache.same_songs(body.titles)})


@app.route("/api/preview", methods=["POST"])
def preview():
    """
    Prepare a cached song's stems for the browser's live mixer.

    Expects JSON: {"key": "...", "semitones": 0, "tempo": 100}. Transposed or
    stretched stems are rendered first if they are not cached (seconds to a
    minute). Returns JSON:
    {
        "title": "...", "duration": seconds, "scale": stored stems times this
        are the real levels, "stems": {"vocals": "/api/stems/...", ...},
        "guitar_split": null, or (the guitar kept cut by pan: its parts, at
        this key and tempo, cut too the first time, ~20 s) {"scale": files
        times this are the real levels, "stems": {"guitar_l":
        "/api/stems/...", "guitar_c": ..., "guitar_r": ...}}
    }
    The song's beats, key, chords and sections are asked for apart
    (GET /api/library/{key}/analysis): playing never waits for them.
    """
    body, error = _parse(PreviewRequest)
    if error:
        return error
    meta = stem_cache.lookup(body.key)
    if meta is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    variant = stem_cache.variant_name(body.semitones, body.tempo)
    if not stem_cache.has(body.key, variant):
        render = _preview_render(body.key, variant, body.semitones, body.tempo)
        try:
            if not render.result():
                return _error(507, "no_disk_space", "No disk space left.")
        except CancelledError:
            return _error(
                409, "preview_superseded", "A newer preview was asked for meanwhile."
            )
        except Exception:
            log.exception("Rendering a preview failed")
            return jsonify(UNEXPECTED), 500
    info = stem_cache.variant_info(body.key, variant)
    split = _guitar_split_for(body.key, variant)
    return jsonify(
        {
            "guitar_split": None
            if split is None
            else {
                "scale": split.get("scale", 1.0),
                "stems": {
                    part: url_for("guitar_part_file", key=body.key, part=part)
                    if variant == stem_cache.ORIGINAL
                    else url_for(
                        "guitar_part_file", key=body.key, part=part, variant=variant
                    )
                    for part in stem_cache.GUITAR_PARTS
                },
            },
            "title": meta["title"],
            "duration": info["frames"] / info["samplerate"],
            "scale": info["scale"],
            "stems": {
                s: url_for(
                    "stem_file",
                    key=body.key,
                    variant=variant,
                    stem=s,
                    ext=stem_cache.stem_path(body.key, variant, s).suffix[1:],
                )
                for s in STEMS
            },
        }
    )


def _guitar_split_for(key, variant):
    """The guitar's parts at `variant` ({"scale"}), or None when the song's
    guitar isn't kept cut. A variant's are cut from its own guitar the first
    time (the page plays variants rendered here when its browser can't change
    key and tempo itself), and kept with it."""
    if stem_cache.read_guitar_split(key) is None:
        return None
    if variant == stem_cache.ORIGINAL:
        return stem_cache.read_guitar_split(key)
    with stem_cache.render_lock(key, f"{variant}-guitar-split"):
        split = stem_cache.read_guitar_split(key, variant)
        if split is None:
            try:
                guitar_pan.store_split(key, variant)
            except Exception:
                log.exception("Splitting the guitar of %s at %s failed", key, variant)
                return None
            split = stem_cache.read_guitar_split(key, variant)
    return split


def _preview_render(key, variant, semitones, tempo):
    """The render of a variant for the preview: the one already asked for, or
    a new one. A new one drops the renders still waiting in the queue: the
    page has moved on (another tempo, another song), and each would hold the
    next for seconds. A render already running finishes and is cached."""
    with _renders_lock:
        render = _renders.get((key, variant))
        if render is None:
            for waiting in list(_renders.values()):
                waiting.cancel()  # False, and no effect, once it runs
            render = _previewer.submit(_render_variant, key, variant, semitones, tempo)
            _renders[key, variant] = render
            render.add_done_callback(lambda done: _forget_render(key, variant, done))
        return render


def _forget_render(key, variant, render):
    with _renders_lock:
        if _renders.get((key, variant)) is render:
            del _renders[key, variant]


def _render_variant(key, variant, semitones, tempo):
    """Cache a transformed variant from the original stems; False if the
    disk is too full to store it."""
    with stem_cache.render_lock(key, variant):
        if stem_cache.has(key, variant):
            return True
        work = stem_cache.scratch_dir()
        try:
            stem_cache.restore(key, stem_cache.ORIGINAL, work)
            pitch.transform_stems(work, semitones, tempo)
            return stem_cache.store(key, variant, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)


_STEM_TYPES = {"mp3": "audio/mpeg", "flac": "audio/flac"}


@app.route("/api/stems/<key>/<variant>/<stem>.<ext>")
def stem_file(key, variant, stem, ext):
    """One cached stem, divided by its variant's scale (see /api/preview):
    MP3, or FLAC for songs cached before."""
    if not (
        stem_cache.is_key(key) and stem_cache.is_variant(variant) and stem in STEMS
    ) or not stem_cache.has(key, variant):
        return _error(404, "stem_not_found", "Stem not found")
    path = stem_cache.stem_path(key, variant, stem)
    if path.suffix != f".{ext}":
        return _error(404, "stem_not_found", "Stem not found")
    stem_cache.touch(key, variant)
    return send_file(path, mimetype=_STEM_TYPES[ext], conditional=True)


# GP3-5 open with their version as a length-prefixed string, e.g.
# "FICHIER GUITAR PRO v5.00" ("L4.06" for one GP4 edition).
_GP3_TO_5 = re.compile(rb"FICHIER GUITAR PRO [vL][345]\.\d\d")
# Room for the multipart envelope around the file itself.
_FORM_OVERHEAD = 64 << 10


def _is_tab(ext, data):
    """Whether `data` starts the way a Guitar Pro file named `ext` does. The
    contents are left to the browser (alphaTab); this only stops other files."""
    if ext in ("gp3", "gp4", "gp5"):  # the version decides, not the name
        size = data[0] if data else 0
        return 0 < size <= 30 and _GP3_TO_5.fullmatch(data[1 : 1 + size]) is not None
    if ext == "gpx":  # GP6: a BCFS container, BCFZ when compressed
        return data[:4] in (b"BCFS", b"BCFZ")
    return data[:4] == b"PK\x03\x04"  # GP7/8 .gp: a zip


def _cached_song(key):
    """None if `key` names a cached song, else the 404 to answer with."""
    if stem_cache.is_key(key) and stem_cache.lookup(key) is not None:
        return None
    return _error(404, "not_cached", "That song is no longer in the cache.")


def _no_tab():
    return _error(404, "tab_not_found", "That song has no tab.")


def _tab_too_large():
    max_mb = limits.MAX_TAB_BYTES >> 20
    return _error(
        413, "tab_too_large", f"The tab exceeds the {max_mb} MB limit.", max_mb=max_mb
    )


@app.route("/api/tabs/<key>", methods=["POST"])
def upload_tab(key):
    """Import a Guitar Pro tab for a separated song, replacing its previous
    one. Multipart, one file in the "file" field: .gp3, .gp4, .gp5, .gpx or
    .gp, at most 8 MB, checked by its first bytes (its contents are read by
    the page, not here). Returns the new settings (see GET /api/tabs/{key})."""
    if error := _cached_song(key):
        return error
    request.max_content_length = limits.MAX_TAB_BYTES + _FORM_OVERHEAD
    try:
        upload = request.files.get("file")
        data = upload.stream.read(limits.MAX_TAB_BYTES + 1) if upload else None
    except RequestEntityTooLarge:
        return _tab_too_large()
    if not upload or not upload.filename:
        return _error(400, "no_tab_file", "Choose a Guitar Pro file.")
    return _store_tab(key, upload.filename, data, "import")


def _store_tab(key, name, data, source):
    """Check `data` (the file called `name`) and keep it as the song's tab."""
    ext = Path(name).suffix.lower().removeprefix(".")
    if ext not in stem_cache.TAB_EXTENSIONS:
        formats = ", ".join(f".{e}" for e in stem_cache.TAB_EXTENSIONS)
        return _error(
            400,
            "tab_bad_extension",
            f"Not a Guitar Pro file: {name}. Formats: {formats}.",
            file=name,
            formats=formats,
        )
    if len(data) > limits.MAX_TAB_BYTES:
        return _tab_too_large()
    if not _is_tab(ext, data):
        return _error(
            400, "tab_bad_content", f"{name} is not a valid .{ext} file.", file=name
        )
    settings = stem_cache.write_tab(key, data, ext, source)
    if settings is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    log.info("Imported a .%s tab for %s (%s)", ext, key, source)
    return jsonify(settings)


@app.route("/api/tabs/folder")
def tab_folder_status():
    """The folder of Guitar Pro files searched for songs' tabs: {"folder":
    path or null, "found": whether it exists, "files": Guitar Pro files in
    it (subfolders included)}."""
    return jsonify(tab_folder.status())


@app.route("/api/tabs/folder", methods=["POST"])
def set_tab_folder():
    """Set (or, with null, forget) the folder of Guitar Pro files; indexes
    it (the first time, a few seconds per thousand files). Returns its status
    (see GET /api/tabs/folder); 400 "tab_folder_missing" if it is not a
    folder."""
    body, error = _parse(TabFolderRequest)
    if error:
        return error
    where = None
    if body.folder is not None:
        where = Path(body.folder).expanduser()
        if not where.is_absolute() or not where.is_dir():
            return _error(
                400,
                "tab_folder_missing",
                f"No such folder: {body.folder}",
                folder=body.folder,
            )
    status = tab_folder.set_folder(where)
    log.info("Tab folder: %s (%s files)", status["folder"], status["files"])
    return jsonify(status)


@app.route("/api/tabs/<key>/matches")
def tab_matches(key):
    """The tab folder's files most likely to be this song, by name:
    {"folder": whether one is set, "matches": [{"id", "name", "title",
    "artist", "score" (0 to 1)}] best first, "auto": the first is surely
    it}."""
    if error := _cached_song(key):
        return error
    if tab_folder.folder() is None:
        return jsonify({"folder": False, "matches": [], "auto": False})
    meta = stem_cache.lookup(key) or {}
    song = {t: meta.get(t) for t in ("title", "artist", "track")}
    if meta.get("names"):  # renamed: the user's names say who and what
        song["artist"], song["track"] = stem_cache.song_names(meta)
    return jsonify({"folder": True, **tab_folder.match(song)})


@app.route("/api/tabs/folder/check", methods=["POST"])
def tab_folder_check():
    """Scan the tab folder now and list its drop folder ("GP BAJADOS PARA
    PROCESAR"): {"folder", "files", "inbox": whether it exists, "inbox_files":
    [{"id", "name", "title", "artist"}], "untabbed": [keys of the library's
    songs without a tab]}; 404 "tab_folder_none" without a folder."""
    found = tab_folder.check()
    if found is None:
        return _error(404, "tab_folder_none", "No tab folder is set, or it is gone.")
    untabbed = [
        song["key"]
        for song in stem_cache.library()
        if stem_cache.read_tab(song["key"]) is None
    ]
    return jsonify({**found, "untabbed": untabbed})


@app.route("/api/tabs/folder/file")
def tab_folder_file():
    """A file of the tab folder, by its index id (?id=, as /api/tabs/{key}/matches
    gives it), as stored: for the page to try it against a song before importing
    it. 404 "tab_not_in_folder" if the id is not one of the folder's files."""
    path = tab_folder.file_path(request.args.get("id", ""))
    data = None
    if path is not None:
        try:
            with path.open("rb") as f:
                data = f.read(limits.MAX_TAB_BYTES + 1)
        except OSError:
            data = None
    if data is None or len(data) > limits.MAX_TAB_BYTES:
        return _error(
            404, "tab_not_in_folder", "That file is no longer in the tab folder."
        )
    return app.response_class(data, mimetype="application/octet-stream")


@app.route("/api/tabs/<key>/from-folder", methods=["POST"])
def tab_from_folder(key):
    """Import a file of the tab folder as the song's tab, like an upload.
    Returns the new settings; 404 "tab_not_in_folder" if the id is not one
    of the folder's files."""
    if error := _cached_song(key):
        return error
    body, error = _parse(TabFromFolderRequest)
    if error:
        return error
    path = tab_folder.file_path(body.id)
    data = None
    if path is not None:
        try:
            with path.open("rb") as f:
                data = f.read(limits.MAX_TAB_BYTES + 1)
        except OSError:
            data = None
    if data is None:
        return _error(
            404, "tab_not_in_folder", "That file is no longer in the tab folder."
        )
    return _store_tab(key, path.name, data, "folder")


@app.route("/api/tabs/<key>")
def tab_settings(key):
    """A song's tab settings: {"source": "import" or "folder", "ext": "gp5", "track":
    index or null, "second_track": index or null (shown beside it),
    "nudge_beats": int, "anchors": [[tab ms, song seconds]] put in sync by hand};
    404 "tab_not_found" if it has none."""
    if error := _cached_song(key):
        return error
    settings = stem_cache.read_tab(key)
    return jsonify(settings) if settings is not None else _no_tab()


@app.route("/api/tabs/<key>/file")
def tab_file(key):
    """A song's tab file, as it was imported."""
    if error := _cached_song(key):
        return error
    path = stem_cache.tab_path(key)
    try:
        if path is not None:
            return send_file(
                path, mimetype="application/octet-stream", conditional=True
            )
    except FileNotFoundError:  # deleted or replaced meanwhile
        pass
    return _no_tab()


@app.route("/api/tabs/<key>/delete", methods=["POST"])
def delete_tab(key):
    """Delete a song's tab, file and settings."""
    if error := _cached_song(key):
        return error
    if not stem_cache.remove_tab(key):
        return _no_tab()
    log.info("Deleted the tab of %s", key)
    return jsonify({"deleted": key})


@app.route("/api/tabs/<key>/settings", methods=["POST"])
def update_tab_settings(key):
    """Change how a song's tab is shown; fields left out keep their value.
    Returns the merged settings."""
    if error := _cached_song(key):
        return error
    body, error = _parse(TabSettingsRequest)
    if error:
        return error
    settings = stem_cache.update_tab(key, body.model_dump(exclude_unset=True))
    return jsonify(settings) if settings is not None else _no_tab()


def _no_lyrics():
    return _error(404, "lyrics_not_found", "That song has no lyrics.")


@app.route("/api/library/<key>/lyrics")
def song_lyrics(key):
    """A song's lyrics (lyrics.py), lined up with its vocals the first time
    (a second or two): {"lyrics": null (never looked for) or {"source":
    "lrclib" | "import" | null (looked for, none found), "synced": whether
    the lines had times, "instrumental", "lines": [{"t": seconds or null,
    "text", "words": [[seconds, word]] or null}], "anchors": [[line, song
    seconds]], "align": {"offset", "times" (per line), "estimated"} or
    null}}. Never goes to the network."""
    if error := _cached_song(key):
        return error
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.route("/api/library/<key>/lyrics/fetch", methods=["POST"])
def song_lyrics_fetch(key):
    """Look the song's lyrics up on LRCLIB by its artist and track (a second
    or so), unless they were looked for already. Expects JSON: {"retry":
    bool, optional}: also when none were found, or to replace LRCLIB's.
    Returns what GET gives; an imported file is never replaced."""
    if error := _cached_song(key):
        return error
    body, error = _parse(LyricsFetchRequest)
    if error:
        return error
    stored = stem_cache.read_lyrics(key)
    imported = stored is not None and stored.get("source") == "import"
    wanted = not imported and (stored is None or body.retry)
    if wanted and lyrics.fetch(key) is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.route("/api/library/<key>/lyrics/from-tab", methods=["POST"])
def song_lyrics_from_tab(key):
    """Keep the words the song's tab sings as its lyrics, where LRCLIB found
    none: expects JSON {"lines": [text, ...]}. Returns what GET gives; 409
    "lyrics_exist" if the song has lyrics already (from LRCLIB or a file)."""
    if error := _cached_song(key):
        return error
    body, error = _parse(TabLyricsRequest)
    if error:
        return error
    lines = [" ".join(line.split()) for line in body.lines]
    if not any(lines):
        return _error(400, "lyrics_empty", "The tab holds no lyrics.", file="tab")
    if lyrics.store_tab(key, [line for line in lines if line]) is None:
        return _error(409, "lyrics_exist", "That song has lyrics already.")
    log.info("Lyrics for %s from its tab", key)
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.route("/api/library/<key>/tab-words", methods=["POST"])
def song_tab_words(key):
    """Time the words of a tab's lyrics against the song's vocals with the
    speech aligner, once per request (kept in tab_words.json): expects JSON
    {"lines": [{"text", "t": seconds where the tab's alignment puts the line,
    or null}]}; each line is looked for within 8 s of its "t". Returns
    {"words": {"times", "words" (per line, [[start s, word, end s]] or null:
    not trusted), "scores"} or {"failed": true}}; 503 "words_unavailable"
    when the model could not be downloaded; 403 "lyrics_words_off" while
    word timing is turned off."""
    if error := _refused_while_off(optin.LYRICS_WORDS):
        return error
    if error := _cached_song(key):
        return error
    body, error = _parse(TabWordsRequest)
    if error:
        return error
    lines = [{"text": line.text, "t": line.t} for line in body.lines]
    try:
        result = lyrics.words_for_tab(key, lines)
    except lyrics.WordsUnavailable:
        return _error(
            503, "words_unavailable", "The word aligner's model could not be had."
        )
    if result is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    return jsonify({"words": result})


@app.route("/api/library/<key>/lyrics/words", methods=["POST"])
def song_lyrics_words(key):
    """Time every word of the song's lyrics against its vocals with the speech
    aligner (wordsync/), once: seconds on a GPU, a minute or more on the CPU;
    the first song downloads the model (1.3 GB). Returns what GET gives, with
    "wordsync": {"times" (per line), "words" (per line, [[seconds, word]] or
    null: not trusted), "scores"} or {"failed": true}; 503
    "words_unavailable" when the model could not be downloaded; 403
    "lyrics_words_off" while word timing is turned off."""
    if error := _refused_while_off(optin.LYRICS_WORDS):
        return error
    if error := _cached_song(key):
        return error
    try:
        record = lyrics.words_for_song(key)
    except lyrics.WordsUnavailable:
        return _error(
            503, "words_unavailable", "The word aligner's model could not be had."
        )
    return jsonify({"lyrics": record})


@app.route("/api/library/<key>/lyrics", methods=["POST"])
def upload_lyrics(key):
    """Import a song's lyrics, replacing any: multipart, one file in the
    "file" field, .lrc (times per line) or .txt (none), UTF-8 or Windows'
    Latin-1, at most 256 KB. Returns what GET gives."""
    if error := _cached_song(key):
        return error
    request.max_content_length = lyrics.MAX_BYTES + _FORM_OVERHEAD
    max_kb = lyrics.MAX_BYTES >> 10
    too_large = _error(
        413, "lyrics_too_large", f"The lyrics exceed {max_kb} KB.", max_kb=max_kb
    )
    try:
        upload = request.files.get("file")
        data = upload.stream.read(lyrics.MAX_BYTES + 1) if upload else None
    except RequestEntityTooLarge:
        return too_large
    if not upload or not upload.filename:
        return _error(400, "no_lyrics_file", "Choose a lyrics file.")
    name = upload.filename
    if Path(name).suffix.lower().removeprefix(".") not in lyrics.EXTENSIONS:
        return _error(
            400, "lyrics_bad_extension", f"Not a lyrics file: {name}.", file=name
        )
    if len(data) > lyrics.MAX_BYTES:
        return too_large
    text = lyrics.decode_text(data)
    if not lyrics.parse(text)[0]:
        return _error(400, "lyrics_empty", f"{name} holds no lyrics.", file=name)
    if lyrics.store_import(key, text) is None:
        return _error(404, "not_cached", "That song is no longer in the cache.")
    log.info("Imported lyrics for %s", key)
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.route("/api/library/<key>/lyrics/delete", methods=["POST"])
def delete_lyrics(key):
    """Forget a song's lyrics; they are not looked for again on their own
    (fetch with "retry" does). Returns what GET gives."""
    if error := _cached_song(key):
        return error
    stem_cache.write_lyrics(key, {"source": None, "tried": time.time()})
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.route("/api/library/<key>/lyrics/settings", methods=["POST"])
def update_lyrics_settings(key):
    """Change how a song's lyrics meet it; fields left out keep their value.
    Returns what GET gives; 404 "lyrics_not_found" if it has none."""
    if error := _cached_song(key):
        return error
    body, error = _parse(LyricsSettingsRequest)
    if error:
        return error
    changes = body.model_dump(exclude_unset=True)
    if stem_cache.update_lyrics(key, changes) is None:
        return _no_lyrics()
    return jsonify({"lyrics": lyrics.for_song(key)})


@app.errorhandler(HTTPException)
def http_error(exc):
    """ADR 0002's shape for /api/ (a 404 or 405 was Werkzeug's HTML page)."""
    if exc.code == 413:
        return upload_too_large(exc)
    if not request.path.startswith("/api/"):
        return exc
    if exc.code == 404:
        return _error(404, "not_found", "Nothing at that address.")
    if exc.code == 405:
        return _error(
            405, "method_not_allowed", "That address doesn't take that method."
        )
    return _error(exc.code or 400, "bad_request", exc.description or "Bad request.")


@app.errorhandler(Exception)
def unexpected_error(exc):
    """Anything a route didn't catch: logged whole, answered without details."""
    log.exception("Unexpected error on %s %s", request.method, request.path)
    return _error(500, "unexpected", "Unexpected error (see the server log).")


def upload_too_large(_exc):
    limit_gb = round(limits.MAX_UPLOAD_BYTES / (1 << 30))
    return _error(
        413,
        "upload_too_large",
        f"The files exceed the {limit_gb} GB limit per job.",
        max_gb=limit_gb,
    )


@app.route("/api/download/<job_id>")
def download(job_id):
    """Download the result ZIP file"""
    if job_id not in jobstore.jobs:
        return _error(404, "job_not_found", "Job not found")

    job = jobstore.jobs[job_id]

    if job["status"] != "completed":
        return _error(400, "job_not_completed", "Job not completed")

    zip_path = job.get("zip_path")
    if not zip_path or not os.path.exists(zip_path):
        return _error(404, "result_not_found", "Result file not found")

    # One file in the ZIP (one song mixed): that file, not a ZIP around it.
    # The ZIP is stored uncompressed, so its member streams out as is.
    archive = zipfile.ZipFile(zip_path)
    members = [m for m in archive.infolist() if not m.is_dir()]
    if len(members) == 1:
        name = Path(members[0].filename).name
        response = send_file(
            archive.open(members[0]),
            as_attachment=True,
            download_name=name,
            mimetype=mimetypes.guess_type(name)[0] or "application/octet-stream",
        )
        response.call_on_close(archive.close)
        return response
    archive.close()
    return send_file(
        zip_path,
        as_attachment=True,
        download_name=job.get("zip_name", "stem_remover.zip"),
        mimetype="application/zip",
    )


@app.route("/api/jobs/<job_id>")
def job_state(job_id):
    """A job's state, for a page reloaded while it ran: {"status", "kind",
    "elapsed"} (seconds since it was queued). The page then subscribes to
    its progress, which replays the latest event of each stage."""
    job = jobstore.jobs.get(job_id)
    if job is None:
        return _error(404, "job_not_found", "Job not found")
    return jsonify(
        {
            "status": job["status"],
            "kind": job.get("kind"),
            "elapsed": round(time.monotonic() - job.get("created", time.monotonic())),
        }
    )


@app.route("/api/cancel/<job_id>", methods=["POST"])
def cancel_job(job_id):
    """Cancel a queued or running job. A running job stops at its next
    checkpoint; a running Demucs process is killed."""
    job = jobstore.jobs.get(job_id)
    if job is None:
        return _error(404, "job_not_found", "Job not found")
    if job["status"] not in ("queued", "running"):
        return _error(
            409, "job_already", f"Job already {job['status']}", status=job["status"]
        )
    job["cancel"].set()
    if job["future"].cancel():  # still queued: it will never start
        job["status"] = "cancelled"
        job["finished_at"] = time.monotonic()
    return jsonify({"status": job["status"]})


@app.route("/api/skip/<job_id>/<int:idx>", methods=["POST"])
def skip_song(job_id, idx):
    """Skip one song of a separation (idx counts from 1, in the order sent).
    Not started, it never starts; under way, its download or its model is
    stopped. The other songs go on."""
    job = jobstore.jobs.get(job_id)
    if job is None or "skips" not in job:
        return _error(404, "job_not_found", "Job not found")
    if job["status"] not in ("queued", "running"):
        return _error(
            409, "job_already", f"Job already {job['status']}", status=job["status"]
        )
    if not 1 <= idx <= len(job["skips"]):
        return _error(404, "song_not_found", "No such song in this job.")
    job["skips"][idx - 1].set()
    return jsonify({"skipped": idx})


# /api/quit: the page's power button closes unMIX. Running jobs are cancelled (which
# kills their worker processes), then the process ends; the launcher's console window
# closes with it. Tests replace _exit_process.
QUIT_DELAY_S = 0.4
QUIT_WAIT_S = 3.0


def _exit_process():
    log.info("Quitting: the page asked to close unMIX")
    launch.remove_pid()
    logging.shutdown()
    os._exit(0)


QUIT_WINDOW = re.compile(r"[0-9a-f]{16,32}")  # the page's one-off window title


def _close_window(title):
    """Close the top-level window titled exactly `title` (Windows): the page's own
    --app window, which a script's window.close() can't always close."""
    if sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, title)
    if hwnd:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


def _quit_soon(window=None):
    time.sleep(QUIT_DELAY_S)  # let the answer reach the page first
    if window:
        try:
            _close_window(f"{paths.APP_TITLE} · {window}")
        except OSError as exc:
            log.warning("Could not close the page's window: %s", exc)
    end = time.monotonic() + QUIT_WAIT_S
    while time.monotonic() < end and any(
        j.get("status") == "running" for j in list(jobstore.jobs.values())
    ):
        time.sleep(0.1)
    _exit_process()


@app.route("/api/quit", methods=["POST"])
def quit_app():
    """Close unMIX: cancel the queued and running jobs, then stop the server a
    moment after answering {"quitting": true} (waiting up to QUIT_WAIT_S for
    running jobs to stop). The page then closes its window; given
    {"window": "<hex>"}, the page's window titled "<paths.APP_TITLE> · <hex>" is also closed
    from here (on Windows), since a script may not close it."""
    body = request.get_json(silent=True) or {}
    window = body.get("window") if isinstance(body, dict) else None
    if not (isinstance(window, str) and QUIT_WINDOW.fullmatch(window)):
        window = None
    for job in list(jobstore.jobs.values()):
        if job.get("status") in ("queued", "running"):
            job["cancel"].set()
    threading.Thread(
        target=_quit_soon, args=(window,), name="quit", daemon=True
    ).start()
    return jsonify({"quitting": True})


@app.route("/api/cleanup/<job_id>", methods=["POST"])
def cleanup(job_id):
    """Forget a job and delete its files. An active job is cancelled instead
    of having its folder pulled from under it; the worker deletes the files."""
    job = jobstore.jobs.get(job_id)
    if job is None:
        return _error(404, "job_not_found", "Job not found")
    if job["status"] in ("queued", "running"):
        # Kept until it has stopped, so the queue's cap and the library move
        # still see it; then _forget_if_asked drops it and its files.
        job["forget"] = True
        job["cancel"].set()
        job["future"].cancel()
        if job["future"].done():
            _forget_if_asked(job_id)
    else:
        jobstore.jobs.pop(job_id, None)
        _discard_job_files(job_id)
    return jsonify({"success": True})


def _forget_if_asked(job_id):
    """A job's future is done: forget it if a cleanup asked while it ran."""
    job = jobstore.jobs.get(job_id)
    if job is not None and job.get("forget"):
        _discard_job_files(job_id)  # first: gone from the list means all gone
        jobstore.jobs.pop(job_id, None)


def _versions():
    """The versions a bug report needs: ours, the models' stack, yt-dlp, ffmpeg."""
    found = []
    for package in ("stem-remover", "torch", "demucs", "pedalboard", "yt-dlp"):
        try:
            found.append(f"{package} {importlib.metadata.version(package)}")
        except importlib.metadata.PackageNotFoundError:
            found.append(f"{package} ?")
    try:
        first = subprocess.run(
            ["ffmpeg", "-version"], capture_output=True, text=True, timeout=10
        ).stdout.split("\n", 1)[0]
        found.append(first.split(" Copyright")[0] or "ffmpeg ?")
    except (OSError, subprocess.SubprocessError):
        found.append("ffmpeg ?")
    return ", ".join(found)


def make_stdio_safe():
    """Never let print() crash a job over an unencodable character.

    When output is redirected on Windows, stdout uses the ANSI code page
    (e.g. cp1252), and song titles from YouTube may contain emoji or CJK.
    """
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")


PORT_ENV = launch.PORT_ENV
DEFAULT_PORT = launch.DEFAULT_PORT
# The launchers' own port, picked at random once and kept in settings.json:
# apart from DEFAULT_PORT, where development servers run, and the same every launch,
# since the page's browser storage belongs to its origin, port included.
LAUNCH_PORTS = launch.LAUNCH_PORTS
PORT_SETTING = launch.PORT_SETTING


def _port():
    """(port, picked): STEM_REMOVER_PORT; else, for the launchers, the port
    they keep (picked now if none yet, or if something that isn't a
    stem-remover took it: picked is then True, to be saved); else DEFAULT_PORT.

    Raises:
        ValueError: STEM_REMOVER_PORT isn't a port number.
    """
    raw = os.environ.get(PORT_ENV, "").strip()
    if raw:
        if not raw.isdigit() or not 1 <= int(raw) <= 65535:
            raise ValueError(f"{PORT_ENV}={raw!r} is not a port number (1-65535).")
        return int(raw), False
    if not launch.wanted():
        return DEFAULT_PORT, False
    saved = stem_cache.read_setting(PORT_SETTING)
    if type(saved) is int and saved in LAUNCH_PORTS:
        if not _port_in_use(saved) or launch.serves_stem_remover(saved):
            return saved, False
        print(f"Port {saved} is taken by another program: picking another one.")
    for _ in range(100):
        port = random.choice(LAUNCH_PORTS)
        if not _port_in_use(port):
            return port, True
    raise ValueError("No free port found to listen on.")


def _port_in_use(port):
    """Whether something already answers on 127.0.0.1:port. Windows would let
    a second server bind it too (SO_REUSEADDR), and requests would then reach
    whichever one Windows picks, e.g. an old stem-remover."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _startup_problem(port):
    """Why the server can't start, in English, or None. Checked before it
    touches any file, so a bad setup fails at once instead of in the first job."""
    try:
        devices.current()
    except devices.DeviceError as e:
        return str(e)
    missing = [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]
    if missing:
        return (
            f"{' and '.join(missing)} not found on PATH. Install ffmpeg (see the "
            "README) and open a new terminal."
        )
    if _port_in_use(port):
        return (
            f"Port {port} is already in use: is another stem-remover still running? "
            f"Stop it, or set {PORT_ENV} to another port."
        )
    return None


def _convert_cache():
    """Re-encode songs cached as FLAC (before 2026-11) as MP3, in the background."""
    started = time.monotonic()
    try:
        converted = stem_cache.convert_old()
    except Exception:
        log.exception("Converting the stem cache to MP3 failed")
        return
    if converted:
        log.info(
            "Converted %d cached variants to MP3 in %.0f s",
            converted,
            time.monotonic() - started,
        )


def _already_running(port):
    """For the launchers: when a stem-remover already serves the port, show
    it instead of refusing to start (a second click on the shortcut)."""
    if not launch.serves_stem_remover(port):
        return False
    print(f"stem-remover is already running on port {port}: opening it.")
    launch.splash_stage("running")
    launch.open_page(f"http://localhost:{port}")
    launch.splash_done(launch.SHOWN_AGAIN_CLOSE_S)
    return True


def main():
    """Console entry point: `stem-remover`."""
    make_stdio_safe()
    try:
        port, picked = _port()
    except ValueError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        launch.splash_failed(str(e))
        sys.exit(2)
    if launch.wanted() and not picked and _already_running(port):
        return
    launch.splash_stage("device")  # devices.current() imports torch: seconds
    problem = _startup_problem(port)
    if problem:
        print(f"[ERROR] {problem}", file=sys.stderr)
        launch.splash_failed(problem)
        sys.exit(2)
    device = devices.current()
    launch.splash_stage("server")

    paths.make_private_work_dir()
    log_path = logs.setup()  # first: what goes wrong below must reach the file
    if picked:
        stem_cache.save_setting(PORT_SETTING, port)
    purge_orphan_job_dirs()
    stem_cache.clear_tmp()
    stem_cache.evict()  # the size limit may have been lowered
    threading.Thread(target=_convert_cache, name="cache-mp3", daemon=True).start()

    # Debug mode enables the reloader and Werkzeug's interactive debugger;
    # opt in for development only.
    debug = os.environ.get("STEM_REMOVER_DEBUG", "").lower() in ("1", "true")

    # Run the server
    log.info("Starting the stem_remover server")
    forced = f" (forced by {devices.DEVICE_ENV})" if device.forced else ""
    log.info("Device: %s, %s%s", device.type, device.name, forced)
    log.info("Versions: %s", _versions())
    if ytdlp_update.active:
        log.info("yt-dlp updated by hand, from %s", ytdlp_update.active)
    log.info("Job files: %s", paths.work_dir())
    log.info(
        "Stem cache: %s (up to %s GB)", stem_cache.root(), stem_cache.max_bytes() >> 30
    )
    log.info("Log file: %s", log_path)
    log.info("Open your browser at: http://localhost:%s", port)
    if atril_listener.enabled():
        try:
            atril.start()
        except atril_listener.AtrilError as e:
            log.warning("The Atril did not start: %s", e)
    if launch.wanted() and not debug:  # the reloader would open it twice
        launch.open_when_ready(f"http://localhost:{port}", lambda: _port_in_use(port))
        launch.write_pid(port)
        threading.Thread(target=_watch_pages, name="watch-pages", daemon=True).start()
    else:
        launch.splash_done()  # nothing will be opened: no page to wait for
    socketio.run(
        app,
        debug=debug,
        host="127.0.0.1",  # loopback only: never expose this server to the network
        port=port,
        # Werkzeug is fine for a single local user; without this flag
        # Flask-SocketIO refuses to start when stdin is not a terminal.
        allow_unsafe_werkzeug=True,
    )
