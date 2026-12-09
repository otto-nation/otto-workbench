"""Tests for workspace-doc-check (ai/lib/cli/workspace_doc_check.py + ai/bin/workspace-doc-check)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "workspace-doc-check"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.workspace_doc_check  # noqa: E402
import core.workspace_docs  # noqa: E402

WS = "/repo/workspace"
VALID = "---\nstatus: draft\nbranch: n/a\n---\n\n# T\n"


def run(path: str, content: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), "--workspace", WS, "--path", path, *extra],
        input=content, capture_output=True, text=True, check=False,
    )


def test_valid_plan_is_allowed_silently():
    done = run(f"{WS}/plans/2026-01-01-x.md", VALID)
    assert (done.returncode, done.stderr) == (0, "")


def test_plan_without_frontmatter_is_refused_with_exit_4_and_names_the_field():
    done = run(f"{WS}/plans/2026-01-01-x.md", "# Just a title\n")
    assert done.returncode == 4
    assert "frontmatter:" in done.stderr
    assert "is a plan" in done.stderr


def test_spec_is_judged_as_a_spec():
    done = run(f"{WS}/specs/2026-01-01-x-design.md", "---\nstatus: draft\nbranch: n/a\nspec: x.md\n---\n")
    assert done.returncode == 4
    assert "is a spec" in done.stderr
    assert "spec: spec is set on plans only" in done.stderr


def test_a_file_that_is_not_a_plan_or_spec_is_none_of_its_business():
    for path in (f"{WS}/archive/x.md", f"{WS}/plans/sub/x.md", f"{WS}/plans/x.txt", "/elsewhere/plans/x.md"):
        assert run(path, "no frontmatter at all").returncode == 0, path


def test_a_write_into_archive_is_judged_as_the_kind_it_archives():
    done = run(f"{WS}/specs/archive/2026-01-01-x-design.md", "# no block\n")
    assert done.returncode == 4
    assert "is a spec" in done.stderr
    assert run(f"{WS}/plans/archive/2026-01-01-x.md", VALID).returncode == 0


def test_usage_error_is_not_the_refusal_code():
    done = subprocess.run([str(BIN)], capture_output=True, text=True, check=False)
    assert done.returncode == 2


def test_the_example_in_the_refusal_is_itself_valid_for_both_kinds():
    plan = cli.workspace_doc_check.EXAMPLE + "\n# T\n"
    assert core.workspace_docs.parse(core.workspace_docs.Kind.PLAN, plan).ok
    spec = "\n".join(
        line for line in cli.workspace_doc_check.EXAMPLE.split("\n") if not line.startswith("spec:")
    ) + "\n# T\n"
    assert core.workspace_docs.parse(core.workspace_docs.Kind.SPEC, spec).ok


def test_dotdot_past_a_missing_directory_is_judged_as_the_file_it_names(tmp_path):
    ws = tmp_path / "workspace"
    (ws / "plans").mkdir(parents=True)
    path = f"{ws}/plans/not-yet/../2026-01-01-x.md"
    done = subprocess.run(
        [str(BIN), "--workspace", str(ws), "--path", path],
        input="# no block\n", capture_output=True, text=True, check=False,
    )
    assert done.returncode == 4
    assert f"{ws}/plans/2026-01-01-x.md is a plan" in done.stderr


def test_a_symlinked_workspace_path_is_judged_against_the_real_workspace(tmp_path):
    real = tmp_path / "real" / "workspace"
    (real / "specs").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "real")
    done = subprocess.run(
        [str(BIN), "--workspace", str(real), "--path", f"{link}/workspace/specs/2026-01-01-x-design.md"],
        input="# no block\n", capture_output=True, text=True, check=False,
    )
    assert done.returncode == 4


def test_non_utf8_content_is_refused_not_a_crash():
    done = subprocess.run(
        [str(BIN), "--workspace", WS, "--path", f"{WS}/plans/2026-01-01-x.md"],
        input=b"\xff\xfe not text\n", capture_output=True, check=False,
    )
    assert done.returncode == 4
