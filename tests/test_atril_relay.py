"""The Atril's relay: tablets' commands to the computer's page, its state back."""

import time

import pytest

from stem_remover import server
from stem_remover.atril import guard, relay

NS = relay.NAMESPACE
KEY = "y" + "a" * 64


@pytest.fixture
def fresh(monkeypatch):
    """A namespace of its own per test (its hosts, tablets and last state)."""
    made = relay.AtrilNamespace()
    made.socketio = server.socketio
    server.socketio.server.namespace_handlers[NS] = made
    yield made
    server.socketio.server.namespace_handlers[NS] = server.atril_relay


def _join(role):
    client = server.socketio.test_client(server.app, namespace=NS, auth={"role": role})
    assert client.is_connected(NS)
    return client


def _events(client, name):
    return [e["args"][0] for e in client.get_received(NS) if e["name"] == name]


def _command(tablet, name, args=None):
    return tablet.emit(
        "command", {"name": name, "args": args or {}}, namespace=NS, callback=True
    )


def test_a_tablets_command_reaches_the_page(fresh):
    host, tablet = _join("host"), _join("tablet")
    host.get_received(NS)

    assert _command(tablet, "seek", {"seconds": 42}) == {"ok": True}
    assert _events(host, "command") == [{"name": "seek", "args": {"seconds": 42.0}}]


def test_without_the_page_nothing_goes(fresh):
    tablet = _join("tablet")
    assert _events(tablet, "host") == [{"present": False}]
    assert _command(tablet, "toggle") == {"ok": False, "code": "atril_no_host"}


@pytest.mark.parametrize(
    "name, args",
    [
        ("quit", {}),
        ("export", {}),
        ("__proto__", {}),
        ("seek", {"seconds": -1}),
        ("seek", {"seconds": "10"}),
        ("seek", {}),
        ("gain", {"stem": "drums", "db": 99}),
        ("gain", {"stem": "kazoo", "db": 0}),
        ("tempo", {"value": 100.5}),
        ("tempo", {"value": 500}),
        ("semitones", {"value": True}),
        ("listen", {"key": "../../etc"}),
        ("playlist_add", {"keys": []}),
        ("playlist_load", {"name": "x" * 61}),
        ("practice", {"stems": ["other"]}),
        ("click_note", {"note": "thirtysecond"}),
        ("click_note", {"note": "eighth", "mod": "swing"}),
        ("toggle", {"extra": 1}),
    ],
)
def test_a_bad_command_never_reaches_the_page(fresh, name, args):
    host, tablet = _join("host"), _join("tablet")
    host.get_received(NS)

    answer = _command(tablet, name, args)
    assert answer["ok"] is False and answer["code"] == "atril_bad_command"
    assert _events(host, "command") == []


@pytest.mark.parametrize(
    "data", [None, [], "toggle", {"name": "toggle", "args": [], "x": 1}]
)
def test_a_malformed_command_is_refused(fresh, data):
    _join("host")
    tablet = _join("tablet")
    answer = tablet.emit("command", data, namespace=NS, callback=True)
    assert answer["ok"] is False


def test_every_command_takes_its_arguments():
    examples = {
        "seek": {"seconds": 1.5},
        "skip": {"seconds": -10},
        "listen": {"key": KEY},
        "playlist_play": {"index": 0},
        "playlist_add": {"keys": [KEY], "index": None},
        "playlist_remove": {"index": 3},
        "playlist_move": {"source": 0, "target": 2},
        "playlist_load": {"name": "Ensayo"},
        "gain": {"stem": "guitar_l", "db": -6},
        "mute": {"stem": "bass", "on": True},
        "solo": {"stem": None},
        "semitones": {"value": -2},
        "tempo": {"value": 85},
        "click": {"on": True},
        "count_in": {"on": False},
        "click_db": {"db": -3.5},
        "master": {"db": 4},
        "loop": {"on": True},
        "practice": {"stems": ["guitar", "vocals"]},
        "click_note": {"note": "eighth", "mod": "triplet"},
    }
    for name in relay.COMMANDS:
        checked = relay.check_command({"name": name, "args": examples.get(name, {})})
        assert checked["name"] == name


