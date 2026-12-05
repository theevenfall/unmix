#!/usr/bin/env python3
"""Build the demo song's pack (demo.py) from a song in the stem cache.

The pack is a zip: manifest.json, stems/<stem>.mp3, the song's tab, its cover
and DEMO-LICENSE.md as LICENSE.txt. It is built the same, byte for byte, from
the same files, and prints the SHA-256 and size to pin in demo.py. Publish it
as the file demo.URL names in the project's GitHub release; never commit it.

Run from the repository root:
    uv run python -m scripts.make_demo_pack SONG_FOLDER COVER.jpg OUT.zip \\
        --title "Mind on The Run" --artist "The Evenfall" --tab TAB.gp5 --second-track 2
SONG_FOLDER is the song's folder in a library (its meta.json and original/),
separated with Demucs from the master; COVER.jpg the cover to ship (the
album's). Without --tab the song's own tab, if it has one, is shipped.
"""

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

from stem_remover import demo, stem_cache
from stem_remover.stems import STEMS

_ROOT = Path(__file__).resolve().parent.parent
_WHEN = (2026, 1, 1, 0, 0, 0)  # every entry's time: the same pack each run


def _add(archive, name, data, compress=False):
    info = zipfile.ZipInfo(name, date_time=_WHEN)
    info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def _song_tab(song):
    """(file, second track) of the song's own tab, or (None, None)."""
    settings = song / "tab.json"
    if not settings.is_file():
        return None, None
    tab = json.loads(settings.read_text(encoding="utf-8"))
    return song / f"tab.{tab['ext']}", tab.get("second_track")


def build(song, cover, out, title, artist, tab_file=None, second_track=None):
    meta = json.loads((song / "meta.json").read_text(encoding="utf-8"))
    stems = json.loads((song / "original" / "meta.json").read_text(encoding="utf-8"))
    if stems.get("format") != "mp3":
        sys.exit("The song's stems are not MP3: play it once in this version first.")
    if tab_file is None:
        tab_file, second_track = _song_tab(song)
    tab = None
    if tab_file is not None:
        ext = tab_file.suffix.lstrip(".").lower()
        if ext not in stem_cache.TAB_EXTENSIONS:
            sys.exit(f"Not a tab: {tab_file}")
        tab = {"ext": ext, "second_track": second_track}
    manifest = {
        "format": demo.FORMAT,
        "title": title,
        "artist": artist,
        "track": title,
        "duration": meta["duration"],
        "model": meta["model"],
        "stems": {k: stems[k] for k in ("scale", "frames", "samplerate")},
        "tab": tab,
    }
    demo.read_manifest(json.dumps(manifest))  # the app must accept it
    with zipfile.ZipFile(out, "w") as archive:
        _add(archive, demo.MANIFEST, json.dumps(manifest, indent=2) + "\n", True)
        licence = (_ROOT / "DEMO-LICENSE.md").read_bytes()
        _add(archive, demo.LICENSE, licence, True)
        _add(archive, demo.COVER, cover.read_bytes())
        if tab is not None:
            _add(archive, f"tab.{tab['ext']}", tab_file.read_bytes(), True)
        for stem in STEMS:
            path = song / "original" / f"{stem}.mp3"
            _add(archive, f"stems/{stem}.mp3", path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("song", type=Path, help="the song's folder in a library")
    parser.add_argument("cover", type=Path, help="its cover (JPEG)")
    parser.add_argument("out", type=Path, help="the pack to write (.zip)")
    parser.add_argument("--title", required=True, help="the song's name")
    parser.add_argument("--artist", required=True, help="its artist")
    parser.add_argument("--tab", type=Path, help="a Guitar Pro file to ship")
    parser.add_argument("--second-track", type=int, help="the tab's second track")
    args = parser.parse_args()
    build(
        args.song,
        args.cover,
        args.out,
        args.title,
        args.artist,
        args.tab,
        args.second_track,
    )
    data = args.out.read_bytes()
    print(f"Wrote {args.out}")
    print(f'SHA256 = "{hashlib.sha256(data).hexdigest()}"')
    print(f"SIZE = {len(data)}")


if __name__ == "__main__":
    main()
