import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from stem_remover import audio, limits, models, paths, stem_cache
from stem_remover.errors import JobError
from stem_remover.stems import STEMS

SR = 44_100
KEY = "y" + "a" * 64
OTHER = "f" + "b" * 64


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    return tmp_path


def _stems(folder, seconds=1.0, loud=1.0, seed=0):
    """Float32 stems as Demucs writes them; `loud` above 1.0 makes them clip."""
    rng = np.random.default_rng(seed)
    folder.mkdir(parents=True, exist_ok=True)
    data = {}
    for stem in STEMS:
        x = (rng.uniform(-1, 1, (int(SR * seconds), 2)) * loud).astype(np.float32)
        sf.write(str(folder / f"{stem}.wav"), x, SR, subtype="FLOAT")
        data[stem] = x
    return data


def _age(key, seconds):
    """Pretend a cached song was last used `seconds` ago."""
    folder = stem_cache.root() / key
    then = time.time() - seconds
    os.utime(folder, (then, then))


def _tones(folder, seconds=1.0, loud=1.0):
    """Stems of a few steady tones each (music-like: MP3 codes noise poorly)."""
    t = np.arange(int(SR * seconds)) / SR
    folder.mkdir(parents=True, exist_ok=True)
    data = {}
    for i, stem in enumerate(STEMS):
        x = sum(np.sin(2 * np.pi * f * (i + 1) * t) for f in (110, 220.5, 441))
        x = np.stack([x, np.roll(x, 7)], axis=1)
        x = (x / np.abs(x).max() * loud).astype(np.float32)
        sf.write(str(folder / f"{stem}.wav"), x, SR, subtype="FLOAT")
        data[stem] = x
    return data


def _snr_db(x, y):
    return 10 * np.log10(np.mean(x**2) / np.mean((y - x) ** 2))


def test_restored_stems_match_what_was_stored_even_above_full_scale(work):
    original = _tones(work / "demucs", loud=1.7)

    assert stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    out = stem_cache.restore(KEY, "original", work / "restored")

    assert stem_cache.variant_info(KEY, "original")["scale"] > 1.7
    for stem, x in original.items():
        y, sr = sf.read(str(out / f"{stem}.wav"), dtype="float32")
        assert sr == SR and sf.info(str(out / f"{stem}.wav")).subtype == "FLOAT"
        assert y.shape == x.shape  # to the sample: the encoder's delay is dropped
        assert _snr_db(x, y) > 30  # MP3 320 coding noise, nothing else
        assert abs(np.abs(y).max() / 1.7 - 1) < 0.05  # the level is put back


def test_stems_are_stored_as_mp3_320(work):
    _stems(work / "demucs")

    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)

    path = stem_cache.stem_path(KEY, "original", "vocals")
    assert path.suffix == ".mp3" and path.read_bytes()[:3] == b"ID3"  # LAME tag
    assert stem_cache.variant_info(KEY, "original")["format"] == "mp3"


def _store_as_flac(key, folder, title="Song"):
    """A variant as the cache stored it before MP3: 24-bit FLACs, no "format"."""
    data = _tones(folder, loud=0.5)
    variant = stem_cache.root() / key / "original"
    variant.mkdir(parents=True)
    for stem, x in data.items():
        sf.write(str(variant / f"{stem}.flac"), x, SR, format="FLAC", subtype="PCM_24")
    (variant / "meta.json").write_text(
        f'{{"scale": 1.0, "frames": {len(x)}, "samplerate": {SR}}}', encoding="utf-8"
    )
    (variant.parent / "meta.json").write_text(
        f'{{"title": "{title}", "duration": 1.0}}', encoding="utf-8"
    )
    return data


def test_songs_cached_as_flac_still_restore(work):
    data = _store_as_flac(KEY, work / "src")

    assert stem_cache.has(KEY, "original")
    assert stem_cache.stem_path(KEY, "original", "bass").suffix == ".flac"
    out = stem_cache.restore(KEY, "original", work / "out")
    y, _ = sf.read(str(out / "bass.wav"), dtype="float32")
    assert np.abs(y - data["bass"]).max() < 1e-5