def test_the_page_cannot_send_commands(fresh):
    host = _join("host")
    answer = host.emit(
        "command", {"name": "toggle", "args": {}}, namespace=NS, callback=True
    )
    assert answer == {"ok": False, "code": "atril_not_tablet"}


def test_the_pages_state_reaches_every_tablet_and_one_arriving_later(fresh):
    host = _join("host")
    early = _join("tablet")
    host.emit("library", [{"key": KEY, "title": "Song"}], namespace=NS)
    host.emit("state", {"v": 1, "playing": True}, namespace=NS)
    host.emit("song", {"v": 1, "key": KEY, "loaded": False}, namespace=NS)

    got = early.get_received(NS)
    assert [e["args"][0] for e in got if e["name"] == "state"] == [
        {"v": 1, "playing": True}
    ]
    assert [e["args"][0] for e in got if e["name"] == "song"] == [
        {"v": 1, "key": KEY, "loaded": False}
    ]
    late = _join("tablet")
    received = late.get_received(NS)
    assert sorted(e["name"] for e in received) == ["host", "library", "song", "state"]


def test_the_page_hears_how_many_tablets_listen(fresh):
    host = _join("host")
    assert _events(host, "role")[-1] == {"active": True, "tablets": 0}

    tablet = _join("tablet")
    assert _events(host, "role")[-1] == {"active": True, "tablets": 1}
    tablet.disconnect(namespace=NS)
    assert _events(host, "role")[-1] == {"active": True, "tablets": 0}


def test_the_page_opened_last_is_the_engine(fresh):
    first = _join("host")
    second = _join("host")
    tablet = _join("tablet")
    assert _events(first, "role")[-1]["active"] is False
    assert _events(second, "role")[-1]["active"] is True

    first.emit("state", {"from": "first"}, namespace=NS)
    second.emit("state", {"from": "second"}, namespace=NS)
    assert _events(tablet, "state") == [{"from": "second"}]

    _command(tablet, "toggle")
    assert _events(first, "command") == [] and len(_events(second, "command")) == 1

    second.disconnect(namespace=NS)  # the other page takes over
    assert _events(first, "role")[-1]["active"] is True
    _command(tablet, "toggle")
    assert len(_events(first, "command")) == 1


def test_a_tablet_cannot_send_state(fresh):
    _join("host")
    tablet = _join("tablet")
    other = _join("tablet")
    tablet.emit("state", {"fake": True}, namespace=NS)
    tablet.emit("library", [], namespace=NS)
    tablet.emit("song", {"v": 1}, namespace=NS)

    assert _events(other, "state") == [] and _events(other, "library") == []
    assert _events(other, "song") == []


def test_an_oversized_state_or_song_is_dropped(fresh):
    host = _join("host")
    tablet = _join("tablet")
    host.emit("state", {"pad": "x" * relay.STATE_MAX_BYTES}, namespace=NS)
    host.emit("song", {"pad": "x" * relay.SONG_MAX_BYTES}, namespace=NS)

    assert _events(tablet, "state") == [] and _events(tablet, "song") == []


def test_turning_the_atril_off_drops_the_network_tablets_only(fresh, monkeypatch):
    network = _join("tablet")
    network_sid = next(iter(fresh._tablets))
    _join("tablet")  # on loopback: stays
    fresh._network.add(network_sid)
    gone = []
    monkeypatch.setattr(
        server.socketio.server,
        "disconnect",
        lambda sid, namespace=None: gone.append((sid, namespace)),
    )

    assert fresh.drop_network_tablets() == 1
    assert gone == [(network_sid, NS)]
    assert network.is_connected(NS)  # the fake disconnect only recorded it


def test_the_clock_answers_the_servers_time(fresh):
    tablet = _join("tablet")
    before = time.time() * 1000
    answer = tablet.emit("clock", namespace=NS, callback=True)

    assert before - 1 <= answer["server"] <= time.time() * 1000 + 1


def test_a_loopback_connection_must_say_its_role(fresh):
    for auth in (None, {}, {"role": "admin"}):
        client = server.socketio.test_client(server.app, namespace=NS, auth=auth)
        assert not client.is_connected(NS)


