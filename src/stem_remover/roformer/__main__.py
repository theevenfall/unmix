"""Separate one audio file with BS-RoFormer SW, in a process of its own.

    python -m stem_remover.roformer INPUT OUT_DIR WEIGHTS [--device cuda|cpu]

Writes OUT_DIR/<stem>.wav for the six stems: float32, 44.1 kHz, the input's
length, not clipped. Like Demucs, it runs as a child process so a crash cannot
take the server down, cancelling is a kill, and the model's memory is freed
when it exits.

WEIGHTS is a safetensors file the server has already checked (weights.py):
loading it cannot run code, and strict=True refuses any other architecture.
"""

import argparse
import sys
from pathlib import Path

import soundfile as sf
import torch
from safetensors.torch import load_file

from .. import audio
from . import INSTRUMENTS, SAMPLE_RATE, build_model
from .separate import separate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("weights", type=Path)
    parser.add_argument(
        "--device", default="cuda" if torch.cuda.is_available() else "cpu"
    )
    args = parser.parse_args(argv)

    # The model is trained at 44.1 kHz and does not resample; YouTube is 48 kHz.
    mix = audio.decode(args.input, SAMPLE_RATE)
    if mix.shape[1] == 0:
        raise SystemExit(f"'{args.input.name}' has no audio")

    model = build_model()
    model.load_state_dict(load_file(str(args.weights)), strict=True)
    model = model.to(args.device).eval()

    # The server reads these from stderr to show how far the song is
    # (stem_separator.parse_progress).
    def report(fraction):
        print(f"PROGRESS {fraction:.4f}", file=sys.stderr, flush=True)

    stems = separate(model, mix, args.device, progress=report)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, stem in zip(INSTRUMENTS, stems, strict=True):
        sf.write(
            str(args.out_dir / f"{name}.wav"), stem.T, SAMPLE_RATE, subtype="FLOAT"
        )


if __name__ == "__main__":
    main()
