"""Separate a whole song with BS-RoFormer, one chunk at a time.

The overlap-add follows the upstream inference (demix_track in
bs-roformer-infer): reflect-pad both ends, run overlapping chunks, weight each
with a window that fades in and out, and divide by the summed weights. The
difference is where the song lives: upstream keeps the input and both
full-length accumulators on the GPU, so VRAM grows with the song (about
260 MB per minute: a 10-minute song nearly fills 6 GB). Here only the current
chunk goes to the device; the song and the accumulators stay in RAM, so VRAM
is the same for 3 minutes or 30.
"""

from contextlib import nullcontext

import numpy as np
import torch
import torch.nn.functional as F

from . import CHUNK_SIZE, NUM_OVERLAP


def windowing_array(size, fade):
    """Ones with a linear fade-in and fade-out of `fade` samples."""
    window = torch.ones(size)
    window[:fade] *= torch.linspace(0, 1, fade)
    window[-fade:] *= torch.linspace(1, 0, fade)
    return window


def separate(
    model,
    mix,
    device="cpu",
    chunk_size=CHUNK_SIZE,
    num_overlap=NUM_OVERLAP,
    progress=None,
    half=True,
):
    """Run `model` over a whole song.

    Args:
        model: A BSRoformer in eval mode, already on `device`.
        mix: float32 array (channels, frames).
        device: Where each chunk runs. CUDA runs under autocast (fp16), like
            upstream; CPU runs in float32.
        progress: Called with the fraction done (0..1) after each chunk.
        half: False keeps CUDA in float32 too (for comparing
            both); the app always uses the default.

    Returns:
        np.ndarray: float32 (stems, channels, frames), not clipped or normalized.
    """
    step = chunk_size // num_overlap
    fade = chunk_size // 10
    border = chunk_size - step
    frames = mix.shape[1]

    audio = torch.from_numpy(np.ascontiguousarray(mix, dtype=np.float32))
    padded = frames > 2 * border and border > 0
    if padded:
        audio = F.pad(audio, (border, border), mode="reflect")
    total = audio.shape[1]

    window = windowing_array(chunk_size, fade)
    result = None
    # One weight per frame: every stem and channel gets the same window.
    counter = torch.zeros(total)
    autocast = (
        torch.autocast(device_type="cuda")
        if half and torch.device(device).type == "cuda"
        else nullcontext()
    )
    with torch.no_grad(), autocast:
        for start in range(0, total, step):
            part = audio[:, start : start + chunk_size]
            length = part.shape[-1]
            if length < chunk_size:
                # Reflect needs the pad shorter than the part; else zeros.
                mode = "reflect" if length > chunk_size // 2 + 1 else "constant"
                part = F.pad(part, (0, chunk_size - length), mode=mode)

            out = model(part.unsqueeze(0).to(device))[0].float().cpu()
            if result is None:
                result = torch.zeros((out.shape[0], out.shape[1], total))

            weights = window.clone()
            if start == 0:
                weights[:fade] = 1
            elif start + chunk_size >= total:
                weights[-fade:] = 1
            result[..., start : start + length] += out[..., :length] * weights[:length]
            counter[start : start + length] += weights[:length]
            if progress is not None:
                progress(min(1.0, (start + step) / total))

    result /= counter  # in place: a second full-length copy would double the RAM
    stems = result.numpy()
    np.nan_to_num(stems, copy=False, nan=0.0)
    if padded:
        stems = stems[..., border:-border]
    return stems
