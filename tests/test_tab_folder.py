"""The tab folder: its index, and finding a song's tab in it by name."""

import struct
import subprocess
import sys

import pytest

from stem_remover import gp_tags, paths, tab_folder


def _gp5(title="", artist=""):
    def field(text):
        raw = text.encode("cp1252")
        return struct.pack("<iB", len(raw) + 1, len(raw)) + raw

    version = b"FICHIER GUITAR PRO v5.00"
    head = bytes([len(version)]) + version.ljust(30, b"\0")
    return head + field(title) + field("") + field(artist) + b"\0" * 64


@pytest.fixture
def tabs(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    folder = tmp_path / "Tabs"
    folder.mkdir()
    return folder


def test_words_drop_case_accents_and_youtube_noise():
    assert tab_folder.words("Évenfall - Pré Carnival (Official Video) [HD]") == [
        "evenfall", "pre", "carnival",
    ]  # fmt: skip
    assert tab_folder.words("Rust N' Lanterns - Child O' Rain") == [
        "rust", "n", "lanterns", "child", "o", "rain",
    ]  # fmt: skip
    assert tab_folder.words(None) == []


FREAK_SHOW = {"title": "Evenfall - Freak Show (Official Music Video)"}


@pytest.mark.parametrize(
    ("entry", "rel", "low", "high"),
    [
        ({"title": "Freak Show", "artist": "Evenfall"}, "x.gp5", 0.99, 1.0),
        ({}, "Evenfall - Freak Show (ver 2).gp5", 0.99, 1.0),  # no tags: the name
        (
            {"title": "Freak Show", "artist": "Nightjar"},
            "x.gp5",
            0.55,
            0.7,
        ),  # a cover
        ({"title": "Rain", "artist": "Evenfall"}, "x.gp5", 0.2, 0.3),
        ({}, "Evenfall - Rain.gp5", 0.45, 0.55),
        ({"title": "Fall Of Men", "artist": "Evenfall"}, "x.gp5", 0.2, 0.3),
    ],
)
def test_scores_say_how_surely_a_tab_is_the_song(entry, rel, low, high):
    assert low <= tab_folder.score(FREAK_SHOW, entry, rel) <= high


def test_the_track_youtube_knows_is_the_song_name():
    """A "Topic" upload is titled by the track alone; the artist comes apart."""
    song = {
        "title": "Mind On The Run",
        "artist": "The Evenfall",
        "track": "Mind On The Run",
    }
    right = {"title": "Mind On The Run", "artist": "The Evenfall"}
    other = {"title": "It Must Not Rain", "artist": "The Evenfall"}
    assert tab_folder.score(song, right, "a.gp5") == 1.0
    assert tab_folder.score(song, other, "b.gp5") < 0.3


def test_the_index_reads_each_file_once(tabs, monkeypatch):
    (tabs / "Evenfall").mkdir()
    (tabs / "Evenfall" / "freakshow.gp5").write_bytes(_gp5("Freak Show", "Evenfall"))
    (tabs / "notes.txt").write_text("not a tab")
    (tabs / "one.GP5").write_bytes(_gp5("Rain", "Evenfall"))
    reads = []
    real = gp_tags.read_tags
    monkeypatch.setattr(
        tab_folder, "read_tags", lambda p: reads.append(p.name) or real(p)
    )

    status = tab_folder.set_folder(tabs)
    tab_folder._scanned["at"] = 0.0  # as if RESCAN_SECONDS went by
    (tabs / "new.gp5").write_bytes(_gp5("Waiting Room", "Evenfall"))
    files = tab_folder.entries()

    assert status == {"folder": str(tabs.resolve()), "files": 2, "found": True}
    assert files["Evenfall/freakshow.gp5"]["title"] == "Freak Show"
    assert set(files) == {"Evenfall/freakshow.gp5", "one.GP5", "new.gp5"}
    assert sorted(reads) == ["freakshow.gp5", "new.gp5", "one.GP5"]  # each once


def test_the_index_survives_a_restart(tabs, monkeypatch):
    (tabs / "one.gp5").write_bytes(_gp5("Rain", "Evenfall"))
    tab_folder.set_folder(tabs)
    tab_folder._scanned.update(folder=None, at=0.0)  # a new process
    tab_folder._connection.update(path=None, db=None)
    monkeypatch.setattr(tab_folder, "read_tags", lambda p: pytest.fail("read again"))

    assert tab_folder.entries()["one.gp5"]["artist"] == "Evenfall"


def test_a_sure_match_is_auto_and_others_are_suggestions(tabs):
    (tabs / "freakshow.gp5").write_bytes(_gp5("Freak Show", "Evenfall"))
    (tabs / "one.gp5").write_bytes(_gp5("Rain", "Evenfall"))
    (tabs / "Nightjar - Paper Moon.gp5").write_bytes(_gp5())
    tab_folder.set_folder(tabs)

    sure = tab_folder.match(FREAK_SHOW)
    unsure = tab_folder.match({"title": "Evenfall live in Seattle"})

    assert sure["auto"] and sure["matches"][0]["id"] == "freakshow.gp5"
    assert sure["matches"][0] == {
        "id": "freakshow.gp5",
        "name": "freakshow.gp5",
        "title": "Freak Show",
        "artist": "Evenfall",
        "score": 1.0,
    }
    assert not unsure["auto"]
    assert all(m["id"] != "Nightjar - Paper Moon.gp5" for m in sure["matches"])


def test_two_versions_of_the_same_tab_are_left_to_the_user(tabs):
    (tabs / "Evenfall - Freak Show.gp5").write_bytes(_gp5())
    (tabs / "Evenfall - Freak Show (ver 2).gp5").write_bytes(_gp5())
    tab_folder.set_folder(tabs)

    found = tab_folder.match(FREAK_SHOW)

    assert not found["auto"]
    assert len(found["matches"]) == 2


def test_only_indexed_files_inside_the_folder_are_given(tabs, tmp_path):
    (tabs / "a.gp5").write_bytes(_gp5("A"))
    (tmp_path / "outside.gp5").write_bytes(_gp5("Outside"))
    tab_folder.set_folder(tabs)

    assert tab_folder.file_path("a.gp5") == (tabs / "a.gp5").resolve()
    assert tab_folder.file_path("../outside.gp5") is None
    assert tab_folder.file_path(str(tmp_path / "outside.gp5")) is None
    assert tab_folder.file_path("missing.gp5") is None


def test_a_check_scans_at_once_and_lists_the_drop_folder(tabs):
    tab_folder.set_folder(tabs)
    assert tab_folder.check()["inbox"] is False
    inbox = tabs / tab_folder.INBOX
    inbox.mkdir()
    (inbox / "Ska-P - Intifada (ver 2 by skapador).gp5").write_bytes(_gp5("x"))
    (tabs / "Elsewhere - Song.gp5").write_bytes(_gp5("y"))

    found = tab_folder.check()  # at once: no waiting for RESCAN_SECONDS

    assert found["inbox"] is True and found["files"] == 2
    assert found["inbox_files"] == [{
        "id": f"{tab_folder.INBOX}/Ska-P - Intifada (ver 2 by skapador).gp5",
        "name": "Ska-P - Intifada (ver 2 by skapador).gp5",
        "title": "Intifada", "artist": "Ska-P",
    }]  # fmt: skip


def test_without_a_folder_there_is_nothing(tabs):
    assert tab_folder.status() == {"folder": None, "files": 0, "found": False}
    assert tab_folder.match(FREAK_SHOW) == {"matches": [], "auto": False}
    assert tab_folder.set_folder(None)["folder"] is None


def test_a_folder_that_went_away_is_reported(tabs):
    tab_folder.set_folder(tabs)
    tabs.rmdir()

    assert tab_folder.status() == {
        "folder": str(tabs.resolve()),
        "files": 0,
        "found": False,
    }
    assert tab_folder.match(FREAK_SHOW)["matches"] == []


def test_titles_and_artists_come_from_names_that_say_them(tabs, monkeypatch):
    """Without opening the files: unpacking a .gpx takes 0.2 s."""
    evenfall = tabs / "e" / "evenfall_1102"
    evenfall.mkdir(parents=True)
    (evenfall / "evenfall_freak-show-official-2030075.gpx").write_bytes(b"x")
    lanterns = tabs / "p" / "the_paper_lanterns_504"
    lanterns.mkdir(parents=True)
    (lanterns / "the-paper-lanterns_moth-official-2380803.gpx").write_bytes(b"x")
    (tabs / "4ever - Paper Moon.gpx").write_bytes(b"x")
    (tabs / "untitled.gp5").write_bytes(_gp5("Rain", "Evenfall"))
    read = []
    real = gp_tags.read_tags
    monkeypatch.setattr(
        tab_folder, "read_tags", lambda p: read.append(p.name) or real(p)
    )

    tab_folder.set_folder(tabs)
    files = tab_folder.entries()

    def named(rel):
        return {k: files[rel].get(k) for k in ("title", "artist")}

    assert named("e/evenfall_1102/evenfall_freak-show-official-2030075.gpx") == {
        "title": "freak show",
        "artist": "evenfall",
    }
    assert named(
        "p/the_paper_lanterns_504/the-paper-lanterns_moth-official-2380803.gpx"
    ) == {"title": "moth", "artist": "the paper lanterns"}
    assert named("4ever - Paper Moon.gpx") == {
        "title": "Paper Moon",
        "artist": "4ever",
    }
    assert named("untitled.gp5") == {"title": "Rain", "artist": "Evenfall"}
    assert read == ["untitled.gp5"]  # only the file whose name says nothing
    song = {"title": "Evenfall - Freak Show (Official Video)"}
    assert tab_folder.match(song)["auto"]


def test_a_changed_or_removed_file_is_read_again_or_dropped(tabs, monkeypatch):
    (tabs / "a.gp5").write_bytes(_gp5("First", "Evenfall"))
    (tabs / "b.gp5").write_bytes(_gp5("Second", "Evenfall"))
    tab_folder.set_folder(tabs)
    (tabs / "b.gp5").unlink()
    (tabs / "a.gp5").write_bytes(_gp5("Changed name, longer", "Evenfall"))
    tab_folder._scanned["at"] = 0.0
    reads = []
    real = gp_tags.read_tags
    monkeypatch.setattr(
        tab_folder, "read_tags", lambda p: reads.append(p.name) or real(p)
    )

    files = tab_folder.entries()

    assert set(files) == {"a.gp5"}
    assert files["a.gp5"]["title"] == "Changed name, longer"
    assert reads == ["a.gp5"]


def test_an_index_from_the_old_json_is_kept_and_not_read_again(tabs, monkeypatch):
    (tabs / "one.gp5").write_bytes(_gp5("Rain", "Evenfall"))
    stat = (tabs / "one.gp5").stat()
    old = {
        "folder": str(tabs.resolve()),
        "files": {
            "one.gp5": {
                "title": "Rain",
                "artist": "Evenfall",
                "size": stat.st_size,
                "mtime": stat.st_mtime,
            }
        },
    }
    paths.work_dir().mkdir(parents=True)
    tab_folder._write_settings(old)
    monkeypatch.setattr(tab_folder, "read_tags", lambda p: pytest.fail("read again"))

    assert tab_folder.entries()["one.gp5"]["title"] == "Rain"
    assert "files" not in tab_folder._read_settings()  # now in the database


def test_a_search_scores_only_the_files_sharing_a_word(tabs, monkeypatch):
    names = [
        "Evenfall - Freak Show.gp5",
        "Evenfall - Waiting Room.gp5",
        "Lux - Love.gp5",
        "Nightjar - Moth.gp5",
        "Other - Moth (Live).gp5",
    ]
    for name in names:
        (tabs / name).write_bytes(b"x")
    tab_folder.set_folder(tabs)
    scored = []
    real = tab_folder.score
    monkeypatch.setattr(
        tab_folder, "score", lambda s, e, rel: scored.append(rel) or real(s, e, rel)
    )

    found = tab_folder.match({"title": "Moth", "artist": "Nightjar"})

    assert sorted(scored) == [
        "Nightjar - Moth.gp5",
        "Other - Moth (Live).gp5",
    ]  # not the others
    assert found["matches"][0]["name"] == "Nightjar - Moth.gp5"
    assert found["auto"] is True


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows' own")
def test_a_junction_back_to_the_folder_is_not_walked(tabs):
    # is_dir(follow_symlinks=False) is true for a junction: one pointing at its
    # parent once gave a single file 64 index entries, down to the path limit.
    (tabs / "song.gp5").write_bytes(_gp5("Song", "Band"))
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(tabs / "loop"), str(tabs)],
        capture_output=True,
    )
    if made.returncode != 0:
        pytest.skip("mklink /J is not available here")

    tab_folder.set_folder(tabs)

    assert set(tab_folder.entries()) == {"song.gp5"}
