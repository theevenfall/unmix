import numpy as np
import pytest
import soundfile as sf

from stem_remover import analysis, optin, paths, stem_cache
from stem_remover.stems import STEMS

SR = 44_100
KEY = "y" + "a" * 64


@pytest.fixture(autouse=True)
def work(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path / "work"))
    return tmp_path


def _hits(bpm, first, seconds=20.0, seed=0):
    """Kick-like hits at known times: (samples, hit times)."""
    rng = np.random.default_rng(seed)
    x = np.zeros(int(SR * seconds), np.float32)
    times = np.arange(first, seconds - 0.3, 60 / bpm)
    k = np.arange(int(0.15 * SR)) / SR
    hit = np.sin(2 * np.pi * 60 * k) * np.exp(-k * 25)
    for t in times:
        i = int(round(t * SR))
        noise = rng.normal(0, 0.3, len(k)) * np.exp(-k * 80)
        x[i : i + len(k)] += (hit + noise).astype(np.float32)
    return x + rng.normal(0, 0.003, len(x)).astype(np.float32), times


def _chord(freqs, seconds=8.0):
    t = np.arange(int(SR * seconds)) / SR
    return sum(np.sin(2 * np.pi * f * t) for f in freqs).astype(np.float32) * 0.1


@pytest.mark.parametrize(("bpm", "first"), [(70, 0.8), (120, 0.37), (174, 0.21)])
def test_beats_land_on_the_hits(bpm, first):
    """The onset delay is calibrated: every hit gets a beat within 10 ms."""
    x, times = _hits(bpm, first)

    env = analysis.onset_envelope(x, SR)
    found = analysis.tempo(env, SR)
    beats = analysis.track_beats(env, SR, found)

    assert found == pytest.approx(bpm, abs=1)
    nearest = np.array([np.abs(beats - t).min() for t in times])
    assert nearest.max() < 0.010


def _rock(quarter, seconds=16.0, seed=1, double_bass=False):
    """A rock beat: kick on 1 and 3, snare on 2 and 4, hi-hat on the
    eighths; with `double_bass`, the kick on every eighth instead.
    (drum samples, quarter-note times)."""
    rng = np.random.default_rng(seed)
    x = np.zeros(int(SR * seconds), np.float32)
    k = np.arange(int(0.12 * SR)) / SR
    kick = 3 * np.sin(2 * np.pi * 55 * k) * np.exp(-k * 30)  # what the low end holds
    if double_bass:  # lighter pedal hits, softer attack: no click up in the snare band
        kick = kick / 3 * np.minimum(1, k / 0.01)
    rattle = np.diff(rng.normal(0, 0.4, len(k) + 1))  # the snares: no low end
    snare = (0.6 * np.sin(2 * np.pi * 330 * k) + rattle) * np.exp(-k * 40)
    hat = np.diff(rng.normal(0, 0.15, len(k) + 1)) * np.exp(-k * 120)
    quarters = np.arange(0.5, seconds - 0.5, quarter)
    for n, t in enumerate(quarters):
        hits = [(t, kick if n % 2 == 0 else snare), (t, hat), (t + quarter / 2, hat)]
        if double_bass:
            hits += [(t, kick)] * (n % 2) + [(t + quarter / 2, kick)]
        for at, sound in hits:
            i = int(round(at * SR))
            x[i : i + len(k)] += sound[: len(x) - i].astype(np.float32)
    # A floor, as separated drums have: else the log bands blow up a snare's
    # faint leak below 120 Hz.
    return x + rng.normal(0, 0.03, len(x)).astype(np.float32), quarters


def _bands_of(x):
    return analysis._band_onsets(x, SR, (analysis._KICK_BAND, analysis._SNARE_BAND))


def test_beats_kept_at_half_notes_get_the_quarters_between():
    """Beats on the snare only (2 and 4) read as half the tempo: the kicks
    halfway between them are beats too."""
    x, quarters = _rock(60 / 90)
    kick, snare = _bands_of(x)
    on_snare = quarters[1::2] + analysis._ONSET_DELAY

    beats = analysis._quarter_beats(on_snare, kick, snare, SR)

    assert len(beats) == 2 * len(on_snare) - 1
    nearest = np.array(
        [np.abs(quarters + analysis._ONSET_DELAY - b).min() for b in beats]
    )
    assert nearest.max() < 0.02


