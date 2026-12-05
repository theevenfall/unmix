"""The beat model's plumbing: frames to beats, the fixes made to them, the
chunked run, the process it runs in, and its weights."""

import hashlib
import io
import json
import subprocess

import numpy as np
import pytest
import torch
from safetensors.torch import load_file

from stem_remover import analysis, beats, downloads
from stem_remover.beats import weights
from stem_remover.roformer import weights as roformer_weights

FPS = beats.FPS


def _bumps(frames, n, height=4.0):
    """Logits under 0 everywhere but a peak at each (fractional) frame."""
    x = np.arange(n, dtype=float)
    out = np.full(n, -6.0)
    for f in frames:
        out = np.maximum(out, height - 3.0 * (x - f) ** 2)
    return out


# --- Frames to times ---------------------------------------------------------------


def test_peaks_are_found_between_frames():
    found = beats.peaks(_bumps([10.0, 30.3, 50.75], 80))
    assert found == pytest.approx([10.0, 30.3, 50.75], abs=0.02)


def test_weak_or_crowded_peaks_are_not_beats():
    logits = _bumps([10, 40], 60)
    logits[25] = -0.5  # a bump under probability 1/2
    logits[12] = logits[10] - 0.1  # a lesser top 2 frames from a stronger one
    assert beats.peaks(logits) == pytest.approx([10, 40], abs=0.3)


def test_a_flat_top_is_one_beat_in_its_middle():
    logits = np.full(40, -5.0)
    logits[20:22] = 3.0
    assert beats.peaks(logits) == pytest.approx([20.5])


def test_a_stretch_gone_to_eighths_is_put_back_to_quarters():
    quarter = 0.5
    before = np.arange(0, 10, quarter)
    eighths = np.arange(10, 15, quarter / 2)
    after = np.arange(15, 25, quarter)
    found = beats.undouble(np.concatenate([before, eighths, after]))
    assert np.diff(found) == pytest.approx(quarter)
    assert found[0] == 0 and found[-1] == after[-1]


def test_the_stronger_half_of_the_eighths_is_kept():
    times = np.concatenate([np.arange(0, 10, 0.5), np.arange(10, 15, 0.25)])
    strength = np.where((times >= 10) & (np.round(times / 0.25) % 2 == 1), 5.0, 1.0)
    found = beats.undouble(times, strength)
    kept = found[(found > 10) & (found < 14.9)]
    assert all(round(t / 0.25) % 2 == 1 for t in kept)


def test_a_few_quick_beats_stay():
    times = np.concatenate(
        [np.arange(0, 10, 0.5), [10.25, 10.5], np.arange(11, 20, 0.5)]
    )
    assert len(beats.undouble(times)) == len(times)


def test_each_bars_first_beat_lies_on_a_beat():
    beat = _bumps([10, 35, 60, 85], 100)
    down = _bumps([11.2, 61], 100)
    found, downs = beats.to_times(beat, down)
    assert found == pytest.approx(np.array([10, 35, 60, 85]) / FPS, abs=1e-3)
    assert downs == pytest.approx(np.array([10, 60]) / FPS, abs=1e-3)


# --- The model's input and its chunks ------------------------------------------------


