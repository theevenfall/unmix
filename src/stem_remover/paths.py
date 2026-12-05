"""Filesystem locations used by the app, independent of the current directory."""

import os
from pathlib import Path

from platformdirs import user_cache_path

# The public version's own name: its work dir (cache, library, backups, settings)
# never meets the one of any other build of this program on the same machine.
APP_NAME = "unmix"
# Shown in the app window's title and the shortcut's name.
APP_TITLE = "UnMIX 1.0"
WORK_DIR_ENV = "STEM_REMOVER_WORK_DIR"


def work_dir() -> Path:
    """Base directory for per-job files (downloads, stems, results).

    Defaults to the user's cache directory: job files are transient and can be
    regenerated. Not the system temp dir, which is RAM-backed on many Linux
    systems and too small for stems. Override with STEM_REMOVER_WORK_DIR.
    """
    override = os.environ.get(WORK_DIR_ENV)
    if override:
        return Path(override)
    return user_cache_path(APP_NAME, appauthor=False) / "jobs"


def make_private_work_dir() -> Path:
    """Create the work dir readable by this user only (on Linux and macOS):
    it holds song titles, cache keys that name the videos, and the audio.
    Windows already keeps a user's AppData to that user."""
    folder = work_dir()
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        folder.chmod(0o700)
    return folder


def job_dir(job_id: str) -> Path:
    return work_dir() / job_id
