"""The launchers' splash window: shown while the server starts, gone once the
app window has loaded the page.

A process of its own (`python -m stem_remover.splash LOG_FILE`), started by
launch.show_splash() before the server's heavy imports: standard library only
(tkinter), so it is up in a fraction of a second, and its animation doesn't
stall while the server's process imports torch. The launcher sends it one line
per event on stdin:

    stage <code>     what is happening now (STAGES)
    done [seconds]   the app window is up: close, after that many seconds
    fail <json>      {"message": ...}: the server can't start; say so

Stdin ending before "done" means the server's process ended: an error too.
The window stays on top of the others until it closes (the app window opening in
full screen hid it, and a minimised one never came back: it is shown again), can be
dragged, and never takes the focus (Windows: no-activate), so the app window opening
under it keeps the keyboard.
"""

import contextlib
import ctypes
import json
import locale
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from importlib import metadata
from pathlib import Path

# paths.APP_TITLE, written again: the splash imports nothing but the standard
# library (it is up before the server's imports). A test keeps them equal.
APP_TITLE = "UnMIX 1.0"

STAGES = ("start", "device", "server", "opening", "running")
# After "opening", close anyway this long after if the page never says it has
# loaded (a default browser that opened a tab somewhere, say).
OPENING_LIMIT_S = 30.0

TEXTS = {
    "es": {
        "start": "Iniciando…",
        "device": "Cargando el motor de audio…",
        "server": "Preparando la biblioteca…",
        "opening": "Abriendo la ventana…",
        "running": "unMIX ya está abierto: mostrándolo…",
        "failed": "unMIX no pudo arrancar",
        "ended": "El servidor se cerró antes de abrir la ventana.",
        "log": "Ver el registro",
        "close": "Cerrar",
        "tagline": "unMIX · stems, mezcla y práctica",
    },
    "en": {
        "start": "Starting…",
        "device": "Loading the audio engine…",
        "server": "Getting the library ready…",
        "opening": "Opening the window…",
        "running": "unMIX is already open: showing it…",
        "failed": "unMIX could not start",
        "ended": "The server stopped before opening the window.",
        "log": "Open the log",
        "close": "Close",
        "tagline": "unMIX · stems, mixing and practice",
    },
}

# A dark plate with a blue glow behind the logo (after Pro Tools' splash: the user's
# reference), the status small, the progress bar slim but clear with its percentage.
BG = "#0b0d12"
GLOW = "#1d4f8f"  # the glow's heart, fading to BG
EDGE = "#1f2530"
INK = "#f4f7fb"
ACCENT = "#3d86d8"
# The logo's own colours, blue and gold (img/unmix.svg, styles.css .logo__*).
# Per kind: (fill, edge), the edge a slightly darker shade of the fill.
LOGO_COLOURS = {
    "ink": ("#c8cdd4", "#a7adb6"),
    "blue": ("#0b4fae", "#08408f"),
    "accent": ("#f6c500", "#cfa400"),
}
ACCENT_HI = "#7db4ff"
DIM = "#7c8696"
TRACK = "#1b212b"
ERROR = "#e8574a"
# index.html's logo, in its own units (viewBox 0 0 101 30): five faders, (class, x, y, w, h).
LOGO_RECTS = [
    ("ink", 2, 2, 2, 26),
    ("accent", 0, 8, 6, 4),
    ("blue", 8.5, 2, 2, 26),
    ("accent", 6.5, 18, 6, 4),
    ("ink", 15, 2, 2, 26),
    ("accent", 13, 12, 6, 4),
    ("blue", 21.5, 2, 2, 26),
    ("accent", 19.5, 5, 6, 4),
    ("ink", 28, 2, 2, 26),
    ("accent", 26, 15, 6, 4),
]
WORD_X = 39  # where the word starts, in the logo's units
# Roughly how far along each stage is (its start, and how far it may creep while it lasts):
# not a measure, only a sense of progress.
PROGRESS = {
    "start": (0.04, 0.12),
    "device": (0.12, 0.62),
    "server": (0.62, 0.84),
    "opening": (0.84, 0.97),
    "running": (0.9, 0.99),
}

