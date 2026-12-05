"""Atril: the tablet page, reached over the local network (docs/atril.md).

The server stays on loopback for this computer's page. When the user turns the
Atril on, a second listener serves HTTPS on this computer's private address,
behind its own guard (`guard.py`): only paired devices (`pairing.py`), only the
routes the tablet needs. Its certificate is signed by a local CA limited to
private IP addresses (`certs.py`), installed once on the tablet.
"""
