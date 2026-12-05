"""A newer yt-dlp than the lock's, fetched when the user asks, kept apart from the checkout.

YouTube changes often and yt-dlp follows it within days, so the version uv.lock
pins falls behind and downloads start failing. `uv run` (every launcher) puts the
lock's version back in the venv on each start, so an update there would not last,
and changing uv.lock would leave the checkout modified (a later `git pull` then
stops). Instead, update() installs the latest yt-dlp and yt-dlp-ejs from PyPI into
a folder of their own, work_dir()/yt-dlp/<version>, and activate() (launch, before
anything imports yt_dlp) puts the newest one first on sys.path, only while it is
newer than the venv's: once the lock catches up, the venv's wins again and the
folder goes. Each version gets its own folder, so an update never changes the
files the running server imported; it is used from the next start. Deleting
work_dir()/yt-dlp undoes it all.

Only these two packages are fetched, without dependencies (the venv has yt-dlp's),
and nothing from the request reaches the command.
"""

import importlib.metadata
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import paths
from .errors import JobError

log = logging.getLogger(__name__)

FOLDER = "yt-dlp"
PACKAGES = ("yt-dlp", "yt-dlp-ejs")
UPDATE_TIMEOUT_S = 300
VERSION = re.compile(r"\d{4}\.\d{1,2}\.\d{1,2}(\.\d{1,6})?")  # CalVer, nightly too
_STAGING = ".staging-"

_lock = threading.Lock()
active = None  # the folder activate() put on sys.path, or None


class UpdateError(JobError):
    pass


def root():
    return paths.work_dir() / FOLDER


def _key(version):
    return tuple(int(part) for part in version.split("."))


def _version_in(folder):
    """The yt-dlp version installed in `folder` (a --target folder), or None."""
    for dist in importlib.metadata.distributions(path=[str(folder)]):
        if (dist.metadata["Name"] or "").lower() == "yt-dlp":
            version = dist.version
            return version if VERSION.fullmatch(version) else None
    return None


def venv_version():
    """The version of yt-dlp the venv has (uv.lock's), whatever is active."""
    top = str(active) if active else None
    found = [p for p in sys.path if p != top]
    for dist in importlib.metadata.distributions(path=found):
        if (dist.metadata["Name"] or "").lower() == "yt-dlp":
            return dist.version
    return None


def _installed():
    """The versions in root(), newest first: [(version, folder)]."""
    try:
        folders = [f for f in root().iterdir() if f.is_dir()]
    except OSError:
        return []
    found = []
    for folder in folders:
        if VERSION.fullmatch(folder.name) and _version_in(folder) == folder.name:
            found.append((folder.name, folder))
    return sorted(found, key=lambda item: _key(item[0]), reverse=True)


def _newer(version, than):
    if not than or not VERSION.fullmatch(than):
        return True
    return _key(version) > _key(than)


def activate():
    """Before anything imports yt_dlp: put the newest fetched version first on
    sys.path if it is newer than the venv's, and remove the folders not used
    (older updates, ones the lock caught up with, unfinished ones). Returns
    the version activated, or None. Never fails the start."""
    global active
    try:
        installed = _installed()
        venv = venv_version()
        chosen = installed[0] if installed and _newer(installed[0][0], venv) else None
        if chosen:
            sys.path.insert(0, str(chosen[1]))
            active = chosen[1]
        _remove_others(keep=chosen[1] if chosen else None)
        return chosen[0] if chosen else None
    except OSError as exc:
        log.warning("Could not look for an updated yt-dlp: %s", exc)
        return None


def _remove_others(keep):
    try:
        folders = list(root().iterdir())
    except OSError:
        return
    for folder in folders:
        if folder != keep and folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)


def _uv():
    """uv's executable: `uv run` says where it is ($UV), else the PATH's."""
    found = os.environ.get("UV")
    if found and Path(found).is_file():
        return found
    return shutil.which("uv")


def _detail(output):
    """The last lines of uv's output, short enough to show."""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    return " ".join(lines[-3:])[-400:]


def update(running, run=None):
    """Fetch the latest yt-dlp into root()/<version>. `running` is the version
    this process uses. Returns {"before", "version", "restart"}: restart is
    true when the version fetched is newer than the running one (it is used
    from the next start). Raises UpdateError ("ytdlp_update_busy",
    "ytdlp_no_uv", "ytdlp_update_failed")."""
    if not _lock.acquire(blocking=False):
        raise UpdateError("yt-dlp is being updated already", code="ytdlp_update_busy")
    try:
        return _update(running, run or subprocess.run)
    finally:
        _lock.release()


def _update(running, run):
    uv = _uv()
    if not uv:
        raise UpdateError("uv was not found", code="ytdlp_no_uv")
    base = root()
    base.mkdir(parents=True, exist_ok=True)
    staging = base / (_STAGING + secrets.token_hex(4))
    command = [
        uv, "pip", "install", "--no-config", "--system-certs", "--no-deps",
        "--upgrade", "--python", sys.executable, "--target", str(staging),
        *PACKAGES,
    ]  # fmt: skip
    log.info("Updating yt-dlp (running %s)", running)
    try:
        try:
            done = run(
                command,
                cwd=base,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=UPDATE_TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise _failed(f"uv took over {UPDATE_TIMEOUT_S} s") from exc
        except OSError as exc:
            raise _failed(str(exc)) from exc
        if done.returncode != 0:
            raise _failed(_detail(done.stderr) or f"uv exited with {done.returncode}")
        version = _version_in(staging)
        if not version:
            raise _failed("uv installed no yt-dlp")
        restart = _newer(version, running)
        final = base / version
        if restart and not final.exists():  # else running it, or fetched before
            staging.rename(final)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    log.info(
        "yt-dlp %s fetched%s", version, ", used from the next start" if restart else ""
    )
    return {"before": running, "version": version, "restart": restart}


def _failed(detail):
    log.warning("Could not update yt-dlp: %s", detail)
    return UpdateError(
        f"Could not update yt-dlp: {detail}", code="ytdlp_update_failed", detail=detail
    )
