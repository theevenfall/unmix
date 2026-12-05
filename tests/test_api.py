"""HTTP API checks that don't start a job thread."""

import io
import json
import threading
import time
import uuid
import zipfile
from concurrent.futures import Future

import numpy as np
import pytest
import soundfile as sf

from stem_remover import jobstore, limits, models, paths, pitch, server, stem_cache
from stem_remover.stems import STEMS


def _video(i):
    return f"https://youtu.be/{i:011d}"


def test_process_rejects_too_many_links(client):
    links = [_video(i) for i in range(limits.MAX_SONGS + 1)]

    response = client.post("/api/process", json={"links": links})

    assert response.status_code == 400
    assert response.get_json()["code"] == "too_many_songs"
    assert jobstore.jobs == {}


def test_process_rejects_an_empty_job(client):
    response = client.post("/api/process", json={"links": []})

    assert response.status_code == 400
    assert jobstore.jobs == {}


def test_jobs_run_one_at_a_time_in_submission_order(client, monkeypatch):
    lock = threading.Lock()
    state = {"active": 0, "max_active": 0}
    order = []

    def fake_process_job(job_id, *args):
        with lock:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        jobstore.jobs[job_id]["status"] = "running"
        order.append(job_id)
        time.sleep(0.2)
        with lock:
            state["active"] -= 1
        jobstore.jobs[job_id]["status"] = "completed"

    monkeypatch.setattr(server, "process_job", fake_process_job)

    responses = [
        client.post("/api/process", json={"links": [_video(i)]}) for i in range(3)
    ]
    ids = [r.get_json()["job_id"] for r in responses]
    for job_id in ids:
        jobstore.jobs[job_id]["future"].result(timeout=10)

    assert [r.get_json()["queued_ahead"] for r in responses] == [0, 1, 2]
    assert state["max_active"] == 1
    assert order == ids


def test_an_export_runs_while_a_separation_does(client, monkeypatch):
    """Exports never run a model, so they queue apart: a long separation
    doesn't hold them back, and each queue counts only its own jobs."""
    release = threading.Event()
    started = threading.Event()
    exported = threading.Event()

    def fake_separate_job(job_id, *args):
        jobstore.jobs[job_id]["status"] = "running"
        started.set()
        release.wait(timeout=10)
        jobstore.jobs[job_id]["status"] = "completed"

    def fake_process_job(job_id, *args):
        exported.set()
        jobstore.jobs[job_id]["status"] = "completed"

    monkeypatch.setattr(server, "separate_job", fake_separate_job)
    monkeypatch.setattr(server, "process_job", fake_process_job)
    separation = client.post(
        "/api/separate",
        data={"options": json.dumps({"links": [_video(1)]})},
        content_type="multipart/form-data",
    ).get_json()
    export = client.post(
        "/api/export", json={"songs": [{"key": "f" + "1" * 64}]}
    ).get_json()

    try:
        # Its thread may start after the export ends on a slow runner (CI saw "queued").
        assert started.wait(timeout=10)
        assert exported.wait(timeout=10)  # the separation is still running
        assert jobstore.jobs[separation["job_id"]]["status"] == "running"
    finally:
        release.set()
        jobstore.jobs[separation["job_id"]]["future"].result(timeout=10)
    assert separation["queued_ahead"] == export["queued_ahead"] == 0


def test_cancelling_a_queued_job_means_it_never_runs(client, monkeypatch):
    release = threading.Event()
    ran = []

    def fake_process_job(job_id, *args):
        jobstore.jobs[job_id]["status"] = "running"
        ran.append(job_id)
        release.wait(timeout=10)
        jobstore.jobs[job_id]["status"] = "completed"

    monkeypatch.setattr(server, "process_job", fake_process_job)
    first = client.post("/api/process", json={"links": [_video(1)]}).get_json()[
        "job_id"
    ]
    second = client.post("/api/process", json={"links": [_video(2)]}).get_json()[
        "job_id"
    ]

    response = client.post(f"/api/cancel/{second}")
    release.set()
    jobstore.jobs[first]["future"].result(timeout=10)

    assert response.get_json() == {"status": "cancelled"}
    assert ran == [first]


def test_a_reloaded_page_can_ask_how_its_job_is_going(client, monkeypatch):
    """The page keeps the job id across a reload and asks for its state."""
    release = threading.Event()

    def fake_separate_job(job_id, *args):
        jobstore.jobs[job_id]["status"] = "running"
        release.wait(timeout=10)
        jobstore.jobs[job_id]["status"] = "completed"

    monkeypatch.setattr(server, "separate_job", fake_separate_job)
    job_id = client.post(
        "/api/separate",
        data={"options": json.dumps({"links": [_video(1)]})},
        content_type="multipart/form-data",
    ).get_json()["job_id"]
    try:
        deadline = time.monotonic() + 10  # never forever: a regression fails here
        while jobstore.jobs[job_id]["status"] == "queued":
            assert time.monotonic() < deadline, "the job never started"
            time.sleep(0.01)
        running = client.get(f"/api/jobs/{job_id}").get_json()
    finally:
        release.set()
        jobstore.jobs[job_id]["future"].result(timeout=10)

    assert running["status"] == "running" and running["kind"] == "separate"
    assert running["elapsed"] in (0, 1)  # rounded seconds: a slow runner may say 1
    assert client.get(f"/api/jobs/{job_id}").get_json()["status"] == "completed"
    assert client.get("/api/jobs/nope").status_code == 404


def test_cancel_unknown_or_finished_job(client):
    assert client.post("/api/cancel/nope").status_code == 404

    jobstore.jobs["done"] = {"status": "completed"}
    assert client.post("/api/cancel/done").status_code == 409


@pytest.fixture
def work_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path))
    return tmp_path


def _job_folder(work_dir):
    job_id = str(uuid.uuid4())
    (work_dir / job_id).mkdir()
    return job_id


def test_sweep_forgets_finished_jobs_after_the_ttl(client, work_dir):
    now = time.monotonic()
    old, recent, running = (_job_folder(work_dir) for _ in range(3))
    jobstore.jobs[old] = {
        "status": "completed",
        "finished_at": now - jobstore.JOB_TTL_SECONDS - 1,
    }
    jobstore.jobs[recent] = {"status": "completed", "finished_at": now}
    jobstore.jobs[running] = {"status": "running"}

    server._sweep_finished_jobs(now)

    assert set(jobstore.jobs) == {recent, running}
    assert not (work_dir / old).exists()
    assert (work_dir / recent).exists() and (work_dir / running).exists()


def test_startup_purge_only_touches_orphan_job_folders(client, work_dir):
    orphan, owned = _job_folder(work_dir), _job_folder(work_dir)
    (work_dir / "not-a-job").mkdir()
    jobstore.jobs[owned] = {"status": "running"}

    server.purge_orphan_job_dirs()

    assert not (work_dir / orphan).exists()
    assert sorted(p.name for p in work_dir.iterdir()) == sorted([owned, "not-a-job"])


