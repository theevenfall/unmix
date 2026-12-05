"""guitar_pan on synthetic guitars: known parts panned where the test says."""

import numpy as np
import pytest

from stem_remover import guitar_pan

SR = guitar_pan.RATE
BEAT = 0.5  # 120 BPM
SECONDS = 48.0
BEATS = np.arange(0, SECONDS, BEAT)
# Two bars per chord: E, G, A, D (MIDI roots), played as root, fifth, octave, tenth.
PROGRESSION = [40, 43, 45, 38]


def _notes_rhythm(start=0.0, end=SECONDS):
    """A strummed chord on every beat: (time, midi) pairs."""
    notes = []
    for k, t in enumerate(BEATS):
        if start <= t < end:
            root = PROGRESSION[(k // 8) % 4]
            notes += [(t, root), (t, root + 7), (t, root + 12), (t, root + 16)]
    return notes


def _notes_riff(shift=0, start=0.0, end=SECONDS):
    """Single notes on eighths, a pentatonic line: another part."""
    line = [64, 67, 69, 71, 74, 71, 69, 67, 76, 74, 71, 69]
    notes = []
    t, k = 0.0, 0
    while t < SECONDS:
        if start <= t < end:
            notes.append((t + 0.13, line[k % len(line)] + shift))
        t += BEAT / 2 * (1.5 if k % 3 == 2 else 1)  # an uneven rhythm
        k += 1
    return notes


def _render(notes, seed, jitter_ms=0.0):
    """Plucked harmonic tones; a seed gives its own take: timing off by up to
    `jitter_ms`, a few cents off, its own tone and phases."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(SECONDS * SR) + SR, dtype=np.float64)
    tone = rng.uniform(0.6, 1.4, 10)
    length = int(0.45 * SR)
    t = np.arange(length) / SR
    for time, midi in notes:
        time += np.clip(rng.normal(0, jitter_ms / 2), -jitter_ms, jitter_ms) / 1000
        f0 = 440 * 2 ** ((midi - 69 + rng.normal(0, 0.04)) / 12)
        note = np.zeros(length)
        for h in range(1, 11):
            if h * f0 < SR / 2:
                phase = rng.uniform(0, 2 * np.pi)
                note += tone[h - 1] / h * np.sin(2 * np.pi * h * f0 * t + phase)
        note *= np.exp(-t * 6) * rng.uniform(0.8, 1.2)
        i = int(max(time, 0) * SR)
        out[i : i + length] += note[: len(out) - i]
    return (out[: int(SECONDS * SR)] * 0.1).astype(np.float32)


def _verdict(left, right):
    return guitar_pan.analyze(np.stack([left, right]), SR, list(BEATS))


def test_one_guitar_in_the_centre_is_mono():
    take = _render(_notes_rhythm(), 1)
    result = _verdict(take, take)
    assert result["verdict"] == "mono"
    assert result["confidence"] >= 0.9


def test_one_guitar_panned_off_centre_is_still_one():
    take = _render(_notes_riff(), 1)
    assert _verdict(take, 0.5 * take)["verdict"] == "mono"


def test_one_guitar_hard_left_is_mono():
    take = _render(_notes_rhythm(), 1)
    assert _verdict(take, np.zeros_like(take))["verdict"] == "mono"


@pytest.mark.parametrize("notes", [_notes_rhythm(), _notes_riff()])
def test_a_part_played_twice_left_and_right_is_the_same_part(notes):
    left = _render(notes, 1, jitter_ms=15)
    right = _render(notes, 2, jitter_ms=15)
    result = _verdict(left, right)
    assert result["verdict"] == "same"
    assert result["spans"] == []


def test_different_parts_left_and_right():
    result = _verdict(_render(_notes_rhythm(), 1), _render(_notes_riff(), 2))
    assert result["verdict"] == "different"
    assert result["confidence"] >= 0.8
    assert result["spans"] and result["spans"][0][2] == ["LR"]


def test_a_harmony_a_third_up_is_a_different_part():
    left = _render(_notes_riff(), 1, jitter_ms=10)
    right = _render(_notes_riff(shift=4), 2, jitter_ms=10)
    assert _verdict(left, right)["verdict"] == "different"


def test_a_lead_in_the_centre_over_a_doubled_rhythm():
    lead = _render(_notes_riff(), 3)
    left = _render(_notes_rhythm(), 1, jitter_ms=15) + lead
    right = _render(_notes_rhythm(), 2, jitter_ms=15) + lead
    result = _verdict(left, right)
    assert result["verdict"] == "different"
    assert all("C" in pair for span in result["spans"] for pair in span[2])


def test_a_solo_only_in_the_second_half_is_found_there():
    lead = _render(_notes_riff(start=24.0), 3)
    left = _render(_notes_rhythm(), 1, jitter_ms=15) + lead
    right = _render(_notes_rhythm(), 2, jitter_ms=15) + lead
    result = _verdict(left, right)
    assert result["verdict"] == "different"
    start, end, _ = result["spans"][0]
    # within a block (two bars, 4 s) of where the lead comes in
    assert 20.0 <= start <= 28.0 and end >= SECONDS - 2


def test_silence_and_no_beats():
    silent = np.zeros(SR * 10, dtype=np.float32)
    result = guitar_pan.analyze(np.stack([silent, silent]), SR)
    assert result["verdict"] == "mono"
    assert result["version"] == guitar_pan.VERSION


@pytest.mark.parametrize("rate", [SR, 44_100])
def test_split_adds_back_up_to_the_stem(rate):
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.1, (2, rate * 3)).astype(np.float32)
    x[1] = 0.5 * x[1] + 0.5 * x[0]  # part shared, part not
    parts = guitar_pan.split(x, rate)
    assert set(parts) == {"L", "C", "R"}
    total = parts["L"] + parts["C"] + parts["R"]
    assert np.abs(total - x).max() < 1e-4
    assert not parts["L"][1].any() and not parts["R"][0].any()


def _energy(x):
    return float((x.astype(np.float64) ** 2).sum())


def test_split_puts_a_centred_guitar_in_c_and_two_sides_apart():
    take = _render(_notes_rhythm(), 1)[: SR * 10]
    parts = guitar_pan.split(np.stack([take, take]), SR)
    assert _energy(parts["C"]) > 0.95 * 2 * _energy(take)
    left = _render(_notes_rhythm(), 1)[: SR * 10]
    right = _render(_notes_riff(), 2)[: SR * 10]
    parts = guitar_pan.split(np.stack([left, right]), SR)
    assert _energy(parts["L"]) > 0.9 * _energy(left)
    assert _energy(parts["R"]) > 0.9 * _energy(right)
