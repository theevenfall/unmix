"""The legal notice the page asks users to accept says exactly what LEGAL.md says.

LEGAL.md is the notice; i18n.js carries the same text for the page's dialog
(core.js "Legal notice"), section by section in both languages, and core.js the
version a user accepted. A change to one without the other would have users
accept a text that is not the published one.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
LEGAL = (ROOT / "LEGAL.md").read_text(encoding="utf-8")
JS = ROOT / "src" / "stem_remover" / "static" / "js"
CATALOG = (JS / "i18n.js").read_text(encoding="utf-8")
CORE = (JS / "app" / "core.js").read_text(encoding="utf-8")
LANGUAGES = {"es": "Español", "en": "English"}


def _sections(heading):
    """[(title, body)] of LEGAL.md's part under "## <heading>": paragraphs
    joined by a blank line, each paragraph's lines by one space."""
    part = LEGAL.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    found = []
    for chunk in part.split("\n### ")[1:]:
        title, _, body = chunk.partition("\n")
        paragraphs = [" ".join(p.split()) for p in body.strip().split("\n\n")]
        found.append((title.strip(), "\n\n".join(p for p in paragraphs if p)))
    return found


def _catalog(language):
    """{key: text} of the legal.* strings in one language's block."""
    start = CATALOG.index(f"    {language}: {{")
    end = CATALOG.index("\n    },", start)
    pairs = re.findall(
        r"^\s+'(legal\.[a-z_]+)': (\"(?:[^\"\\]|\\.)*\"),$",
        CATALOG[start:end],
        re.MULTILINE,
    )
    return {key: json.loads(text) for key, text in pairs}


def _section_ids():
    listed = re.search(r"const LEGAL_SECTIONS = \[([^\]]*)\]", CORE).group(1)
    return re.findall(r"'([a-z]+)'", listed)


@pytest.mark.parametrize("language", sorted(LANGUAGES))
def test_the_page_shows_legal_md_word_for_word(language):
    sections = _sections(LANGUAGES[language])
    texts = _catalog(language)
    ids = _section_ids()

    assert len(sections) == len(ids) > 0
    for section_id, (title, body) in zip(ids, sections, strict=True):
        assert texts[f"legal.{section_id}_title"] == title
        assert texts[f"legal.{section_id}_body"] == body


def test_the_version_accepted_is_legal_md_s():
    version = re.search(r"const LEGAL_VERSION = '([0-9-]+)';", CORE).group(1)
    assert f"Version {version} · Versión del {version}" in LEGAL


def test_legal_md_is_plain_text_the_page_can_show_as_is():
    """The dialog writes each paragraph with textContent: no Markdown inside."""
    for heading in LANGUAGES.values():
        for title, body in _sections(heading):
            assert not re.search(r"\*\*|__|\[[^\]]+\]\(|`", title + body), title
