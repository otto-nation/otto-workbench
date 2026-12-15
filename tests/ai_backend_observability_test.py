"""Tests for machine-readable output from the prompt and fix entry points.

Only invoke_agent asked for --output-format, so prompt() and invoke_fix() produced
nothing parseable and every pr-rebase and review-threads call went unmeasured.

The AST guards in the second half share that subject from the other side: what a
call site has to supply for the record to be worth anything, and — since one
owner is cheaper to police than thirty — which module is allowed to make the
call at all.
"""

import ast
import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

AI_DIR = Path(__file__).resolve().parent.parent / "ai"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend
import agent.backend_claude
import agent.backend_pi
import agent.usage
import core.trail
from conftest import FIXTURES_DIR

RESULT_ENVELOPE = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "result": "the answer",
    "total_cost_usd": 0.42,
    "duration_ms": 1800,
    "modelUsage": {
        "claude-sonnet-4-6": {
            "inputTokens": 12, "outputTokens": 340,
            "cacheReadInputTokens": 9000, "cacheCreationInputTokens": 100,
            "costUSD": 0.42,
        },
    },
}


class TestBuildPromptCmd:
    def test_requests_json_output(self):
        cmd = agent.backend_claude._build_prompt_cmd()
        assert "--output-format" in cmd
        assert cmd[cmd.index("--output-format") + 1] == "json"

    def test_output_format_requires_print_flag(self):
        """--output-format only works with --print; -p must already be present."""
        cmd = agent.backend_claude._build_prompt_cmd()
        assert "-p" in cmd

    def test_model_still_passed(self):
        cmd = agent.backend_claude._build_prompt_cmd(model="claude-opus-4-6")
        assert cmd[cmd.index("--model") + 1] == "claude-opus-4-6"

    def test_a_thinking_level_is_accepted_and_dropped(self, monkeypatch, tmp_path):
        """The CLI has no flag for it, and dispatch passes one to both backends.

        Raising here instead would make the prompt shape unrunnable on Claude
        the moment an operator set a thinking level for one of its phases.
        """
        seen = []
        monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: seen.append(cmd) or
                            subprocess.CompletedProcess(cmd, 0, "answer", ""))
        _prompted = agent.backend_claude.prompt(
            "ask", cwd=str(tmp_path), thinking="high", provider="bedrock",
        )
        text, code, _ = _prompted.text, _prompted.exit_code, _prompted.usage
        assert (text, code) == ("answer", 0)
        assert "--thinking" not in seen[0]
        assert "--provider" not in seen[0]


