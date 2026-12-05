"""The Atril's routes: the tablet's pages (both listeners) and the computer's
controls for it (/api/atril/..., loopback only: AtrilGuard lets no /api/atril
request through, and each one checks again)."""

import io
import re

import segno
from flask import Blueprint, Response, jsonify, redirect, render_template, request

from . import certs, pairing
from . import listener as atril_listener
from .guard import COOKIE, COOKIE_MAX_AGE, LAN
from .listener import AtrilError

bp = Blueprint("atril", __name__)

INSTRUMENTS = ("guitarra", "bajo", "bateria", "voces")

listener = None  # the server's Listener, set by server.py


def _error(http_status, code, message, **params):
    return jsonify({"error": message, "code": code, "params": params}), http_status


def _from_lan():
    return request.environ.get(LAN) is True


def _loopback_only():
    """The computer's controls never answer the local network."""
    if _from_lan():
        return _error(404, "not_found", "Not found.")
    return None


def _plain(status, text):
    return Response(text, status=status, mimetype="text/plain")


def _qr_svg(text):
    out = io.BytesIO()
    segno.make(text, error="m").save(
        out, kind="svg", scale=8, border=2, xmldecl=False, dark="#000", light="#fff"
    )
    response = Response(out.getvalue(), mimetype="image/svg+xml")
    response.headers["Cache-Control"] = "no-store"
    return response


# -- The tablet's side ---------------------------------------------------------


@bp.route("/atril")
@bp.route("/atril/<instrument>")
def page(instrument=None):
    """The tablet page: the four instruments, or one of them."""
    if instrument is not None and instrument not in INSTRUMENTS:
        return _plain(404, "Not found.\n")
    return render_template("atril.html", instrument=instrument or "")


MANIFEST = {
    "name": "unMIX Atril",
    "short_name": "Atril",
    "start_url": "/atril",
    "scope": "/atril",
    "display": "fullscreen",
    "orientation": "any",
    "background_color": "#1d1d1f",
    "theme_color": "#1d1d1f",
    "icons": [
        {"src": "/static/img/unmix.svg", "sizes": "any", "type": "image/svg+xml"},
        {"src": "/static/img/unmix.png", "sizes": "256x256", "type": "image/png"},
    ],
}


@bp.route("/atril/manifest.webmanifest")
def manifest():
    """The tablet's home-screen shortcut: full screen, at /atril."""
    response = jsonify(MANIFEST)
    response.mimetype = "application/manifest+json"
    return response


@bp.route("/atril/ca.crt")
def ca_certificate():
    """The Atril's CA certificate (DER), to install once on the tablet."""
    response = Response(certs.ca_der(), mimetype="application/x-x509-ca-cert")
    response.headers["Content-Disposition"] = (
        'attachment; filename="unmix-atril-ca.crt"'
    )
    return response


def _device_name(user_agent):
    match = re.search(r"Android [\d.]+; ([^;)]+)", user_agent or "")
    model = match.group(1).strip() if match else ""
    if model and model != "K":  # Chrome's reduced user agent says "K"
        return f"Android {model}"
    return "Android" if "Android" in (user_agent or "") else "Tablet"


@bp.route("/atril/pair")
def pair():
    """Query: c (the pairing code shown as a QR code on the computer). Pairs
    this device: sets its cookie and opens the Atril. Local network only."""
    if not _from_lan():
        return _plain(404, "Not found.\n")
    try:
        token = pairing.pair(
            request.args.get("c", ""),
            _device_name(request.user_agent.string),
            listener.status()["ip"] if listener else None,
        )
    except pairing.PairingError as e:
        return _plain(
            403,
            "No se pudo emparejar: el código es incorrecto, ya se usó o venció. "
            "Mostrá uno nuevo en la computadora.\n"
            f"Pairing failed: {e}\n",
        )
    response = redirect("/atril", code=303)  # the code leaves the address bar
    response.set_cookie(
        COOKIE,
        token,
        max_age=COOKIE_MAX_AGE,
        secure=True,
        httponly=True,
        # Lax, not Strict: the page is opened from outside the browser (the QR
        # scanner, a home-screen shortcut). Every POST also passes the CSRF check.
        samesite="Lax",
        path="/",
    )
    return response


# -- The computer's side -------------------------------------------------------


def _moved_from(ip, devices):
    """The address the tablets paired on, when none paired on this one: their
    bookmarks, cookies and storage belong to the old address, so each must scan
    the pairing code again. None when nothing moved (or nothing is known)."""
    known = [d["address"] for d in devices if d["address"]]
    if not ip or not known or ip in known:
        return None
    return known[0]  # devices() lists the most recently seen first


