# Pi extensions

Every subdirectory here except a `_`-prefixed one is installed into
`~/.pi/agent/extensions/` by `otto-workbench ai sync`, and removed from there
when it leaves this tree.
Pi discovers that directory on its own and follows symlinks into it, so an
extension is symlinked rather than copied and loads straight from the checkout.

An extension is a directory holding an `index.ts`:

```
ai/pi/extensions/<name>/index.ts
```

`index.js` and a `package.json` naming its own entry points also work — that is
Pi's rule, not the workbench's. TypeScript needs no build step; Pi loads it
through jiti. A directory with none of the three is skipped with a warning,
because an extension that cannot load is nearly always a mistake worth naming.

```ts
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async (event, ctx) => { /* … */ });
}
```

Do not start background resources from the factory — defer to `session_start`
and register an idempotent `session_shutdown` handler, or a `/reload` leaks one
per reload.

## Avoiding collisions with repo extensions

Pi loads `<cwd>/.pi/extensions/` before `~/.pi/agent/extensions/` into the same
session, runs `detectExtensionConflicts()` right after all extension factories
return, and exits 1 on any duplicate tool or CLI flag (duplicate slash commands
are renamed to `:1` / `:2`). Anything in *this* directory loads in every repo
on the machine — including repositories we do not edit that may already ship
their own extensions.

Every global extension here follows one of two rules depending on what it
registers (held by `tests/pi_extensions_install.bats`):

1. **Workbench-specific surfaces** — slash commands, CLI flags, and tools that
   belong only to the workbench — register through `_shared/extension-names.ts`
   (`registerWorkbenchCommand`, `registerWorkbenchFlag`,
   `registerWorkbenchTool`; never direct `pi.registerCommand` /
   `pi.registerFlag` or raw string literals), which automatically applies
   `otto-` for commands and flags (as `HANDOFF_SLUG` / `/otto-handoff` does)
   and `otto_` for tools. They sit in a disjoint namespace and cannot collide
   with any repo's extensions.
2. **Shared-contract fallback tools** — machine-wide defaults for standard tool
   names that a repo may ship its own richer copy of (`JOB_TOOLS`,
   `SUBAGENT_TOOL` in `_shared/extension-names.ts`) and that global guards and
   skills target — never call `pi.registerTool()` during factory load, and
   every guard/consumer imports the tool name from `_shared/extension-names.ts`
   rather than hardcoding it. Register them inside `session_start` through
   `_shared/fallback-tools.ts` (`registerFallbackTools`). Because Pi dispatches
   `session_start` in extension load order (project before user), checking
   `pi.getAllTools()` there sees every tool the repo actually loaded — regardless
   of directory name, package layout, `.pi/settings.json` overrides, or project
   trust — and yields the whole tool group when any name is already taken.

Before adding a global extension that registers a tool, command, or flag, decide
which category it belongs to; never assume a repo copy will be deleted to make
room for it.

## What does not go here

An extension only some runs should load belongs in `../extensions-cli/`, which
this step does not install. Anything in *this* directory loads in **every** Pi
session on the machine, including ones with no repository and no environment set
up for it — `review-guard.ts` lives next door for exactly that reason.

Code shared *between* the extensions here goes in a `_`-prefixed directory, as
`_shared/` does. Those are skipped by name and never installed, so the missing
entry point is not reported as a fault every sync — and a shared module that
later grows a `package.json` for its own dependencies still does not start
loading as an extension. The extensions import it by relative path
(`../_shared/statements.ts`) — but only from a module their entry point imports,
never from `index.ts` itself. Pi loads the entry point by its installed symlink
path, so a `../_shared` import written in `index.ts` resolves beside the symlink
in `~/.pi/agent/extensions/`, where nothing is installed, and the extension fails
to load in every new session. A module `index.ts` imports is loaded from its real
path in the checkout, where `../_shared` resolves. So shared code reaches an
entry point through its sibling `detect.ts`, which re-exports what `index.ts`
needs, and only the extension directories have to reach
`~/.pi/agent/extensions/`. `tests/pi_extensions_install.bats` fails on an entry
point that imports a shared module directly.

