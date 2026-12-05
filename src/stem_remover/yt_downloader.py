"""Audio and metadata from YouTube, through yt-dlp.

yt-dlp's errors are sorted before anything is retried: a private, removed
or age-restricted video, or YouTube blocking us, fails at once with a code
that says what to do; only network hiccups are retried, after a pause.
A download stops within a progress tick when the job is cancelled or the
song skipped, and at its deadline.
"""

import logging
import shutil
import threading
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import parse_qs, urlparse, urlunparse

import yt_dlp as youtube_dl
import yt_dlp.utils

from .errors import DownloadError, JobCancelled

log = logging.getLogger(__name__)

# Verify HTTPS against the system's certificates, not yt-dlp's own bundle
# (certifi): an antivirus inspecting HTTPS (Avast does) signs with a root it
# installs in the system store only, and every download then failed with
# CERTIFICATE_VERIFY_FAILED. Checked: certifi fails, the system store works.
SYSTEM_CERTIFICATES = {"compat_opts": {"no-certifi"}}

# yt-dlp messages (lowercase) that retrying can't fix, by code.
_PERMANENT = {
    "video_restricted": (
        "confirm your age",
        "age-restricted",
        "inappropriate for some users",
        "members-only",
        "join this channel",
    ),
    # Before "unavailable": YouTube words some blocks that way too.
    "youtube_blocked": (
        "not a bot",
        "http error 429",
        "too many requests",
        "http error 403",
    ),
    "video_unavailable": (
        "video unavailable",
        "private video",
        "has been removed",
        "is not available",
        "copyright",
        "in your country",
        "premieres in",
        "live event will begin",
    ),
}
RETRY_PAUSES = (2, 6)  # seconds before the 2nd and 3rd tries of a network hiccup
SOCKET_TIMEOUT = 30  # a stalled connection fails (and is retried) after this
PROBE_TTL = 600  # seconds a link's title and duration are remembered
_probed = {}  # url -> (time, {"title", "duration"})
_probed_lock = threading.Lock()


def classify(message):
    """The code of a yt-dlp error message, and whether trying again may help."""
    text = message.lower()
    for code, phrases in _PERMANENT.items():
        if any(phrase in text for phrase in phrases):
            return code, False
    return "download_failed", True


def yt_dlp_version():
    """yt-dlp's version ("2026.10.20"), or "?"."""
    try:
        return version("yt-dlp")
    except PackageNotFoundError:
        return "?"


class _Stopped(Exception):
    """Raised from the progress hook to make yt-dlp give up."""


