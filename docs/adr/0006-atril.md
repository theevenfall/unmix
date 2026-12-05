# ADR 0006: Atril, a tablet page over the local network

- Status: accepted
- Date: 2026-11-28

## Context

The user plays along with guitar, bass, drums or vocals and wants an 11" Android tablet
(Chrome) on a stand as the screen: big, touchable with an instrument in hand, one mode per
instrument (tab for guitar and bass, waveform and sections for drums, karaoke for vocals),
with the transport, faders, key, tempo and playlists at hand. The app runs on the computer
and the server answers only on loopback, on purpose.

## Decision

1. **The computer plays, the tablet drives and shows.** The sound comes from the
   computer's page (its engine already has live key and tempo, inserts and the click); the
   tablet sends commands and follows the position. A second audio engine on the tablet
   would duplicate all of it and split the settings in two.
2. **The computer's page is the one source of truth.** It runs the tablet's commands
   through the same functions as its own buttons, so changes are saved in the song as if
   made there and playlists are the same lists. The mute of "your
   instrument" belongs to the mode: never saved, never exported.
3. **A second listener, HTTPS, off by default.** The loopback one stays as it is (the
   page's origin and storage too). The tablet's listener binds the private address only,
   behind its own guard: private clients, its own Host, an allowlist of routes, paired
   devices. HTTPS because the page needs a secure context (Wake Lock keeps the screen on,
   home-screen install) and so the device cookie never crosses the Wi-Fi in clear.
4. **A local CA limited by name constraints** (`cryptography`), installed once on the
   tablet: it can name private IPv4 addresses only, so even its stolen key is no threat to
   any other site. Server certificates renew on their own when the address changes.
5. **Pairing by a one-time QR code** (`segno`, SVG on the server, no frontend library),
   a device token kept hashed, revocable from the preferences.
6. **No new songs from the tablet** in the first version: no search, download or
   separation; nothing that deletes, exports or quits.

## Consequences

- Two dependencies: `cryptography` (PyCA) and `segno` (pure Python).
- One manual step per tablet: installing the CA (Android warns that the network "may be
  monitored", as for any user CA) and allowing the firewall on private networks.
- The tablet works only while the app is open on the computer, on the same network.
- Commands and positions cross the Wi-Fi: phase 2 measures the latency and the clock
  offset it must hide.

Details: `docs/atril.md`.
