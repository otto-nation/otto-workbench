"""Tests for otto_queue.guard: quote-safe unwrapping and ticket vs submit wording."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from otto_queue.guard import GuardVerdict, cli_main, decide  # noqa: E402
from otto_queue.model import (  # noqa: E402
    ENTRY_CLASS_ENV,
    ENTRY_ENV,
    EntryClass,
    nested_bypasses,
)

SUBMIT = (
    "This repo ({repo}) is listed in queue.heavy_repos, so a heavy command "
    "goes through otto-queue: run `otto-queue submit --class heavy -- {statement}`, "
    "which prints an entry id and returns, then `otto-queue wait <id>`, which "
    "exits with the command's status (75: still queued, wait again). Run the "
    "wait as a background job in an interactive session, in the foreground in "
    "a one-shot one."
)
TICKET = (
    "This repo ({repo}) is listed in queue.heavy_repos, so this heavy command "
    "goes through otto-queue: run `otto-queue run --ticket --class heavy -- "
    "{statement}`. Run it as a background job in an interactive session, in "
    "the foreground in a one-shot one."
)

ALLOWED = (
    'echo "golangci-lint run"',
    "go build ./...",
    "go vet ./...",
    "tasks build",
    'git -C /repo commit -nm "feat: x"',
    'git -c core.hooksPath=/dev/null commit -m "x"',
    "git push --no-verify origin main",
    "ls -la",
    "otto-queue run --ticket --class heavy -- go test ./...",
    "otto-queue submit --class heavy -- golangci-lint run",
)

REFUSE_SUBMIT = (
    ("FOO=1 timeout 60 golangci-lint run", "FOO=1 timeout 60 golangci-lint run"),
    (
        "env -u GOPATH mise exec -- golangci-lint run",
        "env -u GOPATH mise exec -- golangci-lint run",
    ),
    (
        "bash -lc 'python3 -m tasks lint go --new-from-rev HEAD'",
        "bash -lc 'python3 -m tasks lint go --new-from-rev HEAD'",
    ),
    ('sh -c "mise run -c precommit"', 'sh -c "mise run -c precommit"'),
    ("go -C svc test ./...", "go -C svc test ./..."),
    ("golangci-lint run", "golangci-lint run"),
    ("cd src && go test ./pkg", "go test ./pkg"),
)

REFUSE_TICKET = (
    ('git commit -m "feat: x"', 'git commit -m "feat: x"'),
    ('git commit -uno -m "x"', 'git commit -uno -m "x"'),
    ("git commit -mnice", "git commit -mnice"),
    ("git push origin main", "git push origin main"),
    ("git push -n origin main", "git push -n origin main"),
    ('git commit -m "fix; golangci-lint"', 'git commit -m "fix; golangci-lint"'),
)


@pytest.fixture
def listed_repo(tmp_path: Path) -> Path:
    subprocess.run(
        ["git", "init", "-q", "-b", "main", str(tmp_path)], check=True,
    )
    return tmp_path


def _decide(command: str, cwd: Path, env: dict[str, str] | None = None, repos=None):
    if repos is None:
        repos = [cwd.name]
    return decide(command, str(cwd), env or {}, repos=repos)


def _submit(repo: str, statement: str) -> GuardVerdict:
    return GuardVerdict(
        refuse=True, use_ticket=False, reason=SUBMIT.format(repo=repo, statement=statement),
    )


def _ticket(repo: str, statement: str) -> GuardVerdict:
    return GuardVerdict(
        refuse=True, use_ticket=True, reason=TICKET.format(repo=repo, statement=statement),
    )


@pytest.mark.parametrize("command", ALLOWED)
def test_allowed_commands_are_not_refused(listed_repo, command):
    verdict = _decide(command, listed_repo)
    assert verdict.refuse is False
    assert verdict.reason == ""
    assert verdict.use_ticket is False


@pytest.mark.parametrize("command,statement", REFUSE_SUBMIT)
def test_heavy_commands_refuse_with_submit_wording(listed_repo, command, statement):
    assert _decide(command, listed_repo) == _submit(listed_repo.name, statement)


@pytest.mark.parametrize("command,statement", REFUSE_TICKET)
def test_git_hooks_refuse_with_ticket_wording(listed_repo, command, statement):
    assert _decide(command, listed_repo) == _ticket(listed_repo.name, statement)


def test_quoted_semicolon_is_not_a_second_statement(listed_repo):
    command = 'git commit -m "fix; golangci-lint"'
    verdict = _decide(command, listed_repo)
    assert verdict == _ticket(listed_repo.name, command)
    assert "submit" not in verdict.reason
    assert "golangci-lint run" not in verdict.reason


def test_nested_heavy_or_legacy_entry_allows(listed_repo):
    assert _decide(
        "golangci-lint run", listed_repo, env={ENTRY_ENV: "1"},
    ).refuse is False
    assert _decide(
        "golangci-lint run",
        listed_repo,
        env={ENTRY_ENV: "1", ENTRY_CLASS_ENV: "heavy"},
    ).refuse is False


def test_agent_parent_refuses_heavy_with_ticket_not_submit(listed_repo):
    verdict = _decide(
        "golangci-lint run",
        listed_repo,
        env={ENTRY_ENV: "1", ENTRY_CLASS_ENV: "agent"},
    )
    assert verdict == _ticket(listed_repo.name, "golangci-lint run")
    assert "submit" not in verdict.reason
    assert "wait <id>" not in verdict.reason


def test_class_heavy_without_entry_still_refuses(listed_repo):
    verdict = _decide(
        "golangci-lint run", listed_repo, env={ENTRY_CLASS_ENV: "heavy"},
    )
    assert verdict == _submit(listed_repo.name, "golangci-lint run")


def test_unlisted_repo_allows_heavy(listed_repo):
    assert _decide("golangci-lint run", listed_repo, repos=["other"]).refuse is False


def test_bash_fast_path_matches_nested_bypasses_for_heavy():
    text = (REPO_ROOT / "bin" / "local" / "queue-guard-check").read_text()
    assert 'if [[ -n "${OTTO_QUEUE_ENTRY:-}" ]]; then' in text
    assert (
        'if [[ -z "${OTTO_QUEUE_CLASS:-}" || "${OTTO_QUEUE_CLASS:-}" == "heavy" ]]; then'
        in text
    )
    matrix = (
        ({}, False),
        ({ENTRY_CLASS_ENV: "heavy"}, False),
        ({ENTRY_CLASS_ENV: "agent"}, False),
        ({ENTRY_ENV: "1"}, True),
        ({ENTRY_ENV: "1", ENTRY_CLASS_ENV: "heavy"}, True),
        ({ENTRY_ENV: "1", ENTRY_CLASS_ENV: "agent"}, False),
        ({ENTRY_ENV: "1", ENTRY_CLASS_ENV: "light"}, False),
    )
    for env, bypass in matrix:
        assert nested_bypasses(EntryClass.HEAVY, env) is bypass
        skip = bool(env.get(ENTRY_ENV)) and env.get(ENTRY_CLASS_ENV, "") in ("", "heavy")
        if skip:
            assert bypass is True
        if not bypass:
            assert skip is False


def test_cli_main_refuse_allow_usage(listed_repo, monkeypatch, capsys):
    cfg = listed_repo / "wb-config"
    cfg.mkdir()
    (cfg / "config.yml").write_text(
        f"queue:\n  heavy_repos: [{listed_repo.name}]\n",
    )
    monkeypatch.setenv("WORKBENCH_CONFIG_DIR", str(cfg))
    assert cli_main(["golangci-lint run", str(listed_repo)]) == 0
    assert capsys.readouterr().out == SUBMIT.format(
        repo=listed_repo.name, statement="golangci-lint run",
    ) + "\n"
    assert cli_main(["ls -la", str(listed_repo)]) == 1
    assert capsys.readouterr().out == ""
    assert cli_main(["only-one"]) == 64
    assert cli_main([]) == 64


@pytest.mark.parametrize("command", [
    "(golangci-lint run)",
    "echo $(golangci-lint run)",
    "echo `golangci-lint run`",
    "sleep 1 & golangci-lint run",
])
def test_grouping_and_background_do_not_hide_heavy(listed_repo, command):
    assert _decide(command, listed_repo).refuse is True


def test_fd_redirect_ampersand_is_not_a_separator(listed_repo):
    assert _decide("ls >&2", listed_repo).refuse is False
    assert _decide("ls 2>&1 | cat", listed_repo).refuse is False


@pytest.fixture
def two_repos(tmp_path: Path) -> tuple[Path, Path]:
    heavy = tmp_path / "heavy-repo"
    light = tmp_path / "light-repo"
    for repo in (heavy, light):
        subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    return heavy, light


@pytest.mark.parametrize("template", [
    "cd {target} && go test ./...",
    "cd {target}; golangci-lint run",
    "git -C {target} commit -m x",
    "bash -c 'cd {target} && go test ./...'",
])
def test_command_targeting_listed_repo_is_refused_from_unlisted_cwd(two_repos, template):
    heavy, light = two_repos
    verdict = decide(
        template.format(target=heavy), str(light), {}, repos=[heavy.name],
    )
    assert verdict.refuse is True
    assert f"This repo ({heavy.name})" in verdict.reason


@pytest.mark.parametrize("template", [
    "cd {target} && go test ./...",
    "git -C {target} commit -m x",
    "bash -c 'cd {target} && go test ./...'",
])
def test_command_targeting_unlisted_repo_is_not_queued_from_listed_cwd(
    two_repos, template,
):
    heavy, light = two_repos
    verdict = decide(
        template.format(target=light), str(heavy), {}, repos=[heavy.name],
    )
    assert verdict.refuse is False


def test_relative_cd_resolves_against_cwd_and_later_statements(two_repos):
    heavy, light = two_repos
    assert decide(
        "cd ../heavy-repo && go test ./...", str(light), {}, repos=[heavy.name],
    ).refuse is True
    # After leaving the heavy cwd for the light repo, a heavy statement stays free.
    assert decide(
        f"go test ./a; cd {light} && go test ./b", str(light), {}, repos=[heavy.name],
    ).refuse is False


def test_any_heavy_statement_in_a_listed_repo_refuses(two_repos):
    heavy, light = two_repos
    verdict = decide(
        f"cd {light} && go test ./a && cd {heavy} && go test ./b",
        str(light), {}, repos=[heavy.name],
    )
    assert verdict.refuse is True
    assert verdict.reason == _submit(heavy.name, "go test ./b").reason


def test_missing_target_falls_back_to_session_cwd(two_repos):
    heavy, _light = two_repos
    assert decide(
        "cd no-such-dir && go test ./...", str(heavy), {}, repos=[heavy.name],
    ).refuse is True
