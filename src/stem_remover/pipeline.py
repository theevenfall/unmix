"""What a job does: fetch, separate, transform, mix and encode each song
(process_job), or only separate and cache them (separate_job). Runs on the
job worker thread; reports through jobstore.ProgressTracker."""

import logging
import os
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

from . import (
    analysis,
    audio,
    demucs_weights,
    inserts,
    jobstore,
    limits,
    models,
    paths,
    pitch,
    stem_cache,
)
from .errors import UNEXPECTED, JobCancelled, JobError
from .jobstore import (
    ProgressTracker,
    SongSettings,
    _check_cancel,
    _discard_job_files,
    _EitherSet,
    _export_result,
    _fail_song,
    _failure_summary,
    _failures,
    _separation_result,
    _skip_song,
    _zip_name,
)
from .roformer import weights as roformer_weights
from .sources import (
    CachedSource,
    unique_title,
)
from .stem_separator import StemSeparator
from .stems import STEMS

log = logging.getLogger(__name__)


def process_job(
    job_id,
    sources,
    mode="mix",
    plan=None,
    output_format="mp3",
    semitones=0,
    tempo=100,
    model=models.DEFAULT,
    settings=None,
):
    """
    Process a job's songs in the worker thread, one song at a time.

    Each song gets its own entry in jobstore.jobs[job_id]["songs"] with a status
    ("pending", "done" or "error") and, on failure, an error message. A song
    that fails does not stop the others; the job fails only if all of them do.

    Args:
        job_id: Unique identifier for this job
        sources: Songs to process (see stem_remover.sources)
        mode: 'mix' to rebuild one file from the stems, 'stems' for every stem
        plan: The MixPlan for 'mix' mode (muted stems, fader gains)
        output_format: 'mp3' or 'wav'
        semitones: Transposition for every stem but the drums (0 = none)
        tempo: Speed in percent for every stem (100 = unchanged)
        model: The separation model (models.DEMUCS or models.ROFORMER)
        settings: One SongSettings per source, when songs differ; by default
            every song gets plan, semitones and tempo
    """
    job = jobstore.jobs[job_id]
    tracker = ProgressTracker(job_id, jobstore.socketio, job)
    cancel = job.setdefault("cancel", threading.Event())
    job["status"] = "running"
    job["songs"] = [{"source": src.label, "status": "pending"} for src in sources]
    started = time.localtime()

    try:
        _check_cancel(cancel)
        # Validate before downloading anything.
        if mode not in ("mix", "stems"):
            raise JobError(f"Unknown mode: '{mode}'.", code="unknown_mode", mode=mode)
        if settings is None:
            settings = [SongSettings(plan, semitones, tempo)] * len(sources)
        if len(settings) != len(sources):
            raise ValueError("one SongSettings per source")
        if mode == "mix" and any(s.plan is None for s in settings):
            raise JobError("The mix plan is missing.", code="missing_plan")
        if model not in models.LABELS:
            raise JobError(
                f"Unknown separation model: '{model}'.",
                code="unknown_model",
                model=model,
            )
        audio.check_format(output_format)
        for song_settings in settings:
            pitch.check_semitones(song_settings.semitones)
            pitch.check_tempo(song_settings.tempo)
        limits.check_song_count(len(sources))

        job_dir = paths.job_dir(job_id)
        downloads = job_dir / "downloads"
        separated = job_dir / "separated"
        output = job_dir / "output"
        for d in [downloads, separated, output]:
            d.mkdir(parents=True, exist_ok=True)

        separator = StemSeparator(out_path=separated, model=model)
        used_titles = set()
        total = len(sources)

        durations = _preflight(job, sources, model, tracker, cancel)
        at_once = _songs_at_once(sources)
        # The slowest tempo makes the longest files: size the disk for it.
        slowest = min(s.tempo for s in settings)
        limits.check_disk(
            limits.required_disk_bytes(
                durations, mode, output_format, slowest, at_once
            ),
            limits.free_disk_bytes(paths.work_dir()),
        )
        used_titles = _Titles(used_titles)

        def export_one(idx, song, source, song_settings):
            if song["status"] != "pending":
                return
            _check_cancel(cancel)  # queued behind a song that was cancelled
            try:
                _process_song(
                    song,
                    source,
                    idx,
                    total,
                    downloads,
                    separator,
                    song_settings.plan if mode == "mix" else None,
                    output_format,
                    output,
                    tracker,
                    cancel,
                    used_titles,
                    song_settings.semitones,
                    song_settings.tempo,
                    song_settings.section,
                    song_settings.stems,
                    song_settings.click,
                    song_settings.beats,
                    song_settings.inserts,
                    song_settings.pans,
                )
                song["status"] = "done"
            except JobCancelled:
                raise
            except Exception as e:
                _fail_song(song, idx, total, e)

        with ThreadPoolExecutor(at_once, thread_name_prefix="export") as pool:
            futures = [
                pool.submit(export_one, idx, song, source, song_settings)
                for idx, (song, source, song_settings) in enumerate(
                    zip(job["songs"], sources, settings, strict=True), 1
                )
            ]
            for future in futures:
                future.result()  # JobCancelled, once every song has stopped

        failed = _failures(job["songs"])
        if len(failed) == total:
            raise JobError(
                f"{len(failed)} failed: {_failure_summary(failed)}",
                code="all_failed",
                failed=failed,
            )

        tracker.update("complete", 50, "zipping", "Creating the ZIP file...")
        zip_path = job_dir / "result.zip"
        # Stored, not deflated. Measured on a 4-minute song's six stems: MP3
        # shrinks 5% for 1.5 s; 24-bit WAV shrinks 25% but costs 8 s (level 1)
        # to 18 s (default). The ZIP only travels over localhost.
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zipf:
            for file in output.rglob("*"):
                if file.is_file():
                    zipf.write(file, file.relative_to(output))
        # The ZIP holds everything: keep only it (halves the disk a result uses).
        # "uploads" may still hold files of songs that failed before fetch().
        for d in [job_dir / "uploads", downloads, separated, output]:
            shutil.rmtree(d, ignore_errors=True)

        job["status"] = "completed"
        job["zip_path"] = str(zip_path)
        job["zip_name"] = _zip_name(job["songs"], started)
        # Songs whose stems are cached can be previewed in the browser.
        previews = [s.get("preview") for s in job["songs"]]
        # Each song's outcome, in order: the page marks each one by it.
        outcome = [_export_result(s) for s in job["songs"]]
        if failed:
            done = total - len(failed)
            tracker.update(
                "complete",
                100,
                "done_partial",
                f"Done: {done}/{total} songs. {len(failed)} failed: "
                + _failure_summary(failed),
                {"done": done, "total": total, "failed": failed},
                previews=previews,
                songs=outcome,
            )
        else:
            tracker.update(
                "complete",
                100,
                "done",
                "Done! Ready to download.",
                previews=previews,
                songs=outcome,
            )

    except JobCancelled:
        job["status"] = "cancelled"
        _discard_job_files(job_id)
        tracker.update("cancelled", 0, "cancelled", "Job cancelled.")
    except JobError as e:
        job["status"] = "error"
        job["error"] = e.to_dict()
        _discard_job_files(job_id)
        tracker.update("error", 0, e.code, f"Error: {e}", e.params)
    except Exception:
        log.exception("Job %s failed unexpectedly", job_id)
        job["status"] = "error"
        job["error"] = UNEXPECTED
        _discard_job_files(job_id)
        tracker.update("error", 0, UNEXPECTED["code"], f"Error: {UNEXPECTED['error']}")
    finally:
        if "separator" in locals():
            separator.close()  # the worker and the model's memory go with the job
        job["finished_at"] = time.monotonic()


