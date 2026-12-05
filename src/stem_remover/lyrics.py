"""A song's lyrics, line by line, lined up with its vocals.

Where they come from: LRCLIB (lrclib.net, free, no key), searched once per song
by its artist and track (only those words leave the computer), or a file the
user imports (.lrc with times, or plain .txt), or, where LRCLIB has none, the
words the song's tab sings (source "tab"; a new lookup may replace them). Either is kept in the song's
"lyrics.json" next to meta.json, parsed into lines; a search that finds nothing
is remembered too ({"source": null}), so the network is asked once per song
unless the user asks again.

LRC times are per line (some files also time each word, "<mm:ss.xx>word") and
may be off the separated song: another edit, a late intro. `align` finds the
constant shift that puts the lines' starts where the vocals stem starts singing,
then pulls single lines (at most `LINE_REACH`) onto a nearby vocal entry. Lines
with no times (a .txt) are spread over the time the vocals sing, by length.
The page adds the user's anchors on top (a right click on a line).

Word by word (`words_for_song`, asked for by the page unless turned off): a
speech aligner (wordsync/) times every word against the vocals, once per song,
in a process of its own; kept as "wordsync" beside "align".
"""

import contextlib
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

import numpy as np

from . import audio, devices, stem_cache, wordsync

log = logging.getLogger(__name__)

LRCLIB_SEARCH = "https://lrclib.net/api/search"
VERSION = 2  # of the alignment: bump when it changes, stored ones are redone
MAX_BYTES = 256 << 10  # an imported file; lyrics are a few KB
MAX_LINES = 2000
MAX_LINE = 500  # characters
EXTENSIONS = ("lrc", "txt")
DURATION_SLACK = 8.0  # s: LRCLIB entries further from the song's length are other edits

# Alignment against the vocals stem.
_RATE = 8000
_HOP = 160  # 20 ms frames
_FRAME = 0.02
_REACH = 10.0  # s: the largest constant shift looked for
_WINDOW = 0.4  # s: before and after a line's start
LINE_REACH = 0.8  # s: how far one line may move on its own
_SILENT_DB = -60.0  # frames quieter than this never sing
_MIN_GAIN = 0.03  # a shift must beat no shift by this much (score 0-1.5)

_TIME = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
_WORD_TIME = re.compile(r"<(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)>")
_TAG = re.compile(r"^\[([a-z#]+):(.*)\]$", re.IGNORECASE)


def _seconds(minutes, seconds):
    return int(minutes) * 60 + float(seconds.replace(":", "."))


def _clean(text):
    return " ".join(text.split())[:MAX_LINE]


def _words(text, start):
    """[[seconds, words]] of an enhanced LRC line, or None when it has no word
    times; what comes before the first word time starts with the line."""
    parts = _WORD_TIME.split(text)
    if len(parts) < 3:
        return None
    words = [[start, _clean(parts[0])]] if _clean(parts[0]) else []
    for i in range(1, len(parts) - 1, 3):
        word = _clean(parts[i + 2])
        if word:
            words.append([round(_seconds(parts[i], parts[i + 1]), 3), word])
    return words or None


def parse(text):
    """Lines of an LRC file or plain text: (lines, synced).

    Each line is {"t": seconds or None, "text": str, "words": [[s, word]] or
    None}; timed lines come sorted by time, an empty timed line marks where
    the singing stops. `synced` is whether any line had a time; plain text
    keeps its order and its non-empty lines.
    """
    offset = 0.0
    timed, plain = [], []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        raw = raw.strip()
        tag = _TAG.match(raw)
        if tag and not _TIME.match(raw):
            if tag.group(1).lower() == "offset":
                with contextlib.suppress(ValueError):  # ms; positive: earlier
                    offset = float(tag.group(2).strip()) / 1000
            continue
        times = []
        while match := _TIME.match(raw):
            times.append(_seconds(*match.groups()))
            raw = raw[match.end() :].strip()
        words = _words(raw, times[0]) if times else None
        line = _clean(_WORD_TIME.sub(" ", raw) if words else raw)
        if times:
            # A line sung more than once ([00:20][01:00]) keeps its word times
            # as distances from the line's start.
            timed.extend(
                {
                    "t": t,
                    "text": line,
                    "words": [[w + t - times[0], x] for w, x in words]
                    if words
                    else None,
                }
                for t in times
            )
        elif line:
            plain.append({"t": None, "text": line, "words": None})
    if not timed:
        return plain[:MAX_LINES], False
    timed.sort(key=lambda line: line["t"])
    for line in timed:
        line["t"] = round(max(0.0, line["t"] - offset), 3)
        if line["words"]:
            line["words"] = [
                [round(max(0.0, t - offset), 3), w] for t, w in line["words"]
            ]
    while timed and not timed[0]["text"]:  # an empty first line says nothing
        timed.pop(0)
    return timed[:MAX_LINES], True


