"""Which code the program runs, when it runs from a git checkout.

The preferences show it beside the version: a server started from the
shortcut serves whatever the checkout holds, and its page's scripts are read
from disk on every load, so they follow a branch switched (or pulled) under it
while the Python already loaded does not. Read from the .git folder itself:
no git needed.
"""

import re
import zlib
from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_HASH = re.compile(r"[0-9a-f]{40}")


def _git_dir(start):
    """The .git folder of the checkout holding `start`, or None. In a worktree
    .git is a file naming it ("gitdir: ...")."""
    for folder in (start, *start.parents):
        dot_git = folder / ".git"
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            text = dot_git.read_text(encoding="utf-8", errors="replace").strip()
            if text.startswith("gitdir:"):
                named = Path(text[len("gitdir:") :].strip())
                return named if named.is_absolute() else (folder / named).resolve()
            return None
    return None


def _common_dir(git_dir):
    """Where refs and objects live: a worktree's git folder names it."""
    common = git_dir / "commondir"
    if common.is_file():
        named = Path(common.read_text(encoding="utf-8").strip())
        return named if named.is_absolute() else (git_dir / named).resolve()
    return git_dir


def _ref(git_dir, name):
    """The commit a ref names (refs/heads/x), loose or packed, or None."""
    for folder in (git_dir, _common_dir(git_dir)):
        loose = folder / name
        if loose.is_file():
            value = loose.read_text(encoding="utf-8", errors="replace").strip()
            return value if _HASH.fullmatch(value) else None
    packed = _common_dir(git_dir) / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == name and _HASH.fullmatch(parts[0]):
                return parts[0]
    return None


def _commit_time(git_dir, commit):
    """When `commit` was made (Unix seconds), from its loose object; None when
    it sits in a pack (only the newest commits are loose, and those are the
    ones that matter here)."""
    path = _common_dir(git_dir) / "objects" / commit[:2] / commit[2:]
    try:
        data = zlib.decompress(path.read_bytes())
    except (OSError, zlib.error):
        return None
    found = re.search(rb"\ncommitter .*> (\d+) [+-]\d{4}\n", data)
    return int(found.group(1)) if found else None


def code(start=_PACKAGE):
    """{"branch": name or None (detached), "commit": its first 7 characters,
    "time": Unix seconds or None} of the checkout where `start` is (the
    program's own code); None when this is not a checkout or it can't be read."""
    try:
        git_dir = _git_dir(Path(start))
        if git_dir is None:
            return None
        head = (git_dir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
        prefix = "ref: "
        if head.startswith(prefix):
            name = head[len(prefix) :]
            branch = name.removeprefix("refs/heads/") or None
            commit = _ref(git_dir, name)
        else:
            branch, commit = None, head if _HASH.fullmatch(head) else None
        if commit is None and branch is None:
            return None
        return {
            "branch": branch,
            "commit": commit[:7] if commit else None,
            "time": _commit_time(git_dir, commit) if commit else None,
        }
    except OSError:
        return None


def branch(start=_PACKAGE):
    """The branch checked out where `start` is: its name, the commit's first
    7 characters when no branch is (detached), or None outside a checkout."""
    found = code(start)
    if found is None:
        return None
    return found["branch"] or found["commit"]