# Exports transform and encode on the CPU (Rubber Band, ffmpeg), each song
# on up to six threads: two songs at once finished 1.57x sooner on 8 cores
# (measured, key +2 and tempo 85%). Separations stay one at a time (GPU).
EXPORT_SONGS_AT_ONCE = 2
_analyzer = ThreadPoolExecutor(1, thread_name_prefix="analysis")


def _songs_at_once(sources):
    """How many songs a job processes together: two when every song comes
    from the stem cache (nothing to separate) and the CPU has room."""
    cached = all(isinstance(s, CachedSource) for s in sources)
    if cached and len(sources) > 1 and (os.cpu_count() or 1) >= 8:
        return EXPORT_SONGS_AT_ONCE
    return 1


class _Titles(set):
    """The titles used so far, safe to pick from two threads at once."""

    def __init__(self, used=()):
        super().__init__(used)
        self.lock = threading.Lock()

    def unique(self, title):
        with self.lock:
            return unique_title(title, self)


def _unique(title, used):
    return (
        used.unique(title) if isinstance(used, _Titles) else unique_title(title, used)
    )


def _process_song(
    song,
    source,
    idx,
    total,
    downloads,
    separator,
    plan,
    fmt,
    output,
    tracker,
    cancel,
    used_titles,
    semitones=0,
    tempo=100,
    section=None,
    chosen=None,
    click=False,
    beats=None,
    effects=None,
    pans=None,
):
    """Get one song's six stems, transposed all but the drums by `semitones`
    and at `tempo` percent speed, then write either the mix `plan` describes or
    the `chosen` stems (all six when None), encoded once as `fmt`, and report
    the measured levels. With `click`, a click on the song's beats is mixed in,
    or written beside the stems as click.<fmt>. `effects` is the page's inserts,
    (strips, master): each stem's chain runs before its fader, the master's on
    the mix before the click joins it (the preview's order; inserts.py). `pans`,
    ((stem, -1..1), ...), pans those stems after their inserts, as the preview does.

    Stems come from stem_cache when the song was separated before; otherwise
    the song is fetched and separated, and its stems are cached. Transformed
    stems are cached too. Intermediate files (fetched audio, float32 stems)
    are deleted whatever happens."""

    def pct(n):
        return int(n * 100 / total)

    key = source.cache_key(separator.model)
    variant = stem_cache.variant_name(semitones, tempo)
    meta = stem_cache.lookup(key)
    stems_dir = None
    try:
        if meta is not None:
            title = song["title"] = _unique(source.cached_title(meta), used_titles)
            at = {"idx": idx, "total": total, "title": title}
            tracker.update(
                "download", pct(idx), "cached", f"Cached {idx}/{total}: {title}", at
            )
            stems_dir = stem_cache.scratch_dir()
            done = variant if stem_cache.has(key, variant) else stem_cache.ORIGINAL
            stem_cache.restore(key, done, stems_dir)
            tracker.update(
                "separate",
                pct(idx),
                "separated",
                f"Separated {idx}/{total}: {title}",
                at,
            )
        else:
            stems_dir, title = _fetch_and_separate(
                song, source, key, idx, total, downloads, separator, tracker, cancel,
                used_titles,
            )  # fmt: skip
            at = {"idx": idx, "total": total, "title": title}
            done = stem_cache.ORIGINAL
        _check_cancel(cancel)
        if done != variant:
            tracker.update(
                "join",
                pct(idx - 1),
                "applying",
                f"Applying {pitch.label(semitones, tempo)} {idx}/{total}: {title}",
                {**at, "semitones": semitones, "tempo": tempo},
            )
            pitch.transform_stems(stems_dir, semitones, tempo, cancel)
            _check_cancel(cancel)
            _cache(key, variant, stems_dir)
        if stem_cache.has(key, stem_cache.ORIGINAL):
            song["preview"] = key
        tag = pitch.label(semitones, tempo)
        if section is not None:
            # Cut after the whole variant was cached; times scale with tempo.
            stretch = 100 / tempo
            for stem in STEMS:
                audio.crop(
                    stems_dir / f"{stem}.wav",
                    section[0] * stretch,
                    section[1] * stretch,
                )
            tag = " ".join(p for p in (tag, audio.section_label(*section)) if p)
        click_wav = _click_for(key, stems_dir, tempo, section, beats) if click else None
        strip_chains, master_chain = effects if effects is not None else ({}, [])
        for stem, chain in strip_chains.items():
            # Only the stems this export reads; the cached files stay as they were.
            if plan is not None and stem not in plan.kept():
                continue
            if plan is None and chosen is not None and stem not in chosen:
                continue
            _check_cancel(cancel)
            inserts.apply_chain(stems_dir / f"{stem}.wav", chain, cancel)
        for stem, pan in pans or ():
            if plan is not None and stem not in plan.kept():
                continue
            if plan is None and chosen is not None and stem not in chosen:
                continue
            audio.pan(stems_dir / f"{stem}.wav", pan)

        if plan is not None:
            # Mix mode: output/<song> <SUFFIX> <PITCH/TEMPO>.<fmt>, e.g.
            # "NO GUITAR", "SOLO VOCALS PITCH -2", or just "TEMPO 85%"
            kept = plan.kept()
            mix_wav = stems_dir / "_mix.wav"
            inputs = [stems_dir / f"{s}.wav" for s in kept]
            gains = [plan.gain(s) for s in kept]
            if master_chain:
                # The master's inserts see the stems only, as in the preview.
                peak, stem_peaks = audio.mix(inputs, mix_wav, gains)
                peak = inserts.apply_chain(mix_wav, master_chain, cancel) or peak
                if click_wav is not None:
                    with_click = stems_dir / "_mix_click.wav"
                    peak, _ = audio.mix([mix_wav, click_wav], with_click)
                    mix_wav = with_click
            else:
                if click_wav is not None:
                    inputs.append(click_wav)
                    gains.append(1.0)
                peak, stem_peaks = audio.mix(inputs, mix_wav, gains)
            stem_peaks = stem_peaks[: len(kept)]  # the meters are the stems
            master = peak
            ceiling = audio.ceiling_for(fmt)
            if peak > ceiling:
                limited = stems_dir / "_limited.wav"
                master = audio.limit(mix_wav, limited, peak, ceiling, cancel)
                mix_wav = limited
            mark = "CLICK" if click_wav is not None else ""
            name = " ".join(part for part in (title, plan.suffix(), mark, tag) if part)
            song["result"] = name
            dst = output / f"{name}.{fmt}"
            audio.encode(mix_wav, dst, fmt, cancel=cancel)
            levels = dict(zip(kept, stem_peaks, strict=True))
        else:
            # Stems mode: output/<song> [PITCH/TEMPO]/<stem>.<fmt>, one shared gain
            written = [s for s in STEMS if chosen is None or s in chosen]
            stems = [stems_dir / f"{s}.wav" for s in written]
            stem_peaks = [audio.peak([stem]) for stem in stems]
            files = stems + ([click_wav] if click_wav is not None else [])
            peaks = stem_peaks + ([audio.CLICK_LEVEL] if click_wav is not None else [])
            gain = audio.gain_for(max(peaks))
            dest = output / " ".join(part for part in (title, tag) if part)
            song["result"] = " ".join(part for part in (title, "STEMS", tag) if part)
            dest.mkdir(parents=True, exist_ok=True)
            # One ffmpeg per stem at once: LAME is single-threaded (13 s -> 3 s).
            with ThreadPoolExecutor(len(files)) as pool:
                for future in [
                    pool.submit(
                        audio.encode, s, dest / f"{s.stem}.{fmt}", fmt, gain, cancel
                    )
                    for s in files
                ]:
                    future.result()
            levels = dict(zip(written, stem_peaks, strict=True))
            master = max(peaks) * gain
        # Peak meters (dBFS) of the song just processed: real levels, not decor.
        tracker.update(
            "levels",
            100,
            "levels",
            title,
            {"title": title},
            levels={
                "stems": {s: audio.to_dbfs(p) for s, p in levels.items()},
                "master": audio.to_dbfs(master),
            },
        )
        tracker.update(
            "join", pct(idx), "song_ready", f"Ready {idx}/{total}: {title}", at
        )
    finally:
        if stems_dir is not None:
            shutil.rmtree(stems_dir, ignore_errors=True)