def _status():
    status = listener.status()
    status["devices"] = pairing.devices()
    status["moved_from"] = _moved_from(status["ip"], status["devices"])
    status["networks"] = [
        {"network": atril_listener.network_of(ip), "ip": ip}
        for ip in atril_listener.candidate_addresses()
    ]
    status["pairing"] = pairing.pending_code() is not None
    status["ca_fingerprint"] = certs.ca_fingerprint() if status["running"] else None
    return status


@bp.route("/api/atril", methods=["GET"])
def get_status():
    """The Atril: {"enabled", "running", "ip", "port", "url", "problem" (a code
    or null), "network" (the one picked, or null: automatic), "networks" ([{"network",
    "ip"}]: this computer's private addresses now), "devices": [{"id", "name",
    "created", "last_seen", "address" (the one it paired on, or null)}],
    "moved_from" (the address the tablets paired on when none did on this one, else
    null), "pairing" (a code waiting to be used), "ca_fingerprint" (SHA-256, while
    running)}."""
    refused = _loopback_only()
    if refused:
        return refused
    return jsonify(_status())


@bp.route("/api/atril", methods=["POST"])
def set_enabled():
    """Body: {"enabled": true|false}. Turns the Atril's local-network listener
    on or off. Returns the status as GET does; a failure to start is a 409
    with its code (atril_no_lan, atril_port_busy, atril_failed...)."""
    refused = _loopback_only()
    if refused:
        return refused
    body = request.get_json(silent=True)
    if (
        not isinstance(body, dict)
        or type(body.get("enabled")) is not bool
        or len(body) != 1
    ):
        return _error(
            400, "body_not_object", 'The body must be {"enabled": true|false}.'
        )
    try:
        listener.set_enabled(body["enabled"])
    except AtrilError as e:
        return _error(409, e.code, str(e))
    if not body["enabled"]:
        pairing.cancel_code()
    return jsonify(_status())


@bp.route("/api/atril/network", methods=["POST"])
def set_network():
    """Body: {"network": "192.168.68.0/24"|null}. The network the Atril serves on
    (a private /24 of this computer's), or null for automatic; kept, never the
    address itself (DHCP may change it). Moves the listener at once when it is
    on. Returns the status as GET does; atril_network_bad (400) for anything
    else, atril_no_network (409) when this computer has no address there now
    (kept anyway: the Atril starts once it has one)."""
    refused = _loopback_only()
    if refused:
        return refused
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or set(body) != {"network"}:
        return _error(
            400, "body_not_object", 'The body must be {"network": "a.b.c.0/24"|null}.'
        )
    try:
        atril_listener.clean_network(body["network"])
    except AtrilError as e:
        return _error(400, e.code, str(e))
    try:
        listener.set_network(body["network"])
    except AtrilError as e:
        return _error(409, e.code, str(e))
    return jsonify(_status())


@bp.route("/api/atril/pairing", methods=["POST"])
def new_pairing():
    """Body: none. A new pairing code (the one before stops working); its QR
    code is GET /api/atril/pairing.svg. Returns {"expires_in": seconds}."""
    refused = _loopback_only()
    if refused:
        return refused
    if not listener.status()["running"]:
        return _error(409, "atril_off", "The Atril is off.")
    _, seconds = pairing.new_code()
    return jsonify({"expires_in": seconds})


@bp.route("/api/atril/pairing.svg", methods=["GET"])
def pairing_qr():
    """The QR code (SVG) of the link that pairs a tablet, while a code waits."""
    refused = _loopback_only()
    if refused:
        return refused
    url, code = listener.status()["url"], pairing.pending_code()
    if not url or not code:
        return _error(404, "atril_no_pairing", "No pairing code is waiting.")
    return _qr_svg(f"{url}/atril/pair?c={code}")


@bp.route("/api/atril/ca.svg", methods=["GET"])
def ca_qr():
    """The QR code (SVG) of the link to the CA certificate, on this network."""
    refused = _loopback_only()
    if refused:
        return refused
    url = listener.status()["url"]
    if not url:
        return _error(409, "atril_off", "The Atril is off.")
    return _qr_svg(f"{url}/atril/ca.crt")


@bp.route("/api/atril/devices/<device_id>/forget", methods=["POST"])
def forget_device(device_id):
    """Body: none. Forgets a paired device: its cookie stops working at once."""
    refused = _loopback_only()
    if refused:
        return refused
    if not pairing.forget(device_id):
        return _error(404, "atril_no_device", "No such device.")
    return jsonify({"devices": pairing.devices()})
