"""Rules the page and the server both apply must agree.

app.js repeats some of the server's checks so the page can answer at once.
Each shared case lives in one file that both sides are tested against: the
browser harness runs app.js on it, this module runs the server on it.
"""

import json
from pathlib import Path
from typing import get_args

import pytest

from stem_remover import (
    analysis,
    audio,
    chord_timing,
    limits,
    pitch,
    schemas,
    stem_cache,
    stems,
)
from stem_remover.atril import relay
from stem_remover.roformer import SAMPLE_RATE
from stem_remover.schemas import youtube_video_url
from stem_remover.stems import MixPlan

CASES = Path(__file__).parent / "frontend" / "contract_cases.js"


def _cases(name, opening="[", closing="];"):
    """The JSON a window.<name> assignment in contract_cases.js holds."""
    text = CASES.read_text("utf-8")
    start = text.index(f"window.{name} = ") + len(f"window.{name} = ")
    assert text[start] == opening, f"{name} must be valid JSON"
    end = text.index("\n" + closing[0] + closing[1:], start) + 2
    return json.loads(text[start:end])


def _links():
    return _cases("CONTRACT_LINKS")


@pytest.mark.parametrize(("pasted", "canonical"), _links())
def test_the_server_judges_links_like_the_page(pasted, canonical):
    if canonical is None:
        with pytest.raises(ValueError, match="YouTube"):
            youtube_video_url(pasted)
    else:
        assert youtube_video_url(pasted) == canonical


# app.js's name -> the server's value.
SERVER_CONSTANTS = {
    "MAX_SONGS": limits.MAX_SONGS,
    "SEMITONES_MIN": pitch.MIN_SEMITONES,
    "SEMITONES_MAX": pitch.MAX_SEMITONES,
    "TEMPO_MIN": pitch.TEMPO_MIN,
    "TEMPO_MAX": pitch.TEMPO_MAX,
    "TEMPO_STEP": pitch.TEMPO_STEP,
    "GAIN_MIN_DB": stems.MIN_GAIN_DB,
    "GAIN_MAX_DB": stems.MAX_GAIN_DB,
    "STEM_RATE": SAMPLE_RATE,
    "MIN_SECTION_SECONDS": schemas.MIN_SECTION_SECONDS,
    "SERVER_STEM_ORDER": list(stems.STEMS),
    "FORMATS": list(audio.OUTPUT_FORMATS),
    "CHORD_QUALITIES": list(analysis.QUALITIES),
    "CACHE_GB_MIN": stem_cache.LIMIT_GB_MIN,
    "CACHE_GB_MAX": stem_cache.LIMIT_GB_MAX,
    "SONG_NAME_MAX": stem_cache.NAME_MAX,
    "TAB_CHORD_INTERVALS": {q: list(i) for q, i in analysis.QUALITIES.items()},
    "EXPORT_MAX_CLICKS": schemas.MAX_BEATS,
    # The key change leaves these alone, in the preview as in an export.
    "UNPITCHED": sorted(pitch.UNPITCHED),
    # A tab's chord track qualities: tabs.js draws them, chord_timing times them.
    "TAB_CHORD_NOTES": {q: list(i) for q, i in chord_timing.NOTES.items()},
    # What a tablet may ask the computer's page to do (atril/relay.py, app/atril.js).
    "ATRIL_COMMANDS": sorted(relay.COMMANDS),
    "PRACTICE_STEMS": list(relay.PRACTICE_STEMS),
    "PLAYLIST_MAX": relay.PLAYLIST_MAX,
    "LIST_NAME_MAX": relay.LIST_NAME_MAX,
    "CLICK_NOTES": list(relay.CLICK_NOTES),
    "CLICK_MODS": list(relay.CLICK_MODS),
}


def test_every_chord_quality_the_api_takes_can_be_timed():
    """/chord-times validates qualities against schemas.ChordQuality, then
    chord_timing looks them up in NOTES: one missing there was a 500."""
    assert set(get_args(schemas.ChordQuality)) == set(chord_timing.NOTES)


def test_the_page_uses_the_server_s_limits_and_ranges():
    assert _cases("CONTRACT_CONSTANTS", "{", "};") == SERVER_CONSTANTS


def _server_name(settings, mode):
    """The part of a result's name after the title, as process_job builds it."""
    tag = pitch.label(settings["semitones"], settings["tempo"])
    if settings["section"]:
        tag = " ".join(p for p in (tag, audio.section_label(*settings["section"])) if p)
    if mode == "stems":
        suffix = "STEMS"
    else:
        plan = MixPlan.build(settings["exclude"], settings["gains"])
        suffix = plan.suffix()
    return " ".join(p for p in (suffix, tag) if p)


@pytest.mark.parametrize(("settings", "mode", "name"), _cases("CONTRACT_NAMES"))
def test_the_server_names_results_like_the_page(settings, mode, name):
    assert _server_name(settings, mode) == name
