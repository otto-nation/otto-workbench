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

    def link(source, target):
        raise FileExistsError(errno.EEXIST, "File exists", source, target)

    monkeypatch.setattr(os, "link", link)

    workspace.update.replace_text(src, "new\n", dest)

    assert os.listdir(tmp_path) == ["readme.md"]
    assert dest.read_text() == "new\n"
