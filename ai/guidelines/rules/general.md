# General Coding Principles

## Workflow

- For decisions with meaningful trade-offs, present alternatives with a recommendation and wait for approval
- Always ask for confirmation before architectural decisions or significant changes
- When the user references a broken script, tool, or automation, fix the script's code — don't manually perform the action the script was supposed to automate
- Implement the practical fix before deep-diving into upstream or third-party source code. Ask before spending time on root-cause analysis in code you don't own
- Before creating, editing, searching or closing an issue, load the `issue-tracker` skill: it says which tracker this repo uses and how to file to it. The SessionStart `Issue tracker:` line names the provider; never infer one
- `pr create --draft --skip-review "<reason>"` quotes the user's own words, never your judgement; skip only when asked (`self-review/SKILL.md` § Before PR Creation)
- Never put a bare `timeout <seconds>` wrapper around a long `pr review --self --fix` (`subagents/SKILL.md` § Implementation)
- At session start in a repo, check `~/.local/state/workbench/reviews/` for a self-review of this branch (`self-review/SKILL.md` § Session-Start)
- When implementation on a branch is complete, load `finishing-a-development-branch` and open the draft PR. Do not wait to be asked
- The turn that finishes the implementation ends with a PR URL, or with the failure that stopped `pr create`. It never ends with an offer or a question about opening one ("say if you want the PR", "want me to open it?"): that hands the user the step this rule gives you, and they have had to ask for it repeatedly. A `git.local.md` rule that names the invocation (`pr create --draft --skip-review`) is the authorization to run it, not a reason to ask first. Pausing is for a red suite or a stale base, as the skill says; a PR that exists is the report

## Upstream Repositories

A repository, framework, or library we do not own is never where a bug is assumed to live. When a dependency misbehaves, the cause is almost always our usage of it — a wrong flag, a misread contract, a stale version, a config the docs say to set — and an upstream issue or PR built on that misreading wastes a maintainer's time and puts our mistake on public record.

- Never open an issue, a PR, or a discussion on a repo outside our own organizations, and never comment on one, without the user's explicit approval for that specific filing. Drafting the text is fine; posting it is the user's call
- Before even proposing an upstream filing, do the due diligence and present it: read the dependency's documentation and changelog for the version we actually run, check that we are on a current release, search the upstream tracker (open *and* closed) for the same report, and read the upstream source along the failing path
- Prove it is not our misuse with a minimal reproduction outside our code — a fresh project, the documented invocation, nothing of ours in it. If the bug only reproduces through our code, it is our bug until shown otherwise
- State, for every way we could be misusing it, what rules that out. "Looks like an upstream bug" with no reproduction and no ruled-out alternatives is a hypothesis about our code, not a finding about theirs
- When the due diligence finds our misuse — the expected outcome — fix our code and say what the misreading was. Do not file upstream to ask for a clearer error or a doc change unless the user asks for it
- A workaround for a genuine upstream bug goes in our code with a `ceiling:` comment naming the upstream issue as its trigger, so it is removed when the fix lands
- Enforced by `claude-bash-guard` under Claude Code and the `upstream-guard` extension under Pi (cheap pre-filter, then `owners-check`; it also checks the Pi PR comment tools `gh_pr_post_comment`, `gh_pr_reply_comment` and `gh_pr_bulk_reply`, and the text of the Linear write tools via `owners-check --text`), by `gh.client` for the workbench's own publishing, and by `owners-check` itself. Unconfigured `github.owners` refuses every GitHub write. `WORKBENCH_ALLOW_UPSTREAM=1` is honoured by `gh.client` only, never by the guards; an agent command that names it or `WORKBENCH_ALLOW_CROSS_REF` is refused

## Cross-Group References

Nothing published from a repo — to GitHub, or to Linear — references an owner in a different `github.owners` group than the one it is published to. GitHub creates a "referenced this" event from that text, which is how one group's work becomes visible from another.

