"""`pr explain --json` CLI wiring: usage exits, GitHub read, atomic --out, fail-closed."""

from __future__ import annotations

import json
from unittest.mock import create_autospec

from conftest import make_ctx

import board.model
import cli.pr_explain
import gh.client
import gh.pr_pages
import review.explain
from cli.needs import LOCAL, NO_LOCK, Need
from cli.registry import COMMANDS
from core.exit_codes import ExitCode
from core.proc import CmdResult
from core.tool_parser import EXIT_USAGE
from review.explain import ExplainError, ExplainResult


def _stub_env(monkeypatch, *, result=None, error=None):
    monkeypatch.setattr("agent.backend.preflight", lambda *a, **k: True)
    monkeypatch.setattr("agent.phases.reject_removed_provider_env", lambda: None)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {
            "title": "Add lock",
            "body": "Prevents refresh stampede.",
            "headRefOid": "deadbeef1234",
            "files": [{"path": "auth/cache.py"}],
        },
    )
    monkeypatch.setattr(
        gh.client, "api",
        create_autospec(
            gh.client.api,
            return_value=CmdResult(
                0, "diff --git a/auth/cache.py b/auth/cache.py\n+x\n", "",
            ),
        ),
    )
    monkeypatch.setattr(review.explain, "generated_paths", lambda *a, **k: frozenset())

    def fake_explain(ctx, **kwargs):
        if error is not None:
            raise error
        return result or ExplainResult(
            tldr="Deduplicates token refreshes.",
            before=("Concurrent requests all hit auth.",),
            after=("One request refreshes while others wait.",),
            model="xai/grok-4.6",
        )

    monkeypatch.setattr(review.explain, "explain_pr", fake_explain)


def test_registered_in_pr_commands_and_board_features():
    spec = COMMANDS["explain"]
    assert spec.handler == "cli.pr_explain:cmd_explain"
    assert spec.contract == "cli.pr_explain:CONTRACT"
    assert spec.need == Need(LOCAL, update=False, locks=NO_LOCK)
    assert "pr-explain" in board.model.FEATURES


def test_missing_json_exits_usage(capsys):
    code = cli.pr_explain.cmd_explain([], make_ctx(pr_number=42, repo="o/r"))
    assert code == EXIT_USAGE
    assert "pr explain needs --json" in capsys.readouterr().err


def test_blank_out_exits_usage(capsys):
    code = cli.pr_explain.cmd_explain(["--json", "--out", "  "], make_ctx(pr_number=42, repo="o/r"))
    assert code == EXIT_USAGE
    assert "non-empty --out" in capsys.readouterr().err


def test_missing_pr_target_exits_usage(capsys):
    code = cli.pr_explain.cmd_explain(["--json"], make_ctx(pr_number=None, repo="o/r"))
    assert code == EXIT_USAGE
    assert "needs a PR" in capsys.readouterr().err


def test_stdout_emits_schema_1_document(monkeypatch, tmp_path, capsys):
    _stub_env(monkeypatch)
    code = cli.pr_explain.cmd_explain(
        ["--json"], make_ctx(pr_number=42, repo="o/r", worktree_root=tmp_path),
    )
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema"] == 1
    assert doc["repo"] == "o/r"
    assert doc["number"] == 42
    assert doc["head_sha"] == "deadbeef1234"
    assert doc["model"] == "xai/grok-4.6"
    assert doc["tldr"] == "Deduplicates token refreshes."
    assert doc["before"] == ["Concurrent requests all hit auth."]
    assert doc["after"] == ["One request refreshes while others wait."]
    assert doc["generated_at"].endswith("Z")


def test_out_writes_atomically_and_leaves_stdout_empty(monkeypatch, tmp_path, capsys):
    _stub_env(monkeypatch)
    out = tmp_path / "explain-o--r-42" / "explain.json"
    code = cli.pr_explain.cmd_explain(
        ["--json", "--out", str(out)],
        make_ctx(pr_number=42, repo="o/r", worktree_root=tmp_path),
    )
    assert code == 0
    assert capsys.readouterr().out == ""
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["schema"] == 1
    assert doc["head_sha"] == "deadbeef1234"


def test_failure_preserves_existing_out_file(monkeypatch, tmp_path):
    _stub_env(monkeypatch, error=ExplainError("model returned garbage"))
    out = tmp_path / "explain.json"
    out.write_text('{"schema":1,"tldr":"old"}\n', encoding="utf-8")
    code = cli.pr_explain.cmd_explain(
        ["--json", "--out", str(out)],
        make_ctx(pr_number=42, repo="o/r", worktree_root=tmp_path),
    )
    assert code == ExitCode.FAILURE
    assert json.loads(out.read_text(encoding="utf-8"))["tldr"] == "old"


def test_paginates_files_when_pr_view_is_truncated(monkeypatch, tmp_path):
    seen = {}
    _stub_env(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {
            "title": "Big PR",
            "body": "Body",
            "headRefOid": "deadbeef1234",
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
    monkeypatch.setattr(
        review.explain, "explain_pr",
        lambda ctx, **k: seen.update(files=ctx.files) or ExplainResult(
            tldr="t", before=("b",), after=("a",), model="m",
        ),
    )
    code = cli.pr_explain.cmd_explain(
        ["--json"], make_ctx(pr_number=6215, repo="o/r", worktree_root=tmp_path),
    )
    assert code == 0
    assert seen["files"] == ("a.go", "svc-branch/visit_post_items.go")


def test_fails_when_file_pagination_is_incomplete(monkeypatch, tmp_path, capsys):
    _stub_env(monkeypatch)
    monkeypatch.setattr(
        gh.client, "pr_view",
        lambda *a, **k: {
            "title": "Big PR",
            "body": "Body",
            "headRefOid": "deadbeef1234",
            "changedFiles": 136,
            "files": [{"path": "a.go"}],
        },
    )
    monkeypatch.setattr(
        gh.pr_pages, "fetch_pr_files",
        lambda repo, pr: gh.pr_pages.FileSet([{"path": "a.go", "additions": 1, "deletions": 0}], complete=False),
    )
    code = cli.pr_explain.cmd_explain(
        ["--json"], make_ctx(pr_number=6215, repo="o/r", worktree_root=tmp_path),
    )
    assert code == ExitCode.FAILURE
    assert "failed to fetch all changed files" in capsys.readouterr().err
