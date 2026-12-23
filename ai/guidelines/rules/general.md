# General Coding Principles

## Workflow

- For decisions with meaningful trade-offs, present alternatives with a recommendation and wait for approval
- Always ask for confirmation before architectural decisions or significant changes
- When the user references a broken script, tool, or automation, fix the script's code — don't manually perform the action it was supposed to automate
- Implement the practical fix before deep-diving into upstream or third-party source code. Ask before spending time on root-cause analysis in code you don't own
- Before creating, editing, searching or closing an issue, load the `issue-tracker` skill: it says which tracker this repo uses and how to file to it. The SessionStart `Issue tracker:` line names the provider; never infer one
- `pr create --draft --skip-review "<reason>"` quotes the user's own words, never your judgement; skip only when asked (`self-review/SKILL.md` § Before PR Creation)
- Never put a bare `timeout <seconds>` wrapper around a long `pr review --self --fix` (`subagents/SKILL.md` § Implementation)
- At session start in a repo, check `~/.local/state/workbench/reviews/` for a self-review of this branch (`self-review/SKILL.md` § Session-Start)
- When implementation on a branch is complete, load `finishing-a-development-branch` and open the draft PR. Do not wait to be asked
- The turn that finishes the implementation ends with a PR URL, or with the failure that stopped `pr create`. It never ends with an offer or a question about opening one ("want me to open it?"). A `git.local.md` rule that names the invocation (`pr create --draft --skip-review`) is the authorization to run it. Pause only for a red suite or a stale base, as the skill says

## Upstream Repositories

A repository, framework, or library we do not own is never where a bug is assumed to live. When a dependency misbehaves, the cause is almost always our usage of it, and an upstream issue or PR built on that misreading wastes a maintainer's time and puts our mistake on public record.

- Never open an issue, a PR, or a discussion on a repo outside our own organizations, and never comment on one, without the user's explicit approval for that specific filing. Drafting the text is fine; posting it is the user's call
- Before even proposing an upstream filing: read the dependency's docs and changelog for the version we run, check we are on a current release, search the upstream tracker (open *and* closed), and read the upstream source along the failing path
- Prove it is not our misuse with a minimal reproduction outside our code — a fresh project, the documented invocation, nothing of ours in it. If the bug only reproduces through our code, it is our bug until shown otherwise
- State, for every way we could be misusing it, what rules that out. "Looks like an upstream bug" with no reproduction is a hypothesis about our code
- When the due diligence finds our misuse — the expected outcome — fix our code and say what the misreading was. Do not file upstream to ask for a clearer error or a doc change unless the user asks
- A workaround for a genuine upstream bug goes in our code with a `ceiling:` comment naming the upstream issue as its trigger
- Enforced by `claude-bash-guard` (Claude Code) and `upstream-guard` (Pi) via `owners-check`, including the PR comment tools and Linear write text. Unconfigured `github.owners` refuses every GitHub write. `WORKBENCH_ALLOW_UPSTREAM=1` is the user's override; an agent command that names it or `WORKBENCH_ALLOW_CROSS_REF` is refused

## Cross-Group References

Nothing published from a repo — to GitHub or Linear — references an owner in a different `github.owners` group than the one it is published to. GitHub turns such text into a "referenced this" event, which is how one group's work becomes visible from another.

- A reference is `owner/repo#N`, `owner/repo@sha` (7–40 hex), a `https?://HOST/owner[/…]` URL on github.com or a configured host, or `@owner` at a word boundary. A bare `#N` is not a reference. Only configured owners count; upstream names stay allowed
- A login listed in a group is an owner like any organisation, including the `@reviewer` attributions `pr comments` writes into its summaries. List organisations, not a personal login you also use on the other group's repositories
- Tag messages are not scanned; `pre-push` reads the commits a push carries
- A refusal names the offending references and groups. Reword to drop the reference, or ask the user to publish it
- The user's override is `WORKBENCH_ALLOW_CROSS_REF=1` (exactly `1`), for user-run paths only; never honoured by the guards, and an agent command that names it is refused
- Enforced by the same guards as above (scanning the command text and any body files), `gh.client`, Linear create/update, and the global `commit-msg` (advisory) and `pre-push` (the gate) hooks. `--no-verify` or a repo-local `core.hooksPath` skips the hooks, but every push the workbench makes runs the check itself

