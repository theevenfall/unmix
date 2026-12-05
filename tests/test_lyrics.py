"""Lyrics (lyrics.py): LRC read into lines, LRCLIB asked once per song, lines
lined up with the vocals stem; never the network in tests (urlopen faked)."""

import io
import json
import urllib.parse

import numpy as np
import pytest
import soundfile as sf

from stem_remover import lyrics, paths, stem_cache
from stem_remover.stems import STEMS

KEY = "y" + "a" * 64
SR = 44_100
# Where the fake singer sings: (start, length) in seconds.
PHRASES = [(2.0, 2.5), (5.5, 2.0), (8.5, 3.0), (12.6, 2.2), (15.8, 2.6)]
LRC = "\n".join(
    f"[00:{start - 1.5:05.2f}]line {i}" for i, (start, _) in enumerate(PHRASES)
)  # every line 1.5 s early, as from another edit


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    return tmp_path


def _singing(seconds=20.0, sr=SR):
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.002, int(seconds * sr))
    for start, length in PHRASES:
        a, b = int(start * sr), int((start + length) * sr)
        x[a:b] += 0.3 * np.sin(np.arange(b - a) * 2 * np.pi * 220 / sr)
    return x.astype(np.float32)


def _song(tmp_path, title="The Evenfall - Freak Show", duration=20.0):
    folder = tmp_path / "stems_in"
    folder.mkdir(exist_ok=True)
    quiet = np.zeros((int(duration * SR), 2), np.float32)
    for stem in STEMS:
        data = (
            np.repeat(_singing(duration)[:, None], 2, 1) if stem == "vocals" else quiet
        )
        sf.write(str(folder / f"{stem}.wav"), data, SR, subtype="FLOAT")
    stem_cache.store(KEY, "original", folder, title, duration, "bs_roformer_sw")


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_lrclib(monkeypatch, entries):
    asked = []

    def urlopen(request, timeout):
        url = request.full_url
        asked.append(url)
        if url.startswith(lyrics.LRCLIB_SEARCH) and not isinstance(entries, Exception):
            return _Answer(json.dumps(entries).encode())
        raise OSError(f"unexpected {url}")

    monkeypatch.setattr(lyrics.urllib.request, "urlopen", urlopen)
    return asked


def _upload(client, name, text):
    data = text.encode("utf-8") if isinstance(text, str) else text
    return client.post(
        f"/api/library/{KEY}/lyrics",
        data={"file": (io.BytesIO(data), name)},
        content_type="multipart/form-data",
    )


# --- Reading LRC ---------------------------------------------------------------------


def test_lrc_lines_come_sorted_with_repeats_word_times_and_the_offset_tag():
    text = (
        "﻿[ar:Someone]\n[ti:Song]\n[offset:+500]\n"
        "[00:20.00][01:00.00]Chorus <00:20.80>goes <00:21.30>here\n"
        "[00:12.5]First line\n[00:30.00]\n\n"
    )
    lines, synced = lyrics.parse(text)
    assert synced
    assert [(line["t"], line["text"]) for line in lines] == [
        (12.0, "First line"),
        (19.5, "Chorus goes here"),
        (29.5, ""),  # the singing stops
        (59.5, "Chorus goes here"),
    ]
    assert lines[1]["words"] == [[19.5, "Chorus"], [20.3, "goes"], [20.8, "here"]]
    assert lines[3]["words"] == [[59.5, "Chorus"], [60.3, "goes"], [60.8, "here"]]
    assert lines[0]["words"] is None


def test_plain_text_keeps_its_order_and_drops_empty_lines():
    lines, synced = lyrics.parse("Uno\r\n\r\n  Dos   y  tres \nCuatro")
    assert not synced
    assert [line["text"] for line in lines] == ["Uno", "Dos y tres", "Cuatro"]
    assert all(line["t"] is None for line in lines)


def test_imported_files_read_as_utf8_or_windows_latin1():
    assert lyrics.decode_text("﻿canción".encode()) == "canción"
    assert lyrics.decode_text("canción".encode("cp1252")) == "canción"


