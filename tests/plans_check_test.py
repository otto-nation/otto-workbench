"""Tests for plans check (ai/lib/cli/plans_check.py + ai/bin/plans)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.plans_check  # noqa: E402
import core.workspace_docs  # noqa: E402

WS = "/repo/workspace"
VALID = "---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-01\n---\n\n# T\n"


def run(path: str, content: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), "check", "--workspace", WS, "--path", path, *extra],
        input=content, capture_output=True, text=True, check=False,
    )


def test_valid_plan_is_allowed_silently():
    done = run(f"{WS}/plans/x.md", VALID)
    assert (done.returncode, done.stderr) == (0, "")


def test_plan_without_frontmatter_is_refused_with_exit_4_and_names_the_field():
    done = run(f"{WS}/plans/x.md", "# Just a title\n")
    assert done.returncode == 4
    assert "frontmatter:" in done.stderr
    assert "is a plan" in done.stderr


def test_plan_with_bad_filename_is_refused():
    for bad in ("2026-01-01-x.md", "x-plan.md", "x-design.md", "ENG-123.md"):
        done = run(f"{WS}/plans/{bad}", VALID)
        assert done.returncode == 4, bad
        assert "filename:" in done.stderr


def test_spec_is_judged_as_a_spec():
    done = run(f"{WS}/specs/x.md", "---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-01\nspec: x.md\n---\n")
    assert done.returncode == 4
    assert "is a spec" in done.stderr
    assert "spec: spec is set on plans only" in done.stderr


def test_a_file_that_is_not_a_plan_or_spec_is_none_of_its_business():
    assert run("/elsewhere/plans/x.md", "no frontmatter at all").returncode == 0
    for path in (f"{WS}/archive/x.md", f"{WS}/plans/sub/x.md", f"{WS}/plans/x.txt", f"{WS}/pr-body.md"):
        done = run(path, "no frontmatter at all")
        assert done.returncode == 4, path
        assert "/tmp/workbench/" in done.stderr


def test_a_write_into_archive_is_judged_as_the_kind_it_archives():
    done = run(f"{WS}/specs/archive/x.md", "# no block\n")
    assert done.returncode == 4
    assert "is a spec" in done.stderr
    assert run(f"{WS}/plans/archive/x.md", VALID).returncode == 0


def test_usage_error_is_not_the_refusal_code():
    done = subprocess.run([str(BIN), "check"], capture_output=True, text=True, check=False)
    assert done.returncode == 2


def test_the_example_in_the_refusal_is_itself_valid_for_both_kinds():
    plan = cli.plans_check.EXAMPLE + "\n# T\n"
    assert core.workspace_docs.parse(core.workspace_docs.Kind.PLAN, plan, name="topic.md").ok
    spec = "\n".join(
        line for line in cli.plans_check.EXAMPLE.split("\n") if not line.startswith("spec:")
    ) + "\n# T\n"
    assert core.workspace_docs.parse(core.workspace_docs.Kind.SPEC, spec, name="topic.md").ok


def test_dotdot_past_a_missing_directory_is_judged_as_the_file_it_names(tmp_path):
    ws = tmp_path / "workspace"
    (ws / "plans").mkdir(parents=True)
    path = f"{ws}/plans/not-yet/../x.md"
    done = subprocess.run(
        [str(BIN), "check", "--workspace", str(ws), "--path", path],
        input="# no block\n", capture_output=True, text=True, check=False,
    )
    assert done.returncode == 4
    assert f"{ws}/plans/x.md is a plan" in done.stderr


def test_a_symlinked_workspace_path_is_judged_against_the_real_workspace(tmp_path):
    real = tmp_path / "real" / "workspace"
    (real / "specs").mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "real")
    done = subprocess.run(
        [str(BIN), "check", "--workspace", str(real), "--path", f"{link}/workspace/specs/x.md"],
        input="# no block\n", capture_output=True, text=True, check=False,
    )
    assert done.returncode == 4


def test_non_utf8_content_is_refused_not_a_crash():
    done = subprocess.run(
        [str(BIN), "check", "--workspace", WS, "--path", f"{WS}/plans/x.md"],
        input=b"\xff\xfe not text\n", capture_output=True, check=False,
    )
    assert done.returncode == 4


def test_the_content_is_read_whichever_way_the_verdict_goes():
    # A writer that outlives the verdict gets EPIPE if the checker returns without reading,
    # and `jq` reports that on the guard's stderr, inside the refusal message.
    for path in (f"{WS}/pr-body.md", f"{WS}/prototypes/t/v1/a.js", "/elsewhere/a.md", f"{WS}/plans/x.md"):
        script = f'head -c 8000000 /dev/zero | "$1" check --workspace "$2" --path "$3" >/dev/null 2>&1; echo "${{PIPESTATUS[0]}}"'
        done = subprocess.run(["bash", "-c", script, "_", str(BIN), WS, path],
                              capture_output=True, text=True, check=False)
        assert done.stdout.strip() == "0", path
