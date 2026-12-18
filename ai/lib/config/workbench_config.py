"""The workbench's typed configuration.

One file per scope, deep-merged and typed into ``WorkbenchConfig``. The
dataclasses here are the single definition: they type the runtime lookups, they
generate ``config.schema.json`` (``bin/local/generate-config-schema``), and
their ``Phase``-keyed maps make a phase a valid config key the moment it
becomes an enum member.

Three scopes, most specific first:

    project    ``.workbench.yml`` at the work-tree root — this checkout
    container  ``.workbench.yml`` beside a bare repo's worktrees — this repo
    global     ``config.yml`` under the config root — every repo

The container scope exists only in the bare-repo worktree layout, where every
checkout is a peer of the bare ``.git`` inside a container directory. It is the
scope for an answer that belongs to the repo but cannot be committed to it: a
worktree file has to be copied into each of the ~100 checkouts a monorepo
accumulates, is absent in whichever one ``wt switch -c`` cut this morning, and
is deleted with the worktree by ``wt remove``. A file at the container is
outside every checkout, so it needs no gitignore entry and survives all three.

Ordered by specificity, so the checkout in front of you outranks the repo and
the repo outranks the machine. A repo that is a plain clone has no container
and keeps exactly the two scopes it always had.

Those are layers 4 through 6 of the precedence chain, behind CLI flags and env
vars:

    CLI flag > WORKBENCH_AI_<PHASE>_* > WORKBENCH_AI_* > project > container > global

so nothing here overrides a value a caller passed or exported.

Bash reads through here too, rather than parsing the same files a second time:
``lib/config.sh``'s ``wb_config_get`` and the machine profile's registry table
both go out to ``otto-workbench config get``, which is ``lib/config_cli.py``
over ``config_status``. A partial reader in another language is what let the
machine profile call a repo's tracker ``unset`` while the SessionStart line in
the same session named it — so if a bash caller needs a config value, give it
that command rather than a third implementation of the scopes.

What the config *is* is here: the dataclasses, the files, the merge, and the
key surface a dotted key is judged against. How it is *shown* —
``config.schema.json``, the docs key reference, ``config status`` — is
``workbench_config_report``; how it is *changed* is ``workbench_config_write``.
Both of those import this one and neither is imported back, so the module every
Claude hook loads on every prompt carries nothing a reader does not need.
"""

# doc-group: platform

from __future__ import annotations

import dataclasses
import json
import os
import pwd
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import get_type_hints

import core.serde
import core.timeouts
import core.workbench_paths
from core.phases import Backend, Effort, Phase, Thinking

# `git_layout` is a workbench-wide module rather than an `ai/lib` one, because
# the permission mirror reads the same layout. In a checkout that is one
# directory up; in the otto-ai-tools tarball, which flattens both into one
# `lib/`, it is one directory up from this file too — not beside it — and the
# path below does not exist.
_WORKBENCH_LIB = Path(__file__).resolve().parent.parent.parent.parent / "lib"
if _WORKBENCH_LIB.is_dir() and str(_WORKBENCH_LIB) not in sys.path:
    sys.path.insert(0, str(_WORKBENCH_LIB))
from git_layout import container_dir  # noqa: E402

try:
    import yaml
except ImportError:
    yaml = None  # type: ignore[assignment]


CONFIG_NAME = "config.yml"
PROJECT_CONFIG_NAME = ".workbench.yml"

# What a reader calls each scope. Beside the filenames because they name the
# same files, and because ``config_scopes`` pairs them up. The container scope
# reuses ``PROJECT_CONFIG_NAME``: it is the same file in a directory one level
# out, so a copy moved up from a worktree keeps working.
GLOBAL_SCOPE = "global"
CONTAINER_SCOPE = "container"
PROJECT_SCOPE = "project"

# What a reader calls the answer when no file supplied one. Not a scope — it
# names no file and ``config_scopes`` never returns it — but every reader that
# reports where a value came from needs a word for the built-in default, and a
# caller parsing that report needs the same word the report prints.
DEFAULT_SCOPE = "default"


@dataclass(frozen=True)
class ScopeRule:
    """The scopes one key may be written at, and why the others are refused.

    Declared in a field's ``metadata`` so the rule sits on the field it governs:
    a mapping kept beside the dataclass would be a second listing of the keys,
    and a renamed field would leave its entry pointing at nothing with nothing
    to say so. ``typing.Annotated`` would be the other obvious home and does not
    work here — ``serde.classify`` reports an annotated hint as opaque, which
    would drop the field out of the schema, the docs table, and reconstruction.

    A field with no rule may be written anywhere, which is what every key did
    before this existed. Silence is the permissive answer on purpose: opting in
    cannot refuse a write that works today.

    ``reason`` is printed after the refusal and completes the sentence "this
    scope is wrong because …", so it says what goes wrong rather than repeating
    which scopes are allowed.
    """

    allowed: frozenset[str]
    reason: str

# Where the generated schema lives, repo-relative, and the raw URL that serves
# it. One spelling of the path: bin/local/generate-config-schema writes there,
# the modeline below points there, ``workbench_config_write`` reads it out of
# the installed checkout, and tests/workbench_config_test.py fails if they stop
# agreeing — so moving the file is a one-line change here.
# Pinned to main rather than a release tag: the config on a machine tracks
# whatever workbench is installed, and main is where the schema is regenerated.
SCHEMA_PATH = "config.schema.json"
REPO_RAW_URL = "https://raw.githubusercontent.com/otto-nation/otto-workbench/main"
SCHEMA_URL = f"{REPO_RAW_URL}/{SCHEMA_PATH}"
# The modeline a config file is born with, so an editor's YAML language server
# validates the file against that schema as the user hand-edits it.
# lib/constants.sh spells the same names for the files bash creates;
# tests/config.bats cross-validates every pair.
CONFIG_HEADER = f"# yaml-language-server: $schema={SCHEMA_URL}"