# --- Lining up -----------------------------------------------------------------------


@pytest.mark.parametrize("late", [0.0, 1.5, -3.2, -6.0])
def test_lines_are_shifted_onto_where_the_voice_starts(late):
    vocals = _singing(sr=8000)
    lines = [
        {"t": max(0.0, start - late), "text": "la la", "words": None}
        for start, _ in PHRASES
    ]
    result = lyrics.align(lines, True, vocals)
    starts = np.array([start for start, _ in PHRASES])
    assert abs(result["offset"] - late) < 0.15
    assert np.abs(np.array(result["times"]) - starts).max() < 0.15
    assert not result["estimated"]


def test_lines_without_times_are_spread_over_the_singing():
    lines = [{"t": None, "text": "la la la", "words": None}] * len(PHRASES)
    result = lyrics.align(lines, False, _singing(sr=8000))
    assert result["estimated"]
    assert result["times"][0] == pytest.approx(PHRASES[0][0], abs=0.1)
    assert result["times"] == sorted(result["times"])


def test_silence_leaves_the_lines_where_the_file_put_them():
    lines = [
        {"t": 3.0, "text": "a", "words": None},
        {"t": 6.0, "text": "b", "words": None},
    ]
    result = lyrics.align(lines, True, np.zeros(8000 * 10, np.float32))
    assert result["offset"] == 0.0
    assert result["times"] == [3.0, 6.0]


# --- LRCLIB --------------------------------------------------------------------------


def _entry(**fields):
    return {
        "trackName": "Freak Show",
        "artistName": "The Evenfall",
        "duration": 20,
        "instrumental": False,
        "plainLyrics": "line 0",
        "syncedLyrics": LRC,
        **fields,
    }


def test_lrclib_is_asked_by_artist_and_track_and_its_best_entry_kept(
    work, monkeypatch, client
):
    _song(work)
    asked = _fake_lrclib(monkeypatch, [
        _entry(artistName="Someone Else", syncedLyrics="[00:01.00]wrong artist"),
        _entry(duration=95, syncedLyrics="[00:01.00]another edit"),
        _entry(syncedLyrics=None, plainLyrics="plain only"),
        _entry(),
    ])  # fmt: skip

    got = client.post(f"/api/library/{KEY}/lyrics/fetch", json={}).get_json()["lyrics"]

    query = urllib.parse.parse_qs(urllib.parse.urlsplit(asked[0]).query)
    assert query == {"track_name": ["Freak Show"], "artist_name": ["Evenfall"]}
    assert got["source"] == "lrclib" and got["synced"]
    assert [line["text"] for line in got["lines"]] == [f"line {i}" for i in range(5)]
    assert got["align"]["offset"] == pytest.approx(1.5, abs=0.15)
    assert len(asked) == 1
    # Asked once: neither a GET nor another fetch goes to the network again.
    client.post(f"/api/library/{KEY}/lyrics/fetch", json={})
    assert client.get(f"/api/library/{KEY}/lyrics").get_json()["lyrics"] == got
    assert len(asked) == 1


@pytest.mark.parametrize(
    "answer", [[], OSError("offline"), [_entry(trackName="Other")]]
)
def test_a_miss_is_remembered_until_asked_again(work, monkeypatch, client, answer):
    _song(work)
    asked = _fake_lrclib(monkeypatch, answer)

    got = client.post(f"/api/library/{KEY}/lyrics/fetch", json={}).get_json()["lyrics"]
    assert got["source"] is None
    client.post(f"/api/library/{KEY}/lyrics/fetch", json={})
    assert len(asked) == 1

    _fake_lrclib(monkeypatch, [_entry()])
    got = client.post(f"/api/library/{KEY}/lyrics/fetch", json={"retry": True})
    assert got.get_json()["lyrics"]["source"] == "lrclib"


