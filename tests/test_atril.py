"""The Atril's door to the local network: its CA, pairing, guard and listener."""

import datetime
import ipaddress
import socket
import ssl
import time

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.verification import PolicyBuilder, Store, VerificationError
from werkzeug.test import Client

from stem_remover import stem_cache
from stem_remover.atril import certs, guard, listener, pairing

LAN_IP = "192.168.1.20"
TABLET = "192.168.1.31"
HOST = f"{LAN_IP}:46123"


@pytest.fixture(autouse=True)
def _fresh_pairing(monkeypatch):
    monkeypatch.setattr(pairing, "_pending", None)
    monkeypatch.setattr(pairing, "_failures", [])


# -- The CA ----------------------------------------------------------------------


def _ca():
    certs.ensure(LAN_IP)
    return certs._ca()


def _verify(leaf, ca_cert, name):
    verifier = PolicyBuilder().store(Store([ca_cert])).build_server_verifier(name)
    return verifier.verify(leaf, [])


def _leaf(ca_key, ca_cert, san):
    """A certificate the CA signs for any name, made by hand (as a thief of its
    key could): what the tablet would accept is up to the name constraints."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(datetime.UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(x509.Name([]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([san]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )


def test_the_server_certificate_verifies_for_this_computers_address():
    cert_path, key_path = certs.ensure(LAN_IP)
    _, ca_cert = certs._ca()
    leaf = x509.load_pem_x509_certificate(cert_path.read_bytes())

    _verify(leaf, ca_cert, x509.IPAddress(ipaddress.ip_address(LAN_IP)))
    assert key_path.exists() and certs.ca_cert_path().exists()


@pytest.mark.parametrize(
    "san",
    [
        x509.DNSName("example.com"),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("8.8.8.8")),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ],
)
def test_the_ca_cannot_vouch_for_any_public_site_even_with_its_key(san):
    ca_key, ca_cert = _ca()
    leaf = _leaf(ca_key, ca_cert, san)
    name = san if isinstance(san, x509.IPAddress) else x509.DNSName(san.value)

    with pytest.raises(VerificationError):
        _verify(leaf, ca_cert, name)


def test_the_ca_is_a_constrained_ca():
    _, ca_cert = _ca()
    constraints = ca_cert.extensions.get_extension_for_class(x509.NameConstraints)
    basic = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value

    assert constraints.critical
    assert basic.ca and basic.path_length == 0


def test_a_new_address_gets_a_new_certificate_from_the_same_ca():
    first = certs.server_cert_path()
    certs.ensure(LAN_IP)
    ca_before = certs.ca_cert_path().read_bytes()
    leaf_before = first.read_bytes()

    certs.ensure(LAN_IP)
    assert first.read_bytes() == leaf_before  # the same address: kept

    certs.ensure("10.0.0.7")
    leaf = x509.load_pem_x509_certificate(certs.server_cert_path().read_bytes())
    names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert names.get_values_for_type(x509.IPAddress) == [
        ipaddress.ip_address("10.0.0.7")
    ]
    assert certs.ca_cert_path().read_bytes() == ca_before  # nothing to install again


@pytest.mark.parametrize("ip", ["8.8.8.8", "127.0.0.1", "169.254.1.1", "nonsense"])
def test_no_certificate_is_made_for_an_address_that_is_not_private(ip):
    with pytest.raises(ValueError):
        certs.ensure(ip)


def test_the_fingerprint_is_the_one_android_shows():
    fingerprint = certs.ca_fingerprint()
    der = certs.ca_der()

    assert len(fingerprint.split(":")) == 32
    assert (
        fingerprint
        == x509.load_der_x509_certificate(der)
        .fingerprint(hashes.SHA256())
        .hex(":")
        .upper()
    )


# -- Pairing -----------------------------------------------------------------------


def test_a_pairing_code_works_once():
    code, _ = pairing.new_code()
    token = pairing.pair(code, "Android SM-X710")

    assert pairing.device_for(token) is not None
    with pytest.raises(pairing.PairingError):
        pairing.pair(code, "another")
    assert [d["name"] for d in pairing.devices()] == ["Android SM-X710"]


def test_a_new_code_replaces_the_one_before():
    old, _ = pairing.new_code()
    pairing.new_code()

    with pytest.raises(pairing.PairingError):
        pairing.pair(old, "x")


def test_a_pairing_code_expires(monkeypatch):
    code, seconds = pairing.new_code()
    now = time.monotonic()
    monkeypatch.setattr(pairing.time, "monotonic", lambda: now + seconds + 1)

    with pytest.raises(pairing.PairingError):
        pairing.pair(code, "x")


def test_after_many_wrong_codes_even_the_right_one_waits():
    code, _ = pairing.new_code()
    for _ in range(pairing.MAX_FAILURES):
        with pytest.raises(pairing.PairingError):
            pairing.pair("guess", "x")

    with pytest.raises(pairing.PairingError) as refused:
        pairing.pair(code, "x")
    assert refused.value.code == "atril_pair_busy"


def test_only_the_tokens_hash_is_kept_and_forgetting_revokes_it():
    code, _ = pairing.new_code()
    token = pairing.pair(code, "x")
    stored = pairing._devices_path().read_text(encoding="utf-8")
    device = pairing.devices()[0]["id"]

    assert token not in stored
    assert "token_sha256" not in str(pairing.devices())
    assert pairing.forget(device)
    assert pairing.device_for(token) is None
    assert not pairing.forget(device)


@pytest.mark.parametrize("token", [None, "", "x" * 500, "not-a-token"])
def test_a_bad_token_is_no_device(token):
    assert pairing.device_for(token) is None


def test_a_device_name_is_cleaned():
    code, _ = pairing.new_code()
    pairing.pair(code, "\x00<b>" + "y" * 200)

    name = pairing.devices()[0]["name"]
    assert "\x00" not in name and len(name) == pairing.NAME_MAX


# -- The guard ---------------------------------------------------------------------


def _inner(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [f"device={environ.get(guard.DEVICE)}".encode()]


class _LanClient(Client):
    """A client on the tablet: its address, and this listener's https origin."""

    def __init__(self, app, remote):
        super().__init__(app)
        self.remote = remote

    def open(self, *args, **kwargs):
        kwargs.setdefault("base_url", f"https://{HOST}")
        kwargs.setdefault("environ_base", {"REMOTE_ADDR": self.remote})
        return super().open(*args, **kwargs)


