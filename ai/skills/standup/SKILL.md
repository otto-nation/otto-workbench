---
name: standup
description: "Inventory the current user's PRs in this GitHub org and format a standup update (landed, ready for review, ready for re-review, comments needing to be addressed, conflicts, CI failures, conflicts and CI failures, approved, approved with comments, drafts). TRIGGER when: user asks for a standup, standup update, or what landed vs what they are working on. SKIP: reviewing a single PR (use reviewer or pr-threads); sweeping many PRs with pr batch; filing or pushing."
source: otto-workbench/ai/skills/standup/SKILL.md
invocation: "/standup"
trigger: "Use when the user asks for a standup, standup update, or a landed vs working-on breakdown of their PRs."
skip: "Do not use for reviewing one PR, addressing review comments, or running pr batch."
---

# Standup

Chat-only inventory of **your** PRs in **one GitHub org**. Default org is the
owner of the repo this session is in. If the user names a different org, pass
`--org` to the gatherer.

Do not ping anyone. Do not open, close, or edit PRs.

## Cheap path

The facts come from the gatherer (no model). Formatting is a cheap read-only
pass over that JSON. Do **not** call `gh` yourself, and do not walk the git
tree.

1. Run the gatherer from the session repo (add `--org ORG` only when the user
   named one):

```bash
standup
```

A non-zero exit is a hard stop: print stderr and do not invent buckets.

2. Format the JSON. Dispatch a read-only `light` subagent at `thinking: low`
   when the harness has one; otherwise format it yourself from the JSON and
   stop. The formatter sees only the JSON. It does not run `gh`.

## Output

Use these sections, in this order. Omit a section that has no rows.

Each open PR belongs in exactly one section, assigned by the gatherer's
`bucket` field in this priority order:

1. Draft (`still_draft_with_comments` when comments are owed, otherwise `still_draft`)
2. Owed comments on an unapproved PR (`comments_needing_address`) — wins over
   conflicts and CI failures; real blockers stay on the row
3. Conflicts and/or CI failures (`conflicts_and_ci_failures`, `conflicts`,
   `ci_failures`) — wins over approval with or without owed comments; `owed`
   and `approved_by` stay on the row
4. Approved (`approved_with_comments` when comments are owed, otherwise
   `approved_not_merged`)
5. Prior human review activity (`ready_for_re_review`), otherwise no human
   reviews yet (`ready_for_review`)

Trust the gatherer's `bucket` verbatim. Do not move PRs between sections.

## Landed

`landed` — grouped by theme when there are enough rows (docs, CI/tooling,
product, …).

When both Landed and at least one open-PR section are present, separate Landed
from the first open-PR heading with two markdown `---` rules (blank line above,
between, and below) so open work never sits directly beneath Landed:

```markdown
---

---
```

## Ready for review

`ready_for_review` — open, not draft, no owed comments, no conflicts, no CI
failures, not approved, and no human reviews yet.

## Ready for re-review

`ready_for_re_review` — open, not draft, no owed comments, no conflicts, no CI
failures, not approved, with prior human review activity.

## Comments needing to be addressed

`comments_needing_address` — unaddressed review threads, review bodies, or PR
comments (`pr.owed_feedback.comments_need`). Bot threads, review bodies, and
review-bot comments count the same as human ones. A review body already answered with a published
reply, or superseded by the same reviewer's later approval, is not owed.

## Conflicts

`conflicts` — merge conflicts only (no CI failures); wins over approval, even with owed comments.

## CI failures

`ci_failures` — failing CI checks only (no conflicts); wins over approval, even with owed comments.

## Conflicts and CI failures

`conflicts_and_ci_failures` — both merge conflicts and failing CI checks; wins
over approval, even with owed comments.

## Approved, not merged

`approved_not_merged` — approved, with no owed comments, no conflicts, and no
CI failures (may still carry `pending`, `behind`, or `blocked` in `blockers`).

## Approved, with comments

`approved_with_comments` — approved, with owed comments and no conflicts or CI failures (unanswered review
bodies, threads, or PR comments). Not waiting on the author to fix anything
by default; read `owed` to see what is left.

## Still draft, has comments

`still_draft_with_comments` — draft with owed comments (same rule as above).

## Still draft (not ready)

`still_draft` — draft with no owed comments.

Each row is one line:

`url — title — +N/−M`

Use the JSON `url`, `title`, `additions`, `deletions`. If `additions` is null,
omit the diff suffix. If `deletions` is null, write `+N` only. If `blockers` is
a non-empty string, append ` — ` and that field after the diff (or after the
title when there is no diff). Copy `blockers` verbatim. Do not invent blockers.
Do not omit them. If `owed` is a non-empty string, append ` — ` and that field.
Copy `owed` verbatim (e.g. `1 unresolved thread`). Do not invent owed text.
Do not omit it.
If `approved_by` is non-empty, append ` — approved by ` and that field. If
`commented_by` is non-empty, append ` — comments: ` and that field. Copy both
verbatim. Do not prefix logins with `@`. Every open section uses this.
No indented body. No file counts. Full GitHub URLs.

## Prompts to clear each section

Under the heading of each section below, after its rows, add one line
`Prompt: ` followed by a copy-pasteable request naming that section's PR
numbers (`#6419, #5943`; write `repo#number` when the section mixes PRs from
different repos). Write it from the table; only the PR list varies. A
section with no row gets none, and neither do Landed, Ready for review, Still
draft (not ready), or Approved, not merged (nothing for the author to do).

| Section | Prompt |
|---------|--------|
| Ready for re-review | `re-review PRs <numbers>: read what changed since the last review` |
| Comments needing to be addressed | `address review comments on PRs <numbers> with pr comments` |
| Approved, with comments | `check the owed review comments and unresolved threads on PRs <numbers> for demands; reply or settle with pr comments, then leave them for the merge queue` |
| Conflicts | `update PRs <numbers> onto main and resolve conflicts` |
| CI failures | `fix the failing CI checks on PRs <numbers>` |
| Conflicts and CI failures | `update PRs <numbers> onto main, resolve conflicts, then fix failing CI` |
| Still draft, has comments | `address review comments on draft PRs <numbers> with pr comments` |

To post the standup to Slack instead of printing it, run
`workbench-slack standup --channel <id>` (a dry run that prints the message),
then the same command with `--post`.
