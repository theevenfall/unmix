"""Whole-or-nothing file writes, safe when two threads write the same file.

Each write goes to its own temporary file beside the target (a fixed name like
`x.json.tmp` let two writers clobber each other's half-written copy), then
replaces the target in one step. On Windows that step is refused while another
thread holds the target open (reading it, or replacing it at that moment), so
it is retried for a moment before giving up.
"""

import json
import os
import tempfile
import time
from pathlib import Path

_REPLACE_TRIES = 50
_REPLACE_WAIT = 0.01  # seconds: half a second in all


def write_bytes(path, data):
    """Write `data` to `path` whole: a crash mid-write leaves the old file."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_json(path, data, **dumps):
    """write_bytes of `data` as UTF-8 JSON (`dumps`: json.dumps options)."""
    write_bytes(path, json.dumps(data, **dumps).encode("utf-8"))


def replace(source, target):
    """os.replace, retried while Windows refuses it for a file someone holds."""
    for attempt in range(_REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == _REPLACE_TRIES - 1:
                raise
            time.sleep(_REPLACE_WAIT)
