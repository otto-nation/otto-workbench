# Contributing

## Setup

```bash
git clone https://github.com/otto-nation/otto-workbench ~/otto-workbench
cd ~/otto-workbench
bin/local/dev-deps
```

`bin/local/dev-deps` installs development dependencies and activates the git
hooks in `git/hooks/`, which run ShellCheck, validate registries, and regenerate
tool context before every push.

## Dev Dependencies

Required to run the full test and lint suite:

| Tool | Install |
|------|---------|
| [bats-core](https://bats-core.readthedocs.io) | `brew install bats-core` |
| [ShellCheck](https://www.shellcheck.net) | `bin/local/dev-deps` (installs the CI pin through `mise.toml`) |
| [GNU parallel](https://www.gnu.org/software/parallel/) | `brew install parallel` |
| [pytest-xdist](https://pytest-xdist.readthedocs.io) | `pipx inject pytest pytest-xdist` |

The last two are what make the suites run in parallel. Neither is required — without
them `bin/local/run-tests` falls back to a serial run of the affected suite, which takes
several minutes rather than well under one.

xdist is injected into the *pipx* pytest. `bin/local/run-tests` walks PATH and
invokes the first pytest that has the plugin, so a version-manager shim sitting
ahead of `~/.local/bin` is skipped rather than forcing a serial run. It says so
on stderr:

```
→  pytest: skipping ~/.local/share/mise/installs/python/3.12.13/bin/pytest (no xdist); using ~/.local/bin/pytest
```

When *no* pytest on PATH has xdist, the suite runs serially and the remedy is
the install above:

```
⚠  pytest has no xdist plugin: running serially, which is several times slower.
→   using: ~/.local/share/mise/installs/python/3.12.13/bin/pytest
→   fix: pipx inject pytest pytest-xdist
```

## Running Tests

```bash
git/hooks/pre-push-workbench </dev/null   # the whole pre-push gate
bin/local/run-tests --changed             # tests your branch can affect
bin/local/run-tests                       # every test, selection off
bin/local/run-tests --pytest --changed    # only pytest, still selected
```

`git/hooks/pre-push-workbench` is the one to reach for before pushing. There is no
flag to skip the slow half: a gate with one is a gate people run with it. When you
want only a part, run that part rather than a gate that reports on less than it says.
Captured validator steps honour `WORKBENCH_PREPUSH_STEP_TIMEOUT` (default 1800
seconds; 0 = unbounded): a step still running after that is killed and the push
is refused. They print a "still running" line every `TEST_HEARTBEAT_SECS`
seconds (default 60; 0 disables), the same variable the test runner uses for
suite progress.

Assembling the sequence by hand is what this replaces, and it fails in ways that
read as a pass: `bin/local/run-tests | tail -40` reports `tail`'s exit status and
not the suite's, and deciding pass/fail by grepping output for `✗` reads text
where there is a status to check.

`bin/local/run-tests --changed` runs only what your branch can reach, through `bin/local/select-tests` and
`bin/local/select-pytest`. On this repo's recent history that is a median of 45 of 154
bats files and 28 of 187 pytest files. A per-area bats helper selects the suites that
`load` it. A change to the fixtures every suite shares — `test_helper.bash` for bats,
`conftest.py` for pytest — selects everything, and so does a change to the test machinery
itself (`bin/local/run-tests`, the selectors, `.github/workflows/*`)
and a selector that fails or cannot narrow: failing towards the whole suite is the only
safe direction, since a selection that silently narrowed to nothing would report green
having run no tests. Reach for `bin/local/run-tests` (no `--changed`) when you suspect the map rather than the code.

The pre-push hook then applies a local file cap (`PREPUSH_FILE_CAP` in
`git/hooks/pre-push-workbench`) to both suites: bats skips when over the cap; pytest
uses the transitive set if it fits, else `--direct`, else skip. CI still runs the
uncapped `--changed` set. Hub-module diffs, `tests/fixtures/` goldens, and a change to
`bin/local/run-tests` are why; a 4-core laptop is not the place to run 300–700 files. CI on
`pull_request` keeps the uncapped `--changed` selection (`bin/local/run-tests --changed --base origin/<base>`),
including the bats shards of the selected files. A PR that reaches no test file still
reports the required `Tests (bats)` / `Tests (pytest)` checks, cheaply (`no test files affected`).
A push to `main` runs the full suites as the backstop; so does any other trigger. The
selectors own the fallback list — the workflow only passes flags, and has no `paths:`
filter, so the required checks still report on a docs-only change.

Every test target goes through `bin/local/run-tests`, which owns the parallelism settings
for the whole repo — the pre-push hook and CI both call it rather than
spelling the flags out themselves. It asks for one job per core, capped at 12, and claims
that many slots from a machine-wide pool under `~/.local/state/workbench/test-slots/`.
A slot is *held* for the length of the run, so a suite starting beside another one sees
what that one is holding rather than what the load average has got round to reporting:
three concurrent runs on an 18-core box get 12, 5 and 2. Set `TEST_JOBS` to take the
sizing back — which also skips the pool — and `TEST_JOBS=1` to get the serial ordering
when bisecting a test that only fails under concurrency. `TEST_HEARTBEAT_SECS`
(default 60, 0 disables) writes a stderr progress line while a suite runs so a
slow run is distinguishable from a stuck one; it never writes to stdout.

The pool replaced sizing from the one-minute load average, which could not work: two
suites launched within a minute of each other both read an idle machine and both took the
cap, so 24 heavy processes landed on 18 cores. Measured here, the bats suite takes 299s
at 12 jobs and 377s when a concurrent run has pushed it to 7.

A run that finds every slot taken proceeds at the floor of 2 rather than queueing. That
overshoot is deliberate: waiting would make the third worktree's pre-push sit silent for
the length of two suites, which is how people learn `--no-verify`.

Bounding the oversubscription is what keeps concurrent whole-suite runs honest.
Neither suite fails gracefully when it cannot get scheduled: a subprocess that never
runs surfaces as a timeout, a SIGPIPE, or a git daemon that will not answer, and none
of those name the machine as the cause. When one does slip through, the shared runner
in `tests/conftest.py` raises `MachineContention` rather than a plain assertion and
says so in the message — a failure carrying that text is a machine to re-run on, not a
defect to bisect.

That guard reaches the subprocesses the fixtures run. The ones the *code under test* runs
are outside it: `proc.run` returns a starved command as an ordinary failure result, so the
code handles it as designed and the assertion that trips next looks real. `proc.run`
records those kills, and `tests/conftest.py` attaches the record to a failing test as a
`MachineContention — the code under test lost a subprocess` section under the traceback.
Read it the same way. A failure with no such section had an empty record, which is
positive evidence rather than a missing marker.

Tests live in `tests/`. Each file targets a single library function or script behaviour. The shared helper `tests/test_helper.bash` provides `common_setup`, `make_fake_binary`, and `make_git_remote`.

## Writing Tests

- Match the style of existing test files: `setup()` -> `common_setup` -> `@test` blocks.
- Use `run` + `$status` / `$output` for functions with side effects or exit codes.
- Call functions directly (without `run`) when asserting variable state.
- `common_setup` pins TMPDIR to bats' per-test scratch. Never `rm -rf "$TMPDIR"`.
- Call `common_setup` first in `setup()`. A `setup_file()` that runs git needs its own call
  as well, because that hook runs before the first `setup()` does. It is what
  detaches a temp repo from the machine's own git config — `core.fsmonitor`, the global
  hooks path, everything in `~/.gitconfig` — so no test needs a guard of its own. A test
  that wants a global config with content in it re-exports `GIT_CONFIG_GLOBAL` afterwards,
  pointing at a file it wrote; `tests/test_helper_isolation.bats` pins both halves.
- Run a sync step, a registry scan, or anything else that executes thousands of shell
  commands in its own `bash -c`, not in the test process or a `( ... )` subshell of it. bats
  installs a DEBUG trap for its stack traces and a subshell inherits it, so each command pays
  for a trap call: one settings sync measured ~25s that way against ~3s in its own process.
  `_fresh_bash` in `tests/claude_settings_helper.bash` and `_pi_sync` in
  `tests/sync_idempotency.bats` are worked examples; exported variables cross, functions
  must be passed in (`declare -f`).
- A suite is selected by the `$REPO_ROOT/...` paths it names. When what it depends on is not
  a path it can name — a directory it lists, a registry scan, a path built from `bash -c`'s
  `$1` — declare it below the header with `# select-on: PATTERN...`: repo-relative globs
  matched with bash `[[ == ]]`, where `*` also crosses `/` (`# select-on: docs/*.md`,
  `# select-on: *registry.yml *.env.yml`). `# select-on: none` marks a suite that depends
  on nothing but itself and the helpers it loads. Nothing runs on every push:
  `bin/local/validate-test-deps` fails a suite with neither, a real-tree `collect_*` scan
  with no declaration, and a pattern that matches no tracked file.
- Name tests in plain English describing the expected behaviour, e.g. `"omits a chunk that would exceed the budget"`.

When adding a new library function, add a corresponding test file `tests/<function_name>.bats`.

A Python test module is named `<subject>_test.py`, after the module it covers — `pr/permalinks.py`
is tested in `tests/permalinks_test.py`. Never `test_<subject>.py`: pytest collects both, so
nothing but this sentence keeps the two forms from drifting apart again. A second suite over the same
subject takes a qualifier before the suffix (`pr_context_resolution_test.py`).

## Documenting Scripts

Every script and function should have a header comment that explains:
- What the script does (one line)
- Usage / arguments
- Any environment variables it reads
- Non-obvious side effects

Functions follow the pattern:
```bash
# function_name ARG — one-line description of what it does.
# Additional detail if the behaviour is non-obvious.
function_name() { ... }
```

## Adding a Component

See the [Component Framework](docs/components.md) reference for the full Tier 1/Tier 2 contract, required files, examples, and the `sync_<name>()` contract.

## Adding a Tool to the Registry

See [Registries](docs/registries.md#adding-an-entry) for the full schema, validation modes, and step-by-step instructions.

## Permission grants

Claude Code reads permission rules from three files, and which one a grant belongs
in is decided by how far it should reach.

| File | Reach | Holds |
|---|---|---|
| `.claude/settings.json` | this repo, every worktree | grants for the scripts this repo ships |
| `ai/claude/settings.json` | every repo on the machine, via `~/.claude/settings.json` | shell builtins, filesystem ops, and registry-derived tool grants |
| `.claude/settings.local.json` | one checkout, untracked | nothing worth keeping |

The tracked project file grants four directories — `bin/`, `git/bin/`, `ai/bin/`, and
`ai/claude/bin/`. That is arbitrary execution of anything the repo ships in a bin
directory, and it is deliberate: it is the trust level a checkout of this repo
already implies, and a directory wildcard means adding a script needs no
allowlist edit. It is not the machine template's to grant, because a rule there
would also cover a repo cloned five minutes ago.

The grant stops at this repo on purpose. `otto-workbench ai init` scaffolds a
`.claude/` into other projects but deliberately writes no `settings.json` there:
a project that follows the same `bin/local/` convention prompts on every call
until someone decides, for that repo, that running what it ships unattended is
acceptable. Scaffolding the grant would put the decision back where this section
just took it from — a rule applied to repos nobody has looked at.

Two scripts are carved back out with an `ask` rule, which outranks `allow`:
`bin/get-secret` reads values out of AWS Secrets Manager and `bin/gcloud-reauth`
rewrites GCP application-default credentials. Neither should run without a human
seeing the call, and `ask` restores that prompt without taking the script away —
which is what a `deny` rule would do. Add to the list when a new script in a
granted directory reaches credentials.

Rules match the command as written, so a script must be invoked by its
repo-root-relative path — `bin/local/validate-all`, never `./bin/local/…` and
never an absolute path. `claude-bash-guard` blocks both of the other forms and
names the one that matches.

A grant that lands in `.claude/settings.local.json` is a bug report: some rule
that should have matched did not. Move it into one of the tracked files rather
than leaving it there, where nothing reviews it and the next worktree starts
without it. `bin/local/validate-permissions` checks every settings file for
rules that can never match; `tests/claude_settings_template.bats` holds the project file
to directories the repo actually ships.

The same validator reports the drift itself. It reads the tracked project file
for the grants it already makes, then looks at the untracked ones — every
`settings.local.json` in the tree, plus the `.claude/` in the bare-repo
container above the worktrees, which no walk rooted in a worktree can reach.
Two classes fail, and a grant with no tracked home — a `WebFetch` domain, a
`/tmp` scratch script — is left alone by both.

| Class | Fix |
|---|---|
| A local `allow` a tracked `allow` already makes | `bin/local/validate-permissions --fix` deletes it |
| A local `allow` reaching an `ask`-gated command | a human deletes it, or decides the gate is wrong |

Both fail rather than warn, because a warning could not reach anyone here:
`validate-all` captures each validator's output and prints it only when that
validator exits non-zero, so on a green run the text is discarded before the
pre-push hook or CI renders it. Failing is what makes the finding visible, and
`--fix` is what keeps that defensible — the file regrows, so pruning it is a
command rather than an afternoon.

`--fix` prunes the first class only, and only from untracked files. Every entry
it removes is one a tracked rule already matches for every command the local
rule can match, so the set of commands the file permits is the same before and
after. An `ask` override is never pruned: deleting it restores a deliberate gate
on credential access, which is a person's call, not a script's.

### The order a tracked allow is written in

Two independent paths put `allow` in codepoint order, and neither touches
`deny` or `ask`.

`step_claude_settings` in `ai/claude/steps.sh` merges the registry-derived
grants into the template with `.permissions.allow + $rp | unique`, and `jq`'s
`unique` sorts — so `~/.claude/settings.json` carries a sorted bucket whatever
order the template committed one in. Separately, Claude Code does not append to
`allow`: it rewrites the whole bucket sorted when a session grants a
permission, which was observed in a save that reordered `allow` and left an
unsorted `deny` exactly as it was.

A tracked file committed in any other order therefore comes back modified,
with no rule added and none removed.
That diff is worse than it sounds: it does not belong to the branch it appears
on, so it sits in every worktree at once and `wt-cleanup` reports each of them
as holding uncommitted work. Seven worktrees were once held open by a single
entry that had moved one line.

So add a rule in its sorted position rather than at the end, and run
`bin/local/validate-permissions --fix` if you are not sure where that is — it
sorts the bucket, which is a pure reorder and grants nothing. The check covers
tracked files only. A `settings.local.json` is Claude Code's own and dies with
the checkout, and the container mirror below is generated with the managed
rules deliberately in front of whatever was already there.

### Reaching the container

At the container there is nothing to move a grant into: it holds no working
tree, so nothing there can be committed. That is also why grants land there in
the first place. Claude Code roots a project at the directory the session was
launched in, and in a bare-repo layout that is usually the container — so the
tracked `.claude/settings.json` a worktree carries never loads, every script in
a granted directory prompts, and each approved one-off is an exact full command
string that the next invocation with a different argument does not match.

`otto-workbench permissions mirror` closes that gap from the other side. It
copies the tracked file's `allow` and `ask` rules into a generated
`.claude/settings.json` at the container, so a session rooted there starts with
the grants the repo already reviewed. `otto-workbench ai sync` runs it, and it
is idempotent, so a stale mirror is one sync away from current.

Three things about that file are worth knowing before editing it:

- **It is generated.** A `_workbench` key records what the mirror wrote, so the
  next run replaces its own entries and leaves anything added by hand in place.
  Edit the tracked file and re-run; an edit to the mirror survives only until
  then.
- **Both buckets travel.** Copying `allow` without `ask` would deliver the grant
  on `bin/get-secret` and drop the prompt guarding it — a worse outcome than the
  prompts the mirror exists to remove.
- **One worktree speaks for the container.** A container holds many worktrees on
  many branches, any of them mid-edit; the one on the branch the shared
  repository's HEAD names is the reviewed copy, and it is the only one that
  writes. A container with no worktree of its own on that branch is reported
  and skipped.

Because those rules were reviewed in the tracked file they were copied from, the
mirror is not drift, and `validate-permissions` checks it for dead rules only. A
grant reaching the container anyway means the mirror is missing or stale — the
finding says to regenerate it.

So if a session launched from the container is prompting for this repo's own
scripts, run `otto-workbench permissions mirror` and start it again. There is
nothing to move by hand: once the mirror is there, a container-rooted session
and a worktree-rooted one start from the same grants.

Fewer sessions root there now. The `claude` shell wrapper in
[`zsh/config.d/tools/claude.zsh`](zsh/config.d/tools/claude.zsh) — one binding
of the helper in
[`_worktree_launch.zsh`](zsh/config.d/tools/_worktree_launch.zsh), which `pi`
shares — sends a launch from the container into the worktree its default branch
is checked out into, and says so on the way. The mirror still matters —
`command claude` bypasses the wrapper, and a shell without the workbench's zsh
config has no wrapper at all — but the container is now where a session passes
through rather than where it settles.

### The rest of the machine

The validator only ever sees this repo, because the two things that run it are
this repo's: CI clones it alone, and its pre-push hook should not fail over a
stale grant in some other checkout. The drift is not this repo's, though —
`otto-workbench ai init` scaffolds a `.claude/` into every registered project
and the same accumulation happens in each one, unwatched.

`otto-workbench permissions sweep` walks the project registry instead, so the
unit is the machine rather than a repo. It asks the validator's two questions
of every untracked settings file it finds, plus a third the validator has no
use for.

| Class | Fix |
|---|---|
| A local `allow` reaching an `ask`-gated command | a human deletes it, or decides the gate is wrong |
| A local `allow` another rule already makes | `otto-workbench permissions sweep --prune` deletes it |
| A local `allow` naming a directory that is gone | a human deletes it |

Coverage is measured against two files there, not one. Per the paragraphs above
most registered repos have no tracked `settings.json` at all, so measuring only
against it would call every grant in them uncovered; the machine-wide
`~/.claude/settings.json` is the rule source that exists everywhere, and a grant
either file already makes is dead weight.

The third class needs neither file. A grant naming `/…/some-worktree/bin/thing`
when that directory is gone outlived its subject whatever else the machine
grants, and it is the class that explains why the counts only ever go up. It is
a heuristic — a rule can name a path for reasons this cannot see — so it is
reported and never pruned, and the report names the top of the missing subtree
rather than the file four levels down inside it.

The sweep exits 0 whether or not it found anything. It is a report, not a gate:
`otto-workbench maintenance` must not start failing the day some unrelated repo
accumulates its first covered grant. `--prune` is opt-in for the same reason the
validator's `--fix` is safe — the covered class is provably a no-op on effective
permissions — and it is the only class the sweep will touch inside a repo the
user did not ask it to visit.

The classification itself is `lib/permissions.py`, which the validator and the
sweep share. A second copy of the matcher is the thing that module exists to
prevent.

## Environment Variables

| Variable | Where set | Effect |
|----------|-----------|--------|
| `SYMLINK_MODE=no-prompt` | `bin/otto-workbench sync` | Skips the interactive overwrite prompt in `install_symlink` — real files at the target path are warned about and skipped instead of prompting |
| `NO_COLOR` | shell environment | Disables all ANSI color output from `lib/ui.sh` helpers (follows [no-color.org](https://no-color.org)) |
| `WORKBENCH_DIR` | auto-derived or caller | Override the repo root; set by `install.sh` and auto-derived from `lib/constants.sh` otherwise |
| `WORKBENCH_AI_LIB_DIR` | caller's environment | Pins the checkout whose `ai/lib` the Python entry points under `ai/bin` and `ai/claude/bin` import, so a change to them can be exercised from the branch that makes it — `~/.local/bin/pr` is a symlink into `main/`, and `Path(__file__).resolve()` follows it. Unset, resolution is exactly what it was: the entry point's own `../lib`, one `sys.path` entry, and nothing else importable. Set, it must be absolute and hold the four paths `ai/bin/_libdir.py` takes as witnesses that the pin is a whole checkout (`ai/lib/core/__init__.py`, `lib/git_remote.py`, `ai/lib/review-templates/self-review.md`, `lib/nesting/__init__.py`), or the tool exits 2 before importing anything, naming the missing one |

## Versioning & breaking changes

Two packages release independently via release-please: `otto-workbench` (repo root)
and `otto-ai-tools` (`ai/claude`).

### What is public

| Package | Public surface |
|---|---|
| `otto-workbench` | Command names installed to `~/.local/bin`, config keys and enum values in `config.schema.json`, component names in `install.components` |
| `otto-ai-tools` | Command names from `ai/claude/registry.yml`, shipped agent and skill names, top-level `settings.json` keys |

`bin/local/generate-public-surface` renders this into `public-surface.json` and
`ai/claude/public-surface.json`. Both are generated — never edit them by hand.
`bin/local/validate-public-surface` (run by `bin/local/validate-all`) fails when
either is stale.

Repo-internal scripts (`bin/local/*`, anything in a registry with
`meta.scope: workbench`) and third-party tools installed via the packages component are not public.

On-disk state and config layout is breaking **unless the change ships a migration**.
The migration framework is this repo's compatibility mechanism for on-disk change.

### Declaring a breaking change

Put the footer in the **commit body**:

```
BREAKING CHANGE: `pr review --post` renamed to `--publish`
```

`BREAKING-CHANGE:` (hyphenated) means exactly the same thing — Conventional Commits
v1.0.0 lists it as a synonym, release-please honours it, and so does the gate.

A `!` in the header (`feat!: …`) is encouraged for readability but never enough on
its own. This repo squash-merges with `COMMIT_OR_PR_TITLE`, so on a multi-commit PR
the PR title replaces your subject and a header-only marker is silently lost. Commit
bodies are always concatenated into the squashed message, so the footer survives.
`bin/local/check-surface-compat` fails a `!` header with no matching footer.

If an entry disappears but the change genuinely is not breaking — an internal tool
that was wrongly marked public, or a rename that ships a back-compat alias — declare
that instead, one footer per removed entry:

```
Not-Breaking: command:old-name — renamed, old name still symlinked
```

The reason is required — a `Not-Breaking:` footer with nothing after the separator
declares nothing, because the reason reaching git history is the whole point of a
footer over a checked-in allowlist. An en dash or a plain `-`/`--` separates the
entry from the reason just as well as the em dash above; a colon does not. The
entry is everything up to the *first* separator, so it may contain spaces and the
reason may contain further dashes.

The separator is required too. A footer carrying no separator at all — the whole
line read as one entry, or as one reason — is not a declaration the gate can act
on, so it is skipped in silence and the removal it meant to cover still fails the
push. If the gate reports an entry you thought you had declared, check the
separator before anything else.

### The gate

`bin/local/check-surface-compat` diffs the snapshots against the ones committed at
the merge base with `origin/main`, and fails an undeclared removal. It reads the
head side twice — your working tree *and* `HEAD` — and treats an entry as removed
when either read has lost it. Both halves are load-bearing: the working-tree read
is what lets a run by hand catch a removal before the commit exists, and the `HEAD`
read is what `git push` actually publishes, so restoring a snapshot in the tree
without committing it (a stash, an uncommitted `git revert --no-commit`) cannot
turn pre-push green. Deleting a snapshot outright counts as removing every entry
it held. The gate runs in pre-push and in the `Surface Compatibility` CI job; run
it by hand with `bin/local/check-surface-compat [--base REF]`.

Exit 0 and 1 are its verdict — anything else (2 for a usage error or a non-blob
snapshot at the merge base, 5 for a jq failure, 128 for a git one) means the check
never completed rather than that it passed. Both callers treat every non-zero
status as a hard fail.

### Commits that touch both packages

A single commit touching both packages majors **both**: release-please has no
per-package footer syntax. Split the commit if you only mean to break one.

## Code Conventions

- Quote all variables: `"$VAR"` not `$VAR`.
- Use `[[` instead of `[` for conditionals.
- Use `set -e` or explicit error checks in scripts.
- No magic values — use named variables or constants from [`lib/constants.sh`](lib/constants.sh).
- Guard clauses and early returns over nested `if` blocks.
- Colors: `RED`=error `YELLOW`=warn `GREEN`=success `BLUE`=info `CYAN`=section label `DIM`=metadata.
