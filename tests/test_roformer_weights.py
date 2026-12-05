"""Downloading and converting the BS-RoFormer weights, without the network."""

import hashlib
import io
import threading
import urllib.error

import pytest
import torch
from safetensors.torch import load_file

from stem_remover import downloads
from stem_remover.errors import JobCancelled, LimitError, SeparationError
from stem_remover.roformer import weights


@pytest.fixture(autouse=True)
def models_dir(tmp_path, monkeypatch):
    folder = tmp_path / "models"
    monkeypatch.setenv(weights.MODELS_DIR_ENV, str(folder))
    return folder


def checkpoint_bytes(state):
    buffer = io.BytesIO()
    torch.save(state, buffer)
    return buffer.getvalue()


def serve(monkeypatch, payload, expected=None):
    """Make urlopen return `payload`, and pin the expected hash and size to
    `expected` (default: the payload itself)."""
    expected = payload if expected is None else expected
    requests = []

    def urlopen(request, timeout):
        requests.append(request)
        return io.BytesIO(payload)

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        weights, "CHECKPOINT_SHA256", hashlib.sha256(expected).hexdigest()
    )
    monkeypatch.setattr(weights, "CHECKPOINT_BYTES", len(expected))
    return requests


def test_downloads_verifies_and_converts_once(monkeypatch, models_dir):
    shared = torch.arange(4.0)  # tensors sharing memory, like the rotary embeddings
    payload = checkpoint_bytes({"a": shared, "b": shared, "c": torch.ones(2, 3)})
    requests = serve(monkeypatch, payload)
    seen = []

    path = weights.ensure(progress=lambda done, total: seen.append((done, total)))

    assert path == models_dir / weights.WEIGHTS
    tensors = load_file(str(path))
    assert torch.equal(tensors["a"], shared) and torch.equal(tensors["b"], shared)
    assert tensors["c"].shape == (2, 3)
    assert seen[-1] == (len(payload), len(payload))
    # Only the safetensors file is kept.
    assert sorted(p.name for p in models_dir.iterdir()) == [weights.WEIGHTS]

    weights.ensure()  # already there: no second download
    assert len(requests) == 1


def test_a_file_that_does_not_match_the_hash_is_discarded(monkeypatch, models_dir):
    serve(monkeypatch, b"x" * 100, expected=b"y" * 100)
    with pytest.raises(SeparationError, match="model_mismatch|SHA-256"):
        weights.ensure()
    assert list(models_dir.iterdir()) == []


def test_a_longer_file_is_discarded(monkeypatch, models_dir):
    serve(monkeypatch, b"x" * 101, expected=b"x" * 100)
    with pytest.raises(SeparationError):
        weights.ensure()
    assert list(models_dir.iterdir()) == []


class Payload:
    """A pickle that would run code if loaded without weights_only."""

    def __reduce__(self):
        return (print, ("pwned",))


def test_a_checkpoint_with_code_is_refused(monkeypatch, models_dir, capsys):
    serve(monkeypatch, checkpoint_bytes({"a": Payload()}))
    with pytest.raises(SeparationError, match="more than weights"):
        weights.ensure()
    assert "pwned" not in capsys.readouterr().out
    assert list(models_dir.iterdir()) == []


def test_cancelling_stops_the_download(monkeypatch, models_dir):
    serve(monkeypatch, b"x" * (3 << 20))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(JobCancelled):
        weights.ensure(cancel=cancel)
    assert list(models_dir.iterdir()) == []


def test_network_errors_become_readable(monkeypatch):
    def urlopen(request, timeout):
        raise urllib.error.URLError("sin conexión")

    monkeypatch.setattr(downloads.urllib.request, "urlopen", urlopen)
    with pytest.raises(SeparationError, match="sin conexión"):
        weights.ensure()


def test_refuses_to_start_without_disk_space(monkeypatch):
    monkeypatch.setattr(weights.limits, "free_disk_bytes", lambda path: 0)
    with pytest.raises(LimitError):
        weights.ensure()


def test_downloads_a_pinned_revision_over_https():
    assert weights.URL.startswith("https://huggingface.co/")
    assert "/resolve/a443a2985534b3bc815ef54a5d446c6a0390f974/" in weights.URL
