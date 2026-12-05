"""YtDownloader error handling, with yt-dlp faked out (no network)."""

import threading

import pytest
import yt_dlp

from stem_remover import yt_downloader
from stem_remover.errors import DownloadError, JobCancelled
from stem_remover.yt_downloader import YtDownloader, song_tags


def _fake_youtube_dl(monkeypatch, extract_info):
    calls = []

    class FakeYoutubeDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            calls.append((url, download))
            return extract_info(self.opts)

    monkeypatch.setattr(yt_downloader.youtube_dl, "YoutubeDL", FakeYoutubeDL)
    return calls


def test_returns_the_post_processed_file(monkeypatch, tmp_path):
    song = tmp_path / "Song.mp3"

    def extract_info(opts):
        song.write_bytes(b"audio")
        return {"requested_downloads": [{"filepath": str(song)}]}

    _fake_youtube_dl(monkeypatch, extract_info)

    assert YtDownloader().download("https://youtu.be/x") == song


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """No remembered probes, and no real pauses between tries."""
    monkeypatch.setattr(yt_downloader, "_probed", {})
    monkeypatch.setattr(yt_downloader, "RETRY_PAUSES", (0, 0))


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("ERROR: [youtube] x: Video unavailable", "video_unavailable"),
        ("ERROR: [youtube] x: Private video. Sign in if you've been granted access",
         "video_unavailable"),
        ("ERROR: [youtube] x: Sign in to confirm your age.", "video_restricted"),
        ("ERROR: [youtube] x: Join this channel to get access to members-only content",
         "video_restricted"),
        ("ERROR: [youtube] x: Sign in to confirm you're not a bot.", "youtube_blocked"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden",
         "youtube_blocked"),
    ],
)  # fmt: skip
def test_a_video_that_will_never_download_fails_at_once(monkeypatch, message, code):
    def extract_info(opts):
        raise yt_dlp.utils.DownloadError(message)

    calls = _fake_youtube_dl(monkeypatch, extract_info)

    with pytest.raises(DownloadError) as error:
        YtDownloader(max_retries=3).download("https://youtu.be/x")

    assert error.value.code == code
    assert len(calls) == 1  # retrying would only annoy YouTube
    assert error.value.params["version"] == yt_downloader.yt_dlp_version()


def test_a_network_hiccup_is_tried_again(monkeypatch, tmp_path):
    song = tmp_path / "Song.mp3"
    failures = ["ERROR: Unable to download webpage: <urlopen error timed out>"]

    def extract_info(opts):
        if failures:
            raise yt_dlp.utils.DownloadError(failures.pop())
        song.write_bytes(b"audio")
        return {"requested_downloads": [{"filepath": str(song)}]}

    calls = _fake_youtube_dl(monkeypatch, extract_info)

    assert YtDownloader().download("https://youtu.be/x") == song
    assert len(calls) == 2


def test_network_errors_give_up_after_all_retries(monkeypatch):
    def extract_info(opts):
        raise yt_dlp.utils.DownloadError("ERROR: Connection reset by peer")

    calls = _fake_youtube_dl(monkeypatch, extract_info)

    with pytest.raises(DownloadError) as error:
        YtDownloader(max_retries=2).download("https://youtu.be/x")
    assert error.value.code == "download_failed"
    assert len(calls) == 2


def _downloading(hook_calls):
    """A fake extract_info that reports progress through the hook a few times."""

    def extract_info(opts):
        hook = opts["progress_hooks"][0]
        for _ in range(hook_calls):
            hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})
        raise AssertionError("the hook should have stopped the download")

    return extract_info


def test_cancelling_stops_a_download_under_way(monkeypatch):
    stop = threading.Event()
    stop.set()
    _fake_youtube_dl(monkeypatch, _downloading(3))

    with pytest.raises(JobCancelled):
        YtDownloader().download("https://youtu.be/x", stop)


def test_a_download_past_its_deadline_stops(monkeypatch):
    """The overall timeout never fired before (Q-10): it was only checked
    between failed attempts."""
    _fake_youtube_dl(monkeypatch, _downloading(3))
    downloader = YtDownloader(timeout=-1)  # already past it

    with pytest.raises(DownloadError) as error:
        downloader.download("https://youtu.be/x")
    assert error.value.code == "download_timeout"


