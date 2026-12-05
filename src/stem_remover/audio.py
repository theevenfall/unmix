"""Mix float32 stems and encode the final file, without touching relative levels.

Stems are processed in blocks so memory stays flat for long songs: five
30-minute float32 stereo stems would take about 3 GB in RAM at once.
"""

import json
import logging
import math
import subprocess
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .errors import EncodingError, JobCancelled, JobError

log = logging.getLogger(__name__)

OUTPUT_FORMATS = ("mp3", "wav", "flac")
HEADROOM = 0.99  # peak ceiling applied only when the audio would clip
# MP3 rebuilds peaks a little higher when decoded: a limited mix held at
# HEADROOM came back at up to 1.025. -1 dBFS, the usual margin for lossy
# formats, keeps it under 1.0.
MP3_HEADROOM = 10 ** (-1 / 20)
BLOCK_FRAMES = 1 << 16

_FFMPEG_CODEC = {
    "mp3": ["-codec:a", "libmp3lame", "-b:a", "320k"],
    "wav": ["-codec:a", "pcm_s24le"],
    # The same 24-bit samples as the WAV (checked), lossless, in less space.
    "flac": ["-codec:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"],
}


_POLL_SECONDS = 0.25
# Audio comes from uploads and YouTube: ffmpeg may read local files and pipes,
# never follow a URL a crafted file points at (a playlist, a concat list).
LOCAL_ONLY = ["-protocol_whitelist", "file,pipe"]
PROBE_TIMEOUT = 60
# Deadlines for ffmpeg: a minute, plus half the audio's length at the rate
# its input takes (float32 stereo WAV at 44.1 kHz; 320 kbps for anything
# else). ffmpeg runs 50x faster than that; only a hung one gets there.
_BASE_TIMEOUT = 60
_WAV_BYTES_PER_SECOND = 44_100 * 2 * 4
_COMPRESSED_BYTES_PER_SECOND = 320_000 / 8


def timeout_for(path, bytes_per_second=_COMPRESSED_BYTES_PER_SECOND):
    """Seconds an ffmpeg run on `path` may take before it counts as hung."""
    try:
        seconds = Path(path).stat().st_size / bytes_per_second
    except OSError:
        seconds = 0
    return _BASE_TIMEOUT + seconds / 2


def _run(cmd, timeout, cancel=None):
    """Run ffmpeg or ffprobe; CompletedProcess with bytes stdout and stderr.

    A missing tool is a JobError the user can act on ("ffmpeg_missing"),
    one still running after `timeout` seconds is killed ("ffmpeg_timeout"),
    and setting `cancel` kills it within a quarter of a second.
    """
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError:
        raise JobError(
            f"{cmd[0]} was not found on PATH.", code="ffmpeg_missing", tool=cmd[0]
        ) from None
    deadline = time.monotonic() + timeout
    while True:
        try:
            # Called again after a timeout, communicate() loses no output.
            out, err = proc.communicate(timeout=_POLL_SECONDS)
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                _kill(proc)
                raise JobCancelled() from None
            if time.monotonic() > deadline:
                _kill(proc)
                seconds = round(timeout)
                raise EncodingError(
                    f"{cmd[0]} was still running after {seconds} s and was stopped.",
                    code="ffmpeg_timeout",
                    tool=cmd[0],
                    seconds=seconds,
                ) from None


def _kill(proc):
    proc.kill()
    proc.communicate()


def check_format(fmt):
    """Return fmt if it is a supported output format, else raise JobError."""
    if fmt not in OUTPUT_FORMATS:
        options = ", ".join(OUTPUT_FORMATS)
        raise JobError(
            f"Unknown format: '{fmt}'. Options: {options}.",
            code="unknown_format",
            format=str(fmt),
            options=options,
        )
    return fmt


# The page's click (metronome.js clickAt, CLICK_UNITY at 0 dB): a 1320 Hz tone,
# up in 1 ms, down to 1/1000 by 50 ms, cut at 60 ms.
CLICK_LEVEL = 0.36
CLICK_HZ = 1320.0


def shape_of(path):
    """(frames, sample rate, channels) of an audio file."""
    info = sf.info(str(path))
    return info.frames, info.samplerate, info.channels


