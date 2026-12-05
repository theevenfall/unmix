"""Smoke test: the web app imports and serves its main page."""

from stem_remover.server import app


def test_index_page_is_served():
    client = app.test_client()

    response = client.get("/")

    assert response.status_code == 200
    assert b"<html" in response.data.lower()
