# Atril: the tablet over the local network

A tablet page for playing along: pick Guitarra, Bajo, Batería or Voces and get a
screen made for that instrument, big and touchable, while the computer plays the
audio. Decision and trade-offs: `docs/adr/0006-atril.md`.

## How it reaches the tablet

The server stays on loopback (`http://localhost:<port>`) for the computer's page: its
origin, and so its browser storage, never changes. When the preferences turn the Atril
on (settings.json `atril`), `atril/listener.py` starts a second listener:

- HTTPS on this computer's private IPv4 address, never `0.0.0.0`: among
  `candidate_addresses()` (the route to the outside first, then those the host name resolves
  to), the first one, or the first on the network picked in the preferences' «Red» menu
  (settings.json `atril_network`, a private `/24` such as `192.168.68.0/24`). The address
  itself is never kept: DHCP may change it, and a network picked keeps working within it.
  With a network picked and no address on it, the Atril stays off (`atril_no_network`)
  rather than serve on another network. Port: `STEM_REMOVER_ATRIL_PORT`, else one of
  `PORTS` picked once and kept (`atril_port`): the tablet's shortcut names it.
- Every `WATCH_SECONDS` the address is checked again; a new one (another network, a new
  DHCP lease) moves the listener there with a certificate made for it. The tablet can't
  follow: its shortcut, `__Host-` cookie and storage belong to the old origin. Each device
  keeps the address it paired on (`devices.json` `address`); when none paired on the one
  served now, `GET /api/atril` says `moved_from` and the computer's page says so (the
  preferences, each device's row, and the activity line, checked every `ATRIL_MOVED_MS`):
  scan the pairing code again. On 2026-11-30 DHCP moved the computer from .91 to .89 and the
  tablet just hung. The cure is a DHCP reservation on the router, which the preferences'
  help («Cómo funciona y qué hacer si falla», `atrilHelpDialog`) walks through, with the
  address now. Dropped: a `.local` name (mDNS) instead of the address: the user's tablet
  answered `DNS_PROBE_FINISHED_NXDOMAIN` for the computer's name, and it would widen the CA's
  name constraints.
- Werkzeug's threaded server, the same WSGI app as the loopback one but behind
  `AtrilGuard` instead of `LoopbackHostGuard`. Each connection shakes hands (TLS) in its
  own thread within `HANDSHAKE_SECONDS` (`_TlsServer`). Werkzeug's own TLS server does it
  inside accept() with no limit: on 2026-11-30 one connection that never said hello froze
  the whole Atril (the tablet got the picker without its styles, then nothing), reproduced
  against the real listener and kept as a test. A flood of silent connections now costs a
  thread each for that long; accepted for a home LAN (the guard comes after the handshake).
- Unticked, it stops at once: no new connection, the guard refuses whatever comes on one still
  open (`AtrilGuard.closed`), and the relay disconnects the tablets that came over the network
  (`drop_network_tablets`). Ticked, it starts again with every launch of the app.
- Windows asks about the firewall the first time: allow private networks only. On a network
  kept Public, a rule per interpreter instead: the shortcut runs
  `pythonw.exe` and a console `python.exe` (uv's base interpreter, not `.venv`'s: the venv
  launcher starts it, and a junction names it), each with its TCP block narrowed to leave out
  46100-46199 and an allow rule for those ports from `LocalSubnet` only. A block rule always
  beats an allow rule, so "Cancel" on Windows's prompt blocks the Atril; a new uv Python
  (another folder) needs the rules again.

## The CA (`atril/certs.py`)

Made once in `work_dir()/atril` (EC P-256, 10 years) and installed once on the tablet
(Android: Settings > Security > More security settings > Install from storage > CA
certificate; Android then warns the network "may be monitored", as for any user CA).
Its **name constraints** permit only 10/8, 172.16/12, 192.168/16 and the DNS subtree
`invalid` (RFC 6761), so its key, even stolen, can't make the tablet trust any public
site or host name (`tests/test_atril.py` signs such certificates with it and checks they
fail). The server certificate (397 days, the address as its only SAN) is made again on
its own when the address changes, it nears its end, or the CA changed.

The tablet first gets the CA from `/atril/ca.crt` over the not-yet-trusted HTTPS (the
QR code in the preferences, or the download button there): the preferences show its
SHA-256 fingerprint to compare with Android's.

## Pairing (`atril/pairing.py`)

The preferences ask for a pairing code (128 bits, `PAIRING_SECONDS`, once only, a new one
replaces the old) and show its link `/atril/pair?c=...` as a QR code (segno, SVG drawn
on the server: `/api/atril/pairing.svg`). Opening it sets the device's token (256 bits)
in a `__Host-atril` cookie (Secure, HttpOnly, SameSite=Lax: the page is opened from
outside the browser, and every POST passes the CSRF check anyway) and redirects, so the
code leaves the address bar. Only the token's SHA-256 is kept (`devices.json`, at most
`MAX_DEVICES`); a device forgotten in the preferences is out at once. After
`MAX_FAILURES` wrong codes in a minute every try waits.

