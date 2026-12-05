#!/usr/bin/env python3
"""Manual check: run a YouTube search through yt-dlp (needs network).

Run from the repository root: uv run python -m scripts.check_youtube_search
"""

import yt_dlp


def main():
    query = "test"
    options = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }
    print(f"Searching for: {query}")
    with yt_dlp.YoutubeDL(options) as ydl:
        results = ydl.extract_info(f"ytsearch3:{query}", download=False)
    entries = [e for e in (results or {}).get("entries", []) if e]
    if not entries:
        print("No results found")
        raise SystemExit(1)
    print(f"\nFound {len(entries)} results:\n")
    for i, entry in enumerate(entries, 1):
        video_id = entry.get("id", "")
        print(f"{i}. {entry.get('title', 'Untitled')}")
        print(
            f"   Channel: {entry.get('channel') or entry.get('uploader') or 'unknown'}"
        )
        print(f"   Duration: {entry.get('duration') or 0} s")
        print(f"   URL: https://www.youtube.com/watch?v={video_id}\n")


if __name__ == "__main__":
    main()
