import pytest

from stem_remover.errors import InvalidInstrumentError, InvalidMixError
from stem_remover.stems import STEMS, MixPlan, normalize_stem


@pytest.mark.parametrize("stem", STEMS)
def test_canonical_names_pass_through(stem):
    assert normalize_stem(stem) == stem


@pytest.mark.parametrize(
    ("alias", "stem"),
    [
        ("guitarra", "guitar"),
        ("Batería", "drums"),
        (" voz ", "vocals"),
        ("BAJO", "bass"),
    ],
)
def test_aliases_are_case_and_space_insensitive(alias, stem):
    assert normalize_stem(alias) == stem


@pytest.mark.parametrize("name", ["kazoo", "", None])
def test_unknown_names_raise(name):
    with pytest.raises(InvalidInstrumentError):
        normalize_stem(name)


@pytest.mark.parametrize(
    ("exclude", "gains", "suffix"),
    [
        (["guitar"], None, "NO GUITAR"),
        (["guitarra", "BAJO"], None, "NO BASS+GUITAR"),  # in stem order, aliases ok
        ([s for s in STEMS if s != "vocals"], None, "SOLO VOCALS"),
        ([], {"vocals": -6}, "REMIX"),
    ],
)
def test_plan_names_its_result(exclude, gains, suffix):
    assert MixPlan.build(exclude, gains).suffix() == suffix


def test_an_untouched_mix_is_fine_when_transposed():
    plan = MixPlan.build([], {"vocals": 0})

    assert plan.kept() == list(STEMS)
    assert plan.suffix() == ""  # the file is named after the transposition alone


def test_plan_keeps_stems_in_order_with_linear_gains():
    plan = MixPlan.build(["drums"], {"vocals": -6.0206, "bass": 6.0206, "drums": 3})

    assert plan.kept() == ["vocals", "bass", "guitar", "piano", "other"]
    assert plan.gain("vocals") == pytest.approx(0.5, abs=1e-4)
    assert plan.gain("bass") == pytest.approx(2.0, abs=1e-3)
    assert plan.gain("piano") == 1.0
    assert "drums" not in plan.gains_db  # a muted stem's fader is irrelevant


@pytest.mark.parametrize(
    ("exclude", "gains", "code"),
    [
        (list(STEMS), None, "all_muted"),
        ([], {"vocals": -61}, "gain_out_of_range"),
        ([], {"vocals": 12.5}, "gain_out_of_range"),
        (["kazoo"], None, "unknown_instrument"),
    ],
)
def test_plans_that_make_no_sense_are_rejected(exclude, gains, code):
    with pytest.raises((InvalidMixError, InvalidInstrumentError)) as exc_info:
        MixPlan.build(exclude, gains)
    assert exc_info.value.code == code


def test_a_plan_that_keeps_every_stem_is_valid():
    """The user's call: exporting is always allowed. Inserts, pans and a loop
    change an export although no stem is muted (mix_unchanged refused them)."""
    plan = MixPlan.build([], {"vocals": 0})
    assert plan.kept() == list(STEMS) and plan.gains_db == {}
