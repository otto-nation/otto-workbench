"""Merge lifecycle: clean merge, generated continue, abort, pause, resume, push."""

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

from conftest import add_self_origin, commit_all, git_in, git_out, init_repo, make_ctx

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import git.client  # noqa: E402
import rebase.commands  # noqa: E402
import rebase.inspect  # noqa: E402
import rebase.merge  # noqa: E402
import rebase.repo_regen  # noqa: E402
import rebase.survival  # noqa: E402
import rebase.types  # noqa: E402
from pr.domains import RebaseStatus  # noqa: E402


@pytest.fixture(autouse=True)
def _forget_cached_repo_reads():
    rebase.repo_regen.clear_caches()
    yield
    rebase.repo_regen.clear_caches()


def _write(repo: Path, name: str, body: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def _ctx(repo: Path):
    return make_ctx(worktree_root=repo, branch="feat", current_branch="feat")


def _report(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def _clean_pair(tmp_path) -> Path:
    """feat and main diverge on different files — merge has no conflicts."""
    repo = init_repo(tmp_path / "repo")
    _write(repo, "base.txt", "base\n")
    commit_all(repo, "base")
    git_in(repo, "checkout", "-b", "feat")
    _write(repo, "feat.txt", "feat\n")
    commit_all(repo, "feat")
    git_in(repo, "checkout", "main")
    _write(repo, "main.txt", "main\n")
    commit_all(repo, "main2")
    git_in(repo, "checkout", "feat")
    return repo


def _conflicted(tmp_path, *, feat: str, main: str, name: str = "file.txt") -> Path:
    """On feat, ready to merge main, which conflicts in *name*."""
    repo = init_repo(tmp_path / "repo")
    _write(repo, name, "base\n")
    commit_all(repo, "base")
    git_in(repo, "checkout", "-b", "feat")
    _write(repo, name, feat)
    commit_all(repo, "feat")
    git_in(repo, "checkout", "main")
    _write(repo, name, main)
    commit_all(repo, "main2")
    git_in(repo, "checkout", "feat")
    return repo


def _merge(repo: Path, ctx, *, stop_on_conflict: bool = False,
           mode=None, lease_expect: str | None = ""):
    return rebase.merge.cmd_merge(
        str(repo), ctx, mode or rebase.types.RunMode.REBASE_ONLY,
        target_ref="main", lease_expect=lease_expect,
        stop_on_conflict=stop_on_conflict,
    )


def test_clean_merge_completes_with_strategy_merge(tmp_path, capsys):
    repo = _clean_pair(tmp_path)
    ctx = _ctx(repo)
    rc = _merge(repo, ctx)
    payload = _report(capsys)
    assert rc == 0
    assert payload["status"] == RebaseStatus.COMPLETED.value
    assert payload["strategy"] == "merge"
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.COMPLETED.value
    assert state.strategy == "merge"
    assert not rebase.inspect.merge_in_progress(str(repo))
    assert (repo / "feat.txt").read_text() == "feat\n"
    assert (repo / "main.txt").read_text() == "main\n"


def test_generated_only_conflict_rebuilds_and_continues(tmp_path):
    repo = init_repo(tmp_path / "repo")
    _write(repo, "gen.txt", "DO NOT EDIT\nbase\n")
    _write(repo, "regen.py",
           "from pathlib import Path\n"
           "Path('gen.txt').write_text('DO NOT EDIT\\nregen\\n')\n")
    _write(repo, ".workbench.yml", "rebase:\n  regenerate:\n    - python3 regen.py\n")
    commit_all(repo, "base")
    git_in(repo, "checkout", "-b", "feat")
    _write(repo, "gen.txt", "DO NOT EDIT\nfeat\n")
    commit_all(repo, "feat")
    git_in(repo, "checkout", "main")
    _write(repo, "gen.txt", "DO NOT EDIT\nmain\n")
    commit_all(repo, "main2")
    git_in(repo, "checkout", "feat")
    rebase.repo_regen.clear_caches()
    ctx = _ctx(repo)
    rc = _merge(repo, ctx, mode=rebase.types.RunMode.REBASE_ONLY)
    assert rc == 0
    assert not rebase.inspect.merge_in_progress(str(repo))
    assert "regen" in (repo / "gen.txt").read_text()
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.COMPLETED.value
    assert state.strategy == "merge"


def test_handwritten_conflict_aborts_clean(tmp_path, capsys):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    pre = git_out(repo, "rev-parse", "HEAD").strip()
    rc = _merge(repo, ctx)
    report = _report(capsys)
    assert rc == rebase.types.CONFLICTS_EXIT
    assert report["tree"] == "clean"
    assert report["aborted"] is True
    assert report["status"] == "conflicts"
    assert not rebase.inspect.merge_in_progress(str(repo))
    assert git_out(repo, "rev-parse", "HEAD").strip() == pre == report["pre_rebase_head"]
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.ABORTED.value
    assert state.strategy == "merge"
    assert state.aborted is True


def test_stop_on_conflict_pauses_with_merge_head(tmp_path, capsys):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    rc = _merge(repo, ctx, stop_on_conflict=True)
    report = _report(capsys)
    assert rc == rebase.types.CONFLICTS_EXIT
    assert report["tree"] == "paused"
    assert report["aborted"] is False
    assert rebase.inspect.merge_in_progress(str(repo))
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.CONFLICTS.value
    assert state.strategy == "merge"


def test_cmd_abort_aborts_an_in_progress_merge(tmp_path):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    rc = _merge(repo, ctx, stop_on_conflict=True)
    assert rc == rebase.types.CONFLICTS_EXIT
    assert rebase.inspect.merge_in_progress(str(repo))
    rc = rebase.commands.cmd_abort(str(repo), ctx, target_ref="main")
    assert rc == 0
    assert not rebase.inspect.merge_in_progress(str(repo))
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.ABORTED.value
    assert state.strategy == "merge"


def test_cmd_push_refuses_while_merge_head_is_present(tmp_path):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    assert _merge(repo, ctx, stop_on_conflict=True) == rebase.types.CONFLICTS_EXIT
    assert rebase.inspect.merge_in_progress(str(repo))
    with mock.patch.object(rebase.commands, "cmd_push_head") as ff, \
         mock.patch.object(rebase.commands, "push_head") as force:
        rc = rebase.commands.cmd_push(str(repo), ctx, target_ref="main")
    assert rc == 1
    ff.assert_not_called()
    force.assert_not_called()
    assert rebase.inspect.merge_in_progress(str(repo))


def test_cmd_push_after_merge_uses_fast_forward_not_force_lease():
    ctx = mock.MagicMock()
    ctx.branch = "feat"
    state = mock.MagicMock()
    state.rebase.updated_at = "t"
    state.rebase.lease_expect = "abc1234"
    state.rebase.strategy = "merge"
    state.rebase.commits_replayed = 0
    state.rebase.conflicts_resolved = 0
    state.rebase.files_resolved = []
    state.rebase.files_stale = []
    state.rebase.files_one_sided = []
    state.rebase.one_sided_regions = []
    state.rebase.pre_rebase_head = "pre"
    state.rebase.fork_point = ""
    state.rebase.squashed_commits = 0
    saved = []
    with mock.patch.object(rebase.inspect, "rebase_in_progress", return_value=False), \
         mock.patch.object(rebase.inspect, "merge_in_progress", return_value=False), \
         mock.patch.object(rebase.inspect, "ref_exists", return_value=True), \
         mock.patch.object(rebase.types, "load_or_init", return_value=state), \
         mock.patch.object(
             rebase.types.RebaseOutcome, "save",
             lambda self, c: saved.append(self),
         ), \
         mock.patch.object(rebase.commands, "cmd_push_head", return_value=0) as ff, \
         mock.patch.object(rebase.commands, "push_head") as force:
        rc = rebase.commands.cmd_push(
            "/fake", ctx, target_ref="origin/main", verify=True,
        )
    assert rc == 0
    ff.assert_called_once()
    force.assert_not_called()
    assert ff.call_args.kwargs["expect"] == "abc1234"
    assert ff.call_args.kwargs["verify"] is True
    assert saved[0].strategy == "merge"
    assert saved[0].force_pushed is True


def test_resume_does_not_reissue_git_merge(tmp_path, capsys):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    assert _merge(repo, ctx, stop_on_conflict=True) == rebase.types.CONFLICTS_EXIT
    capsys.readouterr()
    assert rebase.inspect.merge_in_progress(str(repo))
    calls: list[tuple] = []
    real = git.client.run

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    with mock.patch.object(git.client, "run", side_effect=spy):
        rc = _merge(repo, ctx, stop_on_conflict=True)
    assert rc == rebase.types.CONFLICTS_EXIT
    reissued = [
        args for args in calls
        if args[:1] == ("merge",) and "--abort" not in args and args[-1:] == ("main",)
    ]
    assert reissued == []
    assert rebase.inspect.merge_in_progress(str(repo))


def test_resume_bare_pauses_instead_of_aborting(tmp_path, capsys):
    repo = _conflicted(tmp_path, feat="feature\n", main="main\n")
    ctx = _ctx(repo)
    assert _merge(repo, ctx, stop_on_conflict=True) == rebase.types.CONFLICTS_EXIT
    capsys.readouterr()
    pre = git_out(repo, "rev-parse", "HEAD").strip()
    rc = _merge(repo, ctx)
    report = _report(capsys)
    assert rc == rebase.types.CONFLICTS_EXIT
    assert report["tree"] == "paused"
    assert report["aborted"] is False
    assert rebase.inspect.merge_in_progress(str(repo))
    assert git_out(repo, "rev-parse", "HEAD").strip() == pre


def test_empty_lease_with_origin_feat_saves_outcome(tmp_path, capsys):
    repo = _clean_pair(tmp_path)
    add_self_origin(repo)
    git_in(repo, "push", "-q", "origin", "feat")
    ctx = _ctx(repo)
    rc = _merge(repo, ctx, lease_expect="", mode=rebase.types.RunMode.PUSH)
    payload = _report(capsys)
    assert rc == 1
    assert payload["status"] == RebaseStatus.COMPLETED.value
    assert payload["strategy"] == "merge"
    state = rebase.types.load_or_init(ctx).rebase
    assert state.status == RebaseStatus.COMPLETED.value
    assert state.strategy == "merge"
    assert not rebase.inspect.merge_in_progress(str(repo))


def test_cmd_abort_with_nothing_in_progress_returns_1():
    ctx = mock.MagicMock()
    with mock.patch.object(rebase.inspect, "rebase_in_progress", return_value=False), \
         mock.patch.object(rebase.inspect, "merge_in_progress", return_value=False):
        assert rebase.commands.cmd_abort("/fake", ctx, target_ref="origin/main") == 1


def test_fresh_merge_refuses_the_protected_default_branch(tmp_path, capsys):
    repo = _clean_pair(tmp_path)
    ctx = make_ctx(worktree_root=repo, branch="main", current_branch="main")
    rc = rebase.merge.cmd_merge(
        str(repo), ctx, rebase.types.RunMode.REBASE_ONLY,
        target_ref="feat", lease_expect="",
    )
    assert rc == 1
    assert "protected branch" in capsys.readouterr().err
    assert git_out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feat"


def test_fresh_merge_refuses_to_check_out_a_feature_into_the_default_worktree(
        tmp_path, capsys):
    repo = _clean_pair(tmp_path)
    git_in(repo, "checkout", "main")
    ctx = make_ctx(worktree_root=repo, branch="feat", current_branch="main")
    rc = rebase.merge.cmd_merge(
        str(repo), ctx, rebase.types.RunMode.REBASE_ONLY,
        target_ref="main", lease_expect="",
    )
    assert rc == 1
    assert "Refusing to check out feat" in capsys.readouterr().err
    assert git_out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


@pytest.mark.parametrize("mode", [
    rebase.types.RunMode.FIX_ONLY,
    rebase.types.RunMode.REBASE_ONLY,
])
def test_non_remote_names_one_sided_as_recorded_not_push_held(mode, capsys):
    ctx = mock.MagicMock()
    ctx.branch = "feat"
    tally = rebase.types.ResolutionTally(
        files=["a.py"], commits=1, one_sided=["a.py"],
        one_sided_regions=["aaa a.py"], pre_rebase_head="p0",
    )
    with mock.patch.object(rebase.types.RebaseOutcome, "save", lambda self, c: None), \
         mock.patch.object(rebase.types.RebaseOutcome, "emit", lambda self: None), \
         mock.patch.object(rebase.inspect, "ref_exists", return_value=False):
        rc = rebase.merge._complete(
            "/fake", ctx, mode, tally,
            target_ref="main", lease_expect="",
            verify=False, snapshot=None, trail=None,
        )
    assert rc == 0
    err = capsys.readouterr().err
    assert "push held" not in err
    assert "recorded" in err
    assert "pr update --push-only" in err
    assert "a.py" in err


def test_audit_one_sided_passes_stale_into_audit_paths():
    tally = rebase.types.ResolutionTally(stale=["gen.lock"], files=["a.py"])
    captured = {}

    def fake_audit_paths(cwd, paths, **kwargs):
        captured["paths"] = paths
        captured.update(kwargs)
        return ()

    with mock.patch.object(
             rebase.merge.rebase_inspect, "merge_in_progress", return_value=True,
         ), \
         mock.patch.object(git.client, "out", return_value="abc"), \
         mock.patch.object(
             rebase.merge.replay_audit, "audit_paths", side_effect=fake_audit_paths,
         ), \
         mock.patch.object(
             rebase.merge, "_merge_head_info", return_value=("sha", "subj"),
         ):
        assert rebase.merge._audit_one_sided("/fake", tally, ["a.py"]) is True
    assert captured["stale"] == tally.stale
    assert captured["paths"] == ["a.py"]


def test_audit_one_sided_records_a_trail_event_when_flagged():
    loss = rebase.survival.Loss(
        kind=rebase.survival.LossKind.REGION_ONE_SIDED,
        side=rebase.survival.Side.TARGET, line=3, blocking=False,
    )
    files = (rebase.survival.FileAudit("a.py", (loss,)),)
    trail = mock.MagicMock()
    tally = rebase.types.ResolutionTally()
    with mock.patch.object(
             rebase.merge.rebase_inspect, "merge_in_progress", return_value=True,
         ), \
         mock.patch.object(git.client, "out", return_value="abc"), \
         mock.patch.object(
             rebase.merge.replay_audit, "audit_paths", return_value=files,
         ), \
         mock.patch.object(
             rebase.merge, "_merge_head_info", return_value=("deadbee", "subj"),
         ):
        assert rebase.merge._audit_one_sided(
            "/fake", tally, ["a.py"], trail=trail,
        ) is True
    assert tally.one_sided == ["a.py"]
    trail.info.assert_called()
    action, detail = trail.info.call_args.args[:2]
    assert action == "replay_audit"
    assert "one side" in detail
    assert trail.info.call_args.kwargs["data"]["files"] == ["a.py"]
    assert trail.info.call_args.kwargs["data"]["commit"] == "deadbee"
