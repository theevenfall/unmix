"""The demo song (demo.py): offered, never fetched unasked, and taken only as
the pinned pack holding exactly what a pack holds."""

import hashlib
import io
import json
import time
import urllib.request
import zipfile

import pytest

from stem_remover import demo, downloads, server, stem_cache
from stem_remover.stems import STEMS

MP3 = b"ID3\x04\x00" + b"\0" * 200
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 100
MANIFEST = {
    "format": demo.FORMAT,
    "title": "Mind on The Run",
    "artist": "The Evenfall",
    "track": "Mind on The Run",
    "duration": 338.0,
    "model": "htdemucs_6s",
    "stems": {"scale": 1.25, "frames": 14907278, "samplerate": 44100},
    "tab": {"ext": "gp5", "second_track": 2},
}


def _pack(manifest=MANIFEST, extra=None, drop=None, stem=MP3):
    files = {
        demo.MANIFEST: json.dumps(manifest).encode(),
        demo.LICENSE: b"All rights reserved.",
        demo.COVER: JPEG,
        "tab.gp5": b"FICHIER GUITAR PRO v5.00",
        **{f"stems/{s}.mp3": stem for s in STEMS},
        **(extra or {}),
    }
    files.pop(drop, None)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    monkeypatch.setattr(demo, "_state", {"busy": False, "pct": 0, "error": None})


@pytest.fixture
def client():
    client = server.app.test_client()
    client.environ_base["HTTP_X_STEM_REMOVER"] = "1"
    return client


@pytest.fixture
def no_network(monkeypatch):
    def refused(*args, **kwargs):
        raise AssertionError("reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", refused)
    monkeypatch.setattr(downloads.urllib.request, "urlopen", refused)


def _publish(monkeypatch, served, pinned=None):
    """Pin `pinned` (default: `served`) as the pack and make the download
    return `served`."""
    pinned = served if pinned is None else pinned
    monkeypatch.setattr(demo, "SHA256", hashlib.sha256(pinned).hexdigest())
    monkeypatch.setattr(demo, "SIZE", len(pinned))
    fetched = []

    def urlopen(request, timeout):
        fetched.append(request.full_url)
        return io.BytesIO(served)

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    return fetched


def _wait(client):
    for _ in range(200):
        state = client.get("/api/demo").get_json()
        if not state["busy"]:
            return state
        time.sleep(0.05)
    raise AssertionError("the demo never finished")


def test_installed_it_is_a_song_of_the_library(tmp_path):
    pack = tmp_path / "demo.zip"
    pack.write_bytes(_pack())

    demo.install(pack)

    assert stem_cache.lookup(demo.KEY)["title"] == "Mind on The Run"
    [song] = stem_cache.library()
    assert (song["artist"], song["cover"], song["model"]) == (
        "Evenfall",  # as names.py names it
        True,
        "htdemucs_6s",
    )
    assert stem_cache.read_tab(demo.KEY)["second_track"] == 2
    assert stem_cache.variant_info(demo.KEY, "original")["scale"] == 1.25
    assert (stem_cache.root() / demo.KEY / demo.LICENSE).is_file()


@pytest.mark.parametrize(
    "pack",
    [
        _pack(extra={"../evil.txt": b"x"}),
        _pack(extra={"stems/extra.mp3": MP3}),
        _pack(drop=demo.COVER),
        _pack(drop="stems/vocals.mp3"),
        _pack(stem=b"<script>alert(1)</script>"),
        _pack(manifest={**MANIFEST, "format": 2}),
        _pack(manifest={**MANIFEST, "model": "other"}),
        _pack(manifest={**MANIFEST, "title": ""}),
        _pack(manifest={**MANIFEST, "duration": True}),
        _pack(manifest={**MANIFEST, "stems": {**MANIFEST["stems"], "scale": 0.5}}),
        _pack(manifest={**MANIFEST, "tab": {"ext": "exe", "second_track": None}}),
        b"not a zip",
    ],
)
def test_a_pack_that_is_not_one_leaves_nothing(tmp_path, pack):
    path = tmp_path / "demo.zip"
    path.write_bytes(pack)

    with pytest.raises(demo.BadPack):
        demo.install(path)

    assert stem_cache.library() == []
    assert not any((stem_cache.root() / stem_cache.TMP).iterdir())


def test_nothing_is_offered_nor_fetched_until_a_pack_is_pinned(
    client, no_network, monkeypatch
):
    monkeypatch.setattr(demo, "SHA256", None)
    state = client.get("/api/demo").get_json()
    assert state["available"] is False and state["asked"] is False

    state = client.post("/api/demo", json={"action": "install"}).get_json()

    assert state["busy"] is False and state["installed"] is False


def test_taking_it_downloads_the_pinned_pack(client, monkeypatch):
    fetched = _publish(monkeypatch, _pack())
    offered = client.get("/api/demo").get_json()
    assert offered["available"] is True and offered["size"] == demo.SIZE
    assert fetched == []  # asking what there is never downloads

    client.post("/api/demo", json={"action": "install"})
    state = _wait(client)

    assert fetched == [demo.URL]
    assert state["installed"] is True and state["asked"] is True
    assert state["error"] is None and state["pct"] == 100
    entry = client.get("/api/library").get_json()["songs"][0]
    assert entry["key"] == demo.KEY
    again = client.post("/api/demo", json={"action": "install"}).get_json()
    assert again["busy"] is False and fetched == [demo.URL]  # installed: not again


def test_another_file_than_the_pinned_one_is_discarded(client, monkeypatch):
    _publish(monkeypatch, _pack(extra={"more.txt": b"x"}), pinned=_pack())

    client.post("/api/demo", json={"action": "install"})
    state = _wait(client)

    assert state["error"] == "demo_mismatch" and state["installed"] is False
    assert state["asked"] is False  # the page may offer it again
    assert stem_cache.library() == []


def test_declined_it_is_not_offered_again(client, no_network):
    assert client.post("/api/demo", json={"action": "decline"}).status_code == 200
    assert client.get("/api/demo").get_json()["asked"] is True


@pytest.mark.parametrize(
    "body", [{}, {"action": "delete"}, {"action": "install", "url": "x"}, []]
)
def test_a_request_that_is_not_one_is_refused(client, no_network, body):
    assert client.post("/api/demo", json=body).status_code == 400
