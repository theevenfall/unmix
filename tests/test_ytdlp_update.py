"""ytdlp_update.py and POST /api/yt-dlp/update: fetching a newer yt-dlp into the
work dir and using it from the next start. uv never runs: a fake leaves what
`uv pip install --target` would."""

import subprocess
import sys
import threading

import pytest

from stem_remover import server, ytdlp_update


def _dist(folder, version, name="yt_dlp"):
    """What an installed package leaves in a --target folder."""
    info = folder / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name.replace('_', '-')}\nVersion: {version}\n",
        encoding="utf-8",
    )


class FakeUv:
    """Stands in for subprocess.run: installs `version` into --target."""

    def __init__(self, version="2026.11.20", returncode=0, stderr=""):
        self.version, self.returncode, self.stderr = version, returncode, stderr
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append((command, kwargs))
        if self.returncode == 0 and self.version:
            target = command[command.index("--target") + 1]
            from pathlib import Path

            _dist(Path(target), self.version)
            _dist(Path(target), "0.8.0", name="yt_dlp_ejs")
        return subprocess.CompletedProcess(command, self.returncode, "", self.stderr)


@pytest.fixture(autouse=True)
def _uv_found(monkeypatch, tmp_path):
    uv = tmp_path / "uv.exe"
    uv.write_bytes(b"")
    monkeypatch.setenv("UV", str(uv))
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(ytdlp_update, "active", None)


def test_an_update_goes_to_a_folder_of_its_own_used_from_the_next_start():
    uv = FakeUv("2026.11.20")

    result = ytdlp_update.update("2026.10.26", run=uv)

    assert result == {"before": "2026.10.26", "version": "2026.11.20", "restart": True}
    folders = [f.name for f in ytdlp_update.root().iterdir()]
    assert folders == ["2026.11.20"]  # no staging folder left behind
    assert str(ytdlp_update.root() / "2026.11.20") not in sys.path  # not this process


def test_the_command_fetches_only_the_two_packages_into_the_work_dir():
    uv = FakeUv()

    ytdlp_update.update("2026.10.26", run=uv)

    ((command, kwargs),) = uv.commands
    assert command[1:3] == ["pip", "install"]
    assert command[-2:] == ["yt-dlp", "yt-dlp-ejs"]
    for flag in ("--no-deps", "--no-config", "--system-certs", "--upgrade"):
        assert flag in command
    target = command[command.index("--target") + 1]
    assert target.startswith(str(ytdlp_update.root()))
    assert command[command.index("--python") + 1] == sys.executable
    assert kwargs["timeout"] == ytdlp_update.UPDATE_TIMEOUT_S
    assert kwargs.get("shell") is not True


def test_already_the_latest_keeps_nothing():
    result = ytdlp_update.update("2026.11.20", run=FakeUv("2026.11.20"))

    assert result["restart"] is False and result["version"] == "2026.11.20"
    assert list(ytdlp_update.root().iterdir()) == []


def test_uv_failing_says_why_and_leaves_nothing():
    uv = FakeUv(
        returncode=2, stderr="Resolving...\nerror: Failed to fetch: dns error\n"
    )

    with pytest.raises(ytdlp_update.UpdateError) as caught:
        ytdlp_update.update("2026.10.26", run=uv)

    assert caught.value.code == "ytdlp_update_failed"
    assert "dns error" in caught.value.params["detail"]
    assert list(ytdlp_update.root().iterdir()) == []


