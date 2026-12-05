"""C4: run app.js in a headless browser against hostile data, with no network.

The harness (tests/frontend/xss_harness.html) fakes Socket.IO, feeds the page a
search result whose title, channel and thumbnail are attacker-controlled, and
checks that nothing is parsed as HTML or executed.
"""

import os
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest

HARNESS = Path(__file__).parent / "frontend" / "xss_harness.html"

BROWSER_ENV = "STEM_REMOVER_TEST_BROWSER"

# Chrome/Chromium first: since version 156 (2026-10), headless Edge on Windows
# hands the page to another process and --dump-dom prints nothing.
_CHROME = ["google-chrome", "chromium", "chromium-browser", "chrome"]
_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]
_EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def _find_browser():
    if override := os.environ.get(BROWSER_ENV):
        return override
    for name in _CHROME:
        if found := shutil.which(name):
            return found
    for path in _CHROME_PATHS + _EDGE_PATHS:
        if os.path.exists(path):
            return path
    return shutil.which("msedge")


BROWSER = _find_browser()
# --use-mock-keychain: a fresh profile on macOS asks the keychain for Chrome's storage
# key and waits for an answer no one gives (the first macOS run timed out). Other
# systems ignore it.
HEADLESS = [
    "--headless",
    "--disable-gpu",
    "--no-first-run",
    "--mute-audio",
    "--use-mock-keychain",
]


def _run_harness(profile):
    """The harness's output lines, or None if Chrome printed no DOM."""
    # The DOM is dumped when the virtual-time budget runs out. 3 s once cut
    # the harness short on a slow Windows runner; idle time is skipped, so a
    # larger budget costs nothing on a fast machine.
    result = subprocess.run(
        [
            BROWSER, *HEADLESS,
            f"--user-data-dir={profile}", "--virtual-time-budget=15000",
            "--dump-dom", HARNESS.as_uri(),
        ],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )  # fmt: skip
    match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.DOTALL)
    lines = unescape(match.group(1)).splitlines() if match else []
    return lines or None


