"""`pr focus --json` wiring: usage exits, PR vs local metadata, fail-closed expansion."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import make_ctx

import cli.pr_focus
import core.serde
import gh.client
import gh.pr_pages
import review.collect
import review.focus_expand
from cli.needs import LOCAL, NO_LOCK, Need
from cli.registry import COMMANDS
from core.exit_codes import ExitCode
from core.tool_parser import EXIT_USAGE
from gh.types import PRMetadata
from review.focus_expand import ExpandedFocus, FocusExpandError


def _stub_expand(monkeypatch, text="Auth races\nCheck both stores.", model="claude-opus-4-5"):
    seen = {}

    def expand(src, ctx, **kwargs):
        seen["text"] = src
        seen["ctx"] = ctx
        seen["kwargs"] = kwargs
        return ExpandedFocus(text=text, model=model)

    monkeypatch.setattr(review.focus_expand, "expand_focus_text", expand)
    monkeypatch.setattr("agent.backend.preflight", lambda *a, **k: True)
    monkeypatch.setattr("agent.phases.reject_removed_provider_env", lambda: None)
    return seen


def test_missing_json_exits_2(capsys):
    code = cli.pr_focus.cmd_focus(["--focus", "auth"], make_ctx())
    assert code == EXIT_USAGE
    assert "pr focus needs --json" in capsys.readouterr().err


def test_missing_focus_exits_2(capsys):
    code = cli.pr_focus.cmd_focus(["--json"], make_ctx())
    assert code == EXIT_USAGE
    assert "exactly one --focus" in capsys.readouterr().err


def test_two_focus_texts_exit_2(capsys):
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "a", "--focus", "b"], make_ctx(),
    )
    assert code == EXIT_USAGE
    assert "exactly one --focus" in capsys.readouterr().err


def test_empty_focus_exits_2(capsys):
    code = cli.pr_focus.cmd_focus(["--json", "--focus", ""], make_ctx())
    assert code == EXIT_USAGE
    assert "empty" in capsys.readouterr().err


def test_pr_mode_reads_github_and_prints_compact_json(monkeypatch, capsys):
    seen = _stub_expand(monkeypatch)

    def fake_view(pr, *fields, repo="", cwd=None):
        seen["view"] = (pr, fields, repo, cwd)
        return {
            "title": "Fix auth",
            "body": "Harden the lock.",
            "files": [{"path": "auth.go"}],
        }

    monkeypatch.setattr(gh.client, "pr_view", fake_view)
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth races"], make_ctx(pr_number=7, repo="o/r"),
    )
    assert code == 0
    out = capsys.readouterr().out
    doc = json.loads(out)
    assert doc == {
        "schema": 1,
        "focus": "Auth races\nCheck both stores.",
        "model": "claude-opus-4-5",
    }
    assert "\n  " not in out
    assert seen["view"][0] == 7
    assert seen["view"][2] == "o/r"
    assert seen["text"] == "auth races"
    assert seen["ctx"].title == "Fix auth"
    assert seen["ctx"].files == ("auth.go",)
    assert seen["kwargs"]["repo"] == "o/r"
    assert seen["kwargs"]["pr"] == "7"


def test_local_branch_falls_back_to_git_metadata(monkeypatch, capsys):
    seen = _stub_expand(monkeypatch)

    def fake_meta(wt_path, base=None):
        seen["meta"] = (wt_path, base)
        return PRMetadata(
            title="branch title", body="", head="feat", base="main",
            head_sha="abc", additions=1, deletions=0, changed_files=1,
            files=[{"path": "a.py", "additions": 1, "deletions": 0}],
        )

    monkeypatch.setattr(review.collect, "fetch_branch_metadata", fake_meta)
    monkeypatch.setattr(gh.client, "pr_view", lambda *a, **k: pytest.fail("used GitHub"))
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"],
        make_ctx(pr_number=None, worktree_root=Path("/wt")),
    )
    assert code == 0
    assert seen["meta"][0] == "/wt"
    assert seen["ctx"].title == "branch title"
    assert seen["ctx"].files == ("a.py",)
    assert json.loads(capsys.readouterr().out)["focus"].startswith("Auth races")


def test_github_fetch_failure_exits_1(monkeypatch, capsys):
    _stub_expand(monkeypatch)
    monkeypatch.setattr(gh.client, "pr_view", lambda *a, **k: {})
    code = cli.pr_focus.cmd_focus(["--json", "--focus", "auth"], make_ctx())
    captured = capsys.readouterr()
    assert code == 1
    assert "failed to fetch PR" in captured.err
    assert captured.out == ""


def test_expand_error_exits_1_with_empty_stdout(monkeypatch, capsys):
    monkeypatch.setattr("agent.backend.preflight", lambda *a, **k: True)
    monkeypatch.setattr("agent.phases.reject_removed_provider_env", lambda: None)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {"title": "t", "body": "", "files": []},
    )
    monkeypatch.setattr(
        review.focus_expand, "expand_focus_text",
        lambda *a, **k: (_ for _ in ()).throw(FocusExpandError("nope")),
    )
    code = cli.pr_focus.cmd_focus(["--json", "--focus", "auth"], make_ctx())
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "nope" in captured.err


def _pr_view_ok(monkeypatch):
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {"title": "t", "body": "", "files": []},
    )


def test_out_writes_the_document_to_the_file_and_nothing_to_stdout(monkeypatch, tmp_path, capsys):
    _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    out = tmp_path / "reviews" / "focus-1.json"
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth", "--out", str(out)], make_ctx(),
    )
    assert code == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(out.read_text()) == {
        "schema": 1,
        "focus": "Auth races\nCheck both stores.",
        "model": "claude-opus-4-5",
    }
    assert [p.name for p in out.parent.iterdir()] == ["focus-1.json"]


def test_out_is_replaced_atomically_through_a_sibling_temp(monkeypatch, tmp_path):
    _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    out = tmp_path / "focus.json"
    out.write_text("stale")
    seen = {}
    real = core.serde.replace_file

    def spy(tmp, path):
        seen["tmp"] = tmp
        seen["path"] = path
        seen["tmp_body"] = tmp.read_text()
        seen["target_before"] = path.read_text()
        real(tmp, path)

    monkeypatch.setattr(core.serde, "replace_file", spy)
    code = cli.pr_focus.cmd_focus(["--json", "--focus", "auth", "--out", str(out)], make_ctx())
    assert code == 0
    assert seen["path"] == out
    assert seen["tmp"].parent == out.parent and seen["tmp"] != out
    assert json.loads(seen["tmp_body"])["schema"] == 1
    assert seen["target_before"] == "stale"
    assert json.loads(out.read_text())["focus"].startswith("Auth races")


def test_out_failure_writes_nothing_and_exits_1_with_the_reason(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("agent.backend.preflight", lambda *a, **k: True)
    monkeypatch.setattr("agent.phases.reject_removed_provider_env", lambda: None)
    _pr_view_ok(monkeypatch)
    monkeypatch.setattr(
        review.focus_expand, "expand_focus_text",
        lambda *a, **k: (_ for _ in ()).throw(FocusExpandError("nope")),
    )
    out = tmp_path / "focus.json"
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth", "--out", str(out)], make_ctx(),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "nope" in captured.err
    assert list(tmp_path.iterdir()) == []


def test_out_failure_leaves_an_existing_file_untouched(monkeypatch, tmp_path):
    _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    out = tmp_path / "focus.json"
    out.write_text("previous")

    def boom(tmp, path):
        raise OSError("disk full")

    monkeypatch.setattr(core.serde, "replace_file", boom)
    code = cli.pr_focus.cmd_focus(["--json", "--focus", "auth", "--out", str(out)], make_ctx())
    assert code == 1
    assert out.read_text() == "previous"
    assert [p.name for p in tmp_path.iterdir()] == ["focus.json"]


def test_unwritable_out_exits_1_with_the_reason_on_stderr(monkeypatch, tmp_path, capsys):
    _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth", "--out", str(blocker / "focus.json")], make_ctx(),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "--out" in captured.err
    assert [p.name for p in tmp_path.iterdir()] == ["file"]


def test_out_without_json_exits_2(tmp_path, capsys):
    code = cli.pr_focus.cmd_focus(["--focus", "auth", "--out", str(tmp_path / "f.json")], make_ctx())
    assert code == EXIT_USAGE
    assert "needs --json" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_out_exits_2_before_any_model_call(monkeypatch, capsys, blank):
    seen = _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    code = cli.pr_focus.cmd_focus(["--json", "--focus", "auth", "--out", blank], make_ctx())
    captured = capsys.readouterr()
    assert code == EXIT_USAGE
    assert captured.out == ""
    assert "--out" in captured.err
    assert "text" not in seen, "the model was called before --out was checked"


def test_focus_file_is_accepted(monkeypatch, tmp_path, capsys):
    seen = _stub_expand(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {"title": "t", "body": "", "files": []},
    )
    path = tmp_path / "notes.md"
    path.write_text("from file\n")
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus-file", str(path)], make_ctx(),
    )
    assert code == 0
    assert seen["text"] == "from file"


def test_registry_declares_a_lock_free_local_read():
    spec = COMMANDS["focus"]
    assert spec.need == Need(LOCAL, update=False, locks=NO_LOCK)
    assert spec.takes_target is False
    assert spec.script is None
    assert spec.parses_own_argv is False


def test_pr_dispatches_focus_through_custom_with_ctx(monkeypatch):
    import cli.pr
    seen = {}

    def fake(argv, ctx, **kw):
        seen["argv"] = list(argv)
        seen["ctx"] = ctx
        seen["kw"] = kw
        return 0

    monkeypatch.setattr("cli.pr_focus.cmd_focus", fake)
    ctx = make_ctx()
    rc = cli.pr.cmd_focus(["--json", "--focus", "auth"], ctx, original_repo_dir="/w")
    assert rc == 0
    assert seen["ctx"] is ctx
    assert seen["kw"]["original_repo_dir"] == "/w"
    assert "focus" in cli.pr._CUSTOM


def test_pr_without_worktree_uses_original_repo_dir(monkeypatch, tmp_path):
    seen = _stub_expand(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {"title": "t", "body": "", "files": []},
    )
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=7, repo="o/r", worktree_root=None),
        original_repo_dir=str(tmp_path),
    )
    assert code == 0
    assert seen["kwargs"]["cwd"] == tmp_path


def test_preflight_gets_a_trail_with_info_and_warn(monkeypatch, tmp_path):
    _stub_expand(monkeypatch)
    got = {}
    monkeypatch.setattr(
        "agent.backend.preflight",
        lambda models, trail, cwd: got.setdefault("trail", trail) and True,
    )
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {"title": "t", "body": "", "files": []},
    )
    cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=7, repo="o/r", worktree_root=None),
        original_repo_dir=str(tmp_path),
    )
    assert callable(got["trail"].info) and callable(got["trail"].warn)


def test_cmd_focus_forwards_trail_to_expand_focus_text(monkeypatch, tmp_path):
    seen = _stub_expand(monkeypatch)
    _pr_view_ok(monkeypatch)
    sentinel = object()
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=7, repo="o/r", worktree_root=tmp_path),
        trail=sentinel,
    )
    assert code == 0
    assert seen["kwargs"]["trail"] is sentinel


def test_expand_error_keeps_error_line_last_and_omits_model_output(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr("agent.backend.preflight", lambda *a, **k: True)
    monkeypatch.setattr("agent.phases.reject_removed_provider_env", lambda: None)
    _pr_view_ok(monkeypatch)
    artifact = tmp_path / "focus_expand.log"
    monkeypatch.setattr(
        review.focus_expand, "expand_focus_text",
        lambda *a, **k: (_ for _ in ()).throw(
            FocusExpandError(
                "focus expansion returned unusable output (over 4096 bytes: 5120 bytes)",
                sample="RAW MODEL PREAMBLE THAT MUST NOT APPEAR IN UI",
                artifact=artifact,
            ),
        ),
    )
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=7, repo="o/r", worktree_root=tmp_path),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "RAW MODEL PREAMBLE" not in captured.err
    non_blank = [line.strip() for line in captured.err.splitlines() if line.strip()]
    assert any(str(artifact) in line for line in non_blank[:-1])
    assert non_blank[-1].endswith(
        "focus expansion returned unusable output (over 4096 bytes: 5120 bytes)",
    )


def test_pr_mode_paginates_files_when_truncated(monkeypatch, capsys):
    seen = _stub_expand(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {
            "title": "Big PR",
            "body": "Body",
            "changedFiles": 2,
            "files": [{"path": "a.go"}],
        },
    )
    monkeypatch.setattr(
        gh.pr_pages, "fetch_pr_files",
        lambda repo, pr: gh.pr_pages.FileSet(
            [{"path": "a.go", "additions": 1, "deletions": 0},
             {"path": "svc-branch/visit_post_items.go", "additions": 2, "deletions": 0}],
            complete=True,
        ),
    )
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=6215, repo="o/r"),
    )
    assert code == 0
    assert seen["ctx"].files == ("a.go", "svc-branch/visit_post_items.go")


def test_pr_mode_fails_when_file_pagination_is_incomplete(monkeypatch, capsys):
    _stub_expand(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {
            "title": "Big PR",
            "body": "Body",
            "changedFiles": 136,
            "files": [{"path": "a.go"}],
        },
    )
    monkeypatch.setattr(
        gh.pr_pages, "fetch_pr_files",
        lambda repo, pr: gh.pr_pages.FileSet([{"path": "a.go", "additions": 1, "deletions": 0}], complete=False),
    )
    code = cli.pr_focus.cmd_focus(
        ["--json", "--focus", "auth"], make_ctx(pr_number=6215, repo="o/r"),
    )
    assert code == 1
    assert "failed to fetch all changed files" in capsys.readouterr().err
