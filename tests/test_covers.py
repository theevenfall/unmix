"""Covers and artists' pictures (covers.py): only what the user imports, and
nothing ever looked up on the network."""

import io
import os
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from stem_remover import covers, paths, server, stem_cache
from stem_remover.stems import STEMS

KEY = "y" + "a" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 100
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 100


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    return tmp_path


def _song(tmp_path, title="Evenfall - Freak Show (Official Audio)", tags=None):
    folder = tmp_path / "stems_in"
    folder.mkdir(exist_ok=True)
    for stem in STEMS:
        sf.write(
            str(folder / f"{stem}.wav"),
            np.zeros((4410, 2), np.float32),
            44_100,
            subtype="FLOAT",
        )
    stem_cache.store(KEY, "original", folder, title, 0.1, "bs_roformer_sw", tags)


def _app_client():
    client = server.app.test_client()
    client.environ_base["HTTP_X_STEM_REMOVER"] = "1"
    return client


def test_nothing_is_looked_up_on_the_network(work, monkeypatch):
    """No route or library listing reaches the network for a picture, and the
    routes that once searched for them are gone."""

    def refused(*args, **kwargs):
        raise AssertionError("reached the network")

    monkeypatch.setattr(urllib.request, "urlopen", refused)
    _song(work, title="x", tags={"artist": "The Evenfall", "track": "Freak Show"})
    client = _app_client()
    aid = covers.artist_id("Evenfall")

    entry = client.get("/api/library").get_json()["songs"][0]

    assert entry["artist_picture"] is False and stem_cache.cover_path(KEY) is None
    for route in (
        "/api/covers/fetch",
        f"/api/library/{KEY}/cover/choices",
        f"/api/artists/{aid}/choices",
    ):
        assert client.post(route, json={}).status_code in (404, 405), route
    assert client.get("/api/covers").status_code in (404, 405)


def test_the_library_says_which_songs_have_a_cover(work):
    _song(work)
    assert stem_cache.library()[0]["cover"] is False
    stem_cache.write_cover(KEY, JPEG)
    assert stem_cache.library()[0]["cover"] is True


def test_an_imported_cover_replaces_the_one_before(work):
    _song(work)
    client = _app_client()

    for data in (JPEG + b"first", PNG + b"second"):
        response = client.post(
            f"/api/library/{KEY}/cover/upload",
            data={"image": (io.BytesIO(data), "picture")},
        )
        assert response.status_code == 200
        assert stem_cache.cover_path(KEY).read_bytes() == data
    picture = client.get(f"/api/library/{KEY}/cover")
    assert picture.status_code == 200 and picture.data == PNG + b"second"


def test_the_picture_version_changes_when_a_logo_replaces_a_photo(work):
    _song(work)
    aid = covers.artist_id("Evenfall")
    covers.write_artist(aid, "Evenfall", JPEG)
    path = covers.artist_picture_path(aid)
    os.utime(path, (path.stat().st_atime, path.stat().st_mtime - 60))  # older
    before = covers.artist_picture_version(aid)
    covers.write_artist(aid, "Evenfall", PNG, logo=True)
    assert covers.artist_picture_version(aid) != before
    assert covers.artist_picture_path(aid).suffix == ".png"  # one picture each
    assert not (path.parent / f"{aid}.jpg").exists()
    client = server.app.test_client()
    entry = client.get("/api/library").get_json()["songs"][0]
    response = client.get(f"/api/artists/{aid}/picture?v={entry['artist_version']}")
    assert response.status_code == 200 and response.mimetype == "image/png"


@pytest.mark.parametrize(
    ("data", "key"),
    [
        (b"<svg onload=alert(1)>", KEY),  # not a JPEG or PNG
        (None, KEY),  # no file
        (JPEG, "y" + "b" * 64),  # no such song
        (JPEG, "../x"),
    ],
)
def test_an_import_takes_only_an_image_of_a_song(work, data, key):
    _song(work)
    form = {} if data is None else {"image": (io.BytesIO(data), "picture.jpg")}
    response = _app_client().post(f"/api/library/{key}/cover/upload", data=form)
    assert response.status_code in (400, 404)
    assert stem_cache.cover_path(KEY) is None


def test_an_import_over_the_limit_is_refused(work, monkeypatch):
    _song(work)
    monkeypatch.setattr(covers, "UPLOAD_MAX_BYTES", 1000)
    response = _app_client().post(
        f"/api/library/{KEY}/cover/upload",
        data={"image": (io.BytesIO(JPEG + b"x" * 2000), "picture.jpg")},
    )
    assert response.status_code in (400, 413)
    assert stem_cache.cover_path(KEY) is None


def test_an_imported_artist_logo_is_kept_as_a_logo(work):
    _song(work)
    aid = covers.artist_id("Evenfall")
    client = _app_client()

    answer = client.post(
        f"/api/artists/{aid}/upload",
        data={"image": (io.BytesIO(PNG), "picture.png"), "logo": "1"},
    ).get_json()

    assert answer["artist_logo"] is True and isinstance(answer["artist_version"], int)
    assert covers.artist_picture_path(aid).read_bytes() == PNG
    photo = client.post(
        f"/api/artists/{aid}/upload",
        data={"image": (io.BytesIO(JPEG), "picture.jpg")},
    ).get_json()
    assert photo["artist_logo"] is False
    assert covers.artist_picture_path(aid).read_bytes() == JPEG
    unknown = client.post(
        "/api/artists/" + "0" * 24 + "/upload",
        data={"image": (io.BytesIO(JPEG), "picture.jpg")},
    )
    assert unknown.status_code == 400