def _click_for(key, stems_dir, tempo, section, beats=None):
    """A click on the song's beats (`beats`, else analysis.py's), as long as
    its stems in `stems_dir`: at `tempo`, from the `section`'s start when it
    has one."""
    if not beats:
        found = analysis.for_song(key)
        beats = found.get("beats") if found else None
    if not beats:
        raise JobError(
            "The click needs the song's beats, which could not be found.",
            code="no_beats",
        )
    frames, rate, channels = audio.shape_of(stems_dir / f"{STEMS[0]}.wav")
    stretch = 100 / tempo
    start = section[0] * stretch if section is not None else 0.0
    path = stems_dir / "click.wav"
    audio.click_track(
        [b * stretch - start for b in beats], path, frames, rate, channels
    )
    return path


def _preflight(job, sources, model, tracker, cancel):
    """Read every song's metadata and enforce the duration limits before
    downloading or separating anything. Songs that fail are marked so;
    returns the durations of the others."""
    total = len(sources)
    tracker.update("download", 0, "checking_songs", "Checking songs...")
    for idx, (song, source) in enumerate(zip(job["songs"], sources, strict=True), 1):
        _check_cancel(cancel)
        try:
            # Songs separated before need no download: the cache knows them.
            info = stem_cache.lookup(source.cache_key(model)) or source.probe()
            song["title"] = info["title"]
            song["duration"] = info["duration"]
            # Artist and track, if known: they help find the song's tab.
            song["tags"] = {t: info[t] for t in ("artist", "track") if info.get(t)}
            limits.check_song_duration(info["duration"])
        except JobCancelled:
            raise
        except Exception as e:
            _fail_song(song, idx, total, e)
    durations = [s["duration"] for s in job["songs"] if s["status"] == "pending"]
    limits.check_job_duration(durations)
    return durations