def test_old_flac_songs_are_converted_to_mp3_keeping_their_place(work):
    data = _store_as_flac(KEY, work / "src")
    variant = stem_cache.root() / KEY / "original"
    os.utime(variant, (1000, 1000))

    assert stem_cache.convert_old() == 1

    assert stem_cache.has(KEY, "original")
    assert sorted(p.suffix for p in variant.iterdir()) == [".json"] + [".mp3"] * 6
    assert variant.stat().st_mtime == 1000  # still as old for eviction
    out = stem_cache.restore(KEY, "original", work / "out")
    y, _ = sf.read(str(out / "bass.wav"), dtype="float32")
    assert y.shape == data["bass"].shape and _snr_db(data["bass"], y) > 30
    assert stem_cache.convert_old() == 0  # nothing left


def test_a_song_in_use_is_converted_on_a_later_start(work):
    _store_as_flac(KEY, work / "src")

    with stem_cache.pinned(KEY):
        assert stem_cache.convert_old() == 0

    assert stem_cache.stem_path(KEY, "original", "bass").suffix == ".flac"
    assert stem_cache.convert_old() == 1


def test_lookup_knows_a_song_only_once_its_original_stems_are_stored(work):
    _stems(work / "demucs")
    assert stem_cache.lookup(KEY) is None

    stem_cache.store(KEY, "original", work / "demucs", "Song", 61.5)

    assert stem_cache.lookup(KEY) == {"title": "Song", "duration": 61.5, "model": None}
    assert stem_cache.lookup(OTHER) is None


def test_a_song_keeps_its_artist_and_track(work):
    _stems(work / "demucs")
    tags = {"artist": "Band", "track": "Song", "other": "dropped"}

    stem_cache.store(KEY, "original", work / "demucs", "Band - Song", 61.5, None, tags)

    meta = stem_cache.lookup(KEY)
    assert (meta["artist"], meta["track"]) == ("Band", "Song")
    assert "other" not in meta


def test_a_full_disk_skips_the_cache(work, monkeypatch):
    _stems(work / "demucs")
    monkeypatch.setattr(limits, "free_disk_bytes", lambda path: 0)

    assert not stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    assert stem_cache.lookup(KEY) is None


def test_free_space_is_measured_where_the_library_is(work, monkeypatch):
    _stems(work / "demucs")
    stem_cache.set_library_dir(str(work / "library"))
    library = stem_cache.root()
    monkeypatch.setattr(  # the job files' disk has room; the library's doesn't
        limits, "free_disk_bytes", lambda path: 0 if path == library else 1 << 40
    )

    assert not stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)


def test_least_recently_used_songs_are_evicted_first(work, monkeypatch):
    _stems(work / "demucs")
    for i, key in enumerate(["y" + c * 64 for c in "123"]):
        stem_cache.store(key, "original", work / "demucs", f"Song {i}", 1.0)
        _age(key, 100 - i)
    stem_cache.restore("y" + "1" * 64, "original", work / "out")  # used again
    one_song = sum(
        f.stat().st_size for f in (stem_cache.root() / ("y" + "1" * 64)).rglob("*")
    )
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, str(2.5 * one_song / (1 << 30)))

    stem_cache.evict()

    kept = {
        key[1] for key in (d.name for d in stem_cache.root().iterdir()) if key[0] == "y"
    }
    assert kept == {"1", "3"}


def test_storing_a_variant_never_evicts_its_own_song(work, monkeypatch):
    """The song being stored is the least recently used one here, and the cap
    leaves room for one song only: the other song goes, never this one."""
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    stem_cache.store(OTHER, "original", work / "demucs", "Other", 1.0)
    _age(KEY, 100)
    one_song = sum(f.stat().st_size for f in (stem_cache.root() / KEY).rglob("*"))
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, str(1.5 * one_song / (1 << 30)))

    assert stem_cache.store(KEY, "p+2", work / "demucs")

    assert stem_cache.has(KEY, "original")
    assert stem_cache.has(KEY, "p+2")
    assert not stem_cache.has(OTHER, "original")


def _bytes(key, variant=""):
    folder = stem_cache.root() / key / variant
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())


def test_variants_are_evicted_before_any_original(work, monkeypatch):
    """A variant renders again in seconds; an original costs a separation. So
    the old song's original stays and the recent song's variants go."""
    _stems(work / "demucs")
    stem_cache.store(OTHER, "original", work / "demucs", "Old", 1.0)
    _age(OTHER, 100)
    stem_cache.store(KEY, "original", work / "demucs", "New", 1.0)
    stem_cache.store(KEY, "p+2", work / "demucs")
    stem_cache.store(KEY, "t85", work / "demucs")
    room = _bytes(OTHER) + _bytes(KEY, "original") + _bytes(KEY, "t85")
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, str((room + 1000) / (1 << 30)))

    stem_cache.evict()

    assert stem_cache.has(OTHER, "original")
    assert stem_cache.has(KEY, "original")
    assert not stem_cache.has(KEY, "p+2")  # the variant used least recently
    assert stem_cache.has(KEY, "t85")


