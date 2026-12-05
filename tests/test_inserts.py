"""The page's inserts on an export (inserts.py): the worklet's COMP, LIMITER and
unMIX Equalizer, run on files, and /api/export taking them."""

import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from stem_remover import inserts, schemas
from stem_remover.stems import STEMS

SR = 44_100
CASES = Path(__file__).parent / "frontend" / "contract_cases.js"
SILENT_DB = -120  # the harness's curve check draws the same line


def _eq(**change):
    """Flat EQ settings as compressor.js starts them, with `change`."""
    s = {
        "kind": "eq",
        "hp_on": False,
        "hp_freq": 30,
        "hp_q": 0.71,
        "hp_slope": 24,
        "lp_on": False,
        "lp_freq": 18000,
        "lp_q": 0.71,
        "lp_slope": 24,
        "output": 0,
    }
    starts = [("lowshelf", 100, 0.71), ("bell", 250, 1), ("bell", 1000, 1),
              ("bell", 3500, 1), ("highshelf", 10000, 0.71)]  # fmt: skip
    for n, (kind, hz, q) in enumerate(starts, 1):
        s |= {
            f"b{n}_on": True,
            f"b{n}_type": kind,
            f"b{n}_freq": hz,
            f"b{n}_gain": 0,
            f"b{n}_q": q,
        }
    return s | change


def _run(tmp_path, signal, chain, name="x.wav"):
    path = tmp_path / name
    sf.write(str(path), signal, SR, subtype="FLOAT")
    peak = inserts.apply_chain(path, chain)
    return sf.read(str(path), dtype="float32", always_2d=True)[0], peak


def _sine(hz, db, seconds=1.0, channels=2, phase=0.0):
    t = np.arange(int(SR * seconds)) / SR
    x = (10 ** (db / 20) * np.sin(2 * np.pi * hz * t + phase)).astype(np.float32)
    return np.repeat(x[:, None], channels, axis=1)


def _rms_db(x):
    return 20 * math.log10(float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))))


def test_the_curve_is_the_pages():
    """eq-math.js and inserts.py compute the same curve (the harness checks the
    page against the same numbers)."""
    text = CASES.read_text("utf-8")
    start = text.index("window.CONTRACT_EQ = ") + len("window.CONTRACT_EQ = ")
    cases = json.loads(text[start : text.index(";\n", start)])
    assert len(cases) >= 4
    for settings, probes in cases:
        sections = inserts.eq_sections(settings, SR)
        for hz, db in probes:
            got = inserts.response_db(sections, hz, SR) + settings["output"]
            if db < SILENT_DB:
                # A notch's centre is an exact zero: its dB is rounding noise, which
                # differs by CPU (-283 on Apple silicon, -299 on x86). Silence is silence.
                assert got < SILENT_DB
            else:
                assert got == pytest.approx(db, abs=1e-6)


@pytest.mark.parametrize("hz", [100, 1000, 12_000, 16_000])
def test_a_bell_reaches_its_gain_at_its_frequency_even_near_nyquist(hz):
    """Matched biquads: no cramping, the peak where it was asked for."""
    for gain in (6, -12):
        sections = inserts.eq_sections(_eq(b3_freq=hz, b3_gain=gain), SR)
        assert inserts.response_db(sections, hz, SR) == pytest.approx(gain, abs=0.01)
        # Five octaves away, nothing (the analog bell's own skirt is under 0.1 dB there).
        assert inserts.response_db(sections, hz / 32, SR) == pytest.approx(0, abs=0.1)


@pytest.mark.parametrize(
    ("slope", "octave_below"), [(6, -7.0), (12, -12.3), (24, -24.1), (48, -48.2)]
)
def test_a_low_cut_falls_by_its_slope(slope, octave_below):
    sections = inserts.eq_sections(_eq(hp_on=True, hp_freq=200, hp_slope=slope), SR)
    assert inserts.response_db(sections, 200, SR) == pytest.approx(-3.0, abs=0.1)
    assert inserts.response_db(sections, 100, SR) == pytest.approx(
        octave_below, abs=0.3
    )
    assert inserts.response_db(sections, 4000, SR) == pytest.approx(0, abs=0.05)


