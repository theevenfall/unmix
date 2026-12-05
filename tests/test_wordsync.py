"""The speech aligner (wordsync/): letters, the Viterbi path, word times, the
model's shape and its weights, without the real model or the network."""

import hashlib
import io

import numpy as np
import pytest
import torch
from safetensors.torch import load_file

from stem_remover import downloads, wordsync
from stem_remover.roformer import weights as roformer_weights
from stem_remover.wordsync import letters, weights

FRAME = wordsync.FRAME


def _emission(frames, heard):
    """Log-probabilities over `frames` where `heard` maps frame -> letter
    (sure of it) and every other frame is blank."""
    e = np.full((frames, len(letters.LABELS)), -12.0, dtype=np.float32)
    e[:, letters.BLANK] = -0.01
    for f, label in heard.items():
        e[f] = -12.0
        e[f, letters.LABELS.index(label)] = -0.01
    return e


def _sing(frames, words_at):
    """An emission where each word's letters are heard one per frame from
    its start (seconds)."""
    heard = {}
    for start, word in words_at:
        f = int(round(start / FRAME))
        for k, c in enumerate(wordsync.tokens(word)):
            heard[f + 2 * k] = letters.LABELS[c]
    return _emission(frames, heard)


def test_letters_drop_accents_and_what_the_model_cannot_say():
    assert [letters.LABELS[i] for i in wordsync.tokens("Niño, ¿qué?")] == list(
        "ninoque"
    )
    assert [letters.LABELS[i] for i in wordsync.tokens("Can’t")] == list("can't")
    assert wordsync.tokens("2024!") == []


def test_viterbi_finds_each_letter_where_it_is_heard():
    e = _emission(60, {10: "s", 11: "s", 20: "o", 40: "s"})
    targets = np.array(wordsync.tokens("sos"))
    assert wordsync.viterbi(e, targets) == [(10, 11), (20, 20), (40, 40)]


def test_a_repeated_letter_needs_a_blank_between():
    e = _emission(30, {10: "l", 11: "l"})  # "ll" heard without a pause
    spans = wordsync.viterbi(e, np.array(wordsync.tokens("ll")))
    assert spans is not None and spans[0][1] < spans[1][0]


def test_bands_keep_letters_where_they_are_said_to_be():
    e = _emission(100, {10: "a", 80: "a"})
    target = np.array(wordsync.tokens("a"))
    assert wordsync.viterbi(e, target) in ([(10, 10)], [(80, 80)])
    assert wordsync.viterbi(e, target, np.array([60]), np.array([99])) == [(80, 80)]
    assert wordsync.viterbi(e, target, np.array([20]), np.array([30])) is not None
    assert wordsync.viterbi(_emission(3, {}), np.array(wordsync.tokens("abcd"))) is None


def test_words_are_timed_and_lines_start_at_their_first_word():
    lines = [{"text": "hola mundo"}, {"text": ""}, {"text": "chau 2 amigos"}]
    e = _sing(400, [(1.0, "hola"), (2.0, "mundo"), (5.0, "chau"), (6.0, "amigos")])

    got = wordsync.align(lines, [0.5, 3.0, 4.0], e, banded=True)

    assert got["version"] == wordsync.VERSION
    assert [w[:2] for w in got["words"][0]] == [[1.0, "hola"], [2.0, "mundo"]]
    assert got["words"][1] is None and got["times"][1] == 3.0
    # "2" has no letters: it takes the next word's time.
    assert [w[:2] for w in got["words"][2]] == [
        [5.0, "chau"],
        [6.0, "2"],
        [6.0, "amigos"],
    ]
    assert got["times"] == [1.0, 3.0, 5.0]
    assert got["scores"][0] > wordsync.MIN_SCORE


def test_a_line_not_heard_keeps_its_time_between_its_neighbours():
    lines = [{"text": "uno"}, {"text": "dos"}, {"text": "tres"}]
    e = _sing(500, [(1.0, "uno"), (6.0, "tres")])  # "dos" is never sung

    got = wordsync.align(lines, [1.0, 9.0, 6.0], e, banded=True)

    assert got["words"][1] is None and got["scores"][1] < wordsync.MIN_SCORE
    assert got["times"][0] < got["times"][1] < got["times"][2]


