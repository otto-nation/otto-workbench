"""Pin one-answer policies to the commands the tools actually print."""

from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr_update  # noqa: E402
import pr.create  # noqa: E402
from core.exit_codes import ExitCode  # noqa: E402

GIT_OPS = REPO_ROOT / "ai" / "guidelines" / "rules" / "git-operations.md"
GIT_WORKFLOW = REPO_ROOT / "ai" / "skills" / "git-workflow" / "SKILL.md"
SUBAGENTS = REPO_ROOT / "ai" / "skills" / "subagents" / "SKILL.md"
SELF_REVIEW = REPO_ROOT / "ai" / "skills" / "self-review" / "SKILL.md"
UPDATE_BRANCH_SKILL = REPO_ROOT / "ai" / "skills" / "update-branch" / "SKILL.md"
AI_AUTOMATION = REPO_ROOT / "docs" / "ai-automation.src.md"

_BARE_REBASE = "pr rebase --branch <branch>"


def _skip_review_form() -> str:
    src = inspect.getsource(pr.create._self_review_gate)
    match = re.search(r'pr create --draft --skip-review "[^"]+"', src)
    assert match, src
    return match.group(0)


def _section(text: str, heading: str) -> str:
    match = re.search(rf"(?m)^## {re.escape(heading)}\s*$", text)
    assert match, heading
    start = match.end()
    nxt = re.search(r"(?m)^## ", text[start:])
    return text[start:start + nxt.start()] if nxt else text[start:]


def _exit1_push_only_finish() -> str:
    lines = cli.pr_update.CONTRACT.next_steps(
        int(ExitCode.FAILURE), branch="<branch>",
    )
    found = [line for line in lines if "pr update --push-only" in line]
    assert found, lines
    match = re.search(r"pr update --push-only", found[0])
    assert match, found[0]
    return match.group(0)


def test_unpushed_update_finish_is_push_only_from_the_contract():
    finish = _exit1_push_only_finish()
    assert finish == "pr update --push-only"
    pushing = _section(GIT_OPS.read_text(), "Pushing")
    skill = UPDATE_BRANCH_SKILL.read_text()
    docs = AI_AUTOMATION.read_text()
    for prose in (pushing, skill, docs):
        assert "pr update --push-only" in prose
        assert "pr rebase --push-only" not in prose
        assert _BARE_REBASE not in prose


def test_a_rebase_request_is_pr_update():
    rebase = _section(GIT_WORKFLOW.read_text(), "Rebase, Cherry-Pick, Merge Conflicts")
    assert "is `pr update --fix --strategy rebase`" in rebase

    flags = [
        flag
        for action in cli.pr_update.build_parser()._actions
        for flag in action.option_strings
    ]
    assert "--squash" not in flags

    implementation = _section(SUBAGENTS.read_text(), "Implementation")
    assert "pr update --fix --strategy rebase --repo-dir" in implementation
    assert "git rebase" in implementation


GENERAL = REPO_ROOT / "ai" / "guidelines" / "rules" / "general.md"


@pytest.mark.parametrize("path", [GIT_WORKFLOW, SELF_REVIEW, GENERAL])
def test_skip_review_form_matches_the_create_gate(path: Path):
    form = _skip_review_form()
    assert form in path.read_text(), path


# Prohibitions with no hook behind them stay in an always-loaded rule; the
# skill holds the procedure, not the only copy of the ban.
_ALWAYS_ON = [
    (GIT_OPS, "use only Bash, never the Edit tool"),
    (GIT_OPS, "whole-file `git checkout --ours`/`--theirs`"),
    (GIT_OPS, "only through `pr comments`, never a bulk-reply tool"),
    (GIT_OPS, "marked ready for review without a comment first"),
    (GIT_OPS, "three-dot `git diff`, never two-dot"),
    (GIT_OPS, "never bypass `wt switch` hooks with `--no-hooks`"),
    (GENERAL, "quotes the user's own words, never your judgement"),
    (GENERAL, "bare `timeout <seconds>` wrapper around a long `pr review --self --fix`"),
    (GENERAL, "check `~/.local/state/workbench/reviews/`"),
]


@pytest.mark.parametrize(("path", "phrase"), _ALWAYS_ON)
def test_unenforced_prohibitions_stay_in_always_on_rules(path: Path, phrase: str):
    assert phrase.lower() in path.read_text().lower(), (path, phrase)
