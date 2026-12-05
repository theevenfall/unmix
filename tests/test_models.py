"""Which separation models a computer may use (models.available): on macOS
only Demucs, and the server refuses another there, not only the page."""

import io
import json

import pytest

from stem_remover import models, server


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        ("darwin", (models.DEMUCS,)),
        ("win32", (models.DEMUCS, models.ROFORMER)),
        ("linux", (models.DEMUCS, models.ROFORMER)),
    ],
)
def test_a_mac_has_demucs_only(platform, expected):
    assert models.available(platform) == expected
    assert models.available(platform)[0] == models.DEFAULT


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(models, "available", lambda platform=None: (models.DEMUCS,))


def test_the_page_is_told_which_models_there_are(client, mac):
    system = client.get("/api/system").get_json()
    assert system["models"] == [models.DEMUCS]
    assert list(system["model_devices"]) == [models.DEMUCS]


@pytest.mark.parametrize("route", ["/api/separate", "/api/process"])
def test_a_model_the_computer_lacks_is_refused(client, mac, monkeypatch, route):
    def reached(*args, **kwargs):
        raise AssertionError("a job was queued")

    monkeypatch.setattr(server, "_enqueue", reached)
    response = client.post(
        route,
        data={
            "options": json.dumps({"model": models.ROFORMER}),
            "files": (io.BytesIO(b"RIFF" + b"\0" * 100), "song.wav"),
        },
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == "model_unavailable"
