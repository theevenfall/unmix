# The stem cache

How separated stems are stored (MP3 320, V0 for quiet stems, old FLAC variants), the size limit and its lock.


Separated stems are cached in `work_dir()/stems` (`stem_cache.py`) as MP3 320 (the
user's choice: a quarter of the space; the six stems summed sit 35.5 dB over the coding
noise; ffmpeg and Chrome both drop the encoder delay, sample-exact, measured), divided by
a per-variant `scale`, keyed by link or file hash. Variants from before hold 24-bit FLAC
(meta.json without `"format"`): still read, and `convert_old()` re-encodes them in a
background thread at startup, keeping their LRU time. A stem whose loudest second is under
`QUIET_DB` (-50 dBFS: bleed, a piano in a rock song) goes at LAME V0 instead, ~1/10 the size,
noise under -90 dBFS (measured; at -42 dBFS it saved only 22%). LAME 3.100's V0 aborts on some such stems
(`vbrquantize.c` assertion, seen on four songs' piano): `audio.encode` then codes them at 320. The page always exports MP3 320 (the
user's choice); the API still takes "wav" and "flac". Past
the limit (the preferences' BIBLIOTECA sets it, kept in `work_dir()/settings.json`;
`STEM_REMOVER_CACHE_GB` overrides it and locks the field; default 8) LRU variants go first, then whole songs; a song
pinned by `pinned()` (being restored or stored) never goes. "Used" is the folder's modification time: a song's own files (cover, lyrics, analysis, names, harmony) are written under `_keeping_use`, which puts it back (on NTFS any file written there moved it: a scan that wrote a file in every song once made them all the most recent). `_lock` guards only folder
moves, deletes and pins: never encode/decode under it. A test that must run Demucs
needs a fresh work dir.
The browser preview (`/api/preview`, Web Audio) plays those files times `scale`, in a
context at their rate (`STEM_RATE`, 44.1 kHz: no resampling on decode).