def test_a_song_being_restored_is_never_evicted(work, monkeypatch):
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    decoding, release = threading.Event(), threading.Event()
    decode = stem_cache._decode

    def slow_decode(*args):
        decoding.set()
        release.wait(5)
        decode(*args)

    monkeypatch.setattr(stem_cache, "_decode", slow_decode)
    reader = threading.Thread(
        target=stem_cache.restore, args=(KEY, "original", work / "out")
    )
    reader.start()
    assert decoding.wait(5)
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, "0")

    stem_cache.evict()

    assert stem_cache.has(KEY, "original")
    release.set()
    reader.join(5)
    assert (work / "out" / "vocals.wav").is_file()
    stem_cache.evict()  # no longer in use: now it goes
    assert not stem_cache.has(KEY, "original")


def test_restoring_a_variant_the_cache_dropped_says_so(work):
    with pytest.raises(JobError) as exc_info:
        stem_cache.restore(KEY, "p+2", work / "out")

    assert exc_info.value.code == "not_cached"


def test_a_preview_never_waits_for_a_store_to_encode(work, monkeypatch):
    """touch() runs for every stem a preview loads; it used to wait for the
    global lock while another song was being encoded (1 s measured)."""
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    encoding, release = threading.Event(), threading.Event()
    encode = stem_cache._encode

    def slow_encode(*args):
        encoding.set()
        release.wait(5)
        encode(*args)

    monkeypatch.setattr(stem_cache, "_encode", slow_encode)
    writer = threading.Thread(
        target=stem_cache.store, args=(OTHER, "original", work / "demucs", "Other")
    )
    writer.start()
    try:
        assert encoding.wait(5)
        started = time.perf_counter()
        stem_cache.touch(KEY, "original")
        # Waiting would take the encode's 5 s: 2 s leaves a slow runner room.
        assert time.perf_counter() - started < 2
    finally:
        release.set()
        writer.join(5)
    assert stem_cache.has(OTHER, "original")


def test_a_song_whose_description_was_lost_is_repaired_when_stored_again(work):
    """A truncated meta.json hid the song from the library for good, and
    storing it again returned early without fixing it."""
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 61.5)
    (stem_cache.root() / KEY / "meta.json").write_text('{"title": "So', "utf-8")
    assert stem_cache.lookup(KEY) is None

    assert stem_cache.store(KEY, "original", work / "demucs", "Song", 61.5)

    assert stem_cache.lookup(KEY) == {"title": "Song", "duration": 61.5, "model": None}


def test_only_the_latest_variants_are_kept_besides_the_original(work):
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    names = [f"p+{n}" for n in range(1, stem_cache.MAX_VARIANTS + 2)]
    for age, name in zip(range(len(names), 0, -1), names, strict=True):
        stem_cache.store(KEY, name, work / "demucs")
        folder = stem_cache.root() / KEY / name
        os.utime(folder, (time.time() - age, time.time() - age))
    stem_cache.store(KEY, "t85", work / "demucs")

    assert stem_cache.has(KEY, "original")
    assert not stem_cache.has(KEY, names[0])  # the oldest variant
    assert stem_cache.has(KEY, "t85")


@pytest.mark.parametrize(
    ("semitones", "tempo", "name"),
    [(0, 100, "original"), (2, 100, "p+2"), (0, 85, "t85"), (-3, 85, "p-3t85")],
)
def test_variant_names(semitones, tempo, name):
    assert stem_cache.variant_name(semitones, tempo) == name
    assert stem_cache.is_variant(name)


@pytest.mark.parametrize("bad", ["", "..", "p+2/../x", "P+2", "t", "original/"])
def test_paths_cannot_be_smuggled_in(bad):
    assert not stem_cache.is_variant(bad)
    assert not stem_cache.is_key(bad)
    with pytest.raises(ValueError):
        stem_cache.has(KEY, bad)
    with pytest.raises(ValueError):
        stem_cache.has(bad, "original")


