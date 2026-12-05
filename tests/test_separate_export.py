"""The two-step flow: /api/separate fills the stem cache, /api/export mixes
cached songs, each with its own settings.

Separation is faked (each stem is the song over six), so no model runs;
everything else is real: uploads, ffprobe, the stem cache, Rubber Band,
the mix and ffmpeg.
"""

import io
import json
import threading
import zipfile
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from stem_remover import jobstore, limits, paths, pipeline, server, sources, stem_cache
from stem_remover.errors import UNEXPECTED, DownloadError, JobCancelled, SeparationError
from stem_remover.stem_separator import StemSeparator
from stem_remover.stems import STEMS, MixPlan

SR = 44_100


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    monkeypatch.setattr(jobstore, "jobs", {})
    return tmp_path / "work"


@pytest.fixture
def events(monkeypatch):
    sent = []
    monkeypatch.setattr(
        server.socketio, "emit", lambda name, data, **kw: sent.append(data)
    )
    return sent


@pytest.fixture
def separations(monkeypatch):
    """Fake the model: each stem is the song over six. Records each call."""
    calls = []

    def fake_separate(self, audio, cancel=None, progress=None):
        calls.append(Path(audio).name)
        for fraction in (0.0, 0.5, 0.5, 1.0):  # a repeated percent is sent once
            progress(fraction)
        stems_dir = self._stems_dir(Path(audio))
        stems_dir.mkdir(parents=True)
        data, sr = sf.read(str(audio), dtype="float32", always_2d=True)
        for stem in STEMS:
            sf.write(str(stems_dir / f"{stem}.wav"), data / 6, sr, subtype="FLOAT")
        return stems_dir

    monkeypatch.setattr(StemSeparator, "separate_file", fake_separate)
    return calls


def _wav(seed):
    rng = np.random.default_rng(seed)
    buffer = io.BytesIO()
    sf.write(buffer, rng.uniform(-0.3, 0.3, (SR * 2, 2)), SR, format="WAV")
    return buffer.getvalue()


def _run(client, path, **kwargs):
    """POST and wait for the job: (response, job)."""
    response = client.post(path, **kwargs)
    assert response.status_code == 200, response.get_json()
    job_id = response.get_json()["job_id"]
    jobstore.jobs[job_id]["future"].result(timeout=120)
    return response, jobstore.jobs[job_id]


def _separate(client, *titles):
    data = {
        "options": "{}",
        "files": [
            (io.BytesIO(_wav(i)), f"{title}.wav") for i, title in enumerate(titles)
        ],
    }
    return _run(client, "/api/separate", data=data, content_type="multipart/form-data")


def test_separate_caches_every_song_and_exports_nothing(
    client, work, events, separations
):
    _, job = _separate(client, "Alpha", "Beta")

    assert job["status"] == "completed", job.get("songs")
    assert separations == ["01.wav", "02.wav"]
    final = events[-1]
    assert final["code"] == "separated_all"
    assert final["params"] == {"done": 2, "total": 2, "failed": []}
    songs = final["songs"]
    assert [(s["status"], s["title"], s["model"]) for s in songs] == [
        ("done", "Alpha", "htdemucs_6s"),
        ("done", "Beta", "htdemucs_6s"),
    ]
    for song in songs:
        assert stem_cache.has(song["key"], stem_cache.ORIGINAL)
    assert "zip_path" not in job
    # The model's own progress shows within the song, once per percent.
    percents = [e["params"]["percent"] for e in events if "percent" in e["params"]]
    assert percents == [0, 50, 100, 0, 50, 100]
    first = [
        e for e in events if e["params"].get("idx") == 1 and "percent" in e["params"]
    ]
    assert [e["progress"] for e in first] == [0, 25, 50]  # song 1 of 2: half the stage
    # Nothing to download: no job folder is left behind.
    assert [p.name for p in work.iterdir()] == ["stems"]


