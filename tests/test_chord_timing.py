"""Moving a tab's chord changes to where the stems change harmony."""

import numpy as np
import pytest

from stem_remover import chord_timing, server, stem_cache

HOP = 0.046


def _feats(changes, length=30.0):
    """Feature rows where (time, root, quality) chords start at those times; the
    bass plays each root."""
    times = np.arange(0, length, HOP)
    harmony = np.zeros((len(times), 12))
    bass = np.zeros((len(times), 12))
    for k, (start, root, quality) in enumerate(changes):
        stop = changes[k + 1][0] if k + 1 < len(changes) else length
        inside = (times >= start) & (times < stop)
        for i in chord_timing.NOTES[quality]:
            harmony[inside, (root + i) % 12] = 1
        bass[inside, root] = 1
    return times, chord_timing._unit(harmony), chord_timing._unit(bass)


BEATS = np.arange(0, 30, 0.5)  # 120 BPM


def test_a_change_the_band_plays_early_moves_to_where_the_harmony_changes():
    heard = [(0.0, 0, "maj"), (8.25, 7, "maj"), (16.0, 9, "min")]
    tab = [
        (0.0, 0, "maj"),
        (8.5, 7, "maj"),
        (16.0, 9, "min"),
    ]  # the tab puts G a half beat late
    starts = chord_timing.refine(tab, BEATS, _feats(heard))
    assert starts[0] == 0.0
    assert starts[1] == pytest.approx(8.25, abs=0.07)
    assert starts[2] == pytest.approx(16.0, abs=0.07)


def test_changes_the_stems_cant_tell_apart_stay_where_the_tab_put_them():
    silent = (np.arange(0, 30, HOP), np.zeros((653, 12)), np.zeros((653, 12)))
    tab = [(0.0, 0, "maj"), (8.5, 7, "maj"), (16.0, 9, "min")]
    assert chord_timing.refine(tab, BEATS, silent) == [0.0, 8.5, 16.0]


def test_a_moved_change_never_passes_its_neighbours():
    heard = [(0.0, 0, "maj"), (4.0, 7, "maj"), (4.3, 5, "maj")]
    tab = [(0.0, 0, "maj"), (4.5, 7, "maj"), (4.6, 5, "maj")]
    starts = chord_timing.refine(tab, BEATS, _feats(heard, 10.0))
    assert starts[0] < starts[1] < starts[2]


@pytest.fixture
def client():
    server.app.config["TESTING"] = True
    with server.app.test_client() as c:
        yield c


HEADERS = {"X-Stem-Remover": "1"}


def test_the_route_refuses_bad_chords(client):
    key = "f" + "0" * 64
    for body in (
        {"chords": []},
        {"chords": [[0, 12, "maj"]]},
        {"chords": [[0, 0, "aug"]]},
        {"chords": [[5, 0, "maj"], [4, 2, "min"]]},
        {"chords": [[-1, 0, "maj"]]},
    ):
        assert (
            client.post(
                f"/api/library/{key}/chord-times", json=body, headers=HEADERS
            ).status_code
            == 400
        )


def test_the_route_answers_404_for_a_song_not_cached(client):
    key = "f" + "0" * 64
    r = client.post(
        f"/api/library/{key}/chord-times",
        json={"chords": [[0, 0, "maj"]]},
        headers=HEADERS,
    )
    assert r.status_code == 404


def test_the_route_moves_the_changes_of_a_cached_song(client, monkeypatch):
    key = "f" + "1" * 64
    monkeypatch.setattr(
        stem_cache, "lookup", lambda k: {"title": "x"} if k == key else None
    )
    heard = [(0.0, 0, "maj"), (8.25, 7, "maj")]
    monkeypatch.setattr(chord_timing, "features", lambda k: _feats(heard))
    monkeypatch.setattr(
        chord_timing.analysis, "for_song", lambda k: {"beats": list(BEATS)}
    )
    r = client.post(
        f"/api/library/{key}/chord-times",
        json={"chords": [[0, 0, "maj"], [8.5, 7, "maj"]]},
        headers=HEADERS,
    )
    assert r.status_code == 200
    starts = r.get_json()["starts"]
    assert starts[0] == 0 and starts[1] == pytest.approx(8.25, abs=0.07)


def test_harmony_rows_are_kept_with_the_song(tmp_path):
    key = "f" + "2" * 64
    (stem_cache.root() / key).mkdir(parents=True)
    times, harmony, bass = _feats([(0.0, 0, "maj")], 2.0)
    stem_cache.write_harmony(key, times, harmony, bass, 7)
    back = stem_cache.read_harmony(key, 7)
    assert np.allclose(back[0], times) and np.allclose(back[1], harmony, atol=1e-6)
    assert stem_cache.read_harmony("f" + "3" * 64, 7) is None
    # Rows of another analysis version are worked out again, not reused forever.
    assert stem_cache.read_harmony(key, 8) is None
