import zlib

from stem_remover import gitinfo


def _checkout(folder, head):
    (folder / ".git").mkdir(parents=True)
    (folder / ".git" / "HEAD").write_text(head, encoding="utf-8")
    code = folder / "src" / "stem_remover"
    code.mkdir(parents=True)
    return code


def test_the_branch_checked_out_is_read_from_head(tmp_path):
    code = _checkout(tmp_path, "ref: refs/heads/feat/artist-pictures\n")

    assert gitinfo.branch(code) == "feat/artist-pictures"


def test_a_detached_head_gives_the_start_of_its_commit(tmp_path):
    code = _checkout(tmp_path, "504bc09a1b2c3d4e5f60718293a4b5c6d7e8f901\n")

    assert gitinfo.branch(code) == "504bc09"
    assert gitinfo.code(code)["branch"] is None


def test_a_worktree_names_its_git_folder_in_a_file(tmp_path):
    real = tmp_path / "repo" / ".git" / "worktrees" / "fix"
    real.mkdir(parents=True)
    (real / "HEAD").write_text("ref: refs/heads/fix/thing\n", encoding="utf-8")
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {real}\n", encoding="utf-8")

    assert gitinfo.branch(tree) == "fix/thing"


def test_outside_a_checkout_there_is_no_branch(tmp_path):
    code = tmp_path / "site-packages" / "stem_remover"
    code.mkdir(parents=True)
    # (tmp_path itself may sit inside some checkout on a developer's machine.)
    (tmp_path / ".git").write_text("not a git file", encoding="utf-8")

    assert gitinfo.branch(code) is None


def test_a_head_that_is_neither_a_branch_nor_a_commit_is_no_branch(tmp_path):
    code = _checkout(tmp_path, "<script>alert(1)</script>\n")

    assert gitinfo.branch(code) is None


def test_this_checkout_has_a_branch():
    assert gitinfo.branch()


def test_the_commit_and_its_time_are_read_from_the_branch(tmp_path):
    commit = "a" * 40
    code = _checkout(tmp_path, "ref: refs/heads/main\n")
    (tmp_path / ".git" / "refs" / "heads").mkdir(parents=True)
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text(commit + "\n")
    body = b"tree " + b"b" * 40 + b"\nauthor A <a@x> 1700000000 +0000\n"
    body += b"committer C <c@x> 1763200000 -0300\n\nmessage\n"
    obj = tmp_path / ".git" / "objects" / commit[:2] / commit[2:]
    obj.parent.mkdir(parents=True)
    obj.write_bytes(zlib.compress(b"commit %d\0" % len(body) + body))

    assert gitinfo.code(code) == {
        "branch": "main",
        "commit": "aaaaaaa",
        "time": 1763200000,
    }


def test_a_packed_branch_is_found_without_a_time(tmp_path):
    code = _checkout(tmp_path, "ref: refs/heads/fix/x\n")
    (tmp_path / ".git" / "packed-refs").write_text(
        "# pack-refs with: peeled\n" + "c" * 40 + " refs/heads/fix/x\n"
    )

    assert gitinfo.code(code) == {"branch": "fix/x", "commit": "ccccccc", "time": None}


def test_this_checkout_knows_its_commit():
    found = gitinfo.code()
    assert found and len(found["commit"]) == 7