def test_a_flat_eq_changes_nothing(tmp_path):
    x = _sine(440, -6)
    y, _ = _run(tmp_path, x, [_eq()])
    assert np.max(np.abs(y - x)) < 1e-5


def test_the_eq_on_a_file_does_what_its_curve_says(tmp_path):
    y, _ = _run(tmp_path, _sine(1000, -12), [_eq(b3_gain=6.0, output=-2.0)])
    assert _rms_db(y[SR // 4 :]) - _rms_db(_sine(1000, -12)) == pytest.approx(
        4.0, abs=0.05
    )


def test_the_limiter_holds_the_ceiling_and_keeps_the_timing(tmp_path):
    limiter = {"kind": "limiter", "threshold": 0.0, "ceiling": -0.2}
    loud, peak = _run(tmp_path, _sine(100, 3.0), [limiter], "loud.wav")
    assert peak <= 10 ** (-0.2 / 20) + 1e-6
    # Under the ceiling it is the input, sample for sample: the lookahead is taken out.
    quiet = _sine(100, -12.0)
    y, _ = _run(tmp_path, quiet, [limiter], "quiet.wav")
    assert y.shape == quiet.shape
    assert np.max(np.abs(y - quiet)) < 1e-6


def test_the_compressor_settles_where_its_curve_says(tmp_path):
    """A steady level 12 dB over the threshold at 4:1, past the knee: 9 dB less."""
    level = 10 ** (-6 / 20)
    x = np.full((SR, 2), level, dtype=np.float32)
    comp = {"kind": "comp", "threshold": -18.0, "ratio": 4, "attack": 0.01, "release": 0.3,
            "knee": 4, "thrust": 0, "link": 1, "shape": "indep", "autoGain": False,
            "manualGain": 0}  # fmt: skip
    y, _ = _run(tmp_path, x, [comp])
    assert 20 * math.log10(y[-1, 0] / level) == pytest.approx(-9.0, abs=0.01)
    # ALL (no ratio): everything over the threshold comes back to it.
    y, _ = _run(tmp_path, x, [comp | {"ratio": None}], "all.wav")
    assert 20 * math.log10(y[-1, 0]) == pytest.approx(-18.0, abs=0.01)


def test_a_mono_file_stays_mono_and_bypassed_inserts_do_nothing(tmp_path):
    x = _sine(1000, -12, channels=1)
    path = tmp_path / "mono.wav"
    sf.write(str(path), x, SR, subtype="FLOAT")
    assert inserts.apply_chain(path, [_eq(bypass=True)]) is None
    inserts.apply_chain(path, [_eq(b3_gain=6.0)])
    assert sf.info(str(path)).channels == 1


def test_the_request_takes_the_pages_inserts_and_refuses_nonsense():
    song = {"key": "f" + "1" * 64, "inserts": {
        "strips": {"bass": [_eq(b1_gain=3), {"kind": "comp", "threshold": -20, "ratio": None,
                                              "attack": 0.01, "release": 0.3}]},
        "master": [{"kind": "limiter", "threshold": 0, "ceiling": -0.2, "bypass": False}]}}  # fmt: skip
    strips, master = schemas.ExportSong.model_validate(song).inserts.chains()
    assert [i["kind"] for i in strips["bass"]] == ["eq", "comp"]
    assert master[0]["ceiling"] == -0.2
    # The master's chain: EQ, COMP, LIMITER (three at most).
    three = [_eq(), {"kind": "comp", "threshold": -20, "ratio": 4, "attack": 0.01, "release": 0.3},
             {"kind": "limiter", "threshold": 0, "ceiling": -0.2}]  # fmt: skip
    chained = schemas.ExportSong.model_validate(
        {"key": song["key"], "inserts": {"master": three}}
    )
    assert [i["kind"] for i in chained.inserts.chains()[1]] == ["eq", "comp", "limiter"]
    with pytest.raises(ValueError):
        schemas.ExportSong.model_validate(
            {"key": song["key"], "inserts": {"master": [*three, _eq()]}}
        )
    for bad in (
        {"strips": {"kazoo": [_eq()]}},
        {"strips": {"bass": [_eq(), _eq(), _eq()]}},
        {"strips": {"bass": [_eq(b2_gain=40)]}},
        {"strips": {"bass": [_eq(b2_type="wah")]}},
        {"strips": {"bass": [{"kind": "reverb"}]}},
        {"master": [{"kind": "limiter", "threshold": 0, "ceiling": -0.2, "evil": 1}]},
    ):
        with pytest.raises(ValueError):
            schemas.ExportSong.model_validate({"key": song["key"], "inserts": bad})


# The whole way: /api/export with a strip's EQ (test_separate_export's fixtures).
from test_separate_export import _run as _run_job  # noqa: E402
from test_separate_export import _separate, separations, work  # noqa: E402, F401


def test_an_export_runs_each_stems_inserts(client, work, separations):  # noqa: F811
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]

    _, job = _run_job(
        client,
        "/api/export",
        json={"songs": [{"key": key, "inserts": {"strips": {"bass": [_eq(output=-12)]}}}],
              "mode": "stems", "format": "wav"},
    )  # fmt: skip

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        read = {Path(n).stem: sf.read(io.BytesIO(zf.read(n)))[0] for n in zf.namelist()}
    assert set(read) == set(STEMS)
    # Every stem is the same song over six: the bass alone is 12 dB down.
    assert _rms_db(read["bass"]) - _rms_db(read["drums"]) == pytest.approx(
        -12.0, abs=0.05
    )
    assert _rms_db(read["guitar"]) - _rms_db(read["drums"]) == pytest.approx(
        0, abs=0.01
    )


