"""Tests for workspace.update.replace_text."""

from __future__ import annotations

import errno
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import workspace.update  # noqa: E402


def test_replace_text_renames_when_only_the_case_of_the_name_changes(tmp_path, monkeypatch):
    src = tmp_path / "README.md"
    src.write_text("old\n")
    dest = tmp_path / "readme.md"
    if not os.path.lexists(dest):
        os.link(src, dest)

    def link(source, target):
        raise FileExistsError(errno.EEXIST, "File exists", source, target)

    monkeypatch.setattr(os, "link", link)

    workspace.update.replace_text(src, "new\n", dest)

    assert os.listdir(tmp_path) == ["readme.md"]
    assert dest.read_text() == "new\n"


def test_replace_text_moves_across_directories_with_same_basename(tmp_path):
    dir1 = tmp_path / "dir1"
    dir2 = tmp_path / "dir2"
    dir1.mkdir()
    dir2.mkdir()
    src = dir1 / "README.md"
    dest = dir2 / "README.md"
    src.write_text("old\n")

    workspace.update.replace_text(src, "new\n", dest)

    assert dest.read_text() == "new\n"
    assert not src.exists()


def test_same_entry_does_not_follow_symlinks(tmp_path):
    src = tmp_path / "README.md"
    src.write_text("old\n")
    link = tmp_path / "link.md"
    os.symlink(src, link)

    assert workspace.update._same_entry(src, link) is False


def test_replace_text_refuses_dangling_symlink_at_case_only_dest(tmp_path, monkeypatch):
    src = tmp_path / "README.md"
    src.write_text("old\n")
    dest = tmp_path / "readme.md"
    case_insensitive = os.path.lexists(dest) and not dest.is_symlink()

    def link(source, target):
        raise FileExistsError(errno.EEXIST, "File exists", source, target)

    monkeypatch.setattr(os, "link", link)

    if case_insensitive:
        real_lstat = os.lstat

        def stub_lstat(p):
            if Path(p).name == dest.name and Path(p).parent == dest.parent:
                raise FileNotFoundError(errno.ENOENT, "No such file", str(p))
            return real_lstat(p)

        monkeypatch.setattr(os, "lstat", stub_lstat)
    else:
        os.symlink(tmp_path / "missing.md", dest)

    try:
        workspace.update.replace_text(src, "new\n", dest)
        raised = False
    except FileExistsError:
        raised = True

    assert raised
    assert src.read_text() == "old\n"


def test_replace_text_refuses_distinct_case_only_dest(tmp_path, monkeypatch):
    src = tmp_path / "README.md"
    src.write_text("old\n")
    dest = tmp_path / "readme.md"
    case_insensitive = os.path.lexists(dest) and not dest.is_symlink()
    if case_insensitive:
        src_stat = os.lstat(src)

        class DistinctStat:
            st_ino = src_stat.st_ino + 1
            st_dev = src_stat.st_dev

        real_lstat = os.lstat

        def stub_lstat(p):
            if Path(p).name == dest.name and Path(p).parent == dest.parent:
                return DistinctStat()
            return real_lstat(p)

        monkeypatch.setattr(os, "lstat", stub_lstat)
        original = src.read_text()
    else:
        dest.write_text("other\n")
        original = src.read_text()
        dest_original = dest.read_text()

    def link(source, target):
        raise FileExistsError(errno.EEXIST, "File exists", source, target)

    monkeypatch.setattr(os, "link", link)

    try:
        workspace.update.replace_text(src, "new\n", dest)
        raised = False
    except FileExistsError:
        raised = True

    assert raised
    assert src.read_text() == original
    if not case_insensitive:
        assert dest.read_text() == dest_original