def _fetch_and_separate(
    song,
    source,
    key,
    idx,
    total,
    downloads,
    separator,
    tracker,
    cancel,
    used_titles,
    fetched=None,
    start_next=None,
    keep=False,
):
    """Fetch one song, separate it and cache its stems.

    `fetched`, if given, is a Future of fetch()'s result, started while the
    song before was separating. `start_next()`, if given, is called as the
    model starts, so the next song can download meanwhile. With `keep`, the
    stems must reach the cache (a separation keeps nothing else): failing to
    store them raises JobError instead of only costing the cache.

    Returns:
        (Path, str): the float32 stems (the caller deletes them) and the
        song's title. The fetched audio is deleted once separated, or on
        failure.
    """

    def pct(n):
        return int(n * 100 / total)

    if fetched is None or not fetched.done():  # still downloading: say so
        tracker.update(
            "download",
            pct(idx - 1),
            "fetching",
            f"Getting audio {idx}/{total}...",
            {"idx": idx, "total": total},
        )
    downloaded = None

    def report_download(fraction):
        # From yt-dlp's progress hook, at most once per percent.
        nonlocal downloaded
        percent = int(fraction * 100)
        if percent == downloaded:
            return
        downloaded = percent
        tracker.update(
            "download",
            int((idx - 1 + fraction) * 100 / total),
            "fetching",
            f"Getting audio {idx}/{total}... ({percent} %)",
            {"idx": idx, "total": total, "percent": percent},
        )

    if fetched is not None:
        track, fetched_title = fetched.result()  # raises what the download raised
    else:
        track, fetched_title = source.fetch(downloads, report_download, cancel)
    try:
        title = song["title"] = _unique(fetched_title, used_titles)
        at = {"idx": idx, "total": total, "title": title}
        tracker.update(
            "download", pct(idx), "fetched", f"Audio ready {idx}/{total}: {title}", at
        )
        _check_cancel(cancel)
        _ensure_model(separator, tracker, pct(idx - 1), cancel)
        tracker.update(
            "separate",
            pct(idx - 1),
            "separating",
            f"Separating {idx}/{total}: {title}",
            at,
        )
        shown = None

        def report(fraction):
            # From the separator's reader thread, at most once per percent.
            nonlocal shown
            percent = int(fraction * 100)
            if percent == shown:
                return
            shown = percent
            tracker.update(
                "separate",
                int((idx - 1 + fraction) * 100 / total),
                "separating",
                f"Separating {idx}/{total}: {title} ({percent} %)",
                {**at, "percent": percent},
            )

        if start_next is not None:
            start_next()  # the network works while the model does
        stems_dir = separator.separate_file(track, cancel, report)
    finally:
        track.unlink(missing_ok=True)
    tracker.update(
        "separate", pct(idx), "separated", f"Separated {idx}/{total}: {title}", at
    )
    try:
        _cache(
            key,
            stem_cache.ORIGINAL,
            stems_dir,
            fetched_title,
            song["duration"],
            separator.model,
            song.get("tags"),
            required=keep,
        )
    except BaseException:
        shutil.rmtree(stems_dir, ignore_errors=True)
        raise
    return stems_dir, title