# The dotted keys written from outside this module. Spelled here rather than at
# the call site so a rename of the dataclass field and a rename of the key are
# the same edit; workbench_config_test.py resolves each one against
# WorkbenchConfig and fails on a key no field answers to.
REUSE_LEVEL_KEY = "reuse.level"
REUSE_DEFAULT_KEY = "reuse.default"
ISSUE_PROVIDER_KEY = "issues.provider"
ISSUE_TEAM_KEY = "issues.team"
ISSUE_LABELS_KEY = "issues.labels"
FIX_VERIFY_COMMAND_KEY = "fix.verify_command"
FIX_VERIFY_TIMEOUT_KEY = "fix.verify_timeout"
FIX_VERIFY_PROGRESS_INTERVAL_KEY = "fix.verify_progress_interval"
FIX_PLAN_STAGE_KEY = "fix.plan_stage"
WIKI_DIR_KEY = "wiki.dir"
WIKI_ROOT_KEY = "wiki.root"
WIKI_LINK_KEY = "wiki.link"
# Read from bash rather than written: git/steps.sh asks for this one through
# wb_config_get. lib/constants.sh spells the same string, and tests/config.bats
# cross-validates the pair.
GITHUB_SSH_443_KEY = "github.ssh_over_443"
# Which GitHub owners are ours, grouped. Read by gh.owners from the global file
# alone — see GitHubConfig.owners for why the merged config is never asked.
GITHUB_OWNERS_KEY = "github.owners"
GITHUB_BOT_LOGINS_KEY = "github.bot_logins"
REVIEW_ONCE_EXCEPT_KEY = "review.once_except"
# Read from bash rather than written: prune-caches asks for these through
# wb_config_get. lib/constants.sh spells the same strings, and tests/config.bats
# cross-validates every pair.
MAINTENANCE_PRUNE_GO_CACHE_KEY = "maintenance.prune.go_cache"
MAINTENANCE_PRUNE_GO_CACHE_GB_KEY = "maintenance.prune.go_cache_gb"
MAINTENANCE_PRUNE_MISE_KEY = "maintenance.prune.mise"
MAINTENANCE_PRUNE_DOCKER_KEY = "maintenance.prune.docker"
MAINTENANCE_DISK_PCT_KEY = "maintenance.disk_pct"
MAINTENANCE_AUTO_TASKS_DREAM_ENABLED_KEY = "maintenance.auto_tasks.dream.enabled"
MAINTENANCE_AUTO_TASKS_PROMOTE_ENABLED_KEY = "maintenance.auto_tasks.promote.enabled"
MAINTENANCE_AUTO_TASKS_RETRO_ENABLED_KEY = "maintenance.auto_tasks.retro.enabled"
MAINTENANCE_AUTO_TASKS_WIKI_CAPTURE_ENABLED_KEY = "maintenance.auto_tasks.wiki_capture.enabled"
# Read from bash by maintenance/bin/reap-hung; lib/constants.sh spells the same
# strings and tests/config.bats cross-validates every pair.
REAPER_ENABLED_KEY = "reaper.enabled"
REAPER_GRACE_S_KEY = "reaper.grace_s"
REAPER_MAX_MINUTES_LINT_KEY = "reaper.max_minutes.lint"
REAPER_MAX_MINUTES_GO_KEY = "reaper.max_minutes.go"
REAPER_MAX_MINUTES_GH_KEY = "reaper.max_minutes.gh"
REAPER_MAX_MINUTES_TASKS_KEY = "reaper.max_minutes.tasks"
DISK_PCT_MIN = 50
DISK_PCT_MAX = 99

# The label the workbench puts on an issue its automation files, and the
# default contents of ISSUE_LABELS_KEY. A value rather than a key: both
# trackers' creators name it and the issue-tracker skill documents it, so the default
# and the prose cannot drift apart.
FOLLOW_UP_LABEL = "follow-up"


class ConfigError(ValueError):
    """A config file exists but cannot be read as one.

    A ``ValueError`` subclass because that is what ``serde`` raises for the
    unusable value underneath, so a caller that already catches ``ValueError``
    keeps working.
    """


class ConfigKeyError(ConfigError):
    """A write named a key the config surface does not have.

    Its own type because a caller owes the two different things. A file that
    would not open costs the recording and nothing else; a key nothing reads
    costs the value itself, silently and in a file every repo on the machine
    shares. A caller that shrugs at the first has to report the second.
    """


class ConfigValueError(ConfigError):
    """A write named a real key and a value the field behind it cannot hold.

    The same cost as ``ConfigKeyError`` and for the same reason: ``serde``
    restores what it can and omits what it cannot, so a value of the wrong type
    is a key that reads back as its default with nothing said. Refusing at write
    time is the only place the caller still knows what it asked for.
    """


class ConfigScopeError(ConfigError):
    """A write named a real key and a file that must not hold it.

    Deliberately not a ``ConfigKeyError``: that one means the key is not real,
    and a caller seeing it points the user at the list of keys the config
    accepts. Here the key is real and the *destination* is wrong, so that hint
    would send someone looking for a spelling mistake they did not make.
    """


class ReuseLevel(StrEnum):
    """How hard the reuse ladder in ``general.md`` is enforced."""

    LITE = "lite"
    FULL = "full"
    ULTRA = "ultra"


class IssueProvider(StrEnum):
    """The issue tracker a review links findings to."""

    LINEAR = "linear"
    GITHUB = "github"
    JIRA = "jira"


class SquashPolicy(StrEnum):
    """Whether a rebase folds the branch into one commit before replaying it."""

    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"


@dataclass(frozen=True)
class PhaseOverride:
    """Per-phase settings, matching the two knobs the phase env keys expose.

    ``model`` takes what a ``models.*`` value takes, or a tier name to borrow
    another tier's model (``synthesis: {model: deep}``).
    """

    model: str | None = None
    thinking: Thinking | None = None


@dataclass(frozen=True)
class ModelBackupsConfig:
    """Ordered backup models per tier, each ``[provider/]model[:level]``.

    Raw strings only: parsing, duplicate and review-floor checks live in
    `agent.models.tier_chain`, which a config layer may not import. A tier's
    backups serve a run only after its primary (``models.<tier>``) fails with a
    provider-side error; unset or empty, the tier has no backup.
    """

    deep: list[str] = field(default_factory=list)
    standard: list[str] = field(default_factory=list)
    light: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ModelsConfig:
    """Which model each tier runs on: ``provider/model[:level]``, any provider.

    The one place a model is named. A phase declares a tier on its spec and
    reads its model from here, so moving every light phase to a cheaper model
    is one key. ``provider/`` names where the model is served — the part Pi
    reads as ``--provider`` and the Claude CLI does not take — and is left off
    for the backend's default provider. ``:level`` is a thinking level the
    tier runs at, one of ``Thinking``'s values; a suffix that is not one is part
    of the id (Bedrock ids end ``:0``). Unset, some families still fill a level
    (`agent.models.default_thinking`) so Auto, Pi's per-model thinking, and
    Claude Code effort agree without every machine writing the suffix.

    Unset, a tier names no model and its phases run on the backend's own
    default: there is no built-in model.

    ``session`` is what an interactive Claude Code or Pi session starts on — a
    tier name, or a model in the same grammar. The workbench writes it into each
    harness's settings at sync. Unset, each harness keeps its own default.
    ``auto`` routes instead: Claude Code runs ``opusplan`` (deep while planning,
    standard otherwise), and Pi runs ``workbench/auto``, which sends planning
    and investigation turns to deep, implementation to standard, compaction
    summaries to light, and a user turn that asks to dig deeper to deep for
    that turn only. Each Pi conversation pins to the vendor of its first
    completed reply and never routes across vendors mid-thread; when ``deep``
    and ``standard`` span vendors, a free-form opening prompt is classified
    once on ``light`` before turn 1 so planning sessions pin to ``deep``'s
    vendor, and ``/otto-handoff`` opens a fresh session on another vendor. A Pi ``subagent`` dispatch that names ``opus`` / ``grok`` /
    ``gemini`` (or a Superpowers tier word) is rewritten onto the matching key
    unless the user named that alias on this turn. Auto needs all three tiers
    set, each naming its provider.

    ``backups.<tier>`` lists models the Python agent pipeline (``pr``, ``review``,
    ``fix``) tries, in order, when the tier's primary fails with a provider-side
    error — quota, overload, 5xx or model not served. A backup follows the
    tier, not the phase: a phase that names a concrete model has none. A
    backup equal to the winning primary (a project overriding ``models.deep``
    to a model the global backups list) is dropped, and a review phase's
    backups are held to the same light-tier floor as its primary.
    """

    deep: str | None = None
    standard: str | None = None
    light: str | None = None
    session: str | None = None
    backups: ModelBackupsConfig = field(default_factory=ModelBackupsConfig)