def test_cleanup_cancels_a_running_job_instead_of_deleting_its_files(client, work_dir):
    job_id = _job_folder(work_dir)
    future = Future()
    future.set_running_or_notify_cancel()  # the worker has started it
    cancel = threading.Event()
    jobstore.jobs[job_id] = {"status": "running", "cancel": cancel, "future": future}

    response = client.post(f"/api/cleanup/{job_id}")

    assert response.status_code == 200
    assert cancel.is_set()
    assert (work_dir / job_id).exists()  # the worker deletes it when it stops
    # Still listed until it stops: the queue's cap and a library move must
    # see it (popping it at once let a folder move run beside the job).
    assert jobstore.jobs[job_id]["forget"] is True


def test_a_cleaned_up_job_goes_when_it_stops(client, work_dir, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def fake_separate_job(job_id, *args):
        jobstore.jobs[job_id]["status"] = "running"
        (work_dir / job_id).mkdir(exist_ok=True)
        started.set()
        release.wait(timeout=10)
        jobstore.jobs[job_id]["status"] = "cancelled"

    monkeypatch.setattr(server, "separate_job", fake_separate_job)
    job_id = client.post(
        "/api/separate",
        data={"options": json.dumps({"links": [_video(1)]})},
        content_type="multipart/form-data",
    ).get_json()["job_id"]
    assert started.wait(timeout=10)

    assert client.post(f"/api/cleanup/{job_id}").status_code == 200
    moved = client.post("/api/library/folder", json={"folder": str(work_dir / "x")})
    assert moved.status_code == 409  # the job still runs: no folder move beside it

    future = jobstore.jobs[job_id]["future"]
    release.set()
    future.result(timeout=10)
    deadline = time.monotonic() + 10
    while job_id in jobstore.jobs and time.monotonic() < deadline:
        time.sleep(0.01)
    assert job_id not in jobstore.jobs
    assert not (work_dir / job_id).exists()


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1:5000", "[::1]:5000"])
def test_loopback_hosts_are_served(client, host):
    assert client.get("/", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize(
    "path", ["/", "/api/process", "/socket.io/?EIO=4&transport=polling"]
)
def test_other_hosts_are_rejected_to_block_dns_rebinding(client, path):
    response = client.get(path, headers={"Host": "attacker.example:5000"})

    assert response.status_code == 403


@pytest.mark.parametrize(
    "kwargs",
    [
        {"json": {"links": ["ytsearch5:anything"]}},
        {"json": {"links": [_video(1)], "mode": "banana"}},
        {"json": {"links": [_video(1)], "model": "spleeter"}},
        {"data": "not json", "content_type": "application/json"},
        {"data": "links=x", "content_type": "application/x-www-form-urlencoded"},
        {"json": ["not", "an", "object"]},
    ],
)
def test_process_rejects_invalid_bodies_without_creating_a_job(client, kwargs):
    response = client.post("/api/process", **kwargs)

    assert response.status_code == 400
    assert response.get_json()["error"]
    assert jobstore.jobs == {}


@pytest.mark.parametrize("query", ["", "   ", "x" * 201])
def test_search_rejects_empty_or_huge_queries(client, query):
    response = client.post("/api/search", json={"query": query})

    assert response.status_code == 400


def test_pages_carry_security_headers(client):
    response = client.get("/")

    csp = response.headers["Content-Security-Policy"]
    # WebAssembly may compile (the pitch shifter); JS eval stays off.
    assert "script-src 'self' 'wasm-unsafe-eval';" in csp
    assert "'unsafe-eval'" not in csp and "'unsafe-inline'" not in csp
    assert "frame-ancestors 'none'" in csp
    assert "font-src 'self'" in csp and "googleapis" not in csp
    assert "style-src 'self';" in csp  # no 'unsafe-inline'
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_search_builds_urls_from_valid_video_ids_only(client, monkeypatch):
    entries = [
        {"id": "EvenfallW00", "title": "Song", "channel": "Artist", "duration": 213,
         "thumbnail": "https://attacker.example/pixel.gif"},
        {"id": "x');alert(1);//", "title": "Evil", "thumbnail": "javascript:alert(1)"},
        None,
    ]  # fmt: skip

    class FakeYoutubeDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, query, download):
            return {"entries": entries}

    monkeypatch.setattr(server.yt_dlp, "YoutubeDL", FakeYoutubeDL)

    results = client.post("/api/search", json={"query": "song"}).get_json()["results"]

    assert len(results) == 1
    assert results[0]["url"] == "https://www.youtube.com/watch?v=EvenfallW00"
    assert results[0]["thumbnail"] == "https://i.ytimg.com/vi/EvenfallW00/mqdefault.jpg"


@pytest.fixture
def captured_jobs(client, work_dir, monkeypatch):
    """Upload requests whose jobs are recorded instead of run."""
    calls = []
    monkeypatch.setattr(
        server, "process_job", lambda job_id, sources, *args: calls.append(sources)
    )
    return calls


def _upload(client, files, **options):
    data = {"options": json.dumps(options)}
    data["files"] = [(io.BytesIO(content), name) for name, content in files]
    return client.post("/api/process", data=data, content_type="multipart/form-data")


def test_uploads_are_saved_under_generated_names(client, work_dir, captured_jobs):
    response = _upload(
        client,
        [("Canción ♪ 夜.mp3", b"one"), ("../evil.WAV", b"two")],
        mode="stems",
    )

    assert response.status_code == 200
    job_id = response.get_json()["job_id"]
    jobstore.jobs[job_id]["future"].result(timeout=10)
    [sources] = captured_jobs
    assert [s.title for s in sources] == ["Canción ♪ 夜", "evil"]
    assert [s.path.name for s in sources] == ["01.mp3", "02.wav"]
    assert sources[0].path.read_bytes() == b"one"
    assert sources[0].path.parent == work_dir / job_id / "uploads"


def test_links_and_files_can_share_a_job(client, captured_jobs):
    response = _upload(client, [("song.flac", b"x")], links=[_video(1)])

    jobstore.jobs[response.get_json()["job_id"]]["future"].result(timeout=10)
    [sources] = captured_jobs
    assert [type(s).__name__ for s in sources] == ["YouTubeSource", "LocalFileSource"]


@pytest.mark.parametrize(
    ("files", "options", "code"),
    [
        ([("notes.txt", b"x")], {}, "unsupported_files"),
        ([("song", b"x")], {}, "unsupported_files"),
        (
            [(f"{i}.mp3", b"x") for i in range(limits.MAX_SONGS + 1)],
            {},
            "too_many_songs",
        ),
        ([("a.mp3", b"x")], {"links": ["https://example.com"]}, "invalid_link"),
        ([], {}, "nothing_to_process"),
    ],
)
def test_bad_uploads_are_rejected_before_saving(
    client, work_dir, captured_jobs, files, options, code
):
    response = _upload(client, files, **options)

    assert response.status_code == 400
    assert response.get_json()["code"] == code
    assert list(work_dir.iterdir()) == []
    assert captured_jobs == []


def test_options_must_be_json(client, captured_jobs):
    response = client.post(
        "/api/process",
        data={"options": "{not json", "files": [(io.BytesIO(b"x"), "a.mp3")]},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400


def test_oversized_uploads_get_a_413_with_a_reason(client, monkeypatch):
    monkeypatch.setitem(server.app.config, "MAX_CONTENT_LENGTH", 1024)

    response = _upload(client, [("big.wav", b"x" * 4096)])

    assert response.status_code == 413
    body = response.get_json()
    assert body["code"] == "upload_too_large"
    assert body["params"] == {"max_gb": limits.MAX_UPLOAD_BYTES >> 30}


def test_unknown_stem_is_rejected_before_any_job_exists(client):
    """Was a characterization case (the job failed before downloading); with
    request validation it never becomes a job."""
    response = client.post(
        "/api/process", json={"links": [_video(1)], "exclude": ["kazoo"]}
    )

    assert response.status_code == 400
    assert "kazoo" in response.get_json()["error"]
    assert jobstore.jobs == {}


VIDEO = "https://www.youtube.com/watch?v=EvenfallW00"


@pytest.fixture
def cached_song(work_dir, tmp_path):
    """A song whose original stems are in the cache: 1 s of quiet noise."""
    rng = np.random.default_rng(0)
    demucs = tmp_path / "demucs"
    demucs.mkdir()
    for stem in STEMS:
        x = (rng.uniform(-0.3, 0.3, (44_100, 2))).astype(np.float32)
        sf.write(str(demucs / f"{stem}.wav"), x, 44_100, subtype="FLOAT")
    key = stem_cache.key_for_url(VIDEO, models.DEMUCS)
    assert stem_cache.store(key, "original", demucs, "Cached Song", 1.0)
    return key


def test_lookup_reports_which_links_are_cached(client, cached_song):
    response = client.post(
        "/api/stems/lookup",
        json={
            "links": ["https://youtu.be/EvenfallW00", _video(1), "not a link"],
            "model": models.DEMUCS,
        },
    )

    assert response.get_json() == {
        "keys": [cached_song, None, None],
        "titles": ["Cached Song", None, None],
    }


def test_same_songs_names_the_library_songs_a_title_seems_to_be(client, cached_song):
    response = client.post(
        "/api/library/same",
        json={"titles": ["cached song (Official Audio)", "Other.mp3"]},
    )

    assert response.get_json() == {
        "matches": [
            [{"key": cached_song, "artist": "", "track": "Cached Song", "model": None}],
            [],
        ]
    }
    too_many = client.post("/api/library/same", json={"titles": ["x"] * 21})
    assert too_many.status_code == 400


def test_preview_of_the_original_serves_six_mp3_stems(client, cached_song):
    response = client.post("/api/preview", json={"key": cached_song})

    data = response.get_json()
    assert response.status_code == 200
    assert data["title"] == "Cached Song"
    assert data["duration"] == pytest.approx(1.0)
    assert data["scale"] == 1.0
    assert len(data["stems"]) == 6
    assert "analysis" not in data  # asked for apart: playing never waits for it
    stem = client.get(data["stems"]["vocals"])
    assert stem.status_code == 200
    assert stem.mimetype == "audio/mpeg"
    assert stem.data[:3] == b"ID3"


def test_a_songs_analysis_is_served_apart_from_its_stems(client, cached_song):
    response = client.get(f"/api/library/{cached_song}/analysis")

    assert response.status_code == 200
    # Beats and key for the metronome and the player (tests/test_analysis.py).
    assert {"bpm", "beats", "key", "mode"} <= response.get_json()["analysis"].keys()
    assert client.get(f"/api/library/{'y' + 'a' * 64}/analysis").status_code == 404
    assert client.get("/api/library/..%2Fmeta/analysis").status_code == 404


def test_a_songs_guitar_pan_verdict_is_served_and_kept(client, cached_song):
    response = client.get(f"/api/library/{cached_song}/guitar-pan")

    assert response.status_code == 200
    found = response.get_json()["guitar_pan"]
    # Noise, unrelated in each channel: two "guitars" left and right.
    assert found["verdict"] in ("mono", "same", "different")
    assert 0.5 <= found["confidence"] <= 1
    assert stem_cache.read_guitar_pan(cached_song) == found
    assert client.get(f"/api/library/{'y' + 'a' * 64}/guitar-pan").status_code == 404


def test_a_songs_guitar_is_kept_split_until_put_back(client, cached_song):
    def preview():
        return client.post("/api/preview", json={"key": cached_song}).get_json()

    assert preview()["guitar_split"] is None
    response = client.post(f"/api/library/{cached_song}/guitar-split")

    assert response.status_code == 200 and response.get_json() == {"guitar_split": True}
    assert not list((stem_cache.root() / stem_cache.TMP).glob("*"))  # the scratch went
    split = preview()["guitar_split"]
    assert set(split["stems"]) == {"guitar_l", "guitar_c", "guitar_r"}
    assert split["scale"] > 0
    part = client.get(split["stems"]["guitar_c"], headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.data) == 100
    part.close()
    # A transposed preview (a page without a live shifter) gets that variant's
    # parts, cut from its own guitar, kept in its folder.
    shifted = client.post("/api/preview", json={"key": cached_song, "semitones": 2})
    moved = shifted.get_json()["guitar_split"]
    assert set(moved["stems"]) == {"guitar_l", "guitar_c", "guitar_r"}
    assert all("/guitar-split/p+2/" in url for url in moved["stems"].values())
    assert stem_cache.guitar_part_path(cached_song, "guitar_l", "p+2").is_file()
    moved_part = client.get(moved["stems"]["guitar_r"])
    assert moved_part.status_code == 200 and moved_part.data
    moved_part.close()

    gone = client.post(f"/api/library/{cached_song}/guitar-split/delete")

    assert gone.get_json() == {"guitar_split": False}
    assert preview()["guitar_split"] is None
    assert client.get(split["stems"]["guitar_c"]).status_code == 404
    assert client.get(moved["stems"]["guitar_r"]).status_code == 404
    assert not stem_cache.guitar_part_path(cached_song, "guitar_l", "p+2").exists()
    again = client.post("/api/preview", json={"key": cached_song, "semitones": 2})
    assert again.get_json()["guitar_split"] is None
    missing = client.post(f"/api/library/{'y' + 'a' * 64}/guitar-split")
    assert missing.status_code == 404


def test_preview_renders_a_transformed_variant_once(client, cached_song, monkeypatch):
    calls = []
    real = pitch.transform_stems
    monkeypatch.setattr(
        pitch, "transform_stems", lambda *a: calls.append(a[1:]) or real(*a)
    )
    body = {"key": cached_song, "semitones": 2, "tempo": 50}

    first = client.post("/api/preview", json=body).get_json()
    second = client.post("/api/preview", json=body).get_json()

    assert calls == [(2, 50)]
    assert first == second
    assert first["duration"] == pytest.approx(2.0)
    assert "/p+2t50/" in first["stems"]["bass"]


def test_a_song_can_be_deleted_from_the_library(client, cached_song):
    assert client.post(f"/api/library/{cached_song}/delete").get_json() == {
        "deleted": cached_song
    }

    assert client.get("/api/library").get_json() == {"songs": []}
    again = client.post(f"/api/library/{cached_song}/delete")
    assert again.status_code == 404
    assert again.get_json()["code"] == "not_cached"
    assert client.post("/api/library/..%2F..%2Fetc/delete").status_code == 404


def _names(response):
    """The names a rename answers with (it also says the artist's picture)."""
    data = response.get_json()
    assert set(data) == {"artist", "track", "artist_id", "artist_picture"}
    return {"artist": data["artist"], "track": data["track"]}


def test_a_song_can_be_renamed_and_named_automatically_again(client, cached_song):
    url = f"/api/library/{cached_song}/names"
    renamed = client.post(
        url, json={"artist": " The Evenfall ", "track": "Pré (Carnival Of Lies)"}
    )

    assert _names(renamed) == {
        "artist": "The Evenfall",
        "track": "Pré (Carnival Of Lies)",
    }
    [song] = client.get("/api/library").get_json()["songs"]
    assert (song["artist"], song["track"], song["title"]) == (
        "The Evenfall",
        "Pré (Carnival Of Lies)",
        "Cached Song",  # the title stays
    )
    only_artist = client.post(url, json={"artist": "", "track": "It Must Not Rain"})
    assert _names(only_artist) == {"artist": "", "track": "It Must Not Rain"}
    back = client.post(url, json={"artist": "", "track": ""})
    assert _names(back) == {"artist": "", "track": "Cached Song"}
    assert "names" not in stem_cache.lookup(cached_song)


@pytest.mark.parametrize(
    "body",
    [
        {"artist": "A", "track": "x" * 201},
        {"artist": "A\nB", "track": "T"},
        {"artist": 3, "track": "T"},
        {"artist": "A"},
        {"artist": "A", "track": "T", "title": "T"},
    ],
)
def test_a_rename_needs_two_plain_names(client, cached_song, body):
    response = client.post(f"/api/library/{cached_song}/names", json=body)

    assert response.status_code == 400
    assert "names" not in stem_cache.lookup(cached_song)


def test_only_a_cached_song_is_renamed(client, cached_song):
    body = {"artist": "A", "track": "T"}
    assert client.post("/api/library/..%2F..%2Fetc/names", json=body).status_code == 404
    client.post(f"/api/library/{cached_song}/delete")
    gone = client.post(f"/api/library/{cached_song}/names", json=body)
    assert gone.status_code == 404 and gone.get_json()["code"] == "not_cached"


def test_a_song_in_use_is_not_deleted(client, cached_song):
    with stem_cache.pinned(cached_song):
        response = client.post(f"/api/library/{cached_song}/delete")

    assert response.status_code == 409
    assert response.get_json()["code"] == "song_in_use"
    assert stem_cache.lookup(cached_song) is not None


def test_the_library_size_and_its_limit(client, cached_song, monkeypatch):
    monkeypatch.delenv(stem_cache.MAX_GB_ENV, raising=False)
    usage = client.get("/api/cache").get_json()
    assert usage["songs"] == 1 and usage["bytes"] > 0 and not usage["fixed"]
    assert usage["max_bytes"] == stem_cache.DEFAULT_MAX_GB << 30

    changed = client.post("/api/cache/limit", json={"gb": 20})

    assert changed.status_code == 200 and changed.get_json()["max_bytes"] == 20 << 30
    assert client.get("/api/cache").get_json()["max_bytes"] == 20 << 30  # kept
    for bad in (
        {"gb": 0},
        {"gb": 1001},
        {"gb": "20"},
        {"gb": True},
        {},
        {"gb": 5, "x": 1},
    ):
        assert client.post("/api/cache/limit", json=bad).status_code == 400, bad


def test_a_limit_the_environment_sets_cannot_be_changed(client, work_dir, monkeypatch):
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, "40")

    response = client.post("/api/cache/limit", json={"gb": 2})

    assert response.status_code == 409
    assert response.get_json()["code"] == "cache_limit_fixed"
    assert client.get("/api/cache").get_json()["max_bytes"] == 40 << 30


def _gp_header(version):
    """How a GP3-5 file opens: its version as a length-prefixed string,
    padded to 30 bytes."""
    text = f"FICHIER GUITAR PRO {version}".encode()
    return bytes([len(text)]) + text.ljust(30, b"\0")


GP5 = _gp_header("v5.00") + b"score..."
GP3 = _gp_header("v3.00") + b"score..."
GPX = b"BCFZ" + b"\x00" * 32
GP7 = b"PK\x03\x04" + b"\x00" * 32


def _upload_tab(client, key, name, data):
    return client.post(
        f"/api/tabs/{key}",
        data={"file": (io.BytesIO(data), name)},
        content_type="multipart/form-data",
    )


def test_large_bodies_go_out_in_pieces():
    big = server.app.response_class(b"x" * (server.STREAM_ABOVE + 1))
    small = server.app.response_class(b"x" * server.STREAM_ABOVE)

    streamed = server.stream_large_bodies(big)

    assert streamed.is_streamed
    assert "Content-Length" not in streamed.headers
    pieces = list(streamed.response)
    assert max(len(p) for p in pieces) == server.STREAM_PIECE
    assert b"".join(pieces) == b"x" * (server.STREAM_ABOVE + 1)
    assert not server.stream_large_bodies(small).is_streamed


def test_a_tab_can_be_imported_read_and_downloaded(client, cached_song):
    response = _upload_tab(client, cached_song, "Song.GP5", GP5)

    settings = {
        "source": "import",
        "ext": "gp5",
        "track": None,
        "second_track": None,
        "nudge_beats": 0,
        "anchors": [],
    }
    assert response.status_code == 200
    assert response.get_json() == settings
    assert client.get(f"/api/tabs/{cached_song}").get_json() == settings
    file = client.get(f"/api/tabs/{cached_song}/file")
    assert file.status_code == 200
    assert file.mimetype == "application/octet-stream"
    assert file.data == GP5
    # Song files, next to meta.json; nothing left behind in the scratch folder.
    song = stem_cache.root() / cached_song
    assert {"tab.gp5", "tab.json", "meta.json"} <= {p.name for p in song.iterdir()}
    assert not any((stem_cache.root() / stem_cache.TMP).iterdir())


@pytest.mark.parametrize(
    ("name", "data"),
    [("a.gp3", GP3), ("a.gp4", _gp_header("L4.06")), ("a.gpx", GPX)]
    + [("a.gpx", b"BCFS" + b"\x00" * 8), ("a.gp", GP7)],
)
def test_every_guitar_pro_format_is_accepted(client, cached_song, name, data):
    assert _upload_tab(client, cached_song, name, data).status_code == 200
    assert client.get(f"/api/tabs/{cached_song}/file").data == data


def test_a_new_tab_replaces_the_old_one_and_its_settings(client, cached_song):
    _upload_tab(client, cached_song, "old.gp5", GP5)
    client.post(
        f"/api/tabs/{cached_song}/settings", json={"track": 2, "second_track": 3}
    )

    response = _upload_tab(client, cached_song, "new.gp", GP7)

    assert response.get_json() == {
        "source": "import",
        "ext": "gp",
        "track": None,
        "second_track": None,
        "nudge_beats": 0,
        "anchors": [],
    }
    assert client.get(f"/api/tabs/{cached_song}/file").data == GP7
    tabs = {p.name for p in (stem_cache.root() / cached_song).glob("tab.*")}
    assert tabs == {"tab.gp", "tab.json"}


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("song.txt", GP5, "tab_bad_extension"),
        ("song", GP5, "tab_bad_extension"),
        ("song.gp5", b"", "tab_bad_content"),
        ("song.gp5", b"\x18FICHIER GUITAR PRO v9.00", "tab_bad_content"),
        ("song.gp5", GP7, "tab_bad_content"),  # a zip named .gp5
        ("song.gp", GP5, "tab_bad_content"),
        ("song.gpx", b"RIFF\x00\x00\x00\x00", "tab_bad_content"),
    ],
)
def test_files_that_are_not_tabs_are_refused(client, cached_song, name, data, code):
    response = _upload_tab(client, cached_song, name, data)

    assert response.status_code == 400
    assert response.get_json()["code"] == code
    assert client.get(f"/api/tabs/{cached_song}").status_code == 404


