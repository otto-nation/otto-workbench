"""Generate a new PR's title and body.

Resolves the repo template, gathers branch facts, and either fills from
overrides, the single commit, or an AI call on ``Phase.CREATE``. Marker
extraction is the only parse of the model answer — nothing outside
``<<<TITLE>>>`` / ``<<<DESCRIPTION>>>`` is kept. ``fallback_content``
builds the same fields from the branch with no AI call. A generated Test plan or
Testing section does not claim tests this process did not observe: those
bodies are rewritten to ``Not run this session.`` Operator ``--body`` is
left as passed in.
"""

# doc-group: publishing

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import agent.invoke
import core.pr_template
import git.client
from core.phases import Phase
from core.pr_template import PRTemplate
from pr.close_refs import append

# `git_remote` and `gitenv` are workbench-wide modules, not `ai/lib` ones, because
# the pre-push hooks and the surface gate resolve the same default branch. In a
# checkout that is one directory up; in the otto-ai-tools tarball, which
# flattens both into one `lib/`, it is one directory up from this file too —
# not beside it — and the path below does not exist.
_WORKBENCH_LIB = Path(__file__).resolve().parent.parent.parent.parent / "lib"
if _WORKBENCH_LIB.is_dir() and str(_WORKBENCH_LIB) not in sys.path:
    sys.path.insert(0, str(_WORKBENCH_LIB))
import git_remote  # noqa: E402
import gitenv  # noqa: E402

_ISSUE = re.compile(r"[A-Z]+-[0-9]+")

# Headings a generated body may fill with invented runs. Case-insensitive
# exact match: a "## Testing notes" line is not "## Testing".
_TEST_SECTION_HEADERS = ("## test plan", "## testing")
_TESTS_NOT_RUN = "Not run this session."