@dataclass(frozen=True)
class ContextConfig:
    """How large a conversation may grow before it is compacted.

    ``compact_at`` is a token count, and a ceiling rather than a target: a model
    whose window is at or below it compacts where it always did, near the
    window. Above it, every turn resends the whole history, so a 1M-token
    window left to fill costs several times per request what the same work
    costs compacted at 200k — and several providers charge more again for the
    tokens past a breakpoint.

    The workbench applies it everywhere a conversation can grow:

    - Claude Code's ``autoCompactWindow``, written at sync, and ``--autocompact``
      on the pipeline's agent runs, which do not read user settings. The CLI
      takes 100k to 1M, so a value outside that runs at the nearer end.
    - Pi's ``compaction.modelOverrides``, written at sync for every model the
      catalogue lists with a wider window. Pi's pipeline runs read the same file.
    - The review prompt budget, which plans against the smaller of this and the
      model's window.

    Unset, each harness compacts at its own default. Unsetting it withdraws what
    an earlier sync wrote, where the value is still the one it wrote — a window
    chosen with ``/autocompact`` since then, or a reserve edited by hand, stays.

    Machine-wide only: both harnesses keep it in machine-wide settings, and Pi
    takes no per-run override, so a repo's value would be one the review budget
    planned against while Pi compacted somewhere else.
    """

    compact_at: int | None = field(
        default=None,
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "both harnesses keep it in machine-wide settings, and Pi takes no"
            " per-run override, so a repo's value would never reach Pi",
        )},
    )

    def __post_init__(self):
        # Checked here, where the file is read, rather than by each harness:
        # Pi refuses a reserve larger than the window, and a ceiling of zero
        # would compact after every turn.
        if self.compact_at is not None and self.compact_at <= 0:
            raise ValueError(f"context.compact_at must be a positive token count, not {self.compact_at}")


@dataclass(frozen=True)
class IssuesConfig:
    """Where a repo files its issues, and what it labels them with.

    Top-level rather than under ``review``: where a repo files issues is a
    fact about the repo, read by the SessionStart context line and by every
    rule in the ``issue-tracker`` skill, of which only two callers are reviews.

    Named for the issues rather than the tracker, because the section stopped
    being only about which tracker is in use when ``labels`` arrived. The
    field name is the YAML key, so the class name and the section are one
    edit.

    ``provider`` has no default on purpose. A repo that has never said
    anything about its tracker is unknown, not Linear — the callers that
    need one ask rather than guess, and the one that only enriches a
    review does without.

    ``labels`` is the opposite: every repo wants the issues its automation
    files to be findable as a class, so the default carries the label rather
    than waiting to be asked for. A repo that wants none says ``labels: []``.
    It declares what to apply, not what exists — whether a tracker holds a
    label is the tracker's answer, resolved when an issue is filed. Config
    that cached it would go stale the moment someone deleted the label, and
    both CLIs refuse to file at all against a label they cannot resolve.

    ``base_url`` is the tracker instance this repo files to, for the providers
    that have no single public one — a Jira tenant, a GitHub Enterprise host.
    Only the host belongs here: how a provider addresses one issue underneath
    it is fixed by the provider, so the path lives beside that provider's
    lookup in ``review/issue.py`` rather than being restated per repo. Empty
    means the provider's own default host, and a provider with no default
    builds no link at all.
    """

    provider: IssueProvider | None = None
    team: str = ""
    base_url: str = ""
    labels: list[str] = field(default_factory=lambda: [FOLLOW_UP_LABEL])


@dataclass(frozen=True)
class AgentConfig:
    """How this machine sizes an agent invocation.

    ``thinking`` is the file form of WORKBENCH_AI_THINKING; ``phases`` is the
    file form of the per-phase keys ``Phase.model_env_key`` derives. A phase
    entry beats the section-level value, matching how a phase env key beats the
    global one. Which model a phase runs is ``models.*``, by the phase's tier;
    the provider is part of that model's reference.

    Top-level rather than under ``review``: a phase is any agent invocation the
    workbench sizes, and the review pipeline is one domain of them. Which model
    a fix pass runs is not a review setting just because reviews were the first
    caller to have one.

    ``backend`` is the file form of AI_BACKEND, and like ``issues.provider`` it
    has no default. A machine that has never said which CLI serves its AI calls
    is unknown, not Claude: both are installable, both are plausible, and a
    silent pick sends every review to whichever one the default named — with
    different flags, different auth, and no error to say so. The callers that
    need one ask for it and fail when it is absent.

    ``pi_extensions`` lists extension files, relative to the repo's
    default-branch worktree (or absolute paths), that every Pi spawn in that
    repo loads with ``--extension``. A Pi agent runs with project trust refused,
    so a repo's own ``.pi/`` never loads; this is how a model provider that only
    the repo registers (one the ``models.*`` tiers name) still reaches the run,
    including when reviewing an older or untrusted PR worktree. A listed file
    that does not exist is an error, not a skipped entry. Unset, no extension is
    added.

    The scope rule holds on read as well as write: the list is read from the
    container file alone (``agent.pi_binary.provider_extension_args``), so a
    value in a repo's own ``.workbench.yml`` or the global file is ignored,
    not merged in.
    """

    backend: Backend | None = None
    thinking: Thinking | None = None
    phases: dict[Phase, PhaseOverride] = field(default_factory=dict)
    pi_extensions: list[str] = field(
        default_factory=list,
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE}),
            "it names code the agent loads, so a repo's own .workbench.yml, read by"
            " everyone who clones it, must not supply it, and a machine-wide value"
            " would name a path most repos do not have",
        )},
    )