def test_renaming_a_song_lets_missed_lyrics_be_looked_for_again(work, monkeypatch):
    _song(work)
    _fake_lrclib(monkeypatch, [])
    lyrics.fetch(KEY)
    assert stem_cache.read_lyrics(KEY)["source"] is None
    stem_cache.rename(KEY, "The Evenfall", "Freak Show (acoustic)")
    assert stem_cache.read_lyrics(KEY) is None


def test_an_instrumental_entry_is_kept_as_such(work, monkeypatch):
    _song(work)
    _fake_lrclib(
        monkeypatch, [_entry(instrumental=True, plainLyrics=None, syncedLyrics=None)]
    )
    record = lyrics.fetch(KEY)
    assert (
        record["source"] == "lrclib"
        and record["instrumental"]
        and record["lines"] == []
    )


# --- Importing and settings ------------------------------------------------------------


def test_an_imported_lrc_is_lined_up_and_never_replaced_by_a_fetch(
    work, monkeypatch, client
):
    _song(work)
    asked = _fake_lrclib(monkeypatch, [_entry(syncedLyrics="[00:01.00]from lrclib")])

    response = _upload(client, "Freak Show.LRC", LRC)

    assert response.status_code == 200
    got = response.get_json()["lyrics"]
    assert got["source"] == "import" and len(got["lines"]) == 5
    assert got["align"]["offset"] == pytest.approx(1.5, abs=0.15)
    retried = client.post(f"/api/library/{KEY}/lyrics/fetch", json={"retry": True})
    assert retried.get_json()["lyrics"]["source"] == "import"
    assert asked == []


def test_a_plain_text_import_is_spread_over_the_singing(work, client):
    _song(work)
    got = _upload(client, "freak show.txt", "uno\ndos\ntres").get_json()["lyrics"]
    assert not got["synced"] and got["align"]["estimated"]
    assert all(t is not None for t in got["align"]["times"])


@pytest.mark.parametrize(
    ("name", "data", "status", "code"),
    [
        ("freak show.gp5", "[00:01.00]x", 400, "lyrics_bad_extension"),
        ("freak show.lrc", "[ar:Nobody]\n\n", 400, "lyrics_empty"),
        ("freak show.lrc", "x" * (lyrics.MAX_BYTES + 1), 413, "lyrics_too_large"),
    ],
    ids=["extension", "empty", "too_large"],
)
def test_files_that_are_not_lyrics_are_refused(work, client, name, data, status, code):
    _song(work)
    response = _upload(client, name, data)
    assert response.status_code == status
    assert response.get_json()["code"] == code
    assert stem_cache.read_lyrics(KEY) is None


def test_anchors_are_kept_and_checked(work, client):
    _song(work)
    _upload(client, "freak show.lrc", LRC)
    url = f"/api/library/{KEY}/lyrics/settings"

    got = client.post(url, json={"anchors": [[2, 8.4]]}).get_json()["lyrics"]
    assert got["anchors"] == [[2, 8.4]]
    assert client.post(url, json={"anchors": [[-1, 3]]}).status_code == 400
    assert client.post(url, json={"anchors": [["2", 3]]}).status_code == 400
    assert client.post(url, json={"anchors": [[0, 1]] * 33}).status_code == 400


def test_deleted_lyrics_are_not_looked_for_again_on_their_own(
    work, monkeypatch, client
):
    _song(work)
    _upload(client, "freak show.lrc", LRC)
    asked = _fake_lrclib(monkeypatch, [_entry()])

    deleted = client.post(f"/api/library/{KEY}/lyrics/delete").get_json()["lyrics"]
    assert deleted["source"] is None
    client.post(f"/api/library/{KEY}/lyrics/fetch", json={})
    assert asked == []
    settings = client.post(f"/api/library/{KEY}/lyrics/settings", json={"anchors": []})
    assert settings.status_code == 404
    assert settings.get_json()["code"] == "lyrics_not_found"