def _is_fence(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith("```") or stripped.startswith("~~~")


def _is_test_header(line: str) -> bool:
    return line.rstrip().lower() in _TEST_SECTION_HEADERS


def _is_section_break(line: str) -> bool:
    return line.startswith("# ") or line.startswith("## ")


def _skip_to_next_h2(lines: list[str], i: int) -> int:
    in_fence = False
    while i < len(lines):
        if _is_fence(lines[i]):
            in_fence = not in_fence
        elif not in_fence and _is_section_break(lines[i]):
            return i
        i += 1
    return i


def _rewrite_test_section(lines: list[str], i: int, out: list[str]) -> int:
    out.append(lines[i])
    i = _skip_to_next_h2(lines, i + 1)
    out.append("")
    out.append(_TESTS_NOT_RUN)
    if i < len(lines):
        out.append("")
    return i


class ContentError(Exception):
    """A user-facing ✗ message. The string is what the caller prints."""


class GenerationError(ContentError):
    """The AI call did not produce a title and body."""


_GENERATE_FAILED = "✗ Could not generate the PR title and description"


@dataclass(frozen=True)
class BranchFacts:
    """What git says about the commits ahead of ``origin/<base>``."""

    commits: str
    count: int
    files: str
    head_subject: str
    head_body: str


@dataclass(frozen=True)
class ContentRequest:
    """Inputs ``generate`` needs from the CLI, already normalised."""

    branch: str
    base: str
    issue: str
    title: str
    body: str
    closes: tuple[str, ...]


@dataclass(frozen=True)
class PRContent:
    """Title, body, and what ``close_refs.append`` did to the body."""

    title: str
    body: str
    linked: tuple[str, ...]
    already: tuple[str, ...]


def extract(text: str, name: str) -> str | None:
    """Content between ``<<<NAME>>>`` and ``<<<END_NAME>>>``, stripped.

    The markers may sit anywhere — on their own lines or inline in prose — and
    the end marker is the first one after the start. ``None`` if either marker
    is absent, no end follows the start, or the span is blank.
    """
    begin_marker = f"<<<{name}>>>"
    end_marker = f"<<<END_{name}>>>"
    begin = text.find(begin_marker)
    if begin == -1:
        return None
    end = text.find(end_marker, begin + len(begin_marker))
    if end == -1:
        return None
    return text[begin + len(begin_marker):end].strip() or None


def resolve_issue(branch: str, override: str) -> str:
    """``override`` if set, else the first ``[A-Z]+-[0-9]+`` in ``branch``."""
    if override:
        return override
    match = _ISSUE.search(branch)
    return match.group(0) if match else ""


def honest_test_plan(body: str) -> str:
    """Replace Test plan / Testing section bodies with ``Not run this session.``

    ``pr create`` does not run tests. A generated description must not claim
    integration tests or other suites this process did not observe. Operator
    ``--body`` / ``--body-file`` is not rewritten; that text was passed in.
    """
    lines = body.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    in_fence = False
    while i < n:
        if _is_fence(lines[i]):
            in_fence = not in_fence
            out.append(lines[i])
            i += 1
            continue
        if not in_fence and _is_test_header(lines[i]):
            i = _rewrite_test_section(lines, i, out)
            continue
        out.append(lines[i])
        i += 1
    result = "\n".join(out)
    if body.endswith("\n") and not result.endswith("\n"):
        result += "\n"
    return result


def missing_sections(template: PRTemplate, body: str) -> list[str]:
    """Required headers the body still owes. Empty when the repo ships no template.

    A header is present only when some line of the body is that heading
    (see ``core.pr_template.line_is_heading``). A mention in prose, or a
    nested heading such as ``### Follow-ups`` for ``## Follow-ups``, does
    not count.
    """
    if not template.found:
        return []
    lines = body.splitlines()
    return [
        header for header in template.required_headers
        if not any(core.pr_template.line_is_heading(line, header) for line in lines)
    ]


def template_refusal(template: PRTemplate, missing: list[str]) -> str:
    """The three-line bash refusal, as one string."""
    listed = "\n".join(f"  {header}" for header in missing)
    return (
        "✗ The PR body does not use this repo's template\n"
        f"→ Missing section(s) from {template.path}:\n"
        f"{listed}\n"
        "→ Use the template's own headers, or drop --body to have them filled"
    )


def branch_facts(wt: Path, base: str) -> BranchFacts:
    """Read the commits, files, and HEAD message. Git failure raises ContentError."""
    remote_base = f"{git_remote.GIT_REMOTE}/{base}"
    commits = _git(wt, "log", "--oneline", f"{remote_base}..HEAD")
    count_text = _git(wt, "rev-list", "--count", f"{remote_base}..HEAD")
    files = _git(wt, "diff", "--name-only", f"{remote_base}...HEAD")
    head_subject = _git(wt, "log", "-1", "--format=%s")
    head_body = _git(wt, "log", "-1", "--format=%b")
    try:
        count = int(count_text)
    except ValueError as exc:
        raise ContentError(
            f"✗ git rev-list --count {remote_base}..HEAD failed"
        ) from exc
    return BranchFacts(
        commits=commits,
        count=count,
        files=files,
        head_subject=head_subject,
        head_body=head_body,
    )


def generate(
    wt: Path, req: ContentRequest, *, repo: str, log: Callable[[str], None],
) -> PRContent:
    """Build the title and body, raising ContentError on every ✗."""
    template = _load_template(wt)

    if req.title and req.body:
        body = _checked_body(template, req.body)
        return _finish(req.title, body, req.closes)

    facts = branch_facts(wt, req.base)
    if facts.count == 0:
        raise ContentError(
            f"✗ No commits on {req.branch} ahead of "
            f"{git_remote.GIT_REMOTE}/{req.base} — nothing to open a PR for"
        )

    issue = resolve_issue(req.branch, req.issue)
    if issue:
        if req.issue:
            log(f"✓ Using issue: {issue}")
        else:
            log(f"✓ Found issue number: {issue}")

    if facts.count == 1:
        title, body = _single(
            wt, template, facts, repo, log, skip_ai=bool(req.body),
        )
    else:
        title, body = _multi(wt, req, template, facts, issue, repo)

    if req.title:
        title = req.title
    if req.body:
        body = _checked_body(template, req.body)
    return _finish(title, body, req.closes)


def fallback_content(wt: Path, req: ContentRequest) -> PRContent:
    """Title and body from the branch, with no AI call.

    Used after a successful push when ``generate`` raised GenerationError so
    the PR still opens.
    """
    template = _load_template(wt)
    facts = branch_facts(wt, req.base)
    title = req.title or facts.head_subject
    if req.body:
        body = _checked_body(template, req.body)
    else:
        body = _derived_body(template, facts)
    return _finish(title, body, req.closes)


def _derived_body(template: PRTemplate, facts: BranchFacts) -> str:
    files = "\n".join(f"- {name}" for name in facts.files.splitlines() if name)
    commits = "\n".join(f"- {line}" for line in facts.commits.splitlines() if line)
    extra_parts: list[str] = []
    if facts.count == 1 and facts.head_body:
        extra_parts.append(facts.head_body.rstrip())
    extra_parts.extend(part for part in (commits, files) if part)
    extra = "\n\n".join(extra_parts).strip()
    if template.found:
        prefix = template.text.rstrip()
        if prefix:
            return f"{prefix}\n\n{extra}\n" if extra else f"{prefix}\n"
        return f"{extra}\n" if extra else "\n"
    summary = "\n\n".join(p for p in (facts.head_body.rstrip() if facts.count == 1 and facts.head_body else "", commits) if p)
    return f"## Summary\n\n{summary}\n\n## Changes\n\n{files}\n\n## Testing\n"


def _git(wt: Path, *args: str) -> str:
    # ``GIT_DIR`` is read ahead of directory discovery, so under a hook that
    # exports it ``--show-toplevel`` would answer the cwd, not the repo root.
    result = git.client.run(*args, cwd=wt, env=gitenv.git_env_clear())
    if not result.ok:
        raise ContentError(f"✗ git {' '.join(args)} failed")
    return result.stdout.strip()


def _load_template(wt: Path) -> PRTemplate:
    try:
        root = Path(_git(wt, "rev-parse", "--show-toplevel"))
        return core.pr_template.load(root)
    except ContentError:
        raise ContentError("✗ Could not resolve this repo's PR template") from None
    except Exception as exc:
        raise ContentError("✗ Could not resolve this repo's PR template") from exc


def _checked_body(template: PRTemplate, body: str) -> str:
    missing = missing_sections(template, body)
    if missing:
        raise ContentError(template_refusal(template, missing))
    return body


def _finish(title: str, body: str, closes: tuple[str, ...]) -> PRContent:
    linked = append(body, closes)
    return PRContent(
        title=title, body=linked.body, linked=linked.linked, already=linked.already,
    )


def _usable_description(text: str) -> bool:
    return extract(text, "DESCRIPTION") is not None


def _usable_title_and_description(text: str) -> bool:
    return (
        extract(text, "TITLE") is not None
        and extract(text, "DESCRIPTION") is not None
    )


def _ask(
    wt: Path, prompt: str, usable: Callable[[str], bool], repo: str,
) -> str:
    result = agent.invoke.run_prompt(
        Phase.CREATE, prompt,
        cwd=wt, usable=usable, task="pr-create", repo=repo, pr=None,
    )
    if not result.ok:
        raise GenerationError(_GENERATE_FAILED)
    return result.text


def _single(
    wt: Path, template: PRTemplate, facts: BranchFacts, repo: str,
    log: Callable[[str], None], *, skip_ai: bool = False,
) -> tuple[str, str]:
    title = facts.head_subject
    if template.found:
        if skip_ai:
            # The caller supplied --body/--body-file, so whatever the AI
            # would fill the template with is about to be discarded anyway.
            log("→ Single commit — body supplied, skipping AI template fill")
            return title, ""
        log("→ Single commit — using commit message as title, AI filling template")
        prompt = (
            "Fill out this PR template based on the commit below.\n"
            f"{core.pr_template.DELETABLE_SECTION_RULE}\n"
            f"{core.pr_template.RISK_CLAIM_RULE}\n"
            "\n"
            "Template:\n"
            f"{template.text}\n"
            "\n"
            f"Commit subject: {facts.head_subject}\n"
            f"Commit body: {facts.head_body or '<none>'}\n"
            "\n"
            "Changed files:\n"
            f"{facts.files}\n"
            "\n"
            "Return the filled template between <<<DESCRIPTION>>> and "
            "<<<END_DESCRIPTION>>> on their own lines — no title, no commentary "
            "outside the markers."
        )
        text = _ask(wt, prompt, _usable_description, repo)
        body = extract(text, "DESCRIPTION")
        if body is None:
            raise GenerationError(_GENERATE_FAILED)
        return title, honest_test_plan(body)

    log("→ Single commit — skipping AI, using commit message directly")
    if facts.head_body:
        return title, facts.head_body
    bullets = "\n".join(f"- {name}" for name in facts.files.splitlines() if name)
    return title, (
        f"## Summary\n\n## Changes\n\n{bullets}\n\n"
        f"## Testing\n\n{_TESTS_NOT_RUN}"
    )


def _multi(
    wt: Path, req: ContentRequest, template: PRTemplate, facts: BranchFacts,
    issue: str, repo: str,
) -> tuple[str, str]:
    prompt = (
        "Write a pull request title and fill out this template based on the "
        "changes.\n"
        "\n"
        "The title follows conventional commits: type(scope): subject, at most "
        "72 characters, no trailing period.\n"
        f"{core.pr_template.DELETABLE_SECTION_RULE}\n"
        f"{core.pr_template.RISK_CLAIM_RULE}\n"
        "\n"
        "Template:\n"
        f"{template.text}\n"
        "\n"
        f"Branch: {req.branch}\n"
        f"Issue: {issue or 'None'}\n"
        f"Commits: {facts.count}\n"
        "\n"
        "Recent commits:\n"
        f"{facts.commits}\n"
        "\n"
        "Changed files:\n"
        f"{facts.files}\n"
        "\n"
        "Return exactly:\n"
        "<<<TITLE>>>\n"
        "<title>\n"
        "<<<END_TITLE>>>\n"
        "<<<DESCRIPTION>>>\n"
        "<filled template>\n"
        "<<<END_DESCRIPTION>>>"
    )
    text = _ask(wt, prompt, _usable_title_and_description, repo)
    title = extract(text, "TITLE")
    body = extract(text, "DESCRIPTION")
    if title is None or body is None:
        raise GenerationError(_GENERATE_FAILED)
    return title, honest_test_plan(body)