class TestBuildFixCmd:
    def test_requests_stream_json_output(self):
        cmd = agent.backend_claude._build_fix_cmd(agent.backend.AgentInvocation(prompt="p"))
        assert "--output-format" in cmd
        assert cmd[cmd.index("--output-format") + 1] == "stream-json"

    def test_denies_gh_so_the_agent_cannot_write_to_github(self):
        """Every outward write waits for --post; `gh` would route around it."""
        cmd = agent.backend_claude._build_fix_cmd(agent.backend.AgentInvocation(prompt="p"))
        assert "--disallowedTools" in cmd
        denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
        assert "Bash(gh:*)" in denied

    @pytest.mark.parametrize("command", [
        "git commit", "git push", "git rebase", "git reset", "git checkout",
    ])
    def test_denies_the_git_commands_that_move_the_branch(self, command):
        """The engine commits for the agent, scoped to the paths it watched the
        agent touch. An agent that commits or rebases lands work outside the one
        scope the pass can account for — which is how a fix pass came to rewrite
        a branch somebody was working on."""
        cmd = agent.backend_claude._build_fix_cmd(agent.backend.AgentInvocation(prompt="p"))
        denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
        assert f"Bash({command}:*)" in denied

    @staticmethod
    def _pi_refuses(command):
        """Whether detect.ts refuses `command`, by running the predicate.

        Asked of the behaviour rather than of the source text. These tests used
        to grep detect.ts for the regex alternation its git denies were spelled
        as, which tied them to one implementation: the alternation became a Set
        and both tests failed while the rule they check was intact and broader
        than before. A parity claim is about what the two backends *refuse*, so
        that is what is compared.
        """
        detect = (Path(agent.backend_pi.__file__).resolve().parent.parent.parent
                  / "pi" / "extensions-cli" / "detect.ts")
        script = (
            f"const {{ bypassesTheCommitScope }} = await import({str(detect)!r});"
            "process.stdout.write(bypassesTheCommitScope(process.argv[1]) ? '1' : '');"
        )
        result = subprocess.run(
            ["node", "--experimental-strip-types", "--input-type=module",
             "-e", script, "--", command],
            capture_output=True, text=True,
        )
        # Not check=True: a CalledProcessError reports the exit status and
        # swallows node's stderr, so a syntax error in detect.ts or a node too
        # old to strip types fails every case here with nothing saying why.
        assert result.returncode == 0, (
            f"could not run detect.ts against {command!r}:\n{result.stderr}"
        )
        return result.stdout == "1"

    def test_both_backends_bar_the_same_git_commands(self):
        """Two spellings of one rule: `--tools` allowlists tool names and cannot
        bar a single bash command, so Pi enforces this in `detect.ts`, the
        predicate review-guard.ts calls. The lists drifting is how one backend
        quietly keeps a command the other denies.

        One direction only: Pi's GIT_WRITE_SUBCOMMANDS is deliberately a
        superset of Claude's FIX_DENIED_TOOLS (it also lists `add`, `rm`, `mv`,
        `branch`, `tag`, `config`, `worktree`, `fetch`, none of which
        Claude denies), so this only checks that nothing Claude denies slips
        past Pi, not that the two sets are equal."""
        claude_denied = {
            d[len("Bash(git "):-len(":*)")]
            for d in agent.backend_claude.FIX_DENIED_TOOLS.split(",")
            if d.startswith("Bash(git ")
        }
        assert claude_denied, "no git denies found on the Claude side"
        for subcommand in sorted(claude_denied):
            assert self._pi_refuses(f"git {subcommand} x"), (
                f"Claude denies `git {subcommand}` and Pi's detect.ts does not"
            )

    def test_the_pi_guard_reaches_past_a_global_flag(self):
        """`Bash(git commit:*)` is a prefix match, so `git -C /r commit` is not
        denied on the Claude side and cannot be — the matcher grammar has no way
        to say "any flags, then this subcommand". The Pi half can and does, and
        the parity test above would otherwise pass with both halves blind to it.
        """
        for command in ("git -C /repo commit -m x",
                        "git --no-pager commit -m x",
                        "git -c user.name=x commit -m y",
                        "git --git-dir=/r/.git commit -m x"):
            assert self._pi_refuses(command), f"a global flag hid the write: {command}"

    def test_the_pi_guard_allows_a_read_only_git_subcommand(self):
        """The counterpart, and the reason this is asked of behaviour rather than
        of a subcommand list: `merge` is denied and `merge-base` must not be. A
        list comparison cannot see the difference, and matching the list against
        raw text with a `\\b` is exactly how `git merge-base` came to be refused
        — ai/lib calls it in fifteen places.
        """
        for command in ("git merge-base origin/main HEAD",
                        "git stash list",
                        "git apply --check p.diff",
                        "git push --dry-run"):
            assert not self._pi_refuses(command), f"refused a read: {command}"

    def test_the_review_agent_keeps_gh(self):
        """Only the fix pass is barred — a review agent reads the PR with it."""
        cmd = agent.backend_claude._build_agent_cmd(agent.backend.AgentInvocation(prompt="p"))
        assert "--disallowedTools" not in cmd


