---
name: pr-threads
description: "Analyze and address PR review comments with lifecycle tracking: fetch, classify, verify, fix, then publish clean rounds directly and draft contested ones for approval. TRIGGER when: user asks about PR comments, review comments, reviewer feedback, or addressing suggestions on a PR; user references a PR with review threads; user asks to analyze, fix, respond to, or resolve review comments. SKIP: initial code review requests (use reviewer or pr review instead); self-review before PR creation (use self-review-fix instead)."
source: otto-workbench/ai/skills/pr-threads/SKILL.md
invocation: "/pr-threads [<pr_number_or_branch>]"
trigger: "Use when user asks about PR comments, review comments, reviewer feedback, or addressing suggestions on a PR; user references a PR with review threads; user asks to analyze, fix, respond to, or resolve review comments."
skip: "Do not use for initial code review requests (use reviewer or pr review instead); do not use for self-review before PR creation (use self-review-fix instead)."
---

# PR Threads

Triages and fixes PR review comments. Wraps `pr comments --fix`: classify, then
(when `fix.plan_stage` is on, the default) plan with the deep model, implement
from that plan with a cheaper model, verify, and one deep escalation pass before
any hand-back. Hand-backs carry the escalation's one-sentence reason. Plans are
local artifacts and never posted. Models: `otto-workbench config phases`.
`fix.plan_stage: false` is today's comments_fix path. JSON for anything still
needing a person.

Replies, the summary comment, thread resolutions, and deferral issues are drafted
to stderr; `--post` is what publishes them. A round that needs a person's
decision waits for it. A **clean** round does not: see "Clean rounds close
themselves" below.

**Clean rounds close themselves.** A round is clean when every item is `fixed`,
`addressed` (`already_addressed` in the JSON), or `dismissed`; `needs_human` and `deferred` are empty; no
publishing hold applies; `commit_status` is `pushed` or `no_changes`; and no
verify-gate verdict is broken or unverified. For a clean round, run
`pr comments --finish --post` yourself right after the fix pass (or after the
last `--settle`) and report what was published. Do not ask the user to approve
drafts, to run a command, or to confirm anything that is ready. Prompting is for
decisions only: a `needs_human` item, a `--track` choice, a hold, a falsified
fix, or a destructive act. Shrinking a reviewer's finding set — asking which
subset of findings to take — is never a decision; every finding on the PR is
owed.

**Defects in the tool's own output are fixed, not reported.** A summary link that
404s, a path missing its repo prefix, a mis-attributed commit: fix the
`pr comments` code (in the workbench repo, on its own branch, with a test) and
rerun. Never hand the user a defect in a generated artifact to deal with, and
never post around it by hand.

`--post` is a gate, not a step. The phase flags — `--fix`, `--finish`,
`--reply`, `--settle` — choose which work the run does; `--post` decides whether
that work leaves the machine. Neither implies the other, so `--finish --post` is
not saying "publish" twice.

**You are not the only thing between a draft and a reviewer.** The pass places
its own publishing holds, and a held round publishes nothing however it was
invoked — `--post` included. Three conditions close it:

| Hold | When |
|---|---|
| Superseded branch | supersession signals say the branch is already overtaken |
| Contested round | triage put any thread or item in `needs_human` |
| Unsettled after the pass | the verify gate falsified a fix, or the agent declined an item or handed it back |

The hold is monotonic and covers the whole round, not the offending thread:
one contested finding can invalidate the premise of every other fix, so the
pass declines to assert any of them. The fixes are still applied and still
committed locally — only the outward acts wait. A held round reports
`commit_status: push_held`.

That makes `--finish --post` two things at once: the drain for a drafted queue,
and the clearance for a hold once the person has settled what held it.

Run with `/pr-threads`, `/pr-threads <pr_number>`, or `/pr-threads <branch_name>`.

---

## Arguments

- `pr_number_or_branch` (optional): PR number, PR URL, branch name, or sanitized
  worktree directory name to address comments on. Defaults to auto-detection
  from the current branch.
  - Numeric values and `https://...` PR URLs are passed to `--pr`
  - Other values are treated as branch names or sanitized worktree directory names

---

## Steps

### Step 1: Resolve argument

Determine how to invoke the CLI. The `pr` script handles branch resolution
internally via `pr_context` — pass the argument through directly.

