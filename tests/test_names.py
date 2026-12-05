"""Plain artist and track names (names.py)."""

import pytest

from stem_remover import names


@pytest.mark.parametrize(
    ("given", "plain"),
    [
        ("Freak Show (Remastered 2009)", "Freak Show"),
        ("It Must Not Rain (Remaster)", "It Must Not Rain"),
        ("The Fall Of Men - 2002 Remaster", "The Fall Of Men"),
        ("Mind On The Run - Remastered 2015", "Mind On The Run"),
        ("The Waiting Room (2011 Remastered Version)", "The Waiting Room"),
        ("Evenfall, Part II - Mono Version", "Evenfall, Part II"),
        ("Song (2011 Remaster / Mono)", "Song"),
        ("Song (Remix & Remastered 2010)", "Song"),
        ("Song [Album Version]", "Song"),
        ("Song (Studio Version)", "Song"),
        ("Song (Single Version)", "Song"),
        ("Song (Official Audio) [HD]", "Song"),
        ("Song (Video Oficial)", "Song"),
        ("Song (feat. Someone Else)", "Song"),
        ("Song ft. Someone", "Song"),
        ("01 - Freak Show", "Freak Show"),
        ("3. Freak Show", "Freak Show"),
        # Another recording, or the name itself: kept.
        ("Song (Live)", "Song (Live)"),
        ("Song - Live at Wembley", "Song - Live at Wembley"),
        ("Song (Acoustic Version)", "Song (Acoustic Version)"),
        ("Song (Remix)", "Song (Remix)"),
        ("Song (Radio Edit)", "Song (Radio Edit)"),
        ("1979", "1979"),
        ("Studio", "Studio"),
        ("(Remastered)", "(Remastered)"),
        ("", ""),
    ],
)  # fmt: skip
def test_a_track_loses_its_release_notes(given, plain):
    assert names.clean_track(given) == plain


@pytest.mark.parametrize(
    ("given", "plain"),
    [
        ("The Evenfall", "Evenfall"),
        ("the paper lanterns", "paper lanterns"),
        ("  The   Evenfall ", "Evenfall"),
        ("The Evenfall - Topic", "Evenfall"),
        ("TheEvenfallVEVO", "TheEvenfall"),
        ("Evenfall feat. Mara Quill", "Evenfall"),
        ("The The", "The The"),
        ("Theorem of Lanterns", "Theorem of Lanterns"),
        ("Paper, Ink & Lanterns", "Paper, Ink & Lanterns"),
        ("Los Faroles de Papel", "Los Faroles de Papel"),
        ("50 Lanterns", "50 Lanterns"),
        ("", ""),
    ],
)  # fmt: skip
def test_an_artist_loses_the_and_what_youtube_adds(given, plain):
    assert names.clean_artist(given) == plain