## Choosing What to Recommend

The recommendation is the option you would still defend a year from now, not the one with the smallest diff. Size, effort, and "fewest files touched" are costs to state, never reasons to choose.

- Before recommending a fix, ask what let the defect happen and whether the option removes that cause or only this instance. Two matchers that must agree, two error paths for one condition, a value computed in two places: making them agree today leaves them free to drift — the structural fix makes the disagreement unrepresentable (one matcher, one sentinel, one owner)
- Check every option against the codebase's written conventions (ADRs, the repo's AGENTS.md, the pattern siblings follow) and say which each option honours or breaks
- Verify the claims an option rests on. "Everything else does X" is a grep, not a memory
- If the long-term fix is larger than the task, present it as the recommendation with its size and what it touches, and offer the smaller fix as the alternative. Scoping down is the user's call
- The reuse ladder and `reuse.level` govern how a chosen design is *built*, never *which* design to recommend
- "Long-term" means removing the cause of a defect that exists, not preparing for ones that might (§ Solve the Confirmed Problem)

## Symptom vs cause

Do this while debugging and planning, not only when options are on the table.

A change that stops this instance and leaves the cause representable is an interim patch, not the recommendation. Name what let the defect happen. If that is a fallback, a second writer, or a contract that prints an unsafe command, the fix is there.

The root fix is the smallest change that makes the bad state unrepresentable, not a new layer around it. If the better direction is broader than the task, present it as the recommendation and offer the local patch as the interim; do not ship the patch as the end state without saying so. A greater cause still needs evidence from this failure — unobserved scenarios are speculation.

## Solve the Confirmed Problem

Design for what is true now: the failure that was reproduced, the requirement that was stated, the caller that exists.

- Every addition must trace back to evidence: a reproduced failure, a stated requirement, or code that exercises it. "What if X", "in case we later need Y", "to be safe" are not evidence
- No abstraction without a second real consumer. No config knob, flag, plugin point, retry, cache, fallback, or extension hook for a case nobody has asked for
- Diagnose the failure in front of you. Name the hypotheses you have evidence for, test them, and stop at the one that explains the symptom
- Give an unconfirmed risk one line with what would confirm it, and let the user decide
- When something is deliberately left simple, a `ceiling:` marker with its trigger is the whole answer
- A finding that turns on a hypothetical input or environment is a question, not a must-fix

## Planning

Before code changes, walk this ladder — stop at the first unmet gate:

1. **Scope clear?** — target branch/worktree, what's in scope, and desired depth must all be unambiguous. If not, ask before acting
2. **Plan needed?** — for multi-step modifications, present options with pros/cons and a recommendation (the root fix, § Symptom vs cause). Wait for approval
3. **Plan verified?** — verify every API, method signature, and constant referenced against the actual codebase. Plans are written before reading code — specifics will be wrong
4. **Build** — each phase an independently committable, shippable state. If too large for one commit, split it

Plans describe *what* and *why* — not implementation details.

Plans and specs live in the repository's **workspace**, which is not inside any checkout. Run `resolve-workspace` for the path (`<container>/workspace`) and write plans to `plans/<slug>.md`, specs to `specs/<slug>.md`, prototypes to `prototypes/<topic>/v<N>/` (made by `prototype new`; see the `prototype` skill). Never derive the path yourself. `resolve-workspace` exits 1 on an ordinary clone: convert it with `wt-init` rather than writing to `<repo>/workspace`. Nothing else goes in the workspace: PR descriptions, review replies, issue bodies, patches and scratch files go under `/tmp/workbench/`.

