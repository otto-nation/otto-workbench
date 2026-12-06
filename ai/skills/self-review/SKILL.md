---
name: self-review
description: "The self-review policy before opening a PR: run pr review --self --fix, read what the fix pass did against the diff, and check that a review covers the commit being shipped. TRIGGER when: about to create or mark ready a PR, reading a self-review or fix-pass summary, deciding whether a review is stale after HEAD moved, or on a third review round on one subsystem. SKIP: running the review itself (use self-review-fix); reviewing someone else's PR."
source: otto-workbench/ai/skills/self-review/SKILL.md
kind: rule
invocation: "/self-review"
trigger: "Use before creating a PR, when reading a self-review or fix-pass result, or when a review may be stale because HEAD moved."
skip: "Do not use to run the review (use self-review-fix) or to review someone else's PR."
---

# Self-Review

## Before PR Creation

Before creating a PR (via `pr create`, `gh pr create`, or any method):

1. Run `pr review --self --fix` on the current branch
2. Read the review file from `~/.local/state/workbench/reviews/` and present what the fix
   pass did — findings fixed, findings left open, and the reason each was skipped
3. Work through whatever it left open as the user directs
4. When the pass left nothing open that needs a decision, create the draft PR without asking
   — a draft is not a claim the work is finished and costs nothing to close. Stop and ask
   only when findings remain open, or the fix pass committed something that changes the
   branch's intent

Do not act on a finding before step 2. The fix pass is working the same list you are,
and a finding you fix or file while it runs is duplicated work at best — at worst you
file an issue for something the pass is committing as you write it. Read what it did
first, then act on the remainder.

Read what it *did* from the diff, not from what it said. See § The Summary Is a Claim
About the Tree below — a finding the summary reports as skipped may be one the same
commit changed the code for.

`--fix` is part of the command, not an upgrade to it. Reviewing without it produces a
findings list somebody then has to apply by hand — a slower, sloppier version of the pass
the fix agent would have run, and a second round trip before the branch is shippable. It
costs an extra agent pass, and that is the trade: the bare `pr review --self` is right only
when you want the findings *without* the edits — sizing up a branch you are not about to
ship, or reading what a review says before deciding whether to act on it.

Add `--push` only when the branch already has an open PR, so the fix commit reaches the
branch someone is reading. Before the PR exists, `pr create` does the pushing and the
local commit is enough. `--push` requires `--fix`, which in turn requires `--self`.

The `self-review-fix` skill is the one documented exception: it always passes `--push`,
because it has no promise that `pr create` runs immediately afterward, and leaving a
gap between the fix commit and its push is the same risk this rule exists to close. Follow
the conditional form above for a manual invocation that PR-creates itself right after.

When running from a different directory than the target repo, use `--repo-dir`:
`pr review --self --fix --repo-dir /path/to/worktree` — the flag is `--repo-dir`, not
`--repo`.

Skip only when the user explicitly asks ("skip the review", "just create the PR"), or when one self-review already ran and this owner is outside `review.once_except` (default `usemaximum`) — then `pr create --draft --skip-review "one self review per PR only"`. A task that lists steps ending in `pr create` without a review step is not a skip request — run the review, or ask. `pr create` enforces this (refuses when no self-review covers HEAD — § The Review Covers One Commit) and proceeds with `pr create --draft --skip-review "<reason>"` when there is no review at all, when one already covers HEAD, or when a review exists and this owner is outside `review.once_except`. `--skip-review` of a stale review is refused only for owners in `review.once_except`. The reason is required, recorded on the trail; quote the user's words, except for the once-per-PR phrase above. `--dry-run` reports without refusing an uncovered HEAD, but still refuses a stale `--skip-review` for owners in `review.once_except`. `--no-verify` does not skip it.

## The Summary Is a Claim About the Tree

A fix pass's commit message and terminal summary are rendered from the agent's own boxes
on the tracking file. The commit is not: staging takes every path the pass touched that
belongs on the branch, with the outcomes unread. "Belongs" means a finding anchor or a
test or `_support` module named for one — not every file on the PR. A PR file that is
not an anchor stays in the worktree with a warning, for the operator (for example an inventory file
a verify agent used as a fixture). Attribution between
the two is by path, and an agent that answers a finding by editing its caller or its test
moves a file no check can tie back to it.

