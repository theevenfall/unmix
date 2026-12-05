import threading

import numpy as np
import pytest
import soundfile as sf

from stem_remover import pitch
from stem_remover.errors import InvalidMixError, JobCancelled
from stem_remover.stems import STEMS

SR = 44_100
BURSTS_S = (0.5, 1.5, 2.5)  # 50 ms tone bursts with sharp onsets


def _bursts(path, freq=440.0, seconds=3.0, frames_extra=123):
    """A stereo float32 WAV with tone bursts; an odd length on purpose."""
    x = np.zeros((int(SR * seconds) + frames_extra, 2), np.float32)
    t = np.arange(int(0.05 * SR)) / SR
    for start in BURSTS_S:
        i = int(start * SR)
        x[i : i + len(t)] = (0.5 * np.sin(2 * np.pi * freq * t))[:, None]
    sf.write(str(path), x, SR, subtype="FLOAT")
    return x


def _envelope(y):
    return np.convolve(np.abs(y[:, 0]), np.ones(441) / 441, "same")


def _lag_ms(original, shifted, start):
    """How late (ms) the burst at `start` arrives, by envelope cross-correlation."""
    i, j = int(start * SR) - 4410, int(start * SR) + 4410
    a, b = _envelope(original)[i:j], _envelope(shifted)[i:j]
    c = np.correlate(b - b.mean(), a - a.mean(), "full")
    return (np.argmax(c) - (len(a) - 1)) / SR * 1000


def _harmonic_tone(path, freq=440.0, seconds=2.0):
    """A sustained tone with 8 harmonics, like an instrument or a voice (a
    pure sine has no spectral envelope, so formant preservation skews it)."""
    t = np.arange(int(SR * seconds)) / SR
    tone = sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, 9)) * 0.3
    sf.write(str(path), np.stack([tone, tone], axis=1), SR, subtype="FLOAT")