**If no argument provided** and CWD is inside the target repo worktree:
no resolution needed — `pr comments` auto-detects from CWD. Skip to Step 2.

**If a PR number or PR URL was provided** (numeric or `https://...`): pass it
directly as `--pr <NUMBER|URL>`.

**If a branch name or worktree directory name was provided** (any other value):

If the argument may be a sanitized worktree directory name or fuzzy branch (no `/`),
resolve it first with `resolve-branch <argument>` to get the exact branch name, then
find the worktree path:
```bash
wt switch <branch> --no-cd --format json --no-hooks
```
Extract the `path` from the JSON output and pass it as `--repo-dir <PATH>`.
This is the only value the CLI needs — it derives repo, branch, and PR number
from the worktree. Always write `--repo-dir` as a literal absolute path (never
`$PWD`, `~`, or `$(…)`): the owner guard reads command text literally without
shell expansion and refuses unexpanded variables or tilde paths.

### Step 2: Run fix pass

**Skip to Step 4 if the user has already seen drafts from an earlier pass and
is telling you to publish them.** That pass drafted the queue and posted
nothing, so the drafts they approved are still the ones `--finish` sends.
Re-running `--fix` replaces them with newly generated text, and `--post` would
then publish wording the user never read.

Single command — pass only one identifier, never both `--pr` and `--repo-dir`:

```bash
pr comments --fix --repo-dir <PATH>
```

Or when CWD is inside the worktree:
```bash
pr comments --fix
```

Or when only a PR number is known (CWD must be inside the repo):
```bash
pr comments --fix --pr <NUMBER>
```

An interrupted `--fix` is resumed by re-running `pr comments --fix` on the same
HEAD. Checkpoint resume skips finished phases. `--no-resume` discards the
checkpoint and starts over. `--resume` requires a resumable pass and exits 1
when there is none. Leftover-adoption (`interrupted-pass.json`, written
whenever a comments pass is interrupted) applies unless the pass resumes from
a fix-checkpoint at `AGENT_RUNNING` or later (`--no-resume`, HEAD moved, new
feedback, or a checkpoint before `AGENT_RUNNING`).

Run synchronously — do **not** background this command.

### The verify gate

After the agent applies its fixes and before anything is committed, a second
cheap pass holds each claimed fix against what actually runs — the reviewer's
own repro when their comment carries one, the changed path called directly, or
the project's checks. It reaches one of three verdicts per fix:

| Verdict | What happens |
|---|---|
| verified | Stays fixed. The reply and summary claim the fix plainly |
| not verified | Stays claimed with a hedge — the reply carries `Not verified automatically` with the reason, the summary cell reads `(unverified)`. The thread is **not** resolved. If the reason says the ask remains (half-done, one bullet of a bundle, the published artifact still leaks), that is **broken**, not a footnote |
| broken | Demoted to needs-a-person before the commit. The reviewer is never told it was fixed |

A ticked `fixed` box means an edit was made, which is not the same claim as the
edit working — and publishing the second on the strength of the first is what
turns a wrong guess into a retraction under your name.

**A generated verdict is not the tree.** `already_addressed`, `Applied`, and a
verify cell are agent boxes. The published table is what reviewers read. Do not
resolve a thread whose verify cell is not `verified`, or whose reason says the
ask remains — that round is not clean, even when the JSON still lists the item
as `already_addressed`. Check the claim against the artifact the reviewer would
see (generated spec, MDX, the live site), not a nearby source file. A roots list
is not `@public` text; a hide-list is not a rewrite. A bundled comment is one
GitHub thread and several asks: `already_addressed` is invalid unless every
bullet holds. Observed 2026-11 through `pr comments --fix`: a verify cell that
said half the ask remained was still published as Addressed and the thread was
resolved. Revisit if the comments verify gate starts demoting that shape.

A green suite is not automatically a verdict: where the tests covering a path
mock the thing that was fixed, the gate is told to report `not verified` rather
than pass it. A gate that could not record its answers (a refused or malformed
checklist edit) leaves the item as claimed, unverified — it does not demote.

`--no-verify` skips the gate. There is no hedge and fixed threads are still
resolved, the same as before the gate existed — reach for it when the gate
cannot run at all, not to save a minute.

