"""Tests for `prototype gc`: which rounds a cleanup may delete
(ai/lib/workspace/prototype_sweep.py, ai/lib/cli/prototype_gc.py)."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from workspace_support import make_container, reset_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.prototype  # noqa: E402
import workspace.prototype_sweep  # noqa: E402
import workspace.prototypes  # noqa: E402
from workspace.prototype_sweep import Disposition  # noqa: E402

DAY = 86400


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    return make_container(tmp_path_factory.mktemp("ws"))


@pytest.fixture
def container(_container: Path) -> Path:
    reset_workspace(_container)
    return _container


def age(path: Path, days: float) -> None:
    then = time.time() - days * DAY
    for base, dirs, files in os.walk(path):
        for name in (*dirs, *files):
            os.utime(os.path.join(base, name), (then, then))
    os.utime(path, (then, then))


def new_topic(container: Path, topic: str, days_old: float = 40) -> Path:
    made = workspace.prototypes.new_round(container / "workspace", topic)
    age(made, days_old)
    return made


def document(container: Path, name: str, status: str, topics: str, *, kind: str = "plans", archived: bool = False) -> None:
    extra = "pr: 5\n" if status == "shipped" else ""
    home = container / "workspace" / kind / ("archive" if archived else "")
    home.mkdir(parents=True, exist_ok=True)
    (home / name).write_text(
        f"---\nstatus: {status}\nbranch: feat/x\ncreated: 2026-01-01\n{extra}prototypes: {topics}\n---\n\n# T\n")


def dispositions(container: Path) -> dict[str, Disposition]:
    sweep = workspace.prototype_sweep.classify(container, time.time())
    return {t.name: t.disposition for t in sweep.topics}


def gc(container: Path, *args: str) -> int:
    return cli.prototype.main(["gc", "--repo-dir", str(container / "main"), *args])


# ── classification ────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["draft", "approved", "in-progress", "parked"])
def test_a_topic_a_live_document_names_is_live(container, status):
    new_topic(container, "t")
    document(container, "p.md", status, "t")
    assert dispositions(container) == {"t": Disposition.LIVE}


@pytest.mark.parametrize("status", ["shipped", "superseded"])
def test_a_topic_only_landed_documents_name_is_landed_once_past_the_grace_period(container, status):
    new_topic(container, "t")
    document(container, "p.md", status, "t")
    assert dispositions(container) == {"t": Disposition.LANDED}


def test_a_landed_topic_touched_inside_the_grace_period_is_kept(container):
    new_topic(container, "t", days_old=2)
    document(container, "p.md", "shipped", "t")
    assert dispositions(container) == {"t": Disposition.GRACE}


def test_one_live_document_keeps_a_topic_a_landed_one_also_names(container):
    new_topic(container, "t")
    document(container, "p.md", "shipped", "t")
    document(container, "s.md", "draft", "t", kind="specs")
    assert dispositions(container) == {"t": Disposition.LIVE}


def test_an_archived_shipped_document_still_lands_its_topic(container):
    new_topic(container, "t")
    document(container, "p.md", "shipped", "t", archived=True)
    assert dispositions(container) == {"t": Disposition.LANDED}


def test_a_topic_no_document_names_is_unreferenced(container):
    new_topic(container, "t")
    document(container, "p.md", "shipped", "other")
    assert dispositions(container) == {"t": Disposition.UNREFERENCED}


def test_a_document_that_cannot_be_read_makes_the_sweep_unreadable(container):
    new_topic(container, "t")
    (container / "workspace" / "plans" / "broken.md").write_text("# no frontmatter\n")
    assert len(workspace.prototype_sweep.classify(container, time.time()).unreadable) == 1


# ── the plan ──────────────────────────────────────────────────────────────


def planned(container: Path, age_days: float | None = None) -> workspace.prototype_sweep.Plan:
    now = time.time()
    return workspace.prototype_sweep.plan(workspace.prototype_sweep.classify(container, now), now, age_days)


def test_a_landed_topic_goes_whole_and_a_live_one_never(container):
    one = new_topic(container, "done")
    two = workspace.prototypes.new_round(container / "workspace", "done")
    age(two, 40)
    new_topic(container, "going")
    document(container, "a.md", "shipped", "done")
    document(container, "b.md", "in-progress", "going")
    got = planned(container, age_days=1)
    assert sorted(v.round.path for v in got.victims) == sorted([one, two])
    assert {v.reason for v in got.victims} == {"landed"}


def test_an_unreferenced_topic_is_only_named_once_stale_and_never_deleted_without_age(container):
    new_topic(container, "old", days_old=40)
    new_topic(container, "young", days_old=3)
    got = planned(container)
    assert got.victims == ()
    assert [t.name for t in got.stale_unreferenced] == ["old"]


def test_age_deletes_only_the_old_rounds_of_unreferenced_topics(container):
    old = new_topic(container, "t", days_old=40)
    young = workspace.prototypes.new_round(container / "workspace", "t")
    got = planned(container, age_days=30)
    assert [v.round.path for v in got.victims] == [old]
    assert young.exists()
    assert {v.reason for v in got.victims} == {"stale"}


def test_a_write_deep_in_a_round_keeps_it_out_of_the_age_cut(container):
    old = new_topic(container, "t", days_old=40)
    (old / "css").mkdir()
    (old / "css" / "app.css").write_text("edited")
    assert planned(container, age_days=30).victims == ()


def test_a_round_copied_from_an_old_one_is_not_stale(container):
    old = new_topic(container, "t", days_old=40)
    workspace.prototypes.new_round(container / "workspace", "t")
    assert [v.round.path for v in planned(container, age_days=30).victims] == [old]


# ── the command ───────────────────────────────────────────────────────────


def test_gc_is_a_dry_run_until_apply(container, capsys):
    landed = new_topic(container, "t")
    document(container, "p.md", "shipped", "t")
    assert gc(container) == 0
    assert "would delete" in capsys.readouterr().out and landed.exists()
    assert gc(container, "--apply") == 0
    assert not landed.exists() and not (container / "workspace" / "prototypes" / "t").exists()


def test_gc_leaves_a_live_topic_alone_even_with_age(container):
    live = new_topic(container, "t")
    document(container, "p.md", "draft", "t")
    assert gc(container, "--apply", "--age", "1") == 0
    assert live.exists()


def test_gc_warns_about_a_stale_unreferenced_topic_and_keeps_it(container, capsys):
    stale = new_topic(container, "forgotten")
    assert gc(container, "--apply") == 0
    out = capsys.readouterr()
    assert stale.exists()
    assert "forgotten" in out.err and "prototypes: forgotten" in out.err


def test_gc_skips_a_repo_with_an_unreadable_document_and_deletes_nothing(container, capsys):
    landed = new_topic(container, "t")
    document(container, "p.md", "shipped", "t")
    (container / "workspace" / "plans" / "broken.md").write_text("# no frontmatter\n")
    assert gc(container, "--apply", "--count") == 0
    out = capsys.readouterr()
    assert landed.exists()
    assert "skipped, 1 plan or spec could not be read" in out.err
    assert "removed=0" in out.out and "skipped=1" in out.out


def test_count_prints_one_line_and_quiet_drops_the_round_lines(container, capsys):
    new_topic(container, "t")
    document(container, "p.md", "shipped", "t")
    assert gc(container, "--apply", "--quiet", "--count") == 0
    assert capsys.readouterr().out == "repos=1 removed=1 stale_unreferenced=0 skipped=0 failed=0\n"


def test_apply_continues_past_a_failed_deletion_and_exits_nonzero(container, monkeypatch, capsys):
    first = new_topic(container, "a")
    second = new_topic(container, "b")
    document(container, "p.md", "shipped", "a, b")
    real = workspace.prototypes.remove

    def flaky(w, victims):
        if victims[0].topic == "a":
            raise OSError("boom")
        real(w, victims)

    monkeypatch.setattr(workspace.prototypes, "remove", flaky)
    code = gc(container, "--apply")
    out = capsys.readouterr()
    assert code == 1
    assert "boom" in out.err
    assert first.exists() and not second.exists()
    assert "1 deleted" in out.out and "1 failed" in out.out