def separate_job(job_id, sources, model=models.DEFAULT):
    """
    Separate a job's songs into the stem cache, exporting nothing: the first
    half of the two-step flow (separate, then export each song its own way).

    Songs already cached for `model` are not separated again. Each song in
    jobstore.jobs[job_id]["songs"] ends "done" with its cache key, or "error". The
    final event lists every song's outcome in the order they were sent.
    """
    job = jobstore.jobs[job_id]
    tracker = ProgressTracker(job_id, jobstore.socketio, job)
    cancel = job.setdefault("cancel", threading.Event())
    job["status"] = "running"
    job["songs"] = [{"source": src.label, "status": "pending"} for src in sources]

    try:
        _check_cancel(cancel)
        if model not in models.LABELS:
            raise JobError(
                f"Unknown separation model: '{model}'.",
                code="unknown_model",
                model=model,
            )
        limits.check_song_count(len(sources))
        job_dir = paths.job_dir(job_id)
        downloads = job_dir / "downloads"
        separated = job_dir / "separated"
        for d in [downloads, separated]:
            d.mkdir(parents=True, exist_ok=True)
        separator = StemSeparator(out_path=separated, model=model)
        used_titles = set()
        total = len(sources)

        prefetcher = ThreadPoolExecutor(1, thread_name_prefix="prefetch")
        durations = _preflight(job, sources, model, tracker, cancel)
        # The longest song's intermediates and every song's cached stems.
        limits.check_disk(
            limits.separation_disk_bytes(durations),
            limits.free_disk_bytes(paths.work_dir()),
        )

        skips = job.get("skips") or [threading.Event() for _ in sources]
        # While one song separates (GPU or CPU), the next one that needs it
        # downloads (network): one download ahead, quietly; its progress
        # shows when its turn comes. Each song downloads into its own folder.
        ahead = {}  # idx -> Future of source.fetch()

        def fetch_ahead(after):
            for nxt in range(after + 1, total + 1):
                if job["songs"][nxt - 1]["status"] != "pending" or nxt in ahead:
                    continue
                if stem_cache.lookup(sources[nxt - 1].cache_key(model)) is not None:
                    continue  # nothing to download: its stems are cached
                folder = downloads / f"{nxt:02d}"
                folder.mkdir(exist_ok=True)
                stop_next = _EitherSet(cancel, skips[nxt - 1])
                ahead[nxt] = prefetcher.submit(
                    sources[nxt - 1].fetch, folder, None, stop_next
                )
                return

        # The model starts loading now (3.6 s Demucs, 5.5 s BS-RoFormer),
        # while the first song downloads; its weights are checked first.
        if any(stem_cache.lookup(s.cache_key(model)) is None for s in sources):
            try:
                _ensure_model(separator, tracker, 0, cancel)
                separator.warm()
            except JobError as exc:
                # Offline on a first use, say: only the songs that need the
                # model fail (each tries again), the cached ones are served.
                log.warning("Model not ready for job %s: %s", job_id, exc)

        for idx, (song, source, skip) in enumerate(
            zip(job["songs"], sources, skips, strict=True), 1
        ):
            if song["status"] != "pending":
                continue
            stems_dir = None
            # Stops this song alone when it is skipped; the whole job on cancel.
            stop = _EitherSet(cancel, skip)
            try:
                _check_cancel(stop)
                key = source.cache_key(model)
                meta = stem_cache.lookup(key)
                if meta is not None:
                    title = _unique(source.cached_title(meta), used_titles)
                    song["title"] = title
                    tracker.update(
                        "separate",
                        int(idx * 100 / total),
                        "cached",
                        f"Cached {idx}/{total}: {title}",
                        {"idx": idx, "total": total, "title": title},
                    )
                else:
                    folder = downloads / f"{idx:02d}"
                    folder.mkdir(exist_ok=True)
                    stems_dir, title = _fetch_and_separate(
                        song, source, key, idx, total, folder, separator,
                        tracker, stop, used_titles,
                        fetched=ahead.pop(idx, None),
                        start_next=lambda after=idx: fetch_ahead(after),
                        keep=True,
                    )  # fmt: skip
                song["key"] = key
                song["model"] = model
                song["status"] = "done"
            except JobCancelled:
                if cancel.is_set():
                    raise
                _skip_song(song, idx, total, tracker)
            except Exception as e:
                _fail_song(song, idx, total, e)
            finally:
                if stems_dir is not None:
                    shutil.rmtree(stems_dir, ignore_errors=True)

        failed = _failures(job["songs"])
        if len(failed) == total:
            raise JobError(
                f"{len(failed)} failed: {_failure_summary(failed)}",
                code="all_failed",
                failed=failed,
            )
        job["status"] = "completed"
        done = sum(1 for s in job["songs"] if s["status"] == "done")
        tracker.update(
            "complete",
            100,
            "separated_all",
            f"Separated: {done}/{total} songs."
            + (f" {len(failed)} failed: {_failure_summary(failed)}" if failed else ""),
            {"done": done, "total": total, "failed": failed},
            songs=[_separation_result(s) for s in job["songs"]],
        )
    except JobCancelled:
        job["status"] = "cancelled"
        tracker.update("cancelled", 0, "cancelled", "Job cancelled.")
    except JobError as e:
        job["status"] = "error"
        job["error"] = e.to_dict()
        tracker.update("error", 0, e.code, f"Error: {e}", e.params)
    except Exception:
        log.exception("Job %s failed unexpectedly", job_id)
        job["status"] = "error"
        job["error"] = UNEXPECTED
        tracker.update("error", 0, UNEXPECTED["code"], f"Error: {UNEXPECTED['error']}")
    finally:
        if "separator" in locals():
            separator.close()  # the worker and the model's memory go with the job
        if "prefetcher" in locals():
            # A download still under way stops on its song's stop; wait for
            # it before its folder goes.
            prefetcher.shutdown(wait=True, cancel_futures=True)
        # Nothing to download from a separation: its folder goes right away.
        _discard_job_files(job_id)
        job["finished_at"] = time.monotonic()


