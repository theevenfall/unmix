"""launch.py: finding Chrome or Edge, opening an app window, telling a running
stem-remover apart, the splash window; and the shortcut's icon. Nothing is
opened for real (test_startup.py checks when server.main() opens the page)."""

import importlib.util
import plistlib
import shlex
import socket
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from stem_remover import launch, paths
from stem_remover import splash as splash_window

_spec = importlib.util.spec_from_file_location(
    "make_shortcut", Path(__file__).parents[1] / "scripts" / "make_shortcut.py"
)
make_shortcut = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_shortcut)


@pytest.fixture
def opened(monkeypatch):
    """Records each page opened, instead of starting a browser."""
    pages = []
    monkeypatch.setattr(launch, "open_page", pages.append)
    return pages


class _Answer(BaseHTTPRequestHandler):
    body = b"{}"

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"app": "unmix", "model_devices": {}}', True),
        # another build of the program (its /api/system names no app, or another)
        (b'{"model_devices": {}}', False),
        (b'{"app": "stem-remover", "model_devices": {}}', False),
        (b"{}", False),
        (b"<html>", False),
    ],
)
def test_only_this_app_counts_as_running(body, expected):
    handler = type("Handler", (_Answer,), {"body": body})
    httpd = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        assert launch.serves_stem_remover(httpd.server_port) is expected
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_nothing_listening_is_not_running():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free = probe.getsockname()[1]
    assert not launch.serves_stem_remover(free, timeout=0.5)


def test_without_chrome_or_edge_the_default_browser_opens(monkeypatch):
    shown = []
    monkeypatch.setattr(launch, "find_browser", lambda: None)
    monkeypatch.setattr(launch.webbrowser, "open", shown.append)
    launch.open_page("http://localhost:5000")
    assert shown == ["http://localhost:5000"]


def test_chrome_or_edge_opens_an_app_window(monkeypatch):
    started = []
    monkeypatch.setattr(launch, "find_browser", lambda: "/opt/chrome")
    monkeypatch.setattr(
        launch.subprocess, "Popen", lambda args, **kw: started.append(args)
    )
    launch.open_page("http://localhost:5000")
    assert started == [
        ["/opt/chrome", "--app=http://localhost:5000", *launch.APP_WINDOW_FLAGS]
    ]
    assert launch.APP_WINDOW_FLAGS == ["--start-maximized"]  # full screen: by hand


