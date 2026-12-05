"""docs/API.md is written from the code: it must match what it would say now."""

import importlib.util
from pathlib import Path

# scripts/ isn't on pytest's path: load the generator from its file.
_spec = importlib.util.spec_from_file_location(
    "gen_api_docs", Path(__file__).parents[1] / "scripts" / "gen_api_docs.py"
)
gen_api_docs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen_api_docs)


def test_the_api_reference_is_up_to_date():
    written = gen_api_docs.DOCS.read_text(encoding="utf-8")

    assert written == gen_api_docs.render(), (
        "docs/API.md is out of date: run uv run python -m scripts.gen_api_docs"
    )


def test_every_route_and_body_field_is_documented():
    text = gen_api_docs.render()

    for path in ("/api/separate", "/api/export", "/api/preview", "/api/jobs/{job_id}"):
        assert f"`{path}`" in text
    assert "| `section` |" in text and '`"flac"`' in text
