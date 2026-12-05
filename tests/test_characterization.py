"""Characterization tests: pin what the job pipeline does today, before refactoring it.

These tests describe current behavior, bugs included. When a refactor changes a
pinned behavior on purpose, update the test in the same commit and say why.

Only the YouTube download and the Socket.IO emit are faked; Demucs, the numpy
mixing, ffmpeg and the ZIP step run for real on a synthetic song generated here.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from stem_remover import jobstore, models, paths, pipeline, server, sources, stems
from stem_remover.errors import DownloadError, JobCancelled
from stem_remover.stem_separator import StemSeparator

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not on PATH"),
]

SAMPLE_RATE = 44_100
DURATION_S = 12.0
TITLE = "Synthetic Song"
BROKEN_TITLE = "Broken Song"
GOOD_LINK = "https://youtu.be/good"
CORRUPT_LINK = "https://youtu.be/corrupt"  # downloads a file Demucs can't decode
UNAVAILABLE_LINK = "https://youtu.be/unavailable"  # the download itself fails
UNICODE_LINK = "https://youtu.be/unicode"
UNICODE_TITLE = "Canción ♪ 夜"  # ♪ and 夜 are not in cp1252


DEMUCS_6S_STEMS = {"bass", "drums", "guitar", "other", "piano", "vocals"}


def _synthesize_song(path: Path) -> None:
    """Write a deterministic 12 s stereo WAV with kick, hi-hat, bass and a chord pad."""
    rng = np.random.default_rng(seed=0)
    t = np.arange(int(SAMPLE_RATE * DURATION_S)) / SAMPLE_RATE
    beat = 0.5  # 120 bpm
    since_beat = t % beat

    kick = np.sin(2 * np.pi * 55 * since_beat) * np.exp(-since_beat * 18)
    since_offbeat = (t + beat / 2) % beat
    hihat = rng.standard_normal(t.size) * np.exp(-since_offbeat * 60) * 0.3
    bass_freq = np.where((t // 2) % 2 == 0, 55.0, 73.4)  # A1 / D2, two bars each
    bass = np.sign(np.sin(2 * np.pi * bass_freq * t)) * 0.25
    pad = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 277.2, 329.6)) * 0.12

    left = 0.5 * kick + hihat + bass + pad
    right = 0.5 * kick + 0.6 * hihat + bass + 0.8 * pad
    stereo = np.stack([left, right], axis=1)
    stereo *= 0.8 / np.abs(stereo).max()

    pcm = (stereo * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())


@pytest.fixture(scope="module")
def song(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("fixtures") / f"{TITLE}.wav"
    _synthesize_song(path)
    return path


@dataclass
class JobRun:
    job: dict
    job_dir: Path
    events: list
    downloads: list


@pytest.fixture
def run_job(song, tmp_path, monkeypatch):
    """Run process_job synchronously, as the server's worker thread would."""

    class FakeDownloader:
        def __init__(self):
            self.ydl_opts = {"outtmpl": "unset"}

        def probe(self, link):
            if link == UNAVAILABLE_LINK:
                raise DownloadError(
                    "ERROR: Video unavailable",
                    code="download_failed",
                    url=link,
                    detail="ERROR: Video unavailable",
                )
            return {"title": link, "duration": DURATION_S}

        def download(self, link, stop=None):
            downloads.append(link)
            if link == UNAVAILABLE_LINK:
                raise DownloadError(
                    "ERROR: Video unavailable",
                    code="download_failed",
                    url=link,
                    detail="ERROR: Video unavailable",
                )
            dest_dir = Path(self.ydl_opts["outtmpl"]).parent
            if link == CORRUPT_LINK:
                dest = dest_dir / f"{BROKEN_TITLE}.wav"
                dest.write_bytes(b"this is not audio")
                return dest
            if link == UNICODE_LINK:
                return Path(shutil.copy(song, dest_dir / f"{UNICODE_TITLE}.wav"))
            return Path(shutil.copy(song, dest_dir / song.name))

    events = []
    downloads = []
    work = tmp_path / "work"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(work))
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(sources, "YtDownloader", FakeDownloader)
    monkeypatch.setattr(jobstore, "jobs", {})
    monkeypatch.setattr(
        server.socketio, "emit", lambda name, data, **kw: events.append(data)
    )

    def _run(
        mode,
        exclude=(),
        links=(GOOD_LINK,),
        fmt="mp3",
        local_files=(),
        gains=None,
        semitones=0,
        tempo=100,
        model=models.DEMUCS,
    ):
        """local_files: (title, bytes or None for the synthetic song), stored
        in the job's uploads folder as the upload endpoint would."""
        job_id = "test-job"
        jobstore.jobs[job_id] = {"status": "pending"}
        job_sources = [sources.YouTubeSource(link) for link in links]
        uploads = work / job_id / "uploads"
        for i, (title, content) in enumerate(local_files, 1):
            uploads.mkdir(parents=True, exist_ok=True)
            path = uploads / f"{i:02d}.wav"
            if content is None:
                shutil.copy(song, path)
            else:
                path.write_bytes(content)
            job_sources.append(sources.LocalFileSource(path, title))
        plan = None
        if mode == "mix":
            plan = stems.MixPlan.build(exclude, gains)
        server.process_job(
            job_id, job_sources, mode, plan, fmt, semitones, tempo, model
        )
        assert not any(cwd.iterdir()), "the pipeline must not write to the CWD"
        return JobRun(jobstore.jobs[job_id], work / job_id, events, downloads)

    return _run


