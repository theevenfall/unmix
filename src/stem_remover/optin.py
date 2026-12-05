"""What the user turns on only by accepting its own notice in the preferences.

Each is off until the user accepts what it means (LEGAL.md 7 and 9): YouTube,
and the third-party models with terms of their own, whose weights are never
downloaded before it: BS-RoFormer SW (licence unknown), Beat This! (the beats)
and Meta's MMS (word timing, CC BY-NC 4.0). Demucs (MIT) needs none. While
one is off the server refuses what needs it, not only the page's buttons.
Kept in settings.json, so it holds across restarts.
"""

from . import stem_cache

YOUTUBE = "youtube"
ROFORMER = "roformer"
BEAT_MODEL = "beat_model"
LYRICS_WORDS = "lyrics_words"
NAMES = (YOUTUBE, ROFORMER, BEAT_MODEL, LYRICS_WORDS)


def is_on(name):
    """Whether the user accepted `name`'s notice and turned it on."""
    return stem_cache.read_setting(name) is True


def set_on(name, on):
    """Turn `name` on (the page sends this only after its notice is accepted)
    or off; off removes the setting, as if it had never been turned on."""
    stem_cache.save_setting(name, True if on else None)


def every():
    """{name: on} for every switch, as /api/system gives them."""
    return {name: is_on(name) for name in NAMES}
