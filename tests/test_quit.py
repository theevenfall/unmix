"""/api/quit: the page's power button cancels the jobs and ends the server."""

import threading

import pytest

from stem_remover import jobstore, launch, paths, server


@pytest.fixture
def client(client, monkeypatch):
    monkeypatch.setattr(server, "QUIT_DELAY_S", 0)
    return client


def test_quit_cancels_the_jobs_and_ends_the_process(client, monkeypatch):
    exited = threading.Event()
    monkeypatch.setattr(server, "_exit_process", exited.set)
    running = {"status": "running", "cancel": threading.Event()}
    done = {"status": "done", "cancel": threading.Event()}
    jobstore.jobs.update({"a": running, "b": done})

    def stops():  # the job notices its cancel and stops
        running["cancel"].wait(5)
        running["status"] = "cancelled"

    threading.Thread(target=stops, daemon=True).start()
    response = client.post("/api/quit")

    assert response.status_code == 200 and response.get_json() == {"quitting": True}
    assert running["cancel"].is_set() and not done["cancel"].is_set()
    assert exited.wait(5)


def test_quit_does_not_wait_forever_for_a_job(client, monkeypatch):
    exited = threading.Event()
    monkeypatch.setattr(server, "_exit_process", exited.set)
    monkeypatch.setattr(server, "QUIT_WAIT_S", 0.2)
    jobstore.jobs["stuck"] = {"status": "running", "cancel": threading.Event()}

    client.post("/api/quit")

    assert exited.wait(5)


def test_quit_needs_the_pages_own_header():
    response = server.app.test_client().post("/api/quit")

    assert response.status_code == 403


def test_quit_closes_the_pages_window_by_its_title(client, monkeypatch):
    closed, exited = [], threading.Event()
    monkeypatch.setattr(server, "_close_window", closed.append)
    monkeypatch.setattr(server, "_exit_process", exited.set)

    client.post("/api/quit", json={"window": "0123456789abcdef"})

    assert exited.wait(5)
    assert closed == [f"{paths.APP_TITLE} · 0123456789abcdef"]


def test_quit_ignores_a_window_title_that_is_not_its_own(client, monkeypatch):
    closed, exited = [], threading.Event()
    monkeypatch.setattr(server, "_close_window", closed.append)
    monkeypatch.setattr(server, "_exit_process", exited.set)

    client.post("/api/quit", json={"window": "Program Manager"})

    assert exited.wait(5)
    assert closed == []


# --- No page left ------------------------------------------------------------


def _pages(monkeypatch, open_now, ever):
    monkeypatch.setattr(server, "_pages", {"open": open_now, "ever": ever})
    monkeypatch.setattr(server, "PAGE_GONE_TICKS", 3)
    monkeypatch.setattr(server, "FIRST_PAGE_TICKS", 6)
    quits = []
    monkeypatch.setattr(server, "_quit_soon", lambda window=None: quits.append(True))
    return quits


def test_the_server_ends_once_no_page_is_left(client, monkeypatch):
    quits = _pages(monkeypatch, 0, True)
    running = {"status": "running", "cancel": threading.Event()}
    jobstore.jobs["a"] = running

    server._watch_pages(ticks=10, tick_s=0)

    assert quits == [True] and running["cancel"].is_set()


def test_a_page_open_keeps_the_server(client, monkeypatch):
    quits = _pages(monkeypatch, 1, True)
    server._watch_pages(ticks=20, tick_s=0)
    assert quits == []


def test_the_first_page_gets_longer_to_come(client, monkeypatch):
    quits = _pages(monkeypatch, 0, False)
    server._watch_pages(ticks=5, tick_s=0)  # under FIRST_PAGE_TICKS
    assert quits == []
    server._watch_pages(ticks=6, tick_s=0)
    assert quits == [True]


