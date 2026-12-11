import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import pytest  # noqa: E402

from core.workspace_docs import (  # noqa: E402
    ARCHIVABLE, WORKSPACE_DIRNAME, DocMeta, Kind, Status, Tasks, check_name, derive, in_workspace,
    is_archived, kind_of, normalize_name, parse,
)

WS = "/repo/workspace"


def doc(*lines: str) -> str:
    has_created = any(line.lstrip().startswith("created:") for line in lines)
    extra = () if has_created else ("created: 2026-01-01",)
    return "\n".join(["---", *lines, *extra, "---", "", "# Title", ""])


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
                                  "created: 2026-01-01", "spec: x.md", "pr: 12"),
                   name="x.md")
    assert parsed.ok
    assert parsed.meta == DocMeta(Status.APPROVED, "isaac/feat/x", "2026-01-01", "x.md", "12")
    assert parsed.meta.has_branch
    assert parsed.meta.branches == ("isaac/feat/x",)
    assert parsed.meta.prs == ("12",)


def test_multiple_branches_and_prs_are_parsed_and_normalized():
    parsed = parse(Kind.PLAN, doc("status: in-progress", "branch: isaac/a , isaac/b",
                                  "created: 2026-01-01", "pr: 12 , 34"),
                   name="multi-pr.md")
    assert parsed.ok
    assert parsed.meta.branch == "isaac/a, isaac/b"
    assert parsed.meta.branches == ("isaac/a", "isaac/b")
    assert parsed.meta.pr == "12, 34"
    assert parsed.meta.prs == ("12", "34")


def test_duplicate_or_sentinel_mixed_branches_and_prs_are_refused():
    assert fields(parse(Kind.PLAN, doc("status: draft", "branch: a, a"))) == ["branch"]
    assert fields(parse(Kind.PLAN, doc("status: draft", "branch: a, not-created"))) == ["branch"]
    assert fields(parse(Kind.PLAN, doc("status: draft", "branch: a, n/a"))) == ["branch"]
    assert fields(parse(Kind.PLAN, doc("status: draft", "branch: a", "pr: 7, 7"))) == ["pr"]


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
    ("---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-01\n# Title\n", ["frontmatter", "frontmatter"]),
    (doc("branch: n/a"), ["status"]),
    (doc("status: draft"), ["branch"]),
    ("---\nstatus: draft\nbranch: n/a\n---\n", ["created"]),
    (doc("status: draft", "branch: n/a", "created: not-a-date"), ["created"]),
    (doc("status: draft", "branch: n/a", "created: 2026-02-30"), ["created"]),
    (doc("status: done", "branch: n/a"), ["status"]),
    (doc("status: draft", "branch: two words"), ["branch"]),
    (doc("status: draft", "branch: n/a", "staus: x"), ["staus"]),
    (doc("status: draft", "status: approved", "branch: n/a"), ["status"]),
    (doc("status: shipped", "branch: x"), ["pr"]),
    (doc("status: draft", "branch: n/a", "pr: #12"), ["pr"]),
    (doc("status: draft", "branch: n/a", "spec: a/b.md"), ["spec"]),
    (doc("status: draft", "branch: n/a", "spec: 2026-01-01-x.md"), ["spec"]),
    (doc("status: draft", "branch: n/a", "spec: x-design.md"), ["spec"]),
    (doc("status: draft", "branch: n/a", "spec: ENG-123.md"), ["spec"]),
])
def test_each_violation_is_named_by_its_field(text, expected):
    parsed = parse(Kind.PLAN, text)
    assert fields(parsed) == expected
    assert parsed.meta is None


@pytest.mark.parametrize("bad_name", [
    "2026-01-01-x.md",
    "2026-10-note.md",
    "x-design.md",
    "x-plan.md",
    "x-spec.md",
    "ENG-123-issue.md",
    "foo_bar.md",
    "x.v1.md",
    "notes.txt",
])
def test_filename_violations_are_reported_under_filename(bad_name):
    parsed = parse(Kind.PLAN, doc("status: draft", "branch: n/a"), name=bad_name)
    assert fields(parsed) == ["filename"]
    assert check_name(bad_name) is not None


@pytest.mark.parametrize("raw, canon, extracted", [
    ("2026-12-10-subagent-latest-model-design.md", "subagent-latest-model.md", "2026-12-10"),
    ("2026-12-07-harness-neutral-agent-config-plan.md", "harness-neutral-agent-config.md", "2026-12-07"),
    ("2026-10-agent-docker-and-memory-note.md", "agent-docker-and-memory-note.md", None),
    ("ENG-6370-per-app-session-proxies.md", "eng-6370-per-app-session-proxies.md", None),
    ("2026-10-07-pi-extensions-monorepo-migration.v1-full.md", "pi-extensions-monorepo-migration-v1-full.md", "2026-10-07"),
    ("ui-admin-lists.md", "ui-admin-lists.md", None),
])
def test_normalize_name_produces_a_valid_slug_and_extracts_date(raw, canon, extracted):
    assert normalize_name(raw) == (canon, extracted)
    assert check_name(canon) is None


def test_in_workspace_identifies_paths_under_workspace():
    assert in_workspace(f"{WS}/plans/x.md", WS)
    assert in_workspace(f"{WS}/notes.txt", WS)
    assert not in_workspace(WS, WS)
    assert not in_workspace(f"{WS}-other/x.md", WS)
    assert not in_workspace("/elsewhere/x.md", WS)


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


@pytest.mark.parametrize("kind", [Kind.PLAN, Kind.SPEC])
def test_prototypes_names_one_or_more_topics_on_either_kind(kind):
    parsed = parse(kind, doc("status: draft", "branch: n/a", "prototypes: loan-screen,  card-flow"))
    assert parsed.ok
    assert parsed.meta.prototypes == "loan-screen, card-flow"
    assert parsed.meta.prototype_topics == ("loan-screen", "card-flow")


def test_a_document_with_no_prototypes_has_no_topics():
    parsed = parse(Kind.PLAN, doc("status: draft", "branch: n/a"))
    assert (parsed.meta.prototypes, parsed.meta.prototype_topics) == (None, ())


@pytest.mark.parametrize("value", ["Loan_Screen", "loan screen", "loan-screen,", "a, a", "prototypes/loan-screen", ""])
def test_a_malformed_prototypes_value_is_refused(value):
    parsed = parse(Kind.PLAN, doc("status: draft", "branch: n/a", f"prototypes: {value}"))
    assert fields(parsed) == ["prototypes"]
