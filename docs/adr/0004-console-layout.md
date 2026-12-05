# ADR 0004: A mixing-console layout around four steps

- Status: accepted
- Date: 2026-10-30

## Context

After ADR 0003 the page had grown piece by piece:
- a header with a clock and a status line;
- a row of stage values under it;
- the console;
- an always-open event panel at the bottom.

The players and export settings sat inside the console. This left three problems:
- nothing said which step came next;
- a long separation showed no progress song by song;
- the faders were small, while the page spent room on logs.

A mockup inspired by DAW mixers (Pro Tools) was drawn and approved by the user before any
code changed.

## Decision

1. **Three columns that fill the window:**
   - the songs (add, separate, the list);
   - the console;
   - a panel for playback and export.

   Under 1200 px wide, the panel goes below the console. Under 960 px, the songs take a
   whole row too.
2. **Channel strips like a hardware console.** Each stem is a strip that grows with the
   window:
   - inserts showing its key and tempo;
   - solo and mute;
   - a fader with marks from +12 to −60 dB, on a native range input so the keyboard
     still works;
   - stereo meters with peak hold.

   The master shows only meters and peak.
3. **The four steps live in the header:** `1 Add · n`, `2 Separate · n pending`,
   `3 Adjust`, `4 Export · n ticked`. The current one is marked. They are computed from
   the song list, never stored.
4. **Activity moves to one line at the bottom:**
   - the current step's text, its percent from 0 to 100 and the elapsed time;
   - stage chips (`AUDIO · SEPARATE · MIX · ZIP`);
   - Cancel.

   The event log opens on demand. Each pending song shows its own progress while it
   is separated.
5. **No new dependencies.** Plain HTML, CSS and JavaScript, under the same rules:
   - text from `i18n.js`;
   - no inline styles or scripts;
   - POSTs through `postApi()`;
   - every new behaviour checked in the browser harness.

## Consequences

- The faders get most of the height, and the next action is always visible.
- The log is one click away instead of always on screen. Errors still show in the activity
  line.
- The page is built for a desktop window. Narrow windows stack the panels and scroll; the
  console scrolls sideways under ~650 px.
- The layout was checked with headless-Chrome screenshots at 1366, 1180, 940, 760 and
  500 px. There is no automated visual test: a layout regression shows only by looking.
