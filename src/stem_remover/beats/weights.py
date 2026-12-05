"""Download, verify and convert the Beat This! weights (final0), once.

MIT like its code, but not shipped in the repository (81 MB): the first song
analysed downloads them. From CPJKU's own server first; Python refused its
certificate chain on the author's machine ("certificate has expired", where
curl and the browser accepted it), so a Hugging Face copy at a fixed revision
is tried next. Either way the bytes must have the exact size and SHA-256
below (both copies are the same file), so where they come from doesn't
matter. As with BS-RoFormer (roformer/weights.py): the checkpoint is loaded
once with weights_only=True and only its tensors are kept, as safetensors,
the only file ever loaded afterwards.
"""

import logging
import os

from .. import limits
from ..downloads import download_verified
from ..errors import SeparationError
from ..roformer.weights import models_dir

log = logging.getLogger(__name__)

URLS = (
    "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt",
    "https://huggingface.co/Audante/beat-this-final0/resolve/"
    "5aabbf7a134a5db080d2a07050ca7f4d2b49dbfa/beat_this-final0.ckpt",
)
CHECKPOINT = "beat_this-final0.ckpt"
CHECKPOINT_SHA256 = "8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331"
CHECKPOINT_BYTES = 81_058_141
WEIGHTS = "beat_this-final0.safetensors"
_PREFIX = "model."  # the Lightning module's name for the network


class WeightsError(Exception):
    """The checkpoint is not what it should be."""


def path():
    return models_dir() / WEIGHTS


def is_ready():
    return path().is_file()


def ensure(progress=None):
    """The path of the verified safetensors weights, downloading them first if
    needed (from each of URLS in turn).

    Raises:
        SeparationError: Every download failed or none matched.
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
        for i, url in enumerate(URLS):
            try:
                download_verified(
                    url,
                    checkpoint,
                    CHECKPOINT_SHA256,
                    CHECKPOINT_BYTES,
                    "Beat This",
                    progress,
                )
                break
            except SeparationError:
                if i == len(URLS) - 1:
                    raise
                log.warning("Downloading the beat tracker from %s failed", url)
        convert(checkpoint, weights)
    finally:
        checkpoint.unlink(missing_ok=True)
    return weights


def convert(checkpoint, weights):
    """Load a checkpoint with weights_only=True and save its network's tensors
    as safetensors (without the Lightning module's "model." prefix)."""
    import pickle

    import torch
    from safetensors.torch import save_file

    try:
        loaded = torch.load(checkpoint, map_location="cpu", weights_only=True)
    except pickle.UnpicklingError as e:
        raise WeightsError(f"The beat tracker holds more than weights: {e}") from None
    state = loaded.get("state_dict") if isinstance(loaded, dict) else None
    if (
        not isinstance(state, dict)
        or not state
        or not all(
            isinstance(k, str) and k.startswith(_PREFIX) and isinstance(v, torch.Tensor)
            for k, v in state.items()
        )
    ):
        raise WeightsError("The beat tracker is not in the expected format.")
    # clone(): safetensors refuses tensors that share memory (the rotary
    # embedding is shared by every attention).
    tensors = {k[len(_PREFIX) :]: v.clone().contiguous() for k, v in state.items()}
    tmp = weights.with_name(weights.name + ".tmp")
    try:
        save_file(tensors, str(tmp))
        os.replace(tmp, weights)
    finally:
        tmp.unlink(missing_ok=True)