def _fundamental_hz(y):
    """Autocorrelation pitch of the middle of the file, with sub-sample peak."""
    seg = y[len(y) // 4 : len(y) // 4 + 8192, 0].astype(np.float64)
    seg -= seg.mean()
    c = np.correlate(seg, seg, "full")[len(seg) - 1 :]
    lo, hi = SR // 1000, SR // 60
    k = lo + int(np.argmax(c[lo:hi]))
    a, b, d = c[k - 1], c[k], c[k + 1]
    return SR / (k + 0.5 * (a - d) / (a - 2 * b + d))


@pytest.mark.parametrize("semitones", [-5, -2, 2, 5])
def test_shift_changes_the_pitch_by_whole_semitones(tmp_path, semitones):
    path = tmp_path / "guitar.wav"
    _harmonic_tone(path)

    pitch.shift_file(path, semitones)

    shifted, _ = sf.read(str(path), dtype="float32", always_2d=True)
    cents = 1200 * np.log2(_fundamental_hz(shifted) / (440 * 2 ** (semitones / 12)))
    assert abs(cents) < 5


@pytest.mark.parametrize("semitones", [-5, -2, 2, 5])
def test_shift_keeps_length_and_timing(tmp_path, semitones):
    path = tmp_path / "vocals.wav"
    original = _bursts(path)

    pitch.shift_file(path, semitones)

    shifted, samplerate = sf.read(str(path), dtype="float32", always_2d=True)
    info = sf.info(str(path))
    assert (samplerate, info.subtype, shifted.shape) == (SR, "FLOAT", original.shape)
    # Locked to the unshifted drums: Rubber Band's offset is compensated.
    for start in BURSTS_S:
        assert abs(_lag_ms(original, shifted, start)) < 1.5


def _onset_ms(y, at_s):
    """Where the burst expected at `at_s` starts (ms off), by a 10% threshold."""
    env = np.abs(y[:, 0])
    i = int(at_s * SR)
    seg = env[i - 4410 : i + 4410]
    return (np.argmax(seg > 0.1 * seg.max()) - 4410) / SR * 1000


@pytest.mark.parametrize("tempo", [50, 80, 125])
def test_stretch_changes_the_length_and_keeps_bursts_in_step(tmp_path, tempo):
    path = tmp_path / "drums.wav"
    original = _bursts(path)

    pitch.stretch_file(path, tempo)

    stretched, _ = sf.read(str(path), dtype="float32", always_2d=True)
    assert stretched.shape == (round(len(original) * 100 / tempo), 2)
    lags = [
        _onset_ms(stretched, s * 100 / tempo) - _onset_ms(original, s) for s in BURSTS_S
    ]
    # Rubber Band smears onsets by a constant amount (most at 50%): no drift.
    assert max(lags) - min(lags) < 3
    assert all(abs(lag) < 35 for lag in lags)


def test_stretch_moves_every_stem_the_same_way(tmp_path):
    for stem in STEMS:
        _bursts(tmp_path / f"{stem}.wav")

    pitch.stretch_stems(tmp_path, 75)

    # Bit-identical: the stems run in parallel threads, and must not affect each
    # other. Once on Linux CI they differed (not reproduced in 600 runs on
    # Windows); the message says by how much, to tell rounding from drift.
    first = sf.read(str(tmp_path / "drums.wav"), dtype="float32")[0]
    diffs = {
        s: float(
            np.abs(
                sf.read(str(tmp_path / f"{s}.wav"), dtype="float32")[0] - first
            ).max()
        )
        for s in STEMS
    }
    assert all(d == 0 for d in diffs.values()), (
        f"max abs difference from drums: {diffs}"
    )
    assert sf.info(str(tmp_path / "drums.wav")).frames == round(
        (3 * SR + 123) * 100 / 75
    )


def test_drums_are_never_shifted(tmp_path):
    for stem in STEMS:
        _bursts(tmp_path / f"{stem}.wav")
    drums_before = (tmp_path / "drums.wav").read_bytes()
    bass_before = (tmp_path / "bass.wav").read_bytes()

    pitch.shift_stems(tmp_path, 3)

    assert (tmp_path / "drums.wav").read_bytes() == drums_before
    assert (tmp_path / "bass.wav").read_bytes() != bass_before
    assert set(pitch.PITCHED) == set(STEMS) - {"drums"}


def test_no_shift_leaves_files_alone(tmp_path):
    _bursts(tmp_path / "vocals.wav")
    before = (tmp_path / "vocals.wav").read_bytes()

    pitch.shift_stems(tmp_path, 0)  # no other stem files: nothing is opened

    assert (tmp_path / "vocals.wav").read_bytes() == before


def test_cancel_stops_before_shifting(tmp_path):
    for stem in STEMS:
        _bursts(tmp_path / f"{stem}.wav")
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(JobCancelled):
        pitch.shift_stems(tmp_path, 2, cancel)


@pytest.mark.parametrize("value", [-6, 6, 2.5, "2", True, None])
def test_out_of_range_or_non_integer_shifts_are_rejected(value):
    with pytest.raises(InvalidMixError) as exc_info:
        pitch.check_semitones(value)
    assert exc_info.value.code in {"invalid_semitones", "semitones_out_of_range"}


@pytest.mark.parametrize("value", [20, 210, 1.0, "100", True, None])
def test_out_of_range_or_odd_tempos_are_rejected(value):
    with pytest.raises(InvalidMixError) as exc_info:
        pitch.check_tempo(value)
    assert exc_info.value.code in {"invalid_tempo", "tempo_out_of_range"}


@pytest.mark.parametrize(
    ("semitones", "tempo", "text"),
    [
        (0, 100, ""),
        (2, 100, "PITCH +2"),
        (-3, 100, "PITCH -3"),
        (0, 85, "TEMPO 85%"),
        (-3, 120, "PITCH -3 TEMPO 120%"),
    ],
)
def test_label_names_result_files(semitones, tempo, text):
    assert pitch.label(semitones, tempo) == text


def test_any_whole_percent_in_range_is_a_tempo():
    """The page steps the tempo by BPM: whole percents, not fives."""
    assert pitch.check_tempo(87) == 87
    assert pitch.check_tempo(25) == 25 and pitch.check_tempo(200) == 200
