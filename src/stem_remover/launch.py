"""Opening the page for the user: in a window of its own when a Chromium-based
browser is installed (Chrome or Edge with --app: no tabs, no address bar), else
in the default browser.

The launchers (run_web.bat, run_web.sh, the desktop shortcut) ask for it with
STEM_REMOVER_OPEN=1; a plain `uv run stem-remover` (development) opens nothing.

For them main() also shows a splash window (splash.py, a process of its own)
before importing the server, which takes seconds (Flask, yt-dlp, then torch),
and tells it what is happening until the page has loaded. A stem-remover
already serving the launchers' port is only shown again, without importing the
server at all.
"""

import atexit
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .paths import APP_NAME, use_bundled_tools

log = logging.getLogger(__name__)

OPEN_ENV = "STEM_REMOVER_OPEN"

_NAMES = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
_NAMES += ["chrome", "msedge", "microsoft-edge"]
_MAC_APPS = ["Google Chrome", "Chromium", "Microsoft Edge"]
MAC_APPLICATIONS = Path(
    "/Applications"
)  # every user's; ~/Applications is checked after
# The app window opens maximized, not full screen (the
# preferences or F11 turn full screen on). Chrome honours it when it starts the process.
APP_WINDOW_FLAGS = ["--start-maximized"]
# The launchers' own port (server._port): picked at random once, kept in
# settings.json, apart from DEFAULT_PORT where development servers run. Its own
# range: a port, and so an origin with its localStorage, is never another
# build's (those keep 5000 and 20000-59999).
DEFAULT_PORT = 5100
LAUNCH_PORTS = range(10000, 20000)
PORT_SETTING = "port"
PORT_ENV = "STEM_REMOVER_PORT"
# A running server answers /api/system in milliseconds; on Windows a closed
# port takes 2 s to refuse, so the quick check gives up much sooner.
QUICK_CHECK_S = 0.3
# The page asks for its library once its scripts run: the window is drawn.
PAGE_LOADED_CLOSE_S = 0.3
# Shown again (already running): the splash stays while the window comes up.
SHOWN_AGAIN_CLOSE_S = 1.5


def wanted():
    return os.environ.get(OPEN_ENV, "").strip().lower() in ("1", "true")


def _windows_paths():
    roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)")]
    roots.append(os.environ.get("LOCALAPPDATA"))  # Chrome installed per user
    apps = [r"Google\Chrome\Application\chrome.exe"]
    apps.append(r"Microsoft\Edge\Application\msedge.exe")
    return [Path(root) / app for app in apps for root in roots if root]


def find_browser():
    """A Chrome, Chromium or Edge executable, or None."""
    if sys.platform == "win32":
        candidates = _windows_paths()
    elif sys.platform == "darwin":  # for everyone, or for this user only
        roots = [MAC_APPLICATIONS, Path.home() / "Applications"]
        candidates = [
            root / f"{a}.app" / "Contents" / "MacOS" / a
            for a in _MAC_APPS
            for root in roots
        ]
    else:
        candidates = []
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in _NAMES:
        if found := shutil.which(name):
            return found
    return None


