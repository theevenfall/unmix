# UnMIX 1.0 manual

English · [Español](MANUAL.es.md)

UnMIX splits a song into six instruments (vocals, drums, bass, guitar, piano and other) and
lets you practise with it: take out the instrument you play, move the key up or down, play
slower, follow the tab, the chords or the lyrics, and export the mix you made. Everything
runs on your computer: your songs are not uploaded anywhere.

Before you use it, read the [legal notice](LEGAL.md). Use UnMIX only with music you have the
rights to.

## Contents

1. [Install and open](#1-install-and-open)
2. [The first time](#2-the-first-time)
3. [The screen](#3-the-screen)
4. [Bringing in and separating songs](#4-bringing-in-and-separating-songs)
5. [The library](#5-the-library)
6. [Listening and moving around a song](#6-listening-and-moving-around-a-song)
7. [Key, tempo and the trainer](#7-key-tempo-and-the-trainer)
8. [Metronome](#8-metronome)
9. [The console](#9-the-console)
10. [Practising one instrument](#10-practising-one-instrument)
11. [Chords](#11-chords)
12. [Tabs](#12-tabs)
13. [Lyrics and karaoke](#13-lyrics-and-karaoke)
14. [Playlists](#14-playlists)
15. [Export](#15-export)
16. [Atril: a tablet as a music stand](#16-atril-a-tablet-as-a-music-stand)
17. [Preferences](#17-preferences)
18. [Your settings and their copies](#18-your-settings-and-their-copies)
19. [Keyboard shortcuts](#19-keyboard-shortcuts)
20. [What connects to the Internet](#20-what-connects-to-the-internet)
21. [Common problems](#21-common-problems)

## 1. Install and open

The easy way is the installer for Windows or Mac, from the
[latest release](https://github.com/theevenfall/unmix/releases/latest): open it and follow
it (the [README](README.md#download) explains the warning Windows or
macOS shows the first time). It downloads Python and the libraries once, so it needs the
Internet and a few minutes. Then open **UnMIX** from the Start menu (Windows) or
Applications (Mac).

From the source code (and on Linux), installing is in the [README](README.md#run-from-source): you
need [uv](https://docs.astral.sh/uv/) and ffmpeg, then `uv sync` in the program's folder.
To open it:

- **Windows:** `run_web.bat`, or make the "UnMIX 1.0" shortcut once with
  `uv run python -m scripts.make_shortcut` and use that.
- **macOS:** `./run_web.sh`, or make the "UnMIX 1.0" app in `~/Applications` with the same
  command (see [macOS](README.md#run-from-source)).
- **Linux:** `./run_web.sh`.

UnMIX shows a small start-up window, then opens its page in a window of its own (Chrome or
Edge as an app; if you have neither, your browser). If it was already open, it only shows
the page again.

To close it, use the power button (⏻) at the top right. It also closes by itself a little
after you close its window. If a job is running, it asks first.

## 2. The first time

1. **Legal notice.** UnMIX shows it before you use it. To go on you have to accept it;
   otherwise it closes. You can read it again in Preferences › Program.
2. **Demo song.** If the library is empty, it offers once to download a demo: "Mind on The
   Run" by The Evenfall, already separated, with its tab and its cover (about 80 MB, from
   GitHub). If you say no, it doesn't ask again; you can get it later from Preferences ›
   Program. It belongs to The Evenfall, all rights reserved: only for practice inside UnMIX
   ([DEMO-LICENSE.md](DEMO-LICENSE.md)).
3. **Optional features.** YouTube, the BS-RoFormer model, AI beat tracking and
   word-by-word lyrics come turned off. Each one is turned on in the preferences, after you
   accept its own notice (see [section 20](#20-what-connects-to-the-internet)).

## 3. The screen

- **Top:** the logo, the counter (time and bar), the waveform of the song playing and the
  view buttons: **SECTIONS**, **CHORDS**, **TAB**, **LYRICS**. Then **SEARCH** (opens the
  panel to import, search and separate), **Export…**, the preferences' gear (⚙) and the
  power button.
- **Left column:** the **playlists** at the top, the **LIBRARY** with your separated songs
  below. At the bottom, the cover and name of what is playing.
- **Centre:** the **console** (a strip per instrument, the click and the output), the
  transport (previous, −10 s, play, +10 s, next), **KEY**, **TEMPO**, **Train…**, the
  **PRACTISE** buttons and, below, the chord grid with its diagrams.
- **Right:** the view you picked at the top: the tab, the chord sheet or the lyrics.

Drag the borders between the columns to change their widths. The language and the colour
theme are in Preferences › General.

## 4. Bringing in and separating songs

Separating is the slow step: it is done once per song, and the result stays in the library.

1. Press **SEARCH**, then **Import audio…**, and pick one or more files (mp3, wav, flac,
   ogg, opus, m4a, aac).
2. The songs show up as **PENDING**. You can reorder them, remove them, or skip one while
   it is being separated.
3. Press **Separate**. Each song shows its progress (downloading, separating, separated ✓).
   Up to 20 are separated per job, and **Cancel** stops the job.
4. When it ends, each song moves to the **LIBRARY**.

**Separation model** (Preferences › Separation and analysis):

- **Demucs** is the default: fast, with a free licence.
- **BS-RoFormer SW** is optional: it usually sounds cleaner on vocals, drums and bass, but
  it is about five times slower and meant for an NVIDIA GPU. Its weights are a third
  party's (about 700 MB, unknown licence): to turn it on you have to accept its notice,
  and only then are they downloaded. It is not available on a Mac.

UnMIX uses the GPU if there is one (NVIDIA or Apple), else the CPU. On the CPU, Demucs takes
about as long as the song.

**YouTube** (optional): with YouTube turned on (Preferences › Program, accepting its
notice), the SEARCH panel lets you search or paste a link. Before you download anything,
make sure you have the right to: YouTube's terms and the author's rights still apply.

## 5. The library

- **Artists / Songs:** two ways to see the library. In Artists, a click opens or closes
  each one's songs.
- **Search the library** filters as you type. The drop-down sorts by artist, recent, A–Z or
  length; ⇅ reverses the order.
- **Double click** (or Enter) on a song: open it to listen.
- **Picking several:** Ctrl + click adds one, Shift + click picks a range, Ctrl + A picks
  every one shown.
- **Right click:** listen, rename (artist and track), add to the playlist, export, import
  the cover, import the artist's logo or picture, and delete from the library.
- **Covers and pictures:** UnMIX doesn't look them up on the Internet; you import them
  (JPEG or PNG) and the app lets you crop them.
- **Deleting** removes the song with its stems; to use it again it has to be separated
  again.

**Disk space** (Preferences › Library): each song takes about 80 MB (six stems as MP3 320).
Past the limit you choose, the songs used longest ago are deleted by themselves. There you
can also **move the songs' folder** (to another disk, say): UnMIX moves them all.

## 6. Listening and moving around a song

- **Play / pause:** the transport's ▶ button or the space bar.
- **The waveform** at the top shows the whole song:
  - a click moves the cursor there;
  - dragging marks a loop by bars; with Alt, a free loop;
  - Ctrl + wheel zooms in or out.
- **L** turns the loop of what is marked on or off.
- **SECTIONS** shows the song's parts (intro, verse, chorus…) below the waveform, found by
  themselves. A click on a part loops it; **,** and **.** go to the previous or next part.
- **← / →** move one bar, **↑ / ↓** four bars, **Home** goes back to the start and **N**
  goes to the playlist's next song.

The first time you open a song, UnMIX analyses it (beat, tempo, key, chords and parts). It
takes a few seconds and is kept.

## 7. Key, tempo and the trainer

- **KEY** transposes every instrument but the drums from −5 to +5 semitones, without
  changing the tempo. Ctrl + click goes back to the original key. Keys: **−** and **+**.
- **TEMPO** changes the speed without changing the key; it shows in BPM. − and + move it 5
  BPM, a double click lets you type one and Ctrl + click goes back to the original. Keys:
  **[** and **]**.
- You hear the changes at once. An export works them out again at a higher quality, so the
  file may sound slightly different from what you heard.
- **Train…** repeats the loop and raises the tempo every few passes, up to the limit you
  choose: you pick the tempo it starts from, how much it rises, how many passes it plays at
  each tempo and where it stops. With no loop marked, it takes the next 8 seconds.

## 8. Metronome

The console's **Click** strip is a metronome that follows the song's own beats, also at
another tempo or in a loop.

- **Click** (key **K**) turns it on or off; it starts muted. Its fader sets its volume.
- **Count 4** (key **C**) plays four clicks before the music starts.
- The **click's note value** (quarter, eighth, sixteenth…, dotted or in triplets) is picked
  with the note button on the Click strip; each song keeps its own.

## 9. The console

Each instrument has its strip:

- **S** (solo) and **M** (mute). Solo lets only those strips play.
- **Fader** from −60 to +12 dB; a double click goes back to 0 dB. Above it, the **pan**; a
  double click or Ctrl + click centres it.
- **Meter** and **peak**: a click on the peak's number resets it.
- **INSERTS:** two places for effects on each strip. A click on an empty one puts an **EQ**
  (equaliser), a **COMP** (compressor) or a **LIMITER** there; a click opens it, Ctrl +
  click bypasses it and a right click changes or removes it.
- **Output:** everything's output, with its own EQ, COMP and LIMITER. **Mute all** silences
  the mix and the click.
- **Guitar L · C · R:** if a song has different guitars on each side, the guitar strip can
  be split into left, centre and right (it takes a few seconds), and joined again.

From the keyboard: the numbers **1…0** pick a strip (Shift + number adds another), **S**
and **M** solo or mute the picked ones, and **Esc** lets them go.

**Each song keeps its settings:** faders, mute, solo, pan, inserts, key and tempo are kept
with the song you are listening to. A dot next to its name in the library says it has its
own settings.

## 10. Practising one instrument

The **PRACTISE** buttons (Guitar, Bass, Drums, Vocals, Piano) silence that instrument in
**every** song while they are on, without touching their settings: you move from song to
song and your instrument stays out. Shift + click adds another. They are never kept nor
exported.

## 11. Chords

- The **chord grid** (below the console) shows the chord playing and the ones coming, with
  their diagrams.
- **CHORDS** shows the song's sheet, part by part, like a songbook:
  - a click on a part's letter loops it;
  - a click on a bar plays the song from there;
  - you can give each part a name (Verse, Chorus…);
  - **Capo** shows the shapes to play with a capo; UnMIX suggests one when it helps.
- The chords come from the audio, or from the tab if one is lined up. They are a help: in
  busy passages they can be wrong.

## 12. Tabs

**TAB** shows the song's tab instead of the view before, drawn as in Guitar Pro.

- **Import tab:** pick the song's Guitar Pro file (.gp3, .gp4, .gp5, .gpx or .gp). UnMIX
  lines it up with the audio by itself.
- **Folder…:** if you keep your tabs in a folder, point to it once; each song without a tab
  looks for its own there by title and artist.
- The bar playing is marked and kept in view. A click on a note jumps there.
- **◀ ▶** change the track; **Two tracks** shows another beside it.
- **Shift the tab** (±1 beat or bar) corrects the alignment if needed.
- **Transpose** and **Tuning** follow the song's key or change it for that tab.

Tabs belong to whoever wrote them: use them for your own practice.

## 13. Lyrics and karaoke

- **LYRICS** shows the lyrics line by line, with the chords above the word where they
  change. A click on a line plays the song from there.
- The lyrics come from the tab if it has them, or are looked up on **LRCLIB** (a public
  lyrics service) when you open the view. **Search again** tries again; **Import lyrics**
  loads a .lrc (timed) or .txt file.
- **Word-by-word lyrics (AI, optional):** places each word in the separated vocals. It
  uses Meta's MMS model (1.3 GB, non-commercial licence): turn it on in Preferences ›
  Separation and analysis, accepting its notice.
- **KARAOKE** puts the lyrics large and full screen, to sing away from the screen, with
  what comes next and how long until the voice is back. **Esc** leaves.

## 14. Playlists

- Drag songs from the library to the list, or use "Add to the playlist" on a right click.
- **▶ Play** plays all of it; **N** goes to the next. A double click or Enter on a song
  plays from there, **Alt + ↑ ↓** moves it and **Del** removes it.
- **Save** keeps the list with each song's settings. The **···** menu renames, deletes or
  saves a copy. If you switch lists without saving, UnMIX asks.
- The list can be **undocked** into a floating window and docked again.

## 15. Export

**Export…** (at the top, or on a right click on library songs) makes a ZIP with the songs
you pick:

- **Mix:** one file per song, as it sounds in the console (mutes, solos, faders, key and
  tempo).
- **Stems:** the six instruments apart, with key and tempo applied.
- **Same for all** uses the same settings for every song; **Per song** uses each one's.
- In the songs' table you pick, for each one, which instruments come out and whether the
  **click** goes in (mixed in, or a file of its own with Stems).
- **With the inserts (EQ, COMP, LIMITER):** unticked, the files come out with no effects.
- Files are MP3 at 320 kbps. Before exporting, the panel shows which file each song will
  give.

The PRACTISE modes are never exported. What you export is still its authors' music: don't
publish or share it without permission.

## 16. Atril: a tablet as a music stand

An Android tablet with Chrome, on the same network as your computer, can show the tab, the
drums or the lyrics while you play, and control playback. It comes turned off: turn it on
in Preferences › Atril (tablet), where you also pair the tablet with a QR code. The
connection stays on your local network, encrypted, and only with the tablets you paired.
That page's help explains each step.

## 17. Preferences

The gear (⚙) opens the preferences, in pages:

- **General:** language, looks (colour theme, artist logos, gentle visual effects) and full
  screen.
- **Tabs and chords:** the tab's and the chords' style, the line that follows the tab, the
  beat dot, and what is taken from a lined-up tab (chords, beat, sections).
- **Separation and analysis:** the separation model, BS-RoFormer SW, AI beat tracking (Beat
  This!) and word-by-word lyrics (MMS).
- **Library:** the space it takes, the limit and the songs' folder.
- **Your settings:** copies of your lists and settings (see the next section).
- **Atril (tablet):** the tablet on the local network.
- **Program:** the version, YouTube, the demo song, the legal notice and the log of what
  the program did.
- **Shortcuts:** every keyboard shortcut.

## 18. Your settings and their copies

Your lists, inserts, looks and each song's settings live in the browser and are copied by
themselves to UnMIX's server (on your computer) every minute. In Preferences › Your
settings you can:

- **Download a file** with all of it, and **Import a file…** to get it back;
- see the **sessions on the server**, bring one in, rename it or delete it.

If you open UnMIX in a browser with no settings, it offers to bring in a saved session or
to start a new one.

## 19. Keyboard shortcuts

| Keys | What they do |
|---|---|
| Space | Play / pause |
| Home | Back to the start |
| N | Next song |
| L | Loop |
| ← / → | One bar back / forward |
| ↑ / ↓ | Four bars back / forward |
| , / . | Previous / next part |
| K | Click |
| C | Count-in |
| [ / ] | Tempo slower / faster |
| − / + | Key lower / higher |
| 1…0 | Pick a strip by its number |
| Shift + 1…0 | Add a strip to the picked ones |
| S / M | Solo / mute the picked strips |
| Esc | Let the picked strips go |
| Drag on the waveform | Mark a loop by bars |
| Alt + drag | Mark a free loop |
| Ctrl + wheel | Zoom the waveform in or out |
| Enter (playlist) | Play from that song |
| Alt + ↑ / ↓ (playlist) | Move the song up / down |
| Del (playlist) | Remove it from the list |
| Enter (library) | Listen to the song |
| F2 (library) | Rename it |
| Del (library) | Delete the picked ones |
| Ctrl + A (library) | Pick every one shown |

The list is also in Preferences › Shortcuts.

## 20. What connects to the Internet

UnMIX works on your computer, and its server only answers that computer (the Atril, if you
turn it on, your local network). It goes to the Internet only for this:

| What for | Where | When |
|---|---|---|
| Demucs model (55 MB) | its publishers | the first separation |
| BS-RoFormer SW, Beat This!, MMS | their publishers, Hugging Face | only if you turn them on, the first time they are used |
| YouTube (search and download) | YouTube | only if you turn it on and use it |
| Updating yt-dlp | PyPI | only if you ask |
| Lyrics | LRCLIB | when you open LYRICS for a song without lyrics |
| Demo song | GitHub | only if you ask for it |

Every model downloaded is checked (SHA-256) before it is used. Nothing you separate, listen
to or export leaves your computer. Details in the [legal notice](LEGAL.md), sections 7 to
9 and 12.

## 21. Common problems

- **It doesn't start and says ffmpeg is missing:** install it (see
  [Requirements](README.md#run-from-source)) and open a new terminal.
- **It says the port is in use:** another UnMIX is open; close it with its power button.
- **Separating is very slow:** without a GPU, Demucs takes about as long as the song;
  BS-RoFormer, much longer. Preferences › Separation and analysis shows which device each
  model uses.
- **YouTube fails:** YouTube changes often; Preferences › Program can update yt-dlp (it
  applies when UnMIX restarts).
- **The tab is out of time:** use "Shift the tab" (±1 beat or bar).
- **The disk fills up:** lower the limit in Preferences › Library, or move the songs to
  another disk.
- **Something odd:** Preferences › Program opens the log; the cause is usually there. If
  you open an issue on GitHub, paste what it says (it doesn't include your songs).
