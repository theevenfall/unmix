"""What the MMS aligner reads and writes, without importing torch."""

RATE = 16000
HOP = 320  # samples per output frame (5 * 2**6)
# The checkpoint's 31 outputs are fairseq's dictionary; 1-3 (<pad>, </s>,
# <unk>) are dropped, 0 is the CTC blank.
_DROPPED = (1, 2, 3)
LABELS = (
    "-", "a", "i", "e", "n", "o", "u", "t", "s", "r", "m", "k", "l", "d",
    "g", "h", "y", "b", "p", "w", "c", "v", "j", "z", "f", "'", "q", "x",
)  # fmt: skip
BLANK = 0

_CONV = [(512, 10, 5)] + [(512, 3, 2)] * 4 + [(512, 2, 2)] * 2


def frames(samples):
    """How many frames the model gives for `samples` of input."""
    n = samples
    for _, kernel, stride in _CONV:
        n = (n - kernel) // stride + 1
    return max(n, 0)
