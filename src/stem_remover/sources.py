"""Where a job's songs come from.

The pipeline only needs two things from a source:
- probe(): {"title": str, "duration": seconds or None}, cheaply, before any
  heavy work, so limits can be enforced first;
- fetch(dest_dir, progress=None, stop=None): (path of the audio file, title
  to name results after), calling progress(fraction) while it downloads, if it
  does, and giving up (JobCancelled) soon after `stop` is set;
- cache_key(model): the song's key in stem_cache for that separation model,
  without fetching anything;
- cached_title(meta): the title to name results after when its stems come
  from the cache instead of fetch().
"""

import re

from . import audio, stem_cache
from .errors import JobError
from .yt_downloader import YtDownloader

AUDIO_EXTENSIONS = (".mp3", ".wav", ".flac", ".ogg", ".opus", ".m4a", ".aac")


class YouTubeSource:
    def __init__(self, url):
        self.url = url
        self.label = url
        self._downloader = None

    def _get_downloader(self):
        if self._downloader is None:
            self._downloader = YtDownloader()
        return self._downloader

    def probe(self):
        return self._get_downloader().probe(self.url)

    def fetch(self, dest_dir, progress=None, stop=None):
        downloader = self._get_downloader()
        downloader.ydl_opts["outtmpl"] = str(dest_dir / "%(title)s.%(ext)s")
        downloader.on_progress = progress
        path = downloader.download(self.url, stop)
        return path, path.stem  # yt-dlp already made the title filename-safe

    def cache_key(self, model):
        return stem_cache.key_for_url(self.url, model)

    def cached_title(self, meta):
        return meta["title"]  # the filename-safe one fetch() returned back then


class LocalFileSource:
    """An audio file uploaded by the user, already saved in the job folder."""

    def __init__(self, path, title):
        self.path = path
        self.title = title
        self.label = title
        self._keys = {}

    def probe(self):
        duration = audio.probe_duration(self.path)
        if duration is None:
            raise JobError(
                f"Could not read the audio of '{self.title}'.",
                code="unreadable_audio",
                title=self.title,
            )
        return {"title": self.title, "duration": duration}

    def fetch(self, dest_dir, progress=None, stop=None):
        return self.path, self.title

    def cache_key(self, model):
        # Hashing a large upload takes a while: once per model is enough.
        if model not in self._keys:
            self._keys[model] = stem_cache.key_for_file(self.path, model)
        return self._keys[model]

    def cached_title(self, meta):
        return self.title  # same audio, maybe under another name this time


class CachedSource:
    """A song separated before, named by its stem_cache key: exporting it
    needs no download and no separation. The key already says which model
    separated it, so cache_key() ignores the job's model."""

    def __init__(self, key):
        self.key = key
        self.label = key

    def probe(self):
        meta = stem_cache.lookup(self.key)
        if meta is None:
            raise stem_cache.not_cached()
        return meta

    def fetch(self, dest_dir, progress=None, stop=None):
        # Reached only if the cache dropped the song after probe(): there is
        # no audio to fetch, the page must separate it again.
        raise stem_cache.not_cached()

    def cache_key(self, model=None):
        return self.key

    def cached_title(self, meta):
        return meta["title"]


# Characters Windows forbids in file names, plus control characters.
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# Names Windows reserves for devices; "CON" can't be a folder (separate mode).
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)
}
_MAX_TITLE = 150


def safe_title(filename, fallback):
    """A title for result files from an uploaded file's name.

    Keeps Unicode ("Canción ♪ 夜"), unlike werkzeug's secure_filename, which
    turns it into "Cancion" or an empty string. The file itself is stored
    under a generated name, so the title is only used to name results.
    """
    name = re.split(r"[\\/]", filename or "")[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    title = " ".join(_ILLEGAL.sub(" ", stem).split())
    title = title[:_MAX_TITLE].strip(" .")  # Windows drops trailing dots/spaces
    if not title:
        return fallback
    if title.split(".")[0].upper() in _RESERVED:
        title += "_"
    return title


def unique_title(title, used):
    """title, or "title (2)", "title (3)"... so results never overwrite each
    other. Case-insensitive, like the Windows file system."""
    candidate, n = title, 2
    while candidate.casefold() in used:
        candidate = f"{title} ({n})"
        n += 1
    used.add(candidate.casefold())
    return candidate