def decode_text(data):
    """An imported file's text: UTF-8 (a BOM dropped), else Windows' Latin-1."""
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


# --- LRCLIB -----------------------------------------------------------------------

_USER_AGENT = "UnMIX (local music practice app)"
_TIMEOUT = 10  # s
_MAX_ANSWER = 2 << 20  # bytes


def _get(url, accept="*/*"):
    request = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": accept}
    )
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:
        data = response.read(_MAX_ANSWER + 1)
    if len(data) > _MAX_ANSWER:
        raise ValueError(f"over {_MAX_ANSWER} bytes: {url}")
    return data


def _name_words(text):
    plain = (
        unicodedata.normalize("NFKD", str(text or ""))
        .encode("ascii", "ignore")
        .decode()
    )
    return set(re.findall(r"[a-z0-9]+", plain.lower())) - {
        "the",
        "a",
        "el",
        "la",
        "los",
        "las",
    }


def _name_match(wanted, found):
    """How much of `wanted`'s words `found` has, 0 to 1."""
    want = _name_words(wanted)
    return len(want & _name_words(found)) / len(want) if want else 0.0


def lrclib(artist, track, duration):
    """(lrc text, synced, instrumental) of LRCLIB's best entry for the song,
    or None when it has none that matches its names and length."""
    if not track:
        return None
    query = {"track_name": track}
    if artist:
        query["artist_name"] = artist
    url = f"{LRCLIB_SEARCH}?{urllib.parse.urlencode(query)}"
    answer = json.loads(_get(url, "application/json").decode("utf-8"))
    if not isinstance(answer, list):
        return None
    best, best_rank = None, None
    for entry in answer:
        if not isinstance(entry, dict):
            continue
        names = _name_match(track, entry.get("trackName"))
        if artist:
            names += _name_match(artist, entry.get("artistName"))
        if names < (1.6 if artist else 0.8):
            continue
        length = entry.get("duration")
        off = (
            abs(float(length) - duration)
            if isinstance(length, int | float) and duration
            else 0.0
        )
        if off > DURATION_SLACK:
            continue
        synced = (
            isinstance(entry.get("syncedLyrics"), str) and entry["syncedLyrics"].strip()
        )
        plain = (
            isinstance(entry.get("plainLyrics"), str) and entry["plainLyrics"].strip()
        )
        instrumental = entry.get("instrumental") is True
        if not (synced or plain or instrumental):
            continue
        # Synced lyrics first, then the closest length, then the best names.
        rank = (not synced, not (plain or synced), round(off), -names)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best = (
                entry["syncedLyrics"] if synced else entry.get("plainLyrics") or "",
                bool(synced),
                instrumental and not (synced or plain),
            )
    return best


def _record(source, text):
    lines, synced = parse(text)
    return {
        "source": source,
        "tried": time.time(),
        "synced": synced,
        "instrumental": False,
        "lines": lines,
        "anchors": [],
        "align": None,
    }