def test_an_upload_without_a_file_is_refused(client, cached_song):
    response = client.post(
        f"/api/tabs/{cached_song}", data={}, content_type="multipart/form-data"
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == "no_tab_file"


@pytest.mark.parametrize("extra", [1, 1 << 20])  # past the cap; past the envelope
def test_a_tab_over_the_size_cap_is_refused(client, cached_song, extra):
    data = GP5.ljust(limits.MAX_TAB_BYTES + extra, b"\0")

    response = _upload_tab(client, cached_song, "big.gp5", data)

    assert response.status_code == 413
    body = response.get_json()
    assert body["code"] == "tab_too_large"
    assert body["params"] == {"max_mb": 8}
    assert client.get(f"/api/tabs/{cached_song}").status_code == 404


def test_a_tab_at_the_size_cap_is_accepted(client, cached_song):
    data = GP5.ljust(limits.MAX_TAB_BYTES, b"\0")

    assert _upload_tab(client, cached_song, "big.gp5", data).status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", ""),
        ("get", ""),
        ("get", "/file"),
        ("post", "/delete"),
        ("post", "/settings"),
    ],
)
@pytest.mark.parametrize("key", ["f" + "0" * 64, "nope", "..", "F" + "0" * 64])
def test_tabs_of_unknown_songs_are_a_404(client, work_dir, method, path, key):
    if method == "post" and path == "":
        response = _upload_tab(client, key, "a.gp5", GP5)
    else:
        response = getattr(client, method)(f"/api/tabs/{key}{path}", json={})

    assert response.status_code == 404
    assert response.get_json()["code"] == "not_cached"


