# The page's layout, themes and views

Toolbar, mix window, export dialog, click strip, tab looks, themes and effects, waveform zoom and the side panel.


Layout: the toolbar holds the clock, the song's waveform (`#player`, its title faint inside),
the SECCIONES toggle, the ACORDES/TAB switch (TAB by default), a power button (`quitApp`: POST
`/api/quit` cancels the jobs and ends the process a moment later, its console with it; the page
then closes its window or says it can be closed) and a gear (preferences
dialog, core.js "Preference pages": a page per subject picked on the left, General, Tablatura
y acordes, Separación y análisis, Biblioteca, Tus ajustes, Atril, Programa, Atajos, the last one
kept in localStorage `stem_remover.prefs_page`; titled groups, each choice with a short line under
it instead of a long tooltip, what is seldom done behind a button (moving the songs' folder). The
user found one long list of everything intimidating (2026-11-29). General has full screen
(`requestFullscreen` on the page; the window starts maximized, not full screen); Atajos is a table,
session.js `SHORTCUT_GROUPS`: keys as keycaps, what each does beside them, by group. The user found
them unreadable as one line of prose (2026-11-30): keep the table in step with the handlers); the activity line is a
floating card (`renderActivity`: while a job runs, a success for a few seconds, a failure
until closed). In the mix window, a column (`.mixleft`) with the console on its top
half (strips 64 px) and, under it (`.under`), the transport (⏭ `nextSong`: the playlist's next
song, else the song ends as if played out), the practice row (`.practice-bar`: key and tempo
first, the trainer quiet, the loop; under it the console's scope, tempo and key) and the
chords a bar a cell by pages of two
(`renderMiniChord`, always there: four empty cells until a song has chords; the pair of bars
playing on top, each with its beats, the one playing lit; a bar with two chords shows both,
each as wide as its beats; the next pair below, moving up when it starts);
the views (ACORDES or TAB) fill the
rest; the side panel has only the search, and Exportar… (in the toolbar) opens `#exportDialog` (console.js
"The export dialog"): the library as a grid, a tick per song (song.checked) and per song its key,
tempo, stems kept and click; "Iguales para todas" gives every song the first row's and greys
theirs. Rows start from each song's console settings; faders don't travel (0 dB). Mix or stems,
always MP3 320; a problem blocks only the dialog's Exportar. `/api/export` takes `stems` (stems
mode: the ones to write) and `click` (`pipeline._click_for`: `audio.click_track` on the
analysis' beats, the page's click sound, mixed in or `click.<fmt>`). Entrenar keeps its
settings in `#trainerDialog` (starting turns the loop on). The loaded song's cover sits under the library in a CD case (`renderSideCover`,
`.cd`: drawn with color-mix over theme variables), and its artist and track in capitals over
the waveform (`renderClipTitle`). The click
is a strip of the console (index.html `.strip--click`, metronome.js): M mutes it and it starts
muted every load (on/off isn't stored), its fader is its level in dB (`CLICK_UNITY` at 0 dB),
Cuenta 4 and its note value (`#metroNote`, per song, `CLICK_NOTE_KEY`, a plain quarter by
default: the beats) are its inserts; the clicks are `clickTimes` (the bars' `noteMarks`), an
export of the open song sends them (`exportClickTimes`); the count-in counts beats.
The tab sheet has four looks (`TAB_THEMES`: sepia by default, grey, slate, paper; alphaTab's
`display.resources` plus `.tabs[data-theme]` in tabs.css; black read poorly) and picks
1-4 bars per row from its width (`tabBarsPerRow`). It scrolls itself (`scrollTabPane`,
alphaTab's scrolling off) from the song's time, not the cursor (`tabFlow`: per bar played,
its span, bounds, quarter notes and row; `tabOwnMs` inverts the sync points) and by pages:
the sheet holds still while its rows play; when the first bar of the last row on the screen
starts, that row goes to the top at once (`tabRowTops`, `scrollTabPane`). Each side turns by
its own screen, so scrolling one by hand never moves the other. A seek
to a row off the screen brings it to the top; paused, only a seek moves it (so the sheet
can be scrolled by hand). No gliding: it made people dizzy.
A soft dot (`drawTabPulse`) just above the first string jumps quarter note by quarter note, on the
click's beats (`tabPulseMs`: the analysis' last beat heard, a quarter starting within
`TAB_PULSE_REACH` of a beat after it taken as that beat's); it can be turned off in the
preferences, made three times as big and centred on the strings behind the tab
(`TAB_PULSE_SIZE_KEY`, `.tabs__pulse--big` at z-index -1 in the scroll's own stacking context,
`isolation: isolate`), and given an opacity (`TAB_PULSE_OPACITY_KEY`, 10-100%). The cursor line
(alphaTab's beat cursor, `enableAnimatedBeatCursor: false`) jumps from note to note as each is
played, as Guitar Pro's does (2026-11-28; gliding read as running ahead). It is off unless turned
on there (`TAB_LINE_KEY`, a new key so it
starts off for everyone).
Tab and chord looks are picked in the preferences (`CHORD_THEMES` on body[data-chord-theme]).
The page's theme too (`APP_THEMES` in core.js: studio, paper, neon, cubase, vintage, future,
arcade, contrast; body[data-app-theme]): every
colour, corner, gap, shadow and title type in styles.css is a variable, :root holding the studio
and each theme block all of them (`tests/test_styles.py` fails on a colour written elsewhere or a
theme missing one, or a theme core.js and styles.css don't both have). A theme may paint the page
with `--bg-fill` (vintage's wood, future's grid). Every theme also sets `--app-art` (2026-11-29, the user's
ask: a designer's backdrop, subtle, never invasive): soft glows in its own colours and a fine texture
(hairlines, ruled lines, dots, brushed metal), laid over the songs panel and the mix
window with `background-attachment: fixed` so both read as one picture. Static; contrast sets `none`. `--brand-art` does the same behind the toolbar's logo: a soft
glow (light on dark toolbars, a darker shade on light ones) so the silver, blue and gold faders read. Dialogs dim the page behind them only barely (`--dialog-dim`, 8% black: a darker one hid the page); the Atril's overlay keeps `--backdrop`. Scrollbars take `--scroll-thumb` on `--slot`; the page's
own is `<html>`'s, outside the themed body, so `renderAppTheme` copies the colours there. The waveform's canvas reads its `--wave-*` (`readWaveColours`); a strip's tint
is its stem colour mixed into `--strip-bg` (color-mix). Picking a theme also picks the chord look
that goes with it (`APP_THEME_CHORDS`) and puts the tab on its look "theme" (tabs.js
`themeTabColours`: each theme's `--tab-*`, repainted when the theme changes); both can be changed
after. Effects (styles.css "Effects"): short transitions on hover, press, dialogs, the activity card
and a chord coming in, and a view-transition crossfade between themes (applied anyway after 400 ms:
a page not painting never runs it); nothing moves on its own. Off with `body.no-effects` (the
preference) or prefers-reduced-motion.
The stretch marked (`player.loop`: a click on a section, a drag on the waveform, beats marked on
the tab) never turns looping on: only the loop button does. With
loop off, play goes from the stretch's start (when outside it), stops at its end on the audio
clock (`activeRange`: buffer sources get a duration, the stretch nodes a `stop(at)` sent
`RANGE_STOP_AHEAD` before) and goes back to its start. Space or ▶ while a stretch is marked stops
back at its start (`togglePlay`); with none, a plain pause. A click outside the stretch (waveform)
or a plain click on the tab, or Esc, lets it go. The loop button's own eight seconds (nothing
marked) go when it is turned off (`autoLoop`). The trainer turns the loop on when it starts.
A stretch dragged on the waveform snaps to bar lines (`snapLoop`, Alt: free): the tab's
(`tabBarTimes`) when one is lined up, else 4 tracked beats from each section's start
(a song the tracker still reads at double or 4/3 tempo gets wrong bars).
Ctrl + wheel zooms the waveform (`waveView`, up to `WAVE_ZOOM_MAX`; the wheel pans, the xN
button resets, the view turns the page while playing): anything placed on it goes through
`waveFraction`/`waveSeconds`, never `/ player.duration`. The side panel is a drawer at the
right edge (core.js "Side panel"): a card over the views, closed by default; opened by the
BUSCAR button in the toolbar (`#topSideBtn`, which counts the songs waiting in `#topSideCount`;
the edge tab is gone). EXPORTAR… sits beside it in the toolbar (`#exportBtn`). Open, 466 px wide and as tall as what it holds, from
half the work area up (the browser remembers it open). A `hint()` opens it, since hints show
under the search. Play (`togglePlay`, Space too) and a click on the tab close it: it covers the
tab, and the user wanted it out of the way to listen and read (2026-12-03). The tab view has no
tooltip either: its how-to covered the sheet. Under 1200 px wide it sits under the console, always open. Its YouTube search shows only while
YouTube is turned on (core.js "YouTube", `optin.py`: off until the user accepts LEGAL.md 7 in the
`#youtubeDialog`, reached from the preferences' Programa page or the panel's "Activar YouTube…");
off, the panel offers importing audio and that button. Songs waiting to
be separated (`#pendingList`) sit in it under the inputs; once separated they move to the
library list in the songs' column (songs.js `renderPendingSongs`).

Donate (2026-12-03): a quiet "donar" at the brand's bottom right
(`.brand__donate`) opens `#donateDialog`, which offers the author's album on Bandcamp as a
thank-you; the preferences' Programa page offers it too. The URL is set once at the top of
`index.html` (`donate_url`); links open in the browser with `noopener noreferrer`, and the
cover (`img/the-waiting-room.jpg`) is served by the app, so nothing leaves until the user clicks.
