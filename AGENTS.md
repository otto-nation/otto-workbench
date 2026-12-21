# otto-workbench

Dotfiles and developer environment manager. Installs shell config, packages, git settings, Claude AI tooling, and editor config via a component framework.

## Stack

bash, zsh, python (the `ai/` subsystem — `ai/lib/`, `ai/bin/` and `ai/claude/bin/`), bats-core + pytest (tests), packages (Homebrew or mise), jq/yq (YAML/JSON), shellcheck (lint)

## Commands

```bash
bats tests/<file>.bats         # run one bats suite — the way to test locally
pytest tests/<file>.py         # run one Python suite — the way to test locally
bin/local/run-tests            # both whole suites: CI and the pre-push hook only, never by hand
bin/local/run-tests --bats     # the whole bats suite: CI and the pre-push hook only, never by hand
bin/local/run-tests --pytest   # the whole pytest suite: CI and the pre-push hook only, never by hand
shellcheck <file>.sh           # lint a script
bin/local/dev-deps             # hooks + development dependencies
bin/local/dev-deps --check     # report missing development dependencies, install nothing
bin/local/validate-all               # run every validator
bin/validate-* / bin/local/validate-*  # the individual validators validate-all discovers
bin/local/generate-tool-context      # regenerate tools.generated.md from registries
bin/local/compose-docs               # recompose docs/*.md from docs/*.src.md
bin/local/generate-config-schema     # regenerate config.schema.json + the docs key reference from WorkbenchConfig
bin/local/generate-herdr-app-themes  # regenerate ai/herdr/app/themes/*.generated.json from ai/herdr/app/palettes/*.toml
git/bin/local/generate-git-rules     # regenerate git.generated.md from lib/conventions.sh
otto-workbench changelog       # show recent changes from conventional commits
npm --prefix site run dev      # preview the docs site — localhost:3000/otto-workbench
npm --prefix site test         # run the site's remark plugin tests
npm --prefix site run build    # static-export the site to site/out (what CI's Site job runs)
```