def test_keys_come_from_the_link_or_the_file_bytes(tmp_path):
    a, b, c = tmp_path / "a.mp3", tmp_path / "b.mp3", tmp_path / "c.mp3"
    a.write_bytes(b"same audio")
    b.write_bytes(b"same audio")
    c.write_bytes(b"other audio")

    for model in models.LABELS:
        assert stem_cache.key_for_file(a, model) == stem_cache.key_for_file(b, model)
        assert stem_cache.key_for_file(a, model) != stem_cache.key_for_file(c, model)
        url = "https://www.youtube.com/watch?v=EvenfallW00"
        assert stem_cache.is_key(stem_cache.key_for_url(url, model))
        assert stem_cache.key_for_url(url, model) != stem_cache.key_for_url(
            url.lower(), model
        )


def test_each_model_has_its_own_keys(tmp_path):
    """Else Demucs stems cached earlier would be served as BS-RoFormer's."""
    song = tmp_path / "a.mp3"
    song.write_bytes(b"same audio")
    url = "https://www.youtube.com/watch?v=EvenfallW00"

    assert stem_cache.key_for_url(url, models.DEMUCS) != stem_cache.key_for_url(
        url, models.ROFORMER
    )
    assert stem_cache.key_for_file(song, models.DEMUCS) != stem_cache.key_for_file(
        song, models.ROFORMER
    )
    assert stem_cache.is_key(stem_cache.key_for_file(song, models.ROFORMER))


def test_demucs_keys_are_the_ones_from_before_there_were_two_models(tmp_path):
    """Stems cached by earlier versions must still be found."""
    song = tmp_path / "a.mp3"
    song.write_bytes(b"same audio")
    url = "https://www.youtube.com/watch?v=EvenfallW00"

    assert stem_cache.key_for_url(url, models.DEMUCS) == (
        "y" + hashlib.sha256(url.encode()).hexdigest()
    )
    assert stem_cache.key_for_file(song, models.DEMUCS) == (
        "f" + hashlib.sha256(b"same audio").hexdigest()
    )


def test_the_library_lists_cached_songs_newest_first(work, tmp_path):
    for key, title, model, used in [
        (KEY, "Old", "htdemucs_6s", 1_000),
        (OTHER, "New", "bs_roformer_sw", 2_000),
    ]:
        _stems(tmp_path / title)
        stem_cache.store(key, "original", tmp_path / title, title, 60.0, model)
        os.utime(stem_cache.root() / key, (used, used))
    (stem_cache.root() / ("y" + "c" * 64)).mkdir()  # half-written: no stems
    (stem_cache.root() / stem_cache.TMP).mkdir(exist_ok=True)  # not a song

    assert stem_cache.library() == [
        {"key": OTHER, "title": "New", "duration": 60.0, "model": "bs_roformer_sw",
         "artist": "", "track": "New", "cover": False},
        {"key": KEY, "title": "Old", "duration": 60.0, "model": "htdemucs_6s",
         "artist": "", "track": "Old", "cover": False},
    ]  # fmt: skip


def test_the_library_gives_the_artist_youtube_named(work, tmp_path):
    _stems(tmp_path / "a")
    stem_cache.store(
        KEY, "original", tmp_path / "a", "Song", 60.0, "bs_roformer_sw",
        tags={"artist": "Band", "track": "Song"},
    )  # fmt: skip

    assert stem_cache.library()[0]["artist"] == "Band"


def test_an_empty_cache_has_an_empty_library(work):
    assert stem_cache.library() == []


def test_a_song_is_deleted_with_all_its_variants_unless_in_use(work):
    _stems(work / "demucs")
    stem_cache.store(KEY, "original", work / "demucs", "Song", 1.0)
    stem_cache.store(KEY, "p+2", work / "demucs")

    with stem_cache.pinned(KEY):
        assert not stem_cache.remove(KEY)  # being read: kept
    assert stem_cache.has(KEY, "original")

    assert stem_cache.remove(KEY)
    assert not (stem_cache.root() / KEY).exists()
    assert stem_cache.library() == []