def test_a_song_separated_before_is_not_separated_again(
    client, work, events, separations
):
    _separate(client, "Alpha")
    _, job = _separate(client, "Alpha again")  # same bytes as "Alpha"

    assert separations == ["01.wav"]
    assert any(e["code"] == "cached" for e in events)
    assert job["songs"][0]["status"] == "done"


def test_each_song_is_exported_with_its_own_settings(client, work, separations):
    _, separated = _separate(client, "Alpha", "Beta")
    alpha, beta = (s["key"] for s in separated["songs"])

    response, job = _run(
        client,
        "/api/export",
        json={
            "songs": [
                {"key": alpha, "exclude": ["vocals"]},
                {"key": beta, "exclude": [s for s in STEMS if s != "guitar"],
                 "semitones": -2},
            ],
            "format": "wav",
        },
    )  # fmt: skip

    assert job["status"] == "completed", job.get("songs")
    assert separations == ["01.wav", "02.wav"]  # nothing separated again
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert sorted(zf.namelist()) == [
            "Alpha NO VOCALS.wav",
            "Beta SOLO GUITAR PITCH -2.wav",
        ]
    assert job["zip_name"].startswith("stem_remover ")


def test_one_song_exports_under_its_own_name(client, work, separations):
    _, separated = _separate(client, "Alpha")

    _, job = _run(
        client,
        "/api/export",
        json={"songs": [{"key": separated["songs"][0]["key"]}], "mode": "stems"},
    )

    assert job["zip_name"] == "Alpha STEMS.zip"


def test_a_song_gone_from_the_cache_fails_alone(client, work, events, separations):
    _, separated = _separate(client, "Alpha")
    gone = "f" + "0" * 64

    _, job = _run(
        client,
        "/api/export",
        json={"songs": [{"key": gone}, {"key": separated["songs"][0]["key"]}]},
    )

    assert job["status"] == "completed"
    assert [s["status"] for s in job["songs"]] == ["error", "done"]
    assert job["songs"][0]["error"]["code"] == "not_cached"
    assert events[-1]["code"] == "done_partial"
    # The page marks each song by its own outcome, in the order sent.
    assert [s["status"] for s in events[-1]["songs"]] == ["error", "done"]
    assert events[-1]["songs"][0]["code"] == "not_cached"


def test_an_invalid_plan_names_its_song(client, work):
    key = "f" + "1" * 64
    response = client.post(
        "/api/export",
        json={"songs": [{"key": key}, {"key": key, "exclude": list(STEMS)}]},
    )

    assert response.status_code == 400
    body = response.get_json()
    assert body["code"] == "all_muted"
    assert body["params"] == {"song": 2}
    assert jobstore.jobs == {}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"songs": []}, "invalid_field"),
        ({"songs": [{"key": "../../etc"}]}, "invalid_field"),
        ({"songs": [{"key": "f" + "1" * 64}] * 21}, "too_many_songs"),
    ],
)
def test_bad_exports_are_refused(client, work, body, code):
    response = client.post("/api/export", json=body)

    assert response.status_code == 400
    assert response.get_json()["code"] == code


def test_the_library_lists_what_was_separated(client, work, separations):
    _separate(client, "Alpha", "Beta")

    songs = client.get("/api/library").get_json()["songs"]

    assert sorted(s["title"] for s in songs) == ["Alpha", "Beta"]
    assert {s["model"] for s in songs} == {"htdemucs_6s"}
    assert all(stem_cache.is_key(s["key"]) for s in songs)


def test_a_skipped_song_stops_alone(client, work, events, separations, monkeypatch):
    """Skipping the song under way kills its model; skipping one not started
    means it never starts. The others are separated as usual."""
    separate = StemSeparator.separate_file

    def skip_while_running(self, audio, cancel=None, progress=None):
        if Path(audio).name == "01.wav":
            (job_id,) = jobstore.jobs
            assert client.post(f"/api/skip/{job_id}/1").status_code == 200
            assert client.post(f"/api/skip/{job_id}/3").status_code == 200
            assert cancel.is_set()  # what the real separator polls
            raise JobCancelled()
        return separate(self, audio, cancel, progress)

    monkeypatch.setattr(StemSeparator, "separate_file", skip_while_running)
    _, job = _separate(client, "Alpha", "Beta", "Gamma")

    assert job["status"] == "completed"
    assert separations == ["02.wav"]
    final = events[-1]
    assert final["params"] == {"done": 1, "total": 3, "failed": []}
    assert [s["status"] for s in final["songs"]] == ["skipped", "done", "skipped"]
    skipped = [e["params"]["idx"] for e in events if e["code"] == "skipped"]
    assert skipped == [1, 3]