class YtDownloader:
    """Downloads a video's audio as YouTube serves it, or reads its metadata.

    The audio stream is copied out, not re-encoded: YouTube's Opus or AAC
    is already lossy, and turning it into MP3 320 added noise 32-35 dB
    under the music (measured) for the model to separate, and ~3 s a song.

    Args:
        format: yt-dlp's format selector.
        codec, quality: what FFmpegExtractAudio converts the audio to;
            "best" copies the stream as it is (quality unused).
        max_retries: tries of a download that fails with a network error.
        timeout: seconds a download may take in all, retries included.
    """

    def __init__(
        self,
        format="bestaudio/best",
        codec="best",
        quality="320",
        max_retries=3,
        timeout=300,
    ):
        self.max_retries = max_retries
        self.timeout = timeout
        # Called with the fraction downloaded (0..1), if set (sources.py).
        self.on_progress = None
        self._stop = None
        self._deadline = None
        self._why = None  # "cancel" or "timeout", once the hook gave up

        def progress_hook(d):
            if self._stop is not None and self._stop.is_set():
                self._why = "cancel"
                raise _Stopped()
            if self._deadline is not None and time.monotonic() > self._deadline:
                self._why = "timeout"
                raise _Stopped()
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                if self.on_progress is not None and total:
                    self.on_progress(min(1.0, d.get("downloaded_bytes", 0) / total))
            elif status == "finished":
                log.info("Downloaded: %s", d.get("filename"))

        self.ydl_opts = {
            **SYSTEM_CERTIFICATES,
            "format": format,
            "outtmpl": "mp3_tmp/%(title)s.%(ext)s",
            "ffmpeg_location": shutil.which("ffmpeg"),
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": codec,
                    "preferredquality": quality,
                }
            ],
            "noplaylist": True,
            "progress_hooks": [progress_hook],
            "retries": 3,
            "fragment_retries": 2,
            "socket_timeout": SOCKET_TIMEOUT,
            "prefer_free_formats": True,
        }

    def _sanitize(self, yt_url: str) -> str:
        """Remove playlist/radio parameters to force a single-video download."""
        parsed = urlparse(yt_url)
        qs = parse_qs(parsed.query)
        for key in ["list", "start_radio", "index", "t"]:
            qs.pop(key, None)
        new_query = "&".join(f"{k}={v[0]}" for k, v in qs.items())
        return urlunparse(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                parsed.params,
                new_query,
                parsed.fragment,
            )
        )

    def download(self, yt_url, stop=None):
        """Download the video's audio; `stop` (an Event) set stops it.

        Returns:
            Path: The downloaded audio file, after post-processing.

        Raises:
            DownloadError: with a code saying why (see classify()).
            JobCancelled: `stop` was set.
        """
        url = self._sanitize(yt_url)
        self._stop = stop
        self._deadline = time.monotonic() + self.timeout
        self._why = None
        try:
            info = self._extract(url, download=True)
        finally:
            self._stop = self._deadline = None
        path = _final_path(info)
        if path is None or not path.exists():
            raise DownloadError(
                f"The download produced no file: {url}", code="download_empty", url=url
            )
        return path

    def probe(self, yt_url):
        """Fetch a video's metadata without downloading its audio; remembered
        for a while, so the page's lookup and the job share one request.

        Returns:
            dict: {"title": str, "duration": seconds as float, or None if
            unknown, e.g. for a live stream}, plus "artist" and "track" when
            YouTube knows them (see song_tags()).

        Raises:
            DownloadError: with a code saying why (see classify()).
        """
        url = self._sanitize(yt_url)
        now = time.monotonic()
        with _probed_lock:
            cached = _probed.get(url)
            if cached is not None and now - cached[0] < PROBE_TTL:
                return dict(cached[1])
        info = self._extract(url, download=False)
        duration = info.get("duration")
        result = {
            "title": info.get("title") or yt_url,
            "duration": float(duration) if duration is not None else None,
            **song_tags(info),
        }
        with _probed_lock:
            for old in [u for u, (t, _) in _probed.items() if now - t >= PROBE_TTL]:
                del _probed[old]
            _probed[url] = (now, result)
        return dict(result)

    def _extract(self, url, download):
        """yt-dlp's extract_info: permanent errors fail at once, network ones
        are tried again after a pause, up to max_retries tries in all."""
        attempt = 0
        while True:
            try:
                with youtube_dl.YoutubeDL(self.ydl_opts) as ydl:
                    return ydl.extract_info(url, download=download)
            except (youtube_dl.utils.DownloadError, _Stopped) as e:
                self._gave_up(url, e)
                attempt += 1
                code, retry = classify(str(e))
                log.warning("Attempt %s for %s failed (%s): %s", attempt, url, code, e)
                if not retry or attempt >= self.max_retries:
                    raise DownloadError(
                        f"Could not download {url}: {e}",
                        code=code,
                        url=url,
                        detail=str(e),
                        version=yt_dlp_version(),
                    ) from e
                self._pause(RETRY_PAUSES[min(attempt, len(RETRY_PAUSES)) - 1], url)

    def _gave_up(self, url, error):
        """Raise what the progress hook stopped the download for, if it did."""
        if self._why == "cancel" or (self._stop is not None and self._stop.is_set()):
            raise JobCancelled() from error
        if self._why == "timeout":
            raise DownloadError(
                f"The download took over {self.timeout} s: {url}",
                code="download_timeout",
                seconds=self.timeout,
                url=url,
            ) from error

    def _pause(self, seconds, url):
        """Wait before trying again, unless stopped or out of time meanwhile."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self._stop is not None and self._stop.is_set():
                raise JobCancelled()
            time.sleep(0.1)
        if self._deadline is not None and time.monotonic() > self._deadline:
            self._why = "timeout"
            self._gave_up(url, None)


def _final_path(info):
    """Where yt-dlp left the file once post-processors (MP3 extraction) ran."""
    downloads = (info or {}).get("requested_downloads") or []
    if not downloads or not downloads[0].get("filepath"):
        return None
    return Path(downloads[0]["filepath"])


def song_tags(info):
    """The artist and track name yt-dlp read for a video, the ones it knows:
    {"artist"?: str, "track"?: str}. Music videos often have them; a "Topic"
    channel (YouTube Music's own uploads, titled by the track alone) is
    named after its artist."""
    tags = {}
    artist = info.get("artist") or info.get("creator")
    channel = info.get("channel") or info.get("uploader") or ""
    if not artist and channel.endswith(" - Topic"):
        artist = channel.removesuffix(" - Topic")
    if isinstance(artist, str) and artist.strip():
        tags["artist"] = artist.strip()
    track = info.get("track")
    if isinstance(track, str) and track.strip():
        tags["track"] = track.strip()
    return tags