## The guard (`atril/guard.py`)

Each request on the network listener must come from a private address, name the
listener in its `Host` (DNS rebinding), match `ROUTES` (the allowlist) and, but for the
CA, the pair link and static files, carry a paired device's cookie. The device id goes on
in `environ[DEVICE]`, `environ[LAN]` marks the request. `/api/atril/...` (the computer's
controls) is not on the list and refuses `environ[LAN]` again. Nothing that deletes,
exports, downloads, separates, changes settings or quits is reachable from the tablet;
each later phase adds only the routes it needs, with a test.

## The relay (`atril/relay.py`, `app/atril.js`)

A Socket.IO namespace, `/atril`. The computer's page connects as "host" (loopback,
its auth says so); from the network only paired tablets connect, always as "tablet"
(the guard allows `/socket.io/` to paired devices only, and the page's own namespace
`/` refuses any connection marked as from the network). The page opened last is the
engine; the server tells each host whether it is (`role`, with how many tablets
listen: with none the page sends nothing) and the tablets whether there is one
(`host`).

- **Commands**, tablet -> host: `{name, args}`, `COMMANDS` only, each with its pydantic
  model (ranges from `pitch` and `stems`, cache keys checked, no extra keys, strict
  types); the ack says whether it went (`atril_bad_command`, `atril_no_host`). The page
  runs them through the same functions as its buttons (`ATRIL_HANDLERS`), so a change
  is saved in the song as if made there; it clamps again. "Your instrument" is the
  practice modes' mute (`practice`): never kept, never exported. A saved list never
  replaces an unsaved one from the tablet (the page would ask first): the state says
  `playlist.unsaved`. Names and caps are checked on both sides
  (`tests/frontend/contract_cases.js` `ATRIL_COMMANDS`, `PRACTICE_STEMS`...).
- **State**, host -> tablets: looked at every `ATRIL_STATE_MS` and sent when it changed
  (`STATE_MAX_BYTES` at most, else dropped); the library and the saved lists' names
  every `ATRIL_LIBRARY_MS`. The server keeps the last of each for a tablet arriving.

### The clock

Positions cross the Wi-Fi as server times (`js/atril-clock.js`). Each side asks the
server its time (`clock`) in a burst on connecting and every 10 s, and keeps of its last
8 samples the one with the shortest round trip (Cristian's algorithm: off by at most
half of it). While playing, the page sends `transport.origin`: the server time at which
the song's 0 is heard (`heardPosition`'s output lag included), with `rate`, `play_from`
and the loop played; the tablet works out the position with `atrilPositionAt` (the
same arithmetic as `positionAt`). The origin is sent again only when it moves by
`ATRIL_ORIGIN_SLACK_MS` or more, which also corrects the drift between the audio clock
and the wall clock. Over loopback, a command's round trip through the real HTTPS
listener (polling) is checked under 2 s in `tests/test_atril_relay.py`; the Wi-Fi's
latency and offset are measured on the tablet with the page of phase 3.

## The song's pack (`app/atril.js` atrilSongPack)

What the computer's page already worked out for the song loaded, ready to draw, in its own
positions (preview seconds, so a server-rendered tempo needs nothing on the tablet): the
waveform (1200 peaks, 0-255), the parts with their names (`sectionsOfSong`, `partTitle`), the
bars and their beats (`songBars`), the chords as heard (`chordName`), the lyrics' timed words
with the chord over each (`karaokeLines`) and the tab as shown (`atrilTab`: track,
transposition, tunings (tabs.js "Tuning"), look, its sync points and pairs, start and tempo scale). Sent again only when
one of its sources changes, by identity (`atrilPackSources`); about 50 KB for a 3:20 song
with lyrics and a tab. The relay keeps the last one (`SONG_MAX_BYTES`). The tablet never
works these out again, so it always agrees with the computer.

## The tablet page (`templates/atril.html`, `js/atril-page.js`, `css/atril.css`)