def test_beats_kept_on_the_snare_with_a_kick_everywhere_move_onto_1_and_3():
    """A double bass drum on every eighth and the snare on 2 and 4: the
    tracker's half notes on the snare move half a beat, onto 1 and 3."""
    x, quarters = _rock(60 / 240, seconds=20.0, double_bass=True)
    kick, snare = _bands_of(x)
    on_snare = quarters[1::2] + analysis._ONSET_DELAY

    beats = analysis._quarter_beats(on_snare, kick, snare, SR)

    downbeats = quarters[0::2] + analysis._ONSET_DELAY
    assert len(beats) == len(on_snare)
    assert np.allclose(beats, downbeats[: len(beats)], atol=0.002)


def test_beats_kept_at_eighth_notes_drop_the_off_beats():
    x, quarters = _rock(60 / 75)  # eighths at 150 BPM
    kick, snare = _bands_of(x)
    quarter = 60 / 75
    eighths = (
        np.arange(quarters[0], quarters[-1] + quarter / 4, quarter / 2)
        + analysis._ONSET_DELAY
    )
    off_first = eighths[1:]  # whichever one comes first, the off beats go

    for tracked in (eighths, off_first):
        beats = analysis._quarter_beats(tracked, kick, snare, SR)
        assert np.allclose(
            beats, quarters[-len(beats) :] + analysis._ONSET_DELAY, atol=1e-6
        ) or np.allclose(
            beats, quarters[: len(beats)] + analysis._ONSET_DELAY, atol=1e-6
        )


def test_ternary_beats_are_three_triplet_eighths_apart_on_the_kick():
    """Tracked two triplet eighths apart, the beats become three apart, on
    whichever phase the kick marks."""
    eighth = 60 / 96 / 3  # triplet eighths at 96 BPM
    triplets = np.arange(0, 30, eighth)
    kick_times = triplets[1::3]  # the beat: the second triplet eighth of each three
    accent = np.zeros(int(30 * SR / analysis.HOP) + 8)
    for t in kick_times:  # the frame _strength reads for a beat at t + _ONSET_DELAY
        accent[int(round(t * SR / analysis.HOP)) - 1] = 1.0
    tracked = triplets[::2] + analysis._ONSET_DELAY

    beats = analysis._ternary_beats(tracked, accent, SR)

    assert np.allclose(np.diff(beats), 3 * eighth, atol=1e-6)
    nearest = np.array(
        [np.abs(kick_times + analysis._ONSET_DELAY - b).min() for b in beats]
    )
    assert nearest.max() < 1e-6


def test_beats_already_at_quarter_notes_stay():
    for quarter in (60 / 90, 60 / 140):
        x, quarters = _rock(quarter)
        kick, snare = _bands_of(x)
        tracked = quarters + analysis._ONSET_DELAY

        assert np.array_equal(
            analysis._quarter_beats(tracked, kick, snare, SR), tracked
        )


def test_beats_over_silent_drums_stay():
    tracked = np.arange(0.5, 30, 0.5)
    silent = np.zeros(3000)

    assert np.array_equal(analysis._quarter_beats(tracked, silent, silent, SR), tracked)


@pytest.mark.parametrize(
    ("freqs", "tonic", "mode"),
    [
        ((220.0, 277.18, 329.63, 110.0), 9, "major"),  # A C# E, A in the bass
        ((220.0, 261.63, 329.63, 110.0), 9, "minor"),  # A C E
        ((261.63, 329.63, 392.0, 130.81), 0, "major"),  # C E G
    ],
)
def test_the_key_of_a_chord(freqs, tonic, mode):
    assert analysis.key(_chord(freqs), SR)[:2] == (tonic, mode)


def _cache_song(work, drums):
    folder = work / "stems"
    folder.mkdir()
    for stem in STEMS:
        x = drums if stem == "drums" else _chord((220.0, 277.18, 329.63))[: len(drums)]
        x = np.pad(x, (0, len(drums) - len(x)))
        sf.write(
            str(folder / f"{stem}.wav"), np.stack([x, x], axis=1), SR, subtype="FLOAT"
        )
    stem_cache.store(KEY, "original", folder, "Song", len(drums) / SR)