def _role_for(environ, auth):
    with server.app.test_request_context(environ_base=environ):
        return relay.AtrilNamespace()._role(auth)


def test_from_the_network_only_a_paired_tablet_connects():
    assert (
        _role_for({guard.LAN: True, guard.DEVICE: "abc"}, {"role": "host"}) == "tablet"
    )
    assert _role_for({guard.LAN: True, guard.DEVICE: None}, {"role": "tablet"}) is None
    assert _role_for({}, {"role": "host"}) == "host"


def test_a_tablet_gets_no_place_on_the_pages_own_namespace():
    with server.app.test_request_context(environ_base={guard.LAN: True}):
        assert server._page_connected() is False


def _free_port():
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# The certificate is checked by tests/test_atril.py: the CA can't name loopback.
@pytest.mark.filterwarnings("ignore::urllib3.exceptions.InsecureRequestWarning")
def test_a_paired_tablet_drives_the_page_over_https_end_to_end(fresh, monkeypatch):
    """Real clients: the page on a plain loopback server, the tablet through the
    real listener (TLS, the guard, Socket.IO polling) on loopback, standing in
    for the private address. Times the round trip of a command."""
    import threading

    import requests
    import socketio as sio_client
    from werkzeug.serving import make_server

    from stem_remover.atril import certs, listener, pairing

    # Flask-SocketIO's test client swaps how the server sends packets (and drops
    # those for real clients): back to the real ones for this test.
    for name in ("_send_packet", "_send_eio_packet"):
        if name in vars(server.socketio.server):
            monkeypatch.delattr(server.socketio.server, name)
    port, page_port = _free_port(), _free_port()
    monkeypatch.setenv(listener.PORT_ENV, str(port))
    monkeypatch.setattr(listener, "private_address", lambda: "127.0.0.1")
    monkeypatch.setattr(certs, "is_private_address", lambda ip: True)
    monkeypatch.setattr(pairing, "_pending", None)
    code, _ = pairing.new_code()
    token = pairing.pair(code, "tablet")
    serving = listener.Listener(server.atril._wsgi_app)
    serving.start()
    page_server = make_server(
        "127.0.0.1", page_port, server.atril._wsgi_app, threaded=True
    )
    threading.Thread(target=page_server.serve_forever, daemon=True).start()

    commands = []
    got = threading.Event()
    page = sio_client.Client(reconnection=False)

    @page.on("command", namespace=NS)
    def _command_arrived(data):
        commands.append(data)
        got.set()

    # Like a browser, the cookie goes with every request (connect's headers go
    # with the first one only).
    session = requests.Session()
    session.verify = False
    session.cookies.set(guard.COOKIE, token, domain="127.0.0.1", secure=True)
    tablet = sio_client.Client(
        http_session=session, ssl_verify=False, reconnection=False
    )
    stranger = sio_client.Client(ssl_verify=False, reconnection=False)
    url = f"https://127.0.0.1:{port}"
    try:
        page.connect(
            f"http://127.0.0.1:{page_port}",
            namespaces=[NS],
            transports=["polling"],
            auth={"role": "host"},
            wait_timeout=10,
        )
        tablet.connect(url, namespaces=[NS], transports=["polling"], wait_timeout=10)
        started = time.perf_counter()
        answer = tablet.call(
            "command", {"name": "toggle", "args": {}}, namespace=NS, timeout=10
        )
        assert answer == {"ok": True}
        assert got.wait(5)
        took = time.perf_counter() - started
        assert commands == [{"name": "toggle", "args": {}}]
        assert took < 2, f"a command took {took * 1000:.0f} ms over loopback"
        clock = tablet.call("clock", namespace=NS, timeout=10)
        assert abs(clock["server"] - time.time() * 1000) < 2000

        with pytest.raises(sio_client.exceptions.ConnectionError):  # not paired
            stranger.connect(
                url, namespaces=[NS], transports=["polling"], wait_timeout=5
            )
    finally:
        for client in (tablet, page, stranger):
            client.disconnect()
        serving.stop()
        page_server.shutdown()