def test_a_line_before_a_long_solo_stays_in_one_piece():
    # The line's last word is only heard 40 s later, past what it may last.
    lines = [{"text": "sol luna"}, {"text": "mar"}]
    e = _sing(3000, [(1.0, "sol"), (2.0, "luna"), (42.0, "luna"), (50.0, "mar")])

    got = wordsync.align(lines, [1.0, 50.0], e, banded=True)

    assert [w[:2] for w in got["words"][0]] == [[1.0, "sol"], [2.0, "luna"]]


def test_a_line_whose_words_lie_far_apart_is_not_trusted():
    lines = [{"text": "hombre de mil"}]
    e = _sing(1000, [(2.0, "hombre"), (10.0, "de"), (11.0, "mil")])

    got = wordsync.align(lines, [9.0], e, banded=True)

    assert got["words"] == [None] and got["times"] == [9.0]


def test_a_word_lasts_while_it_is_held_but_not_into_the_next():
    lines = [{"text": "sol"}, {"text": "mar"}]
    e = _sing(600, [(1.0, "sol"), (6.0, "mar")])
    sounding = np.zeros(600)
    sounding[50:200] = 1  # "sol" held to 4 s
    sounding[300:600] = 1  # "mar" held past the end

    got = wordsync.align(lines, [1.0, 6.0], e, True, sounding)
    bare = wordsync.align(lines, [1.0, 6.0], e, True)

    assert got["words"][0][0][2] == 4.0
    assert got["words"][1][0][2] == pytest.approx(
        6.08 + wordsync.HOLD_MAX
    )  # last letter
    assert bare["words"][0][0][2] == pytest.approx(
        1.1
    )  # its last letter, and one frame


def test_the_voice_is_measured_against_its_loud_parts():
    wave = np.concatenate([np.zeros(3200), 0.5 * np.ones(3200), 0.001 * np.ones(3200)])
    act = wordsync.voice(wave.astype(np.float32))
    assert list(act[:10]) == [0] * 10 and all(act[10:20] == 1) and all(act[20:] == 0)


def test_the_model_has_the_checkpoints_names_and_frame_rate():
    from stem_remover.wordsync.model import Wav2Vec2

    with torch.device("meta"):
        net = Wav2Vec2()
        out = net.feature_extractor(torch.zeros(1, 16000))
    state = net.state_dict()
    assert len(state) == 423
    assert state["encoder.transformer.pos_conv_embed.conv.weight_v"].shape == (
        1024,
        64,
        128,
    )
    assert state["aux.weight"].shape == (31, 1024)
    assert out.shape[1] == letters.frames(16000) == 49


# --- Weights ---------------------------------------------------------------------


@pytest.fixture
def models_dir(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    monkeypatch.setenv(roformer_weights.MODELS_DIR_ENV, str(folder))
    return folder


def _serve(monkeypatch, payload):
    requests = []

    def urlopen(request, timeout):
        requests.append(request)
        return io.BytesIO(payload)

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        weights, "CHECKPOINT_SHA256", hashlib.sha256(payload).hexdigest()
    )
    monkeypatch.setattr(weights, "CHECKPOINT_BYTES", len(payload))
    return requests


def test_weights_are_downloaded_verified_and_converted_once(monkeypatch, models_dir):
    buffer = io.BytesIO()
    torch.save({"aux.bias": torch.arange(31.0)}, buffer)
    requests = _serve(monkeypatch, buffer.getvalue())

    path = weights.ensure()
    weights.ensure()

    assert path == models_dir / weights.WEIGHTS
    assert torch.equal(load_file(str(path))["aux.bias"], torch.arange(31.0))
    assert len(requests) == 1
    assert sorted(p.name for p in models_dir.iterdir()) == [weights.WEIGHTS]


def test_a_checkpoint_holding_more_than_tensors_is_refused(monkeypatch, models_dir):
    buffer = io.BytesIO()
    torch.save({"aux.bias": torch.zeros(1), "x": io.StringIO}, buffer)
    _serve(monkeypatch, buffer.getvalue())

    with pytest.raises(weights.WeightsError):
        weights.ensure()
    assert not any(models_dir.iterdir())