def test_the_limit_set_from_the_page_is_kept_and_evicts_at_once(work, monkeypatch):
    monkeypatch.delenv(stem_cache.MAX_GB_ENV, raising=False)
    _stems(work / "demucs")
    for i, key in enumerate(["y" + c * 64 for c in "12"]):
        stem_cache.store(key, "original", work / "demucs", f"Song {i}", 1.0)
        _age(key, 100 - i)
    one_song = stem_cache.usage()["bytes"] / 2
    assert stem_cache.usage()["songs"] == 2 and not stem_cache.usage()["fixed"]
    monkeypatch.setattr(stem_cache, "LIMIT_GB_MIN", 0)  # tiny songs: a tiny limit

    stem_cache.set_limit_gb(1.5 * one_song / (1 << 30))

    assert [s["title"] for s in stem_cache.library()] == ["Song 1"]  # the older went
    assert stem_cache.max_bytes() == int(1.5 * one_song)
    monkeypatch.setenv(stem_cache.MAX_GB_ENV, "40")  # the environment wins
    assert stem_cache.usage()["fixed"] and stem_cache.max_bytes() == 40 << 30


def test_a_saved_limit_that_makes_no_sense_is_ignored(work, monkeypatch):
    monkeypatch.delenv(stem_cache.MAX_GB_ENV, raising=False)
    settings = paths.work_dir() / "settings.json"
    settings.parent.mkdir(parents=True, exist_ok=True)
    for junk in (
        '{"cache_gb": true}',
        '{"cache_gb": -3}',
        '{"cache_gb": "9"}',
        "[1]",
        "{",
    ):
        settings.write_text(junk, encoding="utf-8")
        assert stem_cache.max_bytes() == stem_cache.DEFAULT_MAX_GB << 30


def test_a_stem_near_silence_is_stored_small_and_whole(work):
    data = _tones(work / "demucs", seconds=3.0)
    quiet = data["piano"] * 10 ** (-60 / 20) / np.sqrt(np.mean(data["piano"] ** 2))
    sf.write(str(work / "demucs" / "piano.wav"), quiet, SR, subtype="FLOAT")

    stem_cache.store(KEY, "original", work / "demucs", "Song", 3.0)

    piano = stem_cache.stem_path(KEY, "original", "piano").stat().st_size
    vocals = stem_cache.stem_path(KEY, "original", "vocals").stat().st_size
    assert piano < vocals / 3  # variable bitrate where there is nothing to code
    out = stem_cache.restore(KEY, "original", work / "out")
    y, _ = sf.read(str(out / "piano.wav"), dtype="float32")
    assert y.shape == quiet.shape  # still sample-exact
    noise = 10 * np.log10(np.mean((y - quiet) ** 2) + 1e-30)
    assert noise < -80  # dBFS: nothing anyone hears


def test_a_quiet_stem_lame_cannot_code_variably_is_kept_at_320(work, monkeypatch):
    # LAME 3.100's V0 aborted on some real piano stems: they are kept anyway.
    data = _tones(work / "demucs", seconds=3.0)
    quiet = data["piano"] * 10 ** (-60 / 20) / np.sqrt(np.mean(data["piano"] ** 2))
    sf.write(str(work / "demucs" / "piano.wav"), quiet, SR, subtype="FLOAT")
    real_run = audio._run
    tried = []

    def lame_fails_on_vbr(cmd, timeout, cancel=None):
        if "-q:a" in cmd:
            tried.append(cmd[-1])
            return subprocess.CompletedProcess(
                cmd, 1, b"", b"Assertion failed: vbrsf[sfb] >= vbrsfmin[sfb]"
            )
        return real_run(cmd, timeout, cancel)

    monkeypatch.setattr(audio, "_run", lame_fails_on_vbr)

    assert stem_cache.store(KEY, "original", work / "demucs", "Song", 3.0)

    assert [Path(p).name for p in tried] == ["piano.mp3"]
    out = stem_cache.restore(KEY, "original", work / "out")
    y, _ = sf.read(str(out / "piano.wav"), dtype="float32")
    assert y.shape == quiet.shape
    assert 10 * np.log10(np.mean((y - quiet) ** 2) + 1e-30) < -80


def test_the_loudest_second_is_measured(work):
    t = np.arange(SR * 3) / SR
    x = np.zeros((SR * 3, 2), np.float32)
    x[SR : 2 * SR] = 0.1 * np.sin(2 * np.pi * 440 * t[:SR])[:, None]
    sf.write(str(work / "x.wav"), x, SR, subtype="FLOAT")

    assert stem_cache.loudest_second_db(work / "x.wav") == pytest.approx(-23.0, abs=0.1)