`extension-names.ts` is the single source of truth for global extension naming
and prefixed registration: `WORKBENCH_COMMAND_PREFIX` /
`WORKBENCH_FLAG_PREFIX` (`otto-`), `WORKBENCH_TOOL_PREFIX` (`otto_`), the
`workbenchCommand` / `workbenchFlag` / `workbenchTool` builders and
`registerWorkbenchCommand` / `registerWorkbenchFlag` / `registerWorkbenchTool`
wrappers, and the shared-contract tool names `JOB_TOOLS` and `SUBAGENT_TOOL`.
Neither registration sites nor guards hardcode these strings.

`inspect-wire.ts` introspects load-time tool, command, and flag registrations
across every extension's `wire.ts` under plain `node` — shared by
`bin/local/validate-prose-refs` (dynamic slash-command discovery) and
`tests/pi_extensions_install.bats` (collision-safety invariants).

`fallback-tools.ts` owns runtime fallback tool registration for shared-contract
extensions (`jobs`, `subagent`). Calling `registerFallbackTools(pi, tools)`
from `session_start` checks `pi.getAllTools()` and registers the group only
when none of its tool names is already registered, preventing both load-time
`detectExtensionConflicts()` crashes and half-registered tool groups.

`wait-guidance.ts` is the refusal alternative sleep-guard and background-guard
share: `job_start` when `getActiveTools()` lists it *and* the session is not
json/print, otherwise a foreground bash call bounded by the tool's timeout.
A json/print process exits at the end of the turn, so naming `job_start` there
— even when the tool is listed, as it is in a default subagent — points at work
that cannot outlive the process.

`github-writes.ts` answers whether a command writes to GitHub: an in-process
superset pre-filter, then `ai/bin/owners-check --classify` for the verdict, so
the Python classifier stays the only copy of the write shapes. Anything but exit 0
with exactly `read` on stdout — missing, crashed (an uncaught exception exits
1), timed out, unexpected output — counts as a write. The checker is the
checkout's `ai/bin/owners-check`, or an `owners-check` on PATH when the
extensions run from somewhere without one. `runOwnersCheck` is the one runner
and timeout every owners-check call goes through.

upstream-guard is the owner boundary, in every session mode: for a command the
pre-filter matches it runs `owners-check --cwd`, which allows reads and decides
whether a write's target is one of our owners (`github.owners`) and whether its
published text names an owner in a different group. A refusal, or a check that
could not run, blocks the command. The user's overrides for publishing anyway
are never honoured here; an agent command that names `WORKBENCH_ALLOW_UPSTREAM`
or `WORKBENCH_ALLOW_CROSS_REF` is refused.

The same check covers the Pi tools that publish without bash
(`gh_pr_post_comment`, `gh_pr_reply_comment`, `gh_pr_bulk_reply`): `tool-calls.ts`
writes each body to a temporary file and asks `owners-check` about the
equivalent `gh api` call run from the session's directory, so every remote there
must be in one group and every body must stay inside it. The tool names are a
list in `tool-calls.ts`; a new publishing tool upstream is unguarded until listed.
The Linear write tools' text fields (`LINEAR_TEXT_TOOLS`, including a release `version`) go to `owners-check --text`,
judged against the group of the session's checkout. oneshot-publish-guard refuses both sets in one-shot
sessions. `job_start` commands are
checked through `tool-calls.ts` too: `upstreamRefusal` on `input.command`, using
`input.cwd` when supplied.

review-thread-guard refuses the ways of answering a PR review thread that bypass `pr comments`: the
`gh_pr_reply_comment` and `gh_pr_bulk_reply` tools, a raw `gh api` reply to a review comment, and a
hand `resolveReviewThread`. It also adds a guideline to the two reply tools, whose own guidelines say
to prefer them. `gh_pr_post_comment` is not refused. Applies in every session mode; Claude Code gets
the bash half from `claude-bash-guard`.

pr-background-guard refuses a foreground `pr`, standalone `review` or waiting `otto-queue` (`run`, `wait`,
`submit --follow`) in an interactive session (only `-h`, `--help`, and
`--tool-schema` stay in bash, plus non-waiting `otto-queue` subcommands),
coerces a `job_start` of those programs to `timeout_minutes: 0` (Pi's default
is 30 minutes), and injects that rule as a `bash` tool guideline via
`before_agent_start`. One-shot and subagent sessions keep foreground. Claude
Code's twin is `ai/claude/bin/claude-bash-guard`.

