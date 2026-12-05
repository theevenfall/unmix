"""Demucs's weights are verified by the server before Demucs loads them: it
unpickles them with weights_only=False, so a tampered file would run code."""

import hashlib
import io
import threading

import pytest

from stem_remover import demucs_weights, downloads, models, pipeline
from stem_remover.errors import JobCancelled, SeparationError

GOOD = b"demucs weights " * 1000


@pytest.fixture(autouse=True)
def checkpoint(tmp_path, monkeypatch):
    """Where torch hub would keep the file; pinned to GOOD's size and hash."""
    target = tmp_path / "hub" / "checkpoints" / demucs_weights.FILE
    monkeypatch.setattr(demucs_weights, "path", lambda: target)
    monkeypatch.setattr(demucs_weights, "_verified", False)
    monkeypatch.setattr(demucs_weights, "SHA256", hashlib.sha256(GOOD).hexdigest())
    monkeypatch.setattr(demucs_weights, "BYTES", len(GOOD))
    return target


def serve(monkeypatch, payload):
    requests = []

    def urlopen(request, timeout):
        requests.append(request.full_url)
        return io.BytesIO(payload)

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    return requests


def test_a_missing_checkpoint_is_downloaded_verified_once(monkeypatch, checkpoint):
    requests = serve(monkeypatch, GOOD)
    seen = []

    assert not demucs_weights.is_ready()
    path = demucs_weights.ensure(progress=lambda done, total: seen.append(done))

    assert path == checkpoint and checkpoint.read_bytes() == GOOD
    assert requests == [demucs_weights.URL]
    assert seen[-1] == len(GOOD)
    assert demucs_weights.is_ready()
    demucs_weights.ensure()
    assert requests == [demucs_weights.URL]  # verified once per process


def test_a_matching_checkpoint_is_used_as_it_is(monkeypatch, checkpoint):
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(GOOD)
    requests = serve(monkeypatch, b"never fetched")

    assert demucs_weights.ensure() == checkpoint
    assert requests == []


@pytest.mark.parametrize("tampered", [GOOD[:-1] + b"!", GOOD + b"extra"])
def test_a_tampered_checkpoint_is_replaced_before_demucs_loads_it(
    monkeypatch, checkpoint, tampered
):
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(tampered)
    requests = serve(monkeypatch, GOOD)

    demucs_weights.ensure()

    assert checkpoint.read_bytes() == GOOD
    assert requests == [demucs_weights.URL]


def test_a_download_that_does_not_match_leaves_nothing(monkeypatch, checkpoint):
    serve(monkeypatch, GOOD[:-1] + b"!")

    with pytest.raises(SeparationError) as error:
        demucs_weights.ensure()

    assert error.value.code == "model_mismatch"
    assert error.value.params == {"model": "Demucs"}
    assert list(checkpoint.parent.iterdir()) == []  # not even the .part file
    assert not demucs_weights.is_ready()


def test_cancelling_stops_the_download(monkeypatch, checkpoint):
    serve(monkeypatch, GOOD)
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(JobCancelled):
        demucs_weights.ensure(cancel=cancel)
    assert not checkpoint.exists()


def test_the_page_hears_which_model_is_downloading(monkeypatch, checkpoint):
    serve(monkeypatch, GOOD)
    sent = []

    class Tracker:
        def update(self, stage, progress, code, message, params=None, **extra):
            sent.append((code, params))

    class Separator:
        model = models.DEMUCS

    pipeline._ensure_model(Separator(), Tracker(), 0, None)

    assert ("downloading_model", {"percent": 100, "model": "Demucs"}) in sent
    assert checkpoint.read_bytes() == GOOD


def tiny_checkpoint(target, monkeypatch):
    """A real (tiny, untrained) htdemucs_6s-shaped checkpoint at `target`,
    pinned as the verified one."""
    import torch
    from demucs.htdemucs import HTDemucs
    from demucs.states import get_state

    kwargs = {
        "sources": ["drums", "bass", "other", "vocals", "guitar", "piano"],
        "channels": 16,
        "depth": 2,
        "t_layers": 1,
        "t_heads": 1,
    }
    model = HTDemucs(**kwargs)
    target.parent.mkdir(parents=True, exist_ok=True)
    package = {"klass": HTDemucs, "args": [], "kwargs": kwargs}
    package["state"] = get_state(model, None)
    torch.save(package, target)
    data = target.read_bytes()
    monkeypatch.setattr(demucs_weights, "SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(demucs_weights, "BYTES", len(data))
    return model


def test_separator_builds_demucs_from_the_verified_file_never_the_hub(
    monkeypatch, checkpoint
):
    import demucs.pretrained
    import torch

    model = tiny_checkpoint(checkpoint, monkeypatch)

    def no_hub(*args, **kwargs):
        raise AssertionError("Demucs's own loader asks the Hugging Face hub first")

    monkeypatch.setattr(demucs.pretrained, "get_model", no_hub)
    monkeypatch.setattr("demucs.api.get_model", no_hub)
    monkeypatch.setattr("demucs.hf.get_hf_model", no_hub)

    separator = demucs_weights.separator(device="cpu", progress=False)

    assert separator.samplerate == 44_100
    (loaded,) = separator.model.models
    for name, tensor in model.state_dict().items():
        assert torch.equal(loaded.state_dict()[name], tensor)
    _, stems = separator.separate_tensor(torch.rand(2, 4410) - 0.5)
    assert sorted(stems) == sorted(model.sources)


def test_a_checkpoint_that_does_not_match_is_never_unpickled(monkeypatch, checkpoint):
    import torch

    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    checkpoint.write_bytes(b"not " + GOOD)

    def no_unpickling(*args, **kwargs):
        raise AssertionError("unpickled an unverified file")

    monkeypatch.setattr(torch, "load", no_unpickling)
    with pytest.raises(demucs_weights.WeightsError):
        demucs_weights.load_bag()
    checkpoint.unlink()
    with pytest.raises(demucs_weights.WeightsError):
        demucs_weights.load_bag()
