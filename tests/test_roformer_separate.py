"""BS-RoFormer's chunked separation, with a fake model (no weights, no GPU)."""

import numpy as np
import pytest
import soundfile as sf
import torch

from stem_remover import audio, roformer
from stem_remover.roformer import __main__ as roformer_main
from stem_remover.roformer.separate import separate, windowing_array

STEMS = len(roformer.INSTRUMENTS)


class SplitEvenly(torch.nn.Module):
    """Each stem is the input over six: the stems add up to the input.
    Remembers the longest chunk it saw, which is what goes to the device."""

    def __init__(self):
        super().__init__()
        self.longest = 0

    def forward(self, x):
        self.longest = max(self.longest, x.shape[-1])
        return x.unsqueeze(1).repeat(1, STEMS, 1, 1) / STEMS


def noise(frames, seed=0):
    return np.random.default_rng(seed).uniform(-0.5, 0.5, (2, frames)).astype("float32")


def test_window_fades_in_and_out():
    window = windowing_array(100, 10)
    assert window[0] == 0 and window[-1] == 0
    assert torch.all(window[10:90] == 1)


@pytest.mark.parametrize(
    "frames",
    [
        5000,  # many chunks, padded at both ends
        1100,  # last chunk shorter than half: zero-padded
        700,  # shorter than the chunk: no reflect padding at the ends
    ],
)
def test_overlap_add_rebuilds_the_input_exactly(frames):
    mix = noise(frames)
    model = SplitEvenly()
    stems = separate(model, mix, chunk_size=1000, num_overlap=2)
    assert stems.shape == (STEMS, 2, frames)
    assert stems.dtype == np.float32
    np.testing.assert_allclose(stems.sum(axis=0), mix, atol=1e-6)


def test_only_one_chunk_at_a_time_reaches_the_model():
    model = SplitEvenly()
    separate(model, noise(20_000), chunk_size=1000, num_overlap=2)
    assert model.longest == 1000


class RecordsAutocast(SplitEvenly):
    def forward(self, x):
        self.autocast = torch.is_autocast_enabled("cuda")
        return super().forward(x)


@pytest.mark.skipif(not torch.cuda.is_available(), reason="needs CUDA")
@pytest.mark.parametrize("half", [True, False])
def test_cuda_runs_under_fp16_autocast_unless_told_not_to(half):
    model = RecordsAutocast()
    separate(model, noise(3000), "cuda", chunk_size=1000, num_overlap=2, half=half)
    assert model.autocast is half


def test_keeps_peaks_above_full_scale():
    mix = noise(3000) * 4  # peaks near 2.0: nothing may clip or normalize them
    stems = separate(SplitEvenly(), mix, chunk_size=1000, num_overlap=2)
    np.testing.assert_allclose(stems.sum(axis=0), mix, atol=1e-5)


def test_decode_resamples_to_stereo_44k(tmp_path):
    src = tmp_path / "mono48k.wav"
    sf.write(str(src), np.zeros(48_000, dtype="float32"), 48_000)
    decoded = audio.decode(src, roformer.SAMPLE_RATE)
    assert decoded.shape == (2, 44_100)
    assert decoded.dtype == np.float32


def test_decode_reports_unreadable_files(tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not audio")
    with pytest.raises(audio.EncodingError, match="bad.mp3"):
        audio.decode(bad, roformer.SAMPLE_RATE)


def test_main_writes_every_stem_as_float32(tmp_path, monkeypatch):
    src = tmp_path / "song.wav"
    sf.write(str(src), noise(30_000).T, 44_100, subtype="FLOAT")

    class Fake(SplitEvenly):
        def load_state_dict(self, state, strict):
            assert strict

    monkeypatch.setattr(roformer_main, "build_model", Fake)
    monkeypatch.setattr(roformer_main, "load_file", lambda path: {})
    out = tmp_path / "out"
    roformer_main.main([str(src), str(out), "weights.safetensors", "--device", "cpu"])

    infos = {s: sf.info(str(out / f"{s}.wav")) for s in roformer.INSTRUMENTS}
    assert {i.subtype for i in infos.values()} == {"FLOAT"}
    assert {i.samplerate for i in infos.values()} == {44_100}
    assert {i.frames for i in infos.values()} == {30_000}
