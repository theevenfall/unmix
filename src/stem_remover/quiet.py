"""Running without a console (Windows, the shortcut: run_web.pyw through pythonw).

A program without a console that starts a console one (ffmpeg, a worker,
yt-dlp's ffmpeg) makes Windows open a console window for it, a black flash
on every decode. Once hide_child_windows() runs, every child process starts
with CREATE_NO_WINDOW unless it asked for a console or none (DETACHED_PROCESS)
of its own.
"""

import subprocess
import sys

_CONSOLE_FLAGS = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) | getattr(
    subprocess, "DETACHED_PROCESS", 0
)


def without_console():
    """Whether this process has no console to share with its children: run by
    pythonw (no stdout), or a child of it whose output goes to pipes (the
    separation worker, the word aligner), which has no console window either."""
    if sys.platform != "win32":
        return False
    if sys.stdout is None or sys.stderr is None:
        return True
    import ctypes

    return not ctypes.windll.kernel32.GetConsoleWindow()


def hide_child_windows():
    """Every Popen from now on gets CREATE_NO_WINDOW (Windows, no console only)."""
    if not without_console() or getattr(subprocess.Popen, "_stem_remover_quiet", False):
        return
    original = subprocess.Popen.__init__

    def __init__(self, *args, creationflags=0, **kwargs):
        if not creationflags & _CONSOLE_FLAGS:
            creationflags |= subprocess.CREATE_NO_WINDOW
        original(self, *args, creationflags=creationflags, **kwargs)

    subprocess.Popen.__init__ = __init__
    subprocess.Popen._stem_remover_quiet = True
