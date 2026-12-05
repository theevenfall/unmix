"""Title and artist of a Guitar Pro file, read from its header only.

The tab folder index (tab_folder.py) needs to know which song each file is
without parsing it whole (alphaTab does that in the page). Each format keeps
them in its own way:

- .gp3 .gp4 .gp5: right after the version string, as length-prefixed
  strings: title, subtitle, artist...
- .gp (Guitar Pro 7+): a zip with the score as XML, Content/score.gpif,
  whose <Title> and <Artist> come first.
- .gpx (Guitar Pro 6): the same XML in Guitar Pro's own container, "BCFS"
  sectors, usually compressed as "BCFZ" (a small LZ77 variant, decoded as
  alphaTab's GpxFileSystem does).

Anything unreadable gives {}: the file's name still says what it is.
"""

import logging
import re
import struct
import zipfile
from html import unescape

from . import limits

log = logging.getLogger(__name__)

_HEADER_BYTES = 64 * 1024  # GP3-5 tags sit in the first few hundred bytes
_MAX_GPX_BYTES = 64 << 20  # a decompressed GPX larger than this is not a tab
_SECTOR = 0x1000


def read_tags(path):
    """{"title"?: str, "artist"?: str} of the Guitar Pro file at `path`, the
    ones it has; {} if it can't be read."""
    try:
        ext = path.suffix.lower().lstrip(".")
        if ext in ("gp3", "gp4", "gp5"):
            with path.open("rb") as f:
                return _clean(_gp345_tags(f.read(_HEADER_BYTES)))
        if ext == "gp":
            with zipfile.ZipFile(path) as z, z.open("Content/score.gpif") as f:
                return _clean(_gpif_tags(f.read(_HEADER_BYTES)))
        if ext == "gpx":
            if path.stat().st_size > limits.MAX_TAB_BYTES:  # read whole: capped
                return {}
            return _clean(_gpif_tags(_gpx_score(path.read_bytes())))
    except Exception as exc:  # untrusted files: zlib, encrypted entries, bad methods...
        # One bad file must not stop the tab folder's scan (tab_folder._scan).
        log.debug("Tags of %s unreadable: %r", path, exc)
    return {}


def _clean(tags):
    return {k: v.strip() for k, v in tags.items() if isinstance(v, str) and v.strip()}


# --- GP3-5 ------------------------------------------------------------------


def _text(raw):
    """Older Guitar Pro wrote Windows-1252; some tools write UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _gp345_tags(data):
    # Version: one length byte, then 30 bytes, whatever the length.
    pos = 31
    fields = []
    for _ in range(3):  # title, subtitle, artist
        # An int32 (the string's size + 1), then a length byte, then the text.
        (_size,) = struct.unpack_from("<i", data, pos)
        length = data[pos + 4]
        start = pos + 5
        if start + length > len(data):
            raise ValueError("truncated header")
        fields.append(_text(data[start : start + length]))
        pos = start + max(length, _size - 1)
    title, _subtitle, artist = fields
    return {"title": title, "artist": artist}


# --- GP7 and GP6: score.gpif ------------------------------------------------


def _gpif_field(xml, name):
    match = re.search(
        rf"<{name}>\s*(?:<!\[CDATA\[(.*?)\]\]>|([^<]*))\s*</{name}>", xml, re.S
    )
    if not match:
        return None
    return match.group(1) if match.group(1) is not None else unescape(match.group(2))


def _gpif_tags(data):
    xml = data.decode("utf-8", errors="replace")
    score = xml.split("<Score>", 1)[1] if "<Score>" in xml else xml
    return {
        "title": _gpif_field(score, "Title"),
        "artist": _gpif_field(score, "Artist"),
    }


def _gpx_score(data):
    """score.gpif out of a .gpx file."""
    if data[:4] == b"BCFZ":
        data = _bcfz_decompress(data)
    if data[:4] != b"BCFS":
        raise ValueError("not a Guitar Pro 6 file")
    return _bcfs_file(data[4:], "score.gpif")


class _Bits:
    """Reads a byte string bit by bit, most significant bit first."""

    def __init__(self, data):
        self.data = data
        self.pos = 0  # in bits

    def bit(self):
        byte = self.data[self.pos >> 3]  # IndexError past the end
        value = (byte >> (7 - (self.pos & 7))) & 1
        self.pos += 1
        return value

    def bits(self, count):
        value = 0
        for _ in range(count):
            value = (value << 1) | self.bit()
        return value

    def bits_reversed(self, count):
        value = 0
        for i in range(count):
            value |= self.bit() << i
        return value


def _bcfz_decompress(data):
    """BCFZ: an int32 length, then runs of either literal bytes or copies of
    earlier output (offset back, size), each a flag bit first."""
    (expected,) = struct.unpack_from("<i", data, 4)
    if not 0 < expected <= _MAX_GPX_BYTES:
        raise ValueError("unlikely GPX size")
    bits = _Bits(data[8:])
    out = bytearray()
    try:
        while len(out) < expected:
            if bits.bit():
                word = bits.bits(4)
                offset = bits.bits_reversed(word)
                size = bits.bits_reversed(word)
                start = len(out) - offset
                if offset == 0 or start < 0:
                    raise ValueError("bad GPX copy")
                out += out[start : start + min(offset, size)]
            else:
                for _ in range(bits.bits_reversed(2)):
                    out.append(bits.bits(8))
    except IndexError:
        pass  # the stream may end short of the length, as alphaTab allows
    return bytes(out[:expected])


def _bcfs_file(data, name):
    """A file out of BCFS sectors: each sector of 4096 bytes is an entry
    (type 2: a file, with its name, size and the sectors holding it)."""
    offset = _SECTOR
    while offset + 3 < len(data):
        (kind,) = struct.unpack_from("<i", data, offset)
        if kind == 2:
            raw = data[offset + 4 : offset + 4 + 127]
            entry = raw.split(b"\0", 1)[0].decode("utf-8", errors="replace")
            (size,) = struct.unpack_from("<i", data, offset + 0x8C)
            if entry == name:
                chunks = []
                pointer = offset + 0x94
                while True:
                    (sector,) = struct.unpack_from("<i", data, pointer)
                    if sector == 0:
                        break
                    chunks.append(data[sector * _SECTOR : (sector + 1) * _SECTOR])
                    pointer += 4
                return b"".join(chunks)[:size]
        offset += _SECTOR
    raise KeyError(name)
