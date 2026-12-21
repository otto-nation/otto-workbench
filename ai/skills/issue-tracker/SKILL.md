---
name: issue-tracker
description: "Issue tracker conventions: resolving which tracker a repo uses (github, linear, jira), filing, assigning, labelling and linking issues, attaching analysis as a tracker document, and per-provider CLI patterns. TRIGGER when: creating, editing, searching or closing an issue, filing a follow-up or deferred item, attaching an analysis or plan to an issue, or asked which tracker a repo uses. SKIP: opening a PR (see git-workflow); reading an issue a user pasted."
source: otto-workbench/ai/skills/issue-tracker/SKILL.md
kind: rule
invocation: "/issue-tracker"
trigger: "Use when creating, editing, searching or closing an issue, filing a follow-up or deferred item, attaching an analysis or plan to an issue, or when asked which issue tracker a repo uses."
skip: "Do not use when opening a PR (use git-workflow) or when only reading an issue the user pasted."
---

# Issue Tracker

## Which tracker this repo uses

- The SessionStart context line answers this: a configured repo shows `Issue tracker: {provider}` (e.g. `Issue tracker: github`); an unconfigured one shows `Issue tracker: not configured — ask before filing, then record the answer by running otto-workbench config set issues.provider PROVIDER`. Use it — do not infer a tracker from a branch name, a CLI that happens to be installed, or another repo's convention
- When no such line is in your context, the harness you are running in has no SessionStart hook — that is Claude Code's, and the absence says nothing about the repo. Ask the same question of the same source directly: `otto-workbench config get issues.provider`, which prints the scope it resolved from, the value, and the file holding it. No value is the unconfigured case below, not a reason to guess
- When it reads unconfigured, ask before filing, then record the answer with `otto-workbench config set issues.provider PROVIDER` — add `--project` to record it in this repo's `.workbench.yml` instead of for every repo on the machine. Never pick one silently
- Record it through that command rather than by editing `config.yml` or `.workbench.yml` by hand. The command refuses a key the installed workbench does not read; a hand-edit under a key you read out of a stale worktree is dropped on the next read, and nothing reports it — the value is simply gone and the question comes back days later
- For a repo other than the one this session is in, the Project Registry table in `~/.claude/machine/machine.md` names each registered repo's tracker in its `Issues` column, resolved through the same scopes the SessionStart line uses when the profile was written. A bare value is the repo's own answer, from its checkout or from the file above its worktrees. A value tagged `(global)` is one it only inherits from the machine — usable, but the repo has not said so itself, so record it with `--project` or `--container` if you are working there and want it pinned. A row reading `unset` is a repo that has never declared one at any scope — it is a question still owed, not a repo without a tracker
- Only the section below matching the resolved provider applies. The others describe CLIs this repo does not file to

## Writing an issue (any tracker)