def test_skip_needs_a_running_separation_and_a_song_in_it(client, work, separations):
    assert client.post("/api/skip/nope/1").status_code == 404
    _, job = _separate(client, "Alpha")
    (job_id,) = jobstore.jobs

    response = client.post(f"/api/skip/{job_id}/1")
    assert response.status_code == 409  # already completed
    assert response.get_json()["code"] == "job_already"

    job["status"] = "running"
    response = client.post(f"/api/skip/{job_id}/2")
    assert response.status_code == 404
    assert response.get_json()["code"] == "song_not_found"


def test_songs_are_separated_in_the_order_sent(client, work, events, separations):
    data = {
        "options": '{"order": ["file", "file"]}',
        "files": [(io.BytesIO(_wav(i)), f"{t}.wav") for i, t in enumerate("AB")],
    }
    _run(client, "/api/separate", data=data, content_type="multipart/form-data")

    assert [s["title"] for s in events[-1]["songs"]] == ["A", "B"]


def test_links_and_files_take_turns_as_ordered():
    links, files = ["l1", "l2"], ["f1"]

    assert server._in_order(links, files, None) == ["l1", "l2", "f1"]
    assert server._in_order(links, files, ["file", "link", "link"]) == [
        "f1",
        "l1",
        "l2",
    ]