@pytest.mark.parametrize(
    ("meta", "names"),
    [
        ({"title": "Mara Quill - Don't Wait On Tomorrow's Rain (Official Audio)"}, ("Mara Quill", "Don't Wait On Tomorrow's Rain")),
        ({"title": "Nightjar - Freak Show (Remastered) (Audio)"}, ("Nightjar", "Freak Show")),
        ({"title": "Rust N' Lanterns - Child O' The Rain [HD]"}, ("Rust N' Lanterns", "Child O' The Rain")),
        ({"title": "Farolá – En El Andén De San Blás (Video Oficial)"}, ("Farolá", "En El Andén De San Blás")),
        ({"title": "Mr. Evenfall", "artist": "The Evenfall"}, ("Evenfall", "Mr. Evenfall")),
        ({"title": "The Evenfall - Mr. Evenfall (Official Music Video)", "artist": "The Evenfall"},
         ("Evenfall", "Mr. Evenfall")),
        ({"title": "x", "artist": "Band", "track": "Song"}, ("Band", "Song")),
        ({"title": "Freak Show (Remastered)"}, ("", "Freak Show")),
        ({"title": "Artist - Song.flac"}, ("Artist", "Song")),
        ({"title": "Live at Wembley (Remastered)"}, ("", "Live at Wembley")),
        ({"title": "x", "artist": "The Evenfall", "track": "It Must Not Rain (Remastered 2009)"},
         ("Evenfall", "It Must Not Rain")),
        ({"title": "The Evenfall - Evenfall, Pt. II - Mono Version"},
         ("Evenfall", "Evenfall, Pt. II")),
        ({"title": "01 - The Evenfall - Mind On The Run [Album Version].mp3"}, ("Evenfall", "Mind On The Run")),
        ({"title": "The Fall Of Men (2019 Mix)", "artist": "The Evenfall"}, ("Evenfall", "The Fall Of Men (2019 Mix)")),
        ({"title": "Evenfall - It Must Not Rain", "artist": "The Evenfall"},
         ("Evenfall", "It Must Not Rain")),
    ],
)  # fmt: skip
def test_songs_are_named_by_artist_and_track(meta, names):
    assert stem_cache.song_names(meta) == names


def test_names_given_by_the_user_come_first_part_by_part():
    meta = {"title": "Quill - Freak'", "artist": "Mara Quill", "track": "Freak'"}

    assert stem_cache.song_names({**meta, "names": {"track": "Freak' Show"}}) == (
        "Mara Quill",
        "Freak' Show",
    )
    assert stem_cache.song_names({**meta, "names": {"artist": "Quill"}}) == (
        "Quill",
        "Freak'",
    )
    assert stem_cache.song_names({**meta, "names": "junk"}) == ("Mara Quill", "Freak'")


def test_names_given_by_the_user_are_kept_as_written():
    meta = {
        "title": "x",
        "artist": "The Evenfall",
        "track": "The Waiting Room (Remastered)",
    }

    assert stem_cache.song_names(meta) == ("Evenfall", "The Waiting Room")
    assert stem_cache.song_names(
        {
            **meta,
            "names": {
                "artist": "The Evenfall",
                "track": "The Waiting Room (Remastered)",
            },
        }
    ) == ("The Evenfall", "The Waiting Room (Remastered)")


def test_a_video_id_in_the_tags_is_not_kept(work, tmp_path):
    """Covers are only imported now: nothing needs a link's video id."""
    _stems(tmp_path / "a")
    stem_cache.store(
        KEY, "original", tmp_path / "a", "Song", 1.0, None, {"video_id": "EvenfallW00"}
    )
    assert "video_id" not in stem_cache.lookup(KEY)


def test_the_library_moves_to_a_folder_picked_and_back(work, tmp_path, monkeypatch):
    _stems(tmp_path / "a")
    stem_cache.store(KEY, "original", tmp_path / "a", "Song", 1.0)
    stem_cache.write_cover(KEY, b"\xff\xd8\xff" + b"\0" * 10)
    target = tmp_path / "Music" / "stems"

    result = stem_cache.set_library_dir(str(target))

    assert result == {"folder": str(target.resolve()), "moved": 1, "kept": 0}
    assert stem_cache.root() == target.resolve() and stem_cache.has(KEY, "original")
    assert (
        stem_cache.cover_path(KEY).parent.parent == target.resolve()
    )  # the song's files go along
    assert not stem_cache.default_root().exists()
    back = stem_cache.set_library_dir(None)
    assert back["moved"] == 1 and stem_cache.root() == stem_cache.default_root()
    assert stem_cache.lookup(KEY)["title"] == "Song"


