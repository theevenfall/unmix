import sys
import threading
import time

import numpy as np
import pytest
import soundfile as sf

from stem_remover import audio
from stem_remover.errors import EncodingError, JobCancelled, JobError

SR = 44_100


def _write(path, data):
    sf.write(str(path), data.astype(np.float32), SR, subtype="FLOAT")
    return path


def _tone(freq, amp, frames):
    t = np.arange(frames) / SR
    mono = amp * np.sin(2 * np.pi * freq * t)
    return np.stack([mono, 0.5 * mono], axis=1)


@pytest.fixture
def small_blocks(monkeypatch):
    # Force several blocks plus a partial one, so block boundaries are exercised.
    monkeypatch.setattr(audio, "BLOCK_FRAMES", 1000)


def test_mix_is_the_exact_sample_sum_across_blocks(tmp_path, small_blocks):
    frames = 2_500
    parts = [_tone(110, 0.6, frames), _tone(220, 0.5, frames), _tone(440, 0.4, frames)]
    stems = [_write(tmp_path / f"s{i}.wav", p) for i, p in enumerate(parts)]

    peak, _ = audio.mix(stems, tmp_path / "mix.wav")

    mixed, sr = sf.read(str(tmp_path / "mix.wav"), dtype="float32")
    expected = np.sum([p.astype(np.float32) for p in parts], axis=0)
    assert sr == SR
    assert mixed.shape == expected.shape
    np.testing.assert_allclose(mixed, expected, atol=1e-6)
    assert peak == pytest.approx(float(np.abs(expected).max()), abs=1e-6)


def test_mix_keeps_values_above_full_scale(tmp_path):
    stems = [_write(tmp_path / f"s{i}.wav", np.full((100, 2), 0.8)) for i in range(2)]

    peak, _ = audio.mix(stems, tmp_path / "mix.wav")

    mixed, _ = sf.read(str(tmp_path / "mix.wav"), dtype="float32")
    assert peak == pytest.approx(1.6)
    assert mixed.max() == pytest.approx(1.6)  # float WAV: no clipping, no rescaling


def test_mix_rejects_stems_of_different_length(tmp_path):
    a = _write(tmp_path / "a.wav", np.zeros((100, 2)))
    b = _write(tmp_path / "b.wav", np.zeros((101, 2)))

    with pytest.raises(EncodingError):
        audio.mix([a, b], tmp_path / "mix.wav")


def test_peak_spans_all_files(tmp_path, small_blocks):
    quiet = _write(tmp_path / "q.wav", np.full((3_000, 2), 0.1))
    loud = np.full((3_000, 2), 0.1)
    loud[2_400, 1] = -1.3  # in the last block of the second file
    loud = _write(tmp_path / "l.wav", loud)

    assert audio.peak([quiet, loud]) == pytest.approx(1.3)


@pytest.mark.parametrize(
    ("peak", "gain"), [(0.0, 1.0), (0.5, 1.0), (0.99, 1.0), (1.98, 0.5)]
)
def test_gain_only_reduces_when_the_peak_would_clip(peak, gain):
    assert audio.gain_for(peak) == pytest.approx(gain)


