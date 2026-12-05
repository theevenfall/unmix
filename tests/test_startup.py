"""The server refuses to start, with a reason, when it couldn't work anyway:
no ffmpeg, a bad port, or a port another server already answers on."""

import json
import os
import socket
import sys

import pytest

from stem_remover import devices, launch, paths, server

REAL_PORT_CHECK = server._port_in_use


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Run main() without serving: returns the socketio.run kwargs, or raises
    SystemExit. Nothing is detected for real: CPU, ffmpeg present, port free."""
    work = tmp_path / "work"
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(work))
    monkeypatch.delenv(server.PORT_ENV, raising=False)
    monkeypatch.delenv(launch.OPEN_ENV, raising=False)
    monkeypatch.setattr(
        server.devices, "current", lambda: devices.Device("cpu", "CPU", False)
    )
    monkeypatch.setattr(server.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    # A real server may be running on DEFAULT_PORT while the tests do.
    monkeypatch.setattr(server, "_port_in_use", lambda port: False)
    monkeypatch.setattr(server.logs, "setup", lambda: work / "logs" / "x.log")
    monkeypatch.setattr(sys, "stdout", sys.stdout)  # make_stdio_safe reconfigures it
    ran = {}
    monkeypatch.setattr(server.socketio, "run", lambda app, **kw: ran.update(kw))

    def run():
        server.main()
        return ran

    run.work = work
    return run


def _refusal(start, capsys):
    with pytest.raises(SystemExit) as exit_info:
        start()
    assert exit_info.value.code == 2
    assert not start.work.exists()  # stopped before touching any file
    return capsys.readouterr().err


def test_it_serves_on_the_default_port(start):
    assert start()["port"] == server.DEFAULT_PORT


def test_the_port_can_be_chosen(start, monkeypatch):
    monkeypatch.setenv(server.PORT_ENV, "5123")
    assert start()["port"] == 5123


@pytest.mark.parametrize("value", ["abc", "0", "70000", "-1"])
def test_a_bad_port_is_refused(start, monkeypatch, capsys, value):
    monkeypatch.setenv(server.PORT_ENV, value)
    assert server.PORT_ENV in _refusal(start, capsys)


def test_a_missing_ffmpeg_is_refused(start, monkeypatch, capsys):
    monkeypatch.setattr(
        server.shutil, "which", lambda tool: None if tool == "ffprobe" else tool
    )
    assert "ffprobe not found on PATH" in _refusal(start, capsys)


def test_a_port_another_server_answers_on_is_refused(start, monkeypatch, capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        busy = other.getsockname()[1]
        monkeypatch.setenv(server.PORT_ENV, str(busy))
        monkeypatch.setattr(server, "_port_in_use", REAL_PORT_CHECK)
        assert f"Port {busy} is already in use" in _refusal(start, capsys)


@pytest.fixture
def opened(monkeypatch):
    """Records each page opened, instead of starting a browser."""
    pages = []
    monkeypatch.setattr(launch, "open_page", pages.append)
    return pages


@pytest.fixture
def waits(monkeypatch):
    """The pages main() would open once the server answers."""
    calls = []
    monkeypatch.setattr(launch, "open_when_ready", lambda url, ready: calls.append(url))
    return calls


@pytest.fixture
def launcher(monkeypatch):
    """Started by run_web.bat or the shortcut; no stem-remover running yet."""
    monkeypatch.setenv(launch.OPEN_ENV, "1")
    monkeypatch.setattr(launch, "serves_stem_remover", lambda port: False)


def _saved(start):
    return json.loads((start.work / "settings.json").read_text("utf-8"))


def test_a_plain_start_opens_nothing(start, waits, opened):
    assert start()["port"] == server.DEFAULT_PORT  # development servers stay there
    assert waits == [] and opened == []
    assert not (start.work / "settings.json").exists()


def test_the_launchers_pick_a_port_once_and_keep_it(start, launcher, waits):
    port = start()["port"]

    assert port in server.LAUNCH_PORTS
    assert _saved(start)["port"] == port
    assert start()["port"] == port  # the next launch: same origin, same storage


def test_the_launchers_open_the_app_on_their_port(start, launcher, waits):
    port = start()["port"]
    assert waits == [f"http://localhost:{port}"]


def test_the_ports_are_not_another_builds(start):
    """Another build of the program keeps 5000 and 20000-59999: sharing a port
    would share the page's browser storage (an origin)."""
    assert server.DEFAULT_PORT != 5000
    assert not set(server.LAUNCH_PORTS) & set(range(20000, 60000))


def test_a_port_another_program_took_is_replaced(
    start, launcher, waits, monkeypatch, capsys
):
    start.work.mkdir(parents=True)
    (start.work / "settings.json").write_text('{"port": 12345}')
    monkeypatch.setattr(server, "_port_in_use", lambda port: port == 12345)

    port = start()["port"]

    assert port != 12345 and _saved(start)["port"] == port
    assert "Port 12345 is taken" in capsys.readouterr().out


def test_the_environment_still_picks_the_port(start, launcher, waits, monkeypatch):
    monkeypatch.setenv(server.PORT_ENV, "5123")
    assert start()["port"] == 5123
    assert not (start.work / "settings.json").exists()


def test_debug_mode_opens_nothing(start, launcher, waits, monkeypatch):
    monkeypatch.setenv("STEM_REMOVER_DEBUG", "1")
    start()
    assert waits == []  # the reloader runs main() twice


@pytest.fixture
def told(monkeypatch):
    """What main() tells the launchers' splash window (launch._tell)."""
    lines = []
    monkeypatch.setattr(launch, "_tell", lambda line, last=False: lines.append(line))
    return lines


def test_the_splash_hears_each_stage(start, launcher, waits, told):
    start()
    assert told == ["stage device", "stage server"]  # "opening": open_when_ready


def test_the_splash_says_why_the_server_cannot_start(start, monkeypatch, told):
    monkeypatch.setattr(server.shutil, "which", lambda tool: None)
    with pytest.raises(SystemExit):
        start()
    assert told[-1].startswith('fail {"message": "ffmpeg and ffprobe not found')


def test_with_nothing_to_open_the_splash_goes(
    start, launcher, waits, told, monkeypatch
):
    monkeypatch.setenv("STEM_REMOVER_DEBUG", "1")
    start()
    assert told[-1] == "done 0.0"


def test_a_second_launch_opens_the_running_one(start, monkeypatch, opened, waits):
    start.work.mkdir(parents=True)
    (start.work / "settings.json").write_text('{"port": 12345}')
    monkeypatch.setenv(launch.OPEN_ENV, "1")
    monkeypatch.setattr(launch, "serves_stem_remover", lambda port: port == 12345)
    monkeypatch.setattr(server, "_port_in_use", lambda port: port == 12345)

    assert start() == {}  # not served again
    assert opened == ["http://localhost:12345"]
    assert [p.name for p in start.work.iterdir()] == ["settings.json"]


@pytest.mark.skipif(os.name != "posix", reason="Windows keeps AppData per user")
def test_the_work_dir_is_private_on_posix(tmp_path, monkeypatch):
    from stem_remover import paths

    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))

    folder = paths.make_private_work_dir()

    assert folder.stat().st_mode & 0o777 == 0o700