def _ensure_model(separator, tracker, progress, cancel):
    """Make sure the model's weights are there and verified before it runs:
    BS-RoFormer's are downloaded the first time, Demucs's are checked (and
    downloaded if missing) once per process; see demucs_weights for why.
    Each percent of a download is reported. Only when a song is actually
    separated: a job served entirely from the cache touches no weights."""
    weights = {models.ROFORMER: roformer_weights, models.DEMUCS: demucs_weights}[
        separator.model
    ]
    if weights.is_ready():
        return
    label = models.LABELS[separator.model]
    shown = None

    def report(done, size):
        nonlocal shown
        pct = done * 100 // size
        if pct != shown:
            shown = pct
            tracker.update(
                "separate",
                progress,
                "downloading_model",
                f"Downloading the {label} model: {pct} %",
                {"percent": pct, "model": label},
            )

    weights.ensure(report, cancel)


def _cache(
    key,
    variant,
    stems_dir,
    title=None,
    duration=None,
    model=None,
    tags=None,
    required=False,
):
    """Store stems in stem_cache if possible; a failure only costs the cache,
    unless `required`: then it raises JobError, saying whether the disk was
    full ("no_disk_space") or storing failed ("cache_failed", with the reason:
    an encoder, a permission, an antivirus holding a file)."""
    try:
        stored = stem_cache.store(key, variant, stems_dir, title, duration, model, tags)
    except Exception as e:
        log.exception("Stems not cached (%s)", variant)
        if required:
            # The page gets no paths (unexpected errors hide them); the log
            # has the whole traceback.
            reason = (isinstance(e, OSError) and e.strerror) or type(e).__name__
            raise JobError(
                f"The stems could not be kept: {reason}",
                code="cache_failed",
                reason=reason,
            ) from e
        return
    if not stored:
        log.warning("Stems not cached (%s): the disk is almost full", variant)
        if required:
            raise JobError(
                "The stems could not be kept: the disk is almost full.",
                code="no_disk_space",
            )
        return
    if variant == stem_cache.ORIGINAL:
        # Beats and key, ready for the first preview; off the job's path
        # (~1 s a song). A preview asking first waits for it (its lock).
        _analyzer.submit(analysis.for_song, key)