@pytest.mark.skipif(
    BROWSER is None and not os.environ.get("CI"),
    reason="no Chromium-based browser found",
)
def test_frontend_never_parses_untrusted_data_as_html(tmp_path):
    # In CI a missing browser is a broken runner, not a reason to skip.
    assert BROWSER is not None, f"no Chromium-based browser (set {BROWSER_ENV})"
    lines = _run_harness(tmp_path / "first")
    if lines is None:
        # A Windows runner once printed nothing at all (TEST-09): Chrome's
        # hiccup, not the page's. One more run tells them apart.
        lines = _run_harness(tmp_path / "again")
    assert lines, "the harness printed nothing, twice"

    failures = [line for line in lines if not line.startswith("PASS")]
    assert not failures, "\n".join(failures)
    # A check that never ran would not show up as FAIL: require the key ones.
    required = {
        "PASS no injected script ran",
        "PASS a tablet's commands run through the page's setters, only while it is the engine",
        "PASS the tablet works out the position the computer plays: 1,2.5,7,100,30",
        "PASS request is multipart",
        "PASS request carries the CSRF header",
        "PASS files are attached",
        "PASS six channel strips",
        "PASS everything muted is refused",
        "PASS a song is renamed from the list, names as text",
        "PASS a rename being typed survives the names refresh",
        "PASS tempo is clamped to its range",
        "PASS a strip's insert takes COMP or LIMITER, the window works on it, kept per song and cleaned",
        "PASS unMIX Equalizer: a slot takes it, its curve is the server's, kept, sent and cleaned",
        "PASS a LIMITER is as late as inserts.py says (232 frames)",
        "PASS an insert window draws in one loop however often it is opened",
        "PASS a practice mode silences its stem everywhere and leaves the settings alone",
        "PASS the library is searched in any script",
        "PASS a playlist whose first song is gone plays from the next",
        "PASS a song playing in a hidden window still ends on time",
        "PASS a settings file keeps only the page's own keys",
        "PASS Separar clicked twice starts one separation",
        "PASS a browser that declined the server's copy never replaces it",
        "PASS backup sessions are cleaned and shown as text; each browser writes its own",
        "PASS a strip pans, its song keeps it (cleaned), its export carries it",
        "PASS the number row selects a strip (Shift adds); M and S mute and solo them",
        "PASS OUTPUT shows AUTO GAIN's makeup; an export can leave the inserts out",
        "PASS meters fall slowly, the peak readout holds until a click, the master has a volume",
        "PASS the master's EQ is each song's, first in its export, apart from COMP's",
        "PASS the fader law round-trips and puts 0 dB a quarter down",
        "PASS arrow keys move a fader 0.5 dB",
        "PASS separated songs are rows without buttons, named on hover as text",
        "PASS stem urls are checked",
        "PASS a change hides the finished result",
        "PASS options carry the links and model",
        "PASS links are looked up for the new model",
        "PASS separated songs move to their section, ticked",
        "PASS titles from the server are text",
        "PASS Ctrl + click takes one out",
        "PASS a click selects that song alone",
        "PASS Shift + click selects the stretch from the last one clicked",
        "PASS the menu on a selected song acts on the whole selection; listen and rename need one",
        "PASS the export dialog starts each song from its console settings",
        "PASS a cell of the grid changes that song alone",
        'PASS "same for all" gives every song the first row and greys their own',
        "PASS Ctrl + A selects every song shown",
        "PASS a song whose settings make no sense blocks the export",
        "PASS exported songs are unticked and marked",
        "PASS a song the cache lost goes back to pending",
        "PASS a preview unlocks the console in stems mode",
        "PASS stems mode: the console leaves the export and its ZIP alone",
        "PASS the device name is text",
        "PASS the gear opens the preferences, with the device and versions as text",
        "PASS RoFormer on the CPU is warned about",
        "PASS es and en have the same keys",
        "PASS switching to English redraws the page",
        "PASS a server event is shown in the chosen language, as text",
        "PASS progress within a song updates the status, not the log",
        "PASS songs being separated start queued",
        "PASS each song being separated shows its own progress",
        "PASS the stage chips light the stage under way",
        "PASS a song done separating says so until the job ends",
        "PASS the job over, no song shows progress",
        "PASS a stage at 100% gets its tick",
        "PASS the log opens apart and closes",
        "PASS the first song cannot go up, the last cannot go down",
        "PASS a pending song moves up, in the list and its numbers",
        "PASS songs are sent in list order",
        "PASS the ✕ of a song being separated skips it",
        "PASS the server confirms the skip",
        "PASS a skipped song stays pending, without an error",
        "PASS without the shifter the server renders the key",
        "PASS each stem plays through its own stretch node; nothing else waits",
        "PASS opening another song frees the previous song samples at once",
        "PASS a key change is live, with formants kept, never on the drums, and reloads nothing",
        "PASS the shifter is told only when the key changes",
        "PASS a tempo change is live too: no reload, the rate follows",
        "PASS a tempo change while playing carries on from where the song is",
        "PASS the bar shows each step from 0 to 100",
        "PASS the search box adds a YouTube link as it is and refuses another site's",
        "PASS pending YouTube songs show their title, as text",
        "PASS the library adds separated songs once, unticked, as text",
        "PASS an export takes up to 20 songs",
        "PASS settings are per song",
        "PASS result names follow the server",
        "PASS the counter reads M:SS.t, minutes past 59 too",
        "PASS the waveform sums the stems",
        "PASS muted stems are silent",
        "PASS the position wraps inside a loop",
        "PASS loop with nothing marked loops the next 8 s",
        "PASS seeking stays inside the song",
        "PASS closing the preview empties the clip",
        "PASS links are judged like the server",
        "PASS the page uses the server's limits and ranges",
        "PASS results are named like the server names them",
        "PASS a link pasted without https is kept canonical, once",
        "PASS a link the server refuses is marked on its song",
        "PASS a running job is cancelling, not cancelled, until the server says so",
        "PASS the cancelled event ends it",
        "PASS a queued job ends as soon as it is cancelled",
        "PASS a cancel that fails keeps the job, and Cancel can be pressed again",
        "PASS while separating, the console, the selection and Export stay usable",
        "PASS an export starts beside it, and the activity line follows the export",
        "PASS separation events move its song, not the activity line",
        "PASS the export done, the line goes back to the separation, still running",
        "PASS both done, nothing is held",
        "PASS a reload follows both jobs, the line the export",
        "PASS the preview decodes at the stems' rate",
        "PASS a tempo change swaps without a gap only while both sets fit",
        "PASS a hostile analysis keeps only numbers",
        "PASS beats follow the tempo heard and the note chosen, counted in each bar",
        "PASS the click and the chords each keep their own note value per song, picked from a menu",
        "PASS bars count where the chords change and the kick falls; quarters tie to the beats the drums hit",
        "PASS the count-in waits so the next beat comes right after it",
        "PASS clicks wrap with the loop, at the time the nodes play them",
        "PASS clicks and the count-in follow the live tempo",
        "PASS the count shows 4, 3, 2, 1 as heard",
        "PASS play counts in four clicks, the first accented, and the song comes in on the beat",
        "PASS pausing ends the count-in",
        "PASS the tempo and key shown are the ones heard",
        "PASS the click is a strip: muted at first, on with M, its fader sets its level, not kept on",
        "PASS without beats the metronome is off limits",
        "PASS settings read back are checked like network data",
        "PASS a reload keeps the console, ticks, settings per song and pending links",
        "PASS a reload exports MP3 again, whatever was picked before",
        "PASS a corrupt session is ignored",
        "PASS leaving with pending files asks first",
        "PASS a reload follows the running job: busy, its songs, its clock",
        "PASS a finished job is forgotten",
        "PASS a job the server no longer has is forgotten",
        "PASS a link already in the library is listed once, ticked",
        "PASS a separated song is deleted from the library only once confirmed",
        "PASS ticked songs are deleted together, up to the first that fails",
        "PASS the playlist adds, moves without doubles, plays one song after another, and shows names as text",
        "PASS the playlist floats out and back, kept on the page, its stored place cleaned and its song shown as text",
        "PASS the list's totals show, its rows move and go from the keyboard, and the divider stays within bounds",
        "PASS the shortcuts show as keycaps grouped with what they do",
        "PASS the artists view lists artists, opens their songs on a click and acts on all of them",
        "PASS the side panel opens and closes from the button in the bar, and a hint opens it",
        "PASS the next button goes down the playlist, and the waveform names the song as text",
        "PASS the songs' folder shows as text, refuses a relative path and moves once confirmed",
        "PASS the preferences show the library size and lock a limit the environment sets",
        "PASS a lower limit is sent only once confirmed, and out-of-range ones never",
        "PASS shortcuts press their buttons, but not while typing or with Ctrl",
        "PASS a disabled button ignores its shortcut",
        "PASS the tab title shows the job's progress",
        "PASS Exportar opens the grid first, mix or stems, and exports MP3",
        "PASS the loaded song shows its cover in the side panel",
        "PASS screen readers hear each step once, not every percent",
        "PASS the list says it is empty only once the library has loaded",
        "PASS a dragged loop snaps to bar lines, at least a bar long",
        "PASS the waveform zooms around the pointer, stays in the song and follows the cursor",
        "PASS the trainer raises the tempo a step per loop pass, up to 100%",
        "PASS chords are named in letters by default, in solfège when the preferences say so",
        "PASS the chord playing folds up to a strip and opens again",
        "PASS chords are checked, then shown a bar a cell by pairs, the bar playing outlined, as heard",
        "PASS chords sit on a bar grid: a slot each, the chord heard longest, the beats counted per bar",
        "PASS sections are checked, drawn as buttons, and a click marks the loop without turning it on",
        "PASS , and . go to the part before and after; a looped part moves the loop",
        "PASS the chord sheet lists each part's bars, marks the bar and beat playing, and names parts as text",
        "PASS chord shapes are the usual open or barre ones",
        "PASS the chord playing shows big with its shape, the next ones, and its pulse with the step playing lit",
        "PASS SECCIONES shows and hides the parts, hidden at first; the chords take the look chosen",
        "PASS the activity card floats in after a job and goes when closed",
        "PASS a capo is suggested where it makes open chords, and the sheet then shows the shapes to play",
        "PASS a beat anchored by hand lands where the song was, the rest of the tab after it",
        "PASS the tab is tied to the tracked beats: jitter and a short slip land back on the pulse",
        "PASS a sync point lands on every quarter note, inside the bar too",
        "PASS a tab at half or double tempo is aligned on a scaled clock",
        "PASS the tab has eight looks to pick from, the theme's first, kept, and a bad stored one is ignored",
        "PASS the page has nine themes to pick, each with chord and tab looks that go with it",
        "PASS gentle effects can be turned off in the preferences, and back on",
        "PASS chords over the tab land in their bar, as far in as they start, a hair early is the next",
        "PASS chords are read off the tab's notes: an arpeggio is its chord, a power chord's root its lowest note",
        "PASS a lined-up tab's chords are shown, the audio's only where the tab doesn't reach",
        "PASS the chord sheet says where its chords come from",
        "PASS the preferences can keep the audio's chords over a tab's",
        "PASS tab settings from the server are cleaned",
        "PASS the tab follows the original song from its first beat, at any tempo",
        "PASS nudging moves the tab by whole beats",
        "PASS bass tracks are told from guitar tracks",
        "PASS tab track names are shown as text, guitars and basses (named so) in one list",
        "PASS transposing the tab moves frets on their string, else to a free string, else an octave back",
        "PASS chord names and diagrams written in the tab move with it",
        "PASS the tab's transposition is kept per song, bounded, and a bad stored one is ignored",
        "PASS the track drawn is the one picked in its side list, as text",
        "PASS the arrows move between every track, guitars and basses",
        "PASS a bass not named so says it is one",
        "PASS the second side picks among every track, as text, and names its own",
        "PASS picking on the right the track on the left swaps them",
        "PASS the nudge reads in beats",
        "PASS without a song the tab view says what to do",
        "PASS a tab's clock follows its tempo changes, repeats included",
        "PASS each tab frame gets the pitch classes sounding in it",
        "PASS each tab bar is placed where the song plays it, through tempo changes",
        "PASS a tab written a half step off still lines up, and says so",
        "PASS a tab of another song does not line up",
        "PASS a long song is lined up on a coarser grid",
        "PASS sync points keep going forward",
        "PASS the song's chroma is kept only when all of it checks out",
        "PASS Space presses play from a focused button or box, not while typing or held",
        "PASS the trainer starts at its tempo, holds it for its passes, stops at its top",
        "PASS dragging across bars on the tab marks them in the preview",
        "PASS a stretch marked plays once and stops at its start; Space stops back there; only the loop button loops",
        "PASS Shift+click on the tab marks from the cursor or from the far end",
        "PASS play or a click on the tab closes the search drawer",
        "PASS the library is searched by title and artist and sorted, ticking only what is shown",
    }
    assert required <= set(lines), required - set(lines)