def _tone_thd(y, hz):
    seg = y[-SR:, 0].astype(np.float64) * np.hanning(SR)
    spec = np.abs(np.fft.rfft(seg)) ** 2
    k = round(hz * SR / SR)
    fund = spec[k - 3 : k + 4].sum()
    return 10 * math.log10((spec[5:].sum() - fund) / fund)


def _true_peak_db(y):
    """4x by FFT, the ends (which ring) left out."""
    up = np.fft.irfft(np.fft.rfft(y[:, 0].astype(np.float64)), 4 * len(y)) * 4
    return 20 * math.log10(np.abs(up[8000:-8000]).max())


def test_the_compressors_times_are_the_reductions_own(tmp_path):
    """Giannoulis et al.: smoothing the reduction, not the level, so ATTACK and
    RELEASE mean what they say (smoothing the level gave 31 and 76 ms for 10 and 300)."""
    x = np.concatenate(
        [_sine(1000, -40, 1.0), _sine(1000, -6, 1.5), _sine(1000, -40, 2.0)]
    )
    comp = {"kind": "comp", "threshold": -20.0, "ratio": 4, "attack": 0.01, "release": 0.3,
            "autoGain": False}  # fmt: skip
    y, _ = _run(tmp_path, x, [comp])
    # The gain at each 1 kHz cycle's crest (every 44.1 samples; take whole ms).
    gain = np.array([20 * math.log10(np.abs(y[i : i + 44, 0]).max() / np.abs(x[i : i + 44, 0]).max())
                     for i in range(0, len(x) - 44, 44)])  # fmt: skip
    final = gain[2400:2490].mean()
    assert final == pytest.approx(-10.5, abs=0.05)
    attack = np.argmax(gain[1000:] <= final * (1 - 1 / math.e))
    release = np.argmax(gain[2500:] >= final / math.e)
    assert 8 <= attack <= 16 and 260 <= release <= 340, (attack, release)


def test_auto_gain_is_static_and_keeps_the_compression(tmp_path):
    """Half the reduction a full-scale peak gets; a 20 dB step still comes out
    about 9.5 dB louder (riding the reduction, it came out 20 dB louder)."""
    x = np.concatenate([_sine(1000, -26, 2.0), _sine(1000, -6, 3.0)])
    comp = {"kind": "comp", "threshold": -20.0, "ratio": 4, "attack": 0.01, "release": 0.3,
            "knee": 4, "autoGain": True}  # fmt: skip
    y, _ = _run(tmp_path, x, [comp])
    step = _rms_db(y[-SR:]) - _rms_db(y[int(1.5 * SR) : 2 * SR])
    assert step == pytest.approx(9.5, abs=0.1)
    assert _rms_db(y[SR : 2 * SR]) - _rms_db(x[SR : 2 * SR]) == pytest.approx(
        15 / 2, abs=0.05
    )