def _lan_client(app=None, remote=TABLET):
    return _LanClient(guard.AtrilGuard(app or _inner, HOST), remote)


def _paired_token():
    code, _ = pairing.new_code()
    return pairing.pair(code, "tablet")


def _with_cookie(client, token):
    client.set_cookie(guard.COOKIE, token, domain=LAN_IP, secure=True)
    return client


@pytest.mark.parametrize("remote", ["8.8.8.8", "127.0.0.1", "", "fe80::1"])
def test_the_guard_answers_only_private_addresses(remote):
    response = _lan_client(remote=remote).get("/atril/ca.crt")
    assert response.status_code == 403


def test_the_guard_refuses_another_host_name():
    response = _lan_client().get(
        "/atril/ca.crt", headers={"Host": "evil.example:46123"}
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", "/api/library"),
        ("GET", "/api/atril"),
        ("POST", "/api/atril"),
        ("POST", "/api/export"),
        ("POST", "/api/quit"),
        ("GET", "/"),
        ("GET", "/atril/otra"),
        ("POST", "/atril"),
        ("GET", "/static/../server.py"),
        ("PUT", "/socket.io/"),
        ("GET", "/socket.io/x"),
        ("GET", f"/api/library/{'y' + 'a' * 64}/analysis"),
        ("GET", f"/api/library/{'a' * 65}/cover"),
        ("POST", f"/api/library/{'y' + 'a' * 64}/cover/upload"),
        ("GET", f"/api/tabs/{'y' + 'a' * 64}"),
        ("POST", f"/api/tabs/{'y' + 'a' * 64}/settings"),
        ("GET", "/api/tabs/folder/file"),
    ],
)
def test_the_guard_lets_nothing_else_through_even_paired(method, path):
    client = _with_cookie(_lan_client(), _paired_token())
    assert client.open(path, method=method).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/atril",
        "/atril/bateria",
        "/atril/voces/",
        "/socket.io/",
        f"/api/library/{'y' + 'a' * 64}/cover",
        f"/api/tabs/{'y' + 'a' * 64}/file",
    ],
)
def test_the_tablet_pages_need_a_paired_device(path):
    assert _lan_client().get(path).status_code == 403
    assert _with_cookie(_lan_client(), "made-up").get(path).status_code == 403