class TestPromptParsesEnvelope:
    def _run(self, monkeypatch, tmp_path, stdout, returncode=0):
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, returncode, stdout, "")
        monkeypatch.setattr(subprocess, "run", fake_run)
        _prompted = agent.backend_claude.prompt("hi", cwd=str(tmp_path))
        return _prompted.text, _prompted.exit_code, _prompted.usage

    def test_returns_result_text_not_raw_json(self, monkeypatch, tmp_path):
        text, code, usage = self._run(monkeypatch, tmp_path, json.dumps(RESULT_ENVELOPE))
        assert text == "the answer"
        assert code == 0

    def test_extracts_usage(self, monkeypatch, tmp_path):
        _, _, usage = self._run(monkeypatch, tmp_path, json.dumps(RESULT_ENVELOPE))
        assert usage.cost == pytest.approx(0.42)
        assert usage.input_tokens == 12
        assert usage.cache_read_tokens == 9000
        assert usage.cost_by_model == pytest.approx({"claude-sonnet-4-6": 0.42})

    def test_non_json_stdout_falls_back_to_raw(self, monkeypatch, tmp_path):
        """A CLI output change must degrade to today's behavior, not break callers."""
        text, code, usage = self._run(monkeypatch, tmp_path, "plain text reply")
        assert text == "plain text reply"
        assert code == 0
        assert usage is None

    def test_envelope_without_result_key_falls_back_to_raw(self, monkeypatch, tmp_path):
        payload = json.dumps({"type": "result", "total_cost_usd": 0.1})
        text, _, usage = self._run(monkeypatch, tmp_path, payload)
        assert text == payload
        assert usage.cost == pytest.approx(0.1)

    def test_failure_exit_code_preserved(self, monkeypatch, tmp_path):
        _, code, _ = self._run(monkeypatch, tmp_path, "", returncode=2)
        assert code == 2


class TestPromptRecordsToLedger:
    @pytest.fixture
    def ledger(self, tmp_path, monkeypatch):
        monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path))
        monkeypatch.setattr(agent.usage, "_warned", False)
        return tmp_path / agent.usage.LEDGER_DIRNAME

    def test_prompt_records_usage(self, ledger, monkeypatch, tmp_path):
        mod = types.SimpleNamespace(
            prompt=lambda text, **kw: (
                "answer", 0,
                agent.usage.SessionUsage(cost=0.42, input_tokens=12, cache_read_tokens=9000),
            ),
        )
        monkeypatch.setattr(agent.backend, "_get_module", lambda: mod)
        text, code = agent.backend.prompt(
            "hi", cwd=str(tmp_path), task="conflict-resolve",
        )
        assert (text, code) == ("answer", 0)
        rec = json.loads(next(ledger.glob("*.jsonl")).read_text().strip())
        assert rec["entry_point"] == "prompt"
        assert rec["task"] == "conflict-resolve"
        assert rec["cost"] == pytest.approx(0.42)
        assert rec["cache_read_tokens"] == 9000

    def test_unmeasured_prompt_records_nothing(self, ledger, monkeypatch, tmp_path):
        """A zero row reads as a free call; an absent row reads as unmeasured."""
        mod = types.SimpleNamespace(prompt=lambda text, **kw: ("answer", 0, None))
        monkeypatch.setattr(agent.backend, "_get_module", lambda: mod)
        assert agent.backend.prompt("hi", cwd=str(tmp_path)) == ("answer", 0)
        assert list(ledger.glob("*.jsonl")) == []

    def test_agent_session_log_without_result_records_an_unmeasured_failure(
        self, ledger, monkeypatch, tmp_path,
    ):
        """An agent that died before its result record is unmeasured, not free.

        The row exists so the failure counts, and carries no cost or token keys
        so nothing reads it as a $0 call.
        """
        session_log = tmp_path / "session.jsonl"
        session_log.write_text('{"type":"assistant"}\n')
        mod = types.SimpleNamespace(invoke_agent=lambda inv: 1)
        monkeypatch.setattr(agent.backend, "_get_module", lambda: mod)
        agent.backend.invoke_agent(agent.backend.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(session_log),
        ))
        [rec] = [json.loads(line) for f in ledger.glob("*.jsonl")
                 for line in f.read_text().splitlines()]
        assert (rec["exit_code"], rec["measured"]) == (1, False)
        assert {"cost", "input_tokens", "output_tokens"}.isdisjoint(rec)

    def test_backend_returning_pair_still_works(self, ledger, monkeypatch, tmp_path):
        """A backend that has not adopted the usage triple must not crash dispatch."""
        mod = types.SimpleNamespace(prompt=lambda text, **kw: ("answer", 0))
        monkeypatch.setattr(agent.backend, "_get_module", lambda: mod)
        assert agent.backend.prompt("hi", cwd=str(tmp_path)) == ("answer", 0)
        assert list(ledger.glob("*.jsonl")) == []

    def test_every_row_names_the_command_it_ran_under(self, ledger, monkeypatch, tmp_path):
        monkeypatch.setenv(core.trail.TRAIL_ROOT_ENV, "0123456789ab")
        session_log = tmp_path / "session.jsonl"
        session_log.write_text(json.dumps(RESULT_ENVELOPE) + "\n")
        mod = types.SimpleNamespace(invoke_agent=lambda inv: 0)
        monkeypatch.setattr(agent.backend, "_get_module", lambda: mod)
        agent.backend.invoke_agent(agent.backend.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(session_log),
            repo="o/r", pr="7", branch="feat/x",
        ))
        rec = json.loads(next(ledger.glob("*.jsonl")).read_text().strip())
        assert (rec["repo"], rec["pr"], rec["branch"], rec["invocation"]) == (
            "o/r", "7", "feat/x", "0123456789ab")