The verify agent and the repo's `fix.verify_command` also run in the real worktree.
Containment snapshots content around each of those phases and restores anything they
wrote (including tracked files under an ignored path), so a verify rewrite of a file already dirty (or of a PR file the pass never
asked about) cannot ride into the commit. Clobbered bytes are saved under the pass's
`containment/` artifacts. The comments pass also grants the default-branch worktree
as an extra directory; that grant is writable on both backends, so the same
content snapshot wraps it around the pass and restores any path the agent changed
(`containment/extra-worktree/`). Operator dirt the agent did not touch is left as
it was, and so is anything a fast-forward of that worktree changed while the pass ran. The restore is by content, so it cannot tell the agent from you: an edit you
make in that worktree while the pass runs is put back too, with your version saved
under the same directory. Before the agent runs, files already dirty in the worktree
are copied under the pass's `dirty-backup/` artifacts so an overwrite of the operator's
uncommitted edit is restorable from disk. Tool denials on the verify agent are extra; process writes
bypass them, which is why the restore is the control. A pass whose agent switched
branch or rewrote history is refused at landing rather than committed onto the wrong base;
a commit made on top is tolerated and recorded. The agent's `git` refuses commits and
pushes in the fix worktree; this is not a sandbox.

So `Skipped: [M1] no auto-fix` could sit on top of a commit containing the edit for M1,
by three routes. Two now report themselves; the third cannot:

| What the agent did | What happens now |
|---|---|
| Ticked `needs a person` and changed the code anyway | Contradicted and sent to the gate, as a deferral already was |
| Deferred where the anchor file did move, gate reached no verdict | Says so in the row, instead of falling back to `no auto-fix` |
| Edited a caller or a test, deferred the finding | **Unreported by outcome.** A pass claiming no fixes at all lists the files it is committing; a pass with one real fix among them does not |

The third is the path-attribution ceiling and is not closeable by a check: a file moving
is evidence that something happened, never that *this item* is what happened. That is
what this manual step is for.
A pass that leaves files it changed out of its commit now says so — on the console and as a
`fix_pass_left_dirty` trail event (`otto-log query --event-type fix_pass_left_dirty`).
When any of those files were already dirty before the pass, the warning names
`dirty-backup/` under the pass artifacts, which holds a bytes-exact copy of each such
file as it was before the agent ran.

A change reaching main this way is the worst case — not unreviewed, but *reported as
absent*, so nobody looks. A regression shipped this way is invisible to the one artifact
everyone reads afterwards.

Therefore, at step 2 above, audit the diff:

1. `git show --stat HEAD` for what the pass actually touched
2. Read the hunks against the findings list, not against the summary
3. Any finding reported skipped or declined whose code moved is unreviewed work — review
   it now, or revert that hunk. Do not take the annotation as a statement that nothing
   happened
4. Read each *applied* finding that removes or reverses behaviour against what the
   operator approved — the spec, the plan, their stated direction. The reviewer and the
   fix agent see the diff and the findings, never that conversation, so a should-fix
   that undoes a chosen behaviour is applied without a flag (observed 2026-12 through
   `pr review --self --fix`: automatic expansion on launch was removed as a finding
   after the operator had specified it). Revert that hunk and say why on the PR;
   the finding was a question about intent, which only the operator can answer

A `commit failed` line means HEAD did not move and the work is staged — inspect
`git status`. Ticked boxes without a SHA are not fixes.

### The tally now says what stood behind it

The counts line is no longer a bare claim. Before `landing` renders it, the pass runs the
command the repo declares in `fix.verify_command` over the tree it is about to commit, and
the result qualifies the tally in the line itself:

