"""What a `pr` subcommand needs of dispatch before its handler runs.

`Need` is the declaration; `review_need` is the one resolver that reads a mode
flag off an argv. `ticket_class` is derived from that Need plus whether the
argv runs an agent or a hook-on git-push — it does not live on `CommandSpec`.
This module does not import `cli.review_modes`; the modes mapping is an
argument, which is also what lets a test declare a table of its own.
"""

# doc-group: cli

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import core.run_lock
import pr.context
from otto_queue.model import EntryClass

NONE = pr.context.ContextDepth.NONE
LOCAL = pr.context.ContextDepth.LOCAL
REMOTE = pr.context.ContextDepth.REMOTE


@dataclass(frozen=True)
class Need:
    """What one command needs of dispatch before its handler runs.

    Four independent axes, declared rather than opted out of. Independent
    because they routinely disagree: `rebase` needs `gh` to name its PR but
    must not fetch (it does its own), and `gc` writes nothing to the remote yet
    still locks, because it deletes the directory other runs key on.

    * ``depth`` — how far ``pr.context`` resolves. LOCAL is git alone; REMOTE
      adds the ``gh`` calls that name the repo and the PR. LOCAL never learns a
      branch's PR number, even when one already exists — `resolve_local`'s
      `pr_number` is unconditionally None, so a caller reaching for LOCAL to
      skip a repo-naming `gh` call also loses PR-number discovery, silently.
    * ``update`` — whether to fetch and fast-forward the worktree
      (``update_to_remote``) before the handler runs.
    * ``locks`` — the run locks held for the whole dispatch, as ``core.run_lock``
      scopes: ``TARGET`` (this PR is being worked on), ``CHECKOUT`` (this
      working tree is being written to). ``NO_LOCK`` only for a command that neither writes
      ``state.json`` nor touches the worktree, so it is safe alongside another
      run. `cli.locks` takes them, and its docstring tables every command's.
    * ``worktree`` — whether dispatch may create a checkout of the requested
      branch. FIND never creates; CREATE will, from any checkout. Defaults to
      FIND so an undeclared command refuses rather than leaving a stray tree.
      CREATE is refused at any depth but REMOTE, at construction: LOCAL and
      NONE never fetch, and creating a worktree is a write that starts from the
      remote tip. Enforced here rather than in a registry check, so it covers
      every resolver output whatever flags produced it.
    """

    depth: pr.context.ContextDepth
    update: bool
    locks: frozenset[core.run_lock.LockScope]
    worktree: pr.context.WorktreeNeed = pr.context.WorktreeNeed.FIND

    def __post_init__(self) -> None:
        if (
            self.worktree is pr.context.WorktreeNeed.CREATE
            and self.depth is not pr.context.ContextDepth.REMOTE
        ):
            raise ValueError(
                f"CREATE is not valid at {self.depth.name}: only REMOTE "
                "resolves the remote tip a new worktree starts from"
            )
        # Frozen, so equality and hashing hold whatever set literal a caller wrote.
        object.__setattr__(self, "locks", frozenset(self.locks))

    @property
    def records_a_trail(self) -> bool:
        """Whether this invocation is one the audit trail is for.

        Resolving nothing and holding no lock is the shape of a query: it names
        no repo, PR, or branch to record the run against, and nothing it does
        is unsafe alongside another run, because it reads the state root and
        prints. There is no action to trace afterwards.

        The trail is otherwise unconditional, and this is the one hole in it
        because the listing is built to be polled. Two records a tick is more
        expensive than the query itself, and it lands in the file every
        `otto-log` query then has to read — see `trail.TRAIL_KEEP_MONTHS`,
        which bounds that file for the writers this does not cover. `pr batch`
        is that shape too, and keeps a trail of its own.
        """
        resolves_nothing = self.depth is pr.context.ContextDepth.NONE
        return bool(self.locks) or not resolves_nothing


# The lock sets commands declare. Named once so a declaration reads as one of a
# few shapes rather than as a set literal each time.
NO_LOCK = core.run_lock.NO_LOCK
TARGET_ONLY = frozenset({core.run_lock.TARGET})
TARGET_AND_CHECKOUT = frozenset({core.run_lock.TARGET, core.run_lock.CHECKOUT})

