# The library: names, covers, artists, selection, playlists

The songs panel: naming, covers and band logos, importing pictures, selecting, renaming, playlists and the library folder.


Plain names (`names.py`, 2026-11-28): every name found automatically
(YouTube's tags, a title, a file name) is cleaned when read, never stored, so older songs read
the same and a rollback is one revert. Tracks lose release notes ("(Remastered 2009)", "- 2011
Remaster", "[Album Version]", "(Studio Version)", "(feat. X)", a file's "01 - "); what names
another recording stays ("Live", "Acoustic", "Remix", "Radio Edit", "(2019 Mix)"). Artists lose a
leading "The" (sorting: "Evenfall" under E), a "feat. X" and YouTube's " - Topic"/"VEVO".
Commas stay ("Paper, Ink & Lanterns"), so do "Los"/"La" (they are part of Spanish names). A name the
user typed (`rename`) is kept as written. Artist pictures are keyed by a hash of the name, so
`covers.carry_renamed_artists()` (once per process, before `/api/library`) copies a
picture kept under the old name ("The Evenfall") to the new one; the old files stay.
On a library of 104 songs two names changed.

Library (songs panel): songs named by `stem_cache.song_names` (YouTube's artist/track, else
"Artist - Track" read from the title, "(Official Audio)"-like extras and file extensions off),
listed by artist then track, each with its cover. Covers and artist pictures are only what the
user imports (`covers.py`): nothing is looked up online (the public version dropped the Apple,
YouTube-thumbnail, Deezer and TheAudioDB lookups, and the background scan, 2026-12-04).
Two views (`libraryView.mode`, kept in localStorage): artists by default (songs.js "The artists
view": a row per artist, a click opens its songs under it, a search opens every artist it finds,
a right click selects all its songs), or every song in one list. Artist names show in capitals
(CSS). An artist row shows its band's logo or its picture, if one was imported (kept per artist
in `work_dir()/artists`, id = hash of the name; `/api/library` gives `artist_id`/`artist_picture`,
`/api/artists/<id>/picture?v=<artist_version>` serves it: the version is in the address because a
logo replacing a photo under the same address showed as the old photo). songs.js "Band logos" draws
a logo on a canvas cut to its ink and centred (files keep uneven transparent margins: logos sat
low), dark logos inverted (`LOGO_DARK`); five looks in the preferences (`LOGO_STYLES`, floating by
default, body[data-logo-style]; the flat black plate read as ugly). Its songs keep their covers.
A cover or an artist's picture is imported by hand (the song menu's "Importar la tapa…", an
artist row's "Importar el logo o la foto…", a right click on the CD case), in one dialog
(songs.js "Importing a picture"): drawn on a canvas via `createImageBitmap` (the CSP refuses
blob: images), a crop box moved and resized by its corners (square, free for a logo), sent
cropped as JPEG (a logo as PNG) to `POST /api/library/<key>/cover/upload` or
`/api/artists/<aid>/upload` (multipart `image`, `logo`; JPEG/PNG by magic,
`covers.UPLOAD_MAX_BYTES`), replacing any.
The playlist sits first in the songs' column, the library's tools and list under it.
Its head is the list's name (the picker, dressed as the column's titles) and its tools as icons:
add the selected songs, Guardar (lit while there are changes), the lists' window, a round ▶, float.
Its rows are one line a song (number, name, artist, length; the ✕ on hover or focus), so many fit;
under the pointer the number gives way to a grip. A focused row takes Alt + ↑ ↓ (moved, the focus
with it), Enter (plays from it) and Delete (out); the page's own arrows stay out of it. Under the
rows, `#playlistCount` says how many songs and how long (lengths at 100 %), and while the list
plays from one of them what is left (`playlist.after`, summed when the list is drawn; the song's
own part every frame, the text set only when it changes). Docked, a divider under them
(`#playlistSplit`, drag or ↑ ↓, a double click undoes it) gives the rows a height of their own,
kept as `rows` with the window's place.
The button at the end of its head (songs.js "Floating playlist") moves the same section out of the
column into a window over the page, like an insert's (`dragPluginWindow`, z-index under theirs):
dragged by a title bar of its own (`playlistTitleBar`, shown only while floating: the head is
mostly the list picker, and a press meant to move the window opened it) or the head's free
space, resized by its corner (CSS `resize`), with the song playing (cover, names, a
bar a click seeks on) and a transport of its own (⏮ −10 ▶ +10 ⏭, the page's functions). The same
button docks it back. Floating or not, where and how big it is are kept in localStorage
`stem_remover.playlist_window` (cleaned on read, placed back inside the window). Its bar is the
song's waveform (`player.peaks` on two canvases, the played one in the fill; always the whole song,
so its fractions are of the duration, not `waveFraction`'s) with the song's parts under it
(`sectionsOfSong`, a click goes to a part's start, the one playing marked; drawn again from
`renderSections`). Its top takes the cover's colour (`tintFromCover`: the hue band holding most
vivid pixels, so a red and cyan cover is red or cyan, not the grey their average was; held to 30-62 %
saturation and 36-50 % lightness, mixed into the panel, so names read as on the plain one; a grey
cover stays grey, no cover takes its initials' hue).
The list selects like a file list (songs.js "Selecting": click, Ctrl/Shift + click over the rows
on screen, `visibleSeparated`, Ctrl + A all shown; no "select all" box; the
selection is `song.checked`, what Exportar exports) and acts through a right-click menu
(`#songMenu`: listen, rename, playlist, export, delete; a double click plays). Searching and
importing sit atop the side panel (`.songs__inputs`), the songs' column holds only lists.
A song can be renamed (menu or F2: `POST /api/library/<key>/names`, kept as
meta.json `names`, apart from YouTube's tags; a part left "" goes back to the name found).
The new names also match its tab, and lyrics not found are looked for again under them.
A playlist over the list (songs.js "Playlist": dragged in or added from the menu, reordered,
played one after another via `songEnded`). Lists are saved by name (songs.js "Saved playlists",
localStorage `PLAYLISTS_KEY`, cleaned on read): each song with its per-song settings and COMP;
loading one puts them back and turns settings per song on. The picker is the only way to open
one (the saved lists, and "＋ Lista nueva", empty); Guardar saves onto the list shown (a new one
asks for a name; an existing name asks before replacing) and lights up while it has changes
(`listDirty`: songs, order, or any song's settings or inserts, both sides cleaned alike by
`listEntryText` so a list read back compares equal). Picking another list with changes asks
Guardar / Descartar / Cancelar (`askListChanges`); Descartar also puts the songs' settings back as
saved. A small button opens the lists' window: rename, delete, save the open one as a copy. The
tablet never opens another list over changes (`playlist_load`). The user's design, 2026-11-29. The
column has no title bar: LISTAS DE REPRODUCCIÓN and BIBLIOTECA (`#libraryHead`) are `.section-head`s. The songs' folder can be another (`set_library_dir`, settings.json
`library_dir`, read by `root()`): picking one moves every song there, all or none (`_move_songs`: renames on the same disk, put back if one fails; on another disk every song is copied to `<key>.partial` first, after a free-space check, and only then renamed and the originals removed; the setting is saved last). A copy that died halfway once counted as "kept" on the retry and broke the song.

The demo song (`demo.py`, decided 2026-12-04): "Mind on The Run" by The Evenfall,
separated, with its tab (second track 2) and the album's cover, is a zip in the GitHub release
(`demo.URL`), never in the repository: all rights reserved (`DEMO-LICENSE.md`, LEGAL.md 6 and
8). `scripts.make_demo_pack SONG_FOLDER COVER OUT.zip` builds it from a library folder, the
same bytes every run (fixed entry times), and prints the `SHA256` and `SIZE` to pin in
`demo.py`; until both are set the demo is not offered (`available()`). The page offers it once
after the legal notice when the library is empty (core.js "Demo song"); closing the offer
without taking it saves `settings.json` `demo: "declined"`, a finished install `"installed"`,
and either stops the offer for good (Preferences › Programa keeps a button). The download goes
through `downloads.download_verified` to `.stem_remover_tmp/`; the zip must hold exactly
`manifest.json`, `LICENSE.txt`, `cover.jpg`, `stems/<stem>.mp3` and the manifest's tab, each
checked (MP3 and JPEG magic, size caps, the manifest's types), unpacked into a scratch folder
and moved in whole by `stem_cache.adopt` under the fixed key `demo.KEY`. The page polls GET
`/api/demo` once a second while it runs. The published pack (2026-12-04) is the album's 24-bit master separated with Demucs
(19 s on the RTX 5060 Ti) and the author's tab with its track names made generic ("Guitarra
1", "Bajo"...: they named the band's members) and one text likewise: 82,108,633 bytes,
nearly all of it the six MP3 320 stems. A rebuild must ship that same cleaned tab.
