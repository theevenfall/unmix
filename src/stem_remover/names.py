"""A song's artist and track as plain as they can be told: what a release, a
channel or a file name adds to them left out, so the library lists and sorts
them alike whichever video or file a song came from.

Only names found automatically go through here (YouTube's tags, a video's
title, a file's name); a name the user typed is kept as written.

Left out of a track: release notes such as "(Remastered 2009)", "- 2011
Remaster", "[Album Version]", "(Studio Version)", "(Official Audio)", a
"(feat. Someone)" and a file's track number ("01 - "). Kept: what says the
recording is another one ("Live", "Acoustic", "Demo", "Remix", "Edit"...),
since that is not the same audio.
Left out of an artist: a leading "The" ("The Evenfall" sorts under E),
a "feat. Someone", and YouTube's " - Topic" and "VEVO" channel endings.
"""

import re

# Words that make a bracket or a dash's tail a release note, never part of
# the song's name. "version" and "mix" only together with a word saying
# which (album, studio, single, mono...), so "Remix" or "Live Version" stay.
_NOTE = (
    r"(?:(?:\d{4}\s+)?(?:digital(?:ly)?\s+)?remaster(?:ed)?(?:\s+version)?(?:\s+\d{4})?"
    r"|(?:\d{4}\s+)?(?:digital\s+)?remix(?:ed)?\s+(?:and|&)\s+remaster(?:ed)?(?:\s+\d{4})?"
    r"|(?:album|studio|single|lp|original|mono|stereo|explicit|clean)\s+(?:version|mix|edit)"
    r"|(?:album|studio|single|lp)"
    r"|explicit|clean|mono|stereo|bonus\s+track|deluxe(?:\s+edition)?"
    r"|official(?:\s+(?:music|lyric|lyrics))?(?:\s+(?:audio|video|visuali[sz]er))?"
    r"|(?:video|audio)\s+oficial|oficial"
    r"|(?:official\s+)?(?:lyric|lyrics)(?:\s+video)?|letra|con\s+letra"
    r"|audio|video|vídeo|visuali[sz]er|hd|hq|4k|high\s+quality|alta\s+calidad"
    r"|(?:feat|ft|featuring)\.?\s+[^)\]]+"
    r")"
)
_BRACKET_NOTE = re.compile(
    rf"\s*[\(\[]\s*{_NOTE}(?:\s*[/,;]\s*{_NOTE})*\s*[\)\]]", re.IGNORECASE
)
_DASH_NOTE = re.compile(
    rf"\s+[-–—]\s+{_NOTE}(?:\s*[/,;]\s*{_NOTE})*\s*$", re.IGNORECASE
)
_FEAT_TAIL = re.compile(r"\s+(?:feat|ft|featuring)\.?\s+.+$", re.IGNORECASE)
_TRACK_NUMBER = re.compile(r"^\d{1,2}\s*(?:[.\-–—_]\s*|\s+-\s+)(?=\S)")
_THE = re.compile(r"^the\s+", re.IGNORECASE)
_CHANNEL = re.compile(r"(?:\s+-\s+topic|\s*vevo)$", re.IGNORECASE)


def _tidy(text):
    return " ".join(text.split()).strip(" -–—_")


def strip_track_number(text):
    """A file name's leading track number left out ("01 - Freak Show", "3. Freak Show");
    "1979" or "50 Lanterns" stay."""
    return _TRACK_NUMBER.sub("", text)


def clean_track(text):
    """The track's name without release notes; the text as given if they
    were all it said ("(Remastered)" alone stays)."""
    text = _tidy(str(text or ""))
    clean = strip_track_number(text)
    for _ in range(3):  # "Song - 2011 Remaster (Mono Version)"
        before = clean
        clean = _DASH_NOTE.sub("", _BRACKET_NOTE.sub("", clean)).strip()
        if clean == before:
            break
    clean = _FEAT_TAIL.sub("", clean)
    return _tidy(clean) or text


def clean_artist(text):
    """The artist's name without a leading "The", a featured guest or a
    YouTube channel's ending; the text as given if nothing else is left
    ("The The" stays)."""
    text = _tidy(str(text or ""))
    clean = _tidy(_FEAT_TAIL.sub("", _CHANNEL.sub("", text)))
    rest = _THE.sub("", clean)
    if rest and rest.casefold() != "the":
        clean = rest
    return clean or text