# What `pr review` needs with no mode flag: a review run, which reads the PR
# and holds its target for the whole thing. The tree it reviews in is the PR's
# own, set up later and locked by `core.run_lock.lock_checkout` once known. The
# fetch belongs to this one invocation — it is the only one whose subject is
# the branch's current state.
REVIEW_DEFAULT_NEED = Need(REMOTE, update=True, locks=TARGET_ONLY)

# What `pr review --self` needs: the same run against the local branch, which
# has no PR to name. Its subject is the working tree, so nothing it resolves
# comes from the network — the repo label it does need is the one
# `repo_identity_from_origin` reads off the git remote. That label is not
# byte-identical to what `gh repo view` would return: it folds case and drops
# the host (see `pr.target.RepoIdentity`), which is fine for what a self-review
# uses it for.
#
# LOCAL rather than REMOTE because a self-review is the pass that runs *before*
# a PR exists, routinely on a branch the remote has never seen. Spending a
# `gh` call to name a repo git already names made the pre-PR gate fail for
# reasons that have nothing to do with the branch: an exhausted GraphQL budget,
# an expired token, a plane. `resolve_at` still escalates to REMOTE if a `--pr`
# is passed, so `--self --pr` is not silently downgraded.
# It holds the checkout too: its subject is the working tree, and a `--fix`
# pass commits to it.
REVIEW_SELF_NEED = Need(LOCAL, update=True, locks=TARGET_AND_CHECKOUT)

# What `pr review --self --track` needs: file open findings from the branch's
# existing self-review record. It writes that record's `filed=` stamps, not
# the working tree, and must not fetch — a fast-forward would move HEAD off
# the SHA the ids were read from.
REVIEW_SELF_TRACK_NEED = Need(LOCAL, update=False, locks=TARGET_ONLY)

# What a mode flag needs unless it declares otherwise. Every mode acts on a
# review that already exists on disk, at the commit that review describes, so
# none of them may fast-forward the worktree out from under it: `--summary` and
# `--post` would report or publish a review of a commit the worktree no longer
# sits on, and `--recover` would move HEAD off the SHA it is about to pin a
# throwaway worktree back to. They still resolve the PR and hold the lock.
REVIEW_MODE_NEED = Need(REMOTE, update=False, locks=TARGET_ONLY)


@dataclass(frozen=True)
class ReviewMode:
    """One of `pr review`'s mutually-exclusive mode flags.

    The single declaration of what a mode is: the exclusivity check, the
    routing in `cmd_review`, the per-argv need resolver, and the
    `--schema-version` gate all read this table rather than each restating the
    set of flags.

    * ``handler`` — what runs locally, or None for a mode `review`
      handles. A `None` handler still belongs here: `--recover` collides with
      the others whoever ends up running it.
    * ``need`` — this mode's dispatch need. Defaults to what acting on an
      existing review takes; a mode that needs less says so.
    * ``schema_versions`` — the row-schema versions this mode can serve, empty
      for a mode with no versioned document to hand a caller.
    * ``help`` — one-line description of the mode, for generated CLI reference.
    * ``choices`` — non-empty when the mode takes a value.
    * ``modifies`` — a mode flag this one modifies when both are given, so it
      is dropped from the mode list and forwarded as an argument instead.
    """

    handler: Callable[..., int] | None = None
    need: Need = REVIEW_MODE_NEED
    schema_versions: tuple[int, ...] = ()
    help: str = ""
    choices: tuple[str, ...] = ()
    modifies: str = ""


def review_modes(argv: Sequence[str], modes: Mapping[str, ReviewMode]) -> list[str]:
    """The mode flags in *argv*, in *modes* order.

    The one place that reads a mode off an argv, so the exclusivity check, the
    routing, the need resolver, and the error that quotes the invocation back
    all agree about what was asked for.

    Tokens are read as ``token.split("=", 1)[0]`` up to ``--``, so
    ``--publish=approve`` is seen as ``--publish``.

    `--post` is a mode on its own — post the review already on disk as a
    draft — and a modifier beside `--fix` or `--track`, where it opens the
    publishing gate for what this run produces. Those are different requests,
    and only the first is a mode. Reading `--track --post` as one would route
    to the poster and never file the findings.

    A mode whose ``modifies`` flag is also present is dropped, so
    ``--post --publish E`` is the post mode with a modifier, not two modes.
    """
    names: list[str] = []
    for token in argv:
        if token == "--":
            break
        names.append(token.split("=", 1)[0])
    given = set(names)
    found = [flag for flag in modes if flag in given]
    found = [
        flag for flag in found
        if not (modes[flag].modifies and modes[flag].modifies in given)
    ]
    if has_flag(argv, "--fix") or has_flag(argv, "--track"):
        return [flag for flag in found if flag != "--post"]
    return found


