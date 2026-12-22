"""Quote-safe decision for whether an agent bash command must go through otto-queue.

`cli_main` is the process entry: exit 0 with the reason on stdout means refuse,
1 means allow, 64 means usage. Wrappers, quotes and git hook flags are handled
here so the two harness guards cannot disagree.
"""

# doc-group: queue

from __future__ import annotations

import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from otto_queue.heavy_argv import heavy_name
from otto_queue.heavy_repos import is_listed, repo_name
from otto_queue.model import ENTRY_CLASS_ENV, EntryClass, nested_bypasses

_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_ENV_VALUE = frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"})
_ENV_BOOL = frozenset({
    "-i", "--ignore-environment", "-0", "--null", "-v", "--debug",
})
_TIMEOUT_VALUE = frozenset({"-k", "--kill-after", "-s", "--signal"})
_TIMEOUT_BOOL = frozenset({
    "-v", "--verbose", "--preserve-status", "--foreground",
})
_COMMIT_VALUE_SHORT = frozenset("mFCct")
_SHELLS = frozenset({"bash", "sh"})
_CD_NOOP = frozenset({"-", "-P", "-L", "-e", "-@", "--"})
_GIT_GLOBAL_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree"})


@dataclass(frozen=True)
class GuardVerdict:
    """Refuse with *reason* on stdout, or allow. *use_ticket* selects the wording."""

    refuse: bool
    reason: str
    use_ticket: bool


@dataclass(frozen=True)
class _Stmt:
    raw: str
    tokens: tuple[str, ...]


@dataclass(frozen=True)
class _Hit:
    raw: str
    git_kind: str | None
    workdir: str


@dataclass(frozen=True)
class _GitGlobal:
    nxt: int
    hooks_off: bool


_ALLOW = GuardVerdict(refuse=False, reason="", use_ticket=False)


def decide(
    command: str,
    cwd: str,
    env: Mapping[str, str],
    *,
    repos: Sequence[str] | None = None,
) -> GuardVerdict:
    """Whether *command* run from *cwd* must go through otto-queue.

    The listed-repo test is made against the directory each heavy statement
    runs in: a preceding `cd X`, or `git -C X`, moves it off *cwd*; with
    neither, it is *cwd*. The first heavy statement whose directory is in a
    listed repo decides.

    *env* supplies nested `OTTO_QUEUE_ENTRY` / `OTTO_QUEUE_CLASS`. *repos*
    overrides `queue.heavy_repos`; omit it to read config.
    """
    if nested_bypasses(EntryClass.HEAVY, env):
        return _ALLOW
    for hit in _scan(command, cwd):
        name = repo_name(hit.workdir)
        if name is None or not is_listed(hit.workdir, repos):
            continue
        use_ticket = (
            hit.git_kind is not None
            or env.get(ENTRY_CLASS_ENV) == EntryClass.AGENT.value
        )
        return GuardVerdict(
            refuse=True, reason=_reason(name, hit.raw, use_ticket), use_ticket=use_ticket,
        )
    return _ALLOW


def cli_main(argv: Sequence[str]) -> int:
    """Exit 0 and print the reason on refuse, 1 on allow, 64 on usage."""
    if len(argv) != 2 or not argv[0] or not argv[1]:
        return 64
    verdict = decide(argv[0], argv[1], os.environ)
    if verdict.refuse:
        print(verdict.reason)
        return 0
    return 1


def _reason(repo: str, statement: str, use_ticket: bool) -> str:
    if use_ticket:
        return (
            f"This repo ({repo}) is listed in queue.heavy_repos, so this heavy "
            f"command goes through otto-queue: run `otto-queue run --ticket "
            f"--class heavy -- {statement}`. Run it as a background job in an "
            f"interactive session, in the foreground in a one-shot one."
        )
    return (
        f"This repo ({repo}) is listed in queue.heavy_repos, so a heavy command "
        f"goes through otto-queue: run `otto-queue submit --class heavy -- "
        f"{statement}`, which prints an entry id and returns, then "
        f"`otto-queue wait <id>`, which exits with the command's status "
        f"(75: still queued, wait again). Run the wait as a background job "
        f"in an interactive session, in the foreground in a one-shot one."
    )


def _basename(tok: str) -> str:
    return os.path.basename(tok)


