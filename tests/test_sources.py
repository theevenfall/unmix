import shutil

import numpy as np
import pytest
import soundfile as sf

from stem_remover.errors import JobError
from stem_remover.sources import LocalFileSource, safe_title, unique_title


@pytest.mark.parametrize(
    ("filename", "title"),
    [
        ("Canción ♪ 夜.mp3", "Canción ♪ 夜"),  # Unicode is kept
        ("my song.final.wav", "my song.final"),
        ('a<b>c:d"e|f?g*h.flac', "a b c d e f g h"),  # Windows-illegal characters
        ("C:\\Users\\me\\Music\\Song.mp3", "Song"),  # some browsers send a path
        ("../../etc/passwd.wav", "passwd"),
        ("  trailing dots... .ogg", "trailing dots"),
        ("CON.mp3", "CON_"),  # reserved device name on Windows
        ("lpt1.wav", "lpt1_"),
        ("x" * 300 + ".mp3", "x" * 150),
    ],
)
def test_safe_title(filename, title):
    assert safe_title(filename, fallback="Audio 1") == title


@pytest.mark.parametrize("filename", ["", ".mp3", "???.wav", None])
def test_safe_title_falls_back_when_nothing_is_left(filename):
    assert safe_title(filename, fallback="Audio 3") == "Audio 3"


def test_unique_title_numbers_repeats_case_insensitively():
    used = set()

    titles = [unique_title(t, used) for t in ["Song", "song", "Song", "Other"]]

    assert titles == ["Song", "song (2)", "Song (3)", "Other"]


needs_ffprobe = pytest.mark.skipif(
    shutil.which("ffprobe") is None, reason="ffprobe not on PATH"
)


@needs_ffprobe
def test_local_file_probe_reads_the_duration(tmp_path):
    path = tmp_path / "01.wav"
    sf.write(str(path), np.zeros((44_100 * 3, 2), dtype=np.float32), 44_100)

    info = LocalFileSource(path, "Song").probe()

    assert info["title"] == "Song"
    assert info["duration"] == pytest.approx(3.0, abs=0.01)


@needs_ffprobe
def test_local_file_probe_rejects_files_without_audio(tmp_path):
    path = tmp_path / "01.mp3"
    path.write_bytes(b"not audio at all")

    with pytest.raises(JobError, match="Song"):
        LocalFileSource(path, "Song").probe()