def fetch(key):
    """Look the song's lyrics up on LRCLIB and keep what is found, or the
    miss. Returns the stored record (see `for_song`), or None if the song
    left the cache."""
    meta = stem_cache.lookup(key)
    if meta is None:
        return None
    artist, track = stem_cache.song_names(meta)
    try:
        found = lrclib(artist, track, meta.get("duration") or 0)
    except Exception as e:  # a network problem or an odd answer: a miss, kept
        log.info("LRCLIB had no lyrics for %r: %s", meta.get("title"), e)
        found = None
    if found is None:
        record = {"source": None, "tried": time.time()}
    else:
        text, _synced, instrumental = found
        record = _record("lrclib", text)
        record["instrumental"] = instrumental
        log.info(
            "Lyrics for %r from LRCLIB (%d lines)",
            meta.get("title"),
            len(record["lines"]),
        )
    return record if stem_cache.write_lyrics(key, record) else None


def store_import(key, text):
    """Keep an imported file's text as the song's lyrics: the record, or None
    if the song left the cache."""
    record = _record("import", text)
    return record if stem_cache.write_lyrics(key, record) else None


def store_tab(key, lines):
    """Keep a tab's lyrics (its vocal track's words, line by line, as plain
    text) as the song's, where LRCLIB found none: the record; None if the song
    left the cache or already has lyrics (they are never replaced so)."""
    stored = stem_cache.read_lyrics(key)
    if stored is not None and stored.get("source"):
        return None
    record = _record("tab", "\n".join(lines))
    return record if stem_cache.write_lyrics(key, record) else None


# --- Alignment ----------------------------------------------------------------------


def _activity(vocals):
    """How much the voice sings per 20 ms frame, 0 to 1 (soft: 0 at 35 dB under
    its loud parts, 1 at 15 dB under)."""
    frames = len(vocals) // _HOP
    if not frames:
        return np.zeros(0)
    power = (vocals[: frames * _HOP].reshape(frames, _HOP) ** 2).mean(axis=1)
    db = 10 * np.log10(power + 1e-12)
    loud = np.percentile(db, 95)
    act = np.clip((db - (loud - 35)) / 20, 0, 1)
    act[db < _SILENT_DB] = 0  # bleed in a stem with no voice is no singing
    kernel = np.ones(3) / 3
    return np.convolve(act, kernel, mode="same")


def _starts_singing(act):
    """Per frame: how much more the voice sings in the `_WINDOW` after it than
    in the one before (-1 to 1), and how much in the second after it."""
    n = len(act)
    w = int(_WINDOW / _FRAME)
    s = int(1.0 / _FRAME)
    total = np.concatenate([[0.0], np.cumsum(act)])
    idx = np.arange(n)

    def mean(a, b):
        a = np.clip(a, 0, n)
        b = np.clip(b, 0, n)
        return (total[b] - total[a]) / np.maximum(b - a, 1)

    return mean(idx, idx + w) - mean(idx - w, idx), mean(idx, idx + s)


def _score(contrast, after, frames):
    """Mean fit of line starts at `frames` (an array, any shape; past the song: 0)."""
    inside = (frames >= 0) & (frames < len(contrast))
    f = np.clip(frames, 0, len(contrast) - 1)
    return np.where(inside, contrast[f] + 0.5 * after[f], 0.0).mean(axis=-1)


def _spread(lines, act):
    """Times for lines that have none: in order over the time the voice sings,
    each taking its share by length."""
    sings = act > 0.5
    if not sings.any():
        return [None] * len(lines)
    sung = np.cumsum(sings) * _FRAME
    lengths = np.array([max(len(line["text"]), 1) for line in lines], dtype=float)
    shares = np.concatenate([[0.0], np.cumsum(lengths)[:-1]]) / lengths.sum() * sung[-1]
    frames = np.searchsorted(sung, shares, side="right")
    return [round(float(f) * _FRAME, 2) for f in frames]