@dataclass
class _Lexer:
    """Quote-aware split of *command* into raw statements and tokens."""

    command: str
    i: int = 0
    quote: str = ""
    started: bool = False
    raw_start: int = 0
    buf: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)
    out: list[_Stmt] = field(default_factory=list)

    def run(self) -> list[_Stmt]:
        n = len(self.command)
        while self.i < n:
            if self.quote == "'":
                self._single()
                continue
            if self.quote == '"':
                self._double()
                continue
            self._unquoted()
        self._flush_stmt(n)
        return self.out

    def _flush_token(self) -> None:
        if self.started or self.buf:
            self.tokens.append("".join(self.buf))
            self.buf.clear()
            self.started = False

    def _flush_stmt(self, end: int) -> None:
        self._flush_token()
        raw = self.command[self.raw_start:end].strip()
        if self.tokens:
            self.out.append(_Stmt(raw, tuple(self.tokens)))
            self.tokens.clear()

    def _single(self) -> None:
        ch = self.command[self.i]
        self.started = True
        if ch == "'":
            self.quote = ""
        else:
            self.buf.append(ch)
        self.i += 1

    def _double(self) -> None:
        ch = self.command[self.i]
        self.started = True
        if ch == "\\" and self.i + 1 < len(self.command):
            self.buf.append(self.command[self.i + 1])
            self.i += 2
            return
        if ch == '"':
            self.quote = ""
            self.i += 1
            return
        self.buf.append(ch)
        self.i += 1

    def _unquoted(self) -> None:
        ch = self.command[self.i]
        if ch == "\\" and self.i + 1 < len(self.command):
            self.started = True
            self.buf.append(self.command[self.i + 1])
            self.i += 2
            return
        if ch in "'\"":
            self.quote = ch
            self.started = True
            self.i += 1
            return
        if ch in " \t":
            self._flush_token()
            self.i += 1
            return
        if ch in ";\n":
            self._flush_stmt(self.i)
            self.i += 1
            self.raw_start = self.i
            return
        if ch == "|":
            self._flush_stmt(self.i)
            self.i += 1
            if self.i < len(self.command) and self.command[self.i] == "|":
                self.i += 1
            self.raw_start = self.i
            return
        if ch == "&" and self.i + 1 < len(self.command) and self.command[self.i + 1] == "&":
            self._flush_stmt(self.i)
            self.i += 2
            self.raw_start = self.i
            return
        if ch in "()`" or (ch == "&" and self._lone_amp()):
            self._flush_stmt(self.i)
            self.i += 1
            self.raw_start = self.i
            return
        self.started = True
        self.buf.append(ch)
        self.i += 1

    def _lone_amp(self) -> bool:
        """A background `&`, not part of `>&`, `<&` or `&>`."""
        prev = self.command[self.i - 1] if self.i else ""
        nxt = self.command[self.i + 1] if self.i + 1 < len(self.command) else ""
        return prev not in "<>" and nxt != ">"


def _statements(command: str) -> list[_Stmt]:
    return _Lexer(command).run()


def _strip_assign(tokens: Sequence[str]) -> list[str]:
    i = 0
    while i < len(tokens) and _ASSIGN.match(tokens[i]):
        i += 1
    return list(tokens[i:])


def _skip_flags(
    tokens: Sequence[str],
    i: int,
    *,
    value: frozenset[str],
    boolean: frozenset[str],
) -> int:
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            return i + 1
        if tok in value:
            i += 2 if i + 1 < len(tokens) else len(tokens)
            continue
        if tok in boolean or (tok.startswith("--") and "=" in tok):
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            i += 1
            continue
        break
    return i


def _after_env(tokens: list[str]) -> list[str] | None:
    if not tokens or _basename(tokens[0]) != "env":
        return None
    i = _skip_flags(tokens, 1, value=_ENV_VALUE, boolean=_ENV_BOOL)
    while i < len(tokens) and _ASSIGN.match(tokens[i]):
        i += 1
    return tokens[i:]


def _after_timeout(tokens: list[str]) -> list[str] | None:
    if not tokens or _basename(tokens[0]) != "timeout":
        return None
    i = _skip_flags(tokens, 1, value=_TIMEOUT_VALUE, boolean=_TIMEOUT_BOOL)
    if i >= len(tokens):
        return []
    return tokens[i + 1:]


def _after_mise_exec(tokens: list[str]) -> list[str] | None:
    if (
        len(tokens) < 2
        or _basename(tokens[0]) != "mise"
        or tokens[1] != "exec"
    ):
        return None
    for i, tok in enumerate(tokens[2:], start=2):
        if tok == "--":
            return tokens[i + 1:]
    return None


def _is_short_flag(tok: str) -> bool:
    return tok.startswith("-") and not tok.startswith("--") and tok != "-"


def _c_from_bundle(letters: str, nxt: str | None) -> str | None:
    if "c" not in letters:
        return None
    pos = letters.index("c")
    if pos == len(letters) - 1:
        return nxt
    return letters[pos + 1:]


def _shell_c(tokens: list[str]) -> str | None:
    if not tokens or _basename(tokens[0]) not in _SHELLS:
        return None
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if tok == "-c":
            return nxt
        if not _is_short_flag(tok):
            break
        script = _c_from_bundle(tok[1:], nxt)
        if script is not None:
            return script
        i += 1
    return None


def _hooks_path_null(value: str) -> bool:
    key, _, val = value.partition("=")
    return key.lower() == "core.hookspath" and val == "/dev/null"