def test_a_song_is_analyzed_once_and_kept_with_its_stems(work, monkeypatch):
    drums, _ = _hits(120, 0.5, seconds=8)
    _cache_song(work, drums)

    first = analysis.for_song(KEY)

    assert first["version"] == analysis.VERSION
    assert first["bpm"] == pytest.approx(120, abs=1)
    assert (first["key"], first["mode"]) == (9, "major")
    assert len(first["beats"]) >= 14
    monkeypatch.setattr(
        analysis, "analyze", lambda *args: pytest.fail("analyzed twice")
    )
    assert analysis.for_song(KEY) == first


def test_an_analysis_from_an_older_version_is_redone(work, monkeypatch):
    drums, _ = _hits(120, 0.5, seconds=8)
    _cache_song(work, drums)
    stem_cache.write_analysis(KEY, {"version": 0, "bpm": 1})

    assert analysis.for_song(KEY)["version"] == analysis.VERSION


def test_a_song_not_cached_has_no_analysis(work):
    assert analysis.for_song(KEY) is None


def test_a_failed_analysis_leaves_the_preview_alone(work, monkeypatch):
    drums, _ = _hits(120, 0.5, seconds=4)
    _cache_song(work, drums)

    def broken(*args):
        raise ValueError("boom")

    monkeypatch.setattr(analysis, "analyze", broken)

    assert analysis.for_song(KEY) is None
    assert stem_cache.read_analysis(KEY) is None


def _stems_of(drums):
    chord = _chord((220.0, 277.18, 329.63))[: len(drums)]
    chord = np.pad(chord, (0, len(drums) - len(chord)))
    return {s: (drums if s == "drums" else chord, SR) for s in STEMS}


def test_the_models_beats_are_the_songs_and_its_bar_lines_kept():
    drums, _ = _hits(120, 0.5, seconds=8)
    # The model heard 100 BPM, offbeat to the hits: its beats win.
    model = np.arange(0.3, 7.5, 0.6)
    found = analysis.analyze(_stems_of(drums), (model, np.array([0.3, 2.7])))

    assert found["beat_source"] == "beat_this"
    assert found["beats"] == pytest.approx(model, abs=1e-3)
    assert found["bpm"] == pytest.approx(100, abs=0.5)
    assert found["downbeats"] == pytest.approx([0.3, 2.7], abs=1e-3)
    assert len(found["accents"]) == len(model)


def test_without_the_model_the_beats_are_tracked_here():
    drums, _ = _hits(120, 0.5, seconds=8)
    for model in (None, (np.array([1.0, 2.0]), np.array([1.0]))):  # too few: a clip
        found = analysis.analyze(_stems_of(drums), model)
        assert found["beat_source"] == "tracker"
        assert found["downbeats"] == []
        assert found["bpm"] == pytest.approx(120, abs=1)


def test_the_song_is_analyzed_on_the_models_beats(work, monkeypatch):
    analysis.set_beat_model(True)  # its notice accepted
    drums, _ = _hits(120, 0.5, seconds=8)
    _cache_song(work, drums)
    model = np.arange(0.5, 7.5, 0.5)
    asked = []
    monkeypatch.setattr(
        analysis, "model_beats", lambda key: asked.append(key) or (model, model[::4])
    )

    found = analysis.for_song(KEY)

    assert asked == [KEY]
    assert found["beat_source"] == "beat_this" and "beat_tried" not in found
    assert found["beats"] == pytest.approx(model, abs=1e-3)
    assert analysis.for_song(KEY) == found and asked == [KEY]


def test_an_analysis_without_the_model_is_tried_again_a_day_later(work, monkeypatch):
    analysis.set_beat_model(True)  # its notice accepted
    drums, _ = _hits(120, 0.5, seconds=8)
    _cache_song(work, drums)
    clock = [1_000_000.0]
    monkeypatch.setattr(analysis.time, "time", lambda: clock[0])

    first = analysis.for_song(KEY)  # the model can't be had (conftest)
    assert first["beat_source"] == "tracker"
    assert first["beat_tried"] == 1_000_000
    monkeypatch.setattr(
        analysis, "model_beats", lambda key: (np.arange(0.5, 7.5, 0.5), np.zeros(0))
    )
    clock[0] += analysis.MODEL_RETRY - 60
    assert analysis.for_song(KEY) == first
    clock[0] += 120
    assert analysis.for_song(KEY)["beat_source"] == "beat_this"