def test_an_order_that_does_not_match_is_refused(client, work):
    data = {
        "options": '{"order": ["link"]}',
        "files": [(io.BytesIO(_wav(0)), "A.wav")],
    }
    response = client.post(
        "/api/separate", data=data, content_type="multipart/form-data"
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == "order_mismatch"
    assert jobstore.jobs == {}


def test_cancelling_a_separation_stops_every_song(
    client, work, events, separations, monkeypatch
):
    """Cancel is not skip: the song under way stops, and so do the ones after it."""
    separate = StemSeparator.separate_file

    def cancel_while_running(self, audio, cancel=None, progress=None):
        if Path(audio).name == "01.wav":
            (job_id,) = jobstore.jobs
            assert client.post(f"/api/cancel/{job_id}").status_code == 200
            assert cancel.is_set()
            raise JobCancelled()
        return separate(self, audio, cancel, progress)

    monkeypatch.setattr(StemSeparator, "separate_file", cancel_while_running)
    _, job = _separate(client, "Alpha", "Beta")
    (job_id,) = jobstore.jobs

    assert job["status"] == "cancelled"
    assert separations == []  # Beta never started
    assert events[-1]["stage"] == "cancelled"
    assert not paths.job_dir(job_id).exists()


def test_a_separation_where_every_song_fails_names_each_failure(
    client, work, events, monkeypatch
):
    def fail(self, audio, cancel=None, progress=None):
        raise SeparationError(
            f"Demucs failed on {Path(audio).name}", code="separation_failed"
        )

    monkeypatch.setattr(StemSeparator, "separate_file", fail)
    _, job = _separate(client, "Alpha", "Beta")

    assert job["status"] == "error"
    final = events[-1]
    assert final["stage"] == "error"
    assert final["code"] == "all_failed"
    failed = final["params"]["failed"]
    assert [f["title"] for f in failed] == ["Alpha", "Beta"]
    assert {f["code"] for f in failed} == {"separation_failed"}


def test_stems_that_cannot_be_stored_say_why(
    client, work, events, separations, monkeypatch
):
    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied", "/home/someone/secret")

    monkeypatch.setattr(stem_cache, "store", refuse)
    _, job = _separate(client, "Alpha")

    (song,) = job["songs"]
    assert song["status"] == "error"
    assert song["error"]["code"] == "cache_failed"  # not "no disk space"
    assert song["error"]["params"] == {"reason": "Permission denied"}
    assert "secret" not in str(events)
    assert not list(work.rglob("*.wav"))  # its stems went too


def test_stems_that_do_not_fit_say_the_disk_is_full(
    client, work, separations, monkeypatch
):
    monkeypatch.setattr(stem_cache, "store", lambda *args, **kwargs: False)
    _, job = _separate(client, "Alpha")

    assert job["songs"][0]["error"]["code"] == "no_disk_space"


def test_a_separation_over_the_job_limit_fails_before_separating(
    client, work, events, separations, monkeypatch
):
    monkeypatch.setattr(limits, "MAX_JOB_SECONDS", 3)  # two 2-second songs: 4 s
    _, job = _separate(client, "Alpha", "Beta")
    (job_id,) = jobstore.jobs

    assert job["status"] == "error"
    assert job["error"]["code"] == "job_too_long"
    assert events[-1]["code"] == "job_too_long"
    assert separations == []
    assert not paths.job_dir(job_id).exists()


def test_a_song_over_the_song_limit_fails_alone_before_separating(
    client, work, events, separations, monkeypatch
):
    longer = io.BytesIO()
    noise = np.random.default_rng(9).uniform(-0.3, 0.3, (SR * 4, 2))
    sf.write(longer, noise, SR, format="WAV")
    longer.seek(0)
    monkeypatch.setattr(limits, "MAX_SONG_SECONDS", 3)  # Alpha lasts 2 s, Beta 4 s
    data = {
        "options": "{}",
        "files": [(io.BytesIO(_wav(0)), "Alpha.wav"), (longer, "Beta.wav")],
    }
    _, job = _run(
        client, "/api/separate", data=data, content_type="multipart/form-data"
    )

    assert job["status"] == "completed"
    assert [s["status"] for s in job["songs"]] == ["done", "error"]
    assert job["songs"][1]["error"]["code"] == "song_too_long"
    assert separations == ["01.wav"]


def test_an_export_that_would_not_fit_fails_before_exporting(
    client, work, events, separations, monkeypatch
):
    _, separated = _separate(client, "Alpha")
    monkeypatch.setattr(limits, "free_disk_bytes", lambda path: 100 << 20)

    _, job = _run(
        client,
        "/api/export",
        json={"songs": [{"key": separated["songs"][0]["key"]}], "format": "wav"},
    )

    assert job["status"] == "error"
    assert job["error"]["code"] == "disk_full"
    assert events[-1]["code"] == "disk_full"
    assert "zip_path" not in job


def test_a_job_in_an_unknown_format_fails_before_reading_its_songs(work, events):
    class Untouchable:
        label = "never read"

        def __getattr__(self, name):
            raise AssertionError(f"the song was used: {name}")

    jobstore.jobs["fmt"] = {"status": "pending"}
    plan = MixPlan.build(["guitar"], None)
    pipeline.process_job("fmt", [Untouchable()], "mix", plan, "ogg")
    job = jobstore.jobs["fmt"]

    assert job["status"] == "error"
    assert job["error"]["code"] == "unknown_format"
    assert job["error"]["params"]["format"] == "ogg"


def test_an_unexpected_separation_failure_hides_its_details(
    client, work, events, separations, monkeypatch
):
    def boom(*args, **kwargs):
        raise RuntimeError(r"boom at C:\Users\someone\secret")

    monkeypatch.setattr(pipeline, "_preflight", boom)
    _, job = _separate(client, "Alpha")
    (job_id,) = jobstore.jobs

    assert job["status"] == "error"
    assert job["error"] == UNEXPECTED
    assert events[-1]["code"] == "unexpected"
    assert "secret" not in str(events[-1])
    assert not paths.job_dir(job_id).exists()


def test_only_the_loop_section_is_exported(client, work, separations):
    """The preview's loop, in seconds of the original song: at 50% tempo the
    0.5 s from 0.5 to 1.0 last a second, and the name says which part."""
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]

    _, job = _run(
        client,
        "/api/export",
        json={
            "songs": [{"key": key, "tempo": 50, "section": [0.5, 1.0]}],
            "format": "wav",
        },
    )

    assert job["status"] == "completed", job.get("songs")
    name = "Alpha NO VOCALS TEMPO 50% LOOP 0.00-0.01.wav"
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [name]
        info = sf.info(io.BytesIO(zf.read(name)))
    assert info.frames == SR  # 0.5 s at half speed
    # The whole slowed-down variant was cached first, uncut.
    assert stem_cache.variant_info(key, "t50")["frames"] == 4 * SR