def _letters_commit_skip(letters: str) -> int | bool:
    j = 0
    while j < len(letters):
        ch = letters[j]
        if ch == "n":
            return True
        # -u takes an attached optional value (no/normal/all); -uno is not --no-verify.
        if ch == "u":
            return 0
        if ch in _COMMIT_VALUE_SHORT:
            return 1 if j + 1 >= len(letters) else 0
        j += 1
    return 0


def _short_commit_skip(tok: str) -> int | bool | None:
    if tok.startswith("--") or tok == "-" or not tok.startswith("-"):
        return None
    return _letters_commit_skip(tok[1:])


def _commit_skips_hooks(args: Sequence[str]) -> bool:
    i = 0
    n = len(args)
    while i < n:
        tok = args[i]
        if tok in ("--no-verify", "-n"):
            return True
        extra = _short_commit_skip(tok)
        if extra is True:
            return True
        if extra is None:
            i += 1
            continue
        i += 1 + extra
    return False


def _take_git_global(argv: Sequence[str], i: int) -> _GitGlobal | None:
    tok = argv[i]
    if not tok.startswith("-"):
        return None
    if tok not in _GIT_GLOBAL_VALUE:
        return _GitGlobal(i + 1, False)
    if i + 1 >= len(argv):
        return _GitGlobal(len(argv), False)
    disabled = tok == "-c" and _hooks_path_null(argv[i + 1])
    return _GitGlobal(i + 2, disabled)


def git_hook_kind(argv: Sequence[str]) -> str | None:
    """`'commit'` or `'push'` when *argv* is a hook-on git commit/push, else None."""
    if not argv or _basename(argv[0]) != "git":
        return None
    i = 1
    n = len(argv)
    hooks_off = False
    while i < n:
        taken = _take_git_global(argv, i)
        if taken is None:
            break
        i = taken.nxt
        hooks_off = hooks_off or taken.hooks_off
    if i >= n:
        return None
    cmd = argv[i]
    rest = argv[i + 1:]
    if cmd == "commit" and not (hooks_off or _commit_skips_hooks(rest)):
        return "commit"
    if cmd == "push" and not (hooks_off or "--no-verify" in rest):
        return "push"
    return None


def _chdir(base: str, target: str) -> str:
    """*target* resolved against *base*, or *base* when it names no directory.

    `-`, an expansion or a missing directory cannot be followed statically, so
    the directory the statement started in stays the answer.
    """
    if not target or target == "-" or "$" in target:
        return base
    resolved = os.path.normpath(os.path.join(base, os.path.expanduser(target)))
    return resolved if os.path.isdir(resolved) else base


def _cd_target(tokens: Sequence[str]) -> str | None:
    """The directory argument of a `cd` statement, "" for a bare `cd`, else None."""
    if not tokens or tokens[0] != "cd":
        return None
    args = [t for t in tokens[1:] if t not in _CD_NOOP or t == "-"]
    return args[0] if args else ""


def _git_workdir(argv: Sequence[str], base: str) -> str:
    """*base* moved by every `-C <dir>` among a git command's global flags."""
    i = 1
    while i < len(argv):
        taken = _take_git_global(argv, i)
        if taken is None:
            break
        if argv[i] == "-C" and i + 1 < len(argv):
            base = _chdir(base, argv[i + 1])
        i = taken.nxt
    return base


# ceiling: `cd` is tracked across the whole command, so a subshell's
# `(cd X; ...)` leaks X to later statements. Upgrade trigger: once a false
# refusal or miss traced to subshell scoping is reported.
def _scan(command: str, workdir: str) -> list[_Hit]:
    hits: list[_Hit] = []
    for stmt in _statements(command):
        tokens = _strip_assign(stmt.tokens)
        target = _cd_target(tokens)
        if target is not None:
            workdir = _chdir(workdir, target) if target else workdir
            continue
        hits.extend(_scan_tokens(stmt.raw, list(stmt.tokens), workdir))
    return hits


def commits_through_wrappers(argv: Sequence[str]) -> bool:
    """Whether *argv* is a `git commit`, seen through env/timeout/mise exec/bash -c."""
    return any(h.git_kind == "commit" for h in _scan_tokens("", list(argv), os.getcwd()))


def _scan_tokens(raw: str, tokens: list[str], workdir: str) -> list[_Hit]:
    while True:
        tokens = _strip_assign(tokens)
        if not tokens:
            return []
        if _basename(tokens[0]) == "otto-queue":
            return []
        nxt = _after_env(tokens)
        if nxt is None:
            nxt = _after_timeout(tokens)
        if nxt is None:
            nxt = _after_mise_exec(tokens)
        if nxt is not None:
            tokens = nxt
            continue
        script = _shell_c(tokens)
        if script is not None:
            return [
                _Hit(raw, inner.git_kind, inner.workdir)
                for inner in _scan(script, workdir)
            ]
        break
    if heavy_name(tokens) is not None:
        return [_Hit(raw, None, workdir)]
    kind = git_hook_kind(tokens)
    if kind is not None:
        return [_Hit(raw, kind, _git_workdir(tokens, workdir))]
    return []