def test_the_page_never_parses_markup():
    """Data goes in with textContent and icons are built node by node: no
    innerHTML/outerHTML/insertAdjacentHTML anywhere in the page's own code."""
    scripts = Path(__file__).parents[1] / "src" / "stem_remover" / "static" / "js"
    for script in scripts.rglob("*.js"):
        code = script.read_text(encoding="utf-8")
        if script.name == "alphatab_guard.js":
            # It names innerHTML only to make it a no-op on <style> elements
            # (vendored alphaTab writes its CSS there): exactly these two.
            for allowed in (
                "Object.getOwnPropertyDescriptor(Element.prototype, 'innerHTML')",
                "Object.defineProperty(HTMLStyleElement.prototype, 'innerHTML', {",
            ):
                assert code.count(allowed) == 1, allowed
                code = code.replace(allowed, "")
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert sink not in code, f"{script.name} uses {sink}"


def test_the_harness_loads_app_js_parts_in_the_page_order():
    """app.js and its parts (app/) share one global scope: the harness must
    load the same ones as the page, in the same order, or it tests another
    app. (It leaves out alphaTab and its guard on purpose.)"""
    root = Path(__file__).parents[1] / "src" / "stem_remover"
    page = (root / "templates" / "index.html").read_text("utf-8")
    harness = HARNESS.read_text("utf-8")
    in_page = re.findall(r"filename='js/(app[^']*\.js)'", page)
    in_harness = re.findall(
        r'src="\.\./\.\./src/stem_remover/static/js/(app[^"]*\.js)"', harness
    )
    assert in_page == in_harness
    parts = {f"app/{p.name}" for p in (root / "static" / "js" / "app").glob("*.js")}
    assert in_page[0] == "app.js" and set(in_page[1:]) == parts  # none left out