def test_a_folder_that_cant_be_used_is_refused(work, tmp_path):
    _stems(tmp_path / "a")
    stem_cache.store(KEY, "original", tmp_path / "a", "Song", 1.0)
    for folder, code in [
        ("relative/stems", "folder_not_absolute"),
        (str(stem_cache.root() / "inside"), "folder_nested"),
        (str(stem_cache.root().parent), "folder_nested"),
    ]:
        with pytest.raises(stem_cache.FolderError) as caught:
            stem_cache.set_library_dir(folder)
        assert caught.value.code == code
    with stem_cache.pinned(KEY), pytest.raises(stem_cache.FolderError) as caught:
        stem_cache.set_library_dir(str(tmp_path / "elsewhere"))
    assert caught.value.code == "song_in_use"
    assert stem_cache.has(KEY, "original")  # nothing moved


def test_a_song_the_new_folder_has_already_stays_where_it_was(work, tmp_path):
    _stems(tmp_path / "a")
    stem_cache.store(KEY, "original", tmp_path / "a", "Song", 1.0)
    target = tmp_path / "Music"
    (target / KEY).mkdir(parents=True)

    result = stem_cache.set_library_dir(str(target))

    assert result["kept"] == 1 and result["moved"] == 0
    assert (stem_cache.default_root() / KEY / "meta.json").is_file()


def _listed(key, title, **meta):
    """A song the library lists (has() only looks for the files)."""
    variant = stem_cache.root() / key / "original"
    variant.mkdir(parents=True)
    for stem in STEMS:
        (variant / f"{stem}.mp3").write_bytes(b"")
    (variant / "meta.json").write_text('{"format": "mp3"}', encoding="utf-8")
    (variant.parent / "meta.json").write_text(
        json.dumps({"title": title, "duration": 1.0, **meta}), encoding="utf-8"
    )


def test_a_song_is_found_in_the_library_by_artist_and_track():
    _listed(KEY, "The Evenfall - Freak Show (Official Video)")
    _listed(OTHER, "Pré.mp3")

    found = stem_cache.same_songs(
        [
            "THE EVENFALL – freak show [HD]",  # another video of it
            "Freak Show.flac",  # a file that doesn't say the artist
            "Nightjar - Freak Show",  # another band's song of that name
            "pre!",  # accents, case and punctuation aside
            "The Evenfall - It Must Not Rain",
            "",
        ]
    )

    assert [[m["key"] for m in songs] for songs in found] == [
        [KEY],
        [KEY],
        [],
        [OTHER],
        [],
        [],
    ]
    assert found[0][0] == {
        "key": KEY,
        "artist": "Evenfall",
        "track": "Freak Show",
        "model": None,
    }


def test_a_renamed_song_is_found_under_its_new_names():
    _listed(KEY, "video 123", names={"artist": "Mara Quill", "track": "Freak Show"})

    assert stem_cache.same_songs(["Mara Quill - Freak Show, Freak Show Again"]) == [[]]
    assert [
        m["key"] for m in stem_cache.same_songs(["Mara Quill - Freak show"])[0]
    ] == [KEY]


def _two_songs(tmp_path):
    for key in (KEY, OTHER):
        _stems(tmp_path / key)
        stem_cache.store(key, "original", tmp_path / key, "Song", 1.0)


def test_a_move_to_another_disk_that_fails_halfway_loses_nothing(
    work, tmp_path, monkeypatch
):
    # A partial copy once counted as "kept" on the retry: the song broke in
    # the new folder and its full copy was left behind, out of the library.
    _two_songs(tmp_path)
    target = tmp_path / "Music"
    monkeypatch.setattr(stem_cache, "_same_disk", lambda a, b: False)
    copy, calls = shutil.copytree, []

    def failing_copy(source, dest, *args, **kwargs):
        if str(dest).endswith(".partial"):  # a song (copytree recurses through here)
            calls.append(source)
            if len(calls) == 2:
                copy(source, dest, *args, **kwargs)
                raise OSError(28, "No space left on device")
        return copy(source, dest, *args, **kwargs)

    monkeypatch.setattr(stem_cache.shutil, "copytree", failing_copy)
    with pytest.raises(stem_cache.FolderError) as caught:
        stem_cache.set_library_dir(str(target))

    assert caught.value.code == "folder_move_failed"
    assert stem_cache.root() == stem_cache.default_root()
    assert stem_cache.has(KEY, "original") and stem_cache.has(OTHER, "original")
    assert list(target.iterdir()) == []  # no copy left behind

    monkeypatch.setattr(stem_cache.shutil, "copytree", copy)
    result = stem_cache.set_library_dir(str(target))  # the retry moves both
    assert result["moved"] == 2 and result["kept"] == 0
    assert stem_cache.has(KEY, "original") and stem_cache.has(OTHER, "original")
    assert not (stem_cache.default_root() / KEY).exists()


