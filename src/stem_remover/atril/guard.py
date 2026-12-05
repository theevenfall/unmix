"""The door of the Atril's listener on the local network.

The loopback listener trusts this computer (LoopbackHostGuard, CSRF). This one
faces the local network, so every request must:

- come from a private address (certs.PRIVATE_NETWORKS),
- name this listener in its Host (against DNS rebinding, like the loopback guard),
- ask for a route on the allowlist below: the tablet's pages and what they read,
  never exports, deletes, downloads, separations, settings or quitting,
- and, but for the few routes a tablet needs before it is paired, carry a paired
  device's cookie (pairing.py).

The device id goes on to Flask in environ[DEVICE]; environ[LAN] marks the request
as one from this listener. Neither can be sent by a client (headers become HTTP_*).
"""

import ipaddress
import re
from http.cookies import CookieError, SimpleCookie

from . import certs, pairing

COOKIE = "__Host-atril"  # __Host-: Secure, Path=/, no Domain, enforced by the browser
COOKIE_MAX_AGE = 400 * 24 * 3600  # Chrome's cap

LAN = "stem_remover.atril.lan"
DEVICE = "stem_remover.atril.device"

_READ = frozenset({"GET", "HEAD"})

# (methods, path pattern, needs a paired device). Patterns match the whole path.
ROUTES = (
    (_READ, r"/atril/ca\.crt", False),  # the CA to install, before anything else
    (_READ, r"/atril/pair", False),  # the QR code's link: pairs the device
    (_READ, r"/static/[A-Za-z0-9_./-]+", False),  # the app's own files, no user data
    (_READ, r"/favicon\.ico", False),
    # The home-screen shortcut's manifest: Chrome fetches it without cookies.
    (_READ, r"/atril/manifest\.webmanifest", False),
    (_READ, r"/atril(?:/(?:guitarra|bajo|bateria|voces))?/?", True),
    (_READ, r"/api/library/[fy][0-9a-f]{64}/cover", True),  # the songs' covers
    (_READ, r"/api/tabs/[fy][0-9a-f]{64}/file", True),  # a song's Guitar Pro file
    # Socket.IO: polling reads and writes, and the websocket upgrade. The server
    # takes a tablet's connection on the /atril namespace only (atril/relay.py).
    (frozenset({"GET", "POST"}), r"/socket\.io/", True),
)
_COMPILED = tuple(
    (methods, re.compile(path), paired) for methods, path, paired in ROUTES
)


def _route(method, path):
    """(allowed, needs a device) for this request."""
    if ".." in path:
        return False, True
    for methods, pattern, paired in _COMPILED:
        if method in methods and pattern.fullmatch(path):
            return True, paired
    return False, True


def device_token(environ):
    raw = environ.get("HTTP_COOKIE", "")
    try:
        morsel = SimpleCookie(raw).get(COOKIE)
    except CookieError:
        return None
    return morsel.value if morsel else None


def _private_client(environ):
    try:
        address = ipaddress.ip_address(environ.get("REMOTE_ADDR", ""))
    except ValueError:
        return False
    return certs.is_private_address(address)


def _answer(start_response, status, text):
    body = text.encode("utf-8")
    start_response(
        status,
        [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [body]


class AtrilGuard:
    """WSGI middleware for the local-network listener; host is "ip:port"."""

    def __init__(self, wsgi_app, host):
        self.wsgi_app = wsgi_app
        self.host = host.lower()
        # Set when the Atril is turned off: a connection the tablet still holds open
        # (HTTP keep-alive, a request under way) gets nothing more.
        self.closed = False

    def __call__(self, environ, start_response):
        if self.closed:
            return _answer(start_response, "403 Forbidden", "The Atril is off.\n")
        if not _private_client(environ):
            return _answer(start_response, "403 Forbidden", "Forbidden.\n")
        if environ.get("HTTP_HOST", "").strip().lower() != self.host:
            return _answer(start_response, "403 Forbidden", "Forbidden: wrong host.\n")
        allowed, paired = _route(
            environ.get("REQUEST_METHOD", ""), environ.get("PATH_INFO", "")
        )
        if not allowed:
            return _answer(start_response, "404 Not Found", "Not found.\n")
        device = pairing.device_for(device_token(environ))
        if paired and device is None:
            return _answer(
                start_response,
                "403 Forbidden",
                "Este dispositivo no está emparejado: escaneá el código QR en "
                "Preferencias > Atril de la computadora.\n"
                "This device is not paired: scan the QR code in Preferences > "
                "Atril on the computer.\n",
            )
        environ[LAN] = True
        environ[DEVICE] = device
        return self.wsgi_app(environ, start_response)