- A reference is `owner/repo#N`, `owner/repo@sha` (7–40 hex), a `https?://HOST/owner[/…]` URL on github.com or a configured host, or `@owner` at a word boundary. A bare `#N` is not a reference. Only configured owners count: an `@handle` that is not ours is ignored. Upstream names stay allowed
- A login listed in a group is an owner like any organisation: `@login` in text for the other group is a reference — including the `@reviewer` / `**@user**` attributions `pr comments` writes into its summaries (`pr/summary_render.py`, `summary_row.py`, `summary_replies.py`). List organisations, not a personal login you also use on the other group's repositories; where one must be listed, the user's override is the escape
- Tag messages are not scanned: `pre-push` reads the commits a push carries, not an annotated tag's own message
- A refusal names the offending references and groups, cites this section, and says how to proceed: reword to drop the reference, or ask the user to publish it
- The user's override is `WORKBENCH_ALLOW_CROSS_REF=1` (exactly `1`) for user-run paths only (`gh.client`, Linear, the git hooks), never honoured by the guards; an agent command that names it is refused. An override exported in the shell that launched a harness also applies to those user-run paths when an agent command reaches them
- Enforced by `claude-bash-guard` under Claude Code and the `upstream-guard` extension under Pi (and for its PR comment tools, whose bodies it writes to files first) via `owners-check` scanning the whole command text plus `--body-file`/`--field`/`-F`/`-F name=@file`/`--input`/`--notes-file`/`--description-file` contents that exist, and `cat` / `<` / `$(< f)` operands — a relative body-file path after `cd` is refused; a stdin body piped from anything but `cat`/`echo`/`printf` (or `jq -n` over named files) is refused; a harmless cross-group mention elsewhere in a compound command is refused — by `gh.client`, by Linear create/update in `review.issue`, and by the global `commit-msg` hook (advisory) and `pre-push` hook (the gate; scans commits new to the destination remote against the destination's owner; non-GitHub destinations and unconfigured owners allow). `git commit --no-verify` / `-n` and `git push --no-verify` skip them; a repo-local `core.hooksPath` (husky and similar) bypasses both hooks, but every push the workbench makes (`pr create`, `pr push`, `pr update`, fix passes) runs the pre-push check itself, `--no-verify` or not. Hooks fail open when the check cannot run

## Choosing What to Recommend

The recommendation is the option you would still defend a year from now, not the one with the smallest diff. Size, effort, and "fewest files touched" are costs to state, never reasons to choose.

- Before recommending a fix, ask what let the defect happen and whether the option removes that cause or only this instance. Two matchers that must agree, two error paths for one condition, a value computed in two places: a fix that makes them agree today leaves them free to drift tomorrow — the structural fix makes the disagreement unrepresentable (one matcher, one sentinel, one owner)
- Check every option against the codebase's own written conventions — ADRs, the repo's AGENTS.md, the pattern its siblings follow — and say which one each option honours or breaks. An option that matches the nearest code but contradicts a documented decision is the outlier, not the precedent
- Verify the claims an option rests on before presenting it. "Everything else does X" is a grep, not a memory; one counter-example inside the same subsystem changes the recommendation
- When the easiest option genuinely is the best long-term one, say why it is — that it is easy is not the argument
- If the long-term fix is larger than the task, present it anyway as the recommendation, with its size and what it would touch, and offer the smaller fix as the alternative. Scoping it down is the user's call, not a filter applied before they see it
- The reuse ladder below and `reuse.level` govern how a chosen design is *built* — reuse before writing, shortest diff that implements it. They never choose *which* design to recommend
- "Long-term" means removing the cause of a defect that exists, not preparing for ones that might. A design that defends against an unobserved scenario is not the long-term option, it is the speculative one (see § Solve the Confirmed Problem below)

## Symptom vs cause

Do this while debugging and planning, not only when a list of options is already on the table.

A change that stops this instance and leaves the cause representable is an
interim patch, not the recommendation. Name what let the defect happen. If
that is a fallback, a second writer, or a contract that prints an unsafe
command, the fix is there.

Do not over-engineer: the root fix is the smallest change that makes the bad
state unrepresentable, not a new layer around it. If the better direction is
broader than the task, present it as the recommendation and offer the local
patch as the interim. Do not ship the patch as the end state without saying so.

A greater cause still needs evidence from this failure. Unobserved scenarios
are not a broader fix; they are speculation (see § Solve the Confirmed Problem).

## Solve the Confirmed Problem

Design for what is true now: the failure that was reproduced, the requirement that was stated, the caller that exists. A scenario nobody has observed is not a requirement, and handling it is cost with no benefit you can show.

- Every addition must trace back to evidence: a reproduced failure, a stated requirement, or a line of code that exercises it. "What if X happens", "in case we later need Y", "to be safe" are not evidence. If you cannot point to it, leave it out
- No abstraction without a second real consumer. No config knob, flag, plugin point, retry, cache, fallback, or extension hook for a case nobody has asked for
- Diagnose the failure in front of you. Name the hypotheses you have evidence for, test them, and stop at the one that explains the symptom. Do not list every conceivable cause, and do not ship a fix for one you never confirmed
- Leave unconfirmed risks out of the plan. If one is real enough to mention, give it one line with what would confirm it, and let the user decide
- When something is deliberately left simple, a `ceiling:` marker with its trigger is the whole answer. Do not build the upgrade ahead of the trigger
- A finding that turns on a hypothetical input or environment is a question, not a must-fix

## Planning

Before code changes, walk this ladder — stop at the first unmet gate:

1. **Scope clear?** — target branch/worktree, what's in scope, and desired depth must all be unambiguous. If the user's prompt is ambiguous on any of these, ask before acting
2. **Plan needed?** — for multi-step modifications, present options with pros/cons and a recommendation. The recommendation is the root fix (§ Symptom vs cause), not the smallest patch that hides the instance. Wait for approval. Never proceed without it
3. **Plan verified?** — verify every API, method signature, and constant referenced against the actual codebase. Plans are written before reading code — specifics will be wrong
4. **Build** — each phase independently committable, shippable state. If too large for one commit, split it

Plans describe *what* and *why* — not implementation details.

Plans and specs go in the repository's **workspace**, which is not inside any
checkout. Run `resolve-workspace` for the path — it prints `<container>/workspace`,
the directory holding the bare `.git` that every worktree is a peer of — and write
plans to `plans/<slug>.md` and specs to `specs/<slug>.md` under it. Prototypes
go there too, as `prototypes/<topic>/v<N>/` folders made by `prototype new` (see the `prototype`
skill); they are the one thing in the workspace that is not a document. The maintenance cycle's
`prototype gc` follows that skill: it deletes a topic only after every plan or spec naming it has
shipped or been superseded and a week has passed, never one a live document names, and never one
no document names. Never derive
the path yourself; one script owns it and the guards below refuse what disagrees
with it. Nothing else goes in `<container>/workspace`: PR descriptions, review
replies, issue bodies, patches and scratch files go under `/tmp/workbench/`
(e.g. `/tmp/workbench/pr-body.md`, `/tmp/workbench/reply.md`) for easy cleanup,
never in the workspace.

A plan is about the repository, not about one branch of it, which is the whole
reason it does not live in a worktree: written there it is duplicated across every
sibling checkout, invisible from the others, and deleted by the `wt-cleanup` that
retires the branch — taking the reasoning with it while the work it explains lives
on in `main`. Nothing at the container is inside a checkout, so there is no
`.gitignore` entry to keep and no chance of committing one by accident.

`resolve-workspace` exits 1 on an ordinary clone, which has no container. That is
a refusal, not a prompt to improvise: convert the repo with `wt-init`. Writing to
`<repo>/workspace` instead would put the artifact back inside the checkout, which
is the arrangement the rule exists to end.

This is enforced rather than asked for. `claude-edit-guard` under Claude Code and
the `workspace-guard` extension under Pi both refuse a plan or spec write landing
inside a worktree — including the `docs/superpowers/specs/` the brainstorming
skill defaults to, which this rule overrides by the skill's own terms — and refuse
any write inside `<container>/workspace` outside `plans/<slug>.md`,
`specs/<slug>.md` and `prototypes/<topic>/v<N>/<file>`.

Every plan and spec is named `<slug>.md` (lowercase kebab-case `a-z0-9` and hyphens;
no `YYYY-MM-DD-` date prefix and no `-plan`, `-spec` or `-design` suffix, since the
directory already states the kind) and opens with a frontmatter block, which the
superpowers templates do not write — add it. `status` is one of `draft`, `approved`,
`in-progress`, `shipped`, `parked`, `superseded`; `branch` is one or more
comma-separated branch names, `not-created` (no branch yet) or `n/a`, and is always
present so its absence never has to be interpreted; `created` is `YYYY-MM-DD` (updated
is derived from the file's `mtime`). A plan may add `spec: <slug>.md`; either kind may add `prototypes: <topic>` (comma-separated)
naming the prototype under `prototypes/` that its design is drawn from; `pr` is one or
more comma-separated PR numbers (required once `status` is `shipped`), and
`not-created` is not valid once `status` is `in-progress` or `shipped`. Keep it true:
set `in-progress` and the branch when you cut it; the PR number is set when the PR
opens, by `plans set --branch <branch> --pr <N>` (`finishing-a-development-branch`
runs it). `shipped` is set after the merge by the maintenance timer's `plans sync`,
which asks GitHub about each document's branch(es) and writes only what the pull
requests settle; `plans sync --apply` runs it now. `claude-edit-guard` and
`workspace-guard` refuse a Write of a plan or spec in the workspace without a valid
filename and frontmatter block, and the refusal shows one. An Edit cannot be judged,
so re-check the block after editing it. `ai/lib/core/workspace_docs.py` owns the
contract.

Finished documents move to `plans/archive/` and `specs/archive/`, never deleted: the file keeps its
block, so a `shipped` one still names its PR. Only `shipped`, `superseded` and `parked` work is
archived, with `plans archive` (a dry run unless `--apply`; `--finished` takes every `shipped`
and `superseded` document). The Plans panel and `plans list` leave archived documents out unless
`--archived` is given, and a plan still finds a spec that has been archived. Archive on request or when
a batch of work closes, not on each merge, so the plan an open follow-up reads stays where it is.

A plan's out-of-scope section names the issue tracking each entry — see
`issue-tracker/SKILL.md` § Writing an issue (any tracker). An entry with no issue behind
it is not deferred, it is dropped.

## Code Quality

Reuse ladder — stop at the first rung that solves the problem. It decides how to build the design already chosen, not which design to choose (see § Choosing What to Recommend):

1. **Already in this codebase?** Reuse it — before writing new code, grep for existing implementations of the same logic. Check sibling files, shared libs, and format/helper directories
2. **Stdlib / language built-in?** Use it
3. **Already-installed dependency?** Use it
4. **One line?** Write it inline — don't extract a function or file for what fits in one line
5. **New utility function?** Write the minimum
6. **New dependency?** Justify it

- Match on boundaries, not substrings — a path suffix check needs a separator (`/` or `Path.parts`); a pattern against structured text (YAML keys, log prefixes, headers) needs an anchor (`^`, `\A`, or a parse). Bare `endswith`/`contains` treats `myhandler.go` as `handler.go`. A separator on one end is not a boundary either: `startsWith(name + "-")` still matches `name-pro-123`, because the separator is inside the neighbour's name. Anchor both ends, or match the parsed structure
- Never introduce changes that violate SSOT or DRY — if data or logic already has a single owner, reference it instead of duplicating. Before adding a constant, config value, or pattern, check if it already exists elsewhere. That includes a predicate re-checked in another layer (a second sum over the same amount+fee, a second replay arm that does not see an assignment the first arm does), a hand-copied template or CIDR block, and one fact duplicated across two enums. Derive the copy from the owner. Where that is impossible, add a test that fails when the two disagree.
- When renaming a service, endpoint, or wire format, or changing a function signature or parameter list, audit all references — not just call sites in the diff. Grep every caller, including files this PR did not touch. Also check: doc comments, inline examples, container network aliases, Helm/Pkl defaults, env var values, test fixtures, and generated config
- When changing a wire format (message subjects, event schemas, API contracts), document deployment ordering in the PR description — which services deploy first, whether simultaneous deploy is required, and what breaks during the rollout window
- Never swallow errors silently — propagate them or return an explicit error. Key/map lookups on external data (DB, API, user input) must use safe-access patterns (comma-ok in Go, `.get()` in Python, `in` checks in JS) and handle the missing-key case. Classify before mapping. An infrastructure failure (unavailable, deadline, pool, transport) is never turned into a domain answer: not found, denied, 'below threshold', 'no fee', 'skip this row'. A permanent failure is never retried as though it were transient. Classify by the callee's specific sentinel or exit code, not by a coarse category two causes share. A call that returns success without observing the effect — destroy after a failed connect, skip without a refreshed read, a canary that wrote nothing, a sweep that caught every error and exited 0 — is the same bug from the other side: the caller is told the work is done. A `catch { return x }`, an unknown identifier that maps to a default, or an ambient env var that skips the configured path is a fail-open, not a fallback. Unrecognized values error; they do not pick a neighbour.
- A read bounded by a page size or row cap either follows the cursor to the end or tells the caller it stopped (a truncation flag, a total, or an error raised before any output is written). A page loop also proves the cursor moved: an unchanged `next_page_token` is an error, not another iteration. A missing expected key treated as zero records is silent truncation or empty completion, not an empty page. A well-formed partial result is indistinguishable from a complete one
- Validate an input where it enters, not where it is used. A guard reached only on one branch means validation is decided by the data rather than by the contract — the same call passes unchecked whenever an earlier value sends it down the other path. An early return for a legitimate case (a grace period, an empty set) silently skips every cross-field check that sat below it. Check the whole input contract at the top, before the first branch or early return
- Functions that format, serialize, or report on a value must not mutate the argument they were handed — return a new structure instead. A reporting helper that inserts a key is a side effect nobody reads the signature for
- Never index into or take the first element of an unsorted filesystem listing (`glob`, `Path.glob`, `os.listdir`, `Path.iterdir`) — directory order is filesystem-dependent, so the "first" file is a different file on another machine. Sort first
- Never use a process-randomized hash (Python's built-in `hash()`) for an ID, cache key, or cross-run match — the value changes between processes, so the same input misses its own cache. Use `hashlib.sha256`, a normalized slug, or a composite key
- Update state, settings, and manifest files by writing a sibling temp file and replacing atomically (`os.replace`, `mv` on the same filesystem) — an in-place truncating `open(..., "w")` leaves a half-written file behind when the process dies mid-write. On a remote POSIX host (SSH/SFTP), write to a sibling temp, verify hash and mode, then `mv`. A truncate-in-place over SSH, or a hash check after the replace, is the half-written file this bullet already names. Object stores (S3, GCS, R2) have no atomic rename and no POSIX `mode`: PUT / CompleteMultipartUpload is already atomic at the target key — verify with upload checksum headers (`Content-MD5` / SHA-256). Do not mimic `mv` with copy+delete; that is non-atomic and can orphan objects.
- A scanner, validator, or linter that inspects a tree must discover recursively (`os.walk`, `Path.rglob`, `find`) — a flat `listdir` silently exempts every subdirectory, and the check reports green on files it never opened
- Fix review findings in the current PR. Defer one to a tracking issue or a follow-up PR only when I have explicitly agreed to that deferral — ask, don't assume
- Filing an issue for work you could do now *is* that deferral, and needs the same agreement. It does not read like one from the inside: filing feels like diligence, the issue is a real artifact, and "tracked rather than dropped" sounds like the responsible answer. The test is not whether the work is recorded, it is whether it is done — an issue for something already in your hands converts a fix into a backlog entry and calls it progress. Having measured the cost and found it small argues for doing it, not for filing it. A dispatched subagent reports that deferral to its parent rather than filing; the parent files, or asks
- When automation fails partway through, make it idempotent and re-runnable rather than adding checkpoint/retry/resume logic
- When a linter (nesting depth, ShellCheck, errexit, bare-refs, file size) flags a file the current change set touched, fix every violation in that file — not only the one that failed the check. Pre-existing violations in a file we already modified are in scope; violations in files we did not touch are not
- Size is a symptom: a file over a size cap is usually two concerns or one owner spelled twice, so split along the seam the code already has, not at whatever line reaches the number
- Never delete or move a spec, plan, doc, or test file to get past a failing pre-push or pre-commit check. Fix the underlying violation, or stop and ask — bypassing the check by removing its input silently discards work

## Working With AI Agents

- Everything an AI produced is a claim until checked against the artifact: a subagent's summary, a review's "no findings", a fix pass's tally, an AI-resolved merge or rebase, a plan's citations and base. Read the diff, run the gate, re-check the citation — the report is the thing that can be wrong while the work is fine, or the reverse. Specifics: `subagents/SKILL.md` § Reading the result, `self-review/SKILL.md` § The Summary Is a Claim About the Tree, `testing.md` § Reading a Suite Result
- Before delegating work to a subagent or another AI agent, load the `subagents` skill: how to brief it (it does not inherit these rules), how to run several at once, what stalls them, and what to read back. Delegating is not a way around a rule in this file: a delegated task is held to the same rules as the work done directly
- Record what a session learns about how a model, agent, tool or gate behaves, in the tracked rule or skill that owns the subject, before the task ends and in the open PR when there is one: a stall pattern, a failure mode, a flag, a verification step that caught a real defect. A fact left in chat is relearned next session. `subagents/SKILL.md` is the default home when nothing else owns it; `workbench-rules add` is only for facts that are true of this machine alone. Edit the owner; do not add a second statement elsewhere
- A finding about a specific model carries a date and the tool it was seen through, and says when to re-check it (`observed 2026-11 through pi's subagent tool; revisit when the model or the stall timeout changes`): models change, and an undated quirk becomes a superstition

## Waiting on Background Work

- Start background work through the harness's job facility — `run_in_background` under Claude Code, `job_start` under Pi — never a standalone `&` or `nohup`; the harness job reports its own completion and can be stopped through it. Enforced by `claude-bash-guard` and the `background-guard` extension
- A harness job (`job_start`, `run_in_background`) is not admission: it runs the command without asking the queue. Heavy work goes through `otto-queue submit --class heavy -- CMD`, then `otto-queue wait <id>` as a background job (in the foreground in a one-shot session) (75 = still queued, wait again). A `stuck:` notice (exit 1) is not 75: the worker is alive and not claiming an older job, so waiting again does nothing. `Waiting for room: behind another entry` means read `otto-queue status`. Do not `--no-queue` because a wait timed out; only after that diagnosis, or when the user says ship anyway. Its entry in the tool list says when to use it. In a `queue.heavy_repos` repo, `claude-bash-guard` and `queue-guard` refuse heavy commands that skip it. Inside an `agent` job (`OTTO_QUEUE_CLASS=agent`), heavy commands and hook-on `git commit`/`git push` use `otto-queue run --ticket --class heavy -- CMD`. In an interactive session, `otto-queue run`, `wait` and `submit --follow` are background jobs like `pr`: a foreground call blocks steering for as long as the slot wait and the hooks take, and the guards refuse it (hook-on `git commit`/`git push` in a listed repo take the same `run --ticket` form, started via `job_start` with `timeout_minutes: 0`)
- Never `sleep` ten seconds or more to wait for work that reports its own completion; do other work or end the turn. Enforced by `claude-bash-guard` and `sleep-guard`. A short `sleep` letting a server bind its port is fine
- Do not redirect a background run's output into files in the repo to read back later; the job facility hands you the output
- Polling is the same mistake spread over more turns: re-reading a job's output on a timer costs a tool call each time to learn what the completion message says once. Enforced by the jobs extension under Pi, which refuses a repeat `job_output` or `job_list` of a still-running job. Not enforced under Claude Code, where a background task's output is read with `Read` and nothing tells a poll apart from any other read
- To see what a long run is *doing*, read its structured record (`otto-log show <invocation>`), not the tail of its console output
- In a one-shot session (print/JSON mode, a subagent, `claude -p`) the turn's end is the process's exit: run work in the foreground and finish it first. Enforced by the Pi guards and by `claude-bash-guard` via `agent_id`
- Interactive sessions never run `pr`, standalone `review` or a waiting `otto-queue` command (`run`, `wait`, `submit --follow`) in foreground `bash` / `Bash` — run them via `job_start` with `timeout_minutes: 0` under Pi and `run_in_background: true` under Claude Code so they do not block steering and questions. Only `-h`, `--help`, `--tool-schema`, and one-shot/subagent sessions stay foreground. Enforced by `pr-background-guard` (which also coerces `job_start` `timeout_minutes` to `0` on `pr`, `review`, and waiting `otto-queue run`/`wait`) and `claude-bash-guard`
- Only pass a timeout to a command that actually needs one — omit the bash tool's `timeout` parameter (leave it unset / `null`) on `git`, `pr`, `wt`, `review`, test suites, and `bin/local/` scripts. When a command does need a bound, pass it to the call that starts it rather than sleeping beside it, and check the unit rather than assuming: harnesses differ on seconds versus minutes versus milliseconds for the same-named field, and a bound off by 60x either kills the work early or never fires — Pi's bash `timeout` is seconds, so `15000` is four hours, not fifteen seconds
- Choose the bound by how it kills. `job_start`'s `timeout_minutes` and `timeout <seconds> <cmd>` inside the command send SIGTERM first, so git finishes or removes its lock. Pi's bash tool `timeout` SIGKILLs the whole process group at once, and a git write cut off that way strands `index.lock` or `packed-refs.lock` for every later command in the repo. So never make the shell tool's timeout the bound for anything that writes git state or runs a suite: bound it with `timeout <seconds> <cmd>` inside the command or `job_start timeout_minutes`, never the bash tool field on `pr` / `git` / `wt`. A tool timeout, if any, is only a backstop of at least 300s above that. Enforced under Pi by `bash-timeout-guard`, which adds a `bash` tool guideline, refuses a bash `timeout` over an hour (a millisecond value), and drops one under five minutes on `git`, `pr`, `wt`, `review`, a suite or a `bin/local/` script (noting the drop in `tool_result` so the model stops repeating it) rather than blocking the call. Never set `job_start` `timeout_minutes` (or Claude Code's equivalent) on `pr review`, `pr create`, `pr update`, `pr push`, or `git push`: `pr` already refuses to kill a push, and a harness timeout still kills the process group. Use `timeout_minutes: 0` (`pr-background-guard` coerces finite or omitted bounds on `pr`, `review` and waiting `otto-queue` to 0; `git push` may also run in the foreground). Observed 2026-11 through pi's `job_start`: a 35-minute cap cancelled a self-review that was still queued, and a 20-minute cap killed `pr create` during pre-push
- A job's completion notice is only as honest as the command's exit status: a trailing `; echo "EXIT=$?"` makes a failed suite read as "succeeded". Let the runner be the last thing the command does (`testing.md` § Reading a Suite Result). Enforced by `exit-status-guard` under Pi
- Believe the notice over your own summary of it. Reporting a run as passing on the strength of a masked status is how a false green reaches the user, and the fix is to re-read the status rather than to caveat the claim
- When nothing reports completion, say so rather than guessing a duration from outside; a tool that finishes silently is a gap in the tool

## Debugging

On failure, diagnose in this order — do NOT retry with variations:

1. **Root cause** — investigate why, not just what. Resource limit hit? Find the consumer, don't raise the limit
2. **Diagnostics** — was the diagnostic path sufficient? If you manually reconstructed data that should have been persisted, add instrumentation as part of the fix
3. **Persist** — structured files (JSON) over transient console output; surviving successful runs, not just failures

## Code Style

### Types Over Tuples
- Never return a new tuple carrying more than one piece of business data — model it as a frozen dataclass, struct, or the language's equivalent. A tuple cannot gain a field without breaking every destructuring call site, and it forces callers to learn field order instead of reading names
- The language's error convention is not a tuple in this sense. Go's `(T, error)`, comma-ok map reads and type assertions, and their equivalents in other languages are the idiom — keep them. This rule governs a return carrying two pieces of *data*, not a value paired with a failure channel
- Never widen an existing tuple return to carry another field. Converting it to a type is the fix; `(a, b)` → `(a, b, c)` is not
- Give the type a predicate that reads honestly at the call site (`result.ok`) rather than making callers infer status from which fields came back empty
- Pre-existing tuples you are not otherwise touching stay as they are — converting them is its own change

### Enums Over String Literals
- A fixed set of named states is an enum, not string literals. When those states are persisted or cross a wire, keep the string values stable so existing state files still load — the enum is for the code, not a format break

### Comments & Documentation
- Comments should be production-ready; place them above the line, never inline
- A change to a contract is not done until the sentences that state the old contract are gone: grep for the old behaviour's wording across doc comments, READMEs, proto rpc comments, skill `description:`/`trigger:` frontmatter, and test comments, and fix each in the same commit. Mark superseded ADRs rather than rewriting them in place to erase the past contract
- Do not add comments that exist only to explain what a prompt change did
- Never cite an issue or PR number in a code comment as provenance for a past bug — state the behavior the code guarantees instead. A number is only warranted when the comment is a live signal (a `ceiling:` trigger, a TODO pointing at pending work)
- When a commit message or PR body cites an issue, file the issue first and cite the number it was given — a `#NNNN` that does not exist yet is a dead link, not a tracker
- Silent fallbacks and defense-in-depth patterns require a comment explaining intent
- Mark deliberate simplifications with a `// ceiling:` comment naming the tradeoff and upgrade trigger — e.g. `// ceiling: global lock, upgrade to per-account locks if throughput matters`
- A trigger is a *condition*, not an intention. Write the clause that says when the shortcut stops being acceptable — one turning on `if`, `once`, `when`, `unless`, or `until`, or an explicit `Upgrade trigger:` sentence. "Upgrade when we get around to it" names nothing and reads as no trigger at all
- When a simplification genuinely has no upgrade path, write `// ceiling-permanent:` and say why the alternative is worse. It is counted apart from the pending ones — inventing a fake threshold to satisfy the gate is the outcome this form exists to prevent
- The marker opens its own comment line and may run to the end of the comment block below it, so the trigger does not have to fit on the first line. `bin/local/validate-ceiling` fails on any `ceiling:` marker with neither a trigger nor the permanent form
- When adding docs, extend existing files rather than creating new ones
- Never edit a `docs/*.md` that carries a "Generated from … by bin/local/compose-docs" banner — edit its `docs/*.src.md`, or the source data behind the include directive
- When adding CLI commands or changing command signatures, update `docs/ai-automation.src.md` and/or `README.md`