- Name is `<slug>.md` (lowercase kebab-case, no date prefix, no `-plan`/`-spec`/`-design` suffix) and opens with a frontmatter block (the superpowers templates omit it — add it): `status` (`draft`, `approved`, `in-progress`, `shipped`, `parked`, `superseded`), `branch` (comma-separated names, `not-created`, or `n/a`; always present), `created` (`YYYY-MM-DD`). Optional: `spec: <slug>.md`, `prototypes: <topic>`, `pr` (required once `shipped`). `not-created` is invalid once `in-progress` or `shipped`
- Keep it true: set `in-progress` and the branch when you cut it. `finishing-a-development-branch` records the PR with `plans set --branch <branch> --pr <N>`. `plans sync --apply` (also run by the maintenance timer) sets `shipped` from GitHub
- Finished (`shipped`, `superseded`, `parked`) documents move to `plans/archive/` and `specs/archive/` with `plans archive` (dry run unless `--apply`), on request or when a batch of work closes. Never delete them
- A plan's out-of-scope section names the issue tracking each entry (`issue-tracker/SKILL.md` § Writing an issue (any tracker)). An entry with no issue is dropped, not deferred
- `workspace-guard` (Pi) and `claude-edit-guard` (Claude Code) refuse a plan or spec written inside a worktree (including `docs/superpowers/specs/`) or a malformed write in the workspace, and print the schema. An Edit cannot be judged, so re-check the block after editing

## Code Quality

Reuse ladder — stop at the first rung that solves the problem. It decides how to build the chosen design, not which design to choose:

1. **Already in this codebase?** Reuse it — grep sibling files, shared libs, and helper directories first
2. **Stdlib / language built-in?** Use it
3. **Already-installed dependency?** Use it
4. **One line?** Write it inline — don't extract a function or file for it
5. **New utility function?** Write the minimum
6. **New dependency?** Justify it

