"""Which device separates the songs: an NVIDIA GPU (CUDA), an Apple GPU (MPS) or
the CPU, picked once per process in that order.

STEM_REMOVER_DEVICE=cuda|mps|cpu forces one, e.g. CPU to compare or to rule
out a GPU problem. A forced device that is not available is an error, not a
silent fallback to CPU: the server refuses to start and says why.
"""

import functools
import os
from dataclasses import dataclass

from . import models

DEVICE_ENV = "STEM_REMOVER_DEVICE"
CHOICES = ("cuda", "mps", "cpu")


class DeviceError(Exception):
    """The device asked for in STEM_REMOVER_DEVICE can't be used."""


@dataclass(frozen=True)
class Device:
    type: str  # one of CHOICES
    name: str  # e.g. "NVIDIA GeForce RTX 3060 Laptop GPU"
    forced: bool  # chosen with STEM_REMOVER_DEVICE


def _available():
    """The usable devices, best first. Imports torch: call it once."""
    import torch

    found = []
    if torch.cuda.is_available():
        found.append(Device("cuda", torch.cuda.get_device_name(0), False))
    if torch.backends.mps.is_available():
        found.append(Device("mps", "Apple GPU (MPS)", False))
    found.append(Device("cpu", "CPU", False))
    return found


def detect(environ=None):
    """The device to use, honoring STEM_REMOVER_DEVICE.

    Raises:
        DeviceError: The variable names an unknown or unavailable device.
    """
    environ = os.environ if environ is None else environ
    wanted = environ.get(DEVICE_ENV, "").strip().lower()
    available = _available()
    if not wanted:
        return available[0]
    if wanted not in CHOICES:
        raise DeviceError(
            f"{DEVICE_ENV}={wanted!r} is not a device; use one of: {', '.join(CHOICES)}."
        )
    for device in available:
        if device.type == wanted:
            return Device(device.type, device.name, True)
    raise DeviceError(
        f"{DEVICE_ENV}={wanted} but that device is not available here "
        f"(available: {', '.join(d.type for d in available)})."
    )


@functools.cache
def current():
    """detect(), once per process: torch is imported only the first time."""
    return detect()


def for_model(model, device=None):
    """The device `model` runs on, given the selected one (default: current()).

    BS-RoFormer does its STFT in complex numbers, which MPS does not support,
    so on a Mac it runs on the CPU. Demucs moves its complex parts to the CPU
    by itself and runs the rest on MPS.
    """
    device = current().type if device is None else device
    if model == models.ROFORMER and device == "mps":
        return "cpu"
    return device
