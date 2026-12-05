"""What needs the user's consent is off until they accept its notice, and off
means the server refuses it, not only that the page hides its buttons
(optin.py; LEGAL.md 7 and 9): YouTube, BS-RoFormer SW, the beat model and
word timing. Demucs and local files need none."""

import io
import json

import pytest

from stem_remover import analysis, models, optin, server, ytdlp_update

LINK = "https://www.youtube.com/watch?v=AAAAAAAAAAA"
KEY = "f" + "0" * 64


@pytest.fixture
def fresh(client):
    """As a fresh install: nothing turned on."""
    for name in optin.NAMES:
        optin.set_on(name, False)
    return client


@pytest.fixture
def never(monkeypatch):
    """Anything that would reach YouTube, queue a job or load a model fails."""

    def reached(*args, **kwargs):
        raise AssertionError("reached what is turned off")

    monkeypatch.setattr(server.yt_dlp, "YoutubeDL", reached)
    monkeypatch.setattr(server.YtDownloader, "probe", reached)
    monkeypatch.setattr(ytdlp_update, "update", reached)
    monkeypatch.setattr(server, "_enqueue", reached)
    monkeypatch.setattr(server.lyrics, "words_for_song", reached)
    monkeypatch.setattr(server.lyrics, "words_for_tab", reached)
    monkeypatch.setattr(server, "_cached_song", reached)


def _refused(response, code):
    return response.status_code == 403 and response.get_json()["code"] == code


def test_everything_starts_off_and_is_switched_from_the_preferences(fresh):
    assert fresh.get("/api/system").get_json()["optin"] == dict.fromkeys(
        optin.NAMES, False
    )
    assert models.DEFAULT == models.DEMUCS

    for name in optin.NAMES:
        on = fresh.post("/api/optin", json={"name": name, "on": True})
        assert on.status_code == 200 and on.get_json()["optin"][name] is True, name
    assert fresh.get("/api/system").get_json()["optin"] == dict.fromkeys(
        optin.NAMES, True
    )  # kept
    assert analysis.beat_model_on()

    off = fresh.post("/api/optin", json={"name": "roformer", "on": False})
    assert off.get_json()["optin"] == {
        **dict.fromkeys(optin.NAMES, True),
        "roformer": False,
    }

    for bad in (
        {"name": "demucs", "on": True},
        {"name": "youtube", "on": "true"},
        {"name": "youtube", "on": 1},
        {"name": "youtube"},
        {"on": True},
        {"name": "youtube", "on": True, "x": 1},
        None,
    ):
        assert fresh.post("/api/optin", json=bad).status_code == 400, bad


@pytest.mark.parametrize(
    ("route", "body", "code"),
    [
        ("/api/search", {"query": "evenfall"}, "youtube_off"),
        ("/api/youtube/info", {"link": LINK}, "youtube_off"),
        ("/api/stems/lookup", {"links": [LINK]}, "youtube_off"),
        ("/api/separate", {"links": [LINK]}, "youtube_off"),
        ("/api/process", {"links": [LINK]}, "youtube_off"),
        ("/api/yt-dlp/update", None, "youtube_off"),
        (f"/api/library/{KEY}/lyrics/words", None, "lyrics_words_off"),
        (
            f"/api/library/{KEY}/tab-words",
            {"lines": [{"text": "rain", "t": 1}]},
            "lyrics_words_off",
        ),
    ],
)
def test_off_every_route_that_needs_it_is_refused_before_anything_runs(
    fresh, never, route, body, code
):
    assert _refused(fresh.post(route, json=body), code)


def _upload(client, options):
    return client.post(
        "/api/separate",
        data={
            "options": json.dumps(options),
            "files": (io.BytesIO(b"RIFF"), "song.wav"),
        },
        content_type="multipart/form-data",
    )


@pytest.mark.parametrize(
    ("options", "code"),
    [
        ({"links": [LINK]}, "youtube_off"),  # a link beside files
        ({"model": models.ROFORMER}, "roformer_off"),
    ],
)
def test_off_a_file_job_that_needs_it_is_refused(fresh, never, options, code):
    assert _refused(_upload(fresh, options), code)


def test_off_local_files_are_separated_with_demucs_as_ever(fresh, monkeypatch):
    queued = []
    monkeypatch.setattr(
        server,
        "_enqueue",
        lambda job_id, info, *rest: queued.append(info) or ("queued", 202),
    )

    response = _upload(fresh, {})

    assert response.status_code == 202
    assert queued[0]["links"] == [] and queued[0]["files"] == ["song"]
    assert queued[0]["model"] == models.DEMUCS


def test_off_the_beat_model_is_never_asked(fresh, monkeypatch):
    monkeypatch.setattr(
        analysis.beat_model, "track", lambda *a: pytest.fail("beat model ran")
    )
    assert analysis.model_beats(KEY) is None