def test_the_mel_filters_cover_the_models_range():
    filters = beats._mel_filters()
    assert filters.shape == (beats.N_FFT // 2 + 1, beats.N_MELS)
    assert (filters.sum(axis=0) > 0).all()
    centres = filters.argmax(axis=0)
    assert (np.diff(centres) >= 0).all()
    hz = np.linspace(0, beats.RATE / 2, beats.N_FFT // 2 + 1)
    used = hz[filters.sum(axis=1) > 0]
    assert beats.F_MIN < used.min() < 2 * beats.F_MIN
    assert beats.F_MAX * 0.95 < used.max() < beats.F_MAX


class _Loudness(torch.nn.Module):
    """A stand-in network: each frame's "beat" logit is its spectrogram's sum,
    its "downbeat" the frame's index within the chunk."""

    def forward(self, x):
        idx = torch.arange(x.shape[1], dtype=torch.float32)[None, :]
        return x.sum(-1), idx


@pytest.mark.parametrize("seconds", [3.0, 29.0, 75.0])
def test_long_songs_are_run_in_chunks_that_join_seamlessly(seconds):
    wave = np.random.default_rng(1).normal(0, 0.1, int(beats.RATE * seconds))
    beat, down = beats.logits(_Loudness(), wave, "cpu")
    whole = beats.spectrogram(wave, "cpu").sum(-1).numpy()
    assert beat.shape == whole.shape
    assert beat == pytest.approx(whole, rel=1e-5, abs=1e-4)
    assert (
        down.max() < beats._CHUNK - beats._BORDER
    )  # every frame from a chunk's inside
    assert down.min() >= beats._BORDER or seconds < 30


def test_the_model_has_the_checkpoints_names():
    from stem_remover.beats.model import BeatThis

    state = BeatThis().state_dict()
    assert len(state) == 166
    assert state["frontend.stem.conv2d.weight"].shape == (32, 1, 4, 3)
    assert state["task_heads.beat_downbeat_lin.weight"].shape == (2, 512)
    out = BeatThis().eval()(torch.zeros(1, 100, beats.N_MELS))
    assert [o.shape for o in out] == [(1, 100), (1, 100)]


# --- The process ----------------------------------------------------------------------


def _run_returning(monkeypatch, code=0, out=b"", err=b""):
    calls = []

    def run(args, **kwargs):
        calls.append((args, json.loads(kwargs["input"])))
        return subprocess.CompletedProcess(args, code, out, err)

    monkeypatch.setattr(beats.subprocess, "run", run)
    return calls


def test_the_beats_come_from_a_process_of_their_own(monkeypatch, tmp_path):
    result = {"version": beats.VERSION, "beats": [0.5, 1.0, 1.5], "downbeats": [0.5]}
    calls = _run_returning(monkeypatch, out=json.dumps(result).encode())

    found, downs = beats.track([tmp_path / "drums.mp3"], "cuda")

    assert list(found) == [0.5, 1.0, 1.5] and list(downs) == [0.5]
    ((args, request),) = calls
    assert args[1:] == ["-m", "stem_remover.beats"]
    assert request == {"stems": [str(tmp_path / "drums.mp3")], "device": "cuda"}


@pytest.mark.parametrize(
    "out",
    [
        b"not json",
        json.dumps({"version": 0, "beats": [1.0], "downbeats": []}).encode(),
        json.dumps(
            {"version": beats.VERSION, "beats": [2.0, 1.0], "downbeats": []}
        ).encode(),
        json.dumps(
            {"version": beats.VERSION, "beats": [-1.0], "downbeats": []}
        ).encode(),
        json.dumps(
            {"version": beats.VERSION, "beats": ["1"], "downbeats": []}
        ).encode(),
    ],
)
def test_a_result_that_isnt_beats_is_no_result(monkeypatch, out):
    _run_returning(monkeypatch, out=out)
    assert beats.track([], "cpu") is None


def test_a_crash_or_a_hang_is_no_result(monkeypatch):
    _run_returning(monkeypatch, code=1, err=b"Traceback")
    assert beats.track([], "cpu") is None

    def hang(args, **kwargs):
        raise subprocess.TimeoutExpired(args, beats.TIMEOUT)

    monkeypatch.setattr(beats.subprocess, "run", hang)
    assert beats.track([], "cpu") is None


def test_no_weights_leaves_the_analysis_to_its_own_tracker(monkeypatch):
    _run_returning(monkeypatch, code=beats.EXIT_NO_WEIGHTS, err=b"offline")
    with pytest.raises(beats.Unavailable):
        beats.track([], "cpu")
    assert analysis.model_beats("y" + "b" * 64) is None


def test_switched_off_the_model_is_never_run(monkeypatch):
    """Off in the preferences: no process, so no download either."""
    ran = []
    monkeypatch.setattr(beats, "track", lambda *a, **k: ran.append(a))
    analysis.set_beat_model(False)
    assert analysis.model_beats("y" + "b" * 64) is None
    assert ran == []


# --- Weights ----------------------------------------------------------------------------


@pytest.fixture
def models_dir(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    monkeypatch.setenv(roformer_weights.MODELS_DIR_ENV, str(folder))
    return folder


def _checkpoint(state):
    buffer = io.BytesIO()
    torch.save({"state_dict": state, "hyper_parameters": {"fps": 50}}, buffer)
    return buffer.getvalue()


def _serve(monkeypatch, payload, failing=()):
    requests = []

    def urlopen(request, timeout):
        requests.append(request.full_url)
        if request.full_url in failing:
            raise downloads.urllib.error.URLError("certificate has expired")
        return io.BytesIO(payload)

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        weights, "CHECKPOINT_SHA256", hashlib.sha256(payload).hexdigest()
    )
    monkeypatch.setattr(weights, "CHECKPOINT_BYTES", len(payload))
    return requests


def test_weights_are_downloaded_verified_and_converted_once(monkeypatch, models_dir):
    shared = torch.arange(4.0)
    payload = _checkpoint({"model.a.freqs": shared, "model.b.freqs": shared})
    requests = _serve(monkeypatch, payload)

    path = weights.ensure()
    weights.ensure()

    assert path == models_dir / weights.WEIGHTS
    assert sorted(load_file(str(path))) == ["a.freqs", "b.freqs"]
    assert requests == [weights.URLS[0]]
    assert sorted(p.name for p in models_dir.iterdir()) == [weights.WEIGHTS]


def test_the_copy_is_tried_when_the_first_server_fails(monkeypatch, models_dir):
    requests = _serve(
        monkeypatch, _checkpoint({"model.x": torch.zeros(1)}), failing={weights.URLS[0]}
    )
    assert weights.ensure().is_file()
    assert requests == list(weights.URLS)


@pytest.mark.parametrize(
    "state",
    [{"model.x": torch.zeros(1), "model.y": io.StringIO}, {"other.x": torch.zeros(1)}],
)
def test_a_checkpoint_not_of_tensors_is_refused(monkeypatch, models_dir, state):
    _serve(monkeypatch, _checkpoint(state))
    with pytest.raises(weights.WeightsError):
        weights.ensure()
    assert not any(models_dir.iterdir())


def test_a_song_tracked_at_eighths_all_the_way_is_halved():
    times = np.arange(0, 30, 60 / 272)  # 272 BPM: eighths of 136
    strength = np.where(np.arange(len(times)) % 2, 3.0, 1.0)
    found = beats.undouble(times, strength)
    assert 60 / np.median(np.diff(found)) == pytest.approx(136, abs=1)
    assert found[0] == pytest.approx(times[1])  # the stronger half