def test_a_paired_device_gets_through_named():
    token = _paired_token()
    device = pairing.devices()[0]["id"]

    response = _with_cookie(_lan_client(), token).get("/atril/guitarra")
    assert response.status_code == 200
    assert response.get_data(as_text=True) == f"device={device}"


def test_once_the_atril_is_off_a_connection_still_open_gets_nothing():
    door = guard.AtrilGuard(_inner, HOST)
    client = _with_cookie(_LanClient(door, TABLET), _paired_token())
    assert client.get("/atril").status_code == 200

    door.closed = True
    assert client.get("/atril").status_code == 403
    assert client.get("/atril/ca.crt").status_code == 403


def test_what_an_unpaired_tablet_may_read():
    for path in (
        "/atril/ca.crt",
        "/atril/pair",
        "/static/css/styles.css",
        "/atril/manifest.webmanifest",
    ):
        assert _lan_client().get(path).status_code == 200, path


# -- The routes, through the real app ----------------------------------------------


@pytest.fixture
def lan(monkeypatch):
    """The real app behind the guard, as the tablet reaches it."""
    from stem_remover import server

    monkeypatch.setitem(server.app.config, "TESTING", True)
    return _lan_client(server.atril._wsgi_app)


def test_a_tablet_pairs_with_the_qr_codes_link_and_gets_in(lan):
    code, _ = pairing.new_code()

    paired = lan.get(f"/atril/pair?c={code}")
    cookie = paired.headers["Set-Cookie"]
    assert paired.status_code == 303 and paired.headers["Location"].endswith("/atril")
    assert cookie.startswith(f"{guard.COOKIE}=")
    for flag in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
        assert flag in cookie
    assert "Domain" not in cookie
    assert lan.get("/atril").status_code == 200  # the cookie came back
    assert lan.get(f"/atril/pair?c={code}").status_code == 403  # once only


def test_the_ca_certificate_is_served_as_android_installs_it(lan):
    response = lan.get("/atril/ca.crt")

    assert response.mimetype == "application/x-x509-ca-cert"
    assert (
        x509.load_der_x509_certificate(response.data).subject == certs._ca()[1].subject
    )


class _FakeListener:
    def __init__(self, running=True):
        self.running = running
        self.calls = []

    def status(self):
        url = f"https://{LAN_IP}:46123" if self.running else None
        return {
            "enabled": self.running,
            "running": self.running,
            "ip": LAN_IP if self.running else None,
            "port": 46123 if self.running else None,
            "url": url,
            "problem": None,
            "network": None,
        }

    def set_network(self, network):
        self.calls.append(("network", network))

    def set_enabled(self, on):
        self.calls.append(on)
        if on == "fail":
            raise listener.AtrilError("no", code="atril_no_lan")
        self.running = on


@pytest.fixture
def fake(monkeypatch):
    from stem_remover.atril import routes

    made = _FakeListener()
    monkeypatch.setattr(routes, "listener", made)
    monkeypatch.setattr(listener, "candidate_addresses", lambda: [LAN_IP])
    return made


def test_the_computer_turns_it_on_and_pairs(client, fake):
    status = client.get("/api/atril").get_json()
    assert status["running"] and status["devices"] == [] and not status["pairing"]
    assert len(status["ca_fingerprint"].split(":")) == 32

    assert client.post("/api/atril/pairing").get_json() == {
        "expires_in": pairing.PAIRING_SECONDS
    }
    qr = client.get("/api/atril/pairing.svg")
    assert qr.mimetype == "image/svg+xml" and b"<svg" in qr.data
    assert client.get("/api/atril").get_json()["pairing"]
    assert client.get("/api/atril/ca.svg").mimetype == "image/svg+xml"

    off = client.post("/api/atril", json={"enabled": False})
    assert off.status_code == 200 and fake.calls == [False]
    assert client.get("/api/atril/pairing.svg").status_code == 404  # the code went too


@pytest.mark.parametrize("body", [{}, {"enabled": 1}, {"enabled": True, "x": 1}, []])
def test_a_bad_switch_body_is_refused(client, fake, body):
    assert client.post("/api/atril", json=body).status_code == 400
    assert fake.calls == []