def test_uv_running_too_long_fails():
    def slow(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    with pytest.raises(ytdlp_update.UpdateError) as caught:
        ytdlp_update.update("2026.10.26", run=slow)

    assert caught.value.code == "ytdlp_update_failed"


def test_without_uv_it_says_so(monkeypatch):
    monkeypatch.delenv("UV")
    monkeypatch.setattr(ytdlp_update.shutil, "which", lambda name: None)

    with pytest.raises(ytdlp_update.UpdateError) as caught:
        ytdlp_update.update("2026.10.26", run=FakeUv())

    assert caught.value.code == "ytdlp_no_uv"


def test_a_folder_without_yt_dlp_is_a_failure():
    with pytest.raises(ytdlp_update.UpdateError) as caught:
        ytdlp_update.update("2026.10.26", run=FakeUv(version=None))

    assert caught.value.code == "ytdlp_update_failed"


def test_activate_uses_the_newest_update_newer_than_the_venvs(monkeypatch):
    monkeypatch.setattr(ytdlp_update, "venv_version", lambda: "2026.10.26")
    root = ytdlp_update.root()
    for version in ("2026.11.02", "2026.11.20"):
        _dist(root / version, version)
    (root / ".staging-1234").mkdir()  # an update cut short

    assert ytdlp_update.activate() == "2026.11.20"

    assert sys.path[0] == str(root / "2026.11.20")
    assert ytdlp_update.active == root / "2026.11.20"
    assert [f.name for f in root.iterdir()] == ["2026.11.20"]


def test_activate_leaves_the_venvs_once_the_lock_catches_up(monkeypatch):
    monkeypatch.setattr(ytdlp_update, "venv_version", lambda: "2026.12.01")
    root = ytdlp_update.root()
    _dist(root / "2026.11.20", "2026.11.20")
    before = list(sys.path)

    assert ytdlp_update.activate() is None

    assert sys.path == before and ytdlp_update.active is None
    assert list(root.iterdir()) == []


def test_activate_ignores_a_folder_named_unlike_what_it_holds(monkeypatch):
    monkeypatch.setattr(ytdlp_update, "venv_version", lambda: "2026.10.26")
    root = ytdlp_update.root()
    _dist(root / "2026.11.20", "2026.11.02")
    _dist(root / "latest", "2026.11.25")

    assert ytdlp_update.activate() is None
    assert ytdlp_update.active is None


def test_activate_without_any_update_does_nothing():
    before = list(sys.path)

    assert ytdlp_update.activate() is None
    assert sys.path == before


def test_versions_compare_as_numbers():
    assert ytdlp_update._newer("2026.11.2", "2026.10.26")
    assert ytdlp_update._newer("2026.10.26.232727", "2026.10.26")
    assert not ytdlp_update._newer("2026.10.26", "2026.10.26")
    assert ytdlp_update._newer("2026.10.26", "?")


# --- POST /api/yt-dlp/update ------------------------------------------------------


def test_the_endpoint_answers_what_was_fetched(client, monkeypatch):
    monkeypatch.setattr(server, "yt_dlp_version", lambda: "2026.10.26")
    monkeypatch.setattr(ytdlp_update.subprocess, "run", FakeUv("2026.11.20"))

    response = client.post("/api/yt-dlp/update")

    assert response.status_code == 200
    assert response.get_json() == {
        "before": "2026.10.26",
        "version": "2026.11.20",
        "restart": True,
    }


def test_the_endpoint_passes_a_failure_on_as_a_code(client, monkeypatch):
    monkeypatch.setattr(
        ytdlp_update.subprocess, "run", FakeUv(returncode=1, stderr="error: offline")
    )

    response = client.post("/api/yt-dlp/update")

    assert response.status_code == 500
    data = response.get_json()
    assert data["code"] == "ytdlp_update_failed"
    assert data["params"]["detail"] == "error: offline"


def test_one_update_at_a_time(client, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def held(command, **kwargs):
        started.set()
        release.wait(5)
        return FakeUv()(command, **kwargs)

    monkeypatch.setattr(ytdlp_update.subprocess, "run", held)
    first = threading.Thread(target=lambda: ytdlp_update.update("2026.10.26"))
    first.start()
    try:
        assert started.wait(5)
        response = client.post("/api/yt-dlp/update")
        assert response.status_code == 409
        assert response.get_json()["code"] == "ytdlp_update_busy"
    finally:
        release.set()
        first.join(5)


def test_the_endpoint_needs_the_pages_own_header():
    assert server.app.test_client().post("/api/yt-dlp/update").status_code == 403