def test_the_page_waits_for_the_server(monkeypatch, opened):
    answers = iter([False, False, True])
    launch.open_when_ready("http://localhost:5123", lambda: next(answers))
    for thread in threading.enumerate():
        if thread.name == "open-page":
            thread.join(5)
    assert opened == ["http://localhost:5123"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows install folders")
def test_a_per_user_chrome_is_found(tmp_path, monkeypatch):
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        monkeypatch.setenv(var, str(tmp_path / "none"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert launch.find_browser() == str(chrome)


def test_a_mac_chrome_in_the_users_applications_is_found(tmp_path, monkeypatch):
    chrome = tmp_path / "Applications" / "Google Chrome.app" / "Contents" / "MacOS"
    chrome.mkdir(parents=True)
    (chrome / "Google Chrome").touch()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(launch.Path, "home", lambda: tmp_path)
    # Not the machine's own: a Mac runner has Chrome in /Applications.
    monkeypatch.setattr(launch, "MAC_APPLICATIONS", tmp_path / "system")
    monkeypatch.setattr(launch.shutil, "which", lambda name: None)
    assert launch.find_browser() == str(chrome / "Google Chrome")


def test_the_shortcut_icon_holds_every_size():
    data = make_shortcut.icon_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, len(make_shortcut.SIZES))
    end = 0
    for n, size in enumerate(make_shortcut.SIZES):
        width, height, *_, length, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * n
        )
        assert (width, height) == ((size, size) if size < 256 else (0, 0))
        end = max(end, offset + length)
    assert end == len(data)


# --- The splash window (splash.py; the window itself isn't opened) ----------


class _FakeSplash:
    """The splash's process: records the lines it is sent."""

    def __init__(self):
        self.lines = []
        self.closed = False
        self.stdin = self

    def write(self, text):
        if self.closed:
            raise ValueError("I/O operation on closed file")
        self.lines.append(text.rstrip("\n"))

    def flush(self):
        pass

    def close(self):
        self.closed = True


@pytest.fixture
def splash(monkeypatch):
    """launch.show_splash() starts a _FakeSplash instead of a window."""
    shown = []

    def show():
        shown.append(_FakeSplash())
        monkeypatch.setattr(launch, "_splash", shown[-1])

    monkeypatch.setattr(launch, "_splash", None)
    monkeypatch.setattr(launch, "show_splash", show)
    monkeypatch.delenv("WERKZEUG_RUN_MAIN", raising=False)
    return shown


@pytest.fixture
def served(monkeypatch):
    """Whether launch.main() went on to the server (not started for real)."""
    calls = []
    monkeypatch.setattr(launch, "_serve", lambda: calls.append(True))
    return calls


@pytest.fixture
def launched(monkeypatch, tmp_path):
    """As run_web.bat or the shortcut start it, on an empty work dir."""
    monkeypatch.setenv(launch.OPEN_ENV, "1")
    monkeypatch.setenv("STEM_REMOVER_WORK_DIR", str(tmp_path))
    monkeypatch.delenv(launch.PORT_ENV, raising=False)
    return tmp_path


def test_a_plain_start_shows_no_splash(monkeypatch, splash, served):
    monkeypatch.delenv(launch.OPEN_ENV, raising=False)
    launch.main()
    assert splash == [] and served == [True]


def test_the_launchers_show_the_splash_before_the_server(launched, splash, served):
    launch.main()
    assert len(splash) == 1 and served == [True]
    assert splash[0].lines == []  # server.main() tells it the stages


def test_the_reloader_shows_no_second_splash(monkeypatch, launched, splash, served):
    monkeypatch.setenv("WERKZEUG_RUN_MAIN", "true")
    launch.main()
    assert splash == [] and served == [True]


def test_a_running_one_is_shown_without_the_server(
    monkeypatch, launched, splash, served, opened
):
    (launched / "settings.json").write_text('{"port": 12345}')
    asked = []
    monkeypatch.setattr(
        launch,
        "serves_stem_remover",
        lambda port, timeout: asked.append((port, timeout)) or True,
    )
    launch.main()
    assert served == [] and opened == ["http://localhost:12345"]
    assert asked == [(12345, launch.QUICK_CHECK_S)]
    assert splash[0].lines == ["stage running", f"done {launch.SHOWN_AGAIN_CLOSE_S}"]
    assert splash[0].closed


@pytest.mark.parametrize(
    ("env", "settings", "expected"),
    [
        ("5123", None, 5123),
        ("abc", '{"port": 12345}', None),
        ("", '{"port": 12345}', 12345),
        ("", '{"port": 5000}', None),  # not a launchers' port
        ("", '{"port": 23456}', None),  # another build's: its origin, its storage
        ("", '{"port": "12345"}', None),
        ("", "not json", None),
        ("", None, None),
    ],
)
def test_the_saved_port_is_read_without_the_server(
    monkeypatch, launched, env, settings, expected
):
    monkeypatch.setenv(launch.PORT_ENV, env)
    if settings is not None:
        (launched / "settings.json").write_text(settings)
    assert launch.saved_port() == expected


def test_a_crash_at_startup_tells_the_splash(monkeypatch, launched, splash):
    def crash():
        raise RuntimeError("boom")

    monkeypatch.setattr(launch, "_serve", crash)
    with pytest.raises(RuntimeError):
        launch.main()
    assert splash[0].lines == ['fail {"message": "RuntimeError: boom"}']


def test_a_refused_start_tells_the_splash(monkeypatch, launched, splash):
    def refuse():
        launch.splash_failed("ffmpeg not found")
        raise SystemExit(2)

    monkeypatch.setattr(launch, "_serve", refuse)
    with pytest.raises(SystemExit):
        launch.main()
    assert splash[0].lines == ['fail {"message": "ffmpeg not found"}']


def test_the_splash_is_told_until_the_page_has_loaded(splash):
    process = _FakeSplash()
    launch._splash = process
    launch.splash_stage("device")
    launch.page_loaded()
    launch.page_loaded()  # every later load of the page
    launch.splash_failed("late")
    assert process.lines == ["stage device", f"done {launch.PAGE_LOADED_CLOSE_S}"]
    assert process.closed and launch._splash is None


def test_a_splash_closed_by_hand_is_let_go(splash):
    process = _FakeSplash()
    process.closed = True  # its stdin is gone
    launch._splash = process
    launch.splash_stage("server")
    assert launch._splash is None


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("stage device\n", ("stage", "device")),
        ("stage nothing", None),
        ("done", ("done", 0.0)),
        ("done 1.5", ("done", 1.5)),
        ("done -3", ("done", 0.0)),
        ("done soon", ("done", 0.0)),
        ('fail {"message": "no ffmpeg"}', ("fail", "no ffmpeg")),
        ("fail [1]", ("fail", "")),
        ("fail {", ("fail", "")),
        ("hello", None),
    ],
)
def test_the_splash_reads_its_lines(line, expected):
    assert splash_window.parse(line) == expected


