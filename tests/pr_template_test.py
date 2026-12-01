"""Tests for the one resolver of a repo's PR template.

Callers used to answer this question separately — the retired Taskfile
updater in bash, `pr create` and `pr describe` in Python, and now the
SessionStart line. What each of them does with the answer is tested with
that caller; what the answer *is* is tested here.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
sys.path.insert(0, str(LIB_DIR))

import core.pr_template  # noqa: E402

CLI = LIB_DIR / "core" / "pr_template.py"


def _write(root: Path, rel: str, text: str) -> None:
    """Create a template at *rel*, making its directory."""
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


# ── where a template may live ───────────────────────────────────────────────


@pytest.mark.parametrize("rel", core.pr_template.TEMPLATE_PATHS)
def test_every_documented_location_is_found(tmp_path, rel):
    """Each location GitHub honours, resolved on its own.

    Parametrized over the constant rather than over a list written here: a
    location added to the tuple without being resolvable fails this, and a
    hand-written list would just be the same drift one directory over.

    The path is compared case-insensitively because the filesystem decides how
    many files these six names are. macOS is case-insensitive, so writing the
    uppercase spelling creates the file the lowercase candidate finds first and
    the resolved path is the other spelling of the one written; Linux, where CI
    runs, has two distinct files and returns exactly what was written. Asserting
    equality would pass on one platform and fail on the other for a resolution
    that is correct on both — and the case of the name is not what any caller
    reads. GitHub's filenames are case-insensitive too, so agreeing with the
    filesystem here is agreeing with GitHub.
    """
    _write(tmp_path, rel, "## Why\n")
    template = core.pr_template.load(tmp_path)
    assert template.found
    assert template.text == "## Why\n"
    assert template.path.casefold() == rel.casefold()


def test_the_docs_directory_is_a_location(tmp_path):
    """The gap that motivated one owner, pinned on its own.

    Both lists this module replaced stopped at the repo root and `.github/`, so
    a repo keeping its template in `docs/` — which GitHub has always honoured —
    was told it shipped none and had the fallback's headers pushed at it. A
    parametrized case above covers this too; it is named here so the regression
    is legible as itself rather than as one row of six.
    """
    _write(tmp_path, "docs/pull_request_template.md", "## Why\n")
    template = core.pr_template.load(tmp_path)
    assert template.found
    assert template.path == "docs/pull_request_template.md"


def test_earlier_locations_win(tmp_path):
    _write(tmp_path, ".github/pull_request_template.md", "first")
    _write(tmp_path, "PULL_REQUEST_TEMPLATE.md", "middle")
    _write(tmp_path, "docs/pull_request_template.md", "last")
    assert core.pr_template.load(tmp_path).text == "first"


def test_a_template_in_a_subdirectory_is_not_found(tmp_path):
    """Only repo-root-relative locations count, which is GitHub's own rule.

    A `packages/api/.github/` template is not the repo's template, and treating
    it as one would have `pr create` enforce sections GitHub never shows.
    """
    _write(tmp_path, "packages/api/.github/pull_request_template.md", "## Why\n")
    assert not core.pr_template.load(tmp_path).found


# ── a repo with no template ─────────────────────────────────────────────────


def test_a_repo_without_one_gets_the_fallback(tmp_path):
    template = core.pr_template.load(tmp_path)
    assert not template.found
    assert template.path == ""
    assert template.text == core.pr_template.FALLBACK_TEMPLATE


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root reads a 0o000 file, so the mode proves nothing",
)
def test_an_unreadable_template_reads_as_absent(tmp_path):
    """A permissions problem degrades like a missing file rather than raising.

    Both callers are better off with the fallback than with a traceback: one is
    generating a PR body and the other is a context line.
    """
    path = tmp_path / ".github" / "pull_request_template.md"
    path.parent.mkdir()
    path.write_text("## Why\n")
    path.chmod(0o000)
    try:
        assert not core.pr_template.load(tmp_path).found
    finally:
        # Restored so tmp_path's cleanup can remove it.
        path.chmod(0o644)


# ── the headers a body owes ─────────────────────────────────────────────────


def test_a_non_utf8_template_reads_as_absent(tmp_path):
    """A binary file mistakenly named like a template degrades like a missing one.

    ``read_text`` raises ``UnicodeDecodeError``, not ``OSError``, for a file
    that exists and is readable but is not valid UTF-8 — the same degrade the
    permissions case above gets, on a different exception type.
    """
    path = tmp_path / ".github" / "pull_request_template.md"
    path.parent.mkdir()
    path.write_bytes(b"\xff\xfe\x00\x01")
    assert not core.pr_template.load(tmp_path).found


def test_headers_are_the_sections_a_body_must_carry(tmp_path):
    _write(tmp_path, ".github/pull_request_template.md",
           "## What\n\nsome prose\n\n## Why\n")
    assert core.pr_template.load(tmp_path).headers == ["## What", "## Why"]


def test_nested_headers_are_not_sections(tmp_path):
    """`###` is structure inside a section, and a body is never asked for one."""
    _write(tmp_path, ".github/pull_request_template.md",
           "## What\n\n### Details\n\n## Why\n")
    assert core.pr_template.load(tmp_path).headers == ["## What", "## Why"]


def test_line_is_heading_matches_the_line_not_a_substring():
    is_heading = core.pr_template.line_is_heading
    assert is_heading("## Follow-ups", "## Follow-ups")
    assert is_heading("## Follow-ups   ", "## Follow-ups")
    assert is_heading("## Link ENG-123", "## Link")
    assert not is_heading("### Follow-ups", "## Follow-ups")
    assert not is_heading("talked about ## Why without having one", "## Why")
    assert is_heading("## Why", "## Why")
    assert not is_heading("## Linkage", "## Link")
    assert is_heading("## Why not", "## Why")  # documented tradeoff
    assert not is_heading(" ## Why", "## Why")  # indentation intentionally rejected


def test_a_template_with_no_headers_requires_no_sections(tmp_path):
    _write(tmp_path, ".github/pull_request_template.md", "just prose\n")
    template = core.pr_template.load(tmp_path)
    assert template.found
    assert template.headers == []
    assert template.required_headers == []


def _from_text(text: str) -> core.pr_template.PRTemplate:
    return core.pr_template.PRTemplate(text=text, path="t.md")


def test_required_headers_excludes_a_delete_section_comment():
    template = _from_text(
        "## What\n\nprose\n\n## Link\n\n<!-- ENG-XXX or delete section if no issue -->\n"
    )
    assert template.headers == ["## What", "## Link"]
    assert template.required_headers == ["## What"]


def test_a_remove_this_section_comment_makes_the_section_optional():
    template = _from_text(
        "## What\n\n## Follow-ups\n\n<!-- Known gaps. Remove this section if none. -->\n"
    )
    assert template.required_headers == ["## What"]


def test_a_preamble_comment_does_not_make_the_first_section_optional():
    template = _from_text(
        "<!-- delete section if unused -->\n\n## What\n\nprose\n\n## Why\n"
    )
    assert template.required_headers == ["## What", "## Why"]


def test_a_commented_out_section_with_a_delete_phrase_does_not_make_the_previous_required():
    """A hidden section's deletability marker must not leak into the live one."""
    template = _from_text(
        "## Summary\n\n"
        "<!--\n## Follow-ups\n\nRemove this section if none.\n-->\n"
    )
    assert template.headers == ["## Summary"]
    assert template.required_headers == ["## Summary"]