def test_pages_are_counted_as_they_connect_and_leave(monkeypatch):
    monkeypatch.setattr(server, "_pages", {"open": 0, "ever": False})
    with server.app.test_request_context():  # as Socket.IO runs them: in a request
        server._page_connected()
        server._page_connected()
        server._page_left()
        assert server._pages == {"open": 1, "ever": True}
        server._page_left()
        server._page_left()  # never below none
        assert server._pages["open"] == 0


# --- A server left behind -----------------------------------------------------


def test_a_free_port_or_a_live_server_is_left_alone(monkeypatch):
    from stem_remover import launch

    killed = []
    monkeypatch.setattr(launch.os, "kill", lambda *a: killed.append(a))
    monkeypatch.setattr(launch, "_port_taken", lambda port: False)
    assert launch.end_stale_server(5999) is False
    monkeypatch.setattr(launch, "_port_taken", lambda port: True)
    monkeypatch.setattr(launch, "serves_stem_remover", lambda port, timeout=0: True)
    assert launch.end_stale_server(5999) is False
    assert killed == []


def test_a_hung_server_of_ours_is_ended(monkeypatch, tmp_path):
    from stem_remover import launch

    monkeypatch.setattr(launch, "_pid_path", lambda: tmp_path / "server.pid")
    killed = []
    taken = iter([True] + [False] * 60)
    monkeypatch.setattr(launch, "_port_taken", lambda port: next(taken))
    monkeypatch.setattr(launch, "serves_stem_remover", lambda port, timeout=0: False)
    monkeypatch.setattr(launch.os, "kill", lambda pid, sig: killed.append(pid))
    assert launch.end_stale_server(5999) is False  # no pid file: not ours to end
    taken = iter([True] + [False] * 60)
    (tmp_path / "server.pid").write_text(
        '{"pid": 4242, "port": 5998}', encoding="utf-8"
    )
    assert launch.end_stale_server(5999) is False  # another port: not that one
    taken = iter([True] + [False] * 60)
    launch.write_pid(5999)  # this very process: never itself
    assert launch.end_stale_server(5999) is False
    taken = iter([True] + [False] * 60)
    (tmp_path / "server.pid").write_text(
        '{"pid": 4242, "port": 5999}', encoding="utf-8"
    )
    assert launch.end_stale_server(5999) is True
    assert killed == [4242]


def test_logging_without_a_console_goes_to_the_file_only(monkeypatch, tmp_path):
    import logging

    from stem_remover import logs

    monkeypatch.setattr(logs.sys, "stderr", None)
    monkeypatch.setattr(logs, "log_file", lambda: tmp_path / "logs" / "x.log")
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        logs.setup()
        added = [h for h in root.handlers if h not in before]
        assert len(added) == 1 and added[0].__class__.__name__ == "RotatingFileHandler"
    finally:
        for h in root.handlers[:]:
            if h not in before:
                root.removeHandler(h)
                h.close()


def test_a_socket_connecting_and_leaving_is_a_page(monkeypatch):
    monkeypatch.setattr(server, "_pages", {"open": 0, "ever": False})
    page = server.socketio.test_client(server.app)
    assert page.is_connected() and server._pages == {"open": 1, "ever": True}
    page.disconnect()
    assert server._pages == {"open": 0, "ever": True}


def test_the_pid_file_goes_with_the_server(monkeypatch, tmp_path):
    """Left behind, it could name a PID Windows later gives another program,
    which a launcher would then end as a hung server."""
    monkeypatch.setattr(launch, "_pid_path", lambda: tmp_path / "server.pid")
    monkeypatch.setattr(launch.atexit, "register", lambda *a: None)
    launch.write_pid(5999)
    assert (tmp_path / "server.pid").exists()

    launch.remove_pid()

    assert not (tmp_path / "server.pid").exists()
    (tmp_path / "server.pid").write_text(
        '{"pid": 4242, "port": 5999}', encoding="utf-8"
    )
    launch.remove_pid()  # another process's: left alone
    assert (tmp_path / "server.pid").exists()
