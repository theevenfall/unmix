"""The tablet page in headless Chrome: templates/atril.html as the server renders it,
with a fake Socket.IO (tests/frontend/atril_checks.js drives it with hostile data)."""

import json
import os
import re
import subprocess
from html import unescape
from pathlib import Path

import pytest
from test_frontend import BROWSER, BROWSER_ENV

from stem_remover import server

ROOT = Path(__file__).parent.parent / "src" / "stem_remover"
STATIC = ROOT / "static"
CHECKS = Path(__file__).parent / "frontend" / "atril_checks.js"

# What the page's Socket.IO does here: handlers kept, commands recorded and acked.
FAKE_IO = """<script>
  window.pwned = [];
  window.fakeSocket = { handlers: {}, commands: [], emitted: [] };
  window.io = () => {
    const socket = window.fakeSocket;
    socket.on = (event, handler) => { (socket.handlers[event] = socket.handlers[event] || []).push(handler); };
    socket.emit = (...args) => socket.emitted.push(args);
    socket.timeout = () => ({ emit: (event, data, ack) => {
      if (event === 'command') socket.commands.push(data);
      if (ack) ack(null, { ok: true });
    } });
    return socket;
  };
</script>"""


# Without socket.io (its file never came): what the overlay says and offers.
BROKEN_CHECKS = """<script>
  document.addEventListener('DOMContentLoaded', () => setTimeout(() => {
    const shown = (id) => !document.getElementById(id).hidden;
    document.getElementById('atrilOut').textContent = [
      shown('atrilOverlay') ? 'PASS the overlay shows' : 'FAIL no overlay',
      document.getElementById('atrilOverlayText').textContent === t('atril.broken')
        ? 'PASS it says the page did not load whole' : 'FAIL it does not say so',
      shown('atrilRetry') && shown('atrilOverlayHint')
        ? 'PASS it offers a reload' : 'FAIL no reload offered',
    ].join('\\n');
  }, 0));
</script>"""


def _page(instrument, socket_io=FAKE_IO, checks=None):
    with server.app.test_request_context():
        html = server.render_template("atril.html", instrument=instrument)
    html = re.sub(
        r'<script src="/static/vendor/socket\.io/[^"]+"[^>]*></script>',
        lambda _: socket_io,
        html,
    )
    html = html.replace('<link rel="manifest" href="/atril/manifest.webmanifest">', "")
    html = html.replace('"/static/', f'"{STATIC.as_uri()}/')
    checks = checks or f'<script src="{CHECKS.as_uri()}"></script>'
    return html.replace("</body>", f'<pre id="atrilOut"></pre>{checks}</body>')


def _run(tmp_path, instrument, **page_options):
    page = tmp_path / "atril_page.html"
    page.write_text(_page(instrument, **page_options), encoding="utf-8")
    result = subprocess.run(
        [
            BROWSER, "--headless", "--disable-gpu", "--no-first-run", "--mute-audio",
            "--allow-file-access-from-files", f"--user-data-dir={tmp_path / 'profile'}",
            "--virtual-time-budget=10000", "--dump-dom", page.as_uri(),
        ],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )  # fmt: skip
    match = re.search(r'<pre id="atrilOut">(.*?)</pre>', result.stdout, re.DOTALL)
    return unescape(match.group(1)).splitlines() if match else []


@pytest.mark.skipif(
    BROWSER is None and not os.environ.get("CI"),
    reason="no Chromium-based browser found",
)
def test_the_tablet_page_drives_the_computer_and_shows_its_data_as_text(tmp_path):
    assert BROWSER is not None, f"no Chromium-based browser (set {BROWSER_ENV})"
    lines = _run(tmp_path, "bateria") or _run(
        tmp_path, "bateria"
    )  # once more: Chrome's hiccup
    assert lines, "the page printed nothing"
    failures = [line for line in lines if not line.startswith("PASS")]
    assert not failures, "\n".join(failures)
    assert len(lines) >= 32, lines
    assert "PASS no injected script ran" in lines


@pytest.mark.skipif(
    BROWSER is None and not os.environ.get("CI"),
    reason="no Chromium-based browser found",
)
def test_a_page_left_half_loaded_says_so_and_offers_a_reload(tmp_path):
    """socket.io's file never came (on 2026-11-30 a stalled listener left the page
    like this): the page used to wait in silence forever."""
    assert BROWSER is not None, f"no Chromium-based browser (set {BROWSER_ENV})"
    lines = _run(tmp_path, "bateria", socket_io="", checks=BROKEN_CHECKS)
    assert len(lines) == 3 and all(line.startswith("PASS") for line in lines), lines


def test_the_tablet_knows_the_stems_colours_as_the_computer_does():
    page = (STATIC / "js" / "atril-page.js").read_text(encoding="utf-8")
    app = (STATIC / "js" / "app.js").read_text(encoding="utf-8")
    tablet = dict(
        re.findall(
            r"(\w+): '(#[0-9a-f]{6})'",
            page.split("ATRIL_STEM_COLORS = {")[1].split("};")[0],
        )
    )
    computer = dict(re.findall(r"\{ id: '(\w+)', color: '(#[0-9a-f]{6})' \}", app))
    assert tablet == computer and len(computer) == 9


def test_the_manifest_opens_the_atril_full_screen(client):
    response = client.get("/atril/manifest.webmanifest")
    manifest = json.loads(response.data)

    assert response.mimetype == "application/manifest+json"
    assert manifest["start_url"] == "/atril" and manifest["display"] == "fullscreen"
    for icon in manifest["icons"]:
        assert (ROOT / icon["src"].lstrip("/")).exists()
