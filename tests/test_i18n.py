"""Every text the page can show has a translation in static/js/i18n.js.

The server sends codes instead of text, and app.js and index.html refer to
text by key: a code or key missing from the catalog would show up as a raw
key (or as the server's English) instead of a sentence. These tests read the
sources, so they catch it without running anything. That es and en have the
same keys is checked in the browser harness (test_frontend.py).
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent / "src" / "stem_remover"
CATALOG = (ROOT / "static" / "js" / "i18n.js").read_text(encoding="utf-8")
# app.js and its parts (static/js/app/), read as one.
APP = "\n".join(
    path.read_text(encoding="utf-8")
    for path in [
        ROOT / "static" / "js" / "app.js",
        *sorted((ROOT / "static" / "js" / "app").glob("*.js")),
    ]
)
# The tablet's page (atril.html, atril-page.js) is read with the computer's.
APP += "\n" + "\n".join(
    (ROOT / "static" / "js" / name).read_text(encoding="utf-8")
    for name in ("atril-page.js", "atril-tab.js")
)
PAGE = "\n".join(
    (ROOT / "templates" / name).read_text(encoding="utf-8")
    for name in ("index.html", "atril.html")
)
PYTHON = "\n".join(
    path.read_text(encoding="utf-8") for path in sorted(ROOT.rglob("*.py"))
)

_KEY = re.compile(r"^\s+'([a-z_]+\.[a-z_]+)':", re.MULTILINE)


def _catalog(language):
    """The keys of one language's block in MESSAGES."""
    start = CATALOG.index(f"    {language}: {{")
    end = CATALOG.index("\n    },", start)
    return set(_KEY.findall(CATALOG[start:end]))


def server_codes():
    """Every code the server can send: errors and progress events."""
    patterns = [
        r'code="([a-z_]+)"',  # JobError(..., code="...")
        r'"code": "([a-z_]+)"',  # literal payloads (UNEXPECTED, CSRF refusal)
        r'_error\(\s*\d+,\s*"([a-z_]+)"',  # HTTP error responses
        r'tracker\.update\(\s*"[a-z]+",\s*[^,]+,\s*"([a-z_]+)"',  # progress
    ]
    codes = set()
    for pattern in patterns:
        codes |= set(re.findall(pattern, PYTHON, re.DOTALL))
    return codes


def test_the_scan_finds_the_server_codes():
    """Guards the regexes: if they stopped matching, the tests below would
    pass while checking nothing."""
    codes = server_codes()
    assert len(codes) > 40
    assert {
        "song_too_long",  # an error
        "separating",  # a progress event
        "search_failed",  # an HTTP error
        "unexpected",  # a literal payload
        "cross_site",
    } <= codes


@pytest.mark.parametrize("language", ["es", "en"])
def test_every_server_code_has_a_text(language):
    missing = {c for c in server_codes() if f"server.{c}" not in _catalog(language)}
    assert not missing


@pytest.mark.parametrize("language", ["es", "en"])
def test_every_key_app_js_uses_exists(language):
    # Any quoted 'area.name' whose area is one of the catalog's: keys reach
    # t() directly, through UiError/ServerError or in a ternary. Prefixes such
    # as t('songs.kind_' + kind) end in "_" and are left to test_dynamic_keys.
    catalog = _catalog(language)
    areas = {key.split(".")[0] for key in catalog}
    literals = re.findall(r"'([a-z_]+)\.([a-z_]*[a-z])'", APP)
    used = {f"{area}.{name}" for area, name in literals if area in areas}
    assert len(used) > 50, "the scan found too few keys"
    assert not used - catalog


@pytest.mark.parametrize("language", ["es", "en"])
def test_every_key_the_page_uses_exists(language):
    used = set(re.findall(r'data-i18n(?:-[a-z-]+)?="([a-z_.]+)"', PAGE))
    assert len(used) > 30
    assert not used - _catalog(language)


def test_dynamic_keys_exist():
    """Keys app.js builds from data: stem names, list kinds, strip slots."""
    catalog = _catalog("es") & _catalog("en")
    for stem in ("vocals", "drums", "bass", "guitar", "piano", "other"):
        assert f"stem.{stem}" in catalog
    for kind in ("youtube", "file"):
        assert f"songs.kind_{kind}" in catalog
    for chord in ("maj", "min", "fifth"):  # analysis.QUALITIES ("5": fifth)
        assert f"chord.{chord}" in catalog
    for slot in re.findall(r"createTextElement\([^)]*'([a-z_]+\.[a-z_]+)'\)", APP):
        assert slot in catalog


@pytest.mark.parametrize("language", ["es", "en"])
def test_no_key_is_written_twice(language):
    """A key written twice in one language's block keeps only its last text
    (a JavaScript object), so the first is dead and may be the right one."""
    start = CATALOG.index(f"    {language}: {{")
    end = CATALOG.index("\n    },", start)
    keys = _KEY.findall(CATALOG[start:end])
    assert not {key for key in keys if keys.count(key) > 1}