def test_tab_paths_cannot_leave_the_cache(client, cached_song):
    # Flask's router refuses an encoded slash before any route sees it.
    assert client.get("/api/tabs/..%2F..%2Fetc/file").status_code == 404
    assert _upload_tab(client, "..%2F..%2Fetc", "a.gp5", GP5).status_code == 404


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", ""), ("get", "/file"), ("post", "/delete"), ("post", "/settings")],
)
def test_a_song_without_a_tab_answers_tab_not_found(client, cached_song, method, path):
    response = getattr(client, method)(f"/api/tabs/{cached_song}{path}", json={})

    assert response.status_code == 404
    assert response.get_json()["code"] == "tab_not_found"


def test_a_tab_can_be_deleted(client, cached_song):
    _upload_tab(client, cached_song, "a.gp5", GP5)

    response = client.post(f"/api/tabs/{cached_song}/delete")

    assert response.get_json() == {"deleted": cached_song}
    assert client.get(f"/api/tabs/{cached_song}").status_code == 404
    assert not list((stem_cache.root() / cached_song).glob("tab.*"))
    assert stem_cache.lookup(cached_song) is not None  # the song stays


def test_a_tab_folder_is_set_indexed_and_forgotten(client, work_dir, tmp_path):
    folder = tmp_path / "Tabs"
    folder.mkdir()
    (folder / "Cached Song.gp5").write_bytes(GP5)
    (folder / "readme.txt").write_text("not a tab")

    assert client.get("/api/tabs/folder").get_json()["folder"] is None
    response = client.post("/api/tabs/folder", json={"folder": str(folder)})
    assert response.status_code == 200
    assert response.get_json() == {
        "folder": str(folder.resolve()),
        "files": 1,
        "found": True,
    }
    assert client.get("/api/tabs/folder").get_json()["files"] == 1
    assert (
        client.post("/api/tabs/folder", json={"folder": None}).get_json()["folder"]
        is None
    )


