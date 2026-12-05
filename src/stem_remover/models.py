"""The separation models a job can use. Both give the six stems in STEMS.

- htdemucs_6s (Demucs): the default. Clear license (MIT), fast, reasonable
  on CPU.
- bs_roformer_sw (BS-RoFormer SW): opt-in (optin.ROFORMER: off until the user
  accepts its notice, its weights' licence being unknown). Cleaner vocals,
  drums and bass in published benchmarks; meant for an NVIDIA GPU (~5x slower
  than Demucs there, far slower on the CPU). Its weights (~700 MB) are
  downloaded the first time it is used (roformer/weights.py). Not on macOS
  (available()).
"""

import sys

DEMUCS = "htdemucs_6s"
ROFORMER = "bs_roformer_sw"
DEFAULT = DEMUCS

LABELS = {DEMUCS: "Demucs", ROFORMER: "BS-RoFormer"}


def available(platform=None):
    """The models this computer may use, the default first. On macOS only
    Demucs: BS-RoFormer would run on the CPU there (MPS lacks its complex
    STFT, devices.for_model), far too slow, and it was never tried on a Mac."""
    platform = sys.platform if platform is None else platform
    return (DEMUCS,) if platform == "darwin" else (DEMUCS, ROFORMER)
