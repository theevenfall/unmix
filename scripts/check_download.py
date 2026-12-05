"""Manual check: download one YouTube video's audio into mp3_tmp/ (needs network).

Run from the repository root, with a video you have the right to download:
    uv run python -m scripts.check_download URL
"""

import sys
import time
from pathlib import Path

from stem_remover.errors import DownloadError
from stem_remover.yt_downloader import YtDownloader, yt_dlp_version


def main():
    if len(sys.argv) != 2:
        print("Usage: uv run python -m scripts.check_download URL")
        raise SystemExit(2)
    url = sys.argv[1]
    print(f"Downloading {url} with yt-dlp {yt_dlp_version()}...")
    out = Path("mp3_tmp")
    out.mkdir(exist_ok=True)
    downloader = YtDownloader()
    downloader.ydl_opts["outtmpl"] = str(out / "%(title)s.%(ext)s")
    started = time.monotonic()
    try:
        path = downloader.download(url)
    except DownloadError as e:
        print(f"✗ Failed ({e.code}): {e}")
        print("  If every video fails, update yt-dlp: uv sync --upgrade-package yt-dlp")
        raise SystemExit(1) from None
    print(f"✓ {path} in {time.monotonic() - started:.1f} s")


if __name__ == "__main__":
    main()