def test_every_stage_has_a_text_in_both_languages():
    for texts in splash_window.TEXTS.values():
        assert set(splash_window.STAGES) <= set(texts)
    assert set(splash_window.TEXTS["es"]) == set(splash_window.TEXTS["en"])


def test_the_splash_needs_only_the_standard_library():
    """It is up before the server's imports: nothing heavy may come with it."""
    source = Path(splash_window.__file__).read_text("utf-8")
    imported = {
        line.split()[1].split(".")[0]
        for line in source.splitlines()
        if line.startswith(("import ", "from "))
    }
    assert imported <= set(sys.stdlib_module_names)


def test_the_splash_names_the_app_as_its_window_does():
    assert splash_window.APP_TITLE == paths.APP_TITLE


def test_the_mac_app_runs_unmix_from_the_repo(tmp_path):
    root = tmp_path / "my music's repo"
    app = make_shortcut.mac_app(tmp_path / "Applications", root)

    with open(app / "Contents" / "Info.plist", "rb") as f:
        info = plistlib.load(f)
    launcher = app / "Contents" / "MacOS" / info["CFBundleExecutable"]
    script = launcher.read_text(encoding="utf-8")
    assert b"\r" not in launcher.read_bytes()  # bash would read it as part of a word
    assert app.name == f"{make_shortcut.NAME}.app"
    assert info["CFBundleIdentifier"] == make_shortcut.BUNDLE_ID
    assert shlex.quote(str(root)) in script and "uv run stem-remover" in script
    assert "STEM_REMOVER_OPEN=1" in script and "/opt/homebrew/bin" in script
    icon = (app / "Contents" / "Resources" / "unmix.icns").read_bytes()
    assert icon[:4] == b"icns" and struct.unpack(">I", icon[4:8])[0] == len(icon)
    assert icon[8:12] == b"ic09" and icon[16:24] == b"\x89PNG\r\n\x1a\n"
    make_shortcut.mac_app(tmp_path / "Applications", root)  # ours: replaced


def test_the_mac_app_never_replaces_another(tmp_path):
    other = tmp_path / f"{make_shortcut.NAME}.app" / "Contents"
    other.mkdir(parents=True)
    with open(other / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleIdentifier": "com.example.other"}, f)
    with pytest.raises(SystemExit):
        make_shortcut.mac_app(tmp_path)
    assert (other / "Info.plist").is_file()
