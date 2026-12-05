"""Vendored front-end files stay byte-identical to what index.html pins."""

import base64
import hashlib
import re
from pathlib import Path

PACKAGE = Path(__file__).parents[1] / "src" / "stem_remover"
SOCKET_IO = PACKAGE / "static" / "vendor" / "socket.io" / "socket.io.min.js"


def test_socket_io_matches_the_pinned_sri_hash():
    html = (PACKAGE / "templates" / "index.html").read_text(encoding="utf-8")
    pinned = re.search(r'socket\.io\.min\.js[^>]*integrity="([^"]+)"', html, re.DOTALL)
    assert pinned, "index.html must pin socket.io.min.js with an integrity attribute"

    digest = hashlib.sha384(SOCKET_IO.read_bytes()).digest()
    assert pinned.group(1) == "sha384-" + base64.b64encode(digest).decode()


def test_socket_io_ships_with_its_mit_license():
    license_text = (SOCKET_IO.parent / "LICENSE").read_text(encoding="utf-8")
    assert "MIT" in license_text and "Guillermo Rauch" in license_text


def test_vendored_fonts_exist_and_ship_with_their_licenses():
    fonts = PACKAGE / "static" / "vendor" / "fonts"
    referenced = re.findall(r"url\(\./([^)]+)\)", (fonts / "fonts.css").read_text())

    assert referenced, "fonts.css must declare @font-face rules"
    assert all((fonts / name).is_file() for name in referenced)
    for family in ("ibm-plex-sans-condensed", "ibm-plex-mono"):
        license_text = (fonts / f"LICENSE-{family}.txt").read_text(encoding="utf-8")
        assert "SIL Open Font License" in license_text


def test_page_requests_nothing_from_third_parties():
    html = (PACKAGE / "templates" / "index.html").read_text(encoding="utf-8")

    assert not re.search(r'(src|href)="https?://', html)


STRETCH = (
    PACKAGE / "static" / "vendor" / "signalsmith-stretch" / "SignalsmithStretch.js"
)


def test_signalsmith_stretch_matches_the_pinned_sri_hash():
    html = (PACKAGE / "templates" / "index.html").read_text(encoding="utf-8")
    pinned = re.search(
        r'SignalsmithStretch\.js[^>]*integrity="([^"]+)"', html, re.DOTALL
    )
    assert pinned, (
        "index.html must pin SignalsmithStretch.js with an integrity attribute"
    )

    digest = hashlib.sha384(STRETCH.read_bytes()).digest()
    assert pinned.group(1) == "sha384-" + base64.b64encode(digest).decode()


def test_signalsmith_stretch_ships_with_its_mit_license():
    license_text = (STRETCH.parent / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text and "Geraint Luff" in license_text


ALPHATAB = PACKAGE / "static" / "vendor" / "alphatab" / "alphaTab.min.js"


def test_alphatab_matches_the_pinned_sri_hash():
    html = (PACKAGE / "templates" / "index.html").read_text(encoding="utf-8")
    pinned = re.search(r'alphaTab\.min\.js[^>]*integrity="([^"]+)"', html, re.DOTALL)
    assert pinned, "index.html must pin alphaTab.min.js with an integrity attribute"

    digest = hashlib.sha384(ALPHATAB.read_bytes()).digest()
    assert pinned.group(1) == "sha384-" + base64.b64encode(digest).decode()


def test_alphatab_ships_with_its_licenses_and_music_font():
    license_text = (ALPHATAB.parent / "LICENSE").read_text(encoding="utf-8")
    assert "Mozilla Public License Version 2.0" in license_text
    assert "Daniel Kuschny" in license_text
    # Bravura draws the noteheads, rests and clefs; OFL like the UI fonts.
    font = ALPHATAB.parent / "font"
    assert (font / "Bravura.woff2").is_file()
    assert "SIL Open Font License" in (font / "Bravura-OFL.txt").read_text(
        encoding="utf-8"
    )
