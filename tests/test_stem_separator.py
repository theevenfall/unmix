"""The separator: which command it runs for each model, and how it reads the
model's progress and errors while it runs."""

import logging
import subprocess
import sys
import time

import pytest

from stem_remover import logs, models, paths, stem_separator
from stem_remover.errors import JobCancelled, SeparationError
from stem_remover.roformer import weights
from stem_remover.stem_separator import StemSeparator


def test_demucs_runs_in_a_worker_with_this_interpreter(tmp_path):
    cmd = StemSeparator(tmp_path, models.DEMUCS, device="cpu")._command()

    assert cmd == [
        sys.executable, "-m", "stem_remover.worker",
        "--model", models.DEMUCS, "--device", "cpu",
    ]  # fmt: skip


def test_bs_roformer_runs_in_a_worker_with_the_verified_weights(tmp_path):
    separator = StemSeparator(tmp_path, models.ROFORMER, device="cuda")

    cmd = separator._command()

    assert cmd[:3] == [sys.executable, "-m", "stem_remover.worker"]
    assert cmd[3:] == [
        "--model", models.ROFORMER, "--device", "cuda",
        "--weights", str(weights.path()),
    ]  # fmt: skip
    assert separator.label == "BS-RoFormer"


def test_unknown_models_are_refused(tmp_path):
    with pytest.raises(ValueError, match="spleeter"):
        StemSeparator(tmp_path, "spleeter", device="cpu")


@pytest.mark.parametrize(
    ("line", "fraction"),
    [
        (" 45%|#####     | 52.65/117.0 [00:05<00:06, 9.85seconds/s]", 0.45),
        ("100%|##########| 117.0/117.0 [00:12<00:00]", 1.0),
        ("PROGRESS 0.4231", 0.4231),
        ("PROGRESS 1.0000", 1.0),
        ("Selected model is a bag of 1 models.", None),
        ("RuntimeError: CUDA out of memory (50% used)", None),
    ],
)
def test_progress_is_read_from_demucs_and_roformer_output(line, fraction):
    result = stem_separator.parse_progress(line)
    assert result == pytest.approx(fraction) if fraction is not None else result is None


CHILD = r"""
import sys, time
for p in (10, 50):
    sys.stderr.write(f"\r {p}%|###| {p}/100")  # tqdm redraws with \r
    sys.stderr.flush()
time.sleep(1.5)
sys.stderr.write("\nValueError: boom\n")
sys.exit(3)
"""


def test_progress_arrives_while_the_child_runs_and_errors_are_kept():
    seen = []
    proc = subprocess.Popen([sys.executable, "-c", CHILD], stderr=subprocess.PIPE)
    reader = stem_separator._StderrReader(proc.stderr, seen.append)
    reader.start()
    deadline = time.monotonic() + 10
    while len(seen) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    running = proc.poll() is None
    proc.wait()
    reader.join(timeout=5)

    assert seen == [0.1, 0.5]
    assert running, "progress must not wait for the child to exit"
    assert list(reader.tail)[-1] == "ValueError: boom"


def test_a_progress_callback_that_raises_doesnt_stop_the_reader():
    # The reader thread once died with the callback (a socketio.emit failing):
    # DONE was never read and the separation waited until Cancel.
    child = 'import sys\nsys.stderr.write("PROGRESS 0.3\\nPROGRESS 0.6\\nDONE\\n")\n'

    def broken(fraction):
        raise RuntimeError("emit failed")

    proc = subprocess.Popen([sys.executable, "-c", child], stderr=subprocess.PIPE)
    reader = stem_separator._StderrReader(proc.stderr, broken)
    reader.start()
    proc.wait()
    assert reader.events.get(timeout=5) == "DONE"
    reader.join(timeout=5)


def test_a_failing_model_reports_its_last_line(tmp_path, monkeypatch):
    separator = StemSeparator(tmp_path, models.DEMUCS, device="cpu")
    monkeypatch.setattr(separator, "_command", lambda: [sys.executable, "-c", CHILD])

    with pytest.raises(SeparationError) as exc_info:
        separator.separate_file(tmp_path / "song.wav")

    assert exc_info.value.code == "separation_failed"
    assert exc_info.value.params["detail"] == "ValueError: boom"


def test_logs_go_to_the_console_and_a_rotating_file(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    monkeypatch.setenv(logs.LEVEL_ENV, "debug")
    root = logging.getLogger()
    before = list(root.handlers), root.level
    werkzeug_level = logging.getLogger("werkzeug").level
    try:
        path = logs.setup()
        logging.getLogger("stem_remover.test").debug("hello ♪")
        for handler in root.handlers:
            handler.flush()
        assert path == tmp_path / "work" / "logs" / "stem-remover.log"
        assert "DEBUG   stem_remover.test: hello ♪" in path.read_text(encoding="utf-8")
        assert logging.getLogger("werkzeug").level == logging.WARNING
    finally:
        for handler in root.handlers[len(before[0]) :]:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(before[1])
        logging.getLogger("werkzeug").setLevel(werkzeug_level)


WORKER = r"""
import json, os, sys, time
print("READY", file=sys.stderr, flush=True)
for line in sys.stdin:
    request = json.loads(line)
    if "slow" in request["input"]:
        time.sleep(30)
    os.makedirs(request["out"], exist_ok=True)
    for stem in ("vocals", "drums", "bass", "guitar", "piano", "other"):
        open(os.path.join(request["out"], stem + ".wav"), "wb").close()
    print("PROGRESS 1.0000", file=sys.stderr, flush=True)
    print(f"DONE pid={os.getpid()}", file=sys.stderr, flush=True)
"""


def _fake_worker(separator, monkeypatch):
    monkeypatch.setattr(separator, "_command", lambda: [sys.executable, "-c", WORKER])


def test_one_worker_separates_every_song_of_a_job(tmp_path, monkeypatch):
    """The model's start-up (3.6 s Demucs, 5.5 s BS-RoFormer) is paid once."""
    separator = StemSeparator(tmp_path, models.DEMUCS, device="cpu")
    _fake_worker(separator, monkeypatch)
    seen = []

    first = separator.separate_file(tmp_path / "one.wav", progress=seen.append)
    worker = separator._proc
    second = separator.separate_file(tmp_path / "two.wav")
    separator.close()

    assert first.name == "one" and second.name == "two"
    assert (second / "vocals.wav").is_file()
    assert separator._proc is None and worker.poll() is not None
    assert seen == [1.0]


def test_cancel_kills_the_worker_and_the_next_song_gets_a_new_one(
    tmp_path, monkeypatch
):
    import threading

    separator = StemSeparator(tmp_path, models.DEMUCS, device="cpu")
    _fake_worker(separator, monkeypatch)
    cancel = threading.Event()
    threading.Timer(1.0, cancel.set).start()
    started = time.monotonic()

    with pytest.raises(JobCancelled):
        separator.separate_file(tmp_path / "slow.wav", cancel)
    assert time.monotonic() - started < 10

    assert separator.separate_file(tmp_path / "next.wav").name == "next"
    separator.close()


@pytest.mark.parametrize(
    ("device", "cpus", "jobs"),
    [("cpu", 8, 2), ("cpu", 4, 2), ("cpu", 2, 0), ("cuda", 16, 0), ("mps", 8, 0)],
)
def test_demucs_splits_its_work_only_on_a_roomy_cpu(monkeypatch, device, cpus, jobs):
    from stem_remover import worker

    monkeypatch.setattr(worker.os, "cpu_count", lambda: cpus)

    assert worker.cpu_jobs(device) == jobs