def align(lines, synced, vocals):
    """Where each line starts in the song: {"version", "offset" (s added to
    every LRC time), "times" (per line, seconds or None), "estimated" (no
    times were given: spread over the singing)}. `vocals`: mono at 8 kHz."""
    act = _activity(vocals)
    if not synced:
        return {
            "version": VERSION,
            "offset": 0.0,
            "times": _spread(lines, act),
            "estimated": True,
        }
    starts = np.array([line["t"] for line in lines if line["text"]], dtype=float)
    offset = 0.0
    times = [line["t"] for line in lines]
    if len(starts) and len(act):
        contrast, after = _starts_singing(act)
        base = np.round(starts / _FRAME).astype(int)
        shifts = np.arange(-int(_REACH / _FRAME), int(_REACH / _FRAME) + 1)
        scores = _score(contrast, after, base[None, :] + shifts[:, None])
        scores -= 0.002 * np.abs(shifts * _FRAME)  # a tie goes to the smaller shift
        best = int(np.argmax(scores))
        zero = int(np.where(shifts == 0)[0][0])
        if scores[best] - scores[zero] >= _MIN_GAIN:
            offset = float(shifts[best] * _FRAME)
        times = _nudge_lines(lines, offset, contrast)
    return {
        "version": VERSION,
        "offset": round(offset, 2),
        "times": times,
        "estimated": False,
    }


def _nudge_lines(lines, offset, contrast):
    """Each line at its LRC time plus `offset`, moved alone (within `LINE_REACH`)
    where the voice clearly starts, never past its neighbours."""
    reach = int(LINE_REACH / _FRAME)
    n = len(contrast)
    times = []
    for line in lines:
        t = line["t"] + offset
        if line["text"]:
            f = int(round(t / _FRAME))
            lo, hi = max(0, f - reach), min(n, f + reach + 1)
            if lo < hi and 0 <= f < n:
                near = lo + int(np.argmax(contrast[lo:hi]))
                if contrast[near] > 0.3 and contrast[near] - contrast[f] > 0.25:
                    t = near * _FRAME
        times.append(max(0.0, t))
    # Never out of order: a line moved past a neighbour goes back to its shifted time.
    for i in range(len(times)):
        own = max(
            0.0, lines[i]["t"] + offset
        )  # never before the song: the page drops it
        if (i and times[i] <= times[i - 1]) or (
            i + 1 < len(times) and times[i] >= lines[i + 1]["t"] + offset
        ):
            times[i] = max(own, times[i - 1] + 0.01 if i else own)
    return [round(t, 2) for t in times]


def _vocals(key):
    path = stem_cache.stem_path(key, stem_cache.ORIGINAL, "vocals")
    return audio.decode(path, _RATE).mean(axis=0)


def _aligned(record):
    aligned = record.get("align")
    return isinstance(aligned, dict) and aligned.get("version") == VERSION


def for_song(key):
    """The song's stored lyrics, lined up with its vocals (worked out now,
    a second or two, the first time): None if never looked for; {"source":
    null, "tried"} for a miss."""
    record = stem_cache.read_lyrics(key)
    if record is None or not record.get("source") or not record.get("lines"):
        return record
    if _aligned(record):
        return record
    with stem_cache.render_lock(key, "lyrics"):
        record = stem_cache.read_lyrics(key)
        if record is None or not record.get("source") or not record.get("lines"):
            return record
        if _aligned(record):
            return record
        try:
            with stem_cache.pinned(key):
                if not stem_cache.has(key, stem_cache.ORIGINAL):
                    return record
                aligned = align(record["lines"], record.get("synced"), _vocals(key))
        except Exception:
            log.exception("Lining up the lyrics of %s failed", key)
            return record  # shown at their own times
        # Replaced meanwhile (a new import): that one gets its own alignment.
        updated = stem_cache.update_lyrics(
            key, {"align": aligned}, tried=record["tried"]
        )
        return updated or {**record, "align": aligned}


# Timing words with the speech aligner (wordsync/).
WORDS_TIMEOUT = 1800  # s: the CPU takes minutes, the first song also downloads 1.3 GB
_words_lock = threading.Lock()  # one at a time: each holds ~1.3 GB while it runs


class WordsUnavailable(Exception):
    """The aligner's model could not be had (no network, no disk): try later."""


def _words_done(record):
    done = record.get("wordsync")
    return isinstance(done, dict) and done.get("version") == wordsync.VERSION


def _wants_words(record):
    return (
        record is not None
        and record.get("source")
        and record.get("lines")
        and _aligned(record)
        and not _words_done(record)
    )


