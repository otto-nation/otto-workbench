import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import pytest  # noqa: E402

from core.workspace_docs import (  # noqa: E402
    ARCHIVABLE, WORKSPACE_DIRNAME, DocMeta, Kind, Status, Tasks, derive, is_archived, kind_of, parse,
)

WS = "/repo/workspace"


def doc(*lines: str) -> str:
    return "\n".join(["---", *lines, "---", "", "# Title", ""])


def fields(parsed) -> list[str]:
    return [p.field for p in parsed.problems]


def test_bom_and_crlf_frontmatter_are_read():
    text = "\ufeff" + doc("status: draft", "branch: not-created").replace("\n", "\r\n")
    assert parse(Kind.PLAN, text).ok


def test_empty_input_is_no_frontmatter_not_an_error():
    assert fields(parse(Kind.PLAN, "")) == ["frontmatter"]


def test_unclosed_block_still_reports_earlier_problems():
    parsed = parse(Kind.PLAN, "---\nstatus: draft\nstatus: draft\nnot a pair\n")
    assert len(parsed.problems) == 3


def test_valid_plan_carries_every_field():
    parsed = parse(Kind.PLAN, doc("status: approved", "branch: isaac/feat/x",
                                  "spec: 2026-01-01-x-design.md", "pr: 12"))
    assert parsed.ok
    assert parsed.meta == DocMeta(Status.APPROVED, "isaac/feat/x", "2026-01-01-x-design.md", "12")
    assert parsed.meta.has_branch


@pytest.mark.parametrize("branch", ["not-created", "n/a"])
def test_sentinel_branches_are_valid_for_a_draft_and_have_no_branch(branch):
    parsed = parse(Kind.SPEC, doc("status: draft", f"branch: {branch}"))
    assert parsed.ok
    assert not parsed.meta.has_branch


def test_not_created_is_stale_once_work_has_started():
    for status in ("in-progress", "shipped"):
        parsed = parse(Kind.PLAN, doc(f"status: {status}", "branch: not-created", "pr: 3"))
        assert fields(parsed) == ["branch"]
    assert parse(Kind.PLAN, doc("status: in-progress", "branch: n/a")).ok


@pytest.mark.parametrize("text, expected", [
    ("# Title\n", ["frontmatter"]),
    ("---\nstatus: draft\nbranch: n/a\n# Title\n", ["frontmatter", "frontmatter"]),
    (doc("branch: n/a"), ["status"]),
    (doc("status: draft"), ["branch"]),
    (doc("status: done", "branch: n/a"), ["status"]),
    (doc("status: draft", "branch: two words"), ["branch"]),
    (doc("status: draft", "branch: n/a", "staus: x"), ["staus"]),
    (doc("status: draft", "status: approved", "branch: n/a"), ["status"]),
    (doc("status: shipped", "branch: x"), ["pr"]),
    (doc("status: draft", "branch: n/a", "pr: #12"), ["pr"]),
    (doc("status: draft", "branch: n/a", "spec: a/b.md"), ["spec"]),
])
def test_each_violation_is_named_by_its_field(text, expected):
    parsed = parse(Kind.PLAN, text)
    assert fields(parsed) == expected
    assert parsed.meta is None


def test_spec_key_is_for_plans_only():
    assert fields(parse(Kind.SPEC, doc("status: draft", "branch: n/a", "spec: x.md"))) == ["spec"]


def test_all_problems_are_reported_together():
    assert fields(parse(Kind.PLAN, doc("status: nope", "branch: two words"))) == ["status", "branch"]


def test_quoted_values_are_unquoted():
    assert parse(Kind.PLAN, doc('status: "draft"', "branch: 'n/a'")).ok


@pytest.mark.parametrize("path, expected", [
    (f"{WS}/plans/2026-01-01-x.md", Kind.PLAN),
    (f"{WS}/specs/2026-01-01-x-design.md", Kind.SPEC),
    (f"{WS}/plans/x.txt", None),
    (f"{WS}/plans/sub/x.md", None),
    (f"{WS}/plans-old/x.md", None),
    (f"{WS}/archive/x.md", None),
    (f"{WS}/plans/archive/2026-01-01-x.md", Kind.PLAN),
    (f"{WS}/specs/archive/2026-01-01-x-design.md", Kind.SPEC),
    (f"{WS}/plans/archive/deeper/x.md", None),
    (f"{WS}/plans/archives/x.md", None),
    (f"{WS}/specs/archive/x.txt", None),
    (f"{WS}-other/plans/x.md", None),
    ("/elsewhere/plans/x.md", None),
])
def test_kind_of_matches_whole_segments_under_the_workspace(path, expected):
    assert kind_of(path, WS) is expected


def test_the_workspace_directory_name_matches_resolve_workspace():
    script = (Path(__file__).resolve().parent.parent / "bin" / "resolve-workspace").read_text()
    assert f'WORKSPACE_DIRNAME="{WORKSPACE_DIRNAME}"' in script


def test_derive_reads_date_title_and_tasks_from_a_document():
    text = doc("status: draft", "branch: n/a") + "\n- [x] one\n- [ ] two\n  * [X] nested\n"
    got = derive("2026-12-07-thing.md", text)
    assert (got.date, got.title, got.tasks) == ("2026-12-07", "Title", Tasks(2, 3))


def test_derive_ignores_headings_and_tasks_inside_code_fences():
    text = "# Real\n\n```md\n# Example\n- [ ] not work\n```\n- [ ] work\n"
    got = derive("x.md", text)
    assert (got.title, got.tasks) == ("Real", Tasks(0, 1))


def test_derive_is_none_where_the_document_shows_nothing():
    got = derive("notes.md", "just prose\n#nospace\n")
    assert (got.date, got.title, got.tasks) == (None, None, Tasks(0, 0))
    assert derive("2026-13-xx.md", "").date is None


def test_derive_fences_match_character_and_length_and_links_are_not_tasks():
    text = "````md\n```\n# inner\n````\n# Real\n~~~\n- [ ] a\n```\n- [ ] b\n~~~\n- [x](http://x)\n- [x] done\n"
    got = derive("x.md", text)
    assert got.title == "Real"
    assert got.tasks == Tasks(1, 1)


def test_a_fence_line_with_trailing_text_does_not_close_the_fence():
    text = "```md\n``` not a close\n- [ ] still example\n```\n- [ ] work\n- [ ] more\n"
    assert derive("x.md", text).tasks == Tasks(0, 2)


def test_inline_code_on_a_backtick_line_does_not_open_a_fence():
    text = "```code``` is inline\n# Real\n- [ ] work\n"
    got = derive("x.md", text)
    assert (got.title, got.tasks) == ("Real", Tasks(0, 1))


@pytest.mark.parametrize("path, expected", [
    (f"{WS}/plans/x.md", False),
    (f"{WS}/plans/archive/x.md", True),
    (f"{WS}/specs/archive/x.md", True),
    (f"{WS}/archive/x.md", False),
    (f"{WS}/plans/archive/sub/x.md", False),
])
def test_is_archived_is_only_true_for_a_document_in_an_archive_directory(path, expected):
    assert is_archived(path, WS) is expected


def test_only_work_that_is_no_longer_live_may_be_archived():
    assert ARCHIVABLE == {Status.SHIPPED, Status.SUPERSEDED, Status.PARKED}