def test_no_two_page_scripts_declare_the_same_name():
    """The page's scripts share one global scope: a function or constant
    declared twice silently replaces the first (or fails to load)."""
    js = Path(__file__).parents[1] / "src" / "stem_remover" / "static" / "js"
    seen = {}
    for script in [
        js / "i18n.js",
        js / "tabs.js",
        js / "app.js",
        *sorted(js.glob("app/*.js")),
    ]:
        top_level = re.findall(
            r"^(?:async\s+)?(?:function\s+(\w+)|(?:const|let|class)\s+(\w+))",
            script.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        for name in (a or b for a, b in top_level):
            assert name not in seen, f"{name}: in {seen.get(name)} and {script.name}"
            seen[name] = script.name


def test_the_page_has_one_main_heading():
    page = (
        Path(__file__).parents[1] / "src" / "stem_remover" / "templates" / "index.html"
    ).read_text("utf-8")
    assert page.count("<h1") == 1
    # The status line changes at every percent: only #announcer is read out.
    assert 'id="activityStatus" class="activity__status" aria-live="off"' in page
    assert (
        'id="announcer" class="visually-hidden" role="status" aria-live="polite"'
        in page
    )


@pytest.mark.skipif(
    BROWSER is None and not os.environ.get("CI"),
    reason="no Chromium-based browser found",
)
def test_the_real_page_runs_under_its_own_csp(tmp_path, monkeypatch):
    """The harness runs app.js from a file, without the server's headers.
    Here the real server serves the page, with its CSP and Trusted Types,
    and the browser's console must report no violation and no error."""
    import threading

    from werkzeug.serving import make_server

    from stem_remover import paths, server

    assert BROWSER is not None, f"no Chromium-based browser (set {BROWSER_ENV})"
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    httpd = make_server("127.0.0.1", 0, server.app, threaded=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            [
                BROWSER, *HEADLESS,
                f"--user-data-dir={tmp_path / 'profile'}", "--enable-logging=stderr",
                "--v=0", "--virtual-time-budget=5000", "--dump-dom",
                f"http://127.0.0.1:{httpd.server_port}/",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )  # fmt: skip
    finally:
        httpd.shutdown()

    console = [line for line in result.stderr.splitlines() if ":CONSOLE" in line]
    problems = [
        line for line in console
        if re.search(r"Refused|Content Security Policy|Trusted|Uncaught|TypeError", line)
    ]  # fmt: skip
    assert problems == [], "\n".join(problems)
    # The page's script ran: the six channel strips were drawn (and the guitar's three parts,
    # hidden), plus the click and the master.
    strips = re.findall(r'class="strip(?: [^"]*)?"', result.stdout)
    assert len(strips) == 11, strips