- Describe the problem and desired outcome — not implementation details. Structure as: Context (what prompted this), Problem (what's wrong), Goal (desired outcome). Keep specific files, code snippets, and implementation steps out of the issue body; they belong in `resolve-workspace`'s `plans/`. Do not upload that write-up as a Linear document or a GitHub comment unless the user asks — the recipes live under Linear and GitHub below
- Titles follow conventional commit format: `type(scope): subject` — same rules as git commit headers (72 chars, allowed types, no period). This keeps issues, commits, and PRs consistent
- When an issue's scope expands beyond its original title/description, retitle and rewrite the description to reflect the broader scope. If the original scope was a meaningful unit of work, preserve it as a sub-issue rather than losing that context
- Prefer sub-issues over expanding a single issue's scope when the work has distinct deliverables. A parent issue should describe the initiative; sub-issues should each be independently completable. Don't nest sub-issues more than one level
- Always assign the issue to its creator — unassigned issues get lost
- Nothing is truly out of scope. Work a change defers is filed as its own issue, linked from the one deferring it, rather than described in a section and forgotten
- A follow-up filed or found for a PR is also listed in that PR's `## Follow-ups`. `pr comments --finish --post --follow-up <ID>` records an existing issue and writes it there; `--track` files a new one and does the same. Do not leave it for the user to ask
- A dispatched subagent does not file, comment, or attach documents: it reports the deferral (what, why, suggested title, proposed document text) to its parent, which files or asks
- An issue filed as follow-up work — deferred from a PR, split out of a plan's out-of-scope section, or carved off an issue whose scope grew — carries the labels in `issues.labels`, which is `follow-up` unless the repo says otherwise. Read the resolved list with `otto-workbench config get issues.labels`; a repo that has opted out spells it `labels: []` and you label nothing
- Create the label when the tracker does not have one. Both CLIs resolve every label before they open the create call and fail the whole filing on one they cannot find, so an unknown label costs the issue rather than the label — `gh label list`/`gh label create`, `linear label list --all --json`/`linear label create --name X --team KEY`. The scripts do this themselves; it is only yours to do when you are filing by hand

## CLI patterns (any tracker)

- Extract the team/project key from the issue identifier — `ENG-1698` means team `ENG`, `PROJ-42` means team `PROJ`. Never run `team list` or `project list` to discover what you already have
- Read error messages before retrying — most CLI errors name the missing flag (e.g. "Could not determine team key" → add `--team`). Fix the specific problem, don't guess-and-retry
- Permission and OAuth scope errors are hard blockers — surface them to the user immediately. Running `auth status`, `auth whoami`, or other diagnostic commands cannot fix a missing OAuth scope; tell the user what scope is needed and stop
- When a CLI outputs JSON, pipe through `head -50` first to see the schema before writing `jq` filters — don't guess field paths

## Linear

Applies only when the resolved provider is `linear`.

- Create the issue before creating the branch — the branch naming convention requires the issue ID prefix, so the issue must exist first
- Assign with `--assignee self`
- In Pi, prefer `linear_search_issues`, `linear_get_issue`, `linear_create_issue`, `linear_search_projects`, and `linear_list_labels` over shelling out to `linear` for the same work. The CLI remains for Claude Code, for humans, and for Linear operations those five tools do not cover (comments, documents, relations)
- A project's identifier is its slugId or exact name, never the `P-ENG-123` display ID shown in a project's header. Resolve the slug from the project's URL (`.../project/<name>-<slug>`) or use the exact name
- Auth is the `linear` CLI (environment or keyring), not a Pi OAuth file. The Pi tools exec PATH `linear`; they do not read `~/.pi/agent/linear-auth.json`
- Search with `linear issue query --search "term"`. `linear issue list` is an alias for `issue mine` and takes no search flag at all — `--query` on it prints that subcommand's usage to *stdout* and exits 2, so a duplicate check written that way reads as a search that matched nothing. Never conclude an issue does not exist from a command whose output looked like help text
- `issue view --json` has no `relations` key — the schema is assignee, attachments, branchName, children, comments, cycle, description, documents, identifier, labels, parent, priority, project, projectMilestone, state, team, title, url. Relations are only visible through `linear issue relation list <ID>`, so absence in the JSON is the field never being returned, not the relation being missing
- Close on merge by passing the issue key (`ENG-123`) to `pr create`'s `--closes` flag (the invocation is in `git-workflow/SKILL.md` § PR Creation).
- Analysis, hide-lists, and ordered work the user asks to upload as a document go in a Linear document on the issue, not in the issue body and not as a file attachment. `linear document create --title "..." --content-file <path> --issue ENG-N --yes`. `linear issue attach` is a sidebar file that does not render — do not use it for Markdown analysis.
- Mentions in documents and comments are a bare Linear URL (`linear issue url ENG-N`). `@name` and `[text](url)` stay plain text. Collapsible sections: `+++ [title]` … `+++` (`linear markdown`).
- Team key is always the prefix of the issue identifier. Pass it explicitly where required:

| Command | Notes |
|---------|-------|
| `linear issue view <ID>` | View issue details |
| `linear issue view <ID> --json` | JSON output — pipe through `head` before jq. Carries no relations |
| `linear issue query --search "term"` | The only full-text search. Add `--all-teams`, `--include-archived`, `--search-comments` to widen it |
| `linear issue comment add <ID> --body-file <path>` | Comments live under `issue comment`, not on `issue` itself. `--body-file` for anything multi-line |
| `linear document create --title "..." --content-file <path> --issue <ID> --yes` | Markdown document on the issue. Analysis the user asks to upload goes here |
| `linear document view <slug>` | View a document |
| `linear issue attach <ID> <file>` | Sidebar file. Does not render. Not for Markdown analysis |
| `linear issue url <ID>` | Print the issue URL — paste it bare in a document or comment to mention |
| `linear issue create --team <KEY> --assignee self --title "..." --description "..."` | `--team` and `--assignee self` are required. `--project` takes slugId or exact name, never `P-ENG-123` |
| `linear issue create ... --label follow-up` | Repeat `--label` per label. Fails without filing when the label does not exist |
| `linear label list --all --json` | Team and workspace labels — check before creating |
| `linear label create --name follow-up --team <KEY>` | No upsert flag; always pass `--team`, or a duplicate name is ambiguous |
| `linear issue relation add <ID> <type> <relatedID>` | Types: `blocks`, `blocked-by`, `related`, `duplicate`. Requires `write` OAuth scope |
| `linear issue relation list <ID>` | The only way to read relations — `issue view --json` does not carry them |
| `linear team list` | Rarely needed — team key is in the identifier |

Parallel-safe: `issue view` + `create --help` lookups can run concurrently. Batch independent CLI calls in a single response.

## GitHub

Applies only when the resolved provider is `github`.

- Issues are addressed by repo, not by team — there is no team key to supply, and nothing should be skipped for want of one
- Assign with `--assignee @me`
- Close on merge by passing the issue number to `pr create`'s `--closes` flag; Jira-style keys are refused (the invocation is in `git-workflow/SKILL.md` § PR Creation).
- Pass `--repo <owner>/<repo>` *after* the subcommand — `gh issue view --repo x/y`, never `gh --repo x/y issue view`. Both parse, but the flag reads as the subcommand's everywhere it is documented, and under Claude Code the leading form also costs a permission prompt (`bash-tool.md` § Avoid Compound `cd` Commands)
- On GitHub Enterprise, set `issues.base_url` to the instance host. It moves the issue links, and the workbench passes the host to `gh` as `--repo HOST/OWNER/REPO` on every issue read and write — a bare `OWNER/REPO` resolves against gh's *default* host, which on a machine logged into both instances is whichever gh picked, not the one the repo lives on. Unset it and a filing lands on github.com
- Use the same three-part form in any `gh` command you run by hand against an enterprise repo, for the same reason
- The key does not authenticate that host. Run `gh auth login -h HOST` once per instance, or every `gh` call against it fails — the read leaves the review carrying the link with no issue context behind it, and `gh issue create`/`gh issue edit` fail the same way, reported as a separate `UNDELIVERED` result by the caller

| Command | Notes |
|---------|-------|
| `gh issue view <N> --repo <owner>/<repo> --json title,body,comments` | Pipe through `head` before jq |
| `gh issue create --repo <owner>/<repo> --title "..." --body-file <path> --assignee @me` | `--body-file` for anything multi-line |
| `gh issue comment <N> --repo <owner>/<repo> --body-file <path>` | Analysis the user asks to upload. GitHub has no document type; do not comment implementation that belongs in `plans/` unless they asked |
| `gh issue create ... --label follow-up` | Repeatable or comma-separated. Fails without filing when the label does not exist |
| `gh label list --repo <owner>/<repo> --limit 200 --json name` | Default limit is 30, which reads a label past it as missing |
| `gh label create follow-up --repo <owner>/<repo>` | Exits non-zero when it already exists. Not `--force`: that overwrites colour and description |
| `gh issue edit <N> --repo <owner>/<repo> --body-file <path>` | Replaces the body wholesale |
| `gh issue list --repo <owner>/<repo> --state open --json number,title` | |

## Jira

Applies only when the resolved provider is `jira`.

- No Jira CLI ships with this workbench. Issue links are built from `issues.base_url`, the host of this repo's Jira tenant — there is no public default, so a repo that has not set it gets no link at all. Issue IDs are `PROJ-123` shaped, the same pattern Linear uses
- Creating and updating issues is not automated for Jira. Report what would have been filed and let the user file it
