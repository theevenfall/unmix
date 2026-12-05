"""Download, verify and convert the BS-RoFormer SW weights, once.

The weights are not shipped with the app (their license is unknown): the
first job that picks BS-RoFormer downloads them from Hugging Face, at a fixed
revision. Every step guards against a tampered or broken file:

1. Download to a ".part" file, hashing as it arrives; the size and SHA-256
   must match the values below, or the file is deleted.
2. The checkpoint is a pickle, which can run code when loaded. Those exact
   bytes were inspected beforehand (only OrderedDict, _rebuild_tensor_v2 and
   FloatStorage), and it is loaded once with weights_only=True, which refuses
   anything but tensors and plain containers.
3. It is converted to safetensors, a format that holds only tensors, and the
   checkpoint is deleted. The separator only ever loads the safetensors file,
   which is written to a temporary name and renamed when complete.
"""

import os
from pathlib import Path

from .. import limits, paths
from ..downloads import download_verified
from ..errors import SeparationError

MODELS_DIR_ENV = "STEM_REMOVER_MODELS_DIR"

URL = (
    "https://huggingface.co/enerjazzer/BS-ROFO-SW-Fixed/resolve/"
    "a443a2985534b3bc815ef54a5d446c6a0390f974/BS-Rofo-SW-Fixed.ckpt"
)
CHECKPOINT = "BS-Rofo-SW-Fixed.ckpt"
CHECKPOINT_SHA256 = "24e7d35ee9c64415673d3fd33e06a67cac2c103c5df6267ba1576459c775916e"
CHECKPOINT_BYTES = 699_412_152
WEIGHTS = "BS-Rofo-SW-Fixed.safetensors"


def models_dir():
    """Where downloaded models live: next to the stem cache, but outside it, so
    evicting stems never deletes them. Override with STEM_REMOVER_MODELS_DIR."""
    override = os.environ.get(MODELS_DIR_ENV)
    return Path(override) if override else paths.work_dir() / "models"


def path():
    return models_dir() / WEIGHTS


def is_ready():
    return path().is_file()


def ensure(progress=None, cancel=None):
    """The path of the verified safetensors weights, downloading them first if
    needed.

    Args:
        progress: Called as progress(bytes_done, bytes_total) while downloading.
        cancel (threading.Event or None): Stops the download when set.

    Raises:
        SeparationError: The download failed or the file does not match.
        LimitError: Not enough disk space for the checkpoint and its conversion.
        JobCancelled: `cancel` was set.
    """
    weights = path()
    if weights.is_file():
        return weights
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # The checkpoint and its conversion exist side by side for a moment.
    limits.check_disk(
        2 * CHECKPOINT_BYTES + limits.DISK_MARGIN, limits.free_disk_bytes(folder)
    )
    checkpoint = folder / CHECKPOINT
    try:
        download_verified(
            URL,
            checkpoint,
            CHECKPOINT_SHA256,
            CHECKPOINT_BYTES,
            "BS-RoFormer",
            progress,
            cancel,
        )
        convert(checkpoint, weights)
    finally:
        checkpoint.unlink(missing_ok=True)
    return weights


def convert(checkpoint, weights):
    """Load a checkpoint with weights_only=True and save it as safetensors."""
    import pickle

    import torch
    from safetensors.torch import save_file

    try:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    except pickle.UnpicklingError as e:
        raise SeparationError(
            f"The BS-RoFormer model holds more than weights; it was discarded: {e}",
            code="model_not_weights",
            detail=str(e),
        ) from None
    if not isinstance(state, dict) or not all(
        isinstance(v, torch.Tensor) for v in state.values()
    ):
        raise SeparationError(
            "The BS-RoFormer model is not in the expected format.",
            code="model_bad_format",
        )
    # clone(): safetensors refuses tensors that share memory (the rotary
    # embeddings are shared by every layer).
    tensors = {k: v.clone().contiguous() for k, v in state.items()}
    tmp = weights.with_name(weights.name + ".tmp")
    try:
        save_file(tensors, str(tmp))
        os.replace(tmp, weights)
    finally:
        tmp.unlink(missing_ok=True)
