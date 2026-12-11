"""Whether a branch's reason to exist is already gone.

A branch can be rebased over a `main` that has deleted the code it was
fixing, and the reviewer's "this does not exist any more" is one thread among
ten. None of that needs an AI call to notice — the skew is in the commit dates,
the re-addition is in the diff, and the PR that removed it is one search away.

Three cheap checks, run by every branch-acting command before it acts:

| Signal | What it reads | Evidence? |
|---|---|---|
| `rebase_skew` | author vs committer date on the branch's first commit, ≥ 7 days apart | no |
| `readds_removed_symbol` | a definition in `git diff origin/<default>...HEAD` that the default branch no longer contains but once did | yes |
| `superseding_pr` | a merged PR mentioning that symbol, via `gh api search/issues` | yes |

Each finding is printed with its kind, so the output says which check fired.
Only the last two count as evidence: a branch replayed onto a base that has
moved is what makes supersession visible, but on its own it describes every
long-lived branch, and acting on it would fire on the healthy case.

It is a preflight, not an investigation — the symbol scan stops at the first ten
definitions and only the first two flagged symbols are searched for on GitHub.
A clean branch is answered from the three-dot diff plus per-path blob and
history reads; a whole-tree `git grep` runs only for symbols that used to live
in the path they are being added to. The verdict is cached in the state file
against the HEAD *and* base SHAs it was computed from, so the next command on
the same branch reuses it rather than repeating the search; a moved base
invalidates it just as a moved HEAD does. An incomplete run — a timed-out or
failed git command — is not cached, so a transient error cannot hold publishing
on the next invocation.

A timeout or git error is never a domain answer. `git grep` exits 0 on a match,
1 on no match, and anything else (`>= 2`, timeout 124, a signal) means the
check did not finish; that degrades to "no re-add signal" with a warning,
never to "symbol absent".

This module answers the question; it does not decide what to do about it. The
two are separated because the callers legitimately differ. `pr comments` has
already spent its money by the time it publishes, so a positive verdict holds
the publishing — the same acts a contested thread's hold reaches: the push, the
replies, the resolutions, and the summary, but not the local commit. `pr review`
spends the largest budget of any command in the repo and the check runs before
the first agent call, so a positive verdict refuses before the spend rather than
after it, exit 4. One detection, two policies, each stated where the cost is.

The refusal prints the signals and writes the same JSON shape `pr rebase` uses
for its already-landed refusal, on the same exit code:

```json
{
  "branch": "isaac/703/fix_the_thing",
  "status": "superseded",
  "signals": [
    {
      "kind": "readds_removed_symbol",
      "detail": "`dropped_helper` is added by this branch but absent from origin/main, which last touched it in abc1234 (ai/lib/foo.py)",
      "holds": true
    }
  ],
  "override": "--force-superseded"
}
```

Read the merged PR the `superseding_pr` signal names before doing anything else.
If the branch really is still wanted, re-run with `--force-superseded`, which
skips the check entirely. `--force` still does the same, as a deprecated path.
`pr fix` stops on the refusal rather than continuing to its CI pass: every
remaining pass acts on the same branch, so one refusal answers for all of them.

Two flags do *not* override it, and two do. `--post` and `--no-post` set the
same internal flag `--force` does — they suppress the confirmation prompts,
because nobody is present to answer one — but an unattended run is the one this
refusal most has to survive, so the check reads `--force-superseded` and the
raw `--force` instead of the prompt-skipping local. `--recover` is exempt on
both entry points: it finishes a run whose spend was already made, so refusing
it saves nothing and strands the artifacts of the run it was asked to complete.

Distinct from `pr rebase`'s already-landed check, which asks whether the work
has *landed* rather than whether it has been *superseded*. Work can land
without the branch being superseded, and a branch can be superseded without its
commits having landed anywhere — someone solved the problem differently. They
stay separate: two of the landed check's three signals are local-only, and this
one makes a network call that a rebase should not have to pay for. They share
the exit code, and nothing else.
"""

# doc-group: pr-state

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

import gh.client
import git.client
import git.topology
import core.exit_codes
import core.log
import core.proc
import pr.domains
import pr.state
from pr.domains import SupersessionKind, SupersessionSignal
from core.trail import Trail