- Match on boundaries, not substrings — a path suffix check needs a separator (`/` or `Path.parts`); a pattern against structured text needs an anchor (`^`, `\A`, or a parse). Bare `endswith`/`contains` treats `myhandler.go` as `handler.go`. A separator on one end is not a boundary: `startsWith(name + "-")` still matches `name-pro-123`. Anchor both ends or match the parsed structure
- Never violate SSOT or DRY — if data or logic has a single owner, reference it. Before adding a constant, config value, or pattern, check it does not already exist. That includes a predicate re-checked in another layer, a hand-copied template or CIDR block, and one fact in two enums. Derive the copy from the owner; where impossible, add a test that fails when the two disagree
- When renaming a service, endpoint, or wire format, or changing a signature, audit all references, including files the PR did not touch: grep every caller, doc comments, inline examples, network aliases, Helm/Pkl defaults, env var values, test fixtures, generated config
- When changing a wire format (subjects, event schemas, API contracts), document deployment ordering in the PR description — which services deploy first, whether simultaneous deploy is required, what breaks during rollout
- Never swallow errors silently — propagate them or return an explicit error. Lookups on external data (DB, API, user input) use safe-access patterns (comma-ok, `.get()`, `in`) and handle the missing key. Classify before mapping: an infrastructure failure (unavailable, deadline, pool, transport) is never turned into a domain answer (not found, denied, 'below threshold', 'no fee', 'skip this row'). A permanent failure is never retried as transient. Classify by the callee's specific sentinel or exit code, not a coarse category two causes share. A call that returns success without observing the effect (destroy after a failed connect, a canary that wrote nothing, a sweep that caught every error and exited 0) is the same bug. A `catch { return x }`, an unknown identifier mapped to a default, or an ambient env var that skips the configured path is a fail-open. Unrecognized values error; they do not pick a neighbour
- A read bounded by a page size or row cap either follows the cursor to the end or tells the caller it stopped (a truncation flag, a total, or an error before any output). A page loop proves the cursor moved: an unchanged `next_page_token` is an error. A missing expected key treated as zero records is silent truncation
- Validate an input where it enters, not where it is used. Check the whole input contract at the top, before the first branch or early return — an early return for a legitimate case (grace period, empty set) must not skip the cross-field checks below it
- Functions that format, serialize, or report on a value must not mutate the argument — return a new structure
- Never take the first element of an unsorted filesystem listing (`glob`, `Path.glob`, `os.listdir`, `Path.iterdir`) — directory order is filesystem-dependent. Sort first
- Never use a process-randomized hash (Python's `hash()`) for an ID, cache key, or cross-run match. Use `hashlib.sha256`, a normalized slug, or a composite key
- Update state, settings, and manifest files by writing a sibling temp file and replacing atomically (`os.replace`, `mv` on one filesystem), never an in-place truncating write. Remote POSIX host: write a sibling temp, verify hash and mode, then `mv`. Object stores (S3, GCS, R2): PUT is already atomic at the key — verify with checksum headers; never mimic `mv` with copy+delete
- A scanner, validator, or linter that inspects a tree must discover recursively (`os.walk`, `Path.rglob`, `find`) — a flat `listdir` exempts every subdirectory
- Fix review findings in the current PR. Defer one to a tracking issue or follow-up PR only with the user's explicit agreement — ask, don't assume. Filing an issue for work you could do now *is* that deferral: the test is whether the work is done, not whether it is recorded. A dispatched subagent reports a deferral to its parent rather than filing
- When automation fails partway, make it idempotent and re-runnable rather than adding checkpoint/retry/resume logic
- When a linter flags a file the change set touched, fix every violation in that file, not only the one that failed. Violations in files we did not touch are out of scope
- Size is a symptom: a file over a size cap is usually two concerns or one owner spelled twice. Split along the seam the code already has, not at the line that reaches the number
- Never delete or move a spec, plan, doc, or test file to get past a failing pre-push or pre-commit check. Fix the violation, or stop and ask

## Working With AI Agents

- Everything an AI produced is a claim until checked against the artifact: a subagent's summary, a review's "no findings", a fix pass's tally, an AI-resolved merge or rebase, a plan's citations. Read the diff, run the gate, re-check the citation (`subagents/SKILL.md` § Reading the result, `self-review/SKILL.md` § The Summary Is a Claim About the Tree, `testing.md` § Reading a Suite Result)
- Before delegating to a subagent or another AI agent, load the `subagents` skill. A delegated task is held to the same rules as work done directly
- Record what a session learns about how a model, agent, tool or gate behaves in the tracked rule or skill that owns the subject, in the open PR when there is one (`subagents/SKILL.md` is the default home; `workbench-rules add` is only for facts true of this machine alone). A fact left in chat is relearned next session. A finding about a specific model carries a date, the tool it was seen through, and when to re-check it

## Waiting on Background Work

- Start background work through the harness's job facility — `run_in_background` under Claude Code, `job_start` under Pi — never a standalone `&` or `nohup`
- A harness job is not admission: it runs the command without asking the queue. Heavy work goes through `otto-queue submit --class heavy -- CMD`, then `otto-queue wait <id>` as a background job (foreground in a one-shot session). Exit 75 = still queued, wait again. A `stuck:` notice (exit 1) is not 75: the worker is alive and not claiming an older job, so waiting again does nothing. `Waiting for room: behind another entry` means read `otto-queue status`. Do not `--no-queue` because a wait timed out; only after that diagnosis, or when the user says ship anyway. In a `queue.heavy_repos` repo, `claude-bash-guard` and `queue-guard` refuse heavy commands that skip it
- Inside an `agent` job (`OTTO_QUEUE_CLASS=agent`), heavy commands and hook-on `git commit`/`git push` use `otto-queue run --ticket --class heavy -- CMD`. In an interactive session `otto-queue run`, `wait` and `submit --follow` are background jobs like `pr`, started with `timeout_minutes: 0`, including hook-on `git commit`/`git push` in a listed repo
- Never `sleep` ten seconds or more to wait for work that reports its own completion; do other work or end the turn. A short `sleep` for a server to bind its port is fine
- Never poll: re-reading a running job's output on a timer costs a tool call each time to learn what the completion message says once. Do not redirect a background run's output into repo files to read back later
- To see what a long run is *doing*, read its structured record (`otto-log show <invocation>`), not its console tail
- In a one-shot session (print/JSON mode, a subagent, `claude -p`) the turn's end is the process's exit: run work in the foreground and finish it first
- Interactive sessions never run `pr`, standalone `review` or a waiting `otto-queue` command in foreground `bash`: use `job_start` with `timeout_minutes: 0` (Pi) or `run_in_background: true` (Claude Code). Only `-h`, `--help`, `--tool-schema`, and one-shot/subagent sessions stay foreground
- Never set a finite `job_start` `timeout_minutes` (or Claude Code's equivalent) on `pr review`, `pr create`, `pr update`, `pr push`, or `git push` — a harness timeout kills the process group mid-push or mid-review. Use `timeout_minutes: 0`
- Omit the bash tool's `timeout` on `git`, `pr`, `wt`, `review`, test suites, and `bin/local/` scripts. Pi's bash `timeout` is seconds and SIGKILLs the process group, stranding git lock files, so never use it as the bound for anything that writes git state or runs a suite. Bound with `timeout <seconds> <cmd>` inside the command or `job_start timeout_minutes` (both SIGTERM first). Check the unit: harnesses differ on seconds, minutes, and milliseconds
- A job's completion notice is only as honest as the command's exit status: a trailing `; echo "EXIT=$?"` makes a failed suite read as "succeeded". Let the runner be the last thing the command does (`testing.md` § Reading a Suite Result). Believe the notice over your own summary; re-read the status rather than caveat a false green
- When nothing reports completion, say so rather than guessing a duration

## Debugging

On failure, diagnose in this order — do NOT retry with variations:

1. **Root cause** — investigate why, not just what. Resource limit hit? Find the consumer, don't raise the limit
2. **Diagnostics** — was the diagnostic path sufficient? If you manually reconstructed data that should have been persisted, add instrumentation as part of the fix
3. **Persist** — structured files (JSON) over transient console output; surviving successful runs, not just failures

## Code Style

### Types Over Tuples
- Never return a new tuple carrying more than one piece of business data — use a frozen dataclass, struct, or the language's equivalent. A tuple cannot gain a field without breaking every call site, and forces callers to learn field order
- The language's error convention is not a tuple in this sense: Go's `(T, error)`, comma-ok reads and assertions stay. This governs a return carrying two pieces of *data*
- Never widen an existing tuple return with another field; convert it to a type. Give the type a predicate that reads honestly at the call site (`result.ok`) rather than making callers infer status from empty fields
- Pre-existing tuples you are not otherwise touching stay as they are

### Enums Over String Literals
- A fixed set of named states is an enum, not string literals. When persisted or sent over a wire, keep the string values stable so existing state still loads

### Comments & Documentation
- Comments are production-ready and go above the line, never inline
- A change to a contract is not done until the sentences stating the old contract are gone: grep doc comments, READMEs, proto rpc comments, skill `description:`/`trigger:` frontmatter, and test comments. Mark superseded ADRs rather than rewriting them
- Do not add comments that exist only to explain what a prompt change did
- Never cite an issue or PR number in a code comment as provenance for a past bug — state the behavior the code guarantees. A number is warranted only for a live signal (a `ceiling:` trigger, a TODO pointing at pending work)
- When a commit message or PR body cites an issue, file the issue first and cite the number it was given
- Silent fallbacks and defense-in-depth patterns require a comment explaining intent
- Mark deliberate simplifications with a `// ceiling:` comment naming the tradeoff and upgrade trigger — e.g. `// ceiling: global lock, upgrade to per-account locks if throughput matters`
- A trigger is a *condition* (`if`, `once`, `when`, `unless`, `until`, or an explicit `Upgrade trigger:` sentence), not an intention. When there is genuinely no upgrade path, write `// ceiling-permanent:` and say why the alternative is worse. The marker opens its own comment line and may run to the end of the block. `bin/local/validate-ceiling` fails on a `ceiling:` marker with neither
- When adding docs, extend existing files rather than creating new ones
- Never edit a `docs/*.md` that carries a "Generated from … by bin/local/compose-docs" banner — edit its `docs/*.src.md` or the data behind the include directive
- When adding CLI commands or changing command signatures, update `docs/ai-automation.src.md` and/or `README.md`