def test_the_beat_model_switch_redoes_each_song_as_it_says(work, monkeypatch):
    """Off: the model is not asked and a song analysed with it is made again
    with the tracker; on again: made again with the model at once, with no
    day's wait (made while off, it was never 'tried')."""
    drums, _ = _hits(120, 0.5, seconds=8)
    _cache_song(work, drums)
    asked = []
    model = np.arange(0.5, 7.5, 0.5)
    monkeypatch.setattr(
        analysis, "model_beats", lambda key: asked.append(key) or (model, model[::4])
    )
    assert not analysis.beat_model_on()  # off until its notice is accepted
    analysis.set_beat_model(True)
    assert analysis.for_song(KEY)["beat_source"] == "beat_this"

    analysis.set_beat_model(False)
    off = analysis.for_song(KEY)
    assert not analysis.beat_model_on()
    assert off["beat_source"] == "tracker" and "beat_tried" not in off
    assert analysis.for_song(KEY) == off and asked == [KEY]

    analysis.set_beat_model(True)
    assert analysis.for_song(KEY)["beat_source"] == "beat_this"
    assert asked == [KEY, KEY]
    assert stem_cache.read_setting(optin.BEAT_MODEL) is True


def test_each_frame_gets_the_pitch_classes_heard_during_it():
    """A-major chord for 2 s, then silence, then C major: each 0.2 s row
    peaks on its chord's notes, silence is all zeros."""
    a_major = _chord((220.0, 277.18, 329.63), 2.0)  # A C# E: classes 9, 1, 4
    c_major = _chord((261.63, 329.63, 392.0), 2.0)  # C E G: classes 0, 4, 7
    x = np.concatenate([a_major, np.zeros(2 * SR, np.float32), c_major])

    rows = analysis.chroma_frames(x, SR, hop=0.2)

    assert rows.shape == (30, 12)
    for row in rows[1:9]:  # 186 ms windows blur the edges
        assert set(np.argsort(row)[-3:]) == {9, 1, 4}
    assert not rows[11:19].any()
    for row in rows[21:29]:
        assert set(np.argsort(row)[-3:]) == {0, 4, 7}
    assert rows.max() == pytest.approx(1.0)


def test_the_analysis_has_chroma_every_hop():
    drums, _ = _hits(120, 0.5)
    pitched = _chord((220.0, 277.18, 329.63), len(drums) / SR)[: len(drums)]
    stems = {s: (drums if s == "drums" else pitched, SR) for s in STEMS}

    result = analysis.analyze(stems)

    assert result["version"] == analysis.VERSION
    assert result["chroma_hop"] == analysis.CHROMA_HOP
    assert len(result["chroma"]) == int(np.ceil(len(drums) / SR / analysis.CHROMA_HOP))
    assert all(len(row) == 12 for row in result["chroma"])


def test_the_guitar_and_bass_stems_get_their_own_chroma():
    drums, _ = _hits(120, 0.5)
    seconds = len(drums) / SR
    a_major = _chord((220.0, 277.18, 329.63), seconds)[: len(drums)]
    low_c = _chord((65.41,), seconds)[: len(drums)]
    silence = np.zeros_like(drums)
    stems = {"drums": drums, "guitar": a_major, "bass": low_c}
    stems = {s: (stems.get(s, silence), SR) for s in STEMS}

    result = analysis.analyze(stems)

    assert set(result["stem_chroma"]) == {"guitar", "bass"}
    guitar, bass = (np.array(result["stem_chroma"][s]) for s in ("guitar", "bass"))
    assert guitar.shape == bass.shape == (len(result["chroma"]), 12)
    assert set(np.argsort(guitar[5])[-3:]) == {9, 1, 4}
    assert np.argmax(bass[5]) == 0