@pytest.mark.parametrize("folder", ["relative/folder", "C:/no/such/folder", ""])
def test_a_tab_folder_must_exist(client, work_dir, folder):
    response = client.post("/api/tabs/folder", json={"folder": folder})

    assert response.status_code == 400
    assert response.get_json()["code"] in ("tab_folder_missing", "invalid_field")
    assert client.get("/api/tabs/folder").get_json()["folder"] is None


def test_a_song_finds_its_tab_in_the_folder_and_imports_it(
    client, cached_song, tmp_path
):
    folder = tmp_path / "Tabs"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "Cached Song.gp5").write_bytes(GP5)
    (folder / "Another Tune.gp5").write_bytes(GP5)
    client.post("/api/tabs/folder", json={"folder": str(folder)})

    found = client.get(f"/api/tabs/{cached_song}/matches").get_json()
    imported = client.post(
        f"/api/tabs/{cached_song}/from-folder", json={"id": "sub/Cached Song.gp5"}
    )

    assert found["folder"] and found["auto"]
    assert [m["id"] for m in found["matches"]] == ["sub/Cached Song.gp5"]
    assert imported.status_code == 200
    assert imported.get_json()["source"] == "folder"
    assert client.get(f"/api/tabs/{cached_song}/file").data == GP5


def test_a_folder_s_tab_can_be_read_before_importing_it(client, work_dir, tmp_path):
    folder = tmp_path / "Tabs"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "Cached Song.gp5").write_bytes(GP5)
    (tmp_path / "outside.gp5").write_bytes(GP5)
    client.post("/api/tabs/folder", json={"folder": str(folder)})

    read = client.get(
        "/api/tabs/folder/file", query_string={"id": "sub/Cached Song.gp5"}
    )

    assert read.status_code == 200 and read.data == GP5
    for wrong in ("../outside.gp5", "missing.gp5", ""):
        response = client.get("/api/tabs/folder/file", query_string={"id": wrong})
        assert response.status_code == 404
        assert response.get_json()["code"] == "tab_not_in_folder"


def test_checking_the_folder_lists_the_drop_folder_and_the_songs_without_a_tab(
    client, cached_song, tmp_path
):
    headers = {"X-Stem-Remover": "1"}
    none = client.post("/api/tabs/folder/check", headers=headers)
    assert none.status_code == 404 and none.get_json()["code"] == "tab_folder_none"
    folder = tmp_path / "Tabs"
    (folder / "GP BAJADOS PARA PROCESAR").mkdir(parents=True)
    (folder / "GP BAJADOS PARA PROCESAR" / "Cached Song.gp5").write_bytes(GP5)
    client.post("/api/tabs/folder", json={"folder": str(folder)})

    found = client.post("/api/tabs/folder/check", headers=headers).get_json()

    assert found["inbox"] is True
    assert [f["name"] for f in found["inbox_files"]] == ["Cached Song.gp5"]
    assert found["untabbed"] == [cached_song]


def test_without_a_folder_a_song_has_no_matches(client, cached_song):
    found = client.get(f"/api/tabs/{cached_song}/matches").get_json()
    assert found == {"folder": False, "matches": [], "auto": False}