WIDTH, HEIGHT = 300, 190  # logical pixels (96 dpi), before ZOOM
# The logo comes in: the faders' knobs rise into place one after the other while
# the word's letters appear left to right; then the knobs drift a little, each at
# its own pace, as a hand on a desk would (the user wanted some life in it).
INTRO_S = 0.9  # the knobs' and letters' entrance
KNOB_STAGGER_S = 0.12  # between one knob's start and the next
LETTER_STAGGER_S = 0.08
DRIFT_UNITS = 2.2  # how far a knob drifts, in the logo's units (its knobs are 4 high)
DRIFT_PERIODS_S = (3.1, 2.4, 3.7, 2.8, 3.4)  # per knob: no two in step
ZOOM = 2  # the whole window drawn twice as large (the user found it small)


def language():
    """Spanish ("es") or English ("en"): the system's display language, as the page does before
    one is picked (i18n.js reads the browser's, which follows it). The page's
    own choice lives in its localStorage, out of reach here."""
    code = ""
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "es" if lang_id & 0x3FF == 0x0A else "en"
        except (AttributeError, OSError):
            pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = os.environ.get(var, "")
        if code:
            break
    if not code:
        code = locale.getlocale()[0] or ""
    if not code:
        return "es"
    return "es" if code.lower().startswith(("es", "spanish")) else "en"


def version_text():
    try:
        found = metadata.version("stem-remover")
    except metadata.PackageNotFoundError:
        return ""
    return f"v{found}"


def parse(line):
    """One stdin line as (event, value), or None if it isn't one."""
    word, _, rest = line.strip().partition(" ")
    if word == "stage" and rest in STAGES:
        return ("stage", rest)
    if word == "done":
        try:
            return ("done", max(0.0, float(rest or 0)))
        except ValueError:
            return ("done", 0.0)
    if word == "fail":
        try:
            body = json.loads(rest)
        except ValueError:
            body = None
        message = body.get("message") if isinstance(body, dict) else None
        return ("fail", message if isinstance(message, str) else "")
    return None


def _read_stdin(events):
    for line in sys.stdin:
        if (event := parse(line)) is not None:
            events.put(event)
    events.put(("eof", None))


def _no_activate(root):
    """Windows: never take the focus, no taskbar button, rounded corners.
    Returns the window's handle, or None (then Tk shows it as usual)."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        gwl_exstyle, noactivate, toolwindow, appwindow = -20, 0x08000000, 0x80, 0x40000
        style = user32.GetWindowLongW(hwnd, gwl_exstyle)
        style = (style | noactivate | toolwindow) & ~appwindow
        user32.SetWindowLongW(hwnd, gwl_exstyle, style)
        corner, round_ = 33, ctypes.c_int(2)  # DWMWA_WINDOW_CORNER_PREFERENCE
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, corner, ctypes.byref(round_), ctypes.sizeof(round_)
        )
    except (AttributeError, OSError):
        return None
    return hwnd


def _keep_shown(hwnd):
    """Windows: on top of the other windows, and shown again if it was minimised
    (Win + D, say), without taking the focus either way."""
    if not hwnd:
        return
    with contextlib.suppress(AttributeError, OSError):
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
        topmost, flags = (
            -1,
            0x0002 | 0x0001 | 0x0010,
        )  # HWND_TOPMOST; NOMOVE | NOSIZE | NOACTIVATE
        user32.SetWindowPos(hwnd, topmost, 0, 0, 0, 0, flags)


# The wordmark's font: Nunito Sans ExtraBold, the page's (vendored with it), registered
# for this process only; UI_FONT where it can't be.
FONT_FILE = (
    Path(__file__).parent / "static" / "vendor" / "fonts" / "nunito-sans-800.ttf"
)
WORD_FONT = "Nunito Sans ExtraBold"
# The system's own sans-serif, for the rest and where the wordmark's can't be registered
# (only Windows registers a font for one process).
UI_FONT = {"win32": "Segoe UI", "darwin": "Helvetica Neue"}.get(
    sys.platform, "DejaVu Sans"
)
UN_SCALE = 0.696  # "UN" as tall as the lower case: x-height over cap height, 491/705


def _word_font(root):
    """The wordmark's family, registered privately if it can be; else UI_FONT."""
    if sys.platform == "win32" and FONT_FILE.exists():
        with contextlib.suppress(AttributeError, OSError):
            ctypes.windll.gdi32.AddFontResourceExW(
                str(FONT_FILE), 0x10, 0
            )  # FR_PRIVATE
    from tkinter import font as tkfont

    return WORD_FONT if WORD_FONT in tkfont.families(root) else UI_FONT