def click_track(beats, out_wav, frames, rate, channels=2):
    """Write a float32 WAV of `frames` samples with the page's click at each
    beat time (seconds from the file's start); beats outside it are skipped."""
    n = int(0.06 * rate)
    t = np.arange(n) / rate
    rise = 0.001
    decay = np.exp(np.log(0.001) * np.clip(t - rise, 0, 0.049) / 0.049)
    envelope = np.where(t < rise, t / rise, decay)
    tone = (CLICK_LEVEL * envelope * np.sin(2 * np.pi * CLICK_HZ * t)).astype(
        np.float32
    )
    out = np.zeros(frames, dtype=np.float32)
    for beat in beats:
        start = int(round(beat * rate))
        if 0 <= start < frames:
            end = min(frames, start + n)
            out[start:end] += tone[: end - start]
    sf.write(
        str(out_wav), np.repeat(out[:, None], channels, axis=1), rate, subtype="FLOAT"
    )


def mix(stems, out_wav, gains=None):
    """Sum the stems sample by sample, each times its linear gain, into a
    float32 WAV.

    Args:
        stems: Paths of WAV files with the same sample rate, channels and length.
        out_wav: Where to write the float32 mix.
        gains: One linear gain per stem (default 1.0 each).

    Returns:
        (float, list[float]): The absolute peak of the mix (may exceed 1.0),
        and each stem's peak after its gain (what a channel meter shows).
    """
    gains = [1.0] * len(stems) if gains is None else list(gains)
    readers = [sf.SoundFile(str(p)) for p in stems]
    try:
        first = readers[0]
        for r in readers[1:]:
            if (r.samplerate, r.channels, r.frames) != (
                first.samplerate,
                first.channels,
                first.frames,
            ):
                raise EncodingError(
                    "The stems differ in format or length.", code="stems_mismatch"
                )

        peak = 0.0
        stem_peaks = [0.0] * len(readers)
        with sf.SoundFile(
            str(out_wav),
            "w",
            samplerate=first.samplerate,
            channels=first.channels,
            subtype="FLOAT",
        ) as out:
            while True:
                blocks = [r.read(BLOCK_FRAMES, dtype="float32") for r in readers]
                if len(blocks[0]) == 0:
                    break
                scaled = [
                    block * np.float32(g)
                    for block, g in zip(blocks, gains, strict=True)
                ]
                for i, block in enumerate(scaled):
                    stem_peaks[i] = max(stem_peaks[i], float(np.abs(block).max()))
                summed = np.sum(scaled, axis=0, dtype=np.float32)
                peak = max(peak, float(np.abs(summed).max()))
                out.write(summed)
        return peak, stem_peaks
    finally:
        for r in readers:
            r.close()


def pan(path, position):
    """Pan the stereo float32 WAV at `path` in place, as Web Audio's StereoPannerNode
    does a stereo input (equal power; -1 all left, 0 untouched, 1 all right): the
    preview's pan, so an export sounds as heard. A mono file is left as it is."""
    if position == 0:
        return
    tmp = Path(path).with_name(Path(path).stem + "_pan.wav")
    x = (position + 1) * math.pi / 2 if position <= 0 else position * math.pi / 2
    g_left, g_right = math.cos(x), math.sin(x)
    with sf.SoundFile(str(path)) as src:
        if src.channels != 2:
            return
        with sf.SoundFile(
            str(tmp), "w", samplerate=src.samplerate, channels=2, subtype="FLOAT"
        ) as out:
            for block in src.blocks(BLOCK_FRAMES, dtype="float64", always_2d=True):
                left, right = block[:, 0], block[:, 1]
                if position <= 0:
                    panned = np.stack([left + right * g_left, right * g_right], axis=1)
                else:
                    panned = np.stack([left * g_left, right + left * g_right], axis=1)
                out.write(panned.astype(np.float32))
    tmp.replace(path)


def peak(paths):
    """Absolute peak across all the given audio files."""
    result = 0.0
    for p in paths:
        for block in sf.blocks(str(p), blocksize=BLOCK_FRAMES, dtype="float32"):
            result = max(result, float(np.abs(block).max()))
    return result


def to_dbfs(linear):
    """Peak level in dBFS (0 = full scale), or None for silence."""
    return round(20 * math.log10(linear), 1) if linear > 0 else None


def ceiling_for(fmt):
    """The peak a mix is limited to before it is encoded as fmt."""
    return MP3_HEADROOM if fmt == "mp3" else HEADROOM


def gain_for(peak_value):
    """Linear gain that keeps the peak at or below HEADROOM; 1.0 if it already is."""
    if peak_value <= HEADROOM:
        return 1.0
    return HEADROOM / peak_value


