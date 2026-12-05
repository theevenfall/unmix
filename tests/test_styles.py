"""The page's look comes from theme variables (styles.css :root and
body[data-app-theme]): a colour written anywhere else would stay the same in
every theme."""

import re
from pathlib import Path

import pytest

STYLES = Path(__file__).parent.parent / "src/stem_remover/static/css/styles.css"
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
DEFINITION = re.compile(r"--[\w-]+:\s*[^;]+;")


@pytest.mark.parametrize("sheet", [STYLES, STYLES.with_name("atril.css")])
def test_colours_live_only_in_theme_variables(sheet):
    stray = []
    for number, line in enumerate(sheet.read_text(encoding="utf-8").splitlines(), 1):
        code = DEFINITION.sub("", line)
        if code.strip().startswith("/*"):
            continue
        if COLOUR.search(code):
            stray.append(f"{number}: {line.strip()}")
    assert not stray, "colours outside theme variables:\n" + "\n".join(stray)


def test_every_theme_sets_what_the_studio_sets():
    """A variable the studio defines in :root and a theme forgets would show
    the studio's value in that theme: each theme block sets all the colour ones."""
    text = STYLES.read_text(encoding="utf-8")
    root = text[text.index(":root {") : text.index("}", text.index(":root {"))]
    colours = {
        name
        for name, value in re.findall(r"(--[\w-]+):\s*([^;]+);", root)
        if COLOUR.search(value)
    }
    themes = re.findall(r'body\[data-app-theme="([a-z]+)"\] \{', text)
    assert len(themes) >= 7, themes
    for theme in dict.fromkeys(themes):
        start = text.index(f'body[data-app-theme="{theme}"] {{')
        block = text[start : text.index("\n}", start)]
        missing = sorted(n for n in colours if f"{n}:" not in block)
        assert not missing, f"{theme} lacks {missing}"


def test_the_page_offers_exactly_the_themes_styles_css_has():
    core = (STYLES.parent.parent / "js/app/core.js").read_text(encoding="utf-8")
    listed = re.search(r"const APP_THEMES = \[([^\]]*)\]", core).group(1)
    offered = re.findall(r"'([a-z]+)'", listed)
    css = re.findall(
        r'body\[data-app-theme="([a-z]+)"\] \{', STYLES.read_text(encoding="utf-8")
    )
    assert offered[0] == "studio" and sorted(offered[1:]) == sorted(set(css))