def open_page(url):
    """Show url in an app window, else in the default browser."""
    browser = find_browser()
    if browser is None:
        log.info("No Chrome or Edge found: opening the default browser")
        webbrowser.open(url)
        return
    flags = 0
    if sys.platform == "win32":  # don't tie the browser to this console
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(
        [browser, f"--app={url}", *APP_WINDOW_FLAGS],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def serves_stem_remover(port, timeout=1.0):
    """Whether this app answers on 127.0.0.1:port: its /api/system names it.
    Another build of the program (another "app") is not this one, even if its
    port happens to be the one kept here."""
    url = f"http://127.0.0.1:{port}/api/system"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = json.loads(response.read(64 << 10))
    except (OSError, ValueError):
        return False
    return isinstance(body, dict) and body.get("app") == APP_NAME


def open_when_ready(url, ready, limit=60.0):
    """In a thread: once ready() (the server answers), open url."""

    def wait_then_open():
        deadline = time.monotonic() + limit
        while not ready():
            if time.monotonic() > deadline:
                log.warning(
                    "The server did not answer in %.0f s: not opening it", limit
                )
                return
            time.sleep(0.1)
        splash_stage("opening")
        try:
            open_page(url)
        except Exception:
            log.exception("Opening the page failed")

    threading.Thread(target=wait_then_open, name="open-page", daemon=True).start()


# --- Splash window ---------------------------------------------------------

_splash = None  # its process, while it is shown
_splash_lock = threading.Lock()


def show_splash():
    """Start the splash window's process (no-op if it can't start)."""
    global _splash
    from . import logs  # light: logging and paths

    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        process = subprocess.Popen(
            [sys.executable, "-m", "stem_remover.splash", str(logs.log_file())],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=flags,
        )
    except OSError:
        log.warning("The splash window could not start", exc_info=True)
        return
    with _splash_lock:
        _splash = process


def _tell(line, last=False):
    """Send the splash one line; with last, let it go (it closes itself)."""
    global _splash
    with _splash_lock:
        process = _splash
        if process is None:
            return
        try:
            process.stdin.write(line + "\n")
            process.stdin.flush()
            if last:
                process.stdin.close()
        except (OSError, ValueError):  # it was closed by hand
            last = True
        if last:
            _splash = None


def splash_stage(code):
    """What is happening now: one of splash.STAGES."""
    _tell(f"stage {code}")


def splash_done(after=0.0):
    """The app window is up: close the splash after that many seconds."""
    _tell(f"done {after}", last=True)


def splash_failed(message):
    """The server can't start: the splash says why (English, as the console)."""
    _tell("fail " + json.dumps({"message": message}), last=True)


def page_loaded():
    """The page asked for its library: its window is up."""
    splash_done(PAGE_LOADED_CLOSE_S)


def saved_port():
    """The port the launchers would use, read without the server's modules:
    STEM_REMOVER_PORT, else the one kept in settings.json; None if neither."""
    raw = os.environ.get(PORT_ENV, "").strip()
    if raw:
        return int(raw) if raw.isdigit() and 1 <= int(raw) <= 65535 else None
    from . import paths

    try:
        saved = json.loads((paths.work_dir() / "settings.json").read_bytes())
    except (OSError, ValueError):
        return None
    port = saved.get(PORT_SETTING) if isinstance(saved, dict) else None
    return port if type(port) is int and port in LAUNCH_PORTS else None


def _serve():
    from . import ytdlp_update

    ytdlp_update.activate()  # before the server imports yt_dlp
    from .server import main as serve

    serve()


# --- A server left behind ----------------------------------------------------
# The launchers' server writes its process id and port (server.main); a
# launcher finding that port taken but not answering (a hung server, with no
# console to close it from) ends that process, and that one only, then starts.

PID_FILE = "server.pid"
STALE_WAIT_S = 5.0


def _pid_path():
    from .paths import work_dir

    return work_dir() / PID_FILE


def write_pid(port):
    """Note this process as the server on `port`, until it exits: a file left
    behind could name a PID Windows has since given to another program."""
    path = _pid_path()
    try:
        path.write_text(
            json.dumps({"pid": os.getpid(), "port": port}), encoding="utf-8"
        )
    except OSError:
        log.warning("Could not write %s", PID_FILE, exc_info=True)
        return
    atexit.register(remove_pid, path)


def remove_pid(path=None):
    """Delete the PID file if it still names this process (os._exit, the way
    the server quits, skips atexit: _exit_process calls this itself)."""
    path = path or _pid_path()
    try:
        if json.loads(path.read_text(encoding="utf-8")).get("pid") == os.getpid():
            path.unlink()
    except (OSError, ValueError, AttributeError):
        pass


def _port_taken(port):
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def end_stale_server(port):
    """If `port` is taken by the server this launcher started before and it no
    longer answers, end it: True when one was ended."""
    if port is None or not _port_taken(port):
        return False
    if serves_stem_remover(port, timeout=STALE_WAIT_S):
        return False  # alive: the caller opens it
    try:
        kept = json.loads(_pid_path().read_text(encoding="utf-8"))
        pid, kept_port = int(kept["pid"]), int(kept["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if kept_port != port or pid == os.getpid():
        return False
    log.warning("The server on port %s (pid %s) does not answer: ending it", port, pid)
    try:
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows
    except OSError:
        return False
    for _ in range(50):
        if not _port_taken(port):
            break
        time.sleep(0.1)
    return True


def main():
    """Console entry point, `stem-remover`: for the launchers the splash comes
    up first, then the server is imported and started (server.main)."""
    use_bundled_tools()
    # Werkzeug's reloader starts this again: one splash is enough.
    if wanted() and not os.environ.get("WERKZEUG_RUN_MAIN"):
        show_splash()
        port = saved_port()
        end_stale_server(port)
        if port is not None and serves_stem_remover(port, timeout=QUICK_CHECK_S):
            print(f"stem-remover is already running on port {port}: opening it.")
            splash_stage("running")
            open_page(f"http://localhost:{port}")
            splash_done(SHOWN_AGAIN_CLOSE_S)
            return
    try:
        _serve()
    except SystemExit as e:
        if e.code not in (0, None):
            splash_failed("")
        raise
    except BaseException as e:
        splash_failed(f"{type(e).__name__}: {e}")
        raise
