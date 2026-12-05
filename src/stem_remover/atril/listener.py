"""The Atril's HTTPS listener on this computer's private address.

Off unless the user turns it on (settings.json `atril`). It binds the private
address the computer reaches the network through (never 0.0.0.0) and serves the
same app as the loopback listener, behind AtrilGuard. The address is checked
every WATCH_SECONDS: when it changes (another network, a new DHCP lease), the
listener moves to the new one with a certificate made for it.

The loopback listener is left as it is: the computer's page keeps its origin
(http://localhost:port), and with it its browser storage.
"""

import ipaddress
import logging
import os
import random
import socket
import threading

from werkzeug.serving import ThreadedWSGIServer

from .. import stem_cache
from . import certs
from .guard import AtrilGuard

log = logging.getLogger(__name__)

ENABLED_SETTING = "atril"
# The network to serve on ("192.168.68.0/24"), or absent: automatic.
NETWORK_SETTING = "atril_network"
PORT_SETTING = "atril_port"
PORT_ENV = "STEM_REMOVER_ATRIL_PORT"
# Picked once at random and kept, like the launchers' port: the tablet's bookmark
# and home-screen shortcut name it. Not another build's range (47100-47199): the
# tablet's storage and pairing belong to the origin, port included.
PORTS = range(46100, 46200)
WATCH_SECONDS = 30.0
# A client gets this long to finish its TLS handshake, in its own thread. Werkzeug's
# own TLS listener shakes hands inside accept(), with no time limit: one connection
# that never said hello (a tablet dropping off the Wi-Fi mid-handshake) froze the
# whole Atril, pages half loaded and no Socket.IO, until it closed (2026-11-30).
HANDSHAKE_SECONDS = 10.0


class AtrilError(Exception):
    def __init__(self, message, *, code):
        super().__init__(message)
        self.code = code


def candidate_addresses():
    """This computer's private IPv4 addresses, the route to the outside's first
    (a UDP connect sends nothing), then those the host name resolves to (every
    adapter's on Windows: Wi-Fi, Ethernet, a VPN's, Hyper-V's...)."""
    found = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # TEST-NET-1: never sent anywhere
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        infos = []
    found.extend(info[4][0] for info in infos)
    unique = []
    for ip in found:
        if ip not in unique and certs.is_private_address(ip):
            unique.append(ip)
    return unique


def network_of(ip):
    """The /24 an address is on ("192.168.68.0/24"): what the preferences keep
    when a network is picked, never the address, which DHCP may change."""
    return str(ipaddress.IPv4Network(f"{ip}/24", strict=False))


def clean_network(value):
    """A network the preferences may keep: a private /24 written exactly so, or
    None for "automatic". Raises AtrilError for anything else."""
    if value is None:
        return None
    try:
        network = (
            ipaddress.IPv4Network(value, strict=True)
            if isinstance(value, str)
            else None
        )
    except ValueError:
        network = None
    if (
        network is None
        or network.prefixlen != 24
        or str(network) != value
        or not certs.is_private_address(network.network_address)
    ):
        raise AtrilError(
            f"{value!r} is not a private /24 network.", code="atril_network_bad"
        )
    return value


def chosen_network():
    """The network picked in the preferences, or None (automatic)."""
    try:
        return clean_network(stem_cache.read_setting(NETWORK_SETTING))
    except AtrilError:
        return None


def private_address():
    """The private IPv4 address to serve on, or None: on the network picked in
    the preferences, else the first candidate."""
    candidates = candidate_addresses()
    network = chosen_network()
    if network is not None:
        candidates = [ip for ip in candidates if network_of(ip) == network]
    return candidates[0] if candidates else None


def _free(ip, port):
    """Whether nothing answers on ip:port. A bind would not tell: Windows lets a
    second server bind a port another one listens on (SO_REUSEADDR)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((ip, port)) != 0


def port():
    """The listener's port: STEM_REMOVER_ATRIL_PORT, the kept one, or a new one."""
    raw = os.environ.get(PORT_ENV, "").strip()
    if raw:
        if not raw.isdigit() or not 1 <= int(raw) <= 65535:
            raise AtrilError(
                f"{PORT_ENV}={raw!r} is not a port number.", code="atril_port_bad"
            )
        return int(raw)
    saved = stem_cache.read_setting(PORT_SETTING)
    if type(saved) is int and saved in PORTS:
        return saved
    chosen = random.choice(PORTS)
    stem_cache.save_setting(PORT_SETTING, chosen)
    return chosen


def enabled():
    return stem_cache.read_setting(ENABLED_SETTING) is True