def _note(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _progression(chords, seconds=2.0):
    """Harmony (a triad around middle C) and bass (its root, two octaves
    down) for each (root, quality) in turn, `seconds` each; None is silence."""
    harmony, bass = [], []
    for chord in chords:
        if chord is None:
            harmony.append(np.zeros(int(SR * seconds), np.float32))
            bass.append(np.zeros(int(SR * seconds), np.float32))
            continue
        root, quality = chord
        tones = [60 + (root + i) % 12 for i in analysis.QUALITIES[quality]]
        harmony.append(_chord([_note(m) for m in tones], seconds))
        bass.append(_chord([_note(36 + root)], seconds))
    return np.concatenate(harmony), np.concatenate(bass)


def test_the_chords_of_a_progression_change_on_its_beats():
    progression = [(0, "maj"), (9, "min"), (5, "maj"), (7, "maj")]  # C Am F G
    harmony, bass = _progression(progression)
    beats = np.arange(0, 8, 0.5)

    found = analysis.chords(harmony + bass, bass, SR, beats)

    assert [c[2:] for c in found] == [list(c) for c in progression]
    assert [c[:2] for c in found] == [[0, 2], [2, 4], [4, 6], [6, 8]]


@pytest.mark.parametrize(("root", "quality"), [(9, "min"), (0, "maj")])
def test_the_bass_tells_a_relative_minor_from_its_major(root, quality):
    # C and E alone are in both C major and A minor: the bass's note decides.
    harmony = _chord([_note(60), _note(64)], 4.0)
    bass = _chord([_note(36 + root)], 4.0)
    found = analysis.chords(harmony + bass, bass, SR, np.arange(0, 4, 0.5))
    assert [c[2:] for c in found] == [[root, quality]]


def test_silence_has_no_chord_and_a_short_passing_chord_is_ignored():
    harmony, bass = _progression([(2, "maj"), None, (2, "maj")])  # D, rest, D
    found = analysis.chords(harmony + bass, bass, SR, np.arange(0, 6, 0.5))
    assert [c[2:] for c in found] == [[2, "maj"], [2, "maj"]]
    assert found[0][1] <= 2.5 and found[1][0] >= 3.5

    # Half a beat of E minor inside a bar of G: not a chord change.
    g, g_bass = _progression([(7, "maj")], 4.0)
    passing = _chord([_note(64), _note(67), _note(71)], 0.25)
    start = int(SR * 2.1)
    g[start : start + len(passing)] = passing
    found = analysis.chords(g + g_bass, g_bass, SR, np.arange(0, 4, 0.5))
    assert [c[2:] for c in found] == [[7, "maj"]]


def test_without_beats_chords_follow_a_fixed_grid():
    harmony, bass = _progression([(4, "min"), (11, "maj")])  # Em B
    found = analysis.chords(harmony + bass, bass, SR, [])
    assert [c[2:] for c in found] == [[4, "min"], [11, "maj"]]
    assert found[0][0] == 0 and found[-1][1] == 4.0


def test_the_analysis_has_its_chords():
    drums, _ = _hits(120, 0.5, seconds=8.0)
    harmony, bass = _progression([(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")])
    silent = np.zeros_like(drums)
    stems = {
        "drums": (drums, SR),
        "bass": (bass[: len(drums)], SR),
        "guitar": (harmony[: len(drums)], SR),
        "piano": (silent, SR),
        "other": (silent, SR),
    }
    found = analysis.analyze(stems)["chords"]
    assert [c[2:] for c in found] == [[0, "maj"], [7, "maj"], [9, "min"], [5, "maj"]]


def test_a_power_chord_is_neither_major_nor_minor():
    harmony, bass = _progression([(4, "5"), (2, "5"), (0, "5")])  # E5 D5 C5
    found = analysis.chords(harmony + bass, bass, SR, np.arange(0, 6, 0.5))
    assert [c[2:] for c in found] == [[4, "5"], [2, "5"], [0, "5"]]


_PARTS = {
    "A": [(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")],  # C G Am F
    "B": [(5, "maj"), (7, "maj"), (0, "maj"), (0, "maj")],  # F G C C
    "C": [(2, "min"), (4, "min"), (5, "maj"), (7, "maj")],  # Dm Em F G
}


def _song(form):
    """Each part of `form` its progression twice, a bar (2 s) per chord."""
    harmony, bass = _progression([c for part in form for c in _PARTS[part] * 2])
    return harmony + bass, harmony, bass


def _sections(form):
    mix, harmony, bass = _song(form)
    beats = np.arange(0, len(mix) / SR, 0.5)
    return analysis.sections(
        mix, SR, beats, analysis._folded(harmony + bass, SR), analysis._folded(bass, SR)
    )


def test_a_song_s_parts_are_found_and_repeats_named_alike():
    found = _sections("ABABCB")  # 16 s each

    assert [s[2] for s in found] == [0, 1, 0, 1, 2, 1]
    for (start, end, _), k in zip(found, range(6), strict=True):
        assert abs(start - 16 * k) <= 1 and abs(end - 16 * (k + 1)) <= 1  # 2 beats


def test_a_part_played_twice_in_a_row_is_one_part():
    found = _sections("AABAAB")
    assert [s[2] for s in found] == [0, 1, 0, 1]
    assert abs(found[0][1] - 32) <= 1

    # The last part twice: one part. (C is one progression played twice,
    # 7 s each: parts may now be that short, so C reads as two halves.)
    found = _sections("ABCABCC")
    labels = [s[2] for s in found]
    assert labels[:2] == [0, 1] and labels[-2:] == labels[2:4]
    assert all(a[2] != b[2] for a, b in zip(found, found[1:], strict=False))
    assert abs(found[-2][0] - 80) <= 1  # the C played twice starts once, at 80 s


def test_a_song_too_short_for_two_parts_has_none():
    mix, harmony, bass = _song("A")
    mix, harmony, bass = mix[: 11 * SR], harmony[: 11 * SR], bass[: 11 * SR]
    beats = np.arange(0, 11, 0.5)  # 22 beats: not two parts of 12
    found = analysis.sections(
        mix, SR, beats, analysis._folded(harmony + bass, SR), analysis._folded(bass, SR)
    )
    assert found == []


def test_a_very_long_song_is_compared_two_beats_at_a_time():
    mix, harmony, bass = _song("ABABCB")
    beats = np.arange(0, len(mix) / SR, 0.04)  # 2400 "beats"
    found = analysis.sections(
        mix, SR, beats, analysis._folded(harmony + bass, SR), analysis._folded(bass, SR)
    )
    assert found and found[-1][1] == len(mix) / SR


def _plucked(freq, seconds):
    """A note with a plucked string's harmonics (the h-th at 1/h), as the chord
    templates expect of an instrument."""
    t = np.arange(int(SR * seconds)) / SR
    return (
        sum(np.sin(2 * np.pi * freq * h * t) / h for h in range(1, 5)).astype(
            np.float32
        )
        * 0.1
    )


def _notes(midis, beat=0.5):
    """One plucked note per beat, in turn."""
    return np.concatenate([_plucked(_note(m), beat) for m in midis])


def test_an_arpeggio_is_its_chord_not_its_notes():
    # A major picked with a passing sixth (F#), then D major: beat by beat,
    # each note alone fits several chords (the F# over the A bass, F# minor).
    harmony = np.concatenate(
        [_notes([57, 61, 66, 64] * 2), _notes([62, 66, 69, 62] * 2)]
    )
    bass = np.concatenate([_plucked(_note(45), 4.0), _plucked(_note(38), 4.0)])
    found = analysis.chords(harmony + bass, bass, SR, np.arange(0, 8, 0.5))
    assert [c[2:] for c in found] == [[9, "maj"], [2, "maj"]]
    assert found[0][1] == pytest.approx(4.0)


def test_repeats_of_a_part_get_the_same_chords(monkeypatch):
    # C G, twice; the second time a beat of A minor sounds over the G. (A beat:
    # odd, which _CHORD_ODD alone would hide; without it, the repeats must.)
    monkeypatch.setattr(analysis, "_CHORD_ODD", 0.0)
    once, once_bass = _progression([(0, "maj"), (7, "maj")])
    twice, twice_bass = once.copy(), once_bass.copy()
    passing = _chord([_note(57), _note(60), _note(64)], 0.5) * 3
    start = int(SR * 2.5)
    twice[start : start + len(passing)] = passing
    harmony = np.concatenate([once, twice])
    bass = np.concatenate([once_bass, twice_bass])
    beats = np.arange(0, 8, 0.5)

    alone = analysis.chords(harmony + bass, bass, SR, beats)
    found = analysis.chords(
        harmony + bass, bass, SR, beats, parts=[[0.0, 4.0, 0], [4.0, 8.0, 0]]
    )

    assert [9, "min"] in [c[2:] for c in alone]  # without the parts, it is heard
    assert [c[2:] for c in found] == [[0, "maj"], [7, "maj"]] * 2


def test_beats_a_hair_early_or_late_are_evened_out():
    steady = 1.0 + 0.5 * np.arange(64)
    wobble = np.random.default_rng(3).uniform(-0.012, 0.012, len(steady))

    evened = analysis._even_beats(steady + wobble)

    assert np.abs(evened - steady).max() < 0.008
    assert (
        np.abs(np.diff(evened) - 0.5).max()
        < np.abs(np.diff(steady + wobble) - 0.5).max() / 2
    )


def test_evening_beats_out_follows_a_tempo_that_drifts():
    spans = np.linspace(0.5, 0.45, 80)  # 120 to 133 BPM over 40 s
    drifting = np.concatenate([[1.0], 1.0 + np.cumsum(spans)])

    evened = analysis._even_beats(drifting)

    assert np.abs(evened - drifting).max() < 0.003


def test_a_beat_far_from_where_its_neighbours_put_it_stays():
    beats = 1.0 + 0.5 * np.arange(40)
    beats[20:] += 0.2  # the band held a note: the pulse starts again later

    evened = analysis._even_beats(beats)

    assert evened[20] - evened[19] == pytest.approx(0.7, abs=0.02)
    assert len(evened) == len(beats) and np.all(np.diff(evened) > 0)


def test_chords_and_parts_move_with_their_beats():
    beats = np.array([1.0, 1.5, 2.0, 2.5])
    evened = np.array([1.01, 1.5, 1.99, 2.5])

    assert analysis._moved([1.0, 2.0, 1.75, 3.25], beats, evened) == [
        1.01,
        1.99,
        1.745,
        3.25,
    ]
    assert analysis._moved([0.5, 2.0], beats[:1], evened[:1]) == [0.5, 2.0]


@pytest.mark.parametrize(("beats_of_a_minor", "heard"), [(1, False), (2, True)])
def test_chords_change_on_the_bar_and_half_way(beats_of_a_minor, heard):
    # C for four beats, then A minor for one or two, then G: a chord lasting an
    # odd number of beats costs _CHORD_ODD, so one beat of it passes unnamed.
    beat = 0.5
    parts = [
        ([_note(48), _note(52), _note(55)], 4),
        ([_note(57), _note(60), _note(64)], beats_of_a_minor),
        ([_note(55), _note(59), _note(62)], 6 - beats_of_a_minor),
    ]
    harmony = np.concatenate([_chord(notes, n * beat) for notes, n in parts])
    beats = np.arange(0, 10 * beat, beat)

    found = [c[2:] for c in analysis.chords(harmony, np.zeros_like(harmony), SR, beats)]

    assert ([9, "min"] in found) is heard
    assert found[0] == [0, "maj"] and found[-1] == [7, "maj"]


def test_accents_say_how_hard_kick_snare_and_bass_hit_each_beat():
    sr = analysis.STEM_RATE
    beats = np.array([1.0, 1.5, 2.0, 2.5]) + analysis._ONSET_DELAY
    frames = int(3 * sr / analysis.HOP)
    kick, snare, bass = (np.zeros(frames) for _ in range(3))
    for k, b in enumerate(beats):
        frame = round((b - analysis._ONSET_DELAY) * sr / analysis.HOP - 1)
        (kick if k % 2 == 0 else snare)[frame] = 4.0
        bass[frame] = 2.0 if k == 0 else 1.0

    found = analysis.accents(beats, kick, snare, bass, sr)

    assert len(found) == 4 and all(len(row) == 3 for row in found)
    assert all(0 <= v <= 1 for row in found for v in row)
    assert found[0][0] == 1 and found[1][0] == 0 and found[1][1] == 1
    assert found[0][2] > found[1][2]
    assert analysis.accents(np.array([]), kick, snare, bass, sr) == []


def test_chords_read_on_the_analysis_beats_land_on_the_clicked_ones():
    beats = np.arange(0.0, 10.0, 0.5)
    rows = [[0.04, 1.47, 9, "maj"], [1.47, 1.55, 2, "min"], [1.55, 3.3, 4, "maj"]]
    # 1.47 and 1.55 both go to 1.5: the middle chord is gone, its neighbours meet.
    assert analysis._on_beats(rows, beats) == [
        [0.0, 1.5, 9, "maj"],
        [1.5, 3.3, 4, "maj"],
    ]


@pytest.mark.parametrize("seconds", [0.01, 0.3, 0.5])
def test_a_song_under_a_second_is_analysed(seconds):
    # Under 64 envelope values np.convolve(mode="same") gave 64 back: a broadcast
    # error, no analysis stored, and the beat model run again on every open.
    rng = np.random.default_rng(0)
    n = int(seconds * SR)
    stems = {s: (rng.normal(0, 0.1, n).astype(np.float32), SR) for s in STEMS}

    result = analysis.analyze(stems)

    assert result["version"] == analysis.VERSION