def test_a_probe_is_remembered_so_the_job_does_not_ask_again(monkeypatch):
    calls = _fake_youtube_dl(monkeypatch, lambda opts: {"title": "Song", "duration": 9})

    first = YtDownloader().probe("https://youtu.be/x")
    second = YtDownloader().probe("https://youtu.be/x?list=PL1")

    assert first == second == {"title": "Song", "duration": 9.0}
    assert len(calls) == 1


def test_missing_output_file_raises(monkeypatch, tmp_path):
    def extract_info(opts):
        return {"requested_downloads": [{"filepath": str(tmp_path / "nope.mp3")}]}

    _fake_youtube_dl(monkeypatch, extract_info)

    with pytest.raises(DownloadError, match="no file"):
        YtDownloader().download("https://youtu.be/x")


def test_playlist_parameters_are_stripped():
    url = "https://www.youtube.com/watch?v=abc&list=PL1&start_radio=1&t=30"

    assert YtDownloader()._sanitize(url) == "https://www.youtube.com/watch?v=abc"


def test_probe_reads_metadata_without_downloading(monkeypatch):
    calls = _fake_youtube_dl(
        monkeypatch, lambda opts: {"title": "Song", "duration": 213}
    )

    info = YtDownloader().probe("https://youtu.be/x?list=PL1")

    assert info == {"title": "Song", "duration": 213.0}
    assert calls == [("https://youtu.be/x", False)]


def test_probe_keeps_the_artist_and_track_youtube_knows(monkeypatch):
    music = {"title": "Freak Show (Remastered)", "duration": 331}
    music |= {"artist": "The Evenfall", "track": "Freak Show", "channel": "EvenfallTV"}
    _fake_youtube_dl(monkeypatch, lambda opts: music)

    info = YtDownloader().probe("https://youtu.be/music")

    assert (info["artist"], info["track"]) == ("The Evenfall", "Freak Show")


@pytest.mark.parametrize(
    ("info", "tags"),
    [
        (
            {"channel": "The Evenfall - Topic", "track": "It Must Not Rain"},
            {"artist": "The Evenfall", "track": "It Must Not Rain"},
        ),
        ({"creator": "Creator", "uploader": "Someone"}, {"artist": "Creator"}),
        ({"uploader": "Someone", "artist": " ", "track": None}, {}),
        ({}, {}),
    ],
)
def test_song_tags_take_what_is_known(info, tags):
    assert song_tags(info) == tags


def test_probe_reports_unknown_duration_as_none(monkeypatch):
    _fake_youtube_dl(monkeypatch, lambda opts: {"title": "Live", "is_live": True})

    assert YtDownloader().probe("https://youtu.be/x")["duration"] is None


def test_download_progress_is_reported_as_a_fraction():
    downloader = YtDownloader()
    hook = downloader.ydl_opts["progress_hooks"][0]
    seen = []
    hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200})
    downloader.on_progress = seen.append
    hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 200})
    hook({"status": "downloading", "downloaded_bytes": 90, "total_bytes_estimate": 100})
    hook({"status": "downloading", "downloaded_bytes": 10})  # size unknown: skipped
    hook({"status": "finished", "filename": "x.webm"})

    assert seen == [0.25, 0.9]


def test_the_audio_is_kept_as_youtube_serves_it():
    """No MP3 320 in between: it added noise 32-35 dB under the music for
    the model to separate, and ~3 s a song (measured on Opus 160k)."""
    (extract,) = YtDownloader().ydl_opts["postprocessors"]

    assert extract == {
        "key": "FFmpegExtractAudio",
        "preferredcodec": "best",
        "preferredquality": "320",
    }


def test_downloads_verify_https_with_the_system_certificates():
    """An antivirus that inspects HTTPS signs with a root only in the system
    store: yt-dlp's own bundle (certifi) then refuses every download."""
    downloader = YtDownloader()
    assert "no-certifi" in downloader.ydl_opts["compat_opts"]
