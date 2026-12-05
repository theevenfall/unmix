"""Device selection, with the hardware simulated: no GPU is needed or used."""

import importlib.metadata
import sys

import pytest
import torch

from stem_remover import devices, gitinfo, models, paths, server, yt_downloader
from stem_remover.stem_separator import StemSeparator


@pytest.fixture
def hardware(monkeypatch):
    """Pretend which GPUs exist; returns a setter."""

    def have(cuda=False, mps=False):
        monkeypatch.setattr(torch.cuda, "is_available", lambda: cuda)
        monkeypatch.setattr(torch.cuda, "get_device_name", lambda i=0: "Fake RTX")
        monkeypatch.setattr(torch.backends.mps, "is_available", lambda: mps)

    devices.current.cache_clear()
    yield have
    devices.current.cache_clear()


@pytest.mark.parametrize(
    ("cuda", "mps", "expected"),
    [(True, True, "cuda"), (False, True, "mps"), (False, False, "cpu")],
)
def test_picks_cuda_then_mps_then_cpu(hardware, cuda, mps, expected):
    hardware(cuda=cuda, mps=mps)

    device = devices.detect({})

    assert device.type == expected and not device.forced


def test_the_variable_forces_an_available_device(hardware):
    hardware(cuda=True)

    device = devices.detect({devices.DEVICE_ENV: " CPU "})

    assert (device.type, device.forced) == ("cpu", True)


@pytest.mark.parametrize("wanted", ["mps", "tpu"])
def test_a_missing_or_unknown_device_is_an_error_not_a_fallback(hardware, wanted):
    hardware(cuda=True)

    with pytest.raises(devices.DeviceError, match=wanted):
        devices.detect({devices.DEVICE_ENV: wanted})


def test_bs_roformer_runs_on_the_cpu_on_a_mac():
    assert devices.for_model(models.ROFORMER, "mps") == "cpu"
    assert devices.for_model(models.DEMUCS, "mps") == "mps"
    assert devices.for_model(models.ROFORMER, "cuda") == "cuda"


def test_the_separator_uses_mps_for_demucs_and_cpu_for_roformer(tmp_path):
    demucs = StemSeparator(tmp_path, models.DEMUCS, device="mps")
    roformer = StemSeparator(tmp_path, models.ROFORMER, device="mps")

    cmd = demucs._command()
    assert cmd[cmd.index("--device") + 1] == "mps"
    cmd = roformer._command()
    assert cmd[cmd.index("--device") + 1] == "cpu"


def test_system_reports_the_device_and_each_models(hardware, monkeypatch):
    hardware(mps=True)
    monkeypatch.delenv(devices.DEVICE_ENV, raising=False)

    data = server.app.test_client().get("/api/system").get_json()

    assert data == {
        "app": "unmix",
        "version": importlib.metadata.version("stem-remover"),
        "device": "mps",
        "device_name": "Apple GPU (MPS)",
        "forced": False,
        # As on Windows or Linux (models.available): mps stands for any GPU here.
        "models": [models.DEMUCS, models.ROFORMER],
        "model_devices": {models.DEMUCS: "mps", models.ROFORMER: "cpu"},
        "yt_dlp": yt_downloader.yt_dlp_version(),
        "code": gitinfo.code(),
        "started_code": server._STARTED_CODE,
        "started_at": round(server._STARTED_AT),
        # As conftest reads them outside test_optin: given, but the beat model.
        "optin": {
            "youtube": True,
            "roformer": True,
            "beat_model": False,
            "lyrics_words": True,
        },
    }


def test_the_server_refuses_to_start_on_a_missing_forced_device(
    hardware, monkeypatch, capsys, tmp_path
):
    hardware(cuda=False)
    monkeypatch.setenv(devices.DEVICE_ENV, "cuda")
    work = tmp_path / "work"
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(work))
    monkeypatch.setattr(server.socketio, "run", lambda *a, **k: pytest.fail("ran"))
    monkeypatch.setattr(sys, "stdout", sys.stdout)  # make_stdio_safe reconfigures it

    with pytest.raises(SystemExit) as exit_info:
        server.main()

    assert exit_info.value.code == 2
    assert "cuda" in capsys.readouterr().err
    assert not work.exists()  # stopped before touching any file