def _dpi_aware():
    if sys.platform == "win32":
        with contextlib.suppress(AttributeError, OSError):
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # sharp on 125-200%


def _ease_out(t):
    """0 to 1, quick then slowing (cubic), for t from 0 to 1 (clamped)."""
    t = min(1.0, max(0.0, t))
    return 1 - (1 - t) ** 3


def _blend(a, b, t):
    """The colour t of the way from hex a to hex b."""
    pa = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(
        f"{round(x + (y - x) * t):02x}" for x, y in zip(pa, pb, strict=True)
    )


class Splash:
    def __init__(self, root, log_file, texts):
        self.root = root
        self.log_file = log_file
        self.texts = texts
        self.events = queue.Queue()
        self.closing = False
        self.gone = False
        self.failed = False
        self.opening_since = None
        scale = root.winfo_fpixels("1i") / 96 * ZOOM
        self.s = scale
        w, h = round(WIDTH * scale), round(HEIGHT * scale)
        self.w, self.h = w, h
        root.overrideredirect(True)
        root.configure(bg=BG)
        x = (root.winfo_screenwidth() - w) // 2
        y = (root.winfo_screenheight() - h) // 2
        root.geometry(f"{w}x{h}+{x}+{y}")
        self.canvas = tk.Canvas(
            root, width=w, height=h, bg=BG, highlightthickness=0, bd=0
        )
        self.canvas.pack(fill="both", expand=True)
        # Dragged anywhere to move it (it has no title bar, and isn't kept on top);
        # a double click puts it away, should startup hang.
        self.canvas.bind("<ButtonPress-1>", self._grab)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<Double-Button-1>", lambda _: self.failed or self.close())
        self._draw()
        self.phase = 0.0
        self.grab = (0, 0)
        self.hwnd = None
        self.progress = 0.0
        self.stage = "start"

    def _grab(self, event):
        self.grab = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _drag(self, event):
        dx, dy = self.grab
        self.root.geometry(f"+{event.x_root - dx}+{event.y_root - dy}")

    def px(self, value):
        return round(value * self.s)

    def _glow(self):
        """A soft blue glow behind the logo: rings from the plate's colour to GLOW."""
        c = self.canvas
        cx, cy = self.w * 0.38, self.h * 0.42
        rings = 28
        for n in range(rings):
            t = n / (rings - 1)
            rx = self.w * (0.75 - 0.6 * t)
            ry = self.h * (0.9 - 0.75 * t)
            colour = _blend(BG, GLOW, (t**1.6) * 0.85)
            c.create_oval(cx - rx, cy - ry, cx + rx, cy + ry, fill=colour, width=0)

    def _draw(self):
        c, px = self.canvas, self.px
        self._glow()
        c.create_rectangle(0, 0, self.w - 1, self.h - 1, outline=EDGE)
        # The logo, 2.1 times the toolbar's size, centred.
        k = 2.1 * self.s
        left = (self.w - 104 * k) / 2
        top = px(40)
        self.logo = (left, top, k)
        self.knobs = []  # (item, x, y, w, h) in the logo's units: the accents slide
        for kind, x, y, w, h in LOGO_RECTS:
            item = c.create_rectangle(
                left + x * k,
                top + y * k,
                left + (x + w) * k,
                top + (y + h) * k,
                fill=LOGO_COLOURS[kind][0],
                outline=LOGO_COLOURS[kind][1],
                width=1,
            )
            if kind == "accent":
                self.knobs.append((item, x, y, w, h))
        # The word: "UN" as tall as the lower case, then "MIX", at WORD_X, baseline 22.
        family = _word_font(self.root)
        weight = "normal" if family == WORD_FONT else "bold"
        big = (UI_FONT if family != WORD_FONT else family, -round(19 * k), weight)
        small = (big[0], -round(19 * k * UN_SCALE), weight)
        from tkinter import font as tkfont

        # Tk anchors a text by its box's bottom: lift each size by its own descent so both
        # sit on one baseline.
        drop = {
            f: tkfont.Font(root=self.root, font=f).metrics("descent")
            for f in (big, small)
        }
        x = left + WORD_X * k
        self.letters = []
        for n, letter in enumerate("UNMIX"):
            size = small if n < 2 else big
            item = c.create_text(
                x,
                top + 22 * k + drop[size],
                text=letter,
                font=size,
                fill=BG,
                anchor="sw",
            )
            self.letters.append(item)
            x = c.bbox(item)[2] + 0.2 * k  # Tk's box already pads
        # The status, small, over the bar at the right; the percentage at the bar's end.
        self.bar_left, self.bar_right = px(26), self.w - px(26)
        self.bar_y = px(146)
        self.status = c.create_text(
            self.bar_left,
            self.bar_y - px(7),
            text=self.texts["start"],
            font=(UI_FONT, -px(8)),
            fill=DIM,
            anchor="sw",
            width=self.bar_right - self.bar_left - px(40),
        )
        self.percent = c.create_text(
            self.bar_right,
            self.bar_y - px(7),
            text="0%",
            font=(UI_FONT, -px(8), "bold"),
            fill=INK,
            anchor="se",
        )
        c.create_rectangle(
            self.bar_left,
            self.bar_y,
            self.bar_right,
            self.bar_y + px(4),
            fill=TRACK,
            width=0,
            tags="track",
        )
        self.bar = c.create_rectangle(0, 0, 0, 0, fill=ACCENT, width=0)
        self.bar_shine = c.create_rectangle(0, 0, 0, 0, fill=ACCENT_HI, width=0)
        # The version at the bottom right; a quiet line at the bottom left.
        c.create_text(
            self.w - px(14),
            self.h - px(12),
            text=version_text(),
            font=(UI_FONT, -px(7)),
            fill=DIM,
            anchor="e",
        )
        c.create_text(px(14), self.h - px(12), text=self.texts["tagline"], font=(UI_FONT, -px(7)),
                      fill=_blend(BG, DIM, 0.7), anchor="w")  # fmt: skip

    def start(self):
        self.root.update_idletasks()
        hwnd = self.hwnd = _no_activate(self.root)
        self.root.attributes("-alpha", 0.0)
        if hwnd:  # Tk's deiconify would activate it
            ctypes.windll.user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
            _keep_shown(hwnd)
        else:
            self.root.attributes("-topmost", True)
            self.root.deiconify()
        self._fade(0.0, 1.0, None)
        threading.Thread(target=_read_stdin, args=(self.events,), daemon=True).start()
        self.started = time.monotonic()
        self._animate()
        self._poll()

    def _fade(self, now, to, then):
        step = 0.2 if to > now else -0.25
        now = min(1.0, max(0.0, now + step))
        self.root.attributes("-alpha", now)
        if (step > 0 and now < to) or (step < 0 and now > to):
            self.root.after(16, self._fade, now, to, then)
        elif then:
            then()

    def _animate(self):
        """The bar creeps on within its stage's share (PROGRESS): a sense of how far along,
        never a measure; it never goes back."""
        if self.failed:
            return
        floor, cap = PROGRESS.get(self.stage, (0, 0.95))
        target = 1.0 if self.closing else cap
        self.progress = max(self.progress, floor)
        self.progress += (target - self.progress) * (0.12 if self.closing else 0.012)
        self._draw_bar()
        self._animate_logo(time.monotonic() - self.started)
        if not self.gone:
            self.root.after(16, self._animate)

    def _draw_bar(self):
        span = self.bar_right - self.bar_left
        x = self.bar_left + span * min(1.0, self.progress)
        thick = self.px(4)
        self.canvas.coords(self.bar, self.bar_left, self.bar_y, x, self.bar_y + thick)
        self.canvas.coords(
            self.bar_shine,
            self.bar_left,
            self.bar_y,
            x,
            self.bar_y + max(1, thick // 3),
        )
        self.canvas.itemconfigure(self.percent, text=f"{round(self.progress * 100)}%")

    def _animate_logo(self, elapsed):
        """The knobs' rise and drift, and the letters coming in (see INTRO_S)."""
        left, top, k = self.logo
        for n, (item, x, y, w, h) in enumerate(self.knobs):
            rise = _ease_out((elapsed - n * KNOB_STAGGER_S) / INTRO_S)
            start_y = 28 - h  # the bottom of its fader
            at = start_y + (y - start_y) * rise
            if rise >= 1:
                period = DRIFT_PERIODS_S[n % len(DRIFT_PERIODS_S)]
                settled = elapsed - n * KNOB_STAGGER_S - INTRO_S
                at += (
                    DRIFT_UNITS
                    * math.sin(2 * math.pi * settled / period)
                    * min(1.0, settled)
                )
            at = min(28 - h, max(0, at))
            self.canvas.coords(
                item, left + x * k, top + at * k, left + (x + w) * k, top + (at + h) * k
            )
        for n, item in enumerate(self.letters):
            shown = _ease_out((elapsed - 0.15 - n * LETTER_STAGGER_S) / (INTRO_S * 0.6))
            self.canvas.itemconfigure(item, fill=_blend(BG, INK, shown))

    def _poll(self):
        if self.closing:
            return
        try:
            while True:
                self.handle(*self.events.get_nowait())
        except queue.Empty:
            pass
        if (
            self.opening_since is not None
            and not self.failed
            and time.monotonic() - self.opening_since > OPENING_LIMIT_S
        ):
            self.close()
        _keep_shown(self.hwnd)
        self.root.after(50, self._poll)

    def handle(self, event, value):
        if self.failed or self.closing:
            return
        if event == "stage":
            self.stage = value
            self.canvas.itemconfigure(self.status, text=self.texts[value])
            if value in ("opening", "running"):
                self.opening_since = time.monotonic()
        elif event == "done":
            # Long enough for the bar to reach its end, and to be seen.
            self.root.after(round(max(value, 0.6) * 1000), self.close)
            self.closing = True
        elif event == "fail":
            self.fail(value)
        elif event == "eof":
            self.fail(self.texts["ended"])

    def close(self):
        if self.gone:
            return
        self.closing = self.gone = True
        self._fade(1.0, 0.0, self.root.destroy)

    def fail(self, message):
        """Say why, with the log's path and a way to open it."""
        self.failed = True
        self._animate_logo(INTRO_S * 4)  # the logo whole, its entrance cut short
        c, px = self.canvas, self.px
        detail = message or self.texts["ended"]
        self.h = h = px(HEIGHT + 150)
        self.root.geometry(f"{self.w}x{h}+{self.root.winfo_x()}+{self.root.winfo_y()}")
        c.configure(height=h)
        c.delete("all")
        self._draw()
        c.delete(self.bar, self.bar_shine, self.percent, "track")
        c.itemconfigure(self.status, text=self.texts["failed"], fill=ERROR)
        c.create_text(
            self.w / 2,
            px(212),
            text=detail,
            font=(UI_FONT, -px(12)),
            fill=INK,
            width=self.w - px(40),
            anchor="n",
            justify="center",
        )
        c.create_text(
            self.w / 2,
            px(272),
            text=str(self.log_file),
            font=(UI_FONT, -px(10)),
            fill=DIM,
            width=self.w - px(40),
            anchor="n",
        )
        buttons = tk.Frame(self.root, bg=BG)
        for key, action in (("log", self.open_log), ("close", self.root.destroy)):
            tk.Button(
                buttons,
                text=self.texts[key],
                command=action,
                bg=ACCENT if key == "log" else EDGE,
                fg=INK,
                activebackground=ACCENT,
                activeforeground=INK,
                relief="flat",
                bd=0,
                padx=px(14),
                pady=px(5),
                font=(UI_FONT, -px(12)),
            ).pack(side="left", padx=px(6))
        c.create_window(self.w / 2, px(330), window=buttons)

    def open_log(self):
        target = Path(self.log_file)
        if not target.exists():
            target = target.parent if target.parent.exists() else None
        if target is None:
            return
        if sys.platform == "win32":
            os.startfile(target)  # noqa: S606 - the user's own log
        else:
            import subprocess

            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, str(target)])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    log_file = argv[0] if argv else ""
    _dpi_aware()
    root = tk.Tk()
    root.withdraw()
    root.title(APP_TITLE)
    Splash(root, log_file, TEXTS[language()]).start()
    root.mainloop()


if __name__ == "__main__":
    main()
