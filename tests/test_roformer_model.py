"""The vendored BS-RoFormer network, with small random weights (no download)."""

import pytest
import torch

from stem_remover import roformer
from stem_remover.roformer.model import DEFAULT_FREQS_PER_BANDS, BSRoformer


def tiny_model():
    kwargs = {**roformer.MODEL_KWARGS, "dim": 16, "depth": 1, "heads": 2}
    return BSRoformer(**kwargs).eval()


def test_default_bands_cover_every_stft_bin():
    assert sum(DEFAULT_FREQS_PER_BANDS) == roformer.MODEL_KWARGS["stft_n_fft"] // 2 + 1
    assert len(DEFAULT_FREQS_PER_BANDS) == 62


def test_forward_returns_every_stem_at_the_input_length():
    frames = 512 * 40  # a whole number of STFT hops, so the ISTFT keeps the length
    with torch.no_grad():
        out = tiny_model()(torch.randn(1, 2, frames))
    assert out.shape == (1, len(roformer.INSTRUMENTS), 2, frames)
    assert torch.isfinite(out).all()


def test_rejects_mono_input_for_a_stereo_model():
    with pytest.raises(ValueError, match="2 channels"), torch.no_grad():
        tiny_model()(torch.randn(1, 1, 4096))


def test_state_dict_keys_match_the_checkpoint_layout():
    # A few keys of the real checkpoint: renaming a module would break loading.
    keys = tiny_model().state_dict().keys()
    for key in [
        "layers.0.0.layers.0.0.to_qkv.weight",
        "layers.0.0.layers.0.0.rotary_embed.freqs",
        "layers.0.1.layers.0.1.net.4.bias",
        "band_split.to_features.61.1.weight",
        "mask_estimators.5.to_freqs.0.0.2.weight",
        "final_norm.gamma",
    ]:
        assert key in keys