def test_no_pairing_while_off(client, fake):
    fake.running = False
    assert client.post("/api/atril/pairing").status_code == 409
    assert client.get("/api/atril/ca.svg").status_code == 409


def test_the_pair_link_is_for_the_local_network_only(client):
    code, _ = pairing.new_code()
    assert client.get(f"/atril/pair?c={code}").status_code == 404
    assert pairing.pending_code() == code  # not used up


def test_forgetting_a_device_from_the_computer(client, fake):
    _paired_token()
    device = pairing.devices()[0]["id"]

    assert client.post(f"/api/atril/devices/{device}/forget").get_json() == {
        "devices": []
    }
    assert client.post(f"/api/atril/devices/{device}/forget").status_code == 404


def test_the_status_says_when_the_tablets_paired_on_another_address(client, fake):
    """On 2026-11-30 DHCP moved the computer from .91 to .89: the tablet's shortcut,
    cookie and storage stayed with .91, and nothing on the computer said so."""
    assert client.get("/api/atril").get_json()["moved_from"] is None  # none paired

    code, _ = pairing.new_code()
    pairing.pair(code, "old", "192.168.68.91")
    status = client.get("/api/atril").get_json()
    assert status["moved_from"] == "192.168.68.91"
    assert [d["address"] for d in status["devices"]] == ["192.168.68.91"]

    code, _ = pairing.new_code()
    pairing.pair(code, "again", LAN_IP)  # scanned again here: nothing to say
    assert client.get("/api/atril").get_json()["moved_from"] is None


def test_a_device_paired_before_addresses_were_kept_is_no_alarm(client, fake):
    _paired_token()  # no address
    code, _ = pairing.new_code()
    pairing.pair(code, "bad", "8.8.8.8")  # not private: not kept either
    status = client.get("/api/atril").get_json()
    assert [d["address"] for d in status["devices"]] == [None, None]
    assert status["moved_from"] is None


def test_the_status_lists_this_computers_networks(client, fake):
    status = client.get("/api/atril").get_json()
    assert status["networks"] == [{"network": "192.168.1.0/24", "ip": LAN_IP}]
    assert status["network"] is None


def test_the_computer_picks_a_network(client, fake):
    answer = client.post("/api/atril/network", json={"network": "192.168.1.0/24"})
    assert answer.status_code == 200
    assert client.post("/api/atril/network", json={"network": None}).status_code == 200
    assert fake.calls == [("network", "192.168.1.0/24"), ("network", None)]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"network": "8.8.8.0/24"},  # not private
        {"network": "192.168.1.7/24"},  # an address, not a network
        {"network": "192.168.0.0/16"},  # not a /24
        {"network": "192.168.1.0/24", "x": 1},
        {"network": 3},
        [],
    ],
)
def test_a_bad_network_is_refused(client, fake, body):
    assert client.post("/api/atril/network", json=body).status_code == 400
    assert fake.calls == []


def test_the_controls_refuse_a_request_marked_as_from_the_network(client, fake):
    response = client.get("/api/atril", environ_base={guard.LAN: True})
    assert response.status_code == 404


# -- The listener ------------------------------------------------------------------


def test_it_is_off_unless_turned_on():
    assert not listener.enabled()


def test_the_port_is_picked_once_and_kept(monkeypatch):
    monkeypatch.delenv(listener.PORT_ENV, raising=False)
    first = listener.port()
    assert first in listener.PORTS and listener.port() == first

    monkeypatch.setenv(listener.PORT_ENV, "abc")
    with pytest.raises(listener.AtrilError):
        listener.port()


def test_no_private_address_no_listener(monkeypatch):
    monkeypatch.setattr(listener, "private_address", lambda: None)
    made = listener.Listener(_inner)

    with pytest.raises(listener.AtrilError) as failed:
        made.start()
    assert failed.value.code == "atril_no_lan"
    assert made.status()["problem"] == "atril_no_lan"
    made.stop()


