"""Time a song's words in a process of its own, so the model's memory goes when it ends.

    python -m stem_remover.wordsync < request.json > result.json

The request: {"vocals": path of the vocals stem, "lines": [{"text"}], "times":
[seconds or null per line], "banded": bool, "device": "cuda", "mps" or "cpu"}.
Logs go to stderr (the server logs them if it fails). The result is wordsync.align's.
Exit code 3: the weights could not be had (try again later); 1: anything else.
"""

import json
import logging
import sys

from .. import audio, quiet
from . import EXIT_NO_WEIGHTS, align, emissions, letters, load, voice

log = logging.getLogger("stem_remover.wordsync")


def _emission(wave, device):
    import torch

    try:
        return emissions(load(device), wave, device)
    except torch.OutOfMemoryError:
        if device == "cpu":
            raise
        log.warning("Not enough GPU memory to time the words; using the CPU")
        torch.cuda.empty_cache()
        return emissions(load("cpu"), wave, "cpu")


def main():
    quiet.hide_child_windows()  # its ffmpeg must not flash a console
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    request = json.loads(sys.stdin.read())
    lines = [{"text": str(line.get("text") or "")} for line in request["lines"]]
    times = [t if isinstance(t, int | float) else None for t in request["times"]]
    from . import weights

    try:
        weights.ensure()
    except Exception:
        log.exception("The word aligner's weights could not be had")
        return EXIT_NO_WEIGHTS
    wave = audio.decode(request["vocals"], letters.RATE).mean(axis=0)
    device = request.get("device")
    # MPS is untested for this model; anything unknown runs on the CPU.
    emission = _emission(wave, device if device == "cuda" else "cpu")
    result = align(lines, times, emission, bool(request.get("banded")), voice(wave))
    sys.stdout.write(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