@pytest.mark.parametrize(
    ("section", "code"),
    [([1.0, 0.5], "invalid_section"), ([0.0, 0.2], "invalid_section")],
)
def test_a_section_that_makes_no_sense_is_refused(client, work, section, code):
    response = client.post(
        "/api/export", json={"songs": [{"key": "f" + "1" * 64, "section": section}]}
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == code


def test_a_section_past_the_end_fails_that_song(client, work, separations):
    _, separated = _separate(client, "Alpha")

    _, job = _run(
        client,
        "/api/export",
        json={"songs": [{"key": separated["songs"][0]["key"], "section": [60, 70]}]},
    )

    assert job["status"] == "error"
    assert job["error"]["code"] == "all_failed"
    assert job["songs"][0]["error"]["code"] == "section_outside"


def test_the_next_song_downloads_while_this_one_separates(client, work, monkeypatch):
    """The model works while the network does: song 2's download starts
    before song 1's separation ends (PERF-06)."""
    downloads = []
    second_started = threading.Event()

    class FakeDownloader:
        def __init__(self):
            self.ydl_opts = {"outtmpl": "unset/%(title)s.%(ext)s"}
            self.on_progress = None

        def probe(self, url):
            tags = {"artist": "Band", "track": "Song A"} if url.endswith("A") else {}
            return {"title": url[-3:], "duration": 2.0, **tags}

        def download(self, url, stop=None):
            downloads.append(url)
            if len(downloads) == 2:
                second_started.set()
            dest = Path(self.ydl_opts["outtmpl"]).parent / f"{url[-3:]}.wav"
            dest.write_bytes(_wav(len(downloads)))
            return dest

    overlapped = []

    def separate_file(self, audio, cancel=None, progress=None):
        if not overlapped:  # the first song: did the second start meanwhile?
            overlapped.append(second_started.wait(5))
        stems_dir = self._stems_dir(Path(audio))
        stems_dir.mkdir(parents=True)
        data, sr = sf.read(str(audio), dtype="float32", always_2d=True)
        for stem in STEMS:
            sf.write(str(stems_dir / f"{stem}.wav"), data / 6, sr, subtype="FLOAT")
        return stems_dir

    monkeypatch.setattr(sources, "YtDownloader", FakeDownloader)
    monkeypatch.setattr(StemSeparator, "separate_file", separate_file)
    links = ["https://youtu.be/AAAAAAAAAAA", "https://youtu.be/BBBBBBBBBBB"]

    _, job = _run(
        client,
        "/api/separate",
        data={"options": json.dumps({"links": links})},
        content_type="multipart/form-data",
    )

    assert job["status"] == "completed", job["songs"]
    assert overlapped == [True]
    assert [s["status"] for s in job["songs"]] == ["done", "done"]
    assert len(downloads) == 2
    # The artist and track YouTube knew are kept with the song (to find its tab).
    first, second = (stem_cache.lookup(s["key"]) for s in job["songs"])
    assert (first["artist"], first["track"]) == ("Band", "Song A")
    assert "artist" not in second


def test_an_export_works_on_two_songs_at_once(client, work, separations, monkeypatch):
    """Rubber Band and ffmpeg run on the CPU: two cached songs at once
    finished 1.57x sooner on 8 cores. Same titles still get their own names."""
    monkeypatch.setattr(pipeline.os, "cpu_count", lambda: 8)
    _, separated = _separate(client, "Alpha", "Alpha")
    keys = [s["key"] for s in separated["songs"]]
    both = threading.Barrier(2, timeout=5)
    overlapped = []
    real = pipeline.pitch.transform_stems

    def transform(stems_dir, semitones, tempo, cancel=None):
        try:
            both.wait()  # returns only if the other song is transforming too
            overlapped.append(True)
        except threading.BrokenBarrierError:
            overlapped.append(False)
        return real(stems_dir, semitones, tempo, cancel)

    monkeypatch.setattr(pipeline.pitch, "transform_stems", transform)

    _, job = _run(
        client,
        "/api/export",
        json={"songs": [{"key": key, "semitones": 1} for key in keys]},
    )

    assert job["status"] == "completed", job["songs"]
    assert overlapped == [True, True]
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert sorted(zf.namelist()) == [
            "Alpha (2) NO VOCALS PITCH +1.mp3",
            "Alpha NO VOCALS PITCH +1.mp3",
        ]


def test_disk_is_sized_for_the_songs_processed_together():
    one = limits.required_disk_bytes([60, 600, 300], "mix", "mp3")
    two = limits.required_disk_bytes([60, 600, 300], "mix", "mp3", at_once=2)

    assert two - one == limits.required_disk_bytes([300], "mix", "mp3") - (
        limits.required_disk_bytes([], "mix", "mp3") + 2 * limits._OUTPUT["mp3"] * 300
    )


def test_the_model_starts_while_the_first_song_downloads(
    client, work, separations, monkeypatch
):
    """The worker starts at the job's start, after the weights are checked,
    and only when a song needs the model; analyses go to the background."""
    order = []
    monkeypatch.setattr(
        pipeline, "_ensure_model", lambda *a: order.append("weights checked")
    )
    monkeypatch.setattr(StemSeparator, "warm", lambda self: order.append("warm"))
    queued = []
    monkeypatch.setattr(
        pipeline._analyzer, "submit", lambda fn, key: queued.append(key)
    )

    _, separated = _separate(client, "Alpha")
    assert order[:2] == ["weights checked", "warm"]
    assert queued == [separated["songs"][0]["key"]]

    order.clear()
    _, again = _separate(client, "Alpha")  # cached: no model needed
    assert again["status"] == "completed"
    assert "warm" not in order


def test_a_model_that_cant_be_fetched_fails_only_the_songs_needing_it(
    client, work, separations, monkeypatch
):
    """Its warm-up ran outside the per-song try: offline on a first use, the
    whole job failed, cached songs included."""
    _separate(client, "Alpha")

    def offline(*args):
        raise DownloadError("No connection.", code="model_download_failed")

    monkeypatch.setattr(pipeline, "_ensure_model", offline)
    _, job = _separate(client, "Alpha", "Beta")

    assert [s["status"] for s in job["songs"]] == ["done", "error"], job["songs"]


def test_a_click_is_mixed_in_on_the_songs_beats(client, work, separations, monkeypatch):
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]
    monkeypatch.setattr(
        pipeline.analysis, "for_song", lambda k: {"beats": [0.5, 1.0, 1.5]}
    )

    _, job = _run(
        client,
        "/api/export",
        json={
            "songs": [{"key": key, "exclude": [], "click": True}],
            "format": "wav",
        },
    )

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert zf.namelist() == [
            "Alpha CLICK.wav"
        ]  # all six kept: the click is the change
        mixed, sr = sf.read(io.BytesIO(zf.read("Alpha CLICK.wav")), always_2d=True)
    # The same six stems without the click, from the same cache: what's left is the click.
    _, plain = _run(
        client,
        "/api/export",
        json={"songs": [{"key": key}], "mode": "stems", "format": "wav"},
    )
    with zipfile.ZipFile(plain["zip_path"]) as zf:
        stems = [
            sf.read(io.BytesIO(zf.read(f"Alpha/{s}.wav")), always_2d=True)[0]
            for s in STEMS
        ]
    added = np.abs(mixed - np.sum(stems, axis=0))[:, 0]
    assert sr == SR and len(mixed) == SR * 2
    for beat in (0.5, 1.0, 1.5):
        assert added[int(beat * SR) : int((beat + 0.01) * SR)].max() > 0.2
    assert added[int(0.6 * SR) : int(0.9 * SR)].max() < 0.05  # between beats: nothing


