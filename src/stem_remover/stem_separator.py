import codecs
import collections
import json
import logging
import os
import queue
import re
import subprocess as sp
import sys
import threading
from pathlib import Path

from . import devices, models
from .errors import JobCancelled, SeparationError
from .roformer import weights as roformer_weights
from .stems import STEMS

log = logging.getLogger(__name__)

# How far a separation is, from what the child prints on stderr:
# Demucs draws a tqdm bar (" 45%|####     | 52.6/117.0 [...]"); our BS-RoFormer
# entry point prints "PROGRESS 0.4500" after each chunk.
_TQDM = re.compile(r"(\d{1,3})%\|")
_ROFORMER = re.compile(r"^PROGRESS (\d(?:\.\d+)?)$")
_STDERR_TAIL = 60  # lines kept for the log when the child fails
# What the worker (worker.py) says about each file, and once it is loaded.
_EVENTS = ("READY", "DONE", "FAILED")


def parse_progress(line):
    """The fraction done (0..1) a line of the child's stderr reports, or None."""
    if match := _ROFORMER.match(line.strip()):
        return min(1.0, float(match.group(1)))
    if match := _TQDM.search(line):
        return min(100, int(match.group(1))) / 100
    return None


class _StderrReader(threading.Thread):
    """Reads a child's stderr as it comes, so progress can be reported while
    it runs. tqdm redraws its bar as "\r<bar>": both "\r" and "\n" end a
    line, and the text after the last one is read too, or each bar would only
    count once the next one arrives. Keeps the last lines for the error
    message and the log."""

    def __init__(self, stream, on_progress):
        super().__init__(daemon=True)
        self.stream = stream
        self.on_progress = on_progress
        self.tail = collections.deque(maxlen=_STDERR_TAIL)
        self.events = queue.Queue()  # the worker's READY, DONE and FAILED lines
        self._reported = None

    def follow(self, on_progress):
        """Report the next file's progress to on_progress."""
        self.on_progress = on_progress
        self._reported = None

    def run(self):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        pending = ""
        # read1 returns whatever is available instead of waiting for a full block.
        while chunk := self.stream.read1(4096):
            pending += decoder.decode(chunk)
            *lines, pending = re.split(r"[\r\n]", pending)
            for line in lines:
                self._line(line)
            self._report(parse_progress(pending))  # a bar not yet ended
        self._line(pending + decoder.decode(b"", final=True))

    def _line(self, line):
        if not line.strip():
            return
        if line.split(" ", 1)[0] in _EVENTS:
            self.events.put(line.strip())
            if not line.startswith("FAILED"):
                return
        fraction = parse_progress(line)
        if fraction is None:
            self.tail.append(line)
        else:
            self._report(fraction)

    def _report(self, fraction):
        # The same bar may be read unfinished and then ended: report it once.
        if fraction is None or fraction == self._reported:
            return
        self._reported = fraction
        if self.on_progress is None:
            return
        try:
            self.on_progress(fraction)
        except Exception:  # this thread must live on: it is the one that reads DONE
            log.exception("Progress callback failed; separation goes on")