@pytest.mark.parametrize("file_id", ["../outside.gp5", "missing.gp5", "not-a-tab.gp5"])
def test_only_the_folder_s_tabs_can_be_imported(client, cached_song, tmp_path, file_id):
    folder = tmp_path / "Tabs"
    folder.mkdir()
    (tmp_path / "outside.gp5").write_bytes(GP5)
    (folder / "not-a-tab.gp5").write_bytes(b"MZ executable")
    client.post("/api/tabs/folder", json={"folder": str(folder)})

    response = client.post(f"/api/tabs/{cached_song}/from-folder", json={"id": file_id})

    assert response.status_code in (400, 404)
    code = response.get_json()["code"]
    assert code == (
        "tab_bad_content" if file_id == "not-a-tab.gp5" else "tab_not_in_folder"
    )
    assert client.get(f"/api/tabs/{cached_song}").status_code == 404


def test_tab_settings_merge_only_the_fields_sent(client, cached_song):
    _upload_tab(client, cached_song, "a.gp5", GP5)
    url = f"/api/tabs/{cached_song}/settings"

    assert client.post(url, json={"track": 3}).get_json()["track"] == 3
    merged = client.post(url, json={"nudge_beats": -2}).get_json()
    assert (merged["track"], merged["nudge_beats"]) == (3, -2)
    assert client.post(url, json={"second_track": 1}).get_json()["second_track"] == 1
    assert client.post(url, json={"track": None}).get_json()["track"] is None
    assert client.get(f"/api/tabs/{cached_song}").get_json() == {
        "source": "import",
        "ext": "gp5",
        "track": None,
        "second_track": 1,
        "nudge_beats": -2,
        "anchors": [],
    }


def test_tab_settings_saved_before_the_split_view_read_back_whole(client, cached_song):
    _upload_tab(client, cached_song, "a.gp5", GP5)
    (stem_cache.root() / cached_song / "tab.json").write_text(
        '{"source": "import", "ext": "gp5", "track": 2, "nudge_beats": 1}',
        encoding="utf-8",
    )

    assert client.get(f"/api/tabs/{cached_song}").get_json() == {
        "source": "import",
        "ext": "gp5",
        "track": 2,
        "second_track": None,
        "nudge_beats": 1,
        "anchors": [],
    }


@pytest.mark.parametrize(
    "body",
    [
        {"track": -1},
        {"track": 1.5},
        {"track": "1"},
        {"track": True},
        {"second_track": -1},
        {"second_track": "0"},
        {"nudge_beats": 65},
        {"nudge_beats": -65},
        {"nudge_beats": None},
        {"anchors": [[1000]]},
        {"anchors": [[-1, 2]]},
        {"anchors": [[1, "2"]]},
        {"anchors": [[1, 2]] * 33},
        {"ext": "gp"},  # only the page's settings can change
        {"source": "transcribed"},
    ],
)
def test_tab_settings_are_validated(client, cached_song, body):
    _upload_tab(client, cached_song, "a.gp5", GP5)

    response = client.post(f"/api/tabs/{cached_song}/settings", json=body)

    assert response.status_code == 400
    assert response.get_json()["code"] == "invalid_field"
    assert client.get(f"/api/tabs/{cached_song}").get_json()["nudge_beats"] == 0


def test_tab_posts_need_the_app_header(cached_song):
    response = server.app.test_client().post(f"/api/tabs/{cached_song}/delete")

    assert response.status_code == 403


def test_the_tab_goes_when_its_song_is_evicted(client, cached_song, monkeypatch):
    _upload_tab(client, cached_song, "a.gp5", GP5)
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, "0")

    stem_cache.evict()

    assert not (stem_cache.root() / cached_song).exists()
    assert client.get(f"/api/tabs/{cached_song}").status_code == 404


def test_the_tab_goes_when_its_song_is_deleted(client, cached_song):
    _upload_tab(client, cached_song, "a.gp5", GP5)

    client.post(f"/api/library/{cached_song}/delete")

    assert not (stem_cache.root() / cached_song).exists()


def test_trimming_variants_leaves_the_tab(client, cached_song, tmp_path):
    _upload_tab(client, cached_song, "a.gp5", GP5)
    stems = tmp_path / "variant"
    stem_cache.restore(cached_song, stem_cache.ORIGINAL, stems)

    for semitones in range(1, stem_cache.MAX_VARIANTS + 3):
        stem_cache.store(cached_song, stem_cache.variant_name(semitones), stems)

    variants = [d for d in (stem_cache.root() / cached_song).iterdir() if d.is_dir()]
    assert len(variants) == stem_cache.MAX_VARIANTS + 1  # trimming did run
    assert client.get(f"/api/tabs/{cached_song}/file").data == GP5


def test_a_preview_render_nobody_waits_for_is_dropped(cached_song, monkeypatch):
    """Key +1 renders; +2 waits in the queue; +3 is asked for: the page moved
    on, so +2 is dropped instead of holding +3 back for seconds (Q-09)."""
    rendering, release = threading.Event(), threading.Event()
    rendered = []
    real = server._render_variant

    def gated(key, variant, semitones, tempo):
        rendered.append(variant)
        if variant == "p+1":
            rendering.set()
            release.wait(10)
        return real(key, variant, semitones, tempo)

    monkeypatch.setattr(server, "_render_variant", gated)
    answers = {}

    def ask(semitones):
        browser = server.app.test_client()
        browser.environ_base["HTTP_X_STEM_REMOVER"] = "1"
        body = {"key": cached_song, "semitones": semitones}
        answers[semitones] = browser.post("/api/preview", json=body).status_code

    first = threading.Thread(target=ask, args=(1,))
    first.start()
    assert rendering.wait(10)
    second = threading.Thread(target=ask, args=(2,))
    second.start()
    deadline = time.monotonic() + 10  # never forever: a regression fails here
    while (cached_song, "p+2") not in server._renders:
        assert time.monotonic() < deadline, "the second preview never rendered"
        time.sleep(0.01)
    third = threading.Thread(target=ask, args=(3,))
    third.start()
    second.join(10)
    release.set()
    first.join(10)
    third.join(10)

    assert answers == {1: 200, 2: 409, 3: 200}
    assert rendered == ["p+1", "p+3"]


@pytest.mark.parametrize(
    "body",
    [
        {"key": "../../etc"},
        {"key": "y" + "a" * 64, "tempo": 210},
        {"key": "y" + "a" * 64, "semitones": 9},
    ],
)
def test_preview_rejects_bad_requests(client, work_dir, body):
    assert client.post("/api/preview", json=body).status_code == 400


def test_preview_of_an_unknown_song_is_a_404(client, work_dir):
    response = client.post("/api/preview", json={"key": "f" + "0" * 64})

    assert response.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/stems/{key}/original/kazoo.mp3",
        "/api/stems/{key}/original/vocals.flac",  # stored as MP3
        "/api/stems/{key}/original/vocals.wav",
        "/api/stems/{key}/p+3/vocals.mp3",  # not rendered
        "/api/stems/{key}/..%2F..%2Fmeta/vocals.flac",
        "/api/stems/{key}/original/..%2Fmeta.flac",
        # The guitar's L/C/R parts: only these names, of a split that exists.
        "/api/stems/{key}/guitar-split/left.mp3",  # never split
        "/api/stems/{key}/guitar-split/kazoo.mp3",
        "/api/stems/{key}/guitar-split/..%2F..%2Fmeta.mp3",
        "/api/stems/{key}/guitar-split/p+3/left.mp3",
        "/api/stems/{key}/guitar-split/..%2Fmeta/left.mp3",
        "/api/stems/" + "0" * 64 + "/guitar-split/left.mp3",  # no such song
    ],
)
def test_only_cached_stems_are_served(client, cached_song, path):
    assert client.get(path.format(key=cached_song)).status_code == 404