def _with_a_peak(peak_amp, frames=SR * 2, at=SR):
    """A 0.4 tone with 20 ms at peak_amp in the middle: one loud hit."""
    signal = _tone(220, 0.4, frames)
    hit = slice(at, at + SR // 50)
    signal[hit] *= peak_amp / 0.4
    return signal


def _limited(tmp_path, signal):
    src = _write(tmp_path / "in.wav", signal)
    peak = float(np.abs(signal.astype(np.float32)).max())
    result = audio.limit(src, tmp_path / "out.wav", peak)
    out, _ = sf.read(str(tmp_path / "out.wav"), dtype="float32")
    return out, result


def test_the_limiter_holds_the_peak_and_leaves_the_rest_alone(tmp_path):
    signal = _with_a_peak(1.2)  # 1.7 dB over: within what the limiter takes

    out, result = _limited(tmp_path, signal)

    assert np.abs(out).max() <= audio.HEADROOM
    assert result == pytest.approx(np.abs(out).max())
    # Away from the hit, not a sample moved (the old way lowered all by 1.7 dB).
    reach = round((audio.LIMIT_HOLD + 4 * audio.LIMIT_RAMP) * SR) + 2
    far = np.r_[0 : SR - reach, SR + SR // 50 + reach : len(signal)]
    np.testing.assert_array_equal(out[far], signal.astype(np.float32)[far])


def test_the_limiter_s_gain_moves_in_ramps(tmp_path):
    signal = np.full((SR, 2), 0.5, dtype=np.float32)  # DC: out/in is the gain
    signal[SR // 2 : SR // 2 + 10] = 1.1

    out, _ = _limited(tmp_path, signal)

    gain = out[:, 0] / signal[:, 0]
    ramp = round(audio.LIMIT_RAMP * SR)
    # Two cascaded ramps: no step bigger than the total change over one ramp.
    assert np.abs(np.diff(gain)).max() <= (1 - audio.HEADROOM / 1.1) / ramp + 1e-6
    assert gain.min() == pytest.approx(audio.HEADROOM / 1.1, abs=1e-6)


def test_past_its_maximum_the_rest_turns_the_whole_song_down(tmp_path):
    signal = _with_a_peak(4.0)  # 12.2 dB over
    pre = audio.HEADROOM * 10 ** (audio.LIMIT_MAX_DB / 20) / 4.0

    out, _ = _limited(tmp_path, signal)

    assert np.abs(out).max() <= audio.HEADROOM
    np.testing.assert_allclose(out[:1000], signal[:1000] * pre, rtol=1e-5)


def test_the_limiter_gives_the_same_samples_whatever_the_block_size(
    tmp_path, monkeypatch
):
    signal = _with_a_peak(1.3, frames=5_000, at=2_100)
    signal[4_990:] = 1.25  # a peak at the very end too
    whole, _ = _limited(tmp_path, signal)

    monkeypatch.setattr(audio, "BLOCK_FRAMES", 700)
    blocks, _ = _limited(tmp_path, signal)

    np.testing.assert_array_equal(blocks, whole)
    assert np.abs(blocks).max() <= audio.HEADROOM


def test_mp3_mixes_are_limited_to_minus_one_dbfs(tmp_path):
    """MP3 rebuilds peaks higher when decoded: lossy formats get 1 dB more."""
    assert audio.ceiling_for("mp3") == pytest.approx(10 ** (-1 / 20))
    assert audio.ceiling_for("wav") == audio.ceiling_for("flac") == audio.HEADROOM
    src = _write(tmp_path / "in.wav", _with_a_peak(1.2))

    audio.limit(src, tmp_path / "out.wav", 1.2, audio.ceiling_for("mp3"))

    out, _ = sf.read(str(tmp_path / "out.wav"), dtype="float32")
    assert np.abs(out).max() <= audio.MP3_HEADROOM


def test_the_limiter_can_be_cancelled(tmp_path):
    src = _write(tmp_path / "in.wav", _with_a_peak(1.2))
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(JobCancelled):
        audio.limit(src, tmp_path / "out.wav", 1.2, cancel=cancel)


@pytest.mark.parametrize("fmt", ["wav", "flac", "mp3"])
def test_encode_applies_gain_without_reshaping(tmp_path, fmt):
    signal = _tone(440, 1.5, SR)  # 1 s, peaks at 1.5: would clip
    src = _write(tmp_path / "src.wav", signal)
    gain = audio.gain_for(1.5)

    dst = audio.encode(src, tmp_path / f"out.{fmt}", fmt, gain)

    decoded, sr = sf.read(str(dst), dtype="float32")
    assert sr == SR
    assert decoded.shape[1] == 2
    assert np.abs(decoded).max() == pytest.approx(audio.HEADROOM, abs=0.02)
    if fmt in ("wav", "flac"):  # lossless, 24-bit
        assert sf.info(str(dst)).subtype == "PCM_24"
        np.testing.assert_allclose(decoded, signal * gain, atol=1e-4)


def test_flac_holds_exactly_the_wav_s_samples(tmp_path):
    src = _write(tmp_path / "src.wav", _tone(440, 0.8, SR))

    wav = audio.encode(src, tmp_path / "out.wav", "wav")
    flac = audio.encode(src, tmp_path / "out.flac", "flac")

    a, _ = sf.read(str(wav), dtype="int32")
    b, _ = sf.read(str(flac), dtype="int32")
    assert np.array_equal(a, b)
    assert flac.stat().st_size < wav.stat().st_size


def test_unknown_format_is_rejected(tmp_path):
    with pytest.raises(JobError, match="ogg"):
        audio.encode(tmp_path / "x.wav", tmp_path / "x.ogg", "ogg")


def test_mix_applies_per_stem_gains_and_reports_post_gain_peaks(tmp_path, small_blocks):
    frames = 2_500
    a, b = _tone(110, 0.4, frames), _tone(330, 0.3, frames)
    stems = [_write(tmp_path / "a.wav", a), _write(tmp_path / "b.wav", b)]

    peak, stem_peaks = audio.mix(stems, tmp_path / "mix.wav", [0.5, 2.0])

    mixed, _ = sf.read(str(tmp_path / "mix.wav"), dtype="float32")
    expected = (0.5 * a + 2.0 * b).astype(np.float32)
    np.testing.assert_allclose(mixed, expected, atol=1e-6)
    assert peak == pytest.approx(float(np.abs(expected).max()), abs=1e-6)
    assert stem_peaks == pytest.approx([0.2, 0.6], abs=1e-4)


@pytest.mark.parametrize(
    ("linear", "db"), [(1.0, 0.0), (0.5, -6.0), (2.0, 6.0), (0.0, None)]
)
def test_to_dbfs(linear, db):
    assert audio.to_dbfs(linear) == db


def test_a_missing_ffmpeg_is_an_error_the_user_can_act_on(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(JobError) as error:
        audio.probe_duration(tmp_path / "song.wav")
    assert error.value.code == "ffmpeg_missing"
    assert error.value.params == {"tool": "ffprobe"}


HUNG = [sys.executable, "-c", "import time; time.sleep(30)"]  # an ffmpeg that hangs


def test_a_hung_ffmpeg_is_stopped_at_its_deadline():
    started = time.monotonic()

    with pytest.raises(EncodingError) as error:
        audio._run(HUNG, timeout=0.5)

    assert time.monotonic() - started < 5
    assert error.value.code == "ffmpeg_timeout"
    assert error.value.params == {"tool": sys.executable, "seconds": 0}


def test_cancelling_stops_ffmpeg_at_once():
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()

    with pytest.raises(JobCancelled):
        audio._run(HUNG, timeout=60, cancel=cancel)

    assert time.monotonic() - started < 5


def test_the_deadline_grows_with_the_audio(tmp_path):
    """A minute, plus half the audio's length: a 30-minute float32 WAV
    gets about 16 minutes; ffmpeg needs well under one."""
    wav = tmp_path / "long.wav"
    with open(wav, "wb") as f:
        f.truncate(30 * 60 * 44_100 * 2 * 4)

    assert audio.timeout_for(wav, 44_100 * 2 * 4) == pytest.approx(60 + 15 * 60)
    assert audio.timeout_for(tmp_path / "missing.mp3") == 60


def test_ffmpeg_never_follows_a_url_inside_a_file(tmp_path, monkeypatch):
    """A crafted upload (a playlist naming a URL) can't make ffmpeg fetch it."""
    seen = []
    real = audio.subprocess.Popen

    def popen(cmd, *args, **kwargs):
        seen.append(cmd)
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(audio.subprocess, "Popen", popen)
    src = _write(tmp_path / "src.wav", _tone(440, 0.5, SR))

    audio.encode(src, tmp_path / "out.wav", "wav")
    audio.decode(src, SR)
    audio.probe_duration(src)

    assert len(seen) == 3
    for cmd in seen:
        at = cmd.index("-protocol_whitelist")
        assert cmd[at + 1] == "file,pipe" and at < cmd.index(str(src))
