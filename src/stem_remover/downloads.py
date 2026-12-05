"""Download a model file whose exact size and SHA-256 are known in advance.

The file is written to "<name>.part", hashed as it arrives, and renamed to its
final name only when both match: a file under the final name is always
complete and verified. Anything else (a network error, a different file, a
cancel) leaves nothing behind.
"""

import hashlib
import os
import urllib.error
import urllib.request

from .errors import JobCancelled, SeparationError

_BLOCK = 1 << 20


def download_verified(url, dest, sha256, size, label, progress=None, cancel=None):
    """Download `url` to `dest`, keeping it only if it is `size` bytes with
    that SHA-256.

    Args:
        label: The model's name for messages, e.g. "Demucs".
        progress: Called as progress(bytes_done, bytes_total).
        cancel (threading.Event or None): Stops the download when set.

    Raises:
        SeparationError: The download failed (model_download_failed) or the
            file does not match (model_mismatch).
        JobCancelled: `cancel` was set.
    """
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    done = 0
    request = urllib.request.Request(url, headers={"User-Agent": "stem-remover"})
    try:
        with (
            urllib.request.urlopen(request, timeout=30) as response,
            open(part, "wb") as out,
        ):
            while block := response.read(_BLOCK):
                if cancel is not None and cancel.is_set():
                    raise JobCancelled()
                done += len(block)
                if done > size:
                    break
                digest.update(block)
                out.write(block)
                if progress is not None:
                    progress(done, size)
        if done != size or digest.hexdigest() != sha256:
            raise SeparationError(
                f"The downloaded {label} model does not match the expected "
                "one (size or SHA-256); it was discarded.",
                code="model_mismatch",
                model=label,
            )
        os.replace(part, dest)
    except (urllib.error.URLError, OSError) as e:
        reason = str(getattr(e, "reason", None) or e)
        raise SeparationError(
            f"Could not download the {label} model: {reason}",
            code="model_download_failed",
            model=label,
            detail=reason,
        ) from None
    finally:
        part.unlink(missing_ok=True)