| What the body says | What it means |
|---|---|
| `3 fixed, 1 skipped` | The repo's checks ran and came back green |
| `3 fixed, 1 skipped — but the repo's checks are RED with these changes` | At least one of those fixes is wrong, or a test beside one is stale. The failing output is in the body |
| `3 fixed, 1 skipped (unverified: no fix.verify_command declared)` | Nothing ran. This is the pre-gate behaviour, and the parenthetical is there so it stops reading like the green case |
| `3 fixed, 1 skipped (unverified: the repo's checks timed out after {N}s)` | The command timed out. Neither a pass nor a fail. Rows the gate did not verify stay unverified, and the fix commit is never counted as reviewed (`covered_sha`) |
| `3 fixed, 1 skipped (unverified: the repo's checks could not run)` | The command could not start. Neither a pass nor a fail. Rows the gate did not verify stay unverified, and the fix commit is never counted as reviewed (`covered_sha`) |
| `3 fixed, 1 skipped (2 without a test)` | Two claimed fixes changed behaviour-bearing code and the commit holds no test for their anchor. Each row reads `no test for <file> in this commit`, is unverified, and blocks `covered_sha` |
| `3 fixed, 1 skipped (unverified: the checks ran with N file(s) this commit leaves out)` | Green, but over a tree holding files the pass touched and did not commit, so it says nothing about the commit. The body names the files. `Fix-Checks: partial` |
| `3 fixed, 1 skipped (unverified: the checks rewrote N tracked file(s), which were restored)` | Green, but the checks rewrote tracked files that containment restored, so they passed against content the commit does not hold. CI will likely fail on exactly those files. `Fix-Checks: partial` |

A `Fix-Checks: partial` commit means part of a fix is still in the working tree: run `git status --short` right after the pass, read what it left, and commit those files (they usually complete the committed half: observed 2026-11, the pass committed the script half of a UI fix and left its markup, its CSS rule and the regenerated doc behind, so the committed tree had a script writing to an element that did not exist), then re-run the review on the new HEAD before opening the PR (the review covers one commit).

This closes the *collateral* half of the problem — an edit that breaks something no finding
named. It does not close the attribution half above: one command over the whole pass cannot
say which of sixteen items broke the tree, which is why a red run marks every claimed fix
unverified rather than demoting one of them. Read the diff either way.

### The fix pass owes a test for every behaviour change

Every `fixed` box that changes behaviour names the test that fails without the change
(`Test: <name> — <what it asserts>`), or says `No test: <reason>`. A rename, comment or
formatting fix is exempt, and so is a static-analysis item, whose oracle is the checker.
The pass checks this mechanically after the verify gate: a claimed fix whose anchor is
behaviour-bearing code, with no test for that anchor in the commit and no `No test:`
reason, is reported unverified in its row, the commit body and `review.md`, and the
tally carries `(N without a test)`. The check attributes by path, like the rest of this
section, so a test written for another finding in the same file satisfies it — read the
test against the finding. A `No test:` reason on a change that does alter behaviour is
`not verified` at the gate. A new test is committed with its fix when it is named for the
anchor (`foo_test.py`, `test_foo.py`, `foo.test.ts`, `foo.spec.ts`, under `tests/` or
`__tests__/`); any other new test file stays in the worktree with a warning.

A green tally is not a green review. It means the selected checks pass with those edits in
the tree, which is weaker than every fix being right — that judgement is the verify gate's,
and it is rendered on the rows, not in the tally.

In a repo with no `fix.verify_command`, everything in this section reduces to the
parenthetical, and the diff audit is the whole of your protection. Set the key.

A row reading "the gate reached no verdict" or a footer naming files no fix claims is the
pass telling you where to start. Neither is a finding against the agent: both mean the
evidence is in the diff and nowhere else.

This is the same failure as a masked exit status (`testing.md` § Reading a Suite Result):
an artifact that reports on work is not the work, and the report is the thing that can
quietly be wrong while the work is fine — or the reverse.

## Published surface PRs

