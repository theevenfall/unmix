"""Download, verify and convert the MMS forced-alignment weights, once.

Meta's MMS aligner as torchaudio publishes it (MMS_FA), CC-BY-NC 4.0: not
shipped with the app nor redistributed; the first song synced downloads it.
As with BS-RoFormer (roformer/weights.py): the exact size and SHA-256 are
checked as it arrives, the pickle is loaded once with weights_only=True (it
holds only an OrderedDict of float tensors, inspected beforehand) and kept as
safetensors, the only file ever loaded afterwards.
"""

import os

from .. import limits
from ..downloads import download_verified
from ..roformer.weights import models_dir

URL = (
    "https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt"
)
CHECKPOINT = "mms-fa.pt"
CHECKPOINT_SHA256 = "20ef12963ab4924bef49ac4fc7f58ad5da2ee43b2c11bc8c853c9b90ecdbc680"
CHECKPOINT_BYTES = 1_262_047_414
WEIGHTS = "mms-fa.safetensors"


class WeightsError(Exception):
    """The checkpoint is not the plain tensors it should be."""


def path():
    return models_dir() / WEIGHTS


def is_ready():
    return path().is_file()


def ensure(progress=None):
    """The path of the verified safetensors weights, downloading them first if
    needed.

    Raises:
        SeparationError: The download failed or the file does not match.
        LimitError: Not enough disk space for the checkpoint and its conversion.
        WeightsError: The checkpoint holds more than tensors.
    """
    weights = path()
    if weights.is_file():
        return weights
    folder = models_dir()
    folder.mkdir(parents=True, exist_ok=True)
    limits.check_disk(
        2 * CHECKPOINT_BYTES + limits.DISK_MARGIN, limits.free_disk_bytes(folder)
    )
    checkpoint = folder / CHECKPOINT
    try:
        download_verified(
            URL, checkpoint, CHECKPOINT_SHA256, CHECKPOINT_BYTES, "MMS", progress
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
        raise WeightsError(f"The MMS model holds more than weights: {e}") from None
    if not isinstance(state, dict) or not all(
        isinstance(v, torch.Tensor) for v in state.values()
    ):
        raise WeightsError("The MMS model is not in the expected format.")
    tmp = weights.with_name(weights.name + ".tmp")
    try:
        save_file({k: v.contiguous() for k, v in state.items()}, str(tmp))
        os.replace(tmp, weights)
    finally:
        tmp.unlink(missing_ok=True)