def test_stems_mode_writes_the_stems_chosen_and_the_click(
    client, work, separations, monkeypatch
):
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]
    monkeypatch.setattr(
        pipeline.analysis, "for_song", lambda k: {"beats": [0.25, 0.75]}
    )

    _, job = _run(
        client,
        "/api/export",
        json={
            "songs": [{"key": key, "stems": ["bajo", "drums"], "click": True}],
            "mode": "stems",
            "format": "wav",
        },
    )

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        assert sorted(zf.namelist()) == [
            "Alpha/bass.wav",
            "Alpha/click.wav",
            "Alpha/drums.wav",
        ]
        click, sr = sf.read(io.BytesIO(zf.read("Alpha/click.wav")), always_2d=True)
    # The click sounds where the beats are, and nowhere else.
    loud = np.flatnonzero(np.abs(click[:, 0]) > 0.05)
    assert loud.min() >= int(0.25 * sr) and loud.min() < int(0.26 * sr)
    assert loud.max() < int(0.75 * sr) + int(0.06 * sr)
    assert np.abs(click[int(0.40 * sr) : int(0.70 * sr)]).max() < 1e-6


def test_a_click_on_the_pages_beats_ignores_the_analysis(
    client, work, separations, monkeypatch
):
    """The page sends its beats when a lined-up tab counted them otherwise:
    the click sounds on those, never asking the analysis."""
    _, separated = _separate(client, "Alpha")
    key = separated["songs"][0]["key"]
    monkeypatch.setattr(pipeline.analysis, "for_song", lambda k: None)

    _, job = _run(
        client,
        "/api/export",
        json={
            "songs": [
                {"key": key, "stems": ["drums"], "click": True, "beats": [0.4, 1.2]}
            ],
            "mode": "stems",
            "format": "wav",
        },
    )

    assert job["status"] == "completed", job.get("songs")
    with zipfile.ZipFile(job["zip_path"]) as zf:
        click, sr = sf.read(io.BytesIO(zf.read("Alpha/click.wav")), always_2d=True)
    loud = np.flatnonzero(np.abs(click[:, 0]) > 0.05)
    assert int(0.4 * sr) <= loud.min() < int(0.41 * sr)
    assert np.abs(click[int(0.55 * sr) : int(1.15 * sr)]).max() < 1e-6
    for bad in ([1.0, 0.5], [-1.0], [0.5, 0.5]):
        response = client.post(
            "/api/export",
            json={"songs": [{"key": key, "click": True, "beats": bad}]},
            headers={"X-Stem-Remover": "1"},
        )
        assert response.status_code == 400, bad


def test_a_click_without_beats_fails_that_song(client, work, separations, monkeypatch):
    _, separated = _separate(client, "Alpha")
    monkeypatch.setattr(pipeline.analysis, "for_song", lambda k: None)

    _, job = _run(
        client,
        "/api/export",
        json={
            "songs": [{"key": separated["songs"][0]["key"], "click": True}],
            "format": "wav",
        },
    )

    assert job["status"] == "error"
    assert job["songs"][0]["error"]["code"] == "no_beats"


@pytest.mark.parametrize(
    ("song", "code"),
    [
        ({"stems": []}, "nothing_to_export"),
        ({"stems": ["kazoo"]}, "unknown_instrument"),
    ],
)
def test_stems_mode_refuses_nothing_or_unknown_stems(client, work, song, code):
    response = client.post(
        "/api/export",
        json={"songs": [{"key": "y" + "a" * 64, **song}], "mode": "stems"},
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == code