def _probe(data: bytes, tmp_path: Path) -> dict:
    """Return sample rate, channels, codec and duration of an audio file's bytes."""
    path = tmp_path / "probe.bin"
    path.write_bytes(data)
    out = subprocess.run(
        [
            "ffprobe", "-v", "error", "-of", "json",
            "-show_entries", "stream=codec_name,sample_rate,channels:format=duration",
            str(path),
        ],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    info = json.loads(out.stdout)
    stream = info["streams"][0]
    return {
        "codec": stream["codec_name"],
        "sample_rate": int(stream["sample_rate"]),
        "channels": stream["channels"],
        "duration": float(info["format"]["duration"]),
    }


def test_remove_mode_returns_one_mp3_without_the_instrument(run_job, tmp_path):
    run = run_job("mix", ["guitar"])
    job, job_dir, events = run.job, run.job_dir, run.events

    assert job["status"] == "completed"
    assert events[-1]["stage"] == "complete"
    assert events[-1]["progress"] == 100

    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [f"{TITLE} NO GUITAR.mp3"]
        audio = _probe(zf.read(f"{TITLE} NO GUITAR.mp3"), tmp_path)

    assert audio["codec"] == "mp3"
    assert audio["sample_rate"] == SAMPLE_RATE
    assert audio["channels"] == 2
    assert audio["duration"] == pytest.approx(DURATION_S, abs=0.1)

    # T6 deletes the download and the float32 stems; T11 keeps only the ZIP.
    assert [p.name for p in job_dir.iterdir()] == ["result.zip"]


def test_wav_output_is_24_bit_and_sample_exact(run_job, tmp_path):
    job = run_job("mix", ["vocals"], fmt="wav").job

    assert job["status"] == "completed", job.get("songs")
    name = f"{TITLE} NO VOCALS.wav"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [name]
        (tmp_path / name).write_bytes(zf.read(name))

    info = sf.info(str(tmp_path / name))
    assert info.subtype == "PCM_24"
    assert info.samplerate == SAMPLE_RATE
    assert info.channels == 2
    assert info.frames == int(SAMPLE_RATE * DURATION_S)  # no MP3 padding


def test_flac_output_is_24_bit_and_full_length(run_job, tmp_path):
    job = run_job("mix", ["vocals"], fmt="flac").job

    name = f"{TITLE} NO VOCALS.flac"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [name]
        (tmp_path / name).write_bytes(zf.read(name))
    info = sf.info(str(tmp_path / name))
    assert (info.format, info.subtype) == ("FLAC", "PCM_24")
    assert info.duration == pytest.approx(DURATION_S, abs=0.1)


def test_separate_mode_returns_all_six_stems(run_job, tmp_path):
    job = run_job("stems").job

    assert job["status"] == "completed"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        names = sorted(zf.namelist())
        assert names == sorted(f"{TITLE}/{stem}.mp3" for stem in DEMUCS_6S_STEMS)
        # MP3 doesn't deflate: storing saves seconds per ZIP.
        assert {i.compress_type for i in zf.infolist()} == {zipfile.ZIP_STORED}
        for name in names:
            audio = _probe(zf.read(name), tmp_path)
            assert audio["sample_rate"] == SAMPLE_RATE
            assert audio["channels"] == 2
            assert audio["duration"] == pytest.approx(DURATION_S, abs=0.1)


def test_transposed_mix_is_named_after_the_shift_and_keeps_its_length(
    run_job, tmp_path
):
    job = run_job("mix", [], fmt="wav", semitones=2).job

    assert job["status"] == "completed", job.get("songs")
    name = f"{TITLE} PITCH +2.wav"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [name]
        (tmp_path / name).write_bytes(zf.read(name))
    assert sf.info(str(tmp_path / name)).frames == int(SAMPLE_RATE * DURATION_S)


def test_a_slower_mix_is_longer_and_named_after_its_tempo(run_job, tmp_path):
    job = run_job("mix", ["vocals"], fmt="wav", semitones=-1, tempo=80).job

    assert job["status"] == "completed", job.get("songs")
    name = f"{TITLE} NO VOCALS PITCH -1 TEMPO 80%.wav"
    assert job["zip_name"] == f"{TITLE} NO VOCALS PITCH -1 TEMPO 80%.zip"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [name]
        (tmp_path / name).write_bytes(zf.read(name))
    assert sf.info(str(tmp_path / name)).frames == round(
        SAMPLE_RATE * DURATION_S * 100 / 80
    )


def test_transposed_stems_go_in_a_folder_named_after_the_shift(run_job):
    job = run_job("stems", semitones=-3).job

    assert job["status"] == "completed", job.get("songs")
    assert job["zip_name"] == f"{TITLE} STEMS PITCH -3.zip"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert sorted(zf.namelist()) == sorted(
            f"{TITLE} PITCH -3/{stem}.mp3" for stem in DEMUCS_6S_STEMS
        )


def _wav_from_zip(job, name, tmp_path):
    with zipfile.ZipFile(job["zip_path"]) as zf:
        (tmp_path / name).write_bytes(zf.read(name))
    return sf.read(str(tmp_path / name), dtype="float32")[0]


def test_a_song_separated_before_skips_download_and_demucs(
    run_job, tmp_path, monkeypatch
):
    first = run_job("mix", ["vocals"], fmt="wav")
    mix = _wav_from_zip(first.job, f"{TITLE} NO VOCALS.wav", tmp_path)

    def no_demucs(self, audio, cancel=None, progress=None):
        raise AssertionError("Demucs ran again")

    monkeypatch.setattr(StemSeparator, "separate_file", no_demucs)
    again = run_job("mix", ["vocals"], fmt="wav", semitones=2)

    assert again.job["status"] == "completed", again.job.get("songs")
    assert again.downloads == [GOOD_LINK]  # only the first job downloaded
    assert any(e["code"] == "cached" for e in again.events)
    assert again.events[-1]["previews"] == [
        sources.stem_cache.key_for_url(GOOD_LINK, models.DEMUCS)
    ]
    cached = run_job("mix", ["vocals"], fmt="wav")
    noise = _wav_from_zip(cached.job, f"{TITLE} NO VOCALS.wav", tmp_path) - mix
    snr = 10 * np.log10(np.mean(mix**2) / np.mean(noise**2))
    assert snr > 25  # MP3 320 coding noise (28.8 dB on this synthetic song)


def test_an_uploaded_file_is_recognized_by_its_bytes(run_job, monkeypatch):
    run_job("stems", links=[], local_files=[("First Name", None)])

    def no_demucs(self, audio, cancel=None, progress=None):
        raise AssertionError("Demucs ran again")

    monkeypatch.setattr(StemSeparator, "separate_file", no_demucs)
    job = run_job("stems", links=[], local_files=[("Second Name", None)]).job

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert {Path(n).parent.name for n in zf.namelist()} == {"Second Name"}


def test_failed_songs_do_not_stop_the_others(run_job):
    run = run_job("mix", ["guitar"], links=[GOOD_LINK, CORRUPT_LINK, UNAVAILABLE_LINK])
    job = run.job

    assert job["status"] == "completed"
    assert [s["status"] for s in job["songs"]] == ["done", "error", "error"]
    assert job["songs"][1]["error"]["code"] == "separation_failed"
    assert job["songs"][1]["error"]["params"]["model"] == "Demucs"
    assert "Video unavailable" in job["songs"][2]["error"]["params"]["detail"]

    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [f"{TITLE} NO GUITAR.mp3"]
    assert job["zip_name"] == f"{TITLE} NO GUITAR.zip"

    final = run.events[-1]
    assert final["stage"] == "complete"
    assert final["code"] == "done_partial"
    assert (final["params"]["done"], final["params"]["total"]) == (1, 3)
    assert [f["title"] for f in final["params"]["failed"]][0] == BROKEN_TITLE
    assert final["params"]["failed"][0]["code"] == "separation_failed"


def test_job_fails_when_every_song_fails(run_job):
    run = run_job("stems", links=[CORRUPT_LINK, UNAVAILABLE_LINK])

    assert run.job["status"] == "error"
    assert "zip_path" not in run.job
    assert run.job["error"]["code"] == "all_failed"
    assert len(run.job["error"]["params"]["failed"]) == 2
    assert run.events[-1]["stage"] == "error"
    assert not run.job_dir.exists()  # nothing to download: files are deleted


def test_titles_outside_cp1252_survive_demucs(run_job, monkeypatch):
    """Demucs runs as a child process and prints the track name. Without UTF-8
    forced, Windows encodes its piped output as cp1252."""
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    monkeypatch.delenv("PYTHONIOENCODING", raising=False)

    job = run_job("mix", ["guitar"], links=[UNICODE_LINK]).job

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [f"{UNICODE_TITLE} NO GUITAR.mp3"]


def test_demucs_is_found_without_an_activated_venv(run_job, monkeypatch):
    """Launching .venv/Scripts/stem-remover directly leaves the venv's Scripts
    folder off PATH, so a bare "demucs" command is not found."""
    scripts_dir = Path(sys.executable).parent
    path = os.pathsep.join(
        p for p in os.environ["PATH"].split(os.pathsep) if Path(p) != scripts_dir
    )
    monkeypatch.setenv("PATH", path)

    job = run_job("mix", ["guitar"]).job

    assert job["status"] == "completed", job.get("songs")


def test_cancel_during_download_stops_before_demucs(run_job, monkeypatch):
    original = sources.YtDownloader.download

    def download_then_cancel(self, link, stop=None):
        path = original(self, link, stop)
        jobstore.jobs["test-job"]["cancel"].set()  # the user clicks "Cancelar"
        return path

    monkeypatch.setattr(sources.YtDownloader, "download", download_then_cancel)

    run = run_job("mix", ["guitar"], links=[GOOD_LINK, GOOD_LINK])

    assert run.job["status"] == "cancelled"
    assert "zip_path" not in run.job
    assert run.downloads == [GOOD_LINK]
    assert run.events[-1]["stage"] == "cancelled"
    assert not run.job_dir.exists()


def test_cancel_kills_a_running_demucs(song, tmp_path):
    cancel = threading.Event()
    separator = StemSeparator(out_path=tmp_path, model=models.DEMUCS)
    threading.Timer(1.0, cancel.set).start()

    start = time.monotonic()
    with pytest.raises(JobCancelled):
        separator.separate_file(song, cancel)

    # Demucs alone takes ~6 s on this song; being killed takes about a second.
    assert time.monotonic() - start < 4


def test_local_files_with_the_same_title_do_not_overwrite_each_other(run_job):
    """T14 (no network): uploaded files go through the same pipeline, and
    repeated titles get "(2)" instead of overwriting each other (was C13)."""
    title = "Mi Canción ♪"

    run = run_job("mix", ["guitar"], links=[], local_files=[(title, None)] * 2)

    assert run.job["status"] == "completed", run.job.get("songs")
    with zipfile.ZipFile(run.job["zip_path"]) as zf:
        assert sorted(zf.namelist()) == [
            f"{title} (2) NO GUITAR.mp3",
            f"{title} NO GUITAR.mp3",
        ]
    assert re.fullmatch(
        r"stem_remover \d{4}-\d\d-\d\d \d\d\.\d\d\.zip", run.job["zip_name"]
    )
    assert [p.name for p in run.job_dir.iterdir()] == ["result.zip"]


def test_unreadable_local_file_fails_alone(run_job):
    run = run_job(
        "stems",
        links=[],
        local_files=[("Good", None), ("Broken", b"this is not audio")],
    )

    assert run.job["status"] == "completed"
    assert [s["status"] for s in run.job["songs"]] == ["done", "error"]
    assert run.job["songs"][1]["error"]["code"] == "unreadable_audio"
    assert run.job["songs"][1]["error"]["params"] == {"title": "Broken"}
    assert [p.name for p in run.job_dir.iterdir()] == ["result.zip"]  # uploads too


@pytest.mark.parametrize(
    ("exclude", "gains", "suffix"),
    [
        (["guitar", "bass"], None, "NO BASS+GUITAR"),
        (["drums", "bass", "guitar", "piano", "other"], None, "SOLO VOCALS"),
        ([], {"vocals": -6, "drums": 3}, "REMIX"),
    ],
)
def test_mixer_plans_name_their_results(run_job, exclude, gains, suffix):
    """Multi-mute, solo and faders (all through MixPlan) on real Demucs output."""
    job = run_job("mix", exclude, gains=gains).job

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [f"{TITLE} {suffix}.mp3"]


def test_levels_report_measured_peaks_per_stem(run_job):
    run = run_job("mix", ["guitar"])

    [event] = [e for e in run.events if e["stage"] == "levels"]
    levels = event["levels"]
    assert sorted(levels["stems"]) == sorted(
        ["vocals", "drums", "bass", "piano", "other"]
    )
    assert all(v is None or -120 < v <= 0 for v in levels["stems"].values())
    assert levels["master"] is not None and levels["master"] <= 0  # never clips


def test_bs_roformer_downloads_its_weights_once_and_caches_its_own_stems(
    run_job, song, monkeypatch
):
    """The model choice reaches the separator, the weights are fetched only
    when a song is really separated, and each model has its own cached stems.
    Both models are faked: this checks the wiring, not the networks."""
    separated = []
    downloads = []
    ready = {"value": False}

    def fake_separate(self, audio, cancel=None, progress=None):
        separated.append(self.model)
        stems_dir = self._stems_dir(Path(audio))
        stems_dir.mkdir(parents=True)
        data, sr = sf.read(str(song), dtype="float32")
        for stem in stems.STEMS:
            sf.write(str(stems_dir / f"{stem}.wav"), data / 6, sr, subtype="FLOAT")
        return stems_dir

    def fake_ensure(progress=None, cancel=None):
        downloads.append(True)
        progress(50, 100)
        progress(100, 100)
        ready["value"] = True

    monkeypatch.setattr(StemSeparator, "separate_file", fake_separate)
    monkeypatch.setattr(pipeline.roformer_weights, "ensure", fake_ensure)
    monkeypatch.setattr(pipeline.roformer_weights, "is_ready", lambda: ready["value"])

    runs = []
    for model in (models.ROFORMER, models.ROFORMER, models.DEMUCS):
        run = run_job("mix", ["vocals"], model=model)
        assert run.job["status"] == "completed", run.job.get("songs")
        # The fixture's events accumulate across runs: copy this run's now.
        runs.append(
            ([(e["code"], e["params"]) for e in run.events], run.events[-1]["previews"])
        )
        run.events.clear()
    (first, _), (again, again_previews), (_, demucs_previews) = runs

    assert separated == [models.ROFORMER, models.DEMUCS]  # the second hit the cache
    assert downloads == [True]
    assert ("downloading_model", {"percent": 50, "model": "BS-RoFormer"}) in first
    assert any(code == "cached" for code, _ in again)
    assert again_previews == [
        sources.stem_cache.key_for_url(GOOD_LINK, models.ROFORMER)
    ]
    assert demucs_previews == [sources.stem_cache.key_for_url(GOOD_LINK, models.DEMUCS)]


def test_a_cached_job_never_downloads_the_weights(run_job, monkeypatch):
    def no_download(progress=None, cancel=None):
        raise AssertionError("downloaded the weights")

    monkeypatch.setattr(pipeline.roformer_weights, "ensure", no_download)
    monkeypatch.setattr(pipeline.roformer_weights, "is_ready", lambda: False)
    key = sources.stem_cache.key_for_url(GOOD_LINK, models.ROFORMER)
    # Pretend BS-RoFormer separated the song before (on another run of the app).
    first = run_job("mix", ["vocals"])  # Demucs, to have stems to copy
    demucs_key = sources.stem_cache.key_for_url(GOOD_LINK, models.DEMUCS)
    shutil.copytree(
        sources.stem_cache.root() / demucs_key, sources.stem_cache.root() / key
    )

    job = run_job("mix", ["vocals"], model=models.ROFORMER).job

    assert first.job["status"] == "completed"
    assert job["status"] == "completed", job.get("songs")
