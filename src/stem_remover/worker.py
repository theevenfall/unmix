"""A separation worker: loads one model once, then separates file after file.

Starting a separation costs seconds before any audio is processed (Python,
torch, the model's weights onto the device): 3.6 s for Demucs, 5.5 s for
BS-RoFormer, measured. A job's songs used to pay it each; one worker per
job pays it once.

Protocol (stem_separator.StemSeparator drives it): one JSON object per line
on stdin, {"input": path, "out": folder}. On stderr, progress as the
one-shot children printed it (Demucs's tqdm bar, "PROGRESS 0.42" for
BS-RoFormer), then "DONE" or "FAILED <reason>" for each file. "READY" once
the model is loaded. End of stdin ends the worker.

Run as: python -m stem_remover.worker --model htdemucs_6s --device cuda
        [--weights path/to/bs_roformer.safetensors]
"""

import argparse
import json
import os
import sys
import traceback
from pathlib import Path

from . import models, quiet


def cpu_jobs(device):
    """Demucs's `jobs` (chunks separated side by side): 2 on a CPU with 4
    threads or more, 0 otherwise. On 8 cores a 30 s excerpt took 9.9 s with
    0, 6.9 s with 2 and 4 alike (measured); a GPU is busy enough already."""
    return 2 if device == "cpu" and (os.cpu_count() or 1) >= 4 else 0


def _demucs(model, device):
    """Demucs as its CLI runs it (demucs.separate.main, default options),
    writing unclipped float32 like --float32 --clip-mode none."""
    from demucs.api import save_audio

    from . import demucs_weights

    if model != models.DEMUCS:
        raise ValueError(f"no verified weights for {model!r}")
    separator = demucs_weights.separator(
        device=device,
        shifts=1,
        split=True,
        overlap=0.25,
        progress=True,
        jobs=cpu_jobs(device),
        segment=None,
    )

    def run(track, out):
        _, stems = separator.separate_audio_file(Path(track))
        out.mkdir(parents=True, exist_ok=True)
        for name, source in stems.items():
            save_audio(
                source,
                str(out / f"{name}.wav"),
                samplerate=separator.samplerate,
                clip="none",
                as_float=True,
            )

    return run


def _roformer(device, weights):
    """BS-RoFormer as roformer/__main__.py runs it."""
    import soundfile as sf
    from safetensors.torch import load_file

    from . import audio
    from .roformer import INSTRUMENTS, SAMPLE_RATE, build_model
    from .roformer.separate import separate

    model = build_model()
    model.load_state_dict(load_file(str(weights)), strict=True)
    model = model.to(device).eval()

    def report(fraction):
        print(f"PROGRESS {fraction:.4f}", file=sys.stderr, flush=True)

    def run(track, out):
        # The model is trained at 44.1 kHz and does not resample; YouTube is 48 kHz.
        mix = audio.decode(track, SAMPLE_RATE)
        if mix.shape[1] == 0:
            raise ValueError(f"'{Path(track).name}' has no audio")
        stems = separate(model, mix, device, progress=report)
        out.mkdir(parents=True, exist_ok=True)
        for name, stem in zip(INSTRUMENTS, stems, strict=True):
            sf.write(str(out / f"{name}.wav"), stem.T, SAMPLE_RATE, subtype="FLOAT")

    return run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", choices=list(models.LABELS), required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--weights", type=Path)
    args = parser.parse_args(argv)
    quiet.hide_child_windows()  # its ffmpeg must not flash a console
    if args.model == models.ROFORMER:
        run = _roformer(args.device, args.weights)
    else:
        run = _demucs(args.model, args.device)
    print("READY", file=sys.stderr, flush=True)

    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        try:
            run(request["input"], Path(request["out"]))
        except Exception as e:  # report it and wait for the next file
            traceback.print_exc()
            # One line: the reader splits on "\r" too (tqdm's bars).
            reason = " ".join(f"{type(e).__name__}: {e}".splitlines())
            print(f"FAILED {reason}", file=sys.stderr, flush=True)
        else:
            print("DONE", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