# Author-vs-committer drift on the first commit, in days, before the branch is
# plainly sitting on a base that moved under it. Days, not hours: a same-day
# rebase is just a push after `wt merge`.
_REBASE_SKEW_DAYS = 7
# This is a preflight, not an investigation. Whether the branch re-adds anything
# the default branch removed is answered as well by the first few symbols as by
# all of them, after signature edits in the same file are dropped.
_PREFLIGHT_SYMBOL_LIMIT = 10
# ...and each flagged one costs a network round trip on top.
_PREFLIGHT_SEARCH_LIMIT = 2
# A definition line, in the languages this repo and its neighbours are written
# in. Applied to the text after the diff +/- marker. Deliberately shallow: a
# missed symbol costs one unfired signal, and a wrong one costs a search that
# finds nothing.
_SYMBOL_DEF_RE = re.compile(
    r"^\s*(?:export\s+|pub\s+|public\s+|private\s+)?(?:async\s+)?"
    r"(?:func|def|class|type|interface|struct|fn)\s+"
    r"(?:\([^)]*\)\s*)?"
    r"([A-Za-z_]\w{3,})",
)


# The exit code a command uses to refuse a branch it judges superseded, and the
# flag that overrides the refusal. Only the exit code is shared with `pr rebase`'s
# already-landed refusal; each command names its own override (`pr rebase` uses
# `--force-landed`). The two checks answer different questions, but
# a caller reading the exit code only needs to know "this branch was refused",
# and one code for that beats two it has to tell apart.
EXIT_SUPERSEDED = core.exit_codes.ExitCode.REFUSED
OVERRIDE_FLAG = "--force-superseded"


@dataclass(frozen=True)
class AddedSymbol:
    """A definition the branch adds, and the file it adds it in."""

    name: str
    path: str


@dataclass(frozen=True)
class Verdict:
    """What the checks found, and the SHAs they found it against.

    The SHAs travel with the signals rather than being re-read by whoever wants
    to cache the answer: a verdict computed at one HEAD and stored against
    another is exactly the staleness the cache key exists to prevent.

    `complete` is False when a git command timed out or failed, so the scan
    did not finish. Incomplete verdicts are not cached.
    """

    signals: list[SupersessionSignal] = field(default_factory=list)
    head_sha: str = ""
    base_sha: str = ""
    complete: bool = True

    @property
    def holding(self) -> list[SupersessionSignal]:
        """The signals that are evidence, as opposed to context."""
        return [s for s in self.signals if s.holds]

    @property
    def superseded(self) -> bool:
        """Whether anything found rises to evidence the branch is superseded.

        This is the predicate every caller branches on. Signals that only
        provide context — a rebase over a moved base, which every long-lived
        branch has — are printed but do not make this true.
        """
        return bool(self.holding)


@dataclass(frozen=True)
class _RemovedCandidate:
    """A branch-added definition that used to live in this path on the base."""

    symbol: AddedSymbol
    removed_in: str


@dataclass(frozen=True)
class _SuspectsResult:
    """Path/history filtering, plus whether every git read finished."""

    suspects: list[_RemovedCandidate]
    complete: bool = True


@dataclass(frozen=True)
class _BaseAbsence:
    """Names `git grep` proved absent from the base tree, if the scan finished."""

    absent: frozenset[str] = frozenset()
    complete: bool = True


def _rev(wt_path: Path, ref: str) -> str:
    """`ref` resolved to a SHA, or empty when it cannot be.

    Empty is a usable answer: it makes `SupersessionDomain.matches` fail, so a
    verdict computed against a ref that would not resolve is never reused.
    """
    return git.client.out("rev-parse", ref, cwd=wt_path)