class TestFixWritesSessionLog:
    """Exercises the claude backend directly, beneath ai_backend's cwd guard.

    The invocations here deliberately carry no cwd: these are backend-module tests
    with Popen faked, so the value never reaches a syscall, and routing them through
    ai_backend.invoke_fix would test the guard instead of the session-log writing.
    """

    def _fake_proc(self, monkeypatch, lines, returncode=0):
        class FakeProc:
            def __init__(self):
                self.stdout = iter(lines)
                self.stdin = types.SimpleNamespace(write=lambda s: None, close=lambda: None)
                self.returncode = returncode
                self.stderr = None

            def wait(self, timeout=None):
                return self.returncode

        monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: FakeProc())

    def test_writes_session_log(self, monkeypatch, tmp_path, capsys):
        log = tmp_path / "fix.jsonl"
        lines = [json.dumps(RESULT_ENVELOPE) + "\n"]
        self._fake_proc(monkeypatch, lines)
        agent.backend_claude.invoke_fix(agent.backend.AgentInvocation(
            prompt="p", session_log=str(log),
        ))
        assert agent.usage.parse_session_log(str(log)).cost == pytest.approx(0.42)

    def test_no_session_log_path_does_not_crash(self, monkeypatch, capsys):
        self._fake_proc(monkeypatch, [json.dumps(RESULT_ENVELOPE) + "\n"])
        assert agent.backend_claude.invoke_fix(agent.backend.AgentInvocation(prompt="p")).exit_code == 0

    def test_streams_assistant_text_not_raw_json(self, monkeypatch, capsys):
        event = {
            "type": "assistant",
            "message": {"content": [{"type": "text", "text": "patching the file"}]},
        }
        self._fake_proc(monkeypatch, [json.dumps(event) + "\n"])
        agent.backend_claude.invoke_fix(agent.backend.AgentInvocation(prompt="p"))
        err = capsys.readouterr().err
        assert "patching the file" in err
        assert '"type"' not in err

    def test_streams_tool_labels(self, monkeypatch, capsys):
        event = {
            "type": "assistant",
            "message": {"content": [
                {"type": "tool_use", "name": "Read", "input": {"file_path": "/a/b/main.go"}},
            ]},
        }
        self._fake_proc(monkeypatch, [json.dumps(event) + "\n"])
        agent.backend_claude.invoke_fix(agent.backend.AgentInvocation(prompt="p"))
        assert "Read main.go" in capsys.readouterr().err


def _is_python_source(path: Path) -> bool:
    """A .py file, or an extensionless bin script with a python3 shebang."""
    if path.suffix == ".py":
        return True
    if not path.is_file() or path.suffix:
        return False
    try:
        return "python3" in path.read_text().split("\n", 1)[0]
    except (UnicodeDecodeError, OSError):
        return False


def _lib_sources() -> list[Path]:
    """All .py files across the lib packages, excluding package __init__ files."""
    return [p for p in (AI_DIR / "lib").glob("*/*.py") if p.stem != "__init__"]


def _ai_sources() -> list[Path]:
    candidates = list(_lib_sources())
    candidates.extend((AI_DIR / "bin").iterdir())
    return sorted(p for p in candidates if _is_python_source(p))


def test_lib_sources_discovered():
    """A flat glob after the package move finds nothing; the bin scripts merged in
    above would keep every call-site scan non-empty while all 101 lib modules
    silently drop out of it."""
    assert len(_lib_sources()) > 90