It is the app's own look, made bigger: its parts keep styles.css's classes (`lcd` with
`COMPÁS`, `transport-bar`, `knob`, `seg`, `section--N`, `strip__name`, `btn-sm`,
`section-head`, `karaoke`, `tabs`), so every theme dresses the tablet as it dresses the
computer; `atril.css` only sizes and lays them out ("que no
parezca otra aplicación").

`/atril` asks what you play (four cards); `/atril/<guitarra|bajo|bateria|voces>` is the stage
for one instrument, so each can be a bookmark or a home-screen shortcut (the manifest opens
`/atril` full screen). Made for an 11" Android tablet on a stand, landscape or portrait: no
target under 64 px (`--atril-touch` 72 px, play 132 px), text read from a step away, no
pinch or double-tap zoom, no text picked by a long press. Nothing glides: the sheets appear
at once.

- **Top:** the instrument (back to the picker), the song and artist, ♩ BPM at the tempo
  set, key and tempo, CANCIONES, MEZCLA and a dot for the link (red: no computer).
- **View**, the instrument's:
  - BATERÍA: the part playing in its colour, the next and how many bars to it, a dot per
    beat of the bar (the first ringed), the click at hand (on/off, its level − + by 2 dB, and
    its note value: quarter, eighth, eighth triplet, sixteenth: `click_note`, which the
    computer keeps per song as its own menu does), MASTER beside it (the computer's master
    fader, − + by 1 dB: `master`, listening only like that fader, never exported; on this screen,
    not in MEZCLA), and eight bars of waveform with their numbers on a
    page that turns when the song reaches its end (`ATRIL_PAGE_BARS`), the parts under it.
  - VOCES: the app's karaoke (karaoke.js's markup, classes and arithmetic) inside the view,
    its look the computer's theme; the countdown on glass so it reads over sung lines.
  - GUITARRA, BAJO: the tab (`js/atril-tab.js`, below); the chord now and next, big, when
    the song has none or it can't be read.
- **The waveform** of the whole song with its parts under it, as the computer's toolbar: a
  tap on a part goes there; a finger on the waveform shows where it is and lifting it seeks.
- **Transport:** ⏮, −10 s, play/pause, +10 s, ⏭.
- **Toggles:** your track (muted on arriving; turned on, remembered per instrument in this
  browser), CUENTA (count-in), CLICK, LOOP.
- **MEZCLA:** a strip per voice playing (the guitar's L/C/R parts when split), fader with a
  cap to hold (more travel around 0 dB, `ATRIL_FADER_MARKS`; sent at most every 80 ms while
  dragged), M and S, and the click's strip after them as on the console (its level, M: off);
  TONO −/+ and TEMPO −5/−1/+1/+5, each with ORIGINAL.
- **CANCIONES:** the playlist (saved lists to load, ▶ LISTA, VACIAR on a second tap, ↑ ↓ ✕
  per song) beside the library (search by words, ▶ by a tap on the song, + LISTA). Covers
  come from `/api/library/<key>/cover` (an initial when there is none).
- **Overlay** when the computer's page is closed or the link is down; a toast when a
  command was refused or got no answer. With the link down it offers REINTENTAR (a reload)
  and says to scan again if the computer moved; a page left half loaded (no socket.io)
  says so (`atril.broken`) instead of waiting in silence.
- The theme is the computer's (`state.theme`); the language is the tablet's (ES/EN on the
  picker). The screen is kept on with the Wake Lock (asked again on each tap and when the
  page is shown).

Tests: `tests/test_atril_page.py` renders the real template in headless Chrome with a fake
Socket.IO (`tests/frontend/atril_checks.js`: hostile titles and lists, commands sent, the
position from the clock). Checked by hand with two real headless Chromes (the computer's
page and the tablet's) on one server: a tap's round trip to the computer and back as state
took 3-6 ms over loopback (WebSocket), the clock's best round trip 2.6 ms. Ports 5060 and
5061 are on Chrome's blocked list: check servers must not use them (the Atril's are 46100+).

## The tab (`js/atril-tab.js`)

The tablet loads the song's Guitar Pro file (`/api/tabs/<key>/file`, on the guard's list for
paired devices) and draws this instrument's track with alphaTab (the same vendored, patched
copy and guard as the computer): the one picked here for the song (◀ ▶, kept per song and
instrument), else the computer's when it is this instrument's, else the first guitar or bass
(`trackInstrument`). It applies the computer's sync points to the score (transposed and tuned first
as the computer shows it), so the cursor follows the alignment, anchors and nudge made
there; the time given to alphaTab is `tabs.js` tabTimeAt's, from the sent start and scale. The
page turn is the computer's (`scrollTabPane`, ported as `atrilTabScroll`). `tabs.js` is loaded
for its pure helpers only (track lists, `transposeTabNotes`, `tabResources`, `playedFrom`,
`scoreBars`, `tabTimeline`); it shares no top-level name with the Atril's scripts. Not ported:
the quarter-note dot and the chord names over the bars. Zoom − + (default 1.3), kept per tablet.

## Phases

1. The door: CA, listener, guard, pairing, the preferences' section. (Done.)
2. The computer's page as the engine: the relay and the clock above. (Done.)
3. The tablet page above. (Done.)
4. The app's look on the tablet, the song's pack and the views above. (Done.)