def argv_without_mode(
    argv: Sequence[str], flag: str, mode: ReviewMode,
) -> list[str]:
    """argv as the mode handler receives it: the mode token stripped.

    A boolean mode drops every exact ``flag`` token. A valued mode keeps
    ``--flag VALUE`` and ``--flag=VALUE`` so the handler can parse the value;
    only a bare ``--flag`` with no value is removed.
    """
    if not mode.choices:
        return [a for a in argv if a != flag]
    out: list[str] = []
    tokens = list(argv)
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "--":
            out.extend(tokens[i:])
            break
        if token.startswith(f"{flag}="):
            out.append(token)
            i += 1
            continue
        if token == flag:
            i = _keep_valued_mode_flag(tokens, i, flag, out)
            continue
        out.append(token)
        i += 1
    return out


def _keep_valued_mode_flag(
    tokens: list[str], i: int, flag: str, out: list[str],
) -> int:
    """Keep ``--flag VALUE``; drop a bare ``--flag``. Returns the next index."""
    nxt = tokens[i + 1] if i + 1 < len(tokens) else None
    if nxt is not None and nxt != "--" and not nxt.startswith("-"):
        out.append(flag)
        out.append(nxt)
        return i + 2
    return i + 1


def has_flag(argv: Sequence[str], flag: str) -> bool:
    """Whether *argv* passes the long option *flag*, spelled any way argparse accepts.

    argparse takes ``--flag=value`` and any unambiguous prefix (``--dry`` for
    ``--dry-run``). A token that is a prefix of *flag* and still parses can
    only be *flag*: a prefix shared with another option is refused as
    ambiguous before anything runs. Stops at ``--``, after which every token
    is positional.
    """
    for token in argv:
        if token == "--":
            return False
        name = token.split("=", 1)[0]
        if len(name) > 2 and name.startswith("--") and flag.startswith(name):
            return True
    return False


def ci_need(argv: Sequence[str]) -> Need:
    """`ci`'s need: only `--fix` rebases and commits in the checkout.

    So only `--fix` holds the checkout lock, and only `--fix` may create a
    worktree; a read of CI status finds an existing checkout or runs treeless.
    """
    fix = has_flag(argv, "--fix")
    return Need(
        REMOTE, update=True,
        locks=TARGET_AND_CHECKOUT if fix else TARGET_ONLY,
        worktree=(
            pr.context.WorktreeNeed.CREATE if fix
            else pr.context.WorktreeNeed.FIND
        ),
    )


def comments_need(argv: Sequence[str]) -> Need:
    """`comments`' need: `--reply` and `--settle` write to GitHub alone and leave the tree free.

    CREATE only for `--fix` that is not also `--finish`: the fix pass commits
    to the branch, while `--finish` publishes what an earlier pass recorded.
    """
    github_only = has_flag(argv, "--reply") or has_flag(argv, "--settle")
    create = has_flag(argv, "--fix") and not has_flag(argv, "--finish")
    return Need(
        REMOTE, update=True,
        locks=TARGET_ONLY if github_only else TARGET_AND_CHECKOUT,
        worktree=(
            pr.context.WorktreeNeed.CREATE if create
            else pr.context.WorktreeNeed.FIND
        ),
    )


def rebase_need(argv: Sequence[str]) -> Need:
    """`rebase`'s need: target and checkout always; FIND for `--abort` and `--push-only`.

    Every rebase mode writes the checkout or its refs, so the lock scope does
    not vary. Only the worktree axis does: aborting or pushing acts on a
    rebase that already has a tree, so neither may create one.
    """
    find = has_flag(argv, "--abort") or has_flag(argv, "--push-only")
    return Need(
        REMOTE, update=False, locks=TARGET_AND_CHECKOUT,
        worktree=(
            pr.context.WorktreeNeed.FIND if find
            else pr.context.WorktreeNeed.CREATE
        ),
    )


def update_need(argv: Sequence[str]) -> Need:
    """`update`'s need: `--plan` is a read; otherwise target + checkout, CREATE.

    Fetch stays off: gather does its own `git fetch`, matching rebase.
    """
    if has_flag(argv, "--plan"):
        return Need(REMOTE, update=False, locks=NO_LOCK)
    return Need(
        REMOTE, update=False, locks=TARGET_AND_CHECKOUT,
        worktree=pr.context.WorktreeNeed.CREATE,
    )