A PR whose goal is a share-ready docs or OpenAPI surface is reviewed against the
generated artifact, not the generator. Self-review includes a grep of
`doc-serve/api` (or the repo's equivalent published output) for the leak classes
in the ticket. Mechanism (an exclude-method works; a root was dropped) is not
the review; the contract is (can a partner follow the quickstart; would you hand
this URL to a prospect). A self-review that does not open the generated specs is
the same class of error as `already_addressed` pointing at the wrong file.

Known leaks on a goal-named PR stay in the diff. Putting them in Follow-ups so
the title can still say share-ready is the PR incomplete, not a follow-up.
Observed 2026-11 through `pr review --self` on a share-ready docs PR: leaks the
pass deferred were the ones external review treated as blocking. Revisit when a
docs-surface self-review is required to grep the published output.

## Three Rounds Means the Review Is Not Seeing the Defect

A review round answers the findings in front of it, and a fix round answers them one at a
time. Neither is shown the subsystem whole. When round after round keeps producing
findings in the same lifecycle, the loop has stopped converging on a defect and started
walking around one.

The signal that it has gone wrong is a round that *reinstates* what an earlier round
removed. A fix pass on a branch whose entire purpose was removing a hang on interrupt
reintroduced the identical hang one level up, in the context manager wrapping the code it
was editing — a correct answer to the finding it was given, and a regression of the
branch.

So after the third round on one subsystem, stop taking findings and audit the whole
thing yourself: every path into it, every path out, and every teardown. Both times this
has been done here it surfaced defects no round had reached. Feed the result back as a
single change rather than as round four — the loop's failure mode is incrementalism, and
one more increment is not the fix for it.

The fix pass enforces the count itself, as `review.rounds` (`review-dev.md` § Round state and the fix cap).
It counts consecutive rounds that did not come back clean, each following a
fix that landed, and at the cap it refuses the automatic pass. The review still runs, and
a clean round re-arms the pass. The cap is the audit instruction above made mechanical, so
there is no flag to bypass it: audit, fix by hand, re-review. The mechanism counts per
branch, not per subsystem, so a loop that changes subsystems each round is still yours to
recognise.

## The Review Covers One Commit

A review is written against the SHA in its `<!-- head_sha: -->`, and says nothing about
anything committed after it — with one exception the fix pass earns itself. Two commits
pushed after a passing review are two commits that reached the merge unreviewed, however
green the review file looks.

1. Before creating a PR, check the review's `head_sha` — or its `<!-- covered_sha: -->`
   when the header carries one — against `git rev-parse HEAD`. If HEAD has moved and this
   owner is in `review.once_except`, re-run the review with `--fix` — do not open the PR on
   the strength of a review of an earlier commit. `pr create` makes this check itself and
   refuses on a mismatch for those owners. Outside `review.once_except`, one self-review per
   PR is enough: `pr create --draft --skip-review "one self review per PR only"`
2. A fix pass's own commit is covered when the pass qualified it, and the header then
   names it as `<!-- covered_sha: -->`. It qualifies only when the commit landed on the
   reviewed commit, the repo's checks were green over it, the verify gate verified every
   fix it claims, and it touches nothing but the fixed findings' files and their tests —
   never the file of a finding the pass left unfixed. A later fix pass that lands on a
   covered fix commit is covered in turn. When the header carries no `covered_sha`, or
   HEAD has moved past it, the fixes are unreviewed for owners in `review.once_except`:
   re-run with `--fix` before creating the PR. For other owners use the once-per-PR
   `--skip-review` path. A commit you make by hand is never covered, and neither is a
   fix commit with a hand commit beneath it
3. If the branch already has an open PR and you have pushed to it, re-run the review with
   `--fix --push` (see Before PR Creation above). A push you made by hand needs a PR comment
   saying what changed; the review's own push does not. See
   `git-workflow/SKILL.md` § A Branch With an Open PR Is Shared

Re-running is not cheap. Six rounds on one branch cost about $13 and 44 minutes, two
thirds of it in verify runs, while every round's fix commit invalidated the review that
produced it. `covered_sha` is what bounds the loop now, not habit. It still finds real
defects when a re-run is owed: a second pass over a branch whose first pass was clean
has caught an injection left open by caller discipline, a docstring overclaiming what
its tests covered, and duplicated test logic across two suites.

## Session-Start

Check `~/.local/state/workbench/reviews/` for a self-review matching the current repo and branch:

1. Read it and check `<!-- covered_sha: -->` when present, else `<!-- head_sha: -->`,
   against current HEAD (`git rev-parse HEAD`)
2. If HEAD matches: present unresolved findings summary (count of open `- [ ]` items by severity)
3. If HEAD has moved: note the review may be stale. For owners in `review.once_except`, offer to re-run with `--fix`; otherwise the once-per-PR `--skip-review` path applies