@dataclass(frozen=True)
class ReviewConfig:
    """Review pipeline settings.

    ``effort`` selects a depth preset that skips phases, moves thresholds, and
    scales every phase's turn and dollar budget. ``self_effort`` is the same
    enum but only for a self-review's single-vs-multi thresholds — phase skips
    still follow ``effort``, so disprove stays on. Unset, a self-review uses
    low's thresholds without taking low's skips.

    ``archive_keep`` is how many earlier runs of one review its ``archives/``
    directory keeps; `pr review --list` reports each kept run as that review's
    history.

    ``once_except`` is the GitHub owners that still require a covering
    self-review SHA before ``pr create --skip-review`` (and before ``pr batch``
    treats a stale review as done). Everywhere else, one self-review per PR is
    enough: a later ``--skip-review`` proceeds even when HEAD has moved. Default
    ``usemaximum``. Global only: a repo must not opt itself in or out.
    """

    effort: Effort | None = None
    self_effort: Effort | None = None
    archive_keep: int = 3
    once_except: list[str] = field(
        default_factory=lambda: ["usemaximum"],
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "it decides which GitHub owners still require a covering self-review,"
            " and a repo's .workbench.yml is read by everyone who clones it",
        )},
    )

    def __post_init__(self):
        # Checked where the file is read: zero would delete every archived run
        # on the next re-review, and a negative slice keeps a surprising subset.
        if self.archive_keep < 1:
            raise ValueError(f"review.archive_keep must be at least 1, not {self.archive_keep}")
        # Lazy: github_owners imports ConfigValueError from this module.
        from config.github_owners import parse_owner
        for spec in self.once_except:
            parse_owner(spec)


@dataclass(frozen=True)
class ReuseConfig:
    """``level`` is the active pick; ``None`` means fall back to ``default``."""

    level: ReuseLevel | None = None
    default: ReuseLevel = ReuseLevel.FULL


@dataclass(frozen=True)
class GitHubConfig:
    """How this machine reaches GitHub, and which instance a repo lives on.

    ``ssh_over_443`` moves git's SSH traffic to ``ssh.github.com:443``, the
    endpoint GitHub publishes for networks that block or throttle outbound
    TCP/22. Same service, same host keys, one more hop through their edge — so
    it is off by default and turned on per machine, not per repo.

    ``host`` names the GitHub instance this repo is served by, and is the only
    thing that puts a forge into a target key. Declared rather than parsed,
    because which instance a checkout belongs to is not recoverable from the
    remote URL: the host is a *spelling*, and one repo is routinely spelled
    several ways — an ssh alias, a mirror, an ``insteadOf`` rewrite — every one
    of which must reach one key. See ``pr.target._key_host``.

    ``owners`` names the GitHub owners that are ours, grouped — ``personal``,
    ``work``, any name — each an ``OWNER`` on github.com or a ``HOST/OWNER`` on
    an Enterprise instance. Every GitHub write an agent or the workbench makes
    is checked against it (``gh.owners``), and an empty map refuses them all.
    Global scope on write *and* on read: a repo's ``.workbench.yml`` is read by
    everyone who clones it, so a cloned upstream repo could otherwise declare
    itself ours. ``gh.owners.OwnerMap.load`` therefore reads the global file
    directly; the value this field carries after ``load_config`` merges the
    scopes is for display and is never consulted for the decision.

    ``bot_logins`` names User-account bots GraphQL still types as ``User``.
    Global only: standup inventories an org from no repo in particular, and a
    cloned ``.workbench.yml`` must not be able to silence human reviewers.
    """

    ssh_over_443: bool = field(
        default=False,
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "it describes the network this machine is on, never the repo, and a"
            " repo's .workbench.yml is read by everyone who clones it",
        )},
    )

    host: str = field(
        default="",
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE, PROJECT_SCOPE}),
            "it describes which GitHub instance this repo is served by, which is"
            " a fact about the repo rather than the machine — a machine-wide"
            " value would key every other repo on this instance too",
        )},
    )

    owners: dict[str, list[str]] = field(
        default_factory=dict,
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "it decides which repositories an agent may post to, and a repo's"
            " .workbench.yml is read by everyone who clones it — an upstream"
            " clone could otherwise declare itself ours",
        )},
    )

    bot_logins: list[str] = field(
        default_factory=list,
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "standup inventories PRs across an org from no repo in particular,"
            " and a repo's .workbench.yml is read by everyone who clones it —"
            " an upstream clone could otherwise silence human reviewers",
        )},
    )


@dataclass(frozen=True)
class FixConfig:
    """What a fix pass runs against its own work before it commits it.

    ``verify_command`` is argv — split with ``shlex``, run from the worktree
    root with no shell — and exit 0 is the only green. It is the repo naming
    its own checks because ``fix.engine`` drives several repos and the test
    selector this one uses exists in none of the others; a runner hardcoded in
    the engine would be a definition of green invented for repos that already
    have one. Empty is not "run nothing" as a default anybody chose: it is a
    repo that has not said, and `fix.suite` reports it as such rather than
    letting an unchecked pass read like a clean one.

    ``verify_timeout`` is seconds for the declared checks and the baseline
    re-run together. A timeout is not a failure of the code — a pass whose
    checks time out records that they timed out after N seconds, and leaves
    its claims where the verify gate put them. The baseline re-run is given
    whatever of the budget remains after the checks; at zero or less it is
    skipped and a red verdict stays red.

    ``verify_progress_interval`` is seconds between heartbeat lines while those
    checks run. ``<= 0`` disables the heartbeat. Both the pass run and the
    remaining-budget baseline re-run get the same interval.

    ``plan_stage`` is the one switch for every staged fix pass: ``pr comments
    --fix`` (plan/implement/escalate), ``pr ci --fix`` and the pre-push repair
    in ``pr update --fix`` (plan/implement).
    True (the default) is the staged pass, including routing high-complexity
    valid suggestions through the plan; false is each command's single-agent
    path. Allowed at every scope: it is an operator cost preference, not a fact
    about one checkout.

    Scoped to the repo. The command names paths inside one checkout, so a
    machine-wide value would point every other repo at a script it does not
    have — and the timeout belongs beside the command it bounds, since what is
    generous for one repo's selected tests is a guillotine for another's.
    """

    verify_command: str = field(
        default="",
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE, PROJECT_SCOPE}),
            "it names a command inside one repo's checkout, which a machine-wide"
            " value would point every other repo at",
        )},
    )
    verify_timeout: int = field(
        default=900,
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE, PROJECT_SCOPE}),
            "it bounds this repo's own checks, and the budget that is generous"
            " for one repo's selected tests cuts another's off mid-run",
        )},
    )
    verify_progress_interval: int = field(
        default=60,
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE, PROJECT_SCOPE}),
            "it paces heartbeats for this repo's own checks, beside the timeout"
            " it reports against",
        )},
    )
    plan_stage: bool = True


