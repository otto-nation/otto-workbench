"""Tests for the one resolver of a repo's agent instructions file.

Review preflight, `workbench-rules project`, the SessionStart hook and the
`ai sync` shadow report all ask `core.project_context`; what each does with
the answer is tested with that caller, what the answer *is* is tested here.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import _load_lib, add_worktree, run_checked, seed_repo

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
REPO_ROOT = LIB_DIR.parent.parent
sys.path.insert(0, str(LIB_DIR))

import core.project_context  # noqa: E402

CLI = LIB_DIR / "core" / "project_context.py"

_git_layout = _load_lib("git_layout")


@pytest.fixture(autouse=True)
def _clear_git_layout_cache():
    _git_layout._CONTAINERS.clear()
    yield
    _git_layout._CONTAINERS.clear()


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _write(root: Path, rel: str, text: str = "x\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_agents_md_is_the_instructions_file(tmp_path):
    _write(tmp_path, "AGENTS.md")
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.path, ctx.state, ctx.shadows) == ("AGENTS.md", core.project_context.ContextState.AGENTS, ())
    assert core.project_context.migration_hint(ctx) == ""


def test_a_claude_md_alone_is_never_read_as_instructions(tmp_path):
    _write(tmp_path, "CLAUDE.md")
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.path, ctx.state, ctx.found) == ("", core.project_context.ContextState.LEGACY, False)
    assert ctx.shadows == ("CLAUDE.md",)


def test_legacy_hint_with_two_shadows_says_what_to_do_with_the_rest(tmp_path):
    _write(tmp_path, "CLAUDE.md")
    _write(tmp_path, ".claude/CLAUDE.md")
    hint = core.project_context.migration_hint(core.project_context.resolve(tmp_path))
    assert "fold the others into AGENTS.md, then delete them" in hint


def test_the_nested_claude_md_is_a_shadow_too(tmp_path):
    _write(tmp_path, ".claude/CLAUDE.md")
    ctx = core.project_context.resolve(tmp_path)
    assert ctx.shadows == (".claude/CLAUDE.md",)
    assert "git mv .claude/CLAUDE.md AGENTS.md" in core.project_context.migration_hint(ctx)


def test_both_files_resolve_to_agents_md_and_report_the_shadow(tmp_path):
    _write(tmp_path, "AGENTS.md")
    _write(tmp_path, "CLAUDE.md")
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.path, ctx.state, ctx.shadows) == (
        "AGENTS.md", core.project_context.ContextState.SPLIT, ("CLAUDE.md",))
    hint = core.project_context.migration_hint(ctx)
    assert "shadows AGENTS.md" in hint and "delete it" in hint


def test_a_tracked_nested_claude_md_shadows_the_root_agents_md(tmp_path):
    _git(tmp_path, "init", "-q")
    _write(tmp_path, "AGENTS.md")
    _write(tmp_path, "pkg/sub/CLAUDE.md")
    _git(tmp_path, "add", "-A")
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.state, ctx.shadows) == (core.project_context.ContextState.SPLIT, ("pkg/sub/CLAUDE.md",))


def test_the_workbenchs_guidelines_source_is_not_named_claude_md():
    # ai/claude/guidelines.md is installed as the user-level ~/.claude/CLAUDE.md;
    # its source keeps a different name so the repo tracks no CLAUDE.md at all.
    assert (REPO_ROOT / "ai" / "claude" / "guidelines.md").is_file()
    assert not (REPO_ROOT / "ai" / "claude" / "CLAUDE.md").exists()


def test_no_instructions_file_at_all(tmp_path):
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.path, ctx.state, ctx.found) == ("", core.project_context.ContextState.NONE, False)
    assert core.project_context.migration_hint(ctx) == ""


def test_a_directory_named_like_the_file_is_not_the_file(tmp_path):
    (tmp_path / "AGENTS.md").mkdir()
    ctx = core.project_context.resolve(tmp_path)
    assert (ctx.path, ctx.state) == ("", core.project_context.ContextState.NONE)


def test_the_legacy_hint_names_the_rename_and_never_performs_it(tmp_path):
    _write(tmp_path, "CLAUDE.md")
    hint = core.project_context.migration_hint(core.project_context.resolve(tmp_path))
    assert "git mv CLAUDE.md AGENTS.md" in hint
    assert (tmp_path / "CLAUDE.md").is_file()
    assert not (tmp_path / "AGENTS.md").exists()


def test_cli_prints_path_then_state(tmp_path):
    _write(tmp_path, "CLAUDE.md")
    out = subprocess.run([sys.executable, str(CLI), "--root", str(tmp_path)],
                         capture_output=True, text=True, check=True).stdout
    assert out == "\nlegacy\n"


def test_cli_shadows_lists_each_claude_md(tmp_path):
    _write(tmp_path, "AGENTS.md")
    _write(tmp_path, "CLAUDE.md")
    out = subprocess.run([sys.executable, str(CLI), "--root", str(tmp_path), "--shadows"],
                         capture_output=True, text=True, check=True).stdout
    assert out == "CLAUDE.md\n"


def test_cli_hint_is_empty_for_a_repo_on_agents_md(tmp_path):
    _write(tmp_path, "AGENTS.md")
    r = subprocess.run([sys.executable, str(CLI), "--root", str(tmp_path), "--hint"],
                       capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, "")


def test_cli_refuses_a_root_that_is_not_a_directory(tmp_path):
    r = subprocess.run([sys.executable, str(CLI), "--root", str(tmp_path / "nope")],
                       capture_output=True, text=True)
    assert r.returncode == 1
    assert "not a directory" in r.stderr


def test_bash_and_python_agree_on_the_minimum_claude_code_version():
    # lib/constants.sh carries the value for bash (the ai sync warning); this
    # module carries it for Python. One drifting from the other fails here.
    constants = (REPO_ROOT / "lib" / "constants.sh").read_text()
    m = re.search(r'^CLAUDE_CODE_MIN_VERSION="([^"]+)"$', constants, re.M)
    assert m, "lib/constants.sh defines no CLAUDE_CODE_MIN_VERSION"
    assert m.group(1) == core.project_context.CLAUDE_CODE_MIN_VERSION


def test_hint_prefers_root_claude_md_and_pluralises():
    ctx = core.project_context.ProjectContext(
        "", core.project_context.ContextState.LEGACY,
        ("Apps/CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.md"))
    assert "git mv CLAUDE.md AGENTS.md" in core.project_context.migration_hint(ctx)
    split = core.project_context.ProjectContext(
        "AGENTS.md", core.project_context.ContextState.SPLIT, ("CLAUDE.md", "a/CLAUDE.md"))
    hint = core.project_context.migration_hint(split)
    assert "fold them" in hint and "delete them" in hint


def test_architecture_finds_agents_in_non_git_directory(tmp_path):
    _write(tmp_path, ".agents/architecture.md", "arch\n")
    path = core.project_context.architecture_path(tmp_path)
    assert path == tmp_path / ".agents" / "architecture.md"
    assert path.read_text() == "arch\n"


def test_resolve_architecture_non_git_relative_start_is_absolute(tmp_path, monkeypatch):
    _write(tmp_path, ".agents/architecture.md", "arch\n")
    monkeypatch.chdir(tmp_path)
    ctx = core.project_context.resolve_architecture(Path("."))
    assert ctx.path is not None
    assert ctx.path.is_absolute()
    assert ctx.path == (tmp_path / ".agents" / "architecture.md").resolve()


def test_architecture_ignores_claude_architecture_md(tmp_path):
    _write(tmp_path, ".claude/architecture.md", "old\n")
    ctx = core.project_context.resolve_architecture(tmp_path)
    assert not ctx.found
    assert ctx.mode is core.project_context.ArchitectureMode.NONE
    assert ctx.path is None
    assert core.project_context.architecture_path(tmp_path) is None


def test_architecture_missing_is_none(tmp_path):
    assert core.project_context.architecture_path(tmp_path) is None


def test_resolve_architecture_finds_private_from_worktree_and_subdir(container):
    priv = container / "architecture.md"
    priv.write_text("# Private\n")
    feat = add_worktree(container, "feat")
    nested = feat / "pkg" / "sub"
    nested.mkdir(parents=True)

    from_wt = core.project_context.resolve_architecture(feat)
    from_sub = core.project_context.resolve_architecture(nested)

    assert from_wt.found and from_wt.path == priv
    assert from_wt.mode is core.project_context.ArchitectureMode.PRIVATE
    assert from_wt.label == "architecture.md (private)"
    assert from_wt.worktree == feat
    assert from_wt.container == container
    assert not from_wt.conflict
    assert from_sub.path == priv
    assert core.project_context.architecture_path(feat) == priv


def test_resolve_architecture_prefers_committed_over_private_and_flags_conflict(container):
    feat = add_worktree(container, "feat")
    committed = feat / ".agents" / "architecture.md"
    _write(feat, ".agents/architecture.md", "# Committed\n")
    priv = container / "architecture.md"
    priv.write_text("# Private\n")

    ctx = core.project_context.resolve_architecture(feat)

    assert ctx.path == committed
    assert ctx.mode is core.project_context.ArchitectureMode.COMMITTED
    assert ctx.label == ".agents/architecture.md"
    assert ctx.conflict is True
    assert ctx.others == (priv,)


def test_resolve_architecture_ignores_claude_architecture_md_in_worktree(container):
    feat = add_worktree(container, "feat")
    _write(feat, ".claude/architecture.md", "# Ignored\n")

    alone = core.project_context.resolve_architecture(feat)
    assert not alone.found
    assert alone.mode is core.project_context.ArchitectureMode.NONE
    assert alone.path is None
    assert alone.others == ()
    assert alone.conflict is False

    priv = container / "architecture.md"
    priv.write_text("# Private\n")
    with_priv = core.project_context.resolve_architecture(feat)
    assert with_priv.path == priv
    assert with_priv.mode is core.project_context.ArchitectureMode.PRIVATE
    assert with_priv.conflict is False
    assert with_priv.others == ()


def test_resolve_architecture_from_bare_container_with_default_worktree(container):
    priv = container / "architecture.md"
    priv.write_text("# Private\n")

    ctx = core.project_context.resolve_architecture(container)

    assert ctx.found and ctx.path == priv
    assert ctx.mode is core.project_context.ArchitectureMode.PRIVATE
    assert ctx.worktree == container / "main"
    assert ctx.container == container


def test_resolve_architecture_from_bare_container_with_no_worktree(tmp_path):
    seed = seed_repo(tmp_path / "seed")
    bare = tmp_path / "bare-container"
    run_checked(["git", "clone", "-q", "--bare", str(seed), str(bare / ".git")])
    priv = bare / "architecture.md"
    priv.write_text("# Private\n")
    # A stray .agents/architecture.md at the container root must never be read
    # as committed because a bare container has no working tree.
    _write(bare, ".agents/architecture.md", "# Stray\n")

    ctx = core.project_context.resolve_architecture(bare)

    assert ctx.path == priv
    assert ctx.mode is core.project_context.ArchitectureMode.PRIVATE
    assert ctx.worktree is None
    assert ctx.container == bare
    assert not ctx.conflict


def test_resolve_architecture_ignores_directory_named_architecture_md(container):
    (container / "architecture.md").mkdir()

    ctx = core.project_context.resolve_architecture(container / "main")

    assert not ctx.found
    assert ctx.mode is core.project_context.ArchitectureMode.NONE
    assert ctx.path is None


def test_resolve_architecture_plain_clone_never_reads_parent_architecture_md(tmp_path):
    repo = seed_repo(tmp_path / "repo")
    # Parent directory belongs to somebody else, never a container.
    (tmp_path / "architecture.md").write_text("# Unrelated\n")

    ctx = core.project_context.resolve_architecture(repo)

    assert not ctx.found
    assert ctx.container is None
    assert ctx.worktree == repo


def test_architecture_target_committed_and_private_in_container(container):
    feat = add_worktree(container, "feat")

    committed = core.project_context.architecture_target(
        feat,
        core.project_context.ArchitectureMode.COMMITTED,
    )
    private = core.project_context.architecture_target(
        feat,
        core.project_context.ArchitectureMode.PRIVATE,
    )

    assert committed.ok and committed.path == feat / ".agents" / "architecture.md"
    assert private.ok and private.path == container / "architecture.md"


def test_architecture_target_resolves_from_worktree_subdir(container):
    feat = add_worktree(container, "feat")
    nested = feat / "a" / "b"
    nested.mkdir(parents=True)

    committed = core.project_context.architecture_target(
        nested, core.project_context.ArchitectureMode.COMMITTED,
    )
    private = core.project_context.architecture_target(
        nested, core.project_context.ArchitectureMode.PRIVATE,
    )

    assert committed.ok and committed.path == feat / ".agents" / "architecture.md"
    assert private.ok and private.path == container / "architecture.md"


def test_architecture_target_private_refuses_plain_clone(tmp_path):
    repo = seed_repo(tmp_path / "repo")

    target = core.project_context.architecture_target(
        repo, core.project_context.ArchitectureMode.PRIVATE,
    )

    assert not target.ok
    assert target.path is None
    assert "wt-init" in target.error


def test_architecture_target_committed_refuses_empty_container_and_non_git(tmp_path, monkeypatch):
    seed = seed_repo(tmp_path / "seed")
    bare = tmp_path / "empty-container"
    run_checked(["git", "clone", "-q", "--bare", str(seed), str(bare / ".git")])
    plain = tmp_path / "not-a-repo"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))

    from_bare = core.project_context.architecture_target(
        bare, core.project_context.ArchitectureMode.COMMITTED,
    )
    from_plain = core.project_context.architecture_target(
        plain, core.project_context.ArchitectureMode.COMMITTED,
    )

    assert not from_bare.ok and "no resolvable default worktree" in from_bare.error
    assert not from_plain.ok and "git working tree" in from_plain.error


def test_architecture_target_rejects_non_writable_mode(container):
    with pytest.raises(ValueError, match="committed.*private"):
        core.project_context.architecture_target(
            container / "main", core.project_context.ArchitectureMode.NONE,
        )


def test_resolve_architecture_ignores_inherited_git_dir(container, tmp_path, monkeypatch):
    other = seed_repo(tmp_path / "other")
    _write(other, ".agents/architecture.md", "# Wrong repo\n")
    priv = container / "architecture.md"
    priv.write_text("# Right repo\n")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))

    ctx = core.project_context.resolve_architecture(container / "main")

    assert ctx.path == priv
    assert ctx.mode is core.project_context.ArchitectureMode.PRIVATE