# The mix's peak limiter: a few loud peaks no longer turn the whole song down.
# Its gain falls along two cascaded ramps of LIMIT_RAMP seconds before a peak
# (it looks ahead), holds LIMIT_HOLD after it, and comes back the same way;
# it never takes more than LIMIT_MAX_DB, past which the whole song is turned
# down by the rest, as before (a limiter doing more would squash the mix).
LIMIT_RAMP = 0.008
LIMIT_HOLD = 0.060
LIMIT_MAX_DB = 3.0


def _running_min(x, width):
    """min(x[i:i + width]) for i in 0..len(x) - width, in O(n) (van Herk /
    Gil-Werman: prefix and suffix minima of width-sized blocks)."""
    n = len(x) - width + 1
    blocks = -(-len(x) // width)
    padded = np.full(blocks * width, np.inf, dtype=x.dtype)
    padded[: len(x)] = x
    padded = padded.reshape(blocks, width)
    prefix = np.minimum.accumulate(padded, axis=1).ravel()
    suffix = np.minimum.accumulate(padded[:, ::-1], axis=1)[:, ::-1].ravel()
    return np.minimum(suffix[:n], prefix[width - 1 : width - 1 + n])


def _moving_mean(x, width):
    """mean(x[i:i + width]) for i in 0..len(x) - width."""
    sums = np.concatenate(([0.0], np.cumsum(x, dtype=np.float64)))
    return ((sums[width:] - sums[:-width]) / width).astype(np.float32)


def limit(src_wav, dst_wav, peak_value, ceiling=HEADROOM, cancel=None):
    """Write src_wav to dst_wav (float32) with its peaks held at `ceiling`.

    Up to LIMIT_MAX_DB, a look-ahead limiter lowers only the samples around
    each peak; past that, the whole song is first turned down by the rest.
    Processed in blocks, so memory stays flat for long songs; the result is
    the same whatever the block size.

    Args:
        peak_value: src_wav's absolute peak (what mix() returned).
        ceiling: The highest peak allowed (ceiling_for(fmt)).

    Returns:
        float: dst_wav's absolute peak.
    """
    pre = min(1.0, ceiling * 10 ** (LIMIT_MAX_DB / 20) / peak_value)
    with sf.SoundFile(str(src_wav)) as src:
        ramp = max(1, round(LIMIT_RAMP * src.samplerate))
        hold = round(LIMIT_HOLD * src.samplerate)
        # The gain at t depends on the samples in [t - before, t + after).
        before, after = hold + 2 * ramp, 2 * ramp
        result = 0.0
        with sf.SoundFile(
            str(dst_wav),
            "w",
            samplerate=src.samplerate,
            channels=src.channels,
            subtype="FLOAT",
        ) as out:
            for start in range(0, src.frames, BLOCK_FRAMES):
                if cancel is not None and cancel.is_set():
                    raise JobCancelled()
                end = min(start + BLOCK_FRAMES, src.frames)
                first = max(0, start - before)
                src.seek(first)
                block = src.read(
                    min(src.frames, end + after) - first,
                    dtype="float32",
                    always_2d=True,
                )
                block *= np.float32(pre)
                # The gain each sample needs, 1.0 past either end of the song.
                needed = np.ones(end - start + before + after, dtype=np.float32)
                loudest = np.abs(block).max(axis=1)
                with np.errstate(divide="ignore"):
                    fit = np.minimum(1.0, ceiling / loudest).astype(np.float32)
                offset = first - (start - before)
                needed[offset : offset + len(fit)] = fit
                # Held over [s - hold, s + 2 ramp), then two ramps of averages:
                # every average around a peak only mixes gains at or below its own.
                gain = _running_min(needed[2:], hold + 2 * ramp)
                gain = _moving_mean(_moving_mean(gain, ramp), ramp)
                own = needed[before : before + end - start]
                gain = np.minimum(gain[: end - start], own)  # float rounding
                limited = block[start - first : end - first] * gain[:, None]
                result = max(result, float(np.abs(limited).max()))
                out.write(limited)
    return result


def crop(path, start, end):
    """Keep only seconds [start, end) of a WAV, in place (float32).

    Raises:
        JobError: "section_outside" if less than a tenth of a second of the
        file falls in the section.
    """
    info = sf.info(str(path))
    first = max(0, min(info.frames, round(start * info.samplerate)))
    last = max(first, min(info.frames, round(end * info.samplerate)))
    if last - first < info.samplerate / 10:
        raise JobError(
            f"The section {start:.1f}-{end:.1f} s is outside the song.",
            code="section_outside",
            start=round(start, 1),
            end=round(end, 1),
        )
    data, samplerate = sf.read(
        str(path), start=first, stop=last, dtype="float32", always_2d=True
    )
    sf.write(str(path), data, samplerate, subtype="FLOAT")


def section_label(start, end):
    """ "LOOP 1.05-1.32" for 1:05 to 1:32: m.ss, since ":" can't go in a file
    name on Windows."""

    def clock(seconds):
        whole = int(seconds)
        return f"{whole // 60}.{whole % 60:02d}"

    return f"LOOP {clock(start)}-{clock(end)}"


def encode(src_wav, dst, fmt, gain=1.0, cancel=None, variable=False):
    """Encode src_wav once into dst as MP3 (320 kbps), 24-bit PCM WAV or 24-bit FLAC;
    setting `cancel` stops it (JobCancelled). `variable`: MP3 at LAME's best
    variable bitrate (V0) instead, for audio near silence (stem_cache); should
    LAME's variable bitrate fail on it, at 320 kbps after all.

    Returns:
        Path: dst.
    """
    check_format(fmt)
    dst = Path(dst)
    cmd = ["ffmpeg", "-y", "-v", "error", *LOCAL_ONLY, "-i", str(src_wav)]
    if gain != 1.0:
        cmd += ["-af", f"volume={gain:.9f}:precision=float"]
    timeout = timeout_for(src_wav, _WAV_BYTES_PER_SECOND)
    if variable and fmt == "mp3":
        vbr = cmd + ["-codec:a", "libmp3lame", "-q:a", "0", str(dst)]
        result = _run(vbr, timeout, cancel)
        if result.returncode == 0:
            return dst
        # LAME 3.100's V0 aborts on some quiet stems ("Assertion failed:
        # vbrsf[sfb] >= vbrsfmin[sfb]", vbrquantize.c): seen on piano stems of
        # four songs, which then weren't kept at all. Constant 320 kbps codes
        # anything; it only takes more room.
        log.warning(
            "Variable bitrate failed for %s, encoding at 320 kbps: %s",
            dst.name,
            result.stderr.decode("utf-8", "replace").strip()[:200],
        )
    cmd += _FFMPEG_CODEC[fmt] + [str(dst)]
    result = _run(cmd, timeout, cancel)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise EncodingError(
            f"ffmpeg could not encode '{dst.name}': {detail}",
            code="encode_failed",
            file=dst.name,
            detail=detail,
        )
    return dst


def to_float_wav(src, dst, gain=1.0, cancel=None):
    """Decode src (any audio ffmpeg reads) into dst as float32 WAV, times
    `gain`, at its own rate: nothing clipped, nothing resampled."""
    cmd = ["ffmpeg", "-y", "-v", "error", *LOCAL_ONLY, "-i", str(src)]
    if gain != 1.0:
        cmd += ["-af", f"volume={gain:.9f}:precision=float"]
    cmd += ["-codec:a", "pcm_f32le", str(dst)]
    result = _run(cmd, timeout_for(src), cancel)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        name = Path(src).name
        raise EncodingError(
            f"ffmpeg could not read '{name}': {detail}",
            code="decode_failed",
            file=name,
            detail=detail,
        )
    return Path(dst)


def decode(path, samplerate):
    """Decode any audio ffmpeg reads into float32 stereo at `samplerate`.

    Returns:
        np.ndarray: (2, frames), read-only (a view of ffmpeg's output).
    """
    result = _run(
        [
            "ffmpeg", "-v", "error", *LOCAL_ONLY, "-i", str(path),
            "-f", "f32le", "-ac", "2", "-ar", str(samplerate), "-",
        ],
        timeout_for(path),
    )  # fmt: skip
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        name = Path(path).name
        raise EncodingError(
            f"ffmpeg could not read '{name}': {detail}",
            code="decode_failed",
            file=name,
            detail=detail,
        )
    return np.frombuffer(result.stdout, dtype="<f4").reshape(-1, 2).T


def probe_duration(path):
    """Duration in seconds of an audio file, via ffprobe (reads any format
    ffmpeg knows). None if it can't be read or has no audio stream."""
    result = _run(
        [
            "ffprobe", "-v", "error", *LOCAL_ONLY, "-of", "json",
            "-show_entries", "stream=codec_type:format=duration", str(path),
        ],
        PROBE_TIMEOUT,
    )  # fmt: skip
    if result.returncode != 0:
        return None
    try:
        info = json.loads(result.stdout.decode("utf-8", "replace"))
        has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
        duration = float(info["format"]["duration"])
    except (ValueError, KeyError, TypeError):
        return None
    return duration if has_audio and duration > 0 else None