def test_the_address_is_picked_on_the_network_chosen(monkeypatch):
    monkeypatch.setattr(
        listener, "candidate_addresses", lambda: ["172.20.0.5", "192.168.68.89"]
    )
    assert listener.private_address() == "172.20.0.5"  # automatic: the first
    stem_cache.save_setting(listener.NETWORK_SETTING, "192.168.68.0/24")
    assert listener.private_address() == "192.168.68.89"
    stem_cache.save_setting(listener.NETWORK_SETTING, "10.1.2.0/24")
    assert listener.private_address() is None  # not there now: not elsewhere either
    stem_cache.save_setting(listener.NETWORK_SETTING, "junk")
    assert listener.private_address() == "172.20.0.5"  # a bad setting is automatic


def test_no_address_on_the_network_chosen_says_so(monkeypatch):
    monkeypatch.setattr(listener, "candidate_addresses", lambda: ["192.168.68.89"])
    stem_cache.save_setting(listener.NETWORK_SETTING, "10.1.2.0/24")
    made = listener.Listener(_inner)
    with pytest.raises(listener.AtrilError) as failed:
        made.start()
    assert failed.value.code == "atril_no_network"
    assert made.status()["network"] == "10.1.2.0/24"
    made.stop()


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_real_https_listener_serves_behind_the_guard(monkeypatch):
    """On loopback, standing in for the private address (the CA can't name it,
    so the certificate is not checked here: the CA tests above do that)."""
    port = _free_port()
    monkeypatch.setenv(listener.PORT_ENV, str(port))
    monkeypatch.setattr(listener, "private_address", lambda: "127.0.0.1")
    monkeypatch.setattr(certs, "is_private_address", lambda ip: True)
    dropped = []
    made = listener.Listener(_inner, on_stop=lambda: dropped.append(True))
    made.set_enabled(True)
    try:
        status = made.status()
        assert status["running"] and status["url"] == f"https://127.0.0.1:{port}"
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with (
            socket.create_connection(("127.0.0.1", port), timeout=5) as raw,
            context.wrap_socket(raw) as tls,
        ):
            assert tls.version() in ("TLSv1.2", "TLSv1.3")
            tls.sendall(
                f"GET /atril HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode()
            )
            answer = b""
            while chunk := tls.recv(4096):
                answer += chunk
        assert answer.startswith(b"HTTP/1.1 403")  # not paired
    finally:
        made.set_enabled(False)
    assert not made.status()["running"] and not listener.enabled()
    assert dropped == [True]
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1).close()


def test_a_client_that_never_says_hello_stalls_nobody_else(monkeypatch):
    """A connection that opens and never starts TLS (a tablet dropping off the Wi-Fi
    mid-handshake) once froze the whole listener: the handshake ran in accept()."""
    port = _free_port()
    monkeypatch.setenv(listener.PORT_ENV, str(port))
    monkeypatch.setattr(listener, "private_address", lambda: "127.0.0.1")
    monkeypatch.setattr(listener, "HANDSHAKE_SECONDS", 1.0)
    monkeypatch.setattr(certs, "is_private_address", lambda ip: True)
    made = listener.Listener(_inner)
    made.set_enabled(True)
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as mute:
            time.sleep(0.2)  # accepted, and waiting for its hello
            started = time.monotonic()
            with (
                socket.create_connection(("127.0.0.1", port), timeout=3) as raw,
                context.wrap_socket(raw) as tls,
            ):
                assert tls.version() in ("TLSv1.2", "TLSv1.3")
            assert time.monotonic() - started < 0.9  # not after the mute one's time
            assert mute.recv(1) == b""  # and the mute one is let go after its time
            assert time.monotonic() - started < 4
    finally:
        made.set_enabled(False)


@pytest.mark.parametrize(
    "host",
    ["pc", "Mac-mini-de-Ana.local", "runner-" + "x" * 80 + ".local", "ñandú-" * 20],
)
def test_the_ca_names_any_computer_within_a_common_names_64_bytes(host):
    # A CI Mac's hostname was 68 characters: the CA could not be made (the Atril
    # did not start).
    name = certs.ca_common_name(host)
    assert len(name.encode("utf-8")) <= 64
    assert name.startswith("unMIX Atril local CA (") and name.endswith(")")
    x509.NameAttribute(x509.NameOID.COMMON_NAME, name)  # cryptography accepts it


def test_a_long_hostname_still_makes_a_ca(monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "runner-" + "x" * 80)
    _, ca_cert = certs._make_ca()
    assert ca_cert.subject.rfc4514_string()