## agent-worktree

Publishes the worktree an interactive session works in on its herdr terminal
(`hc label $HC_TERMINAL_ID otto.worktree=<path>`), so Open session's adopt-pane
in `_lib/run_session.js` can take an agent pane in the checkout, and claims that
reached worktree for the session. `tool_result` for bash, edit and write sends a
Claude-shaped payload (`detect.ts` `payloadFor`) to `ai/bin/report-agent-worktree`
unawaited; `session_start` sends `--clear`. Every `tui` session (`shouldReport`);
herdr is only required for the label — the hook skips labelling without one.
Subagents and `pr` pipeline sessions (`json`/`print`/`rpc`) neither claim nor
label. The hook env carries the session pid only when `claimsWorktree` is true.
The hook is the one writer shared with Claude Code's `PostToolUse`/`SessionStart`
entries in `ai/claude/settings.json`; which worktree a call targeted is
`ai/lib/pr/agent_worktree.py`'s answer, and `tests/pi_extensions_agent_worktree.bats`
feeds both payload shapes through it. A feature, not a guard: its Claude Code twin
is those settings entries.

## run-session

The pi session of one `pr batch` run (`pr batch session RUN_ID`,
`ai/lib/batch/run_session.py`) or of one PR target (`pr target session`,
`ai/lib/batch/target_session.py`). It does nothing unless the session already
holds a `workbench-run` entry (so `/resume` and `pi --session` keep working; the
entry's `kind` says which, and one without a `kind` is a batch run) or was
started as an own session: the kind's directory variable set *and* its session
id (`batch-<run-id>`; for a target, `WORKBENCH_SESSION_ID`). The variable alone
is not enough — every pi the session dispatches through `pr … --fix` inherits
it. The kind table in `_shared/run-dir.ts` is the one predicate and the one
place the two differ (variables, ids, `pr` argv, wording); a test fails when a
literal naming either kind appears elsewhere in `run-session/` or `session-lock/`.

This is a deliberate exception to the `extensions-cli/` rule in AGENTS.md: it
loads in every Pi session because `pr batch session` starts pi with no
`--extension`, and `/resume` and `pi --session` carry none either. Do not move it
to `extensions-cli/`; it stays inert unless the entry or env and session id match.

- **History.** `<run-dir>/events.jsonl`, written only by Python, is filed as
  `workbench-run-history` entries: a per-PR timeline, one line per step, the
  last 12 lines per PR per block with older ones folded into a count. Custom
  entries never reach the model; the system note points it at the file.
- **Now.** `pr batch report RUN_ID --offline --format json`, each finding with
  its latest `decision`, sent as a `workbench-run-now` custom message — custom
  messages are model context. It is rebuilt before every turn and re-sent only
  when it changed. Opening a session never starts a turn.
- **Cursor.** How far the history has been shown (a byte offset) and Now's
  digest are filed as `workbench-run` entries; the latest on the branch wins.
- **`record_decision`** runs `pr batch note` (a target: `pr target note`), the only writer of a `decision`.
  A decision changes no item state.
- **System note.** The `workbench_run` prompt section says what the session is
  for and that nothing is pushed unless the operator says so.

`events.ts` and `now.ts` import nothing, `session.ts` only the kind table; `detect.ts` adds node
built-ins; `wire.ts` holds the handlers with SDK types only, so
`tests/pi_extensions_run_session.bats` drives them with a stand-in `pi`.
`index.ts` only adds pi-tui's `Text`. It is a feature, not a guard, so it has
no Claude Code twin.

session-lock records no claim in a run's or target's own session
(`claimsWorktree` in `_shared/run-dir.ts`): its cwd is the run's checkout or the
target's worktree, and a claim there would make `--fix` steps refuse the tree
they edit. agent-worktree uses the same predicate before putting the session on
the hook env. A target session's system note forbids direct file edits, since
the exemption removes the guard against a fix pass committing over them.

## model-router

`workbench/auto` routes each parent request to `models.deep` / `models.standard`
/ `models.light`. Each conversation pins to the vendor of its first completed
reply (`vendor.ts`), which cannot be deferred: the transcript then holds that
vendor's provider-specific content. Turn 0 is routed by the deterministic signals
alone (`/skill:<name>`, deep phrases), with no model call, so a free-form opener
starts on `standard`; when it turns out to be planning work the router offers
`/otto-handoff deep`. In-session planning signals cover `/skill:<name>`, `read`,
read-only `bash` viewers (`detect.ts`), and `write` calls to plans, specs, or session
postmortems (`route.ts`). A phase that wants another vendor's tier stays on the
first same-vendor fallback (`deep → standard → light`, `light → standard → deep`,
`standard → deep → light`) or `previous`, never crossing mid-thread. A
`session_start` notice fires when the tiers span vendors, and a substitution
notice fires at most once per `(phase, vendor)` pair. `/model` and `Ctrl+P`
revert a cross-vendor switch on a non-empty branch and point at `/otto-handoff` or a
subagent. `/otto-handoff <target> [goal]` (`handoff.ts`) summarises on the current
physical model and opens a fresh linked session on the target; an empty branch
switches in place. After settlement, a substitution offers `/otto-handoff <tier>`
once per `(phase, tier)` pair, and accepting that offer keeps the replacement
session on `workbench/auto` seeded to the target phase so later phase flips can
offer the handoff back. Hyphen-bounded nicknames in `latest.ts` resolve
`neon` to `gemini-4-neon`. The same extension also owns subagent model names: a `tool_call`
for `subagent` rewrites slash-free aliases (`opus`, `grok`, `gemini`, Superpowers
tier words) onto the matching `models.*` target unless the user named that alias
on this turn, and `before_agent_start` replaces the vendor grok/gemini/opus
`<rules>` with bullets that name the live tiers. A model the user named on this
turn (`opus`, `opus-5.5`, an id) resolves to the newest matching `provider/id`
Pi serves, or exactly the named version, and blocks the call with a reason when
none does (`model-router/latest.ts`). `provider/id` values pass through. The rewrite lives in `model-router/subagent.ts`; the `config models`
reader is `_shared/tiers.ts`, which session-brief uses for the light tier too.
**Backups.** `models.backups.<tier>` (`config models` prints `backups` and the
`failover_markers` it classifies errors with) is where a failed request goes
next. The patterns are the Python pipeline's own (`agent/failover.py`
`marker_sources`), compiled in `failover.ts`, so the router and the pipeline
read a message the same way; `tests/fixtures/failover_classifier_cases.json` is
the one table both are held to. A provider-side failure — quota, overload, a
5xx, a model not served — records the failed model in a per-prompt `tried` set,
and `route()` then answers with the first untried model of that tier's chain
(`failover.ts` `nextCandidate`), then the other tiers' in the fallback order
above, on the conversation's own vendor only. Pi retries some errors itself,
and `route()` sees those as `reason: "retry"`; it does not retry Vertex's
`Quota exceeded`, a 404 or xAI's bare "currently at capacity", so
`agent_before_settle` drops such a reply from the context (`context_edit`) and
continues, and the next `route()` skips the model in `tried`. `tried` is
cleared on a new prompt, a session start and a completed turn, never in
`route()`, so a turn makes at most one failover per model. A `subagent` result
is the other extension's to produce and cannot be re-run from here: `tool_result`
appends a note naming the next backup as `provider/id`
(`subagent-failover.ts`), which the parent model is left to follow; subagents are
separate processes, so that backup may be on another vendor. Backups are read
from `config models` only after a request has failed, once per process
(`loadFailover`).