CROSS_SITE_FORM = {
    "data": {"options": '{"links": ["https://youtu.be/EvenfallW00"], "mode": "stems"}'},
    "content_type": "multipart/form-data",
}


@pytest.mark.parametrize(
    "headers",
    [
        # A hostile page's <form action="http://127.0.0.1:5000/api/process">:
        # the browser marks it cross-site and can't add custom headers.
        {"Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
        # Same request from an older browser without Sec-Fetch-* headers.
        {"Origin": "https://attacker.example"},
        # Even with the app header (impossible from a form), a foreign origin is refused.
        {"Origin": "https://attacker.example", "X-Stem-Remover": "1"},
        {"Sec-Fetch-Site": "same-site", "X-Stem-Remover": "1"},
    ],
)
def test_cross_site_requests_cannot_start_jobs(monkeypatch, headers):
    """CSRF: a page on another site could submit a multipart form to the local
    server and queue jobs (downloads, GPU, disk) in the user's name."""
    monkeypatch.setattr(jobstore, "jobs", {})
    hostile = server.app.test_client()  # no app header by default

    response = hostile.post("/api/process", headers=headers, **CROSS_SITE_FORM)

    assert response.status_code == 403
    assert jobstore.jobs == {}


@pytest.mark.parametrize(
    "path", ["/api/library/" + "a" * 64 + "/analysis", "/api/library", "/api/system"]
)
def test_cross_site_reads_of_the_api_are_refused(monkeypatch, path):
    """A page on another site (<img src=...>) once ran a song's analysis and
    could time the answer to learn which videos the user separated."""
    ran = []
    monkeypatch.setattr(server.analysis, "for_song", lambda *a, **k: ran.append(a))
    hostile = server.app.test_client()

    response = hostile.get(path, headers={"Sec-Fetch-Site": "cross-site"})

    assert response.status_code == 403 and response.get_json()["code"] == "cross_site"
    assert ran == []
    # The page itself, and a launcher's other port (same-site), still read it.
    for site in ("same-origin", "same-site", "none"):
        assert hostile.get(path, headers={"Sec-Fetch-Site": site}).status_code != 403


@pytest.mark.parametrize("path", ["/api/process", "/api/search", "/api/preview"])
def test_posts_without_the_app_header_are_refused(monkeypatch, path):
    monkeypatch.setattr(jobstore, "jobs", {})

    response = server.app.test_client().post(path, json={})

    assert response.status_code == 403


def test_same_origin_requests_from_the_app_pass(client):
    response = client.post(
        "/api/search",
        json={"query": ""},
        headers={"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"},
    )

    assert response.status_code == 400  # reached validation: not refused as CSRF


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/static/js/app.js",
        "/api/stems/{key}/original/vocals.mp3",
        "/api/stems/{key}/original/kazoo.mp3",  # a 404 must not leak either
        "/api/download/no-such-job",
    ],
)
def test_responses_cannot_be_loaded_by_other_sites(client, cached_song, path):
    """Stem keys are sha256(url): a page on another site could compute one and
    probe <audio src="http://127.0.0.1:5000/api/stems/<key>/..."> to learn which
    videos the user processed. CORP same-origin makes the browser refuse to load
    any of these responses into another site's page."""
    response = client.get(path.format(key=cached_song))

    assert response.headers.get("Cross-Origin-Resource-Policy") == "same-origin"
    assert "microphone=()" in response.headers.get("Permissions-Policy")


@pytest.mark.parametrize(
    ("path", "cache"),
    [
        ("/", "no-store"),
        ("/api/library", "no-store"),
        ("/api/download/no-such-job", "no-store"),
        ("/static/js/app.js", "no-cache"),  # revalidated by its ETag
        ("/api/stems/{key}/original/vocals.mp3", "no-cache"),
    ],
)
def test_api_answers_are_never_cached_and_files_revalidate(
    client, cached_song, path, cache
):
    response = client.get(path.format(key=cached_song))

    assert response.headers.get("Cache-Control") == cache


def test_a_nan_gain_is_refused_with_valid_json(client):
    """Python's json reads NaN; the 400 must not echo it back (invalid JSON)."""
    body = '{"links": ["https://youtu.be/EvenfallW00"], "gains": {"bass": NaN}}'

    response = client.post("/api/process", data=body, content_type="application/json")

    assert response.status_code == 400
    assert json.loads(response.get_data(as_text=True), parse_constant=_no_constant)
    assert response.get_json()["code"] == "invalid_field"


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def test_search_errors_do_not_leak_internals(client, monkeypatch):
    class BrokenYoutubeDL:
        def __init__(self, opts):
            pass

        def __enter__(self):
            raise RuntimeError(r"boom at C:\Users\someone\secret\yt_dlp\extractor.py")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(server.yt_dlp, "YoutubeDL", BrokenYoutubeDL)

    response = client.post("/api/search", json={"query": "song"})

    assert response.status_code == 502  # the upstream service failed, not us
    assert response.get_json() == {
        "error": "Could not search YouTube. Try again in a while.",
        "code": "search_failed",
        "params": {},
    }
    assert "secret" not in response.get_data(as_text=True)


def test_lookup_only_knows_stems_of_the_chosen_model(client, cached_song):
    link = "https://youtu.be/EvenfallW00"  # cached_song was separated by Demucs
    lookup = {"links": [link]}

    demucs = client.post("/api/stems/lookup", json=lookup)  # the default
    roformer = client.post(
        "/api/stems/lookup", json={**lookup, "model": models.ROFORMER}
    )

    assert demucs.get_json() == {"keys": [cached_song], "titles": ["Cached Song"]}
    assert roformer.get_json() == {"keys": [None], "titles": [None]}


@pytest.mark.parametrize(
    ("body", "expected"),
    [({}, models.DEMUCS), ({"model": models.ROFORMER}, models.ROFORMER)],
)
def test_process_passes_the_chosen_model_to_the_job(
    client, monkeypatch, body, expected
):
    received = []

    def fake_process_job(job_id, *args):
        received.append(args[-1])

    monkeypatch.setattr(server, "process_job", fake_process_job)
    job_id = client.post(
        "/api/process", json={"links": [_video(1)], **body}
    ).get_json()["job_id"]
    jobstore.jobs[job_id]["future"].result(timeout=10)

    assert received == [expected]
    assert jobstore.jobs[job_id]["model"] == expected


def test_the_zip_downloads_under_the_job_s_name(client, tmp_path):
    """Not "processed_audio.zip" every time: each result gets its own name,
    Unicode included (RFC 5987 filename*, with an ASCII fallback)."""
    zip_path = tmp_path / "result.zip"
    zip_path.write_bytes(b"PK\x05\x06" + b"\x00" * 18)  # an empty ZIP
    jobstore.jobs["done-job"] = {
        "status": "completed",
        "zip_path": str(zip_path),
        "zip_name": "Mi Canción ♪ NO VOCALS.zip",
    }

    response = client.get("/api/download/done-job")

    assert response.status_code == 200
    disposition = response.headers["Content-Disposition"]
    assert (
        "filename*=UTF-8''Mi%20Canci%C3%B3n%20%E2%99%AA%20NO%20VOCALS.zip"
        in disposition
    )
    assert disposition.startswith("attachment;")


