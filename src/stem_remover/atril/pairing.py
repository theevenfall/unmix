"""Pairing a tablet with this computer, and the devices paired so far.

The computer's page asks for a pairing code and shows it as a QR code. The code
is random (128 bits), lives PAIRING_SECONDS and works once. The tablet opening
it gets a device token (256 bits) in a cookie; only the token's SHA-256 is kept
(work_dir()/atril/devices.json), so reading that file gives no way in. Devices
can be forgotten from the preferences: their token stops working at once.
"""

import hashlib
import hmac
import ipaddress
import json
import secrets
import threading
import time
import uuid

from ..atomic import write_json
from . import certs

PAIRING_SECONDS = 10 * 60
MAX_DEVICES = 10
NAME_MAX = 60
# Wrong codes tried: past this many within the window, every try is refused
# until the window passes (a 128-bit code can't be guessed; this keeps the log quiet).
MAX_FAILURES = 20
FAILURE_WINDOW = 60.0

_lock = threading.Lock()
_pending = None  # (code, monotonic time it expires)
_failures = []  # monotonic times of wrong tries


class PairingError(Exception):
    def __init__(self, message, *, code):
        super().__init__(message)
        self.code = code


def _devices_path():
    return certs.folder() / "devices.json"


def _digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _load():
    try:
        data = json.loads(_devices_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [
        d
        for d in data
        if isinstance(d, dict)
        and isinstance(d.get("id"), str)
        and isinstance(d.get("token_sha256"), str)
        and len(d["token_sha256"]) == 64
    ]


def _save(devices):
    certs.folder().mkdir(parents=True, exist_ok=True)
    write_json(_devices_path(), devices, indent=1)


def new_code():
    """A fresh pairing code; any earlier one stops working."""
    global _pending
    code = secrets.token_urlsafe(16)
    with _lock:
        _pending = (code, time.monotonic() + PAIRING_SECONDS)
    return code, PAIRING_SECONDS


def pending_code():
    """The code still waiting to be used, or None."""
    with _lock:
        if _pending and _pending[1] > time.monotonic():
            return _pending[0]
    return None


def cancel_code():
    global _pending
    with _lock:
        _pending = None


def _clean_name(name):
    name = "".join(ch for ch in str(name or "") if ch.isprintable()).strip()
    return name[:NAME_MAX] or "Tablet"


def _clean_address(address):
    """The listener's address a device paired on, or None (devices paired before
    it was kept, or anything that is not one)."""
    if not isinstance(address, str):
        return None
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return None
    return str(ip) if certs.is_private_address(ip) else None


def pair(code, name, address=None):
    """Use a pairing code: returns the new device's token (for its cookie).
    address: the listener's, kept so the preferences can tell when it moved
    (the tablet's cookie, bookmark and storage belong to that address)."""
    global _pending
    now = time.monotonic()
    with _lock:
        _failures[:] = [t for t in _failures if now - t < FAILURE_WINDOW]
        if len(_failures) >= MAX_FAILURES:
            raise PairingError(
                "Too many wrong pairing codes: wait a minute.", code="atril_pair_busy"
            )
        valid = (
            _pending is not None
            and _pending[1] > now
            and isinstance(code, str)
            and hmac.compare_digest(code.encode("utf-8"), _pending[0].encode("utf-8"))
        )
        if not valid:
            _failures.append(now)
            raise PairingError(
                "This pairing code is wrong, used or expired: show a new one on the computer.",
                code="atril_pair_invalid",
            )
        _pending = None  # once only
        token = secrets.token_urlsafe(32)
        devices = _load()
        devices.append(
            {
                "id": uuid.uuid4().hex,
                "name": _clean_name(name),
                "token_sha256": _digest(token),
                "created": int(time.time()),
                "last_seen": int(time.time()),
                "address": _clean_address(address),
            }
        )
        # The oldest go first past the cap.
        devices.sort(key=lambda d: d.get("last_seen", 0))
        _save(devices[-MAX_DEVICES:])
    return token


# last_seen is written at most this often per device (every request would rewrite the file).
_SEEN_EVERY = 300


def device_for(token):
    """The device id this token belongs to, or None."""
    if not isinstance(token, str) or not token or len(token) > 100:
        return None
    digest = _digest(token)
    with _lock:
        devices = _load()
        for device in devices:
            if hmac.compare_digest(device["token_sha256"], digest):
                now = int(time.time())
                if now - int(device.get("last_seen") or 0) > _SEEN_EVERY:
                    device["last_seen"] = now
                    _save(devices)
                return device["id"]
    return None


def devices():
    """The paired devices, newest first, without their token hashes."""
    with _lock:
        listed = _load()
    return [
        {
            "id": d["id"],
            "name": _clean_name(d.get("name")),
            "created": int(d.get("created") or 0),
            "last_seen": int(d.get("last_seen") or 0),
            "address": _clean_address(d.get("address")),
        }
        for d in sorted(listed, key=lambda d: d.get("last_seen", 0), reverse=True)
    ]


def forget(device_id):
    """Forget a device: its token stops working. Whether it was there."""
    with _lock:
        listed = _load()
        kept = [d for d in listed if d["id"] != device_id]
        if len(kept) == len(listed):
            return False
        _save(kept)
    return True
