"""C14: output redirected on Windows uses cp1252, which can't encode emoji or ✓."""

import io
import sys

from stem_remover.server import make_stdio_safe


def _cp1252_stream():
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n")


def test_make_stdio_safe_escapes_unencodable_characters(monkeypatch):
    stream = _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", stream)

    make_stdio_safe()
    print("Song \U0001f3b5")

    stream.flush()
    assert stream.buffer.getvalue() == b"Song \\U0001f3b5\n"


def test_a_child_with_no_console_window_hides_its_own_children(monkeypatch):
    """The worker and the word aligner run under pythonw with their output on
    pipes: no console of their own, so their ffmpeg would flash one."""
    import ctypes
    import sys

    from stem_remover import quiet

    if sys.platform != "win32":
        assert not quiet.without_console()
        return
    monkeypatch.setattr(ctypes.windll.kernel32, "GetConsoleWindow", lambda: 0)
    assert quiet.without_console()
    monkeypatch.setattr(ctypes.windll.kernel32, "GetConsoleWindow", lambda: 1234)
    assert not quiet.without_console()