def _finished_job(tmp_path, files):
    zip_path = tmp_path / "result.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    jobstore.jobs["done-job"] = {
        "status": "completed",
        "zip_path": str(zip_path),
        "zip_name": "Song NO VOCALS.zip",
    }


def test_a_single_result_downloads_as_itself_not_in_a_zip(client, tmp_path):
    _finished_job(tmp_path, {"Song NO VOCALS.mp3": b"ID3 mp3 bytes"})

    response = client.get("/api/download/done-job")

    assert response.status_code == 200
    assert response.data == b"ID3 mp3 bytes"
    assert response.mimetype == "audio/mpeg"
    assert response.headers["Content-Disposition"] == (
        'attachment; filename="Song NO VOCALS.mp3"'
    )
    response.close()


def test_several_results_download_as_one_zip(client, tmp_path):
    _finished_job(tmp_path, {"Song/vocals.mp3": b"a", "Song/drums.mp3": b"b"})

    response = client.get("/api/download/done-job")

    assert response.mimetype == "application/zip"
    assert "Song NO VOCALS.zip" in response.headers["Content-Disposition"]
    response.close()


class _FakeProbe:
    def __init__(self):
        pass

    def probe(self, link):
        if "AAAAAAAAAAA" in link:
            raise server.JobError(
                "Could not download", code="download_failed", url=link, detail="gone"
            )
        return {"title": "Sumo - <b>Mañana</b>", "duration": 241.0}


def test_a_pasted_link_gets_its_youtube_title(client, monkeypatch):
    monkeypatch.setattr(server, "YtDownloader", _FakeProbe)

    response = client.post(
        "/api/youtube/info", json={"link": "https://youtu.be/EvenfallW00"}
    )

    assert response.status_code == 200
    assert response.get_json() == {"title": "Sumo - <b>Mañana</b>", "duration": 241.0}


def test_youtube_info_refuses_other_links_and_reports_failures(client, monkeypatch):
    monkeypatch.setattr(server, "YtDownloader", _FakeProbe)

    bad = client.post("/api/youtube/info", json={"link": "https://example.com/x"})
    gone = client.post(
        "/api/youtube/info", json={"link": "https://youtu.be/AAAAAAAAAAA"}
    )

    assert bad.status_code == 400
    assert bad.get_json()["code"] == "invalid_link"
    assert gone.status_code == 502
    assert gone.get_json()["code"] == "download_failed"


def test_a_finished_job_logs_how_long_each_stage_took(monkeypatch, caplog):
    # Tracker created, download, separate, complete, and the total.
    clock = iter([0.0, 0.0, 2.0, 7.5, 7.5])
    monkeypatch.setattr(server.time, "monotonic", lambda: next(clock))

    class Quiet:
        def emit(self, *args, **kwargs):
            pass

    tracker = jobstore.ProgressTracker("job-t", Quiet(), {})
    with caplog.at_level("INFO", logger="stem_remover.jobstore"):
        tracker.update("download", 0, "fetching", "x")
        tracker.update("separate", 50, "separating", "x")
        tracker.update("levels", 100, "levels", "x")  # meters: not a stage
        tracker.update("complete", 100, "done", "x")

    assert "Job job-t complete after 7.5 s (download 2.0 s, separate 5.5 s)" in (
        caplog.text
    )


def test_a_full_queue_refuses_new_jobs_before_reading_uploads(
    client, work_dir, monkeypatch
):
    for i in range(limits.MAX_ACTIVE_JOBS):
        jobstore.jobs[f"busy-{i}"] = {"status": "queued" if i else "running"}
    saved = []
    monkeypatch.setattr(server, "_save_uploads", lambda *a: saved.append(a) or [])

    upload = client.post(
        "/api/separate",
        data={"options": "{}", "files": (io.BytesIO(b"RIFF"), "song.wav")},
        content_type="multipart/form-data",
    )
    export = client.post("/api/export", json={"songs": [{"key": "f" + "1" * 64}]})

    for response in (upload, export):
        assert response.status_code == 429
        assert response.get_json()["code"] == "queue_full"
        assert response.get_json()["params"] == {"max": limits.MAX_ACTIVE_JOBS}
    assert saved == []


def test_trusted_types_are_required_and_no_policy_may_be_made(client):
    """The page has no HTML sink left; the browser refuses any new one."""
    policy = client.get("/").headers["Content-Security-Policy"]

    assert "require-trusted-types-for 'script'" in policy
    assert "trusted-types 'none'" in policy


def test_anchors_put_by_hand_are_kept_with_the_tab(client, cached_song):
    _upload_tab(client, cached_song, "a.gp5", GP5)
    url = f"/api/tabs/{cached_song}/settings"

    merged = client.post(
        url, json={"anchors": [[1500.5, 12.25], [9000, 40]]}
    ).get_json()

    assert merged["anchors"] == [[1500.5, 12.25], [9000, 40]]
    assert (
        client.get(f"/api/tabs/{cached_song}").get_json()["anchors"]
        == merged["anchors"]
    )
    assert client.post(url, json={"anchors": []}).get_json()["anchors"] == []


def test_the_library_folder_can_be_changed_when_nothing_runs(
    client, cached_song, tmp_path, monkeypatch
):
    before = client.get("/api/library/folder").get_json()
    assert before["is_default"] and before["folder"] == before["default"]
    monkeypatch.setattr(jobstore, "jobs", {"j": {"status": "running"}})
    busy = client.post("/api/library/folder", json={"folder": str(tmp_path / "Music")})
    assert busy.status_code == 409 and busy.get_json()["code"] == "jobs_running"
    monkeypatch.setattr(jobstore, "jobs", {})
    relative = client.post("/api/library/folder", json={"folder": "Music"})
    assert (
        relative.status_code == 400
        and relative.get_json()["code"] == "folder_not_absolute"
    )

    moved = client.post("/api/library/folder", json={"folder": str(tmp_path / "Music")})

    assert moved.status_code == 200 and moved.get_json()["moved"] == 1
    assert [s["key"] for s in client.get("/api/library").get_json()["songs"]] == [
        cached_song
    ]
    assert not client.get("/api/library/folder").get_json()["is_default"]
    assert (
        client.post("/api/library/folder", json={"folder": ""}).get_json()["moved"] == 1
    )


def test_api_errors_are_json_with_a_code(client, monkeypatch):
    """ADR 0002: the page translates codes; a 404, a 405 or an uncaught error
    once came back as Werkzeug's HTML."""
    missing = client.get("/api/nothing/here")
    assert missing.status_code == 404 and missing.get_json()["code"] == "not_found"
    wrong = client.get("/api/quit")
    assert wrong.status_code == 405
    assert wrong.get_json()["code"] == "method_not_allowed"

    def broken():
        raise RuntimeError("C:/Users/someone/secret/path")

    monkeypatch.setattr(server.stem_cache, "usage", broken)
    monkeypatch.setitem(server.app.config, "PROPAGATE_EXCEPTIONS", False)
    failed = client.get("/api/cache")
    assert failed.status_code == 500
    assert failed.get_json() == {
        "error": "Unexpected error (see the server log).",
        "code": "unexpected",
        "params": {},
    }