@pytest.mark.parametrize("hz", [50, 100])
def test_the_limiter_does_not_distort_the_lows(tmp_path, hz):
    """A smooth gain under every sample's limit, held over a cycle: a steady low
    tone 3 dB over is turned down, not bent (the old step left 1.1% at 50 Hz)."""
    y, _ = _run(
        tmp_path,
        _sine(hz, 3.0, 3.0),
        [{"kind": "limiter", "threshold": 0.0, "ceiling": -0.2}],
    )
    assert _tone_thd(y, hz) < -90


def test_the_limiter_holds_the_ceiling_between_samples(tmp_path):
    """A tone at a quarter of the rate, 45 degrees off: its samples sit 3 dB under
    its peaks. A sample-peak limiter let it out at +2.8 dBTP."""
    x = _sine(SR / 4, 3.0, 2.0, phase=math.pi / 4)
    y, _ = _run(tmp_path, x, [{"kind": "limiter", "threshold": 0.0, "ceiling": -1.0}])
    assert _true_peak_db(y) <= -1.0 + 0.05


def test_the_limiters_release_is_its_knob(tmp_path):
    """After a burst, the gain comes back by the RELEASE asked (here to 63% of the way)."""
    x = np.concatenate([_sine(1000, 6.0, 0.5), _sine(1000, -20.0, 1.5)])
    times = {}
    for release in (0.05, 0.4):
        y, _ = _run(tmp_path, x, [{"kind": "limiter", "threshold": 0.0, "ceiling": -0.2, "release": release}],
                    f"r{release}.wav")  # fmt: skip
        gain = np.array([20 * math.log10(np.abs(y[i : i + 44, 0]).max() / np.abs(x[i : i + 44, 0]).max())
                         for i in range(SR // 2, len(x) - 44, 44)])  # fmt: skip
        times[release] = int(np.argmax(gain >= gain[0] / math.e))
    assert times[0.4] > 4 * times[0.05] > 0, times


def test_the_limiters_latency_is_the_pages():
    """compressor.js LIMIT_LOOKAHEAD_FRAMES (the harness checks it is 232 too): the strips
    are aligned by it, and an export takes exactly that much out."""
    unit = inserts._Limiter({"threshold": 0, "ceiling": -0.2}, SR)
    assert unit.latency == 232  # Math.round(220.5) - 1 + 12 true-peak taps


def test_a_pan_is_the_pages_stereo_panner(tmp_path):
    """audio.pan follows Web Audio's StereoPannerNode on a stereo input."""
    from stem_remover import audio

    x = np.stack([np.full(SR // 10, 0.5), np.full(SR // 10, 0.2)], axis=1).astype(
        np.float32
    )
    for position, (left, right) in ((-1.0, (0.7, 0.0)), (1.0, (0.0, 0.7)), (0.0, (0.5, 0.2)),
                                    (-0.5, (0.5 + 0.2 * math.cos(math.pi / 4), 0.2 * math.sin(math.pi / 4)))):  # fmt: skip
        path = tmp_path / f"p{position}.wav"
        sf.write(str(path), x, SR, subtype="FLOAT")
        audio.pan(path, position)
        y = sf.read(str(path), dtype="float32")[0]
        assert y[0, 0] == pytest.approx(left, abs=1e-6) and y[0, 1] == pytest.approx(
            right, abs=1e-6
        )
    with pytest.raises(ValueError):
        schemas.ExportSong.model_validate({"key": "f" + "1" * 64, "pans": {"bass": 2}})
    with pytest.raises(ValueError):
        schemas.ExportSong.model_validate(
            {"key": "f" + "1" * 64, "pans": {"kazoo": 0.5}}
        )


def test_an_export_pans_its_stems(client, work, separations):  # noqa: F811
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]

    _, job = _run_job(
        client,
        "/api/export",
        json={
            "songs": [{"key": key, "pans": {"bass": -1.0}}],
            "mode": "stems",
            "format": "wav",
        },
    )

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        read = {Path(n).stem: sf.read(io.BytesIO(zf.read(n)))[0] for n in zf.namelist()}
    assert np.abs(read["bass"][:, 1]).max() < 1e-6 < np.abs(read["bass"][:, 0]).max()
    assert np.abs(read["drums"][:, 1]).max() > 1e-3