def git_pushes(command: str, argv: Sequence[str]) -> bool:
    """Whether this argv performs a git push (hook or ``--no-verify``)."""
    if command == "push":
        return True
    if command == "rebase":
        return not has_flag(argv, "--abort") and not has_flag(argv, "--no-push")
    if command == "update":
        return not has_flag(argv, "--plan") and not has_flag(argv, "--no-push")
    if command == "create":
        return not has_flag(argv, "--dry-run")
    return False


def _strategy_is_merge(argv: Sequence[str]) -> bool:
    """Whether argv sets ``--strategy merge`` (value-taking, not a bare flag)."""
    for i, arg in enumerate(argv):
        if arg == "--strategy" and i + 1 < len(argv):
            return argv[i + 1] == "merge"
        if arg.startswith("--strategy="):
            return arg.split("=", 1)[1] == "merge"
    return False


def runs_agent(
    command: str, argv: Sequence[str],
    review_modes_table: Mapping[str, ReviewMode],
) -> bool:
    """Whether this argv runs a long coding agent."""
    if command == "fix" or has_flag(argv, "--fix"):
        return True
    if command == "update":
        if has_flag(argv, "--plan") or has_flag(argv, "--stop-on-conflict"):
            return False
        return not _strategy_is_merge(argv)
    if command != "review":
        return False
    found = review_modes(argv, review_modes_table)
    if found:
        return review_modes_table[found[0]].handler is None
    if has_flag(argv, "--self") and has_flag(argv, "--track"):
        return False
    return True


def ticket_class(
    need: Need, command: str, argv: Sequence[str],
    review_modes_table: Mapping[str, ReviewMode],
) -> EntryClass | None:
    """Queue class for this invocation, or None to run unqueued.

    No locks -> None. Agent/mixed commands (`pr review`, `--fix`, `pr create`,
    bare `pr rebase`, AI `pr update`) -> AGENT (inner git push / commit /
    verify acquire nested HEAVY tickets). Pure hook-on pushes (`pr push`,
    `pr rebase --push-only`, non-AI `pr update`) -> HEAVY. Other locked
    commands (including `--no-verify` pushes) -> LIGHT.
    """
    if not need.locks:
        return None
    if runs_agent(command, argv, review_modes_table):
        return EntryClass.AGENT
    if command == "create" and not has_flag(argv, "--dry-run"):
        return EntryClass.AGENT
    if (command == "rebase" and not has_flag(argv, "--abort")
            and not has_flag(argv, "--no-push") and not has_flag(argv, "--push-only")):
        return EntryClass.AGENT
    if git_pushes(command, argv) and not has_flag(argv, "--no-verify"):
        return EntryClass.HEAVY
    return EntryClass.LIGHT


def review_need(argv: Sequence[str], modes: Mapping[str, ReviewMode]) -> Need:
    """`review`'s need, which its mode flag decides.

    One of the commands that declare a callable rather than a constant. A mode
    flag means the subject is a review that already exists, and a bare `review`
    means the subject is the branch — which is the whole of why the fetch
    differs between them. Reading the declaration off the mode table is what
    keeps each mode off the paths it does not need structurally, rather than by
    an exemption someone has to remember.

    `--self` is not in that table: it selects the subject rather than acting on
    an existing review, and it composes with `--fix`, `--track` and `--post`,
    which a mode may not. It still lowers the depth, because a branch with no
    PR is the one subject `gh` cannot name.
    `--self --track` files from a record already on disk, so it does not fetch
    and does not hold the checkout. A mode `review` performs itself (one with
    no local handler — `--recover`) under `--self` writes the working tree, so
    it holds the checkout too.
    """
    found = review_modes(argv, modes)
    self_review = has_flag(argv, "--self")
    if found:
        mode = modes[found[0]]
        if self_review and mode.handler is None and mode.need.locks:
            return dataclasses.replace(
                mode.need, locks=mode.need.locks | {core.run_lock.CHECKOUT})
        return mode.need
    if self_review and has_flag(argv, "--track") and not has_flag(argv, "--fix"):
        return REVIEW_SELF_TRACK_NEED
    if self_review:
        return REVIEW_SELF_NEED
    return REVIEW_DEFAULT_NEED
