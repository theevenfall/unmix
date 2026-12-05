"""Title and artist of Guitar Pro files, from files built here byte by byte."""

import io
import struct
import zipfile

import pytest

from stem_remover import limits
from stem_remover.gp_tags import read_tags


def _gp5(title, artist, encoding="cp1252", version=b"FICHIER GUITAR PRO v5.00"):
    def field(text):
        raw = text.encode(encoding)
        return struct.pack("<iB", len(raw) + 1, len(raw)) + raw

    head = bytes([len(version)]) + version.ljust(30, b"\0")
    return (
        head
        + field(title)
        + field("A subtitle")
        + field(artist)
        + field("Album")
        + b"\0" * 64
    )


def _gpif(title, artist):
    return (
        '<?xml version="1.0" encoding="utf-8"?><GPIF><GPVersion>7</GPVersion><Score>'
        f"<Title><![CDATA[{title}]]></Title><SubTitle><![CDATA[]]></SubTitle>"
        f"<Artist><![CDATA[{artist}]]></Artist></Score><Tracks/></GPIF>"
    ).encode()


def _bcfs(files):
    """A BCFS container: sector 0 unused, then per file an entry sector and
    its data sectors."""
    sector = 0x1000
    sectors = [bytes(sector)]
    for name, data in files.items():
        chunks = [data[i : i + sector] for i in range(0, len(data), sector)] or [b""]
        first = len(sectors) + 1
        pointers = b"".join(struct.pack("<i", first + k) for k in range(len(chunks)))
        entry = bytearray(sector)
        entry[0:4] = struct.pack("<i", 2)
        entry[4 : 4 + len(name)] = name.encode()
        entry[0x8C:0x90] = struct.pack("<i", len(data))
        entry[0x94 : 0x94 + len(pointers)] = pointers
        sectors.append(bytes(entry))
        sectors += [c.ljust(sector, b"\0") for c in chunks]
    return b"BCFS" + b"".join(sectors)


class _BitWriter:
    def __init__(self):
        self.bits = []

    def write(self, value, count):  # most significant bit first
        self.bits += [(value >> (count - 1 - i)) & 1 for i in range(count)]

    def write_reversed(self, value, count):
        self.bits += [(value >> i) & 1 for i in range(count)]

    def data(self):
        padded = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(
            int("".join(map(str, padded[i : i + 8])), 2)
            for i in range(0, len(padded), 8)
        )


def _bcfz(data, repeat_tail=0):
    """BCFZ of `data`: literal runs of up to 3 bytes, then (to exercise
    copies) the last `repeat_tail` bytes once more as a back-reference."""
    w = _BitWriter()
    for i in range(0, len(data), 3):
        run = data[i : i + 3]
        w.write(0, 1)
        w.write_reversed(len(run), 2)
        for byte in run:
            w.write(byte, 8)
    if repeat_tail:
        w.write(1, 1)
        w.write(15, 4)
        w.write_reversed(repeat_tail, 15)  # offset back
        w.write_reversed(repeat_tail, 15)  # size
    return b"BCFZ" + struct.pack("<i", len(data) + repeat_tail) + w.data()


def test_gp3_to_gp5_headers(tmp_path):
    for ext, version in [
        ("gp3", b"FICHIER GUITAR PRO v3.00"),
        ("gp5", b"FICHIER GUITAR PRO v5.10"),
    ]:
        path = tmp_path / f"song.{ext}"
        path.write_bytes(_gp5("Canción del Pescador", "Ñandú", version=version))
        assert read_tags(path) == {"title": "Canción del Pescador", "artist": "Ñandú"}


def test_utf8_headers_are_read_as_utf8(tmp_path):
    path = tmp_path / "song.gp4"
    path.write_bytes(_gp5("Señales", "Bandá", encoding="utf-8"))
    assert read_tags(path) == {"title": "Señales", "artist": "Bandá"}


def test_empty_fields_are_left_out(tmp_path):
    path = tmp_path / "song.gp5"
    path.write_bytes(_gp5("  ", "Band"))
    assert read_tags(path) == {"artist": "Band"}


def test_guitar_pro_7_files(tmp_path):
    path = tmp_path / "song.gp"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("VERSION", "7.0")
        z.writestr("Content/score.gpif", _gpif("Rock & Roll", "The <Band>"))
    path.write_bytes(buffer.getvalue())
    assert read_tags(path) == {"title": "Rock & Roll", "artist": "The <Band>"}


@pytest.mark.parametrize("compressed", [False, True])
def test_guitar_pro_6_files(tmp_path, compressed):
    score = _gpif("Song Six", "Band Six") + b" " * 5000  # spans two sectors
    container = _bcfs({"misc.xml": b"<x/>", "score.gpif": score})
    path = tmp_path / "song.gpx"
    path.write_bytes(_bcfz(container) if compressed else container)
    assert read_tags(path) == {"title": "Song Six", "artist": "Band Six"}


def test_bcfz_copies_earlier_output(tmp_path):
    container = _bcfs({"score.gpif": _gpif("Copied", "Band")})
    path = tmp_path / "song.gpx"
    # The copy repeats the container's last 16 bytes (zero padding): the
    # file still reads, its size given by the entry.
    path.write_bytes(_bcfz(container, repeat_tail=16))
    assert read_tags(path) == {"title": "Copied", "artist": "Band"}


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.gp5", b"\x18FICHIER"),
        ("a.gp", b"PK\x03\x04 not a zip"),
        ("a.gpx", b"BCFZ\xff\xff\xff\x7f"),
        ("a.gpx", b"RIFF...."),
        ("a.gp5", b""),
    ],
)
def test_unreadable_files_have_no_tags(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    assert read_tags(path) == {}


def test_a_gpx_over_the_tab_size_cap_is_not_read(tmp_path, monkeypatch):
    path = tmp_path / "big.gpx"
    path.write_bytes(_bcfs({"score.gpif": _gpif("Big", "Band")}))
    monkeypatch.setattr(limits, "MAX_TAB_BYTES", 100)
    assert read_tags(path) == {}


def test_a_missing_file_has_no_tags(tmp_path):
    assert read_tags(tmp_path / "gone.gp5") == {}


def _broken_gp(path, how):
    score = _gpif("Song", "Band")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Content/score.gpif", score * 50)
    data = bytearray(path.read_bytes())
    offset = 30 + len("Content/score.gpif")  # the entry's data, after its local header
    if how == "deflate":  # a damaged download: the directory is fine, the data is not
        data[offset : offset + 40] = b"\xff" * 40
    elif how == "encrypted":  # general-purpose flag bit 0, in both headers
        data[6] |= 1
        central = data.rindex(b"PK\x01\x02")
        data[central + 8] |= 1
    elif how == "method":  # a compression method zipfile doesn't know
        data[8] = 99
        central = data.rindex(b"PK\x01\x02")
        data[central + 10] = 99
    path.write_bytes(bytes(data))


@pytest.mark.parametrize("how", ["deflate", "encrypted", "method"])
def test_a_damaged_gp_has_no_tags(tmp_path, how):
    # zlib.error, RuntimeError and NotImplementedError once escaped read_tags
    # and stopped the whole tab folder's scan on every call.
    path = tmp_path / "bad.gp"
    _broken_gp(path, how)
    assert read_tags(path) == {}