`wire.ts` holds the handlers with SDK types only so the model-router bats suites
load it under plain `node`; `index.ts` supplies Pi's runtime imports.

## vertex-claude

Registers the `google-vertex-claude` provider in every session, so the Claude
models the workbench's tiers name work in any repository. Pi has Gemini on
Vertex built in but no Claude on Vertex; this extension takes Anthropic's
transport from pi-ai and re-addresses each request to Vertex's
`:streamRawPredict` URL.

Auth is ambient, with no login: a credentials file (`GOOGLE_APPLICATION_CREDENTIALS`,
else gcloud's application default credentials) and a project (`GOOGLE_CLOUD_PROJECT`,
`GCLOUD_PROJECT`, `ANTHROPIC_VERTEX_PROJECT_ID`, else the file's `project_id`). The
location is `VERTEX_REGION_<MODEL>`, then `CLOUD_ML_REGION`, then `global`, as in
Claude Code. Only `authorized_user` and `service_account` credentials are handled.

The model list is derived from pi's built-in `anthropic` catalogue (`models.ts`).
`auth.ts` fetches tokens, `location.ts` builds URLs, `fetch.ts` rewrites requests.
Tests: `tests/pi_extensions_vertex_claude.bats`.

## clear-command

`/otto-clear` starts a new session with an empty
context — Claude Code's `/clear`, equivalent to `/new`. It carries the `otto-` prefix
every global command does, so a repo's own `/clear` is never renamed to `clear:1`.

## session-brief

Keeps a title and a short TL;DR on every interactive (`tui`) pi session, with the
worktrees and PRs it touched, so a session can be closed and found again from the
Sessions herdr panel. json/print (subagents, `pr` pipeline runs) and rpc sessions
are left alone (`shouldBrief`).

- **When.** `agent_settled` arms a 2-minute timer that `input` and `agent_start`
  cancel; when it fires, and on a `session_shutdown` other than `reload`, a brief is
  written — but only when an assistant message follows the last brief
  (`needsBrief`). A killed session keeps its last idle brief. A clean exit waits up
  to 20 s for the final one.
- **What.** The recent turns (user and assistant text, bash commands, newest
  12 000 characters) go to the `light` tier from `config models` through
  `ctx.modelRegistry.complete`, which answers `{title, tldr}`. Worktrees and PRs
  are mechanical, from `pi-sessions facts` (`ai/lib/pi_sessions/facts.py` over the
  session file, `pr.agent_worktree` for worktrees, the cached `pr board` listing
  for each worktree branch's open PR, plus PRs its `pr` / `gh pr` commands or the user's prompts named).
  Per-model spend is rolled up from the session entries' `usage.cost` and from
  subagent `details.results` (each result's model). Consult is not included.
- **Where.** A `session-brief` custom entry `{title_set, name, tldr, worktrees, prs,
  at, spend}` in the session file; custom entries never reach the model. `spend`
  is mechanical (`_shared/spend.ts` over entry `usage.cost` and subagent
  `details.results`), not the light-tier
  brief. The title goes
  through `pi.setSessionName()` only when the session is unnamed or still carries
  the title this extension last set (`title_set`); a name a person chose is never
  touched, and the TL;DR always refreshes.
- **PRs in the name and footer.** Each recorded PR carries `acted`: true when the
  session changed or published it (`pr create|update|comments|fix|push|…`,
  `gh pr merge|edit|…`, a PR on the branch of a worktree it worked in, or a PR the
  person named in a prompt of at most 2000 characters — a URL, `owner/repo#N` or `#N`), false
  when it only looked (`gh pr view`, `pr status`, a URL in read output). The PRs
  with `acted` (a brief written before the field counts) are what the session "is
  working on", and the panel's tags still list every PR. They are shown two ways,
  both mechanical (`prLabels` in `detect.ts`), never the light tier's words:
  - a prefix on the auto title, `#412 #418 · Fix retry in pr update` (`repo#412`
    when they span repos; four, then `+N`), recomputed each brief — `title_set`
    holds the whole prefixed name, so a name a person chose still gets no prefix;
    the title cap applies to the model's part only;
  - the footer status key `prs` (`PRs #412 #418`), set when a brief is written and,
    on `session_start`, from the last brief of a resumed session.
- **Live marker.** `session_start` runs `pi-sessions live --pid … --session-file …
  --session-id … --cwd …` (marker under `<state>/pi-sessions/live/`, and
  `otto.session=<id>` on the herdr terminal). A new pi session file is not flushed
  until the first message, so the id and cwd are passed explicitly; `session_shutdown`
  clears the marker. `pi-sessions list` reads RSS and idle for live sessions through
  it, and finds a pi started before the extension by cwd and start time.

`detect.ts` imports node built-ins only; `wire.ts` holds the handlers with SDK
types only, so `tests/pi_extensions_session_brief.bats` drives them with a
stand-in `pi` (`tests/pi_session_brief_fake.mjs`). It is a feature, not a guard;
its Claude Code twin is deferred by a `ceiling:` in `index.ts` until Claude Code
sessions run on the agent hosts.

## subagent

Registers the `subagent` tool in every Pi session, delegating isolated tasks to
`pi --mode json -p` subprocesses in single (`task`), parallel (`tasks`, max 8,
4 concurrent), or sequential chain (`chain` with `{previous}` substitution)
mode. Each child runs in its own process group with a 300 s stall timeout
(`PI_SUBAGENT_STALL_TIMEOUT_MS`), optional `maxTurns` / `maxCost` caps,
persisted transcripts under `~/.pi/agent/sessions/subagent-*.jsonl` (retained
deliberately, like Pi's main session transcripts, so truncated outputs and
postmortems can inspect them; flat naming keeps them out of `pi-sessions` /
`discover_sessions`), and
`--exclude-tools subagent` when `tools` is omitted so children cannot fork
recursively.

`details.mode` and `details.results` match `_shared/spend.ts` (per-model spend
rollup) and `model-router/subagent-failover.ts` (pre-spawn and provider-error
backup directives). Registration runs inside `session_start` via
`_shared/fallback-tools.ts` so a repo that ships its own `subagent` tool takes
precedence cleanly with no load-time conflict error.

`runner.ts` imports Node built-ins only and `wire.ts` imports SDK types only,
so `tests/pi_extensions_subagent.bats` drives both under plain `node`.

## jobs

Registers `job_start`, `job_list`, `job_output`, `job_extend`, and `job_kill`
in every interactive Pi session inside `session_start` via
`_shared/fallback-tools.ts` when no project-local extension already registered
any of them. Each job runs `/bin/bash -c <command>` in its own POSIX process
group with combined stdout/stderr streamed to a temp log file, defaulting to a
30-minute deadline (`timeout_minutes: 0` disables it) that sends `SIGTERM`
before escalating to `SIGKILL` after 5 s, and posts a `followUp` completion
message with the honest exit code and output tail.

One-shot sessions (`json` / `print`) skip registering the `job_*` tools on
`session_start` (hiding any already-owned ones and refusing `job_start` if
called). Repeat `job_output` on a still-running job and unchanged repeat
`job_list` while any job is running are refused as polls (matching
`postmortem_events.py`'s `is a poll.` pattern). Registers no slash commands and
touches UI status / temp dirs only after its own `job_start` runs, so a repo's
project-local `jobs` extension takes precedence cleanly with no collision.

`manager.ts` imports Node built-ins only and `wire.ts` imports SDK types only,
so `tests/pi_extensions_jobs.bats` drives both under plain `node`.

## subdir-agents

Loads a subdirectory's context file when the session first reads, edits or
writes a file under it. Pi loads `AGENTS.md` / `CLAUDE.md` from the cwd and its
ancestors at startup only, so one in a subdirectory reached later is never seen.
On a successful `read`, `edit` or `write`, `tool_result` walks from the file's
directory up to, but not including, the cwd, takes the first of
`AGENTS.override.md`, `AGENTS.md`, `AGENTS.MD`, `CLAUDE.md`, `CLAUDE.MD` in
each, and appends them (outermost first) to that result in a
`<subdirectory-context>` block. The system prompt and message history are never
rewritten. Paths outside the cwd (including through symlinks), `.git` and
`node_modules` are ignored; a file is capped at 50 KiB and one result at
100 KiB, with a truncation note. Touching a context file itself marks it loaded
without repeating its body.

Each file is injected once per session. The `context` handler forgets a file
whose carrying result has left the transcript (resume pruning, compaction), and
`session_start`, `session_compact`, `session_tree` and `session_shutdown` clear
the record. Registers no tools, commands or flags; `detect.ts` imports Node
built-ins only, so it is tested under plain `node`.

## Overriding one

`~/.config/workbench/overrides/ai/pi/extensions/<name>/` replaces the extension
of that name, and `<name>.disabled` beside it suppresses the shipped one. Same
layering as `ai/skills`.