**Never run a whole suite locally — CI answers for the rest** (it runs the tests a pull request's diff selects, and everything on `main`). Run only the test files the change
needs: the suite for each file you touched, and any suite whose subject you changed
(`bats tests/one.bats tests/two.bats`, `pytest tests/one_test.py tests/two_test.py`). That covers checking a
change, a revert check, and confirming a fix — none of them is a reason to run every file.
Not `bin/local/run-tests` with no `--files`, not `bats tests/`, not a bare `pytest`, and not
in a background job either. Push and let CI answer for the rest; the pre-push hook already
runs `bin/local/validate-all` and the suites your diff selects (a set over the file cap
is left to CI), so a whole-suite run before pushing buys nothing and costs twice.

When CI fails, run the failing file locally, not the suite around it. When you need to know
which files a change reaches, `bin/local/select-tests --base origin/main` and
`bin/local/select-pytest --base origin/main` print the affected paths, one per line, without
running anything. Read that list and run the files that matter; don't pipe the output
straight into a command without reading it first. The selection is the hook's, so it can be
wide (an `AGENTS.md` edit reaches dozens of bats files that read it) — read it rather than
trust a specific shape.

The cost is not merely the wasted minutes. A hand-started `bats` or `pytest` bypasses the
slot pool that `bin/local/run-tests` shares (`CONTRIBUTING.md` § Running Tests), oversubscribes
the box, and produces contention failures in arbitrary tests that never repeat. Worse, a
suite killed part-way (a timeout, an impatient Ctrl-C) leaves orphaned `bats` processes
holding cores, and the next run inherits a machine that is already losing subprocesses.
Two such piles, one of them hours old, are what prompted this rule.

When you must clean orphans up, scope the kill to a process tree you own. Find the roots — the
listing names each one's worktree, which is what tells yours from someone else's — then kill
the whole subtree under it:

```bash
ps -eo pid,etime,command | grep '[b]ats-exec'   # candidate roots, with age and worktree

# Every descendant, deepest first: bats nests suite → file → test, and the test's own
# forks are the processes actually holding a core. `pkill -P` is one level and leaves them.
killtree() { local p; for p in $(pgrep -P "$1"); do killtree "$p"; done; kill "$1" 2>/dev/null; }
killtree <root-pid>
```

Never `pkill -f bats`: it matches by pattern across the whole machine and kills suites running
in other worktrees, which is not recoverable for whoever was running them.

Pre-push and CI run three gates independently — `bin/local/validate-all`,
`bin/local/run-tests --bats`, and `bin/local/run-tests --pytest`. Passing one is not
passing the gate. The runner owns the parallelism for those whole-suite runs, so they go
through it rather than spelling `--jobs`/`-n` out again; a single file — the only thing run
by hand — goes straight to `bats`/`pytest`.

Every tool or system feature a test or the gate needs is a declared dependency in
`bin/local/dev-deps` — never an optional one a test skips around. Adding such a need means
adding it there: installable without root goes in its install list, anything else is checked
and reported with the exact command, and nothing in the repo runs `sudo`.

There is no virtualenv and no Python dependency manager here — `pyproject.toml` only sets
pytest's `testpaths`, and nothing is installed from it. Run `pytest` and `bats` as bare
commands off `PATH`, the way CI and the pre-push hook do. `uv run pytest`
and `.venv/bin/python -m pytest` reach nothing the bare command does not, and neither is
allow-listed, so they only add a permission prompt.

`pytest-xdist` is the one Python package the suite wants but does not require:
`bin/local/run-tests` walks PATH, invokes the first pytest that has xdist, and
runs serially only when none do. Install it into the same pipx venv as pytest —
`pipx inject pytest pytest-xdist` — to get the parallel run locally when no
other pytest on PATH already has it. CI installs it explicitly.

A failure carrying `MachineContention`, as an exception or as a section in the report,
means the machine starved a subprocess: re-run it, do not bisect it. `TEST_JOBS=1` gives
the serial ordering. How the runner sizes itself and what the two shapes mean is in
`CONTRIBUTING.md` § Running Tests.

## UI and styling

Every UI this repo ships — the herdr-app mods (`ai/herdr/app/mods/`), the PR board web view (`ai/herdr/web/`), the herdr
palettes (`ai/herdr/app/palettes/`) and the docs `site/` — follows the
otto-nation design system. Read `DESIGN.md` from `@otto-nation/brand` before UI
or styling work, starting at Do's and Don'ts and Components.

- Read the pinned package's copy, `site/node_modules/@otto-nation/brand/DESIGN.md`
  (`npm --prefix site ci` installs it). It matches the tokens the palettes are
  generated from; the brand repo's `main` may be ahead of both.
- The brand owns every hex. Palettes name `brand:` tokens and are regenerated by
  `bin/local/generate-herdr-app-themes`; mods read colours only through `theme()`.
- `ai/herdr/app/mods/AGENTS.md` § Design says which file owns each value the
  mods take from the brand.
- A button or link label is the action and nothing else: no counts, totals or
  progress (`Start`, not `Start 2 runs`; `Batch`, not `Batch · running 3 of 5`).
  State goes beside the control as text, and a line that restates what the
  form already shows is left out. `DESIGN.md` does not say this yet; until it
  does, this line is the rule.

## Conventions

- **Single source of truth** — every piece of data or config has exactly one authoritative owner. Display logic reads from the owner; it does not duplicate or re-derive the data. Runtime choices (e.g. Docker runtime) are recorded in state files (`~/.local/state/workbench/`); checks should read state, not infer from binary presence. When defaults must appear in multiple formats (YAML + shell), add a cross-validation test. Registry `*.registry.yml` files own tool documentation (`tools[]`). Registry `*.env.yml` files own env var declarations (`env[]`, `auth`), colocated with the consumer code that reads them. Env vars set programmatically at runtime (e.g. DOCKER_HOST) are NOT declared in registries.
- Dynamic discovery over hardcoded config — glob patterns, not individual entries. Test: "does adding a new item require editing this file?" If yes, use a convention-based alternative.
- Adding a package = Brewfile line with a disposition annotation + registry.yml. See [Package manifests](docs/registries.md#package-manifests). No other config edits needed. Env vars go in a `.env.yml` next to the consumer, not in the packages registry.
- Adding a migration = create `<component>/migrations/YYYYMMDD-slug.sh` with a `migration_YYYYMMDD_slug()` function. No registry edits needed. Migrations must not source `lib/ui.sh` or assign `WORKBENCH_DIR` — both are provided by the migration framework (`lib/migrations.sh`).
- A migration returns `0` when it changed something and `MIGRATION_NOOP` when it found the target already in the shape it produces. Both are recorded and never retried; only a change is announced. Returning `0` for a no-op reports work that did not happen — which for a scoped migration is every sync, since each one visits the targets registered since the last (see `docs/execution-flow.md` § Migrations).
- A migration whose target does not exist *yet* returns `MIGRATION_DEFERRED` instead — nothing is recorded, nothing is printed, and the next sync asks again once the file has been written. `MIGRATION_NOOP` there retires the migration against a file it never saw, which is how the issue-tracker lift missed a `config.yml` a session created half an hour after it ran. `bin/local/validate-migrations` rejects a bare `return 0` under an absent-path guard and accepts `MIGRATION_DEFERRED` only from one, so the status nothing records cannot be reached from a condition that never resolves. A migration that *removes* something stays `MIGRATION_NOOP`: a file arriving later is a fresh install whose contents the operator chose.
- Generated files (`tools.generated*.md`, `git.generated.md`, `config.schema.json`, `ai/herdr/app/themes/*.generated.json`) are never edited directly — edit the source and regenerate.
- **Prose names what exists** — a command, flag, slash command or rules heading pointer written into an agent, skill, rule or doc must resolve against its owner: a `pr …` span against `pr`'s own parsers (every registry tool declaring `parser:` is checked the same way), a slash-command span against `ai/skills/`, a hook-answered command, or a harness built-in, and a `` `x.md` `` pointer against that rules or docs file's headings on one line. Write the real invocation rather than a description of it, and when a command or skill is renamed or removed the check names every page still pointing at the old one (enforced by `bin/local/validate-prose-refs`).
- Docs are composed, not spliced — a `docs/<name>.md` carrying a compose-docs banner is an artifact of `docs/<name>.src.md`. Prose goes in the `.src.md`; a generated section is an `<!-- include: bin/local/<generator> --emit <block> -->` directive, so a doc names the block it wants and no dispatch table sits between them. Generators resolve the repo from their own path, and `bin/local/compose-docs` fails (naming the include) when a directive's command fails rather than writing an empty block. Never commit `docs/libraries.md` unless its source changed (restore it with `git checkout -- docs/libraries.md`).
- A `lib/` doc comment is published — the module's header block and the first paragraph of each function's comment are what `docs/libraries.md` prints. For `ai/lib/` (Python), only the module docstring is published into `docs/ai-libraries.md`; per-function docstrings are not rendered. Keep the first paragraph to the contract, including what each argument does, and put implementation rationale below a blank comment line (or below a blank line in a Python docstring).
- **A lifted helper's return type is new** — moving a helper onto a `lib/` module's published surface republishes everything about it, its return type included, so (`ai/guidelines/rules/general.md` § Types Over Tuples) applies from that moment. The pre-existing-tuple exemption there covers a tuple left where it is, not one a refactor renames, relocates, or promotes: `_section_bounds` returning `(start, end)` inside `review_findings` was grandfathered, and `section_span` returning the same pair from `review_document` was a new tuple and took a frozen dataclass. Give it the type in the tranche that lifts it — every caller the lift exists to attract is one the tuple would teach to unpack by position. This one is prose, not a validator: `ai/lib/` carries some forty grandfathered tuple returns, so a check would ship as an allowlist rather than a rule.
- Config files in `zsh/config.d/` use `# duplicate-check: <pattern>` headers to prevent overlapping concerns.
- **Cleanups follow one standard** — a cleanup that needs someone to remember it or turn it on does nothing, so every cleanup runs on the maintenance cycle by default with no per-step switch, as `sweep-worktrees` (`wt-cleanup`), `sync-plans` (`plans sync`) and `sweep-prototypes` (`prototype gc`) do. It deletes only what it can prove is finished (merged, shipped, regenerable), never what is merely old; deleting by age alone is an explicit flag on the same command. It skips what is live or recent, treats unknown as not finished (it names what it could not read and skips that repo), and reports what it left rather than deleting it. A step is a `maintenance/bin/` wrapper that prints one counts line, logs a failure as a warning and exits 0, so no cleanup can fail the cycle, and it is idempotent. A step that decides on plan status runs after `sync-plans`, and every step runs before the worktree sweep. The only exceptions are `maintenance.prune.mise` and `maintenance.prune.docker`, off by default because whether a tool version or an image is still wanted cannot be proven.
- **Idempotency is required** — all setup scripts, sync functions, and migrations must be safe to re-run. Guard installs with presence checks, use `install_symlink` (not raw `ln`), and ensure repeated execution produces the same result with no side effects.
- Migrations are state-tracked in `~/.local/state/workbench/migrations.applied` and auto-pruned when removed. A migration that drains a path under the config or state root must carry a `# adoption-sensitive: <reason>` header line — legacy-root adoption re-seeds such a path and would otherwise leave the work permanently undone (see `docs/execution-flow.md` § Migrations).
- A migration that edits files inside a repo declares the scope it is done at, and takes the path the framework hands it as its only argument. `# checkout-scoped: <reason>` runs it once per registered work tree and records a state line per work tree — right for anything under a checkout's own `.claude/`. `# repo-scoped: <reason>` runs it once per repo, passing one of that repo's registered work trees and recording the state line against the shared git dir they all have in common — right for anything the checkouts share, such as a file at a bare-repo container, which would otherwise cost a visit and a state line per worktree for one deletion. A file may carry one marker, not both. Never loop over the project registry inside a migration: that records one machine-wide line and skips every repo the machine learns about afterwards (enforced by `bin/local/validate-migrations`).
- **`ai/lib/` is a layer stack** — each package declares its layer and the exact set of sibling packages it may import on the first line of its `__init__.py` (`"""Layer 4 — PR state and lifecycle. May import: core, config, git, gh, agent."""`). That sentence is the only place a package's layer is written down: the validator parses it rather than carrying a table of its own, so the layer is stated once, in the file whose contents it governs. The permitted set is narrower than the number — `gh` and `agent` both sit at layer 3 and neither may import the other — and a package that declares no layer is itself a failure, which is what keeps a new one from joining the tree unplaced. Run `bin/local/validate-ai-layers` with no arguments to print the current stack (enforced by `bin/local/validate-ai-layers`).
- **Entry points are shims; `cli/` modules orchestrate** — a script under `ai/bin/` or `ai/claude/bin/` that carries the `ai/lib` pin or imports an `ai/lib` package holds its docstring, the pin stanza, one `from cli.<name> import <entry>` and the call, nothing else (enforced by `bin/local/validate-entry-points`). The `cli/<name>.py` it imports holds argument parsing, output formatting, exit-code mapping and one orchestrating `main` — target resolution, the run lock, the trail, the call; anything that computes, reads or writes state lives below layer 8, at the lowest layer its imports permit. That half is a reviewed convention, not a check: "computes state" is not something an AST can see.
- **One module object per script** — `tests/conftest.py` owns module execution: `load_script(name, path)` for an extensionless script under `bin/`, `bin/local/`, `ai/bin/` or `ai/claude/bin/`, `exec_fresh(name, path)` when the test's subject is what the body does while it runs, and `_load_lib(name)` for `lib/<name>.py`. A test that executes a script itself builds a second module object for it, and `mock.patch("<name>.f")` then rewrites the copy `sys.modules` holds while the call under test reads the other's globals — a silent no-op mock that surfaces only when xdist puts both files in one worker (enforced by `bin/local/validate-script-loading`).
- **Python test modules are `<subject>_test.py`** — pytest collects `test_*.py` too, which is how two conventions coexisted until #1579 retired the prefix. A module under `tests/` that is not a suite is `conftest.py`, `__init__.py`, or `<subject>_support.py`, and nothing else. Every module there, support included, stays within the same 600-code-line cap as source, and so does every `.bats` suite; split an oversized suite along the modules or sections it covers. There are no exemptions (enforced by `bin/local/validate-test-layout`).
- **Portable stat calls** — `stat` format flags live in `lib/portable.sh`; call the portable stat helpers instead of invoking `stat -f`/`stat -c` directly (enforced by `bin/local/validate-stat-portability`).
- **`AGENTS.md` is the only agent-guidance filename** — never create a `CLAUDE.md`, not even a pointer to `AGENTS.md`. Claude Code reads `AGENTS.md` only when no `CLAUDE.md` exists anywhere in the directory chain, so one at any level shadows the sibling `AGENTS.md`. `ai/lib/core/project_context.py` is the one resolver: it reads `AGENTS.md` and only *detects* a `CLAUDE.md`, so the SessionStart hook, `ai sync` and `ai init` can warn about it. The source of the user-level `~/.claude/CLAUDE.md` is `ai/claude/guidelines.md`, installed under the name Claude Code defines, so the repo tracks no `CLAUDE.md` at all (enforced by `bin/local/validate-no-claude-md`).
- **Ignore entries stay true** — a path `.gitignore` covers must hold no tracked files. Git keeps tracking what it already tracks, so a rule added after the files were committed never applies to them and every later write into that directory is one `git add` from being committed (enforced by `bin/local/validate-tracked-ignored`). Untrack with `git rm --cached <path>`.
- **Live permission rules** — in `ai/claude/settings.json`, `Bash(cmd:*)` is literal prefix matching and `Bash(cmd *)` is a regex; a `*` written inside a `:*` prefix and a leading `~` are both matched literally, so such a rule silently never fires and the prompt it was meant to prevent keeps appearing (enforced by `bin/local/validate-permissions`).
- **Committed allow buckets stay in codepoint order** — two paths put `allow` in that order and neither touches `deny` or `ask`: `ai/claude/steps.sh` merges the registry grants in with `jq`'s `unique`, which sorts, and Claude Code writes the bucket back sorted when a session grants a permission. A tracked settings file committed in any other order therefore comes back modified with no rule added and none removed, and that phantom diff belongs to no branch — it surfaces in every worktree at once and reads as uncommitted work in each. Add a rule in sorted position rather than at the end; `bin/local/validate-permissions --fix` sorts the bucket, and the check covers tracked files only — the container mirror is generated with the managed rules deliberately in front (enforced by `bin/local/validate-permissions`).
- **Permission grants are tracked** — grants for this repo's own scripts live in the tracked `.claude/settings.json`, which every worktree inherits; `ai/claude/settings.json` is machine-wide and holds nothing repo-specific. A grant that ends up in the untracked `.claude/settings.local.json` means a rule that should have matched did not — move it, don't leave it. `bin/local/validate-permissions` fails on a local grant the tracked file already makes (including in the bare-repo container above the worktrees) — run it with `--fix` to prune those — and on a local `allow` that re-grants an `ask`-gated script, which only a human deletes. The container's own `.claude/settings.json` is generated — `otto-workbench permissions mirror` copies the tracked file's rules there so a session launched from the container loads them at all, and `ai sync` runs it; edit the tracked file and re-sync rather than the mirror. See `CONTRIBUTING.md` § Permission grants.
- **Documentation is part of the deliverable** — features, behavioral changes, and new tools must include doc updates before the PR is created. See `ai/guidelines/rules/general.md` (Comments & Documentation) for specifics.
- **PR descriptions use the repo template** — `.github/PULL_REQUEST_TEMPLATE.md` defines required sections (`## What`, `## Why`). Always structure PR bodies with these headers, whether creating via `pr create` or passing `--body` / `--body-file`. Never write freeform descriptions that omit the template sections.
- **Fix rules, not memories** — when a Claude behavior problem is identified in this repo, the fix is a rule change in `ai/guidelines/rules/` or `AGENTS.md`, not a feedback memory. Rules in otto-workbench are the single source of truth for Claude behavior and apply globally via setup. Use memory only for things that genuinely don't belong in rules (user preferences, project context, references).
- **`ai/skills/` holds skills and nothing else** — the tree is harness-neutral and installs into both `~/.claude/skills/` and `~/.agents/skills/` from `ai/skills/steps.sh`. Every consumer enumerates it with a `*/` glob, so any subdirectory added here is read as a skill: a `migrations/` directory would be installed into both harnesses as one. Migrations for this subsystem live under the harness whose path they drain.
- **`ai/pi/extensions/` holds extensions that load in every Pi session** — enumerated with the same `*/` glob and symlinked into `~/.pi/agent/extensions/` by `ai/pi/steps.sh`, so any subdirectory added here loads globally, in sessions with no repository and no environment set up for it. An extension only some runs should load goes in `ai/pi/extensions-cli/`, which is passed with `--extension` and never installed.
- **A global Pi extension must not collide with a repo's own** — Pi runs `detectExtensionConflicts()` right after extension factories return and exits 1 on any duplicate tool or CLI flag, and renames duplicate slash commands to `:1`/`:2`. Global extensions in `ai/pi/extensions/` register workbench-specific commands, flags, and tools through `_shared/extension-names.ts` (`registerWorkbenchCommand` / `registerWorkbenchFlag` for `otto-`, `registerWorkbenchTool` for `otto_`, never direct `pi.registerCommand` / `pi.registerFlag` or hardcoded string literals), import shared-contract tool names (`JOB_TOOLS`, `SUBAGENT_TOOL`) from the same module, and register shared-contract fallback tools (`jobs`, `subagent`) inside `session_start` through `_shared/fallback-tools.ts` only when `pi.getAllTools()` has no existing owner (`ai/pi/extensions/README.md` § Avoiding collisions with repo extensions; enforced by `tests/pi_extensions_install.bats`).
- **A behavioural guard is written twice, once per harness** — `ai/claude/bin/claude-bash-guard` is a PreToolUse hook and does not run under Pi; a `ai/pi/extensions/<name>/` extension is a `tool_call` handler and does not run under Claude Code. A rule that must hold everywhere needs both, sharing one threshold constant with a test that fails when they drift (`sleep-guard` is the worked example). Put the predicate in a sibling module importing nothing — the entry point imports the Pi SDK as a value, so only a module without it can be loaded by `node` in a test.
- **`ai/guidelines/rules/` holds rules and nothing else** — it is the first of the three layers `resolve_rules` merges, each enumerated with a `*.md` glob: the repo's defaults here, the `workbench.md` that `workbench-rules sync` generates under the state root, and the operator's overrides under the config root — last, so a file they wrote by hand beats both and a `.disabled` sentinel there suppresses either. Every harness installs that one merged set and reads no other harness's output — `step_claude_rules` symlinks it into `~/.claude/rules/`, `step_pi_guidelines` concatenates the always-on ones into `~/.pi/agent/AGENTS.md` — so neither depends on the other having run, and a machine with only one of them installed still gets its rules. A note or a template dropped here is installed into both harnesses as a rule. Which harnesses a rule reaches is decided by its own frontmatter — see `rules-authoring.md` § Which harnesses a rule reaches.

## Code size and test conventions

The numbers, files and validators behind the general size and testing rules.

### Code size

- A Python or shell source file under `ai/`, `bin/` or `lib/` stays within **600 lines of code** — blank lines, comments and docstrings do not count, so documenting a file never pushes it over. Those are the two languages the counter reads; TypeScript under `ai/pi/extensions*/` is out of scope until it gains a counter. `bin/local/validate-file-size` reports it. There are no exemptions: the files over the cap when the gate landed were split before it became unconditional. The budget is on what a reader has to hold in their head, not on the explanation that makes it holdable: a cap on total lines is a tax on the `ceiling:` markers and fallback comments the general rules require, and the cheapest way under any line budget is to delete the prose and keep the complexity (`general.md` § Code Quality)
- Size is a symptom, so read it as one. A file over the line is usually two concerns sharing a module or one owner spelled twice; split it along the seam the code already has — the section banner, the duplicated vocabulary, the second writer — rather than at whatever line reaches the number. Splitting by count spreads one problem across more files and makes it harder to see

### Tests

- A test failing because it reached for a tool the CI platform lacks is a portability bug in the test, not a case that needs a platform guard. Read the subject portably instead: every CI job here runs `ubuntu-24.04`, so `if [[ "$OSTYPE" != "darwin"* ]]; then skip; fi` over an assertion about a *tracked file* is an assertion that exists and never executes, on any runner. A case whose subject genuinely needs one OS — BSD `ln -sfh` semantics, launchd actually loading a plist — is the legitimate form, and says so with `# platform-only: <why the subject needs this OS>` above the `@test`. Enforced by `bin/local/validate-skip-coverage`, which reads the test body rather than the guard: the two spellings of the skip line are identical, so only the subject tells them apart
- A bats suite gets its `$TMPDIR` pin from `common_setup()` in `tests/test_helper.bash`, which every suite already calls — do not repeat the line in `setup()`. Override it only for a form the helper cannot give you, such as the `pwd -P` spelling two suites need because macOS reports `$BATS_TEST_TMPDIR` under `/var` while a canonicalising tool reports `/private/var`. Never `mktemp -d`: bats makes and removes its own scratch for every case, passing or failing, so a hand-rolled directory is one nobody collects
- Never write `rm -rf "$TMPDIR"`. bats runs `teardown()` even when `setup()` failed partway, so a setup that dies before its pin line — a failed `load`, an undefined helper, a sourced lib mid-edit — arrives in teardown with `TMPDIR` still holding the machine's real temp directory and removes all of it. Removing a path *under* `$TMPDIR` is fine; it cannot escape the pin. Enforced by `bin/local/validate-tmpdir-isolation`
- The tree lock is per-worktree but `$TMPDIR` is per-machine, so two worktrees running the suite at once would otherwise take sibling scratch roots under one parent and a sweep of that parent takes the other run's live directory. `bin/local/run-tests` gives each worktree its own `BATS_RUN_TMPDIR` for this reason — keep concurrent suite runs going through it rather than invoking `bats` directly across worktrees. The symptom when it goes wrong is not a failed assertion: the losing run reports `teardown_file failed` for tests that never ran, with a total short of the suite's real count