class _TlsServer(ThreadedWSGIServer):
    """Werkzeug's threaded server with the TLS handshake moved out of accept():
    each connection shakes hands in its own thread, within HANDSHAKE_SECONDS."""

    def __init__(self, host, port, app, context):
        super().__init__(host, port, app)
        self.socket = context.wrap_socket(
            self.socket, server_side=True, do_handshake_on_connect=False
        )
        self.ssl_context = context  # Werkzeug reads it: url_scheme https, SSL errors

    def finish_request(self, request, client_address):
        try:
            request.settimeout(HANDSHAKE_SECONDS)
            request.do_handshake()
            request.settimeout(None)  # as Werkzeug's own: no limit once talking
        except (OSError, ValueError) as e:  # ssl.SSLError and timeouts are OSErrors
            log.debug("Atril: no TLS handshake from %s: %s", client_address[0], e)
            return  # the connection is closed by shutdown_request
        super().finish_request(request, client_address)


class Listener:
    """Starts, stops and moves the local-network server. One per process."""

    def __init__(self, wsgi_app, on_stop=None):
        self._wsgi_app = wsgi_app
        # Called when the listener stops: the relay drops the tablets connected through it.
        self.on_stop = on_stop
        self._lock = threading.Lock()
        self._server = None
        self._guard = None
        self._thread = None
        self._address = None  # (ip, port) served
        self._problem = None  # code of the last failure
        self._watcher = None
        self._stop_watch = threading.Event()

    def status(self):
        with self._lock:
            ip, served_port = self._address or (None, None)
            return {
                "enabled": enabled(),
                "running": self._server is not None,
                "ip": ip,
                "port": served_port,
                "url": f"https://{ip}:{served_port}" if ip else None,
                "problem": self._problem,
                "network": chosen_network(),
            }

    def set_network(self, network):
        """Keep the network to serve on (None: automatic) and move there now if
        the Atril is on. Raises AtrilError."""
        stem_cache.save_setting(NETWORK_SETTING, clean_network(network))
        if enabled():
            self.start()

    def set_enabled(self, on):
        stem_cache.save_setting(ENABLED_SETTING, True if on else None)
        if on:
            self.start()
        else:
            self.stop()

    def start(self):
        """Serve on the current private address. Raises AtrilError; the watch
        tries again later either way (no network yet at login, say)."""
        try:
            with self._lock:
                self._start_locked()
        finally:
            self._watch()

    def _start_locked(self):
        self._stop_locked()
        ip = private_address()
        if ip is None and chosen_network() is not None:
            self._problem = "atril_no_network"
            raise AtrilError(
                f"This computer has no address on {chosen_network()} now.",
                code="atril_no_network",
            )
        if ip is None:
            self._problem = "atril_no_lan"
            raise AtrilError(
                "This computer has no private network address (is it on a local network?).",
                code="atril_no_lan",
            )
        try:
            chosen = port()
        except AtrilError as e:
            self._problem = e.code
            raise
        if not _free(ip, chosen):
            self._problem = "atril_port_busy"
            raise AtrilError(
                f"Port {chosen} is in use on {ip}.", code="atril_port_busy"
            )
        try:
            context = certs.ssl_context(ip)
            guard = AtrilGuard(self._wsgi_app, f"{ip}:{chosen}")
            server = _TlsServer(ip, chosen, guard, context)
        except (OSError, ValueError) as e:
            self._problem = "atril_failed"
            log.exception("The Atril listener could not start on %s:%s", ip, chosen)
            raise AtrilError(
                f"The Atril could not start: {e}", code="atril_failed"
            ) from e
        thread = threading.Thread(
            target=server.serve_forever, name="atril-https", daemon=True
        )
        thread.start()
        self._server, self._thread, self._guard = server, thread, guard
        self._address, self._problem = (ip, chosen), None
        log.info("Atril listening on https://%s:%s", ip, chosen)

    def stop(self):
        self._stop_watch.set()
        with self._lock:
            self._stop_locked()
            self._problem = None

    def _stop_locked(self):
        """Stop serving: no new connection, nothing more on those still open (the
        guard closes), and the tablets connected through it are dropped."""
        server, self._server = self._server, None
        guard, self._guard = self._guard, None
        self._address = None
        if guard is not None:
            guard.closed = True
        if server is not None:
            server.shutdown()
            server.server_close()
            if self.on_stop is not None:
                try:
                    self.on_stop()
                except Exception:
                    log.exception("Dropping the Atril's tablets failed")
            log.info("Atril stopped")

    def _watch(self):
        if self._watcher is not None and self._watcher.is_alive():
            return
        self._stop_watch.clear()
        self._watcher = threading.Thread(
            target=self._follow_address, name="atril-watch", daemon=True
        )
        self._watcher.start()

    def _follow_address(self):
        """Move to the new address when the computer's changes; start again
        after a failure (no network yet at login, say)."""
        while not self._stop_watch.wait(WATCH_SECONDS):
            if not enabled():
                continue
            ip = private_address()
            with self._lock:
                served = self._address[0] if self._address else None
                if ip is None or ip == served:
                    continue
                log.info(
                    "The private address is now %s (was %s): moving the Atril",
                    ip,
                    served,
                )
                try:
                    self._start_locked()
                except (
                    AtrilError
                ) as e:  # status() tells the page; tried again next round
                    log.warning("The Atril did not move: %s", e)
