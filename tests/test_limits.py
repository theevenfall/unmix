from pathlib import Path

import pytest

from stem_remover import limits
from stem_remover.errors import LimitError

MIN = 60
GB = 1 << 30


def test_song_count_limit():
    limits.check_song_count(limits.MAX_SONGS)
    with pytest.raises(LimitError, match="21"):
        limits.check_song_count(limits.MAX_SONGS + 1)


def test_song_duration_limit_is_inclusive():
    limits.check_song_duration(30 * MIN)
    with pytest.raises(LimitError, match="31 min") as exc_info:
        limits.check_song_duration(31 * MIN)
    assert exc_info.value.code == "song_too_long"
    assert exc_info.value.params == {"minutes": 31, "max": 30}


def test_unknown_duration_is_rejected():
    with pytest.raises(LimitError) as exc_info:
        limits.check_song_duration(None)
    assert exc_info.value.code == "unknown_duration"


def test_job_duration_limit_is_inclusive():
    limits.check_job_duration([50 * MIN, 50 * MIN])
    with pytest.raises(LimitError, match="116 min") as exc_info:
        limits.check_job_duration([29 * MIN] * 4)
    assert exc_info.value.code == "job_too_long"
    assert exc_info.value.params == {"minutes": 116, "max": 100}


def test_disk_estimate_matches_worked_examples():
    # One 3.5-minute song, remove mode, MP3: ~76 MB of intermediates + 2 MP3 copies.
    small = limits.required_disk_bytes([210], "mix", "mp3")
    assert small - limits.DISK_MARGIN == pytest.approx(
        7 * 352_800 * 210 + 40_000 * 210 + 2 * 40_000 * 210
    )

    # Worst case: 100 min split into six 24-bit WAV stems, longest song 30 min.
    durations = [30 * MIN, 30 * MIN, 30 * MIN, 10 * MIN]
    worst = limits.required_disk_bytes(durations, "stems", "wav")
    transient = (7 * 352_800 + 40_000) * 30 * MIN  # 4.5e9 bytes
    results = 2 * 6 * 264_600 * 100 * MIN  # 19.1e9 bytes
    assert worst == transient + results + limits.DISK_MARGIN  # 24.6e9 bytes


def test_disk_estimate_grows_with_mode_and_format():
    d = [10 * MIN]
    remove_mp3 = limits.required_disk_bytes(d, "mix", "mp3")
    remove_wav = limits.required_disk_bytes(d, "mix", "wav")
    separate_wav = limits.required_disk_bytes(d, "stems", "wav")
    assert remove_mp3 < remove_wav < separate_wav


def test_check_disk():
    limits.check_disk(required=5 * GB, free=5 * GB)
    with pytest.raises(LimitError, match="6.0 GB") as exc_info:
        limits.check_disk(required=6 * GB, free=5 * GB)
    assert exc_info.value.code == "disk_full"


def test_free_disk_bytes_walks_up_to_an_existing_folder(tmp_path):
    missing = tmp_path / "not" / "created" / "yet"

    assert limits.free_disk_bytes(missing) > 0


def test_free_disk_bytes_refuses_a_drive_that_is_gone(monkeypatch):
    # An unplugged drive: nothing on it exists, its root included. Walking up
    # once looped forever there (Path("Q:/").parent is Path("Q:/")).
    monkeypatch.setattr(limits.Path, "exists", lambda self: False)

    with pytest.raises(LimitError) as exc_info:
        limits.free_disk_bytes(Path("Q:/library/stems"))
    assert exc_info.value.code == "disk_missing"


def test_a_slower_tempo_needs_more_disk():
    normal = limits.required_disk_bytes([600], "stems", "wav")
    slow = limits.required_disk_bytes([600], "stems", "wav", tempo=50)

    assert slow - limits.DISK_MARGIN == 2 * (normal - limits.DISK_MARGIN)
    assert limits.required_disk_bytes([600], "stems", "wav", tempo=125) == normal


def test_a_separation_asks_for_what_it_writes():
    # 10 songs of 4 min: the export estimate (six 24-bit WAVs per song, twice)
    # asked for 8.7 GiB; a separation only keeps MP3 320 stems in the cache.
    durations = [240] * 10
    separation = limits.separation_disk_bytes(durations)
    assert separation < 3 * GB
    assert separation < limits.required_disk_bytes(durations, "stems", "wav") / 3
    # Still more than what it keeps: the stems of every song, plus a margin.
    assert separation > 6 * limits._OUTPUT["mp3"] * sum(durations) + limits.DISK_MARGIN
    assert limits.separation_disk_bytes([]) == limits.DISK_MARGIN
