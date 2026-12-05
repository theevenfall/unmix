import json
import threading

import pytest

from stem_remover import atomic, backup, stem_cache


def _together(count, work):
    """Run work(i) on `count` threads at once; the errors they raised."""
    errors, start = [], threading.Barrier(count)

    def run(i):
        start.wait()
        try:
            work(i)
        except Exception as exc:  # collected, then asserted on
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return errors


def test_concurrent_settings_lose_nothing():
    # A fixed "settings.json.tmp" and no lock once gave hundreds of
    # PermissionErrors and a lost update in 600 concurrent saves on Windows.
    def work(i):
        for n in range(20):
            stem_cache.save_setting(f"t{i}_{n}", n)

    assert _together(8, work) == []
    for i in range(8):
        assert stem_cache.read_setting(f"t{i}_19") == 19


def test_concurrent_backups_all_succeed():
    sid, _ = backup.save({"stem_remover.session": "first"}, name="one")

    def work(i):
        for n in range(10):
            backup.save({"stem_remover.session": f"{i}-{n}"}, sid)

    assert _together(4, work) == []
    assert backup.load(sid) is not None


def test_a_failed_write_keeps_the_old_file_and_no_temporary(tmp_path):
    target = tmp_path / "x.json"
    atomic.write_json(target, {"a": 1})

    with pytest.raises(TypeError):
        atomic.write_json(target, {"a": object()})  # can't be written

    assert json.loads(target.read_text()) == {"a": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]
