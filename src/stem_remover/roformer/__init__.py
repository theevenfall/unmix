"""BS-RoFormer SW: a second separation model, next to Demucs.

Six stems, the same as htdemucs_6s. The network lives in model.py and its
settings below come from the config published with the weights
(BS-Rofo-SW-Fixed.yaml, SHA-256 f9fada9f...e4329b), written out as constants
so no YAML (and no YAML loader) is involved at run time.
"""

SAMPLE_RATE = 44_100

# Order of the model's outputs (training.instruments in the config).
INSTRUMENTS = ("bass", "drums", "other", "vocals", "guitar", "piano")

# The config's `model` section, minus training-only settings (dropout, loss).
MODEL_KWARGS = dict(
    dim=256,
    depth=12,
    stereo=True,
    num_stems=len(INSTRUMENTS),
    time_transformer_depth=1,
    freq_transformer_depth=1,
    dim_head=64,
    heads=8,
    stft_n_fft=2048,
    stft_hop_length=512,
    stft_win_length=2048,
    stft_normalized=False,
    mask_estimator_depth=2,
    mlp_expansion_factor=4,
)

# audio.chunk_size and inference.num_overlap in the config.
CHUNK_SIZE = 588_800  # 13.35 s at 44.1 kHz
NUM_OVERLAP = 2


def build_model():
    from .model import BSRoformer

    return BSRoformer(**MODEL_KWARGS)