def test_a_song_never_looked_up_has_no_lyrics(work, client):
    _song(work)
    assert client.get(f"/api/library/{KEY}/lyrics").get_json() == {"lyrics": None}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", ""),
        ("post", "/fetch"),
        ("post", "/delete"),
        ("post", "/settings"),
        ("post", "/words"),
    ],
)
def test_lyrics_of_unknown_songs_are_a_404(client, method, path):
    response = getattr(client, method)(f"/api/library/{KEY}/lyrics{path}", json={})
    assert response.status_code == 404
    assert response.get_json()["code"] == "not_cached"


# --- Words timed by the speech aligner -------------------------------------------


class _Ran:
    def __init__(self, returncode, stdout=b"", stderr=b""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _fake_aligner(monkeypatch, answer):
    """Replace the aligner's process: `answer(request)` gives a _Ran."""
    from stem_remover import devices

    requests = []

    def run(cmd, input, **kwargs):
        assert cmd[-2:] == ["-m", "stem_remover.wordsync"]
        requests.append(json.loads(input))
        return answer(requests[-1])

    monkeypatch.setattr(lyrics.subprocess, "run", run)
    monkeypatch.setattr(devices, "current", lambda: type("D", (), {"type": "cpu"})())
    return requests


def _timed(request):
    n = len(request["lines"])
    result = {
        "version": lyrics.wordsync.VERSION,
        "times": [float(i) for i in range(n)],
        "words": [[[float(i), "line"], [i + 0.5, str(i)]] for i in range(n)],
        "scores": [-0.5] * n,
    }
    return _Ran(0, json.dumps(result).encode())


def test_words_are_timed_once_and_kept_with_the_lyrics(work, monkeypatch, client):
    _song(work)
    _upload(client, "freak show.lrc", LRC)
    requests = _fake_aligner(monkeypatch, _timed)
    url = f"/api/library/{KEY}/lyrics/words"

    got = client.post(url).get_json()["lyrics"]
    again = client.post(url).get_json()["lyrics"]

    assert got["wordsync"]["words"][2] == [[2.0, "line"], [2.5, "2"]]
    assert again["wordsync"] == got["wordsync"] and len(requests) == 1
    assert requests[0]["banded"] is True and requests[0]["device"] == "cpu"
    assert requests[0]["times"] == got["align"]["times"]
    assert [line["text"] for line in requests[0]["lines"]][:2] == ["line 0", "line 1"]
    assert client.get(f"/api/library/{KEY}/lyrics").get_json()["lyrics"]["wordsync"]
    # A new import is timed anew.
    _upload(client, "freak show.lrc", LRC)
    assert (
        "wordsync" not in client.get(f"/api/library/{KEY}/lyrics").get_json()["lyrics"]
    )


def test_a_failed_timing_is_remembered_and_not_retried(work, monkeypatch, client):
    _song(work)
    _upload(client, "freak show.lrc", LRC)
    requests = _fake_aligner(monkeypatch, lambda r: _Ran(1, b"", b"Traceback..."))
    url = f"/api/library/{KEY}/lyrics/words"

    got = client.post(url).get_json()["lyrics"]
    client.post(url)

    assert got["wordsync"] == {"version": lyrics.wordsync.VERSION, "failed": True}
    assert len(requests) == 1


def test_without_the_model_nothing_is_kept_and_it_is_tried_again(
    work, monkeypatch, client
):
    _song(work)
    _upload(client, "freak show.lrc", LRC)
    requests = _fake_aligner(
        monkeypatch, lambda r: _Ran(lyrics.wordsync.EXIT_NO_WEIGHTS, b"", b"offline")
    )
    url = f"/api/library/{KEY}/lyrics/words"

    response = client.post(url)
    client.post(url)

    assert response.status_code == 503
    assert response.get_json()["code"] == "words_unavailable"
    assert "wordsync" not in stem_cache.read_lyrics(KEY)
    assert len(requests) == 2


def test_songs_without_lyrics_are_not_timed(work, monkeypatch, client):
    _song(work)
    requests = _fake_aligner(monkeypatch, _timed)
    got = client.post(f"/api/library/{KEY}/lyrics/words")
    assert got.status_code == 200 and got.get_json() == {"lyrics": None}
    assert requests == []


def test_a_tabs_words_are_timed_once_per_request(work, monkeypatch, client):
    _song(work)
    requests = _fake_aligner(monkeypatch, _timed)
    url = f"/api/library/{KEY}/tab-words"
    body = {"lines": [{"text": "Eve-ry thing", "t": 2.0}, {"text": "has", "t": None}]}

    first = client.post(url, json=body).get_json()["words"]
    again = client.post(url, json=body).get_json()["words"]
    moved = client.post(url, json={"lines": [{"text": "Eve-ry thing", "t": 3.0}]})

    assert first == again and first["words"][1] == [[1.0, "line"], [1.5, "1"]]
    assert requests[0]["times"] == [2.0, None] and requests[0]["banded"] is True
    assert [line["text"] for line in requests[0]["lines"]] == ["Eve-ry thing", "has"]
    assert moved.status_code == 200 and len(requests) == 2
    assert stem_cache.read_lyrics(KEY) is None  # the song's own lyrics are left alone


@pytest.mark.parametrize(
    "body",
    [
        {"lines": []},
        {"lines": [{"text": "x" * 501}]},
        {"lines": [{"text": "a", "t": -1}]},
        {"lines": [{"text": "a", "t": "2"}]},
        {"lines": [{"text": "a"}] * 2001},
    ],
    ids=["empty", "long_line", "negative", "string_time", "too_many"],
)
def test_tab_words_requests_are_checked(work, monkeypatch, client, body):
    _song(work)
    requests = _fake_aligner(monkeypatch, _timed)
    response = client.post(f"/api/library/{KEY}/tab-words", json=body)
    assert response.status_code == 400 and requests == []


def test_tab_words_of_an_unknown_song_are_a_404(client):
    response = client.post(
        f"/api/library/{KEY}/tab-words", json={"lines": [{"text": "a"}]}
    )
    assert response.status_code == 404


def test_a_tabs_lyrics_fill_in_where_lrclib_found_none(work, monkeypatch, client):
    _song(work)
    _fake_lrclib(monkeypatch, [])
    client.post(f"/api/library/{KEY}/lyrics/fetch", json={})  # a miss
    url = f"/api/library/{KEY}/lyrics/from-tab"

    got = client.post(url, json={"lines": ["Every thing  has", "", "fallen"]})

    lyrics_now = got.get_json()["lyrics"]
    assert got.status_code == 200 and lyrics_now["source"] == "tab"
    assert [line["text"] for line in lyrics_now["lines"]] == [
        "Every thing has",
        "fallen",
    ]
    assert not lyrics_now["synced"] and lyrics_now["align"]["estimated"]
    # Never over lyrics the song has; a new lookup may replace the tab's.
    again = client.post(url, json={"lines": ["other", "words"]})
    assert again.status_code == 409 and again.get_json()["code"] == "lyrics_exist"
    _fake_lrclib(monkeypatch, [_entry(syncedLyrics="[00:01.00]from lrclib")])
    found = client.post(f"/api/library/{KEY}/lyrics/fetch", json={"retry": True})
    assert found.get_json()["lyrics"]["source"] == "lrclib"


def test_a_tabs_lyrics_must_hold_words(work, client):
    _song(work)
    url = f"/api/library/{KEY}/lyrics/from-tab"
    assert client.post(url, json={"lines": ["  ", ""]}).status_code == 400
    assert client.post(url, json={"lines": []}).status_code == 400
    assert client.post(url, json={"lines": ["x" * 501]}).status_code == 400


def test_no_line_is_timed_before_the_song():
    # Lines at 0, 0.5 and 3 s shifted by -2 s once gave [-2, 0, 1]: the page
    # takes a negative time for none and the first line lost its time.
    lines = [{"t": 0.0, "text": "a"}, {"t": 0.5, "text": "b"}, {"t": 3.0, "text": "c"}]
    contrast = np.zeros(1000)

    times = lyrics._nudge_lines(lines, -2.0, contrast)

    assert min(times) >= 0 and times == sorted(times)