def _rebase_skew_days(wt_path: Path, base: str) -> int:
    """Days between when the branch's first commit was written and committed.

    Non-zero means the commit was replayed — a rebase, a cherry-pick — and a
    large value means it was replayed onto a base that had moved a long way.
    Unreadable output reads as no skew: this is a hint, and a hint that cannot
    be computed is not a finding.
    """
    out = git.client.out(
        "log", "--reverse", "--format=%at %ct", f"{base}..HEAD", cwd=wt_path)
    if not out:
        return 0
    parts = out.splitlines()[0].split()
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return 0
    skew = timedelta(seconds=int(parts[1]) - int(parts[0]))
    return max(0, skew // timedelta(days=1))


def _git_incomplete(
    action: str, r: core.proc.CmdResult, trail: Trail | None,
) -> None:
    """Record that a git read did not finish; never treat it as a domain no."""
    core.log.warn(core.proc.failure_message(action, r))
    if trail:
        trail.warn(
            "supersession_incomplete", action,
            data={"returncode": r.returncode},
        )


def _branch_added_symbols(
    wt_path: Path, base: str, trail: Trail | None,
) -> list[AddedSymbol] | None:
    """Definitions this branch adds, minus same-file signature edits.

    Three-dot, unified=0: what the branch adds relative to the merge base. A
    brand-new definition and one re-added over a deletion are indistinguishable
    here — path history plus whole-tree grep is what tells them apart.

    None means the diff itself failed; an empty list means the branch added
    no definitions. Signature edits (`-def X` and `+def X` in the same file)
    are dropped before the preflight cap, so they cannot starve a real re-add.
    """
    r = git.client.run(
        "diff", "--unified=0", f"{base}...HEAD", cwd=wt_path,
    )
    if not r.ok:
        _git_incomplete("git diff for supersession symbols", r, trail)
        return None
    added: list[tuple[str, str]] = []
    removed: set[tuple[str, str]] = set()
    path = ""
    in_hunk = False
    for line in r.stdout.splitlines():
        if line.startswith("diff --git "):
            path = ""
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        # Header `+++ ` only before the first `@@` of this file. An added
        # content line that begins with `++ ` is rendered `+++ ...` and must
        # not rewrite `path`. Header-only synthetic diffs omit `@@`, so
        # `+++ b/` still sets the path when no hunk has started.
        if not in_hunk and line.startswith("+++ "):
            path = line[len("+++ b/"):] if line.startswith("+++ b/") else ""
            continue
        if not in_hunk and line.startswith("--- "):
            continue
        if not path or len(line) < 2 or line[0] not in "+-":
            continue
        match = _SYMBOL_DEF_RE.match(line[1:])
        if not match:
            continue
        name = match.group(1)
        if line[0] == "-":
            removed.add((name, path))
            continue
        added.append((name, path))
    found: dict[str, str] = {}
    for name, file_path in added:
        if (name, file_path) in removed:
            continue
        if name in found or len(found) >= _PREFLIGHT_SYMBOL_LIMIT:
            continue
        found[name] = file_path
    return [AddedSymbol(name, file_path) for name, file_path in found.items()]


def _path_existed_in_base(
    wt_path: Path, base: str, path: str, trail: Trail | None,
) -> bool | None:
    """Whether `path` has any history on `base`. None if git did not finish."""
    r = git.client.run(
        "log", "--format=%h", "--max-count=1", base, "--", path, cwd=wt_path,
    )
    if not r.ok:
        _git_incomplete(f"git log history for {path}", r, trail)
        return None
    return bool(r.stdout.strip())


def _last_touch_in_base(
    wt_path: Path, base: str, symbol: str, path: str, trail: Trail | None,
) -> str | None:
    """The base commit that last changed `symbol` in `path`.

    Empty string means the symbol never appeared in this file on `base`.
    None means the pickaxe did not finish.
    """
    r = git.client.run(
        "log", "--format=%h", "--max-count=1", f"-S{symbol}",
        base, "--", path, cwd=wt_path,
    )
    if not r.ok:
        _git_incomplete(f"git log -S for {symbol}", r, trail)
        return None
    lines = [line for line in r.stdout.splitlines() if line.strip()]
    return lines[0] if lines else ""


def _blob_at(
    cache: dict[str, str | None], wt_path: Path, base: str, path: str,
) -> str | None:
    """`<base>:<path>` contents, cached. None if the path is missing there."""
    if path not in cache:
        cache[path] = git.client.blob(base, path, cwd=wt_path)
    return cache[path]


def _skip_missing_path(
    cache: dict[str, bool | None],
    blob: str | None,
    wt_path: Path,
    base: str,
    path: str,
    trail: Trail | None,
) -> bool | None:
    """True when `path` never existed on `base`; None if that check failed.

    A missing blob is either a brand-new file (skip) or a deletion (keep).
    A present blob is never skipped here — the caller already handled
    "symbol still in the blob".
    """
    if blob is not None:
        return False
    if path not in cache:
        cache[path] = _path_existed_in_base(wt_path, base, path, trail)
    existed = cache[path]
    if existed is None:
        return None
    return not existed


def _find_removed_from_path(
    wt_path: Path,
    base: str,
    candidates: list[AddedSymbol],
    trail: Trail | None,
) -> _SuspectsResult:
    """Drop symbols still in `<base>:<path>`, brand-new files, and brand-new names.

    What remains used to live in this path on the base and is missing from the
    current blob — the only set worth a whole-tree grep.
    """
    blob_cache: dict[str, str | None] = {}
    existed_cache: dict[str, bool | None] = {}
    suspects: list[_RemovedCandidate] = []
    complete = True
    for symbol in candidates:
        blob = _blob_at(blob_cache, wt_path, base, symbol.path)
        if blob is not None and symbol.name in blob:
            continue
        skip = _skip_missing_path(
            existed_cache, blob, wt_path, base, symbol.path, trail,
        )
        if skip is None:
            complete = False
            continue
        if skip:
            continue
        removed_in = _last_touch_in_base(
            wt_path, base, symbol.name, symbol.path, trail,
        )
        if removed_in is None:
            complete = False
            continue
        if not removed_in:
            continue
        suspects.append(_RemovedCandidate(symbol, removed_in))
    return _SuspectsResult(suspects, complete)


def _single_absent(
    wt_path: Path, base: str, symbol: str, trail: Trail | None,
) -> _BaseAbsence:
    """Whether one name is absent from the whole base tree."""
    r = git.client.run(
        "grep", "-q", "-F", "-e", symbol, base, "--", cwd=wt_path,
    )
    if r.returncode == 0:
        return _BaseAbsence()
    if r.returncode == 1:
        return _BaseAbsence(absent=frozenset({symbol}))
    _git_incomplete(f"git grep for {symbol}", r, trail)
    return _BaseAbsence(complete=False)


def _absent_from_base(
    wt_path: Path, base: str, names: list[str], trail: Trail | None,
) -> _BaseAbsence:
    """Names proved absent from the base tree.

    Zero names costs nothing. One name uses `-q`. Several share one
    `-h -o -F` pass; unmatched names are confirmed with `-q -F` so an
    overlapping substring cannot silently drop a deletion or invent one.
    Two whole-tree greps is the bound when names do not overlap: the batch
    pass, then one confirmation. Overlapping substrings (or a binary hit
    that makes `-o` unusable) fall back to one `-q` grep per unmatched name.
    """
    if not names:
        return _BaseAbsence()
    if len(names) == 1:
        return _single_absent(wt_path, base, names[0], trail)

    args: list[str] = [
        "grep", "-h", "-o", "-F",
        "--no-line-number", "--no-column", "--no-color",
    ]
    for name in names:
        args.extend(["-e", name])
    args.extend([base, "--"])
    r = git.client.run(*args, cwd=wt_path)
    if r.returncode not in (0, 1):
        _git_incomplete("git grep for re-added symbols", r, trail)
        return _BaseAbsence(complete=False)
    if r.returncode == 1:
        return _BaseAbsence(absent=frozenset(names))

    present = set(r.stdout.splitlines())
    unmatched = [name for name in names if name not in present]
    if not unmatched:
        return _BaseAbsence()
    if len(unmatched) == 1:
        return _single_absent(wt_path, base, unmatched[0], trail)

    confirm: list[str] = ["grep", "-q", "-F"]
    for name in unmatched:
        confirm.extend(["-e", name])
    confirm.extend([base, "--"])
    cr = git.client.run(*confirm, cwd=wt_path)
    if cr.returncode not in (0, 1):
        _git_incomplete("git grep confirmation for re-added symbols", cr, trail)
        return _BaseAbsence(complete=False)
    if cr.returncode == 1:
        return _BaseAbsence(absent=frozenset(unmatched))

    absent: set[str] = set()
    complete = True
    for name in unmatched:
        one = _single_absent(wt_path, base, name, trail)
        if not one.complete:
            complete = False
            continue
        absent |= one.absent
    return _BaseAbsence(absent=frozenset(absent), complete=complete)


def _superseding_prs(repo: str, symbols: list[str]) -> list[SupersessionSignal]:
    """Merged PRs that mention a re-added symbol.

    The PR that removed it is the thing worth reading before working on this
    branch at all, and its title usually says so.
    """
    found = []
    for symbol in symbols[:_PREFLIGHT_SEARCH_LIMIT]:
        title = _merged_pr_mentioning(repo, symbol)
        if title:
            found.append(SupersessionSignal(
                SupersessionKind.SUPERSEDING_PR,
                f"a merged PR mentioning `{symbol}`: {title}",
            ))
    return found


def _merged_pr_mentioning(repo: str, symbol: str) -> str:
    """The first merged PR mentioning `symbol`, as `#N title`, or empty.

    A supersession signal is advisory — it tells a reader what to look at
    before starting, and every caller treats its absence as "nothing found".
    A search that outruns its bound therefore degrades to silence rather than
    raising through a preflight the reader only asked for a hint from.

    The search endpoints are metered under their own budget (30/min) rather
    than the hourly REST one, and they word an exhausted budget exactly as the
    hourly quota does. `gh.budget.resource_for` returns None here for that
    reason, so a throttle on this call is retried by nobody and latches
    nothing — it degrades to the same silence as any other failure.
    """
    r = gh.client.api(
        f"search/issues?q=repo:{repo}+{symbol}+is:merged",
        jq='.items[0] // empty | "#\\(.number) \\(.title)"',
    )
    return r.stdout.strip()


def detect(
    wt_path: Path, repo: str, base: str = "", trail: Trail | None = None,
) -> Verdict:
    """Run the cheap checks against the branch checked out at `wt_path`.

    `base` is accepted rather than always resolved so a caller that already
    knows the default branch does not pay for it twice; empty means resolve it
    here.
    """
    base = base or f"origin/{git.topology.default_branch(wt_path)}"
    signals: list[SupersessionSignal] = []
    complete = True

    skew = _rebase_skew_days(wt_path, base)
    if skew >= _REBASE_SKEW_DAYS:
        signals.append(SupersessionSignal(
            SupersessionKind.REBASE_SKEW,
            f"the first commit was written {skew} day(s) before it was committed "
            f"— this branch has been replayed onto a base that moved",
            holds=False,
        ))

    added = _branch_added_symbols(wt_path, base, trail)
    if added is None:
        complete = False
        added = []

    filtered = _find_removed_from_path(wt_path, base, added, trail)
    complete = complete and filtered.complete
    absence = _absent_from_base(
        wt_path, base, [c.symbol.name for c in filtered.suspects], trail,
    )
    complete = complete and absence.complete

    readded = []
    for candidate in filtered.suspects:
        if candidate.symbol.name not in absence.absent:
            continue
        readded.append(candidate.symbol.name)
        signals.append(SupersessionSignal(
            SupersessionKind.READDS_REMOVED_SYMBOL,
            f"`{candidate.symbol.name}` is added by this branch but absent "
            f"from {base}, which last touched it in {candidate.removed_in} "
            f"({candidate.symbol.path})",
        ))

    signals.extend(_superseding_prs(repo, readded))

    if trail and signals:
        trail.info("supersession_detect", f"{len(signals)} signal(s)",
                   data={"signals": [s.kind for s in signals]})
    return Verdict(
        signals=signals,
        head_sha=_rev(wt_path, "HEAD"),
        base_sha=_rev(wt_path, base),
        complete=complete,
    )


def detect_cached(
    wt_path: Path,
    repo: str,
    target_dir: Path | None,
    base: str = "",
    trail: Trail | None = None,
) -> Verdict:
    """`detect`, reusing a stored verdict computed against the same commits.

    The cost this avoids is the `gh api search/issues` call per re-added symbol.
    `pr` runs its delegates as separate subprocesses, so a process-global cache
    would never cross from `pr review` to `pr comments`; the state file is the
    only place a verdict survives between them.

    Incomplete verdicts are not stored: a timed-out grep must not become a
    hold the next command reuses.

    Two cases compute without storing, for the same reason from two directions:
    no `target_dir` at all (the caller has not resolved a run target), and a
    `target_dir` with no state file in it yet. Writing either would mean
    inventing a `PRIdentity` this module has no business deciding, and the
    command that owns the state writes it moments later anyway.
    """
    base = base or f"origin/{git.topology.default_branch(wt_path)}"
    head_sha, base_sha = _rev(wt_path, "HEAD"), _rev(wt_path, base)

    state = pr.state.load_state(target_dir) if target_dir else None
    if state and state.supersession.matches(head_sha, base_sha):
        if trail:
            trail.info("supersession_cache_hit", "reused cached verdict",
                       data={"head_sha": head_sha, "base_sha": base_sha})
        return Verdict(
            signals=list(state.supersession.signals),
            head_sha=head_sha,
            base_sha=base_sha,
        )

    verdict = detect(wt_path, repo, base, trail)

    if state and verdict.complete:
        pr.state.apply(state, pr.domains.SupersessionDomain(
            updated_at=pr.state.now_iso(),
            head_sha=verdict.head_sha,
            base_sha=verdict.base_sha,
            signals=list(verdict.signals),
        ))
        pr.state.save_state(target_dir, state)
    return verdict


def report(verdict: Verdict) -> None:
    """Print what the checks found.

    Every signal is printed with its kind, so the output says which check fired
    rather than leaving the operator to guess why the run went quiet. Shared by
    both callers because what was found does not depend on what is done about
    it.
    """
    if not verdict.signals:
        return
    core.log.warn("Supersession preflight — this branch may already be superseded:")
    for signal in verdict.signals:
        core.log.warn(f"  [{signal.kind}] {signal.detail}")
