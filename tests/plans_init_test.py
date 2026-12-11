"""Tests for plans init (ai/lib/workspace/legacy.py, init.py, ai/lib/cli/plans_init.py)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from workspace_support import GIT_ENV, make_container, reset_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.plans_init  # noqa: E402
import core.workspace_docs  # noqa: E402
import workspace.init  # noqa: E402
import workspace.listing  # noqa: E402
import workspace.update  # noqa: E402
from core.workspace_docs import Kind, Status  # noqa: E402
from workspace.init import Outcome  # noqa: E402
from workspace.legacy import Basis, propose  # noqa: E402


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    return make_container(tmp_path_factory.mktemp("ws"))


@pytest.fixture
def container(_container: Path) -> Path:
    return reset_workspace(_container)


def write(container: Path, kind: str, name: str, text: str | bytes) -> Path:
    path = container / "workspace" / kind / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return path


def run_cli(container: Path, tmp_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**GIT_ENV, "WORKBENCH_STATE_DIR": str(tmp_path / "state")}
    return subprocess.run([str(BIN), "init", "--repo-dir", str(container / "main"), *args],
                          capture_output=True, text=True, env=env)


# ─── legacy.propose ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("line, status", [
    ("**Status:** Draft for review — no code written", Status.DRAFT),
    ("> **Status:** approved", Status.APPROVED),
    ("Status: Accepted for implementation", Status.APPROVED),
    ("**Status**: superseded by the pr-board plan", Status.SUPERSEDED),
    ("status: parked until the queue lands", Status.PARKED),
    ("**Status:** draft for review, 2026-11-07. Nothing implemented.", Status.DRAFT),
    ("**Status:** approved in session; not implemented", Status.APPROVED),
])
def test_a_status_line_opening_with_a_known_word_sets_the_status(line, status):
    got = propose(Kind.PLAN, f"# T\n\n{line}\n", frozenset())

    assert (got.status, got.basis) == (status, Basis.STATUS_LINE)


@pytest.mark.parametrize("line", [
    "approved; implemented on branch isaac/feat/x",
    "Draft, shipped in #12",
    "approved — merged, follow-ups remain",
])
def test_a_status_line_that_also_says_the_work_is_done_is_not_believed(line):
    got = propose(Kind.PLAN, f"# T\n\nStatus: {line}\n", frozenset())

    assert (got.status, got.basis) == (Status.PARKED, Basis.CONFLICT)


@pytest.mark.parametrize("line", ["design approved section by section", "decisions taken (§ 5)", "plan, not started"])
def test_a_status_line_opening_with_other_words_is_parked(line):
    got = propose(Kind.PLAN, f"# T\n\nStatus: {line}\n", frozenset())

    assert (got.status, got.basis, got.quote) == (Status.PARKED, Basis.UNCLEAR, line)


def test_no_status_line_is_parked_and_a_line_below_the_opening_block_is_not_read():
    deep = "\n" * 40 + "Status: approved\n"

    assert propose(Kind.PLAN, "# T\n\nno status here\n", frozenset()).basis is Basis.NO_STATUS
    assert propose(Kind.PLAN, "# T\n" + deep, frozenset()).status is Status.PARKED


def test_the_shipped_and_in_progress_statuses_are_never_proposed():
    for word in ("shipped", "in-progress", "implemented", "merged"):
        assert propose(Kind.PLAN, f"Status: {word}\n", frozenset()).status is Status.PARKED


def test_a_spec_line_names_a_spec_only_when_exactly_one_named_file_exists():
    specs = frozenset({"a.md", "b.md"})

    def spec(line: str, kind: Kind = Kind.PLAN):
        return propose(kind, f"# T\n\n{line}\n", specs).spec

    assert spec("**Spec:** `workspace/specs/a-design.md` (§ 3)") == "a.md"
    assert spec("**Spec:** a-design.md and b-design.md") is None
    assert spec("**Spec:** missing.md") is None
    assert spec("**Spec:** this document's Design section") is None
    assert spec("**Spec:** a-design.md", Kind.SPEC) is None


# ─── init_container ──────────────────────────────────────────────────────────

LEGACY = "# Old plan\n\n**Status:** Draft for review\n\n- [x] one\n- [ ] two\n"


def test_a_dry_run_reports_each_document_and_writes_nothing(container):
    plan = write(container, "plans", "2026-01-01-p.md", LEGACY)
    before = plan.read_bytes()

    (result,) = workspace.init.init_container(container, None)

    assert (result.outcome, result.proposal.status) == (Outcome.WOULD_ADD, Status.DRAFT)
    assert plan.read_bytes() == before


def test_applying_prepends_a_valid_block_renames_and_keeps_the_body_byte_for_byte(container, tmp_path):
    plan = write(container, "plans", "2026-01-01-p.md", LEGACY)
    backup = tmp_path / "bk"

    (result,) = workspace.init.init_container(container, backup)

    assert result.outcome is Outcome.ADDED
    renamed = container / "workspace" / "plans" / "p.md"
    assert not plan.exists() and renamed.exists()
    assert renamed.read_text() == "---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-01\n---\n\n" + LEGACY
    assert core.workspace_docs.parse(Kind.PLAN, renamed.read_text(), name="p.md").ok
    assert (backup / "plans" / "2026-01-01-p.md").read_text() == LEGACY


def test_a_second_run_finds_nothing_to_do(container, tmp_path):
    write(container, "plans", "2026-01-01-p.md", LEGACY)
    workspace.init.init_container(container, tmp_path / "bk")

    assert workspace.init.init_container(container, tmp_path / "bk2") == []
    assert not (tmp_path / "bk2").exists()


def test_a_document_with_a_block_is_left_alone_whether_the_block_is_valid_or_not(container, tmp_path):
    valid = write(container, "plans", "valid.md", "---\nstatus: approved\nbranch: n/a\ncreated: 2026-01-01\n---\n\n# T\n")
    broken = write(container, "plans", "broken.md", "---\nstatus: nonsense\n---\n\n# T\n")
    before = (valid.read_bytes(), broken.read_bytes())

    assert workspace.init.init_container(container, tmp_path / "bk") == []

    assert (valid.read_bytes(), broken.read_bytes()) == before


def test_a_document_with_a_block_missing_created_and_with_a_legacy_filename_is_upgraded(container, tmp_path):
    plan = write(container, "plans", "2026-01-05-topic-plan.md",
                 "---\nstatus: approved\nbranch: isaac/feat/x\nspec: 2026-01-04-topic-design.md\n---\n\n# T\n")
    spec = write(container, "specs", "2026-01-04-topic-design.md",
                 "---\nstatus: approved\nbranch: isaac/feat/x\n---\n\n# S\n")

    results = workspace.init.init_container(container, tmp_path / "bk")

    assert len(results) == 2 and all(r.outcome is Outcome.ADDED for r in results)
    assert not plan.exists() and not spec.exists()
    new_plan = container / "workspace" / "plans" / "topic.md"
    new_spec = container / "workspace" / "specs" / "topic.md"
    assert new_plan.read_text() == (
        "---\nstatus: approved\nbranch: isaac/feat/x\ncreated: 2026-01-05\nspec: topic.md\n---\n\n# T\n"
    )
    assert new_spec.read_text() == (
        "---\nstatus: approved\nbranch: isaac/feat/x\ncreated: 2026-01-04\n---\n\n# S\n"
    )


def test_rename_collision_is_refused_rather_than_silently_skipped(container, tmp_path):
    live = write(container, "plans", "topic.md",
                 "---\nstatus: approved\nbranch: n/a\ncreated: 2026-01-01\n---\n\n# Live\n")
    sibling = write(container, "plans", "topic-plan.md",
                    "---\nstatus: approved\nbranch: n/a\ncreated: 2026-01-02\n---\n\n# Sibling\n")
    first = write(container, "plans", "2026-01-01-same.md", LEGACY)
    second = write(container, "plans", "2026-01-02-same.md", LEGACY)

    results = workspace.init.init_container(container, tmp_path / "bk")
    refused = {Path(r.path).name: r for r in results if r.outcome is Outcome.REFUSED}
    assert "topic-plan.md" in refused and not refused["topic-plan.md"].retryable
    assert "2026-01-02-same.md" in refused and not refused["2026-01-02-same.md"].retryable
    assert live.read_text().startswith("---\nstatus: approved")
    assert sibling.exists() and sibling.read_text() == (
        "---\nstatus: approved\nbranch: n/a\ncreated: 2026-01-02\n---\n\n# Sibling\n")
    assert (container / "workspace" / "plans" / "same.md").exists()
    assert first.exists() is False
    again = workspace.init.init_container(container, tmp_path / "bk2")
    assert all(r.outcome is Outcome.REFUSED for r in again if Path(r.path).name in refused)


def test_spec_is_not_rewritten_when_target_spec_is_missing_or_collided(container, tmp_path):
    write(container, "specs", "alpha.md",
          "---\nstatus: approved\nbranch: n/a\ncreated: 2026-01-01\n---\n\n# Winner\n")
    collided = write(container, "specs", "2026-01-02-alpha-design.md",
                     "---\nstatus: approved\nbranch: n/a\n---\n\n# Collided\n")
    missing = write(container, "plans", "2026-01-03-missing-plan.md",
                    "---\nstatus: approved\nbranch: n/a\nspec: 2026-01-04-gone-design.md\n---\n\n# M\n")
    referring = write(container, "plans", "2026-01-03-ref-plan.md",
                      "---\nstatus: approved\nbranch: n/a\nspec: 2026-01-02-alpha-design.md\n---\n\n# R\n")

    results = workspace.init.init_container(container, tmp_path / "bk")
    texts = missing.read_text() + referring.read_text() + collided.read_text()
    assert "spec: gone.md" not in texts and "spec: alpha.md\n" not in referring.read_text()
    assert "spec: 2026-01-04-gone-design.md\n" in missing.read_text()
    assert "spec: 2026-01-02-alpha-design.md\n" in referring.read_text()
    assert collided.exists()
    assert all(r.outcome is not Outcome.ADDED or "spec: alpha.md" not in Path(r.path).read_text()
               for r in results if r.kind is Kind.PLAN)


def test_legacy_rename_refuses_and_preserves_concurrently_created_dest(container, tmp_path, monkeypatch):
    plan = write(container, "plans", "2026-01-01-p.md", LEGACY)
    dest = container / "workspace" / "plans" / "p.md"
    real = workspace.update.backup_file

    def sneak(path, saved):
        dest.write_text("# concurrent\n")
        return real(path, saved)

    monkeypatch.setattr(workspace.update, "backup_file", sneak)
    (result,) = workspace.init.init_container(container, tmp_path / "bk")

    assert result.outcome is Outcome.REFUSED and result.retryable
    assert dest.read_text() == "# concurrent\n"
    assert plan.read_text() == LEGACY
    assert not (tmp_path / "bk" / "plans" / "2026-01-01-p.md").exists()


def test_a_plan_naming_an_existing_spec_gets_the_spec_and_both_list_as_valid(container, tmp_path):
    write(container, "plans", "2026-01-01-p.md", "# P\n\n**Spec:** `2026-01-01-p-design.md`\n")
    write(container, "specs", "2026-01-01-p-design.md", "# S\n\nStatus: approved\n")

    workspace.init.init_container(container, tmp_path / "bk")

    docs = {(d.kind, d.name): d for d in workspace.listing.list_container(container).docs}
    assert all(not d.problems for d in docs.values())
    assert docs[(Kind.PLAN, "p.md")].spec_exists is True
    assert docs[(Kind.PLAN, "p.md")].meta.spec == "p.md"
    assert docs[(Kind.SPEC, "p.md")].linked_plans == ("p.md",)
    assert docs[(Kind.SPEC, "p.md")].meta.status is Status.APPROVED


def test_crlf_endings_and_a_byte_order_mark_are_kept(container, tmp_path):
    crlf = write(container, "plans", "2026-01-01-crlf.md", "# T\r\n\r\nStatus: draft\r\n")
    bom = write(container, "plans", "2026-01-01-bom.md", "\ufeff# T\n")

    workspace.init.init_container(container, tmp_path / "bk")

    new_crlf = container / "workspace" / "plans" / "crlf.md"
    new_bom = container / "workspace" / "plans" / "bom.md"
    assert new_crlf.read_bytes() == (
        b"---\r\nstatus: draft\r\nbranch: n/a\r\ncreated: 2026-01-01\r\n---\r\n\r\n# T\r\n\r\nStatus: draft\r\n"
    )
    assert new_bom.read_bytes() == (
        "\ufeff---\nstatus: parked\nbranch: n/a\ncreated: 2026-01-01\n---\n\n# T\n".encode("utf-8")
    )
    assert core.workspace_docs.parse(Kind.PLAN, new_bom.read_text(encoding="utf-8"), name="bom.md").ok


def test_a_file_that_is_not_utf8_is_refused_and_left_as_it_was(container, tmp_path):
    path = write(container, "plans", "latin.md", b"# T\n\xe9\n")

    (result,) = workspace.init.init_container(container, tmp_path / "bk")

    assert result.outcome is Outcome.REFUSED
    assert "UTF-8" in result.reason
    assert path.read_bytes() == b"# T\n\xe9\n"
    assert not (tmp_path / "bk").exists()


def test_a_file_whose_backup_cannot_be_made_is_not_written(container, tmp_path):
    path = write(container, "plans", "p.md", LEGACY)
    taken = tmp_path / "bk" / "plans" / "p.md"
    taken.parent.mkdir(parents=True)
    taken.write_text("an earlier copy")

    (result,) = workspace.init.init_container(container, tmp_path / "bk")

    assert result.outcome is Outcome.REFUSED
    assert path.read_text() == LEGACY
    assert taken.read_text() == "an earlier copy"


# ─── the command ─────────────────────────────────────────────────────────────

def test_the_command_is_a_dry_run_unless_told_to_apply(container, tmp_path):
    plan = write(container, "plans", "2026-01-01-p.md", LEGACY)

    out = run_cli(container, tmp_path)

    assert out.returncode == 0, out.stderr
    assert "would add  draft" in out.stdout
    assert "dry run, nothing written" in out.stdout
    assert plan.read_text() == LEGACY
    assert not (tmp_path / "state").exists()


def test_apply_writes_and_saves_the_originals_under_the_state_root(container, tmp_path):
    plan = write(container, "plans", "2026-01-01-p.md", LEGACY)

    out = run_cli(container, tmp_path, "--apply")

    assert out.returncode == 0, out.stderr
    renamed = container / "workspace" / "plans" / "p.md"
    assert not plan.exists() and renamed.read_text().startswith("---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-01\n---\n")
    (saved,) = (tmp_path / "state" / "workspace-backup").glob("proj-*/*/plans/2026-01-01-p.md")
    assert saved.read_text() == LEGACY
    assert "originals saved under" in out.stdout


def test_an_archived_legacy_document_is_given_a_block_and_a_live_one_of_its_name_is_not_overwritten(container, tmp_path):
    (container / "workspace" / "plans" / "archive").mkdir()
    live = write(container, "plans", "same.md", LEGACY)
    old = container / "workspace" / "plans" / "archive" / "same.md"
    old.write_text("# Old\n\n**Status:** approved\n")

    out = run_cli(container, tmp_path, "--apply")

    assert out.returncode == 0
    assert "plans/archive/same.md" in out.stdout
    assert core.workspace_docs.parse(Kind.PLAN, old.read_text()).meta.status is Status.PARKED
    assert core.workspace_docs.parse(Kind.PLAN, live.read_text()).ok
    saved = sorted(p.relative_to(tmp_path / "state" / "workspace-backup").parts[2:]
                   for p in (tmp_path / "state" / "workspace-backup").glob("proj-*/*/plans/**/same.md"))
    assert saved == [("plans", "archive", "same.md"), ("plans", "same.md")]


@pytest.mark.parametrize("said, status", [
    ("approved", Status.PARKED),
    ("draft", Status.PARKED),
    ("superseded", Status.SUPERSEDED),
    ("parked", Status.PARKED),
])
def test_in_archive_a_status_the_document_gives_itself_must_not_be_live(said, status):
    text = f"# T\n\n**Status:** {said}\n"
    assert propose(Kind.PLAN, text, set(), archived=True).status is status
    assert propose(Kind.PLAN, text, set(), archived=True).basis in (Basis.ARCHIVED, Basis.STATUS_LINE)


def test_an_archived_document_that_says_approved_is_not_believed_and_says_why():
    found = propose(Kind.PLAN, "# T\n\n**Status:** approved\n", set(), archived=True)
    assert (found.status, found.basis, found.quote) == (Status.PARKED, Basis.ARCHIVED, "approved")


def test_a_container_named_specs_does_not_make_a_plans_error_a_specs_error(tmp_path):
    container = tmp_path / "specs"
    assert not workspace.init._in_specs(container, str(container / "workspace" / "plans"))
    assert workspace.init._in_specs(container, str(container / "workspace" / "specs"))
    assert workspace.init._in_specs(container, str(container / "workspace" / "specs" / "archive"))


def test_quiet_prints_one_summary_line_and_nothing_when_there_is_nothing_to_do(container, tmp_path):
    write(container, "plans", "a.md", LEGACY)
    write(container, "plans", "b.md", LEGACY)

    first = run_cli(container, tmp_path, "--apply", "--quiet")
    second = run_cli(container, tmp_path, "--apply", "--quiet")

    assert first.stdout.strip() == "plans init: 2 upgraded"
    assert (second.returncode, second.stdout, second.stderr) == (0, "", "")


def test_a_refused_document_makes_the_exit_status_one_and_is_named_on_stderr(container, tmp_path):
    write(container, "plans", "latin.md", b"# T\n\xe9\n")

    out = run_cli(container, tmp_path, "--apply", "--quiet")

    assert out.returncode == 1
    assert "latin.md" in out.stderr and "UTF-8" in out.stderr


def test_an_ordinary_clone_has_no_workspace_and_is_not_an_error(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    subprocess.run(["git", "init", "-q", str(clone)], check=True, env=GIT_ENV)

    out = subprocess.run([str(BIN), "init", "--repo-dir", str(clone)], capture_output=True, text=True, env=GIT_ENV)

    assert (out.returncode, out.stdout.strip()) == (0, "plans init: no plan or spec needs upgrading")


def test_usage_errors_exit_two_and_version_prints(tmp_path):
    missing = subprocess.run([str(BIN), "init", "--repo-dir", str(tmp_path / "nope")], capture_output=True, text=True)
    both = subprocess.run([str(BIN), "init", "--all", "--repo-dir", str(tmp_path)], capture_output=True, text=True)
    version = subprocess.run([str(BIN), "init", "-V"], capture_output=True, text=True)

    assert (missing.returncode, both.returncode, version.returncode) == (2, 2, 0)
    assert version.stdout.startswith("plans init")


def test_a_failed_backup_is_reported_as_one_and_is_retryable(container, tmp_path):
    write(container, "plans", "p.md", LEGACY)
    taken = tmp_path / "bk" / "plans" / "p.md"
    taken.parent.mkdir(parents=True)
    taken.write_text("an earlier copy")

    (result,) = workspace.init.init_container(container, tmp_path / "bk")

    assert result.retryable and "cannot back up" in result.reason


def test_a_failed_write_removes_the_unused_backup(container, tmp_path, monkeypatch):
    write(container, "plans", "p.md", LEGACY)

    def boom(*_a):
        raise OSError("disk")
    monkeypatch.setattr(workspace.update, "replace_text", boom)

    (result,) = workspace.init.init_container(container, tmp_path / "bk")

    assert "cannot write" in result.reason
    assert not (tmp_path / "bk" / "plans" / "p.md").exists()


def test_an_unreadable_specs_dir_is_refused_and_holds_plans_back(container, tmp_path, monkeypatch):
    plan = write(container, "plans", "p.md", LEGACY)
    real = workspace.listing.list_container

    def specs_failed(path, **kwargs):
        found = real(path, **kwargs)
        denied = workspace.listing.ReadError(str(path / "workspace" / "specs"), "permission denied")
        return workspace.listing.Listing(found.docs, (*found.errors, denied))
    monkeypatch.setattr(workspace.listing, "list_container", specs_failed)

    results = workspace.init.init_container(container, tmp_path / "bk")

    assert {r.path.rsplit("/", 1)[-1] for r in results} == {"specs", "p.md"}
    assert all(r.outcome is Outcome.REFUSED and r.retryable for r in results)
    assert plan.read_text() == LEGACY


def test_backup_dirs_of_same_named_containers_differ(tmp_path):
    a, b = tmp_path / "x" / "proj", tmp_path / "y" / "proj"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    assert workspace.update.backup_dir(a, "s") != workspace.update.backup_dir(b, "s")


def test_negated_done_words_and_a_later_spec_line():
    assert propose(Kind.PLAN, "Status: draft - no code implemented\n", frozenset()).status is Status.DRAFT
    assert propose(Kind.PLAN, "Status: draft, not been implemented\n", frozenset()).status is Status.DRAFT
    text = "Spec: gone.md\nSpec: real.md\n"
    assert propose(Kind.PLAN, text, frozenset({"real.md"})).spec == "real.md"


def test_the_command_exits_75_for_a_retryable_refusal_and_1_for_a_content_refusal(container, tmp_path, monkeypatch):
    def refused(retryable: bool):
        result = workspace.init.Result("proj", Kind.PLAN, "/w/plans/p.md", Outcome.REFUSED, None, "why", retryable)
        return lambda *_a: [result]
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    args = ["--repo-dir", str(container / "main"), "--apply", "--quiet"]

    monkeypatch.setattr(workspace.init, "init_container", refused(True))
    retry = cli.plans_init.main(args)
    monkeypatch.setattr(workspace.init, "init_container", refused(False))
    content = cli.plans_init.main(args)

    assert (retry, content) == (75, 1)


def test_backup_dir_names_relative_container_by_resolved_name(tmp_path, monkeypatch):
    (tmp_path / "repo").mkdir()
    monkeypatch.chdir(tmp_path / "repo")
    assert workspace.update.backup_dir(Path("."), "s").parent.name.startswith("repo-")