def _backend_bindings(tree: ast.Module) -> tuple[set[str], dict[str, str]]:
    """Local names that reach ai_backend: module aliases, and `from`-imported members.

    `ai_backend` seeds the set because the scanner's own unit tests parse bare
    snippets with no import line. Real call sites reach the module as
    `agent.backend`, written out in full: #1137 retired the aliases, so the
    callee is an attribute chain rather than a single name, and the dotted
    spelling is recognised alongside the bare one the unit tests still use.
    """
    modules = {"ai_backend"}
    direct: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(
                a.asname or a.name for a in node.names
                if a.name in ("ai_backend", "agent.backend")
            )
        elif isinstance(node, ast.ImportFrom) and node.module == "ai_backend":
            direct.update((a.asname or a.name, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module == "agent":
            modules.update(
                a.asname or a.name for a in node.names if a.name == "backend"
            )
        elif isinstance(node, ast.ImportFrom) and node.module == "agent.backend":
            direct.update((a.asname or a.name, a.name) for a in node.names)
    return modules, direct


def _reaches_backend(
    fn: ast.expr, names: frozenset[str], modules: set[str], direct: dict[str, str],
) -> bool:
    """Whether a callee resolves to one of ai_backend's `names`, alias or not."""
    if isinstance(fn, ast.Attribute):
        if fn.attr not in names:
            return False
        return _dotted(fn.value) in modules
    if isinstance(fn, ast.Name):
        return direct.get(fn.id) in names
    return False


def _dotted(node: ast.expr) -> str | None:
    """`agent.backend` for the chain that spells it, or None if it is not one."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _backend_calls(tree: ast.Module, names: frozenset[str]):
    """Yield every call reaching ``ai_backend.<name>(...)`` in a parsed module.

    Import aliases are resolved rather than assumed. Matching the literal name
    would let `import ai_backend as ab` hide `ab.prompt(...)` from the scan, and
    the guard would keep passing while an unscoped call site shipped — the exact
    failure it exists to catch.
    """
    modules, direct = _backend_bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _reaches_backend(
            node.func, names, modules, direct,
        ):
            yield node


_FIX_ONLY = frozenset({"invoke_fix", "invoke_fix_result"})
_PROMPT_ONLY = frozenset({"prompt"})


def _invoke_fix_calls(tree: ast.Module):
    return _backend_calls(tree, _FIX_ONLY)


def _cwd_bearing_nodes(tree: ast.Module):
    """Yield every node that must name a directory for the backend to run in.

    Two shapes, checked where the directory is chosen rather than where it is
    used: a stateless ``ai_backend.prompt(...)`` call, and any
    ``AgentInvocation(...)`` construction. Checking constructions rather than
    ``invoke_*`` call sites is what makes the forwarding wrappers in
    agent/invoke.py — ``_invoke_once`` and ``run_agent``, which take an
    already-built ``inv`` — correctly pass, while still covering the invocation
    built in ``PhaseRunner.invocation()`` in review/phases.py and handed to them.
    """
    yield from _backend_calls(tree, _PROMPT_ONLY)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_agent_invocation(node):
            yield node


def _scan_call_sites(source: Path) -> tuple[int, list[str]]:
    """Return (call count, "name:line" for each call missing a session_log)."""
    tree = ast.parse(source.read_text(), filename=str(source))
    calls = list(_invoke_fix_calls(tree))
    built = _built_invocations(tree)
    missing = [
        f"  - {source.name}:{call.lineno}"
        for call in calls if not _has_session_log(call, built)
    ]
    return len(calls), missing


def _scan_cwd_call_sites(source: Path) -> tuple[int, list[str]]:
    """Return (node count, "name:line" for each node missing a cwd)."""
    tree = ast.parse(source.read_text(), filename=str(source))
    nodes = list(_cwd_bearing_nodes(tree))
    missing = [
        f"  - {source.name}:{node.lineno}"
        for node in nodes if not _has_kwarg(node, "cwd")
    ]
    return len(nodes), missing


def _is_agent_invocation(node: ast.expr) -> bool:
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
    return name == "AgentInvocation"


def _invocation_node(call: ast.Call) -> ast.Call:
    """The node whose keywords carry the invocation's settings.

    Call sites build an AgentInvocation inline and pass it positionally, so
    session_log sits on that constructor rather than on invoke_fix itself.
    """
    return next((a for a in call.args if _is_agent_invocation(a)), call)


def _has_kwarg(call: ast.Call, name: str) -> bool:
    """Whether the call supplies `name` as a non-empty-literal keyword.

    Reads through to the inline AgentInvocation when there is one, so the same
    check covers `prompt(cwd=...)` and `invoke_fix(AgentInvocation(cwd=...))`.
    """
    for kw in _invocation_node(call).keywords:
        if kw.arg != name:
            continue
        empty = isinstance(kw.value, ast.Constant) and not kw.value.value
        return not empty
    return False


def _has_session_log(call: ast.Call, built: dict[str, ast.Call] | None = None) -> bool:
    """Whether the invocation the call is handed names a session log.

    *built* maps a local name to the ``AgentInvocation(...)`` it was assigned, for
    a call site that builds the invocation first because it may hand it to
    ``invoke_fix`` or ``invoke_fix_result``.
    """
    arg = next((a for a in call.args if isinstance(a, ast.Name) and a.id in (built or {})), None)
    return _has_kwarg(built[arg.id] if arg is not None else call, "session_log")


def _built_invocations(tree: ast.Module) -> dict[str, ast.Call]:
    """Each name assigned an inline ``AgentInvocation(...)``, by name."""
    return {
        node.targets[0].id: node.value for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name) and _is_agent_invocation(node.value)
    }


class TestFixCallSitesPassSessionLog:
    """Every ai_backend.invoke_fix() call site must supply a session_log.

    session_log defaults to "" and _usage_from_log("") short-circuits to None, so an
    omission writes zero ledger rows while the call still succeeds and still carries
    its task= label. The gap is invisible until someone audits spend, which is how
    `pr ci --fix` and `pr comments --fix` went unmeasured.
    """

    def test_all_call_sites_supply_a_session_log(self):
        offenders: list[str] = []
        found = 0
        for count, missing in [_scan_call_sites(s) for s in _ai_sources()]:
            found += count
            offenders.extend(missing)

        assert not offenders, (
            "invoke_fix() call sites missing a non-empty session_log "
            "(these produce no usage ledger records):\n" + "\n".join(offenders)
        )
        # Guard the scanner itself: a matcher that silently matches nothing
        # would make this test pass forever.
        assert found >= 3, f"expected to find invoke_fix call sites, found {found}"

    @pytest.mark.parametrize("src,expected", [
        ('ai_backend.invoke_fix(ai_backend.AgentInvocation(prompt=p, '
         'session_log=str(d / "s.jsonl")))', True),
        ('ai_backend.invoke_fix(ai_backend.AgentInvocation(prompt=p, task="ci-fix"))',
         False),
        ('ai_backend.invoke_fix(ai_backend.AgentInvocation(prompt=p, session_log=""))',
         False),
        ('ai_backend.invoke_fix(AgentInvocation(prompt=p, session_log=log))', True),
    ])
    def test_scanner_detects_missing_session_log(self, src, expected):
        call = next(_invoke_fix_calls(ast.parse(src)))
        assert _has_session_log(call) is expected


class TestAgentCallSitesPassCwd:
    """Every spawning ai_backend entry point must be told which directory to run in.

    A backend CLI with no cwd inherits the interpreter's. On a bare repo with
    sibling worktrees that is another live branch, and the agent has write access
    to it: a `pr rebase --fix` launched from worktree B against worktree A ran its
    tests in B and truncated B's copy of pr-rebase from ~1800 lines to 431.

    add_dirs does not substitute for this. It appends --add-dir, which widens the
    allowed set; there is no flag that narrows it back.
    """

    def test_all_call_sites_supply_a_cwd(self):
        offenders: list[str] = []
        found = 0
        for count, missing in [_scan_cwd_call_sites(s) for s in _ai_sources()]:
            found += count
            offenders.extend(missing)

        assert not offenders, (
            "ai_backend call sites missing a cwd (these run in whichever "
            "directory the process was launched from):\n" + "\n".join(offenders)
        )
        # Guard the scanner itself: a matcher that silently matches nothing
        # would make this test pass forever. The population is small because
        # `agent.invoke` owns every invocation the workbench makes — what stops
        # a sixth appearing elsewhere is `TestOneOwnerForBackendCalls`.
        assert found >= 5, f"expected to find spawning call sites, found {found}"

    @pytest.mark.parametrize("src,expected", [
        ('ai_backend.prompt(text, cwd=cwd, task="conflict-resolve")', True),
        ('ai_backend.prompt(text, task="conflict-resolve")', False),
        ('ai_backend.prompt(text, cwd="", task="t")', False),
        ('ai_backend.invoke_fix(ai_backend.AgentInvocation(prompt=p, cwd=str(wt)))',
         True),
        ('ai_backend.invoke_fix(ai_backend.AgentInvocation(prompt=p, add_dirs=[d]))',
         False),
        ('ai_backend.invoke_agent(AgentInvocation(prompt=p, cwd=d))', True),
    ])
    def test_scanner_detects_missing_cwd(self, src, expected):
        node = next(_cwd_bearing_nodes(ast.parse(src)))
        assert _has_kwarg(node, "cwd") is expected

    def test_scanner_skips_wrappers_that_forward_a_built_invocation(self):
        """review_agent's retry wrappers take an `inv` whose cwd was set elsewhere."""
        tree = ast.parse("rc = ai_backend.invoke_agent(inv)")
        assert list(_cwd_bearing_nodes(tree)) == []

    @pytest.mark.parametrize("src", [
        "import ai_backend as ab\nab.prompt(text, task='t')",
        "from ai_backend import prompt\nprompt(text, task='t')",
        "from ai_backend import prompt as ask\nask(text, task='t')",
    ])
    def test_scanner_resolves_import_aliases(self, src):
        """An alias must not hide a call site — that would silence the guard."""
        node = next(_cwd_bearing_nodes(ast.parse(src)))
        assert _has_kwarg(node, "cwd") is False


_SPAWNING = frozenset({"prompt", "invoke_agent", "invoke_fix"})

# The owner, and the two modules deliberately left outside it. An eval scores a
# named model against a fixed corpus, so resolving the phase would let an
# operator's config decide what the run measures — the eval would report their
# settings rather than the model under test.
_MAY_REACH_THE_BACKEND = {
    "invoke.py",
    "scoring_cifix.py",
    "scoring_disprove.py",
    "scoring_plan_review.py",
    "scoring_skill.py",
    "scoring_synthesis.py",
    "scoring_verify.py",
}


def _unowned_backend_calls(source: Path) -> list[str]:
    """"name:line" for every call that reaches a spawning entry point directly."""
    tree = ast.parse(source.read_text(), filename=str(source))
    return [
        f"  - {source.name}:{call.lineno}"
        for call in _backend_calls(tree, _SPAWNING)
    ]


class TestOneOwnerForBackendCalls:
    """Only ``agent.invoke`` reaches the three entry points that spend money.

    Each call site used to assemble its own invocation, and each did it slightly
    differently: a hardcoded model here, a missing retry ceiling there, a ledger
    label spelled a third way. Every guard in this file exists because one of
    them forgot something the others remembered — so the durable fix is that
    there is one place left to forget it in.

    The list of exceptions is short and hand-written on purpose. Unlike the
    conventions elsewhere in this repo, a new entry here should cost a deliberate
    edit: adding one is a decision to opt a module out of phase resolution, the
    usage ledger, and the retry guard at once.
    """

    def test_no_module_but_the_owner_reaches_the_backend(self):
        offenders = [
            line
            for source in _ai_sources()
            if source.name not in _MAY_REACH_THE_BACKEND
            for line in _unowned_backend_calls(source)
        ]
        assert not offenders, (
            "ai_backend entry points reached outside agent_invoke (these skip "
            "phase resolution, the usage ledger and the retry guard) — call "
            "agent_invoke.run_prompt/run_agent/run_fix instead:\n"
            + "\n".join(offenders)
        )

    def test_the_owner_reaches_all_three(self):
        """A shape whose runner stopped calling the backend would pass silently."""
        owner = AI_DIR / "lib" / "agent" / "invoke.py"
        tree = ast.parse(owner.read_text(), filename=str(owner))
        reached = {
            call.func.attr for call in _backend_calls(tree, _SPAWNING)
        }
        assert reached == set(_SPAWNING)

    @pytest.mark.parametrize("src", [
        "ai_backend.prompt(text, cwd=d)",
        "import ai_backend as ab\nab.invoke_agent(inv)",
        "from ai_backend import invoke_fix\ninvoke_fix(inv)",
    ])
    def test_scanner_catches_every_spelling(self, src):
        assert list(_backend_calls(ast.parse(src), _SPAWNING))

    def test_a_call_through_the_owner_is_not_a_backend_call(self):
        tree = ast.parse("agent_invoke.run_prompt(Phase.DESCRIBE, text, cwd=d)")
        assert list(_backend_calls(tree, _SPAWNING)) == []


class TestBackendUsageParity:
    """Whichever backend serves a prompt, the ledger learns the same things.

    Not equal numbers — the two are driven by different recorded transcripts —
    but the same *shape of measurement*. A backend that reports cost and no
    tokens, or text and no usage, is one whose rows silently mean less than the
    other's, and `otto-log stats` cannot tell that apart from cheap work.

    Both sides are fed output captured from the real CLI: the Claude envelope
    above, and tests/fixtures/pi_prompt_session.jsonl for Pi.
    """

    def _claude(self, monkeypatch, tmp_path):
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, json.dumps(RESULT_ENVELOPE), "")
        monkeypatch.setattr(subprocess, "run", fake_run)
        _prompted = agent.backend_claude.prompt("hi", cwd=str(tmp_path))
        return _prompted.text, _prompted.exit_code, _prompted.usage

    def _pi(self, monkeypatch, tmp_path):
        stream = (FIXTURES_DIR / "pi_prompt_session.jsonl").read_text()

        class _Result:
            stdout = stream
            returncode = 0

        monkeypatch.setattr(agent.backend_pi.subprocess, "run", lambda *a, **k: _Result())
        _prompted = agent.backend_pi.prompt("hi", cwd=str(tmp_path))
        return _prompted.text, _prompted.exit_code, _prompted.usage

    def test_both_backends_return_the_measured_triple(self, monkeypatch, tmp_path):
        for name, run in (("claude", self._claude), ("pi", self._pi)):
            result = run(monkeypatch, tmp_path)
            assert len(result) == 3, f"{name} did not return (text, code, usage)"
            text, code, usage = result
            assert text, f"{name} returned no reply text"
            assert code == 0
            assert usage is not None, f"{name} reported no usage"

    def test_both_backends_report_cost_and_tokens(self, monkeypatch, tmp_path):
        for name, run in (("claude", self._claude), ("pi", self._pi)):
            _, _, usage = run(monkeypatch, tmp_path)
            assert usage.cost > 0, f"{name} reported a free call"
            assert usage.input_tokens > 0, f"{name} reported no input tokens"
            assert usage.output_tokens > 0, f"{name} reported no output tokens"
            assert usage.total_tokens > 0, f"{name} reported no tokens at all"

    def test_both_backends_attribute_cost_to_a_model(self, monkeypatch, tmp_path):
        # Without this `otto-log stats --by model` is blank for that backend.
        for name, run in (("claude", self._claude), ("pi", self._pi)):
            _, _, usage = run(monkeypatch, tmp_path)
            assert usage.cost_by_model, f"{name} attributed cost to no model"
            assert sum(usage.cost_by_model.values()) == pytest.approx(usage.cost)


class TestPiAgentPathParity:
    """The agent path is measured too, not only prompts.

    invoke_agent/invoke_fix reach the ledger through a synthesized result
    record rather than a CLI envelope, so the token columns have their own way
    of going quietly to zero.
    """

    def test_a_pi_session_log_parses_like_a_claude_one(self, tmp_path):
        stats = json.loads(
            (FIXTURES_DIR / "pi_rpc_stats_response.json").read_text()
        )["data"]

        pi_log = tmp_path / "pi.jsonl"
        agent.backend_pi._write_result_record(
            str(pi_log), "completed", 2, stats["cost"], 4321, stats, "claude-opus-5",
        )
        claude_log = tmp_path / "claude.jsonl"
        claude_log.write_text(json.dumps(RESULT_ENVELOPE) + "\n")

        pi_usage = agent.usage.parse_session_log(str(pi_log))
        claude_usage = agent.usage.parse_session_log(str(claude_log))

        for name, usage in (("pi", pi_usage), ("claude", claude_usage)):
            assert usage.cost > 0, f"{name} session log reported a free run"
            assert usage.total_tokens > 0, f"{name} session log reported no tokens"
            assert usage.cost_by_model, f"{name} session log named no model"