def test_a_heading_inside_an_html_comment_is_not_a_section():
    """GitHub does not render commented-out headings; the body gate must not either.

    Maximum's template wraps ``## Design`` in an HTML comment that says to leave
    the comments as they are — not "delete this section". Parsing every ``## ``
    line as a heading made Design required and refused a body that followed the
    template.
    """
    template = _from_text(
        "## TL;DR\n\n"
        "## Link\n\n<!-- ENG-XXX or delete section if no issue -->\n\n"
        "<!--\n## Design\n\nThis is **PR 1 of 3**.\n-->\n\n"
        "## Summary\n"
    )
    assert template.headers == ["## TL;DR", "## Link", "## Summary"]
    assert template.required_headers == ["## TL;DR", "## Summary"]


def test_optional_in_prose_or_a_comment_without_delete_section_stays_required():
    """Bare 'optional' / 'if none' are not markers — they fire on real templates.

    A required Risk section that says 'If low risk' and a Notes section that
    says 'Optionally add …' must stay required.
    """
    template = _from_text(
        "## Risk\n\n<!-- If low risk, say so. -->\n\n"
        "## Notes\n\nOptionally add extra context.\n\n"
        "## Extra\n\n<!-- optional: fill in if none of the above apply -->\n"
    )
    assert template.required_headers == ["## Risk", "## Notes", "## Extra"]


# ── the record bash reads ───────────────────────────────────────────────────


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True, text=True, timeout=10,
    )


def test_the_record_is_the_path_then_the_template(tmp_path):
    _write(tmp_path, ".github/pull_request_template.md", "## What\n\n## Why\n")
    result = _cli("--root", str(tmp_path))
    assert result.returncode == 0
    path, _, text = result.stdout.partition("\n")
    assert path == ".github/pull_request_template.md"
    assert text == "## What\n\n## Why\n"


def test_a_repo_with_no_template_records_an_empty_path(tmp_path):
    result = _cli("--root", str(tmp_path))
    assert result.returncode == 0
    path, _, text = result.stdout.partition("\n")
    assert path == ""
    assert text == core.pr_template.FALLBACK_TEMPLATE


def test_an_empty_template_yields_a_record_with_no_body(tmp_path):
    """The case a naive split reads as the path being the template.

    `${record#*$'\\n'}` returns the whole record when there is no newline, so
    bash would take the path line as the body. The shell caller tests its own
    handling; this pins the record shape it is handling.
    """
    _write(tmp_path, ".github/pull_request_template.md", "")
    result = _cli("--root", str(tmp_path))
    assert result.stdout == ".github/pull_request_template.md\n"


def test_the_fallback_can_be_asked_for_alone(tmp_path):
    """What `generate-git-rules` renders into the rules.

    Asked for outright rather than resolved against an empty directory: that
    spelling needs a temp directory and a second stage to strip the path line,
    and a shell pipeline's exit status would be the stripper's.
    """
    result = _cli("--fallback")
    assert result.returncode == 0
    assert result.stdout == core.pr_template.FALLBACK_TEMPLATE + "\n"


def test_a_root_that_does_not_exist_is_an_error(tmp_path):
    """A caller bug, distinguished from a repo that ships no template.

    Both would otherwise print an empty path and exit 0, so a mistyped root
    would read as the fallback and the PR body would be built against it.
    """
    result = _cli("--root", str(tmp_path / "nope"))
    assert result.returncode == 1
    assert "no such directory" in result.stderr


def test_a_root_that_is_a_file_is_a_different_error(tmp_path):
    """Distinguished from a missing root so the message names the actual mistake."""
    path = tmp_path / "not-a-dir"
    path.write_text("")
    result = _cli("--root", str(path))
    assert result.returncode == 1
    assert "not a directory" in result.stderr