A PR with more fixable items than one agent pass can afford is split into
batches, each run as its own invocation with its own turn and dollar budget.
Progress lines read `Fix pass (batch N/M)`, and the JSON report's `batches`
field says how many ran. `max_turns` and `max_budget` report the largest single
batch's allowance — not the whole pass, and not a per-item rate.

**Invocation rules:** Capture both stderr and stdout together with `2>&1`.
The dashboard and agent progress appear first (stderr), followed by the JSON
report starting with `{` on its own line — parse from there.

If the script fails (non-zero exit code), show the error and stop — except
exit 75 (`EX_TEMPFAIL`): another `pr` run holds the lock, the error names the
owning command, and the right move is to wait and retry. Do not treat 75 as a
usage error.

### Step 3: Report and handle results

Parse the JSON output. Top-level fields:

| Field | Contents |
|-------|----------|
| `fix_pass` | Object with fix results (see below) |
| `comment_items` | Decomposed items from top-level comments (see below) |
| `issue_comments` | Raw issue-level discussion comments (for fallback when items aren't available) |
| `review_body_comments` | Raw review-level body comments (for fallback when items aren't available) |

Every row below marked **(field)** is a real JSON key of `fix_pass`. The rows
marked otherwise are not keys of it — `declined`, `skipped` and
`settled_elsewhere` are outcome kinds, and each row says where it actually
surfaces. `batches`, `max_turns` and `max_budget` are keys too, covered above
rather than in this table. `planned` and `escalated` count staged-path work.

| Field | Contents |
|-------|----------|
| `fixed` **(field)** | Threads and items the agent auto-fixed (committed + pushed) |
| `needs_human` **(field)** | Threads and items requiring user input (contested, conflicting, questions, needs_discussion) — **also** where a fix the verify gate falsified ends up, carrying the gate's detail as its reason, where a `declined` outcome (below) travels, and where a staged-path hand-back lands with `escalation_note`. High-complexity valids go through the plan when `fix.plan_stage` is on, not this bucket |
| `dismissed` **(field)** | Threads and items dismissed because the reviewer's premise was factually wrong. Triage's call, made before any agent looked |
| `declined` (not a field) | The agent read the item and argued it should not be acted on. Distinct from `dismissed`: a considered disagreement rather than a triage verdict. A decline with no reason is recorded as `needs_human` instead. It has no key of its own — it is folded into `needs_human` above, and travels with it at every reviewer-facing surface |
| `already_addressed` **(field)** | Threads and items the code already satisfies — agreement with the reviewer, not rejection. The published Action cell is `Addressed in <sha>`, never the words "already addressed". Triage checks the citation resolves, not that the behaviour is really there, so treat it as the least-checked verdict in the set. A bundled comment is this only when every bullet holds against the published artifact, not a nearby source file. The cited `file:line` must implement the reviewer's claim |
| `deferred` **(field)** | Threads the agent could not auto-fix in the current pass |
| `skipped` (not a field) | Never attempted — the pass excludes items of this kind on sight before `fix_pass` is built, so no key here records them |
| `settled_elsewhere` (not a field) | Resolved on GitHub with no reply of ours naming a verdict. Nothing is owed and nothing is claimed; it is a reconciliation result reported after `--finish`, not a key of this object |
| `commit_sha` **(field)** | Short SHA of the fix commit, or null |
| `commit_status` **(field)** | `pushed`, `no_changes`, `commit_failed`, `push_failed`, `push_held`, `push_lost`, or `push_unverified` |
| `replies_posted` **(field)** | Count of per-thread replies posted to GitHub |
| `summary_url` **(field)** | URL of the live summary issue comment, or null. A round that has lost the last word on the PR reposts rather than editing, so this can name a new comment |
| `summary_deferred` **(field)** | `true` when the round rendered a summary that did not go out — a draft run, a commit still off the remote, `needs_human` threads holding it back, or a post the API refused. The rows it covers are not only `fixed`: a round settled entirely as `already_addressed` renders a full table and owes it the same way. Together with `replies_pending` this is what `pr status` reads to report `⚠ closeout owed` and block merge readiness until `--finish --post` drains it |
| `pr_body_pending` (state field, not fix_pass) | `true` when a comment was answered by rewriting the PR description but the gate was shut. The replacement waits in `pr-description.md` in the pass's artifact directory, under the workbench state root rather than in the worktree; it is owed in `⚠ closeout owed` and sent by `--finish --post` |
| `planned` **(field)** | Count of items that received a plan this pass |
| `escalated` **(field)** | Count of items that took the one escalation pass |
| `comment_items` (top-level field, listed above) | Breakdown of comment item outcomes: `{fixed, needs_human, dismissed, deferred}` |

**Comment items** (`comment_items` array at the top level): when top-level PR
comments (issue comments or review body comments) contain multiple actionable
points, the triage step decomposes them into individual items. Each item has:

| Field | Contents |
|-------|----------|
| `id` | Synthetic ID (`ic-{comment_id}-{index}` or `rb-{review_id}-{index}`) |
| `source_id` | Original comment ID |
| `source_type` | `"issue_comment"` or `"review_body"` |
| `classification` | Same as threads: `actionable_suggestion`, `question`, `approval`, `conflicting` |
| `verification` | For actionable items: `valid`, `already_addressed`, `invalid`, `needs_discussion` |
| `summary` | One-line summary of the specific item |
| `file` | File path if referenced (empty string if not) |
| `line` | Line number if referenced (0 if not) |
| `reviewer` | Comment author |

Present items the same way as threads — they flow through the same
fix/needs_human/dismissed pipeline. Items with synthetic IDs (prefixed `ic-`
or `rb-`) are comment items; regular thread IDs are inline review threads.
`--reply` treats a review ID, `rb-<reviewId>`, and `rb-<reviewId>-<n>` as the
same review (one answer); `--settle` still names the item id.

**Report auto-fixes:** "Fixed N threads/items (commit SHA). M need your input. K skipped."

**If `commit_status` is `commit_failed`:** the commit never landed. The edits
are still staged. Stderr prints the cause under `commit failed:` (paths still
uncommitted, or `git commit` exiting with no output). Do not run
`--finish --post` as if the work were on the remote — FIXED replies stay queued
until a commit the remote holds exists. Inspect `git status`, repair whatever
the hook refused, restage, and commit. An empty SHA is not a hand-landing.

A comments pass stopped mid-agent records leftovers (`interrupted-pass.json`).
The next comments `--fix` at the same HEAD resumes matching blobs so they can
be committed, unless that pass resumes from a fix-checkpoint at
`AGENT_RUNNING` or later. Files that were already dirty when the pass started
are never committed; commit or stash those, or re-run so the interrupted edits
resume. An empty round will not commit those leftovers.

A dirty or unpushed worktree demotes `already_addressed` and `invalid` triage
verdicts to `needs_discussion` until the tree is on the remote. Push first, then
re-run; `--finish --post` also refuses while HEAD is unpublished, so those
verdicts cannot be published against local-only code.

**If `commit_status` is `push_held`:** the fixes are committed locally and
nothing has been published, because something in the run judged the branch not
safe to assert progress on — one of the three holds above. Say so plainly and
do not report the fixes as landed on the PR. The stderr output states the reason
the hold carries — read it back to the user rather than guessing, since new hold
sources are added over time. Settle that reason with the user, and only then run
`--finish --post`, which pushes the commit and drains the replies and the
summary.

A hold reading `falsified by the verify gate` is the one to slow down on: the
pass ticked the fix itself and the gate then took it back, so the item is in
`needs_human` with the gate's own detail as its reason. Read that detail before
proposing anything — it says what was run and what happened, which is usually
enough to tell a wrong fix from a fix the check could not exercise.

A rebase between the two runs is expected and is not a problem: `--finish`
follows the recorded SHA to the commit that replaced it — matched on patch id,
so an amend or a reword is followed too — before deciding whether anything is
owed. When it reports the fix commit as carried by no commit on the branch, or
by two, the hold is real and the message names the two ways out. Do not reach for `--fix` to unstick a closeout otherwise: it
re-triages from scratch and discards the replies already reviewed.

When a closeout is blocked on a push, use `pr push --expect <origin tip>` — the
remote tip you planned from, not local HEAD. A fast-forward from any ancestor of
that tip still pushes. Never recover a fast-forward or a stale lease with
`--force` or `--force-with-lease`; a moved origin is refused with no force
advice. `--finish --post` may refuse first with
`nothing was published: push <sha> first` (exit 1, no JSON) — push that SHA,
then re-run `pr comments --finish --post`.

**If `commit_status` is `push_lost`:** git reported the push and the remote does
not hold the commit, so the operator's terminal showed a clean push while the
branch never moved. The fixes exist only in the worktree. Say that plainly, do
not report anything as landed on the PR, and have the user re-run the push
before anything cites the SHA — a commit link to it would 404.

**If `commit_status` is `push_unverified`:** git reported the push and the remote
could not be reached to confirm it. The commit is very likely there, but "very
likely" is not something to hand a reviewer, so nothing may cite the SHA this
round. Say the push is unconfirmed rather than failed, and have the user re-run
it — a second push of a commit the remote already holds is a no-op.

**If `needs_human` and `deferred` are both empty and no unseen comments:**
there is nothing left to decide, but the round is not finished. The fix pass
drafted replies and a summary and published neither, so `summary_deferred` is
true, `pr status` reports `⚠ closeout owed`, and that blocks merge readiness
until something drains it. Go to Step 4 and close the round out — do not stop
here.

**If `needs_human` is non-empty:** present each with its `escalation_note` first
when present, then its reason and summary. Ask the user what to do for each:
- **Fix it** — apply the edit inline, commit and push, then record it with
  `--settle` (Step 3a)
- **Skip** — move on
- **Reply** — compose a reply to the reviewer

**If `deferred` is non-empty:** present each the same way, with the same
options plus **Track it** — file the thread on the deferred tracking issue by
passing its id to `--track` in Step 4. A deferred thread is one the agent
attempted twice and could not land, not one anyone decided to postpone; filing
it away is a decision the user makes per thread, never a default. Record which
ids the user chooses here — `--finish` files nothing without them.

When investigating `needs_human` or `deferred` threads, use the main worktree
as a read-only reference for code outside the PR diff — imports, callers,
existing patterns, or shared utilities. The script updates the main
worktree to `origin/main` before the fix pass, so it reflects the
current baseline. Find it via `wt switch main --no-cd --format json --no-hooks`.

**Do not** attempt to fix `dismissed` threads — the agent already determined
the reviewer's premise was factually wrong.

**If `declined` is non-empty:** present each with the agent's argument. These
are not failures to fix — the agent read the item and made a case against it,
and that case is going to a reviewer under the author's name. Treat it as a
claim to check rather than a verdict to relay: if the argument does not hold,
say so and fix the item instead.

**Fallback for raw comments**: if `comment_items` is empty but unseen
`issue_comments` or `review_body_comments` exist (e.g., when running without
`--fix`/`--triage`), present unseen ones with the author and a summary as before.

**Every finding you have read is owed.** Any finding you have read — in
`comment_items`, a review body, an overflow/leftover issue comment, or a pasted
review summary — joins the same pipeline as inline threads. Never ask the user
which subset of a reviewer's findings to take. Narrowing product scope happens
per item after it is in the pipeline, via `--settle --as dismissed --reason
"<text>"`, `--track`, or a considered reply — never by pre-filtering a
reviewer's set before triage.

### Step 3a: Record threads settled by hand

Whenever the user chose **Fix it** for a `needs_human` or `deferred` thread —
the edit is applied, committed, and pushed — record that against the snapshot
before Step 4. Nothing else tells the CLI it happened, and `--finish` would
otherwise reply to nobody, resolve nothing, and publish a summary saying the
thread still needs discussion.

```bash
pr comments --settle <thread_id> [--settle <thread_id> ...] [--commit <sha>] [--repo-dir <PATH>]
```

Each `<thread_id>` must come from `pr comments` output (the `fix_pass` /
`comment_items` JSON or a drafted `--finish` listing): a GraphQL thread node ID
(`PRRT_…`) or a synthetic item ID (`rb-<review_id>-<idx>`, `ic-<comment_id>-<idx>`).
Do not pass a numeric comment `databaseId` or the `replyToId` from
`gh_pr_unresolved_comments` — unlike `--reply`, `--settle` does not resolve
comment database IDs or discussion URLs.

`--settle` is repeatable and records `fixed` by default. `--as dismissed
--reason "<text>"` records that the user rejected the reviewer's point — the
reason becomes the reply a thread's reviewer reads, so it is required — and
`--as addressed` records that the code already satisfied it (`--as
already_addressed` is the same outcome). For a review-body item the same reason
lands as `Dismissed: <finding> — <reason>` in that review's summary block,
creating the block even with no `--reply`. A fix-pass or triage dismissal with
a justification (the reason, or the reasoning) writes the same `Dismissed:`
line. Only these three; a thread still awaiting an answer is not settled and
stays as it is.

`--as addressed` and `--as fixed` cite `--commit <sha>` when it is passed.
Without it nothing is inferred from line history; an addressed row with no
stored SHA still cites HEAD at closeout, because the Action cell is a commit,
while an uncited `fixed` row renders as `Addressed outside the fix pass`.
`--commit` is taken only once the remote holds that SHA; if the run says the
named commit is not on the remote, have the user push it first rather than
letting the row publish a 404.

For review-body findings fixed in commits, record each `rb-<review>-<n>` item
with `pr comments --settle <rb-id> --as fixed --commit <sha>` (group items that
share a commit into one run) and publish with `pr comments --finish --post`.
A prose `pr comments --reply rb-<review> --body-file <path> --post` settles
open `rb-<review>-<n>` items as `Addressed outside the fix pass` with no commit
SHA; if it already ran, `--settle <rb-id> --as fixed --commit <sha>` followed
by `pr comments --finish --post` updates those rows to cite their commits.

Recording is not publishing: `--settle` writes local state only and refuses
`--post` and every other phase flag. Read back what it reports — it names the
outcome and the quoted finding for each thread, and says so when a thread
already carried it. An id on the PR but missing from the fix snapshot is
recorded from the PR (`recorded as … (not in the fix snapshot — taken from the
PR)`), not refused. An id found neither in the snapshot nor on the PR is
refused, not skipped: the run lists every settleable item as `<id>  <outcome>`
plus `"<finding>"` when the item has a finding (and the commit SHA when it has
one). Then continue to Step 4.

A settled thread stays out of later `--triage` and `--fix` runs, so the agent
never commits against it and its recorded outcome is kept. If the reviewer
replies to it, or edits a comment on it, after it was settled, it is triaged
again like any other thread.

### Step 4: Close out

A clean round (definition above) skips straight to
`pr comments --finish --post`. Everything below about showing drafts applies
only to a round that is not clean.

Two paths reach this step, and they satisfy its approval gate differently.

**From Step 3:** the fix pass drafted its per-thread replies and summary to
stderr, prefixed `DRAFT (not published)`. Show them to the user — grouped by
thread, with the reviewer and the claim each reply makes — and ask whether to
publish.

**From Step 2's resume path:** the user read those drafts in an earlier pass
and is telling you to publish them, so the approval this step gates on has
already happened, as has that pass's Step 3. There is nothing left to show;
go straight to the publish command below.

A reply or row that carries `Answer: …` answers a reviewer's question: read it
against the commit it cites and confirm it states the position that commit
actually takes, because the reviewer will act on the answer and not on the diff.
A question whose row shows only `Fixed in <sha>` was not flagged `asks_question`
by triage — answer it with `--reply` rather than leaving the reviewer to read
the diff.

Every factual claim in a reply must hold against the current code. Check the
ones that assert absence ("nothing calls X", "this is unused") before showing
them; an incorrect claim posted to a reviewer has to be retracted publicly.

Only once the user has approved the drafts and Step 3 is complete for the pass
that produced them:

```bash
pr comments --finish --post [--track <thread_id> ...] [--repo-dir <PATH>]
```

That sends the drafted replies (including those whose commit had not yet been
pushed), posts the summary, files the tracking issue for the threads named by
`--track`, and resolves verified threads. If the last stderr line starts
`nothing was published: push`, the run exited 1 before resolving threads —
push the named SHA with `pr push --expect`, then re-run `--finish --post`.
Do not treat that as a clean closeout. After a published closeout, a warning
`<id>: left open — …` means that thread stayed open; except `not on the PR`,
closeout is still owed (`pr status` still shows it). A successful bare
`--finish` (no `--triage`) prints no JSON; `--fix --finish` still does.
The summary is meant to describe
a finished conversation, so don't publish before the discussion is done. A
handed-back (`needs_human` / `declined`) thread, review-body or PR-comment
item with no answer on GitHub refuses the summary (exit 1, closeout still owed);
an item the table folds under a thread that restates it is covered by that thread.
Answer it with `--reply` (a thread or `rb-<review>`; never a PR-comment `ic-<id>` item),
`--settle`, or `--finish --post --track <id>` and re-run. A PR-comment item is also answered
by a PR comment of ours that opens with a verdict (`Fixed`, `Dismissed`, `Applied:`) and cites
its `#issuecomment-<id>`; prose without one does not count. A
drafted run recorded nothing as posted, so the queue is intact — never re-run
`--fix` to get back to it. `--finish` without `--post` logs every snapshot item
as `<id>  <outcome>` plus `"<finding>"` when the item has a finding (and the
commit SHA when it has one) before the draft summary.

The finish phase also reconciles what it fetches against the recorded outcomes,
and grades what it finds. A thread carrying a reply of ours that names a verdict
is recorded as fixed. A thread that is merely resolved on GitHub, with no such
reply, is recorded as `settled_elsewhere`: nothing is owed on it, but nothing is
claimed either, so it is counted apart from `fixed`, attributed to no commit,
and never filed to the tracking issue. That bucket is a reconciliation result
rather than a fix-pass one, so it appears in the summary comment and the state
file — not in the `fix_pass` object `--fix` prints, which is built before the
finish phase runs.

**Preview the closeout first whenever you are passing `--track`.** The tracking
issue body and the deferral replies are the exception to Step 3's drafts: the
finish phase builds them, so the fix pass never printed them and the user has
not seen them. Run the same command without `--post` — it drafts both to stderr
and sends nothing:

```bash
pr comments --finish --track <thread_id> ... [--repo-dir <PATH>]
```

Show those drafts, get approval, then re-run with `--post` added. `--track` is
required for the preview to render anything: without it the finish phase files
nothing, so there is no issue body to draft. The preview costs one GitHub fetch
and no AI call — the issue body and deferral replies are templated, not
generated — and it leaves the queue intact like any other drafted run.

Pass one `--track <thread_id>` per thread the user chose to track — in Step 3,
or, on the resume path, in the earlier pass or in the request that sent you
here. Omit the flag entirely when they chose none, or when you cannot see what
they chose — a bare `--finish` files nothing and lists the unfiled ids. Use
`--track-all` only when the user has reviewed the whole deferred set and asked
for all of it. Never infer `--track` from the fact that a thread was deferred:
the reply it posts says a reviewer's finding was triaged and postponed, under
the PR author's name.

**Follow-ups reach the PR description.** A follow-up is an issue the work deferred:
one `--track` files, or one that already exists (a rollup, a hand-filed issue)
that a reply points at. Name each existing one with `--follow-up <ID>` (or
`--follow-up <ID>=<title>`, repeatable) on `--finish`; the run records it in the
branch's ledger and, with `--post`, writes it into the PR description's
`## Follow-ups` section. Do this for every follow-up a thread settles, including
a reviewer's "can be a follow-up" nit — that is a tracked deferral, never a
`dismissed`. `--follow-up` needs `--finish`.

If the user wants changes to a reply first, edit and post it manually (below),
then run `--finish --post` for the rest.

For manual replies to `needs_human` threads, write the body to a file under `/tmp/workbench/` (never in `<container>/workspace`), show it to
the user, and publish it with `--reply --post`:

```bash
pr comments --reply <thread_or_comment_id> --body-file <PATH> --post [--repo-dir <PATH>]
```

`--reply` is a write like every other one here, so it needs `--post`. Without it
the run prints the body under `DRAFT (not published)` and sends nothing — which
is the command to use when the user should read the reply before it lands.
`--body-file -` reads the body from stdin.

`--reply` takes the thread's node ID, any comment `databaseId` in it, or a
`...#discussion_r<id>` URL. It edits our standing reply when that reply is still
the last comment on the thread — resolved or not — and posts a new one only once
a reviewer has answered, so a revised position replaces the old one instead of
stacking under it. Do **not** call `gh api .../replies` directly: that path has
no dedup, and it is what leaves a thread holding several of our comments that
disagree.

`--reply` also answers a review body — a review ID, `rb-REVIEW_ID` or
`rb-REVIEW_ID-N` — in the summary comment, since GitHub cannot reply to one.
All three name the same review, which gets one answer, and only a review the PR
lists or one the fix snapshot holds items from — any other id is refused, since
a stored answer cannot be retracted. A thread match wins when the same number
is also a comment id in a thread.

```bash
pr comments --reply <reviewId | rb-<reviewId> | rb-<reviewId>-<n>> --body-file <PATH> --post [--repo-dir <PATH>]
```

With `--post` the answer is stored per review and the summary is re-published
through the `--finish` path; the answer is a marked block under `### Replies
to review comments`. Open `needs_human` / declined items cut from that review
are recorded as settled elsewhere (no code-fix claim); deferred items are left
so they can still be `--track`ed. If that publish cannot happen (a push still pending, or a post
GitHub refused), the run says so and the next `--finish --post` publishes it.
Without `--post` nothing is stored and the draft is printed — unless a push
is still pending, in which case there is no draft body. Answering again
replaces the block, including one someone edited by hand. A block is written
when on no summary, re-rendered on an in-place edit, and restated on a fresh
comment only when revised; unlike a row, there is no activity test. A
hand-edited block is kept with a warning unless `--reply` for that review
replaces it. A block carrying reply text this checkout lacks is another
checkout's and is carried forward; on `--finish`, a dismissal-only block for a
review this checkout holds items from is dropped, with a log line, as withdrawn.

A reply that has been rewritten by hand is never replaced by a later pass. The
fix queue re-drains every fixed thread on each round, and the templated body
would otherwise overwrite the reasoning someone wrote in its place. The run
names each thread it skipped for that reason; use `--reply` on one to replace it
deliberately.

Print summary: fixes applied, replies posted, threads resolved, threads still open.

---

## Constraints

- Never pass `--post` on a round that is not clean before the user has seen the drafts and approved them.
  The fix pass does not draft the tracking issue or the deferral replies — only
  the finish phase renders those, so `--finish --post --track` publishes text
  nobody read unless the drafted `--finish --track` ran first
- Never re-run `--fix` after a **completed** pass whose drafts were already
  produced. The queue is intact, and regenerating it means `--post` publishes
  text they never saw — the same violation as posting before approval. An
  interrupted `--fix` is different: re-run `pr comments --fix` on the same HEAD
  to resume it; `--no-resume` starts over
- Never apply fixes without user confirmation for `needs_human` items
- Never hand-edit the thread ledger (`pr-comments/state.json`, under the run's
  target directory in the workbench state root) to mark a thread settled.
  `--settle` is the supported path and resolves the commit the row will cite;
  editing the file by hand is how a summary comes to claim a fix nobody can open
- Never leave a thread the user fixed by hand unrecorded. `--finish` renders
  from the snapshot, so an unrecorded fix publishes a summary that contradicts
  the branch and keeps `pr status` reporting `⚠ closeout owed`
- One reply per thread. If our position changed, revise the existing reply via
  `--reply` — a second comment leaves the reviewer holding two answers and no
  way to tell which one stands
- Back every factual claim with a SHA-pinned blob permalink (`git-workflow/SKILL.md` § Replying to Review Comments).
- Never file a `deferred` thread on the tracking issue without the user
  choosing to — deferral is a decision, not a fallback for a failed fix pass.
  Pass their chosen ids to `--track`; `--track-all` is the one blanket form,
  and only after they have reviewed the whole set
- Never auto-resolve contested or ambiguous threads — only verified ones. Never resolve a thread whose verify cell is not `verified` or whose reason says the ask remains; that demotes to `needs_human`, not a hedged `already_addressed`
- Never `already_addressed` a bundled comment unless every bullet is checked against the published artifact (generated spec / MDX), not a nearby source file
- A reply that names a `file:line` must be the file that implements the reviewer's claim. A roots list, hide-list, or exclude map is not the rewrite
- Handle bot reviewers (Gemini, CodeRabbit, Maximus, etc.) the same as humans —
  including their review bodies and overflow issue comments
- Never ask the user which subset of a reviewer's findings to take; every
  finding you have read is owed and enters the pipeline before any item is
  settled as `dismissed` or `--track`ed
- If conflicting suggestions exist, flag both and apply neither until resolved