class StemSeparator:
    """
    Separates audio files into the six stems in STEMS with Demucs
    (htdemucs_6s) or BS-RoFormer SW, in a worker subprocess (worker.py) that
    loads the model once and takes the files one by one: a job's songs pay
    the model's start-up once. A subprocess isolates crashes, cancelling is
    a kill (the next file starts a new worker), and close() frees the
    model's memory when the job ends.

    Stems are written as float32 WAV and never clipped: by default Demucs
    rescales each stem on its own when it peaks above 1.0 (hence
    --clip-mode none), which changes the balance between stems. Peaks are
    handled once, after mixing.

    Attributes:
        out_path (Path): Stems go to out_path/<model>/<track name>/.
        model (str): A key of models.LABELS.
        device (str): 'cuda', 'mps' or 'cpu'.
    """

    def __init__(self, out_path, model=models.DEFAULT, device=None):
        """
        Args:
            out_path (str or Path): Root directory for the separated stems.
            model (str): models.DEMUCS or models.ROFORMER.
            device (str or None): 'cuda', 'mps' or 'cpu'; None for the one
                devices.py selected. Either way, devices.for_model() has the
                last word (BS-RoFormer can't run on MPS).
        """
        if model not in models.LABELS:
            raise ValueError(f"unknown separation model: {model!r}")
        self.out_path = Path(out_path)
        self.model = model
        self.label = models.LABELS[model]
        self.device = devices.for_model(model, device)
        self._proc = None  # the worker, once a file needs it
        self._reader = None

    def _stems_dir(self, audio):
        return self.out_path / self.model / audio.stem

    def _command(self):
        # Run with this interpreter rather than a "demucs" found on PATH: the
        # venv's Scripts folder is only on PATH when the venv is activated.
        cmd = [
            sys.executable, "-m", "stem_remover.worker",
            "--model", self.model, "--device", self.device,
        ]  # fmt: skip
        if self.model == models.ROFORMER:
            # The weights must be there already: the server downloads them
            # first (weights.ensure), reporting progress and honoring cancel.
            cmd += ["--weights", str(roformer_weights.path())]
        return cmd

    def _worker(self):
        """The running worker and its stderr reader, started if needed."""
        if self._proc is not None and self._proc.poll() is None:
            return self._proc, self._reader
        cmd = self._command()
        log.info("Command: %s", " ".join(cmd))
        # Paths and titles like "♪" or "夜" cross the pipes: UTF-8 both ways
        # (a piped child on Windows would otherwise use cp1252 and crash).
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
        if self.device == "mps":
            # An operation MPS lacks then runs on the CPU instead of failing.
            env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"
        # stdout only carries chatter; progress and outcomes come on stderr.
        self._proc = sp.Popen(
            cmd,
            stdin=sp.PIPE,
            stdout=sp.DEVNULL,
            stderr=sp.PIPE,
            env=env,
            text=False,
        )
        self._reader = _StderrReader(self._proc.stderr, None)
        self._reader.start()
        return self._proc, self._reader

    def warm(self):
        """Start the worker now, so the model loads while something else
        (the first download) goes on; separate_file() then finds it ready."""
        self._worker()

    def close(self, kill=False):
        """Stop the worker, freeing the model's memory; the next file starts
        a new one."""
        proc, self._proc = self._proc, None
        if proc is None:
            return
        if not kill:
            try:
                proc.stdin.close()  # end of input: the worker exits
                proc.wait(timeout=10)
            except (OSError, sp.TimeoutExpired):
                kill = True
        if kill and proc.poll() is None:
            proc.kill()
            proc.wait()
        if self._reader is not None:
            self._reader.join(timeout=5)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def separate_file(self, audio, cancel=None, progress=None):
        """
        Run the model on one audio file.

        Args:
            audio: The file to separate.
            cancel (threading.Event or None): When set, the model is killed.
            progress (callable or None): Called with the fraction done (0..1)
                as the model reports it, from another thread.

        Returns:
            Path: The directory holding <stem>.wav for every stem in STEMS.

        Raises:
            SeparationError: The model fails or a stem is missing.
            JobCancelled: `cancel` was set while the model ran.
        """
        audio = Path(audio)
        stems_dir = self._stems_dir(audio)
        proc, reader = self._worker()
        reader.follow(progress)
        request = json.dumps({"input": str(audio), "out": str(stems_dir)})
        try:
            proc.stdin.write(request.encode("utf-8") + b"\n")
            proc.stdin.flush()
        except OSError:
            pass  # the worker died: its exit is reported below
        outcome = None
        while outcome is None:
            try:
                event = reader.events.get(timeout=0.5)
            except queue.Empty:
                if cancel is not None and cancel.is_set():
                    self.close(kill=True)
                    raise JobCancelled() from None
                if proc.poll() is not None:
                    reader.join(timeout=5)
                    while not reader.events.empty():  # its last words
                        event = reader.events.get()
                        if event != "READY":
                            outcome = event
                    outcome = outcome or f"EXITED {proc.returncode}"
                continue
            if event != "READY":
                outcome = event
        if outcome.split(" ", 1)[0] != "DONE":
            self.close(kill=True)
            lines = list(reader.tail)
            log.error(
                "%s failed (%s) on %s:\n%s",
                self.label, outcome, audio.name, "\n".join(lines),
            )  # fmt: skip
            if outcome.startswith("FAILED "):
                reason = outcome.removeprefix("FAILED ")
            else:
                reason = lines[-1].strip() if lines else ""
            raise SeparationError(
                f"{self.label} failed on '{audio.name}': {reason}",
                code="separation_failed",
                model=self.label,
                file=audio.name,
                detail=reason,
            )

        missing = [s for s in STEMS if not (stems_dir / f"{s}.wav").is_file()]
        if missing:
            raise SeparationError(
                f"{self.label} wrote no {', '.join(missing)} for '{audio.name}'.",
                code="stems_missing",
                model=self.label,
                file=audio.name,
                stems=", ".join(missing),
            )
        return stems_dir
