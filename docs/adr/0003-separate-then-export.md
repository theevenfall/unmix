# ADR 0003: Separate, then export each song its own way

- Status: accepted
- Date: 2026-10-30

## Context

One "Process" button downloaded, separated, mixed and exported every song with the same
settings. Separating is slow (minutes per song, GPU) and only needed once per song and model,
since the stems are cached; mixing and exporting take seconds and are worth repeating with
other settings. Users wanted to separate first, listen, set each song up differently and
export only some songs.

## Decision

1. **Two endpoints, two buttons.**
   - `POST /api/separate` downloads and separates into the stem cache, exporting nothing. Its
     final event lists each song's cache key or error, in the order sent.
   - `POST /api/export` takes cache keys, each with its own settings (mute, solo, faders,
     key, tempo), plus one mode and format. It builds the ZIP from the cache.
   - `/api/process` (one shot, same settings for all) stays for API clients.
2. **Reuse the pipeline.**
   - `process_job` takes one `SongSettings` per song.
   - `CachedSource` is a source that needs no download, so exporting goes through the same
     "cached" path that already restored, transformed, mixed and encoded.
   - A song the cache evicted in between fails alone (`not_cached`) and goes back to
     pending.
3. **The page keeps one list of songs with a state.**
   - States: pending or separated, ticked, exported, own settings.
   - Exporting unticks what was exported, to avoid exporting it again by mistake.
   - Settings per song are opt-in. While on, the console edits the selected song and plays
     it, so what is heard is what gets exported.

## Consequences

- Re-exporting with other settings never re-separates, and the user decides what to export.
- Separated songs survive a reload: `GET /api/library` lists the cached ones and the page
  adds them, unticked (added after this ADR; the cache now records each song's model).
  Removing a song from the list doesn't delete its stems, so it comes back on reload.
- Mode and format remain the same for the whole export.
