"""The htdemucs_6s weights, verified before Demucs ever loads them.

Demucs loads its checkpoint as a full pickle (weights_only=False), which can
run code. torch.hub only checks the first 8 hex digits of the file's SHA-256,
and only when it downloads it: a file already in torch hub's cache is loaded
as it is. So the server does it instead, before the first separation of each
process:

- a file already in torch hub's cache must have the exact size and SHA-256
  below, or it is deleted and downloaded again;
- a missing file is downloaded by the server (downloads.download_verified:
  size and SHA-256 checked before it gets its final name), to the place where
  Demucs looks for it, so Demucs never downloads anything itself.

Meta publishes no checksum but the 8 digits in the file name; the full hash
below is that of a copy whose SHA-256 starts with them (34c22ccb).

Demucs 4.1's own loader (demucs.pretrained.get_model, which demucs.api.Separator
calls) asks the Hugging Face hub first and only falls back to this file when
the hub can't be reached: online, it loaded an unverified copy (the same
tensors, checked) and made a request every time a worker started. separator()
builds the model from this file alone, verified again, and never asks the hub.
"""

import hashlib
import logging
from pathlib import Path

from . import limits
from .downloads import download_verified

log = logging.getLogger(__name__)

FILE = "5c90dfd2-34c22ccb.th"  # demucs/remote/files.txt, htdemucs_6s.yaml
URL = "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/" + FILE
SHA256 = "34c22ccb381c6f9fdbf324f04e1e2fe21aaaf293f5ded163a162697ff9a02ddd"
BYTES = 54_996_327

_verified = False  # once per process: the server is the only one writing it
_BLOCK = 1 << 20


def path():
    """Where Demucs looks for the checkpoint: torch hub's cache, which
    TORCH_HOME moves (the Demucs process inherits the server's environment)."""
    import torch

    return Path(torch.hub.get_dir()) / "checkpoints" / FILE


def is_ready():
    return _verified


def ensure(progress=None, cancel=None):
    """The path of the verified checkpoint, checking or downloading it first.

    Args:
        progress: Called as progress(bytes_done, bytes_total) while downloading.
        cancel (threading.Event or None): Stops the download when set.

    Raises:
        SeparationError: The download failed or does not match.
        LimitError: Not enough disk space for it.
        JobCancelled: `cancel` was set.
    """
    global _verified
    target = path()
    if _verified:
        return target
    if target.is_file():
        if _matches(target):
            _verified = True
            return target
        log.warning(
            "%s does not match the expected Demucs weights: replacing it", target
        )
        target.unlink()
    target.parent.mkdir(parents=True, exist_ok=True)
    limits.check_disk(BYTES + limits.DISK_MARGIN, limits.free_disk_bytes(target.parent))
    download_verified(URL, target, SHA256, BYTES, "Demucs", progress, cancel)
    _verified = True
    return target


def _matches(file):
    if file.stat().st_size != BYTES:
        return False
    digest = hashlib.sha256()
    with open(file, "rb") as f:
        while block := f.read(_BLOCK):
            digest.update(block)
    return digest.hexdigest() == SHA256


class WeightsError(Exception):
    """The checkpoint is missing or not the one this module verifies."""


def load_bag():
    """htdemucs_6s, as Demucs builds it from demucs/remote/htdemucs_6s.yaml
    (one model, no weights, no segment), from the verified checkpoint only.

    Raises:
        WeightsError: The file is missing or does not match SHA256: nothing
        is unpickled then.
    """
    from demucs.apply import BagOfModels
    from demucs.states import load_model

    target = path()
    if not (target.is_file() and _matches(target)):
        raise WeightsError(f"{target} is missing or not the verified Demucs weights")
    bag = BagOfModels([load_model(target)])
    return bag.eval()


def separator(**options):
    """A demucs.api.Separator for htdemucs_6s whose model comes from load_bag(),
    never from the Hugging Face hub. `options` are Separator's own (device,
    shifts, overlap, split, segment, jobs, progress, callback)."""
    from demucs.api import Separator

    class VerifiedSeparator(Separator):
        # Separator.__init__ calls _load_model() (demucs 4.1.0); this one does
        # what the original does after demucs.pretrained.get_model().
        def _load_model(self):
            self._model = load_bag()
            self._audio_channels = self._model.audio_channels
            self._samplerate = self._model.samplerate

    return VerifiedSeparator(model="htdemucs_6s", **options)
