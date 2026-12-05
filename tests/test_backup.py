"""The server's copies of the page's browser storage, one per session (backup.py)."""

import json

import pytest

from stem_remover import backup, paths


@pytest.fixture
def client(client, tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    return client


def _post(client, items, sid=None, name="Chrome · 28 nov"):
    return client.post("/api/backup", json={"items": items, "id": sid, "name": name})


SETTINGS = {
    "stem_remover.playlists": json.dumps(
        {"v": 1, "lists": [{"name": "a"}, {"name": "b"}]}
    ),
    "stem_remover.session": json.dumps({"songs": [{}, {}, {}]}),
    "stem_remover.strip_inserts_songs": json.dumps({"k1": {}, "k2": {}}),
    "stem-remover-lang": "es",
    "other": "x",
}


def test_a_session_round_trips_with_only_the_pages_keys(client):
    assert client.get("/api/backup").get_json() == {
        "sessions": [],
        "max": backup.MAX_SESSIONS,
    }

    made = _post(client, SETTINGS).get_json()
    listed = client.get("/api/backup").get_json()["sessions"]

    assert listed == [
        {
            "id": made["id"],
            "name": "Chrome · 28 nov",
            "saved": made["saved"],
            "legacy": False,
            "summary": {"lists": 2, "songs": 3, "inserts": 2},
        }
    ]
    kept = client.get(f"/api/backup/{made['id']}").get_json()
    assert "other" not in kept["items"] and kept["items"]["stem-remover-lang"] == "es"


def test_each_browser_writes_only_its_own_session(client):
    """One copy for all once lost a real one to an empty browser in two minutes."""
    mine = _post(client, SETTINGS).get_json()["id"]
    other = _post(client, {"stem-remover-lang": "en"}, name="Edge").get_json()["id"]
    _post(client, {"stem-remover-lang": "en", "stem_remover.capo": "{}"}, other)

    assert (
        client.get(f"/api/backup/{mine}").get_json()["items"]["stem-remover-lang"]
        == "es"
    )
    assert backup._path(
        other, previous=True
    ).exists()  # the copy before stays beside it
    assert len(client.get("/api/backup").get_json()["sessions"]) == 2


def test_sessions_are_renamed_and_deleted(client):
    sid = _post(client, SETTINGS).get_json()["id"]

    renamed = client.post(
        f"/api/backup/{sid}/rename", json={"name": "  Casa \n Chrome "}
    )
    assert renamed.get_json() == {"id": sid, "name": "Casa Chrome"}
    assert client.get("/api/backup").get_json()["sessions"][0]["name"] == "Casa Chrome"

    assert client.post(f"/api/backup/{sid}/delete").get_json() == {"deleted": True}
    assert client.get("/api/backup").get_json()["sessions"] == []
    # Gone: a browser still writing it is told so, and starts no new one by itself.
    gone = _post(client, SETTINGS, sid)
    assert gone.status_code == 404 and gone.get_json()["code"] == "no_backup"
    assert client.post(f"/api/backup/{sid}/delete").status_code == 404


def test_no_more_than_max_sessions(client, monkeypatch):
    monkeypatch.setattr(backup, "MAX_SESSIONS", 2)
    _post(client, SETTINGS)
    _post(client, SETTINGS)

    full = _post(client, SETTINGS)

    assert full.status_code == 409 and full.get_json()["code"] == "backups_full"


def test_the_one_copy_of_before_becomes_a_legacy_session(client, tmp_path):
    folder = tmp_path / "work" / "backup"
    folder.mkdir(parents=True)
    (folder / "settings.json").write_text(
        json.dumps({"saved": 100.0, "items": SETTINGS}), encoding="utf-8"
    )

    listed = client.get("/api/backup").get_json()["sessions"]

    assert [(s["name"], s["legacy"], s["saved"]) for s in listed] == [
        ("Principal", True, 100.0)
    ]
    assert not (folder / "settings.json").exists()
    # The browser that wrote it takes it over: no longer legacy.
    _post(client, SETTINGS, listed[0]["id"])
    assert client.get("/api/backup").get_json()["sessions"][0]["legacy"] is False


@pytest.mark.parametrize(
    "body",
    [{"items": []}, {"items": "x"}, [], {"nothing": 1}, {"items": {}, "id": 7}],
)
def test_what_is_not_the_pages_storage_is_refused(client, body):
    response = client.post("/api/backup", json=body)
    assert response.status_code == 400
    assert response.get_json()["code"] == "bad_storage"


@pytest.mark.parametrize("sid", ["../../settings", "ABCDEF0123456789", "0" * 15])
def test_only_session_ids_reach_a_file(client, sid):
    assert client.get(f"/api/backup/{sid}").status_code == 404
    assert _post(client, SETTINGS, sid).status_code == 404


def test_a_post_without_the_pages_header_is_refused(client):
    client.environ_base.pop("HTTP_X_STEM_REMOVER")
    assert client.post("/api/backup", json={"items": {}}).status_code == 403


def test_an_unreadable_copy_falls_back_to_the_one_before():
    sid, _ = backup.save({"stem_remover.session": "first"}, name="a")
    backup.save({"stem_remover.session": "second"}, sid)
    backup._path(sid).write_text("{half a fi", encoding="utf-8")

    assert backup.load(sid)["items"] == {"stem_remover.session": "first"}


def test_only_the_pages_own_strings_are_kept():
    items = {"stem_remover.ok": "1", "other.site": "x", "stem_remover.n": 3}
    assert backup.clean(items) == {"stem_remover.ok": "1"}


def test_too_much_is_not_the_pages_storage():
    assert backup.clean({"stem_remover.big": "x" * (backup.MAX_BYTES + 1)}) is None