class NestingScope(StrEnum):
    """How much of a touched file a nesting check holds a change to."""

    DIFF = "diff"
    FILE = "file"


@dataclass(frozen=True)
class LintConfig:
    """How this repo's lint policy reaches the files a change touches.

    ``nesting_scope`` is ``diff`` or ``file``. ``diff`` blocks only nesting
    violations on lines the change added; a pre-existing violation elsewhere in
    a touched file is not pulled into the change. ``file`` holds every touched
    file to the limit, which is the right reading only for a repo that has
    adopted a nesting policy and keeps its files under it.

    The default is ``diff``, so a repo that declares nothing is never charged a
    cleanup of whole files it merely touched. A repo that enforces nesting over
    whole files declares ``file``, and this one does.

    Scoped to the repo: whether a repo keeps its files under the limit is a fact
    about that repo, and a machine-wide value would apply one repo's policy to
    every other.
    """

    nesting_scope: NestingScope = field(
        default=NestingScope.DIFF,
        metadata={"scope": ScopeRule(
            frozenset({CONTAINER_SCOPE, PROJECT_SCOPE}),
            "whether files are kept under the nesting limit is a fact about one"
            " repo, and a machine-wide value would apply that repo's policy to"
            " every other",
        )},
    )


@dataclass(frozen=True)
class WikiConfig:
    """Where this machine, and this repo, keep compiled knowledge bases.

    Two placements, both first-class. ``dir`` is the in-tree one: a base
    committed with the repo and shared with whoever clones it. ``root`` is the
    machine-level vault: a base private to this machine, outside every repo, so
    it survives ``wt remove`` and reads the same from every worktree.

    ``dir`` is a directory name, resolved relative to each level the search
    walks, not a path: the point of the walk is that a session anywhere under
    the repo finds the same base, and an absolute path would fix it to one
    starting directory.

    Configuration rather than detection because the name is the only part that
    cannot be discovered. ``SCHEMA.md`` alongside ``articles/`` and ``raw/``
    identifies the directory once found, so a repo keeping its base under
    ``docs/knowledge`` needs to say so exactly once, and every harness reads the
    same answer.

    ``root`` is the vault directory itself, holding one ``<org>/<repo>/`` folder
    per repo. Empty means this machine has no vault, not "the default vault
    path" — a default here would make every ``wiki init`` pick the private
    placement silently, and which of the two a base gets is the one thing about
    it that cannot be inferred.

    An absolute path rather than a name re-derived from the data root on every
    read: a vault of authored content must not move because someone set
    ``XDG_DATA_HOME``. The data root supplies the default when ``wiki init``
    writes this key, and the key is the only answer afterwards.

    ``root`` is writable at global scope only, and that is enforced rather than
    left to convention: an absolute path on one machine means nothing on any
    other, and a repo's ``.workbench.yml`` is read by everyone who clones it.

    ``link`` asks for a symlink from the repo to its vault base, so ``cd wiki``
    and an editor's file tree reach it. Browsing only — nothing resolves through
    it, and a broken one costs nothing, which is what keeps it an affordance
    rather than a second way to find a base. It is placed beside a bare repo's
    worktrees rather than inside one: a per-worktree link needs a ``.gitignore``
    entry in every repo, ``wt remove`` strands it, and committing one stores an
    absolute machine-specific path as the blob.
    """

    dir: str = "wiki"
    link: bool = False
    root: str = field(
        default="",
        metadata={"scope": ScopeRule(
            frozenset({GLOBAL_SCOPE}),
            "it is an absolute path on this machine, which means nothing on any"
            " other, and a repo's .workbench.yml is read by everyone who clones it",
        )},
    )


@dataclass(frozen=True)
class RebaseConfig:
    """How a rebase rebuilds this repo's generated files, and whether it squashes.

    The preferred owner of which command rebuilds a generated file is the
    ``regenerate=<command>`` attribute in ``.gitattributes``, next to
    ``linguist-generated=true``. ``git check-attr regenerate`` is how the rebase
    reads it.

    ``regenerate`` is the fallback for repos that have not set that attribute.
    Each entry is one command line, run from the repo root in order. A list
    because a repo's generators are not always reachable from one task:
    a top-level ``generate`` that excludes i18n needs both named, and a repo
    that has to run them in sequence cannot say so with a single string.

    Empty means fall back to the conventional ``generate`` task, which is right
    for most repos and wrong only where that task is incomplete. A file that
    carries the attribute is rebuilt with that command regardless of this list.

    ``squash`` is whether the rebase folds the branch into one commit before
    replaying it: ``auto`` when the repo is squash-only and a file will
    conflict more than once, ``always``, or ``never``. The default is ``auto``.
    """

    regenerate: list[str] = field(default_factory=list)
    squash: SquashPolicy = SquashPolicy.AUTO


_MACHINE_ONLY = ScopeRule(
    frozenset({GLOBAL_SCOPE}),
    "maintenance runs once per machine on its timer, from no repo in particular,"
    " so a repo's value would never be the one it read",
)

_BATCH_WATCH_MACHINE_ONLY = ScopeRule(
    frozenset({GLOBAL_SCOPE}),
    "watch runs once per machine on its timer, from no repo in particular,"
    " so a repo's value would never be the one it read",
)


@dataclass(frozen=True)
class BatchConfig:
    """How `pr batch` sizes a run on this host.

    `pool_max` caps whatever a caller asks for (`--pool`). `mem_reserve`,
    `cpu_pressure_max`, and `mem_pressure_max` feed otto-queue admission for
    heavy tickets. `pool_default` is accepted but ignored: batch no longer
    admits steps against a machine-wide pool.
    `watch` / `watch_interval` / `watch_checkouts` are the machine timer for
    `pr batch watch`: one or more checkouts, each a GitHub repo to poll.
    """

    pool_max: int = 2
    # Deprecated and ignored. Kept so existing config.yml values still load.
    pool_default: int = 1
    mem_reserve: str = "2G"
    cpu_pressure_max: float = 30.0
    mem_pressure_max: float = 5.0
    watch: bool = field(default=False, metadata={"scope": _BATCH_WATCH_MACHINE_ONLY})
    watch_interval: int = field(default=300, metadata={"scope": _BATCH_WATCH_MACHINE_ONLY})
    watch_checkouts: list[str] = field(
        default_factory=list, metadata={"scope": _BATCH_WATCH_MACHINE_ONLY})

    def __post_init__(self):
        if self.watch_interval < 1:
            raise ValueError(
                f"batch.watch_interval must be 1 or more, not {self.watch_interval}")


