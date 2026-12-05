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
