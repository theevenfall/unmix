import os
from pathlib import Path

from platformdirs import user_cache_path

from stem_remover import paths


def test_work_dir_defaults_to_user_cache(monkeypatch):
    monkeypatch.delenv(paths.WORK_DIR_ENV, raising=False)

    assert paths.work_dir() == user_cache_path("unmix", appauthor=False) / "jobs"


def test_work_dir_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path))

    assert paths.work_dir() == tmp_path
    assert paths.job_dir("abc") == tmp_path / "abc"


def test_work_dir_does_not_depend_on_cwd(monkeypatch, tmp_path):
    monkeypatch.delenv(paths.WORK_DIR_ENV, raising=False)
    before = paths.work_dir()

    monkeypatch.chdir(tmp_path)

    assert paths.work_dir() == before
    assert Path(before).is_absolute()


def test_bundled_tools_go_first_on_path(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    environ = {"PATH": "elsewhere"}
    assert paths.use_bundled_tools(environ, tools)
    assert environ["PATH"].split(os.pathsep) == [str(tools), "elsewhere"]
    paths.use_bundled_tools(environ, tools)  # twice: still once
    assert environ["PATH"].split(os.pathsep) == [str(tools), "elsewhere"]


def test_no_tools_folder_leaves_path_alone(tmp_path):
    environ = {"PATH": "elsewhere"}
    assert not paths.use_bundled_tools(environ, tmp_path / "tools")
    assert environ == {"PATH": "elsewhere"}


def test_a_checkout_ships_no_tools_folder():
    # The installers add it; a checkout finds ffmpeg on PATH.
    assert not paths.TOOLS_DIR.exists()
    assert paths.TOOLS_DIR.parent == Path(paths.__file__).resolve().parents[2]