@dataclass(frozen=True)
class MaintenancePruneConfig:
    """Which caches the machine-wide maintenance cleanup may prune.

    ``go_cache`` runs ``go clean -cache`` when the Go cache exceeds
    ``go_cache_gb`` gigabytes (0 means clean whenever the cache is non-empty).
    ``mise`` runs ``mise prune --yes``. ``docker`` runs ``docker image prune``
    against a daemon socket the invoking user owns — never the root-owned
    system socket, never volumes or containers, never via sudo.

    Disk pressure overrides every switch: Go runs at threshold 0, and mise and
    Docker run even when off. Docker still only ever touches a socket the user
    owns; pressure does not lift that.
    """

    go_cache: bool = field(default=True, metadata={"scope": _MACHINE_ONLY})
    go_cache_gb: int = field(default=15, metadata={"scope": _MACHINE_ONLY})
    mise: bool = field(default=False, metadata={"scope": _MACHINE_ONLY})
    docker: bool = field(default=False, metadata={"scope": _MACHINE_ONLY})

    def __post_init__(self):
        if self.go_cache_gb < 0:
            raise ValueError(f"maintenance.prune.go_cache_gb must be 0 or more, not {self.go_cache_gb}")


@dataclass(frozen=True)
class AutoTaskConfig:
    """Whether this named auto-task may spawn.

    Missing means enabled. Cadence stays in the skill and its ``should-*.sh``
    gate; this flag is only on or off. Machine-wide: the timer and the Stop
    hook both read it, from no repo in particular.
    """

    enabled: bool = field(default=True, metadata={"scope": _MACHINE_ONLY})


@dataclass(frozen=True)
class MaintenanceAutoTasksConfig:
    """On/off for the four auto-tasks the timer and the Stop hook share.

    Keys are the skill names with hyphens as underscores (``wiki_capture``
    for wiki-capture). A skill not listed here is not an auto-task.
    """

    dream: AutoTaskConfig = field(default_factory=AutoTaskConfig)
    promote: AutoTaskConfig = field(default_factory=AutoTaskConfig)
    retro: AutoTaskConfig = field(default_factory=AutoTaskConfig)
    wiki_capture: AutoTaskConfig = field(default_factory=AutoTaskConfig)


@dataclass(frozen=True)
class MaintenanceConfig:
    """Machine-wide cache cleanup, auto-task on/off, and disk-pressure.

    ``disk_pct`` is the home-filesystem used-percent at which prune-caches
    enters pressure mode. Maintenance runs once per machine on its timer,
    from no repo in particular.
    """

    prune: MaintenancePruneConfig = field(default_factory=MaintenancePruneConfig)
    auto_tasks: MaintenanceAutoTasksConfig = field(default_factory=MaintenanceAutoTasksConfig)
    disk_pct: int = field(default=85, metadata={"scope": _MACHINE_ONLY})

    def __post_init__(self):
        if self.disk_pct < DISK_PCT_MIN or self.disk_pct > DISK_PCT_MAX:
            raise ValueError(f"maintenance.disk_pct must be {DISK_PCT_MIN} to {DISK_PCT_MAX}, not {self.disk_pct}")


_REAPER_MACHINE_ONLY = ScopeRule(
    frozenset({GLOBAL_SCOPE}),
    "the reaper runs once per machine on its timer, from no repo in particular,"
    " so a repo's value would never be the one it read",
)

_QUEUE_MACHINE_ONLY = ScopeRule(
    frozenset({GLOBAL_SCOPE}),
    "the queue guard decides per machine which repos are admitted,"
    " so a repo cannot opt itself in or out",
)

_QUEUE_LIMITS_MACHINE_ONLY = ScopeRule(
    frozenset({GLOBAL_SCOPE}),
    "queue concurrency caps match this machine's CPU and memory budget,"
    " so a repo cannot raise or lower them",
)

REAPER_GRACE_MIN = 5
REAPER_GRACE_MAX = 300


@dataclass(frozen=True)
class ReaperMaxMinutesConfig:
    """How long a process may run before the reaper terminates it.

    One field per command family the reaper knows: ``lint`` (golangci-lint),
    ``go`` (go test, vet and build), ``gh`` and ``tasks`` (including
    ``python -m tasks`` runners). Each is a whole number of minutes, 1 or more.
    """

    lint: int = field(default=30, metadata={"scope": _REAPER_MACHINE_ONLY})
    go: int = field(default=30, metadata={"scope": _REAPER_MACHINE_ONLY})
    gh: int = field(default=10, metadata={"scope": _REAPER_MACHINE_ONLY})
    tasks: int = field(default=45, metadata={"scope": _REAPER_MACHINE_ONLY})

    def __post_init__(self):
        for name in ("lint", "go", "gh", "tasks"):
            value = getattr(self, name)
            if value < 1:
                raise ValueError(f"reaper.max_minutes.{name} must be 1 or more, not {value}")


@dataclass(frozen=True)
class ReaperConfig:
    """Machine-wide termination of hung heavy processes.

    ``enabled`` turns the timer's work on or off. ``grace_s`` is the wait
    between SIGTERM and SIGKILL. Git writes are never reaped whatever is set
    here, because SIGKILL strands their lock files.
    """

    enabled: bool = field(default=True, metadata={"scope": _REAPER_MACHINE_ONLY})
    grace_s: int = field(default=30, metadata={"scope": _REAPER_MACHINE_ONLY})
    max_minutes: ReaperMaxMinutesConfig = field(default_factory=ReaperMaxMinutesConfig)

    def __post_init__(self):
        if self.grace_s < REAPER_GRACE_MIN or self.grace_s > REAPER_GRACE_MAX:
            raise ValueError(f"reaper.grace_s must be {REAPER_GRACE_MIN} to {REAPER_GRACE_MAX}, not {self.grace_s}")


@dataclass(frozen=True)
class QueueConfig:
    """Queue guard repo list and per-class concurrency caps.

    ``heavy_repos`` lists repository names (the checkout's container or
    toplevel directory name). Empty means the guard is inert.
    ``heavy_max`` and ``agent_max`` override the platform concurrency
    defaults for ``heavy`` and ``agent`` queue classes (1 or more).
    ``stuck_holder_minutes`` is how long a running entry's process tree may use
    no CPU and start or end no process before the queue calls it a stuck
    holder (1 or more); `otto-queue cancel --stuck` stops those.
    """

    heavy_repos: list[str] = field(default_factory=list, metadata={"scope": _QUEUE_MACHINE_ONLY})
    heavy_max: int | None = field(default=None, metadata={"scope": _QUEUE_LIMITS_MACHINE_ONLY})
    agent_max: int | None = field(default=None, metadata={"scope": _QUEUE_LIMITS_MACHINE_ONLY})
    stuck_holder_minutes: int = field(default=30, metadata={"scope": _QUEUE_LIMITS_MACHINE_ONLY})

    def __post_init__(self):
        if self.stuck_holder_minutes < 1:
            raise ValueError(f"queue.stuck_holder_minutes must be 1 or more, not {self.stuck_holder_minutes}")
        for name in ("heavy_max", "agent_max"):
            value = getattr(self, name)
            if value is not None and value < 1:
                raise ValueError(f"queue.{name} must be 1 or more, not {value}")


