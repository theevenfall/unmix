import pytest
from pydantic import ValidationError

from stem_remover import limits
from stem_remover.schemas import ProcessRequest, error_payload
from stem_remover.stems import STEMS

VIDEO = "EvenfallW00"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO}"


# Which links count as a YouTube video, and the link each one becomes, are in
# tests/frontend/contract_cases.js (CONTRACT_LINKS): tests/test_contract.py runs
# the server on them and the browser harness the page, so both judge alike.


def test_process_request_defaults_to_removing_the_vocals():
    body = ProcessRequest.model_validate({"links": [f"https://youtu.be/{VIDEO}"]})

    assert body.links == [CANONICAL]
    assert body.mode == "mix"
    assert body.format == "mp3"
    assert body.mix_plan().suffix() == "NO VOCALS"


def test_mix_request_builds_a_normalized_plan():
    body = ProcessRequest.model_validate(
        {"links": [CANONICAL], "exclude": ["Guitarra", "bajo"], "gains": {"voz": -6}}
    )

    plan = body.mix_plan()
    assert plan.exclude == {"guitar", "bass"}
    assert plan.gains_db == {"vocals": -6.0}


def test_transposition_alone_is_a_valid_request():
    body = ProcessRequest.model_validate(
        {"links": [CANONICAL], "exclude": [], "semitones": -3}
    )

    assert body.semitones == -3
    assert body.mix_plan().suffix() == ""


def test_a_tempo_change_alone_is_a_valid_request():
    body = ProcessRequest.model_validate(
        {"links": [CANONICAL], "exclude": [], "tempo": 75}
    )

    assert body.tempo == 75
    assert body.mix_plan().suffix() == ""


def test_stems_mode_has_no_plan_and_ignores_mix_fields():
    body = ProcessRequest.model_validate(
        {"links": [CANONICAL], "mode": "stems", "exclude": ["kazoo"]}
    )

    assert body.mix_plan() is None


@pytest.mark.parametrize(
    ("data", "code", "params"),
    [
        (
            {"links": [CANONICAL] * (limits.MAX_SONGS + 1)},
            "too_many_songs",
            {"count": limits.MAX_SONGS + 1, "max": limits.MAX_SONGS},
        ),
        (
            {"links": ["https://example.com"]},
            "invalid_link",
            {"link": "https://example.com"},
        ),
        ({"links": [CANONICAL], "mode": "banana"}, "invalid_field", {"field": "mode"}),
        ({"links": [CANONICAL], "mode": "remove"}, "invalid_field", {"field": "mode"}),
        (
            {"links": [CANONICAL], "format": "ogg"},
            "invalid_field",
            {"field": "format"},
        ),
        (
            {"links": [CANONICAL], "exclude": ["kazoo"]},
            "unknown_instrument",
            {"name": "kazoo"},
        ),
        ({"links": [CANONICAL], "exclude": list(STEMS)}, "all_muted", {}),
        (
            {"links": [CANONICAL], "gains": {"vocals": 20}},
            "gain_out_of_range",
            {"db": 20.0},
        ),
        (
            {"links": [CANONICAL], "semitones": 6},
            "semitones_out_of_range",
            {"value": 6},
        ),
        (
            {"links": [CANONICAL], "semitones": -6},
            "semitones_out_of_range",
            {"value": -6},
        ),
        (
            {"links": [CANONICAL], "semitones": 2.5},
            "invalid_field",
            {"field": "semitones"},
        ),
        ({"links": [CANONICAL], "tempo": 20}, "tempo_out_of_range", {"value": 20}),
        ({"links": [CANONICAL], "tempo": 210}, "tempo_out_of_range", {"value": 210}),
        ({"links": [CANONICAL], "tempo": 201}, "tempo_out_of_range", {"step": 1}),
        (
            {"links": [CANONICAL], "instrument": "guitar"},
            "invalid_field",
            {"field": "instrument"},
        ),
        ({"links": CANONICAL}, "invalid_field", {"field": "links"}),  # not a list
        (
            {"links": [CANONICAL], "gains": {"bass": float("nan")}},
            "invalid_field",
            {"field": "gains.bass"},
        ),
        (
            {"links": [CANONICAL], "gains": {"bass": float("-inf")}},
            "invalid_field",
            {"field": "gains.bass"},
        ),
    ],
)
def test_invalid_requests_explain_why(data, code, params):
    """Each rejection names its cause with a code the page translates, the
    values the text needs, and an English message."""
    with pytest.raises(ValidationError) as exc_info:
        ProcessRequest.model_validate(data)

    payload = error_payload(exc_info.value)
    assert payload["code"] == code
    assert params.items() <= payload["params"].items()
    assert payload["error"] and payload["error"].isascii()