def test_a_move_to_a_disk_without_room_is_refused(work, tmp_path, monkeypatch):
    _two_songs(tmp_path)
    monkeypatch.setattr(stem_cache, "_same_disk", lambda a, b: False)
    monkeypatch.setattr(limits, "free_disk_bytes", lambda path: 0)

    with pytest.raises(stem_cache.FolderError) as caught:
        stem_cache.set_library_dir(str(tmp_path / "Music"))

    assert caught.value.code == "folder_full"
    assert stem_cache.has(KEY, "original") and stem_cache.has(OTHER, "original")


def test_a_rename_that_fails_puts_the_moved_songs_back(work, tmp_path, monkeypatch):
    _two_songs(tmp_path)
    target = tmp_path / "Music"
    replace, moves = os.replace, []

    def failing_replace(source, dest):
        if Path(source).parent == stem_cache.default_root():
            moves.append(source)
            if len(moves) == 2:
                raise PermissionError(13, "in use")
        return replace(source, dest)

    monkeypatch.setattr(stem_cache.os, "replace", failing_replace)
    with pytest.raises(stem_cache.FolderError):
        stem_cache.set_library_dir(str(target))
    monkeypatch.setattr(stem_cache.os, "replace", replace)

    assert stem_cache.root() == stem_cache.default_root()
    assert stem_cache.has(KEY, "original") and stem_cache.has(OTHER, "original")


def test_a_picked_folders_own_tmp_survives_a_start(work, tmp_path):
    # clear_tmp() once emptied any "_tmp" in the library folder at every start,
    # the user's own included when the library was a folder of theirs.
    target = tmp_path / "Music"
    (target / "_tmp").mkdir(parents=True)
    (target / "_tmp" / "mine.txt").write_text("keep", encoding="utf-8")
    stem_cache.set_library_dir(str(target))
    (stem_cache.root() / stem_cache.TMP / "half").mkdir(parents=True)

    stem_cache.clear_tmp()

    assert (target / "_tmp" / "mine.txt").read_text(encoding="utf-8") == "keep"
    assert not (stem_cache.root() / stem_cache.TMP).exists()


def test_a_songs_own_files_are_no_use_of_it(work, tmp_path):
    # On NTFS a file written in the song's folder changes its time, which
    # eviction reads as the last use: a covers scan once made every song
    # without a cover the most recent, so the ones played went first.
    _stems(tmp_path / "a")
    stem_cache.store(KEY, "original", tmp_path / "a", "Song", 1.0)
    _age(KEY, 3600)
    folder = stem_cache.root() / KEY
    before = folder.stat().st_mtime

    stem_cache.write_cover(KEY, b"\xff\xd8\xff" + b"0" * 64)
    stem_cache.rename(KEY, "Band", "Song")
    stem_cache.write_analysis(KEY, {"version": 1})
    stem_cache.write_harmony(KEY, np.zeros(2), np.zeros((2, 12)), np.zeros((2, 12)), 1)

    assert folder.stat().st_mtime == pytest.approx(before, abs=1e-3)
    stem_cache.touch(KEY, "original")  # playing it still counts
    assert folder.stat().st_mtime > before + 3000


def test_a_removed_song_leaves_no_render_locks(work, tmp_path):
    _stems(tmp_path / "a")
    stem_cache.store(KEY, "original", tmp_path / "a", "Song", 1.0)
    for name in ("analysis", "p+2", "lyrics"):
        stem_cache.render_lock(KEY, name)

    assert stem_cache.remove(KEY)

    assert not [k for k in stem_cache._render_locks if k[0] == KEY]