@dataclass(frozen=True)
class WorkbenchConfig:
    reuse: ReuseConfig = field(default_factory=ReuseConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    models: ModelsConfig = field(default_factory=ModelsConfig)
    context: ContextConfig = field(default_factory=ContextConfig)
    review: ReviewConfig = field(default_factory=ReviewConfig)
    issues: IssuesConfig = field(default_factory=IssuesConfig)
    github: GitHubConfig = field(default_factory=GitHubConfig)
    rebase: RebaseConfig = field(default_factory=RebaseConfig)
    fix: FixConfig = field(default_factory=FixConfig)
    lint: LintConfig = field(default_factory=LintConfig)
    wiki: WikiConfig = field(default_factory=WikiConfig)
    batch: BatchConfig = field(default_factory=BatchConfig)
    maintenance: MaintenanceConfig = field(default_factory=MaintenanceConfig)
    reaper: ReaperConfig = field(default_factory=ReaperConfig)
    queue: QueueConfig = field(default_factory=QueueConfig)


def global_config_path() -> Path:
    return core.workbench_paths.config_dir() / CONFIG_NAME


def project_config_path(project_root: Path | str) -> Path:
    return Path(project_root) / PROJECT_CONFIG_NAME


def container_config_path(project_root: Path | str) -> Path | None:
    """The config file above a bare repo's worktrees, or ``None`` for a clone.

    ``git_layout.container_dir`` decides whether there is one, so this scope
    appears exactly where the permission mirror already writes and nowhere
    else. A plain clone, a linked worktree of one, and a directory in no repo
    at all each answer ``None``, which is what keeps a repo outside the layout
    on the two scopes it has always had.

    Shells out to git, so a caller in a loop should hold on to the answer.
    Nothing loops today: the scope list is built once per ``load_config``, and
    the hooks that run on every prompt load the global scope alone. A writer
    resolving the root twice — once to decide the scope, once inside
    ``set_container_value`` — pays two more ``rev-parse`` reads at a prompt a
    person is standing at, which is the price of the refusal living in one
    place instead of at each call site.
    """
    container = container_dir(str(project_root))
    return None if container is None else Path(container) / PROJECT_CONFIG_NAME


def read_yaml(path: Path) -> dict:
    """One YAML file as a plain dict, or ``{}`` when there is no file.

    PyYAML when it is installed, ``yq`` otherwise. PyYAML is not a declared
    dependency of this repo (``review.grouping`` treats it the same way),
    and ``yq`` already is one — ``lib/state.sh`` cannot work without it — so
    between them there is always a reader.
    """
    if not path.is_file():
        return {}
    try:
        raw = _parse_yaml(path)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # SubprocessError covers a yq that hangs past the timeout: every way
        # this module can fail to read a file has to arrive as ConfigError, or
        # load_config_or_default's fallback does not cover it.
        raise ConfigError(f"{path} is not readable YAML: {exc}") from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must hold a mapping, got {type(raw).__name__}")
    return raw


def _account_home() -> str:
    """The user's home from the password database; $HOME only when there is no entry."""
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return os.environ.get("HOME", "")


def run_yq(args, *, input_text=None, extra_env=None) -> subprocess.CompletedProcess:
    """``yq ARGS``, bounded by ``core.timeouts.LOCAL``, with HOME pinned to the account home.

    A yq installed as a version-manager shim resolves itself from HOME and the
    directories above cwd; a caller that points HOME elsewhere — every test
    isolating ``~`` — would turn the shim's global config into an untrusted
    project config.
    """
    env = {**os.environ, **(extra_env or {}), "HOME": _account_home()}
    return subprocess.run(
        ["yq", *args], input=input_text, capture_output=True, text=True,
        timeout=core.timeouts.LOCAL, env=env,
    )


def _parse_yaml(path: Path):
    if yaml is not None:
        try:
            return yaml.safe_load(path.read_text())
        except yaml.YAMLError as exc:
            raise ValueError(str(exc)) from exc
    if not shutil.which("yq"):
        raise ValueError("neither PyYAML nor yq is available to read YAML")
    result = run_yq(["-o=json", ".", str(path)])
    if result.returncode != 0:
        raise ValueError(result.stderr.strip() or "yq failed")
    return json.loads(result.stdout or "null")


def yaml_dump(data: dict) -> str:
    """A plain mapping as YAML text, for the files this module writes."""
    if yaml is not None:
        return yaml.safe_dump(data, sort_keys=False)
    if not shutil.which("yq"):
        raise ConfigError("neither PyYAML nor yq is available to write YAML")
    try:
        result = run_yq(["-P", "."], input_text=json.dumps(data))
    except subprocess.SubprocessError as exc:
        raise ConfigError(f"could not render YAML: {exc}") from exc
    if result.returncode != 0:
        raise ConfigError(f"could not render YAML: {result.stderr.strip()}")
    return result.stdout


def deep_merge(base: dict, over: dict) -> dict:
    """``over`` on top of ``base``, recursing into mappings.

    Recursive rather than a top-level update so a project file that sets one
    key under ``review`` keeps the rest of the global ``review`` section. A
    non-mapping value replaces whatever it lands on, including a mapping —
    there is no sensible merge of a scalar into a section.

    Published because ``config_status`` merges the same scopes a second time,
    to record which file answered for each key as it goes. Two merges with one
    rule between them, rather than a report that can disagree with the loader
    about what the config resolves to.
    """
    merged = dict(base)
    for key, value in over.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


@dataclass(frozen=True)
class ConfigScope:
    """One file the merge reads, and the name a reader knows it by."""

    name: str
    path: Path

    @property
    def exists(self) -> bool:
        return self.path.is_file()


def config_scopes(project_root: Path | str | None = None) -> list[ConfigScope]:
    """Every file the config is merged from, lowest precedence first.

    Merge order rather than precedence order, because that is the order the
    loader applies them in and this is what it iterates. A reader wants the
    reverse, so ``config_status`` flips it once on the way out.

    The one owner of which files there are. ``load_config`` merges these and
    ``config_status`` reports on them, so a scope cannot be added to the merge
    without appearing in the report that explains where a value came from.

    The container sits between the two older scopes: it speaks for one repo
    where the global file speaks for every repo, and the checkout in front of
    you speaks for itself. A repo outside the bare-repo layout has no container
    and contributes no third scope, rather than a scope naming a file that
    could never exist.
    """
    scopes = [ConfigScope(GLOBAL_SCOPE, global_config_path())]
    if project_root is None:
        return scopes
    container = container_config_path(project_root)
    if container is not None:
        scopes.append(ConfigScope(CONTAINER_SCOPE, container))
    scopes.append(ConfigScope(PROJECT_SCOPE, project_config_path(project_root)))
    return scopes


def load_config(project_root: Path | str | None = None) -> WorkbenchConfig:
    """The merged, typed config for a scope.

    Raises ``ConfigError`` when a file exists but cannot be read as config —
    a hand-authored file gets a loud failure rather than the silent discard
    ``serde.load_file`` gives a regenerable cache.
    """
    paths = [scope.path for scope in config_scopes(project_root)]

    merged: dict = {}
    for path in paths:
        merged = deep_merge(merged, read_yaml(path))

    try:
        return core.serde.from_dict(WorkbenchConfig, merged)
    except (TypeError, ValueError) as exc:
        named = " and ".join(str(p) for p in paths if p.is_file())
        raise ConfigError(f"{named or paths[0]}: {exc}") from exc


def load_config_or_default(
    project_root: Path | str | None = None,
) -> WorkbenchConfig:
    """``load_config`` for callers that must not fail on a bad file.

    The Claude hooks — statusline, session start, the /reuse tracker — run on
    every prompt. A typo in config.yml must not break the user's session, so
    they take built-in defaults and stay quiet; the tools that act on the
    config surface the error instead.
    """
    try:
        return load_config(project_root)
    except ConfigError:
        return WorkbenchConfig()


def surface_schema() -> dict:
    """``WorkbenchConfig`` as a JSON Schema fragment describing its keys.

    The one caller of ``schema_gen.dataclass_to_schema`` for this dataclass, so
    the schema the docs publish, the one ``config status`` measures strays
    against, and the one ``defines_key`` resolves a dotted key through are the
    same object rather than three renderings that could drift.

    ``schema_gen`` is imported inside the function rather than at module scope.
    Every Claude hook loads this module on every prompt to read one config
    value; the schema walk is only wanted by the three readers above, and none
    of them is on that path.
    """
    import core.schema_gen

    return core.schema_gen.dataclass_to_schema(WorkbenchConfig)


def _object_branch(schema: dict) -> dict:
    """The object half of a schema fragment.

    An optional field is written as a union with null, so the properties of the
    thing it holds are one level in.
    """
    branches = schema.get("oneOf")
    if not isinstance(branches, list):
        return schema
    for branch in branches:
        if isinstance(branch, dict) and branch.get("type") != "null":
            return branch
    return schema


def _named_property(schema: dict, name: str) -> dict | None:
    """The fragment one key segment lands on, or ``None`` when it lands nowhere.

    Permissive by design, and only in one direction: a fragment that lists its
    properties and does not list this one refuses, and everything else accepts.
    An open fragment — what ``schema_gen`` emits for a hint it cannot describe
    — says nothing about which keys exist, and a check that cannot see the keys
    must not be the thing that blocks a write.
    """
    schema = _object_branch(schema)
    properties = schema.get("properties")
    if isinstance(properties, dict) and name in properties:
        found = properties[name]
        return found if isinstance(found, dict) else {}
    names = schema.get("propertyNames")
    if isinstance(names, dict) and isinstance(names.get("enum"), list):
        if name not in names["enum"]:
            return None
    extra = schema.get("additionalProperties")
    if isinstance(extra, dict):
        return extra
    if isinstance(properties, dict):
        return None
    return {}


def schema_at(schema: dict, key: str) -> dict | None:
    """The fragment a dotted key lands on, or ``None`` when it lands nowhere.

    Takes the schema rather than reaching for ``surface_schema`` so the same
    walk answers for the *installed* workbench's committed schema, which is the
    second surface ``workbench_config_write.check_key`` judges a write against.
    """
    cursor: dict | None = schema
    for part in key.split("."):
        if cursor is None:
            return None
        cursor = _named_property(cursor, part)
    return cursor


def schema_accepts(schema: dict, key: str) -> bool:
    """Whether a JSON Schema describes a document that can hold this dotted key."""
    return schema_at(schema, key) is not None


def schema_type(fragment: dict) -> str | None:
    """The JSON Schema type a fragment names, or ``None`` when it names none.

    Reads through the null half of an optional field the same way the key walk
    does, so ``str | None`` answers ``"string"`` rather than a union nothing can
    act on.

    ``None`` means the fragment is open — what ``schema_gen`` emits for a hint
    it cannot describe — and is permissive for the same reason the key walk is:
    a check that cannot see the type must not be the thing that refuses a write.
    """
    found = _object_branch(fragment).get("type")
    return found if isinstance(found, str) else None


def scope_rules(cls=None, prefix: str = "") -> dict[str, ScopeRule]:
    """Every dotted key that restricts its scopes, and the rule it declares.

    One walk, two readers: the writer refuses a write against it, and the docs
    table renders the same dict into the line naming the restricted keys. A
    second descent would be a second answer to "which keys are restricted", and
    the two would drift the first time a rule moved.

    Walks through ``serde.classify`` for the reason ``_reference_rows`` does:
    what a hint means has one owner, so this cannot disagree with the schema
    about which keys exist. Enum-keyed sections are skipped — their keys carry a
    placeholder segment and name no single field to hang a rule on.
    """
    cls = cls if cls is not None else WorkbenchConfig
    rules: dict[str, ScopeRule] = {}
    hints = get_type_hints(cls)
    for f in dataclasses.fields(cls):
        kind, _ = core.serde.classify(hints[f.name])
        key = f"{prefix}{f.name}"
        if kind is core.serde.HintKind.DATACLASS:
            rules.update(scope_rules(hints[f.name], f"{key}."))
            continue
        rule = f.metadata.get("scope")
        if isinstance(rule, ScopeRule):
            rules[key] = rule
    return rules


def defines_key(key: str) -> bool:
    """Whether ``key`` names something this checkout's ``WorkbenchConfig`` reads.

    The local half of ``workbench_config_write.check_key``, on its own for the
    readers. A write is judged by the installed workbench too, because the file
    outlives the checkout that wrote it and is read by whatever is on ``PATH``
    afterwards. A read has no such gap: it resolves the key here and now, so a
    key only this branch defines is one this branch may perfectly well ask for.
    """
    return schema_accepts(surface_schema(), key)
