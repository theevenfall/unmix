"""Resource limits for a job, and the disk space a job needs.

The per-song cap comes from measured memory use: Demucs needs about
1.3 GB + 0.29 GB per minute of audio, so 30 minutes stays under 10 GB on a
16 GB machine. BS-RoFormer needs about the same RAM (1.4 GB + 0.31 GB per
minute) and a fixed ~2.2 GB of VRAM, whatever the length (see
roformer/separate.py). Jobs run one song at a time, so the per-job caps bound total
processing time and disk use rather than peak memory.
"""

import shutil
from pathlib import Path

from .errors import LimitError

MAX_SONGS = 20
MAX_ACTIVE_JOBS = 8  # queued or running; the page runs two at most
MAX_SONG_SECONDS = 30 * 60
MAX_JOB_SECONDS = 100 * 60
# Uploads per request: 100 min of 16-bit 44.1 kHz stereo WAV is ~1.06 GB.
MAX_UPLOAD_BYTES = 2 << 30  # 2 GiB
# A Guitar Pro file is tens to hundreds of KB; 8 MiB leaves room for big
# GP7 zips and still stops anything that is clearly not a tab.
MAX_TAB_BYTES = 8 << 20

# Disk estimate, in bytes per second of audio (44.1 kHz stereo).
_FLOAT32_WAV = 44_100 * 2 * 4  # a Demucs stem or the mix
_DOWNLOAD = 320_000 // 8  # MP3 at 320 kbps, the downloader's ceiling
# Bytes per second: 320 kbps, 24-bit PCM, and FLAC at worst as big as PCM.
_OUTPUT = {"mp3": 320_000 // 8, "wav": 44_100 * 2 * 3, "flac": 44_100 * 2 * 3}
_STEMS = 6
DISK_MARGIN = 1 << 30  # 1 GiB


def _minutes(seconds):
    return round(seconds / 60)


def check_song_count(count):
    if count > MAX_SONGS:
        raise LimitError(
            f"Too many songs: {count}. Max: {MAX_SONGS}.",
            code="too_many_songs",
            count=count,
            max=MAX_SONGS,
        )


def check_song_duration(seconds):
    """Raise unless the song has a known duration within MAX_SONG_SECONDS."""
    if seconds is None:
        raise LimitError(
            "Unknown duration (is it a live stream?).", code="unknown_duration"
        )
    if seconds > MAX_SONG_SECONDS:
        minutes, limit = _minutes(seconds), _minutes(MAX_SONG_SECONDS)
        raise LimitError(
            f"Too long: {minutes} min. Max per song: {limit} min.",
            code="song_too_long",
            minutes=minutes,
            max=limit,
        )


def check_job_duration(durations):
    total = sum(durations)
    if total > MAX_JOB_SECONDS:
        minutes, limit = _minutes(total), _minutes(MAX_JOB_SECONDS)
        raise LimitError(
            f"The job adds up to {minutes} min of audio. Max: {limit} min; "
            "split it into several jobs.",
            code="job_too_long",
            minutes=minutes,
            max=limit,
        )


def required_disk_bytes(durations, mode, fmt, tempo=100, at_once=1):
    """Peak disk use of a job: the intermediates of the `at_once` largest
    songs (processed together), plus every result twice (loose file and its
    copy inside the ZIP), plus a margin. A slower tempo makes everything
    after separation longer."""
    if not durations:
        return DISK_MARGIN
    durations = [d * max(1, 100 / tempo) for d in durations]
    per_song = (_STEMS + 1) * _FLOAT32_WAV + _DOWNLOAD  # stems + mix + download
    files_per_song = _STEMS if mode == "stems" else 1
    transient = per_song * sum(sorted(durations, reverse=True)[:at_once])
    results = 2 * files_per_song * _OUTPUT[fmt] * sum(durations)
    return int(transient + results + DISK_MARGIN)


def separation_disk_bytes(durations):
    """Peak disk use of a separation (/api/separate): the intermediates of the
    longest song, one more download fetched ahead, and the cached stems of
    every song (MP3 320). It writes no results and no ZIP, so the export's
    estimate (required_disk_bytes) asked for several times too much."""
    if not durations:
        return DISK_MARGIN
    longest = max(durations)
    per_song = (_STEMS + 1) * _FLOAT32_WAV + _DOWNLOAD
    transient = per_song * longest + _DOWNLOAD * longest  # + the prefetched one
    cached = _STEMS * _OUTPUT["mp3"] * sum(durations)
    return int(transient + cached + DISK_MARGIN)


def free_disk_bytes(path):
    """Free space on the volume holding path (or its nearest existing parent).

    A drive that is gone (an unplugged disk holding the library) has no existing
    parent at all: its root is its own parent, so walking up would never end."""
    path = Path(path)
    while not path.exists():
        if path.parent == path:
            raise LimitError(
                f"The drive holding {path} is not connected.",
                code="disk_missing",
                path=str(path),
            )
        path = path.parent
    return shutil.disk_usage(path).free


def check_disk(required, free):
    if required > free:
        gib = 1 << 30
        needed, available = round(required / gib, 1), round(free / gib, 1)
        raise LimitError(
            f"Not enough disk space: {needed} GB needed, {available} GB free.",
            code="disk_full",
            needed_gb=needed,
            free_gb=available,
        )