def words_for_song(key):
    """for_song's record with "wordsync" too: {"version", "times" (per line),
    "words" (per line, [[s, word]] or None: not trusted), "scores"} or
    {"version", "failed": true}. Worked out now the first time: seconds on a
    GPU, a minute or more on the CPU.

    Raises:
        WordsUnavailable: The model could not be downloaded; nothing is kept.
    """
    record = for_song(key)
    if not _wants_words(record):
        return record
    with _words_lock, stem_cache.render_lock(key, "wordsync"):
        record = stem_cache.read_lyrics(key)
        if not _wants_words(record):
            return record
        with stem_cache.pinned(key):
            if not stem_cache.has(key, stem_cache.ORIGINAL):
                return record
            vocals = stem_cache.stem_path(key, stem_cache.ORIGINAL, "vocals")
            result = _time_words(
                vocals,
                [line["text"] for line in record["lines"]],
                record["align"]["times"],
                bool(record.get("synced")),
            )
        updated = stem_cache.update_lyrics(
            key, {"wordsync": result}, tried=record["tried"]
        )
        return updated or {**record, "wordsync": result}


def words_for_tab(key, lines):
    """When each word of a tab's lyrics is sung: `lines` [{"text", "t"}], "t"
    where the tab's own alignment puts the line (seconds, or None), each line
    then looked for within wordsync.BAND of it. Kept in the song's
    tab_words.json for that very request; another request (another tab, a
    changed alignment) is timed anew. Returns wordsync.align's result, or
    {"version", "failed": true}; None if the song is not cached.

    Raises:
        WordsUnavailable: The model could not be downloaded; nothing is kept.
    """
    texts = [line["text"] for line in lines]
    times = [line["t"] for line in lines]
    asked = hashlib.sha256(
        json.dumps([wordsync.VERSION, texts, times]).encode()
    ).hexdigest()

    def kept():
        stored = stem_cache.read_tab_words(key)
        if isinstance(stored, dict) and stored.get("asked") == asked:
            return stored.get("result")
        return None

    if (result := kept()) is not None:
        return result
    with _words_lock, stem_cache.render_lock(key, "tab_words"):
        if (result := kept()) is not None:
            return result
        with stem_cache.pinned(key):
            if not stem_cache.has(key, stem_cache.ORIGINAL):
                return None
            vocals = stem_cache.stem_path(key, stem_cache.ORIGINAL, "vocals")
            banded = any(t is not None for t in times)
            result = _time_words(vocals, texts, times, banded)
        stem_cache.write_tab_words(key, {"asked": asked, "result": result})
        return result


def _time_words(vocals, texts, times, banded):
    """Run the aligner on lines of text (its result, or a failure kept so it
    is not tried on every open)."""
    request = {
        "vocals": str(vocals),
        "lines": [{"text": text} for text in texts],
        "times": times,
        "banded": banded,
        "device": devices.current().type,
    }
    env = {**os.environ, "PYTHONUTF8": "1"}
    started = time.monotonic()
    try:
        done = subprocess.run(
            [sys.executable, "-m", "stem_remover.wordsync"],
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=WORDS_TIMEOUT,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        log.error("Timing the words took over %d s; given up", WORDS_TIMEOUT)
        return {"version": wordsync.VERSION, "failed": True}
    tail = done.stderr.decode("utf-8", "replace")[-2000:]
    if done.returncode == wordsync.EXIT_NO_WEIGHTS:
        log.error("The word aligner has no model: %s", tail)
        raise WordsUnavailable(tail)
    try:
        result = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        result = None
    if not _valid_words(result, len(texts)):
        log.error("Timing the words failed (exit %s): %s", done.returncode, tail)
        return {"version": wordsync.VERSION, "failed": True}
    trusted = sum(1 for w in result["words"] if w)
    log.info(
        "Timed the words of %d of %d lines in %.1f s",
        trusted,
        len(result["words"]),
        time.monotonic() - started,
    )
    return result


def _valid_words(result, n):
    return (
        isinstance(result, dict)
        and result.get("version") == wordsync.VERSION
        and all(
            isinstance(result.get(k), list) and len(result[k]) == n
            for k in ("times", "words")
        )
    )
