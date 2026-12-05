"""Track a song's beats in a process of its own, so torch and the model's
memory go when it ends.

    python -m stem_remover.beats < request.json > result.json

The request: {"stems": [paths of the stems, summed], "device": "cuda", "mps"
or "cpu"}. Logs go to stderr (the server logs them if it fails). The result:
{"version", "beats", "downbeats"} in seconds. Exit code 3: the weights could
not be had (try again later); 1: anything else.
"""

import json
import logging
import sys

from .. import audio, quiet
from . import EXIT_NO_WEIGHTS, RATE, VERSION, load, logits, to_times

log = logging.getLogger("stem_remover.beats")


def _logits(wave, device):
    import torch

    try:
        return logits(load(device), wave, device)
    except torch.OutOfMemoryError:
        if device == "cpu":
            raise
        log.warning("Not enough GPU memory to track the beats; using the CPU")
        torch.cuda.empty_cache()
        return logits(load("cpu"), wave, "cpu")


def main():
    quiet.hide_child_windows()  # its ffmpeg must not flash a console
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    request = json.loads(sys.stdin.read())
    paths = [str(p) for p in request["stems"]]
    from . import weights

    try:
        weights.ensure()
    except Exception:
        log.exception("The beat tracker's weights could not be had")
        return EXIT_NO_WEIGHTS
    wave = sum(audio.decode(p, RATE).mean(axis=0) for p in paths)
    device = request.get("device")
    # MPS is untested for this model; anything unknown runs on the CPU.
    beat, down = _logits(wave, device if device == "cuda" else "cpu")
    beats, downbeats = to_times(beat, down)
    sys.stdout.write(
        json.dumps(
            {
                "version": VERSION,
                "beats": [round(float(t), 4) for t in beats],
                "downbeats": [round(float(t), 4) for t in downbeats],
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
