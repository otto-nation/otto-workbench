---
paths:
  - "ai/bin/review"
  - "ai/bin/review-*"
  - "ai/bin/ci-check"
  - "ai/bin/pr"
  - "ai/lib/**"
  - "ai/agents/reviewer.md"
---

# review Development

When adding or modifying a review phase, verify these integration points:
- `review/types.py`: `SEVERITIES` list, `SeverityConfig` fields (`posting`, `body_group`, `section`, `aliases`), `severity_by_key()`
- `review/merge.py`: iteration over `SEVERITIES` in `merge_records()` and `renumber_record()` — merging the group reviews into one document. Renumbering rewrites every visible finding and every reference together, so a new severity has to be in `SEVERITIES` for a reference to it to survive the merge
- `review/reconcile.py`: reconciliation against the prior review — `reconcile()`, `passed_over()`, `record_prior_findings()`. The ledger's other half is `review/reply_threads.py`: what the author did with the thread each posted finding opened (`fetch_reply_threads()`, `ReplyState`)
- `review/registry.py`: a builder in its phase table keyed by the new `Phase`, and the `artifact` its agent writes — the template and the output path come off the phase spec, so the builder supplies neither. The builder renders the Output section with `_artifact_format(job, extra, rereview=...)`, `rereview` being whether it built a prior section
- `review/artifacts.py`: the JSON artifact each phase's agent writes. A new field goes on the dataclass with a value in its `example()` — `review_artifacts_test` fails until both the example and a `FIELD_NOTES` entry exist — and the prompt shows it without a template edit
- `review/artifact_format.py`: the field guide and output format. Put the new field's `FIELD_NOTES` entry here, and its `CARRY_FIELDS` / `DERIVE_FIELDS` membership. A field only a re-review fills goes in `CARRY_FIELDS` too, so a first-round prompt neither shows nor explains it. `DERIVE_FIELDS` is the second hidden set: title, rationale and paths on a `FocusReport`, shown only when the Focus section asks the writer to add areas
- `review/focus.py`: the owner of focus areas. `ReviewJob.focus` is set only by orchestrate, the incremental carry and phase-1 adoption; a change to the merge or scoping rule is a change there
- `review/claims.py`: the owner of the claims ledger — the check, the fingerprint, `claims_of`, and `settle`. Answers live in `ReviewMeta.claim_answers`, keyed by `ClaimEntry.key` (source + text); they are folded at `store.write_review` and expire when an anchored file has changed since the answer's head. Sticky skips never touch derived findings. Settled, `--no-synthesis`, budget-cut, synthesis-fallback, and degraded-writer rounds re-settle unchanged claims; clean and all-groups-failed do not. Writers only (single, synthesis); a new phase never grows claim fields.
- `review/behaviours.py`: the owner of the behaviours ledger. Groups write it unchecked; writers are checked; `_publish` verifies cited tests.
- `review/record.py` `questions` / `verified`: not findings. Nothing that reads `findings` sees them; a prompt that renders `render_body` for findings omits `document.NON_FINDING_SECTIONS`. Agents write no IDs; `record.numbered_questions` numbers them, and `merge._rewrite_record` keeps their finding references current. A malformed question or verified note is dropped with a warning; a stray `id` key still fails strict load.
- `review/ingest.py`: `load_artifact`/`ingest_artifact` read an artifact strictly (`core.strict`) and give the agent one repair turn. `check=` is run-context validation on the same repair turn. Nothing parses agent markdown; `review.md` is rendered and never read back
- `review/record.py`: `review.json`'s schema. A change that is not load-safe bumps `SCHEMA_VERSION`, and either upgrades the previous version on load, as `_upgrade_v1` does for schema 1, or accepts that every existing review directory reads as stale
- `review/grammar.py`: the posted-comment wire format (`sid_marker`, `SID_MARKER_RE`, `BOLD_FINDING_ID_RE`, `BODY_FINDING_RE`) and the identity two findings are compared on (`FindingIdentity.of_fields`, which owns both the dedup key and the stable ID)
- `review/document.py`: `ReviewDocument.findings`, the one reading every consumer of a review's findings goes through
- `review-post`: `classify_findings()` posting routing. Posted comments wear the record ID (`M1`, `S2`) so a citation in the Summary names the same finding the comment labels. Record IDs restart each round, so nothing that has to survive to the next round may key on them. What survives is `FindingIdentity.stable_id`, which `format_inline_comment` writes into the posted comment as a `<!-- sid: -->` marker and `_match_thread_to_finding` reads back out. A pass comparing the words of a posted comment strips it first, the way `review_dedup` does; the fresh finding it is scored against carries none
- `agents/reviewer.md`, `agents/reviewer-lite.md`: the JSON artifact contract. `reviewer.md` is also the system prompt of the single, holistic and synthesis phases, so its embedded interactive example stays its last section and must strict-load as a `ReviewArtifact` (`review_contracts_test`)
- `lib/review-templates/`: the field names the Output prose refers to — they must exist on the phase's artifact

## Which base a review measures against

One resolver answers this for the whole subsystem: `pr.context.base_branch`,
whose rungs are an explicit `--base`, then GitHub's `baseRefName` off
`ctx.base`, then `git.topology.stack_parent` (nearest ancestor of HEAD the
trunk does not contain), then the repo's default branch. Both review flows call
it once at entry and thread the answer down; nothing below re-derives a base.

Two consequences worth keeping:

- The base reaches `review-orchestrate` on its argv (`OrchestrateRequest.base`
  → `--base` → `fetch_metadata`). That process rebuilds its metadata from the
  repo and PR number alone, so a base resolved on the near side and not put on
  the argv is one the pipeline never sees.
- The same value goes to `preflight.refuse_if_superseded`. A run whose
  supersession gate and diff name different bases refuses over commits it then
  declines to review, which is worse than either answer alone.

An operator's `--base` is validated before the run spends anything
(`preflight.refuse_unresolvable_base`) — it is the only rung that can name a
branch that does not exist, and an unresolvable base yields an empty diff that
reads as a clean branch. The derived rungs are deliberately not validated: a
name git cannot resolve there is a gap in the derivation, not a typo.

A base *name* becomes a *ref* in exactly one place, `review.collect.base_ref`:
`origin/<base>`, falling back to the local branch only when no remote-tracking
ref exists and the local one is a strict ancestor of HEAD — an unpushed stack
parent. Every range (`fork_point`, the file list, the diff, the commit log, the
delta's ancestry exclusion) resolves through it, which is what keeps them all
measured from one commit. A new range spelling `origin/{base}` by hand is the
bug this consolidated: an unpushed parent made it resolve to nothing, and a
review covering no commits reads exactly like a branch that changed nothing.

## Re-review reconciliation

A re-review accounts for every prior finding in its artifact's `prior_findings`:
one `review.record.LedgerLine` per prior finding, with the `id` and `path`
copied from the prior review, a `disposition`, and any detail in `note`.
`disposition` is `PriorDisposition`, and the strict reader (`core.strict`)
rejects any other value as a schema violation the agent gets one repair turn
to fix, so the words asked for and the words read are one enum.
`review.prompt_prior._LEDGER_FIELDS_INSTRUCTION` interpolates the enum's values
and an example entry serialised from a real `LedgerLine`, and
`TestLedgerFieldsInstruction` strict-loads that example back. A first-round
prompt shows none of the carry fields (`review.artifact_format.CARRY_FIELDS`): the
builder that built — or did not build — the prior section passes `rereview`
to `output_format`.
The ledger is merged across groups by `merge_records()` — one line per prior
finding ID, the strongest verdict winning in `PriorDisposition.precedence`
order (`Declined` beats `Still open` beats `Fixed`) — copied through by
synthesis, and cleared by `post_process_record()` before renumbering, since its
IDs number the prior review, not this one. Every writer publishes an empty
ledger, the clean-review path included. Changing any one of `LedgerLine`,
`PriorDisposition`, the merge, the synthesis templates or
`_LEDGER_FIELDS_INSTRUCTION` means checking the others.

`review.reconcile.reconcile()` gives every prior finding a disposition, and
`record_prior_findings()` runs it from `_post_process_review()` — before the
clear, which is the last moment the review still says what it made of them.
Sources, in the order they are asked: a ledger entry that `covers()` the prior
finding's `FindingRef` (its ID, and its path when the entry names one); the
identities the new review carries — each finding's own `sid`, copied from the
prior finding's `<!-- sid: -->` marker, its stable ID, and any sid marker in
the review's prose; then the tree, which settles a finding whose file is gone,
or whose quoted code was in that file at the prior review's `head_sha` and is
not in it now. A finding restated only in words is not carried. `DispositionSource`
records which source answered, so an inference is never read back as something
the review stated, and the tree is asked last because it cannot produce
`Declined`. Identity is `review.grammar.FindingIdentity.of_fields(path, line,
body)`, which answers both the dedup key and the stable ID, so two findings
cannot be duplicates for one pass and distinct for the other. A prior record
keeps the stable IDs it was stored with, including one upgraded from schema 1
by `review.record._upgrade_v1`, so the sid a posted thread carries keeps
matching even where the fields would hash differently.

What none of them settles is undecided, and `UndecidedReason` says which kind:
a location nothing could place is a defect here (`NO_LOCATION`), `NOT_CHECKABLE`
is a check there was nothing to run, and only `NOT_MENTIONED` is the review
passing a finding by. `_report()` prints them grouped in declaration order
(`NO_LOCATION`, then `NOT_MENTIONED`, then `NOT_CHECKABLE`) rather than as one
list, and the whole reconciliation, settled and not, is written to
`prior-findings.json`.

More rules keep an incremental round from re-raising settled work, all in
`review.convergence`. A prior finding the prior round declined, whose file is
outside `change_set(job)`, settles as `Declined` from `DispositionSource.PRIOR`
without a ledger line. A finding with a path and no line is scoped to the group
holding its file, so a skipped group carries it. New Nit and Idiom findings — neither
their sid nor their stable id is one the prior record holds (`is_new_nit`) — are dropped
at merge when their file is outside the delta (`drop_out_of_delta_nits`). The
ones inside it stay open but out of the fix pass's work set:
`_reconcile_and_verify` reads them while the record still carries sids
(`new_nit_ids`), `_publish` adds them to `ReviewMeta.held_nits` (the prior
round's held set plus this round's new ones; empty after a full round), and
`fix_candidates` applies open + not declined + not skipped, then `fix_work_set`
withholds every nit whose stable id is held. When the round is
incremental, no group failed, the groups that ran produced nothing and
`passed_over` is empty, synthesis and the disprove gate are both skipped and
`_write_settled_review` ships the merge; its verdict is derived like every review's.

- `review/verdict.py` `resolve_review_verdict(record, meta)`: the only verdict. Nothing stores or parses one; `render` states `verdict_line`, prompts never see it, and `readiness` reads counts, not the verdict.

A self-review records the files it read uncommitted (`ReviewMeta.dirty_files`),
and the next self-mode incremental round adds them to its change set, so an edit
reverted between rounds is read again. The self-mode delta's file list comes
from `review.worktree_delta.uncommitted_files` (numstat), never from the
budget-truncated patch. `--force` keeps a same-HEAD self-review full
(`ReviewJob.full_review`).

A sticky skip is not recorded when the pass committed the anchor file: the
change a mark waits for has already happened. A file already dirty before the
pass is attributed by path (`fix.scope.agent_changed`), so an edit there is
neither staged nor marked. A rename's old path is never on the review surface —
the file is gone, so nothing is unreviewed. `covered_sha` is GREEN over the tree
as the pass left it, including operator files that were dirty going in, and
before any pre-commit hook rewrite; tests qualify by filename stem
(`fix.scope.anchor_or_test`: `test_`/`_test`/`.test`/`.spec`/`_spec`/`Test` markers, `tests/`
or `__tests__/` roots, case and `-`/`_` folded, JS/TS suffixes interchangeable). `pr batch` passes `--force` on every review, so a
batch-driven same-HEAD dirty self-review stays full.

Because the ledger is cleared, `Declined` also has to survive on the finding
itself: a declined finding is carried forward with its prior `sid` and its
`declined` reason, and the runner believes the decline only when that sid is
one the prior round held (`review.artifacts.declinable_sids`) — an agent cannot
decline a finding of its own. The record keeps it as `Disposition.DECLINED`,
rendered `*(declined — reason)*`, and that disposition is what keeps the
finding out of `run_fix_pass`'s work set: a declined finding is never rendered
onto the tracking file and never costs the turns it would have bought. The fix
template treats a `ceiling:` or `ceiling-permanent:` marked tradeoff as grounds
for the agent's own `declined` box rather than a defect to fix.

Posting reads the same two marks and answers them differently, because they are
not the same case. A ticked box is work that is done, so `review-post` drops the
finding before it classifies anything — `ReviewDocument.open_findings` is the
reading it takes, and a review whose findings are all ticked posts its body
alone. So does a review with no findings at all: the summary, verdict and
static-analysis section are the review too, and `pr review --publish approve`
publishes the draft this leaves, read back from `post.jsonl`. Only a review whose body would
also be empty posts nothing. A decline is a judgement rather than work, so it
is stated: it is skipped by `classify_findings()` whatever the diff says about
its line, and rendered by `review.render.comment_body()` under its own heading in the
review body, apart from the findings the review is asking for. The ordering is
what makes either reachable — posting normally precedes any fix pass — so both
marks arrive only on a review posted after one, which is the run these two
answers exist for.

`*(skipped — reason)*` is the second annotation vocabulary, written by the fix
pass rather than by a review, and `Disposition.SKIPPED` is its single owner. It is
what `review.fix.apply_outcomes` records for a `needs a person` outcome,
the way it records `Disposition.DECLINED` for a declined one and
`Disposition.FIXED` for a fix. A skip is not work: `run_fix_pass` leaves it out of
the next pass, and `ReviewFixAdapter` records a `StickySkip` in `meta.json` keyed
by `path:line` with the anchor file's blob. Every publish applies the live marks
(`review.convergence.apply_sticky_skips`): a later round's finding at the same
anchor and severity is skipped while the file still hashes to the recorded blob,
and the mark is dropped once it does not. A finding that already carries a
disposition is left as it is: that verdict was reached before this pass ran.

The pass itself is `fix_engine`'s: `ReviewFixAdapter` supplies the open
findings, the path-scoped commit and the re-render, and the batching, the
agent, the retry and the landing are the engine's. The agent answers on a
generated tracking file rather than on `review.md`, so what the review document
says is what the pass decided rather than what an agent happened to edit.

## Round state and the fix cap

`review/rounds.py` is the one owner of "was this round clean" and "how long has
the loop gone without one". `_publish` stamps `ReviewMeta.rounds` (a `RoundState`:
`number`, `clean`, `streak`) from the prior sidecar, so every writer path — clean,
settled, unchanged, synthesised — inherits it and none defines clean for itself.
`run_fix_pass` asks `fix_gate(meta.rounds)` before it reads any finding.

- Clean is a completed round with no open must-fix or should-fix and no coverage
  gap. It reads `ReviewRecord.open_counts`, the reading the verdict takes, so a
  declined or skipped finding is open here as it is there. A partial or failed
  round is never clean. Nits never decide it
- The prior state is the `meta.json` already on disk, never `job.prior`: a run without
  `--prior-review` has no prior and would otherwise start the count again
- `streak` grows by one on a non-clean round only when the prior round's sidecar
  records a fix commit (`fix_commit_sha`); a prior round that fixed nothing leaves it
  where it was, and a clean round resets it to 0. A review of the commit the prior
  round already reviewed (a re-run, `--recover`, a sweep) adds no round and grows no
  streak, though it can turn clean
- `ReviewSummaryReport.workable` is 0 at the cap, so `pr fix` does not spawn a pass
  that `run_fix_pass` would refuse
- At `ROUND_CAP` (3) the fix pass logs `FixGate.reason` and returns without an agent
  call. The review itself still runs. There is no override flag: a hand-fix commit
  followed by a clean round resets the streak. `--force` is not one, because `pr batch`
  passes it on every review
- A sidecar written before the field has `rounds=None`, which `fix_gate` never
  holds back and `next_round` counts from 1. No `SCHEMA_VERSION` bump: that guards
  `review.json`, and every `ReviewMeta` field has a default

## Churn: findings on the fix commit's own lines

`review/churn.py` owns it. A fix pass edits the lines a finding named, and the next
round can object to the edit itself. `churned_ids` withholds exactly one case: a
must-fix or should-fix this round raised for the first time, on a line the prior
round's fix commit wrote, in a round whose head is that fix commit.

- Withheld means kept out of the fix pass only. The finding stays open, counted and
  on the page, so it still makes the round non-clean and still counts toward the cap
- It fails safe. No prior fix commit, a head that moved past it, or a diff git will
  not give withholds nothing. A nit is never churn, and a finding with no line has
  none to be on. Deletion-only hunks write no line
- `ReviewMeta.churned` holds the stable ids, this round's plus every earlier round's,
  so a finding stays withheld while later rounds carry it. `fix_work_set` takes it
  beside `held_nits`; the two are separate sets because the nit set clears on a full
  round and this one does not
- The blocking severities are `review.rounds.BLOCKING`, the one tuple the clean
  test and this share

## Debugging review

Review artifacts live in `~/.local/state/workbench/reviews/{repo}-{pr_or_branch}/`:

| File | Survives success | Purpose |
|------|-----------------|---------|
| `review.json` | yes | Typed review record — the source of truth |
| `review.md` | yes | Rendered from `review.json` + `meta.json`; never parsed back |
| `meta.json` | yes | Run sidecar: SHAs (`head_sha`, `covered_sha`, `head_moved_to`), mode, status, dates, generator, the models the review's agents ran on (`models`), the files read uncommitted, the nits withheld from fix work, static declines, sticky skips, an interrupted fix pass |
| `session.jsonl` | yes | Agent cost/usage/errors |
| `fix-logs/<stamp>/` | yes (newest 5) | Each fix pass's `fix.jsonl` and `fix_verify-<n>.jsonl`, kept per pass; `Usage:` reads this run's |
| `prompt-stats.json` | yes | Prompt composition diagnostics |
| `prior.json` | yes | Prior round's record — what a re-review reads |
| `prior-meta.json` | yes | Prior round's sidecar, copied when a re-review archives |
| `prior-findings.json` | yes | What became of each prior finding, and what settled it |
| `prompt-*.md` | no (kept on failure) | Full prompts sent to agents |
| `pipeline.json` | no | Resume state for multi-phase |

The review's trail is not in this directory. Every script appends to one root —
`~/.local/state/workbench/trail/YYYY-MM.jsonl`. Read it with
`otto-log query --pr <n>`. One review is three processes — `pr`, `review`
and `review-orchestrate`, each with its own invocation — so reach for
`otto-log show <invocation>` to get all three as one timeline; any of the three
IDs finds the same run, and `--only` narrows back to the one process. When a
record carries a `log:` line, the whole of
what the failing command printed is in
`~/.local/state/workbench/trail/artifacts/<YYYY-MM>/` — the record holds only
its tail, and both age out on the same six-month horizon.

**Diagnosing max-turns failures:**
1. Read `prompt-stats.json` — check `utilization_pct` and `file_contents.omitted` for prompt bloat. A non-empty `omitted` is also the signal that shedding happened under real budget pressure, which is the condition for teaching collection to send hunk windows instead of dropping a file whole
2. Read `session.jsonl` — count `tool_use` records to see how the agent spent its turns
3. Check `prompt-*.md` (preserved on failure) — look for oversized sections

**Diagnosing prompt bloat:**
- `prompt-stats.json` → `sections` shows per-section byte sizes
- `prompt-stats.json` → `file_contents.included` shows which files were injected and their sizes
- `prompt-stats.json` → `unaccounted_bytes` is what the render cost that no budget lever measured. A few KB is the template's own text and the block markup; tens of KB means a section reaches the prompt outside the budget — usually a variable registered after `fit`
- `prompt-stats.json` → `allowance_bytes - accounted_bytes` is the room the ladder handed out and the render did not spend, mostly the diff's unused cap. Large is ordinary and says nothing about bloat
- A collection that overflows its budget sheds sparse large files first (`FILE_CONTENT_DENSITY_THRESHOLD`), largest-first and only as far as the overflow requires; one that fits pre-collects every changed file whatever its density. Omitting a file that would have fit saves nothing — the agent reads it back in its own turns, into the same context window, having also spent a tool call and the `OMITTED_FILE_TURNS` bump
- `prompt-stats.json` → `budget_model` and `budget_window_tokens` say which model the ceiling was derived from. A density is only comparable against the same tokenizer, so a figure without its model is not interpretable
- No review-domain phase reads the light tier, and `resolve_phase_model` refuses a light-tier or Haiku model for review, plan and escalation phases from every layer (`ReviewModelTooLight`). A review pass that finds nothing on a light model reads the same as a clean PR. A phase added to the review domain takes `standard` or `deep`, and a test (`agent_models_test`) fails if one reads `light`
- The ceiling is per-model, not a constant: `prompt_budget_bytes(model, cwd=...)` is the model's window — from the catalogue of the pi `agent.pi_binary` chooses for the reviewed worktree, else `MODEL_CONTEXT_TOKENS` (read by the undated id, so `claude-haiku-4-5@20251001` reads `claude-haiku-4-5`) — a catalogue that cannot be read is listed again once `UNREADABLE_RETRY_SECONDS` have passed, not cached for the process, and the abort quotes why it could not be read — less `COMPLETION_RESERVE_TOKENS` and `OVERHEAD_RESERVE_TOKENS`, priced at `BYTES_PER_TOKEN_FLOOR`, capped by `MAX_SPEND_BYTES` and less `RENDER_MARKUP_RESERVE_BYTES`. A phase with no configured model (the backend's default serves it) budgets against `UNSET_MODEL_FLOOR_TOKENS`; an unknown concrete model, a bare tier word included, aborts the review at preflight rather than defaulting
- Other budget constants: `TEMPLATE_OVERHEAD_BYTES` (20KB), `FILE_CONTENT_MIN_SIZE` (5KB)

## pr CLI Development

The `pr` script (`ai/bin/pr`) is a thin dispatch layer. Each subcommand
delegates to an external script via `subprocess.run()`. JSON on stdout, status
messages on stderr.

### Delegation map

| Subcommand | Script | State updated by |
|------------|--------|------------------|
| `pr ci` | `ci-check` | script (updates state directly) |
| `pr ci --fix` | `ci-check --fix` | script (updates state directly) |
| `pr review` | `review` | script (updates state directly) |
| `pr review --post` | `review-post` | `pr` wrapper |
| `pr review --repair` | `review-rebuild` (fallback) | `pr` wrapper |
| `pr review --summary` | none (local computation) | none |
| `pr comments` | in-process (`cli.review_threads`) | handler (inside `pr`'s ticket) |
| `pr comments --triage` | in-process (`cli.review_threads`) | handler (inside `pr`'s ticket) |
| `pr comments --fix` | in-process (`cli.review_threads`) | handler (inside `pr`'s ticket) |
| `pr comments --finish` | in-process (`cli.review_threads`) | handler (inside `pr`'s ticket) |
| `pr rebase` | in-process (`cli.pr_rebase`) | handler (inside `pr`'s ticket) |
| `pr describe` | in-process (`cli.pr_describe`) | handler (inside `pr`'s ticket) |
| `pr gc` | none (local via `review.gc`, `batch.gc`) | none |
| `pr fix` | `review` (--fix), `ci-check` (--fix) | none |
| `pr status` | none (reads cached state) | none |

### Adding a new subcommand

1. Create the external script in `ai/bin/`
2. Add argparse subparser in `pr`
3. Add `cmd_<name>` wrapper that delegates via `subprocess.run()`
4. If the subcommand has persistent state: add a `Domain` subclass to `pr/domains.py`
   and a field for it on `PRState` — see State management below
5. Add `_render_<name>_section()` to `pr` for the `cmd_status` dashboard
6. Register in `ai/claude/registry.yml`
7. Add tests in `tests/`

### State management

- State file: `<state_dir()>/pr/<repo-key>-<branch-slug>/state.json` — keyed on
  the run's target, not on the checkout it was invoked from. Resolve it once via
  `pr_context.resolve()` and read `ctx.target_dir`; never rebuild the path
- Lib modules stack in one direction: `ai/lib/pr/fix.py` holds the fix vocabulary
  (`FixOutcome`, `ItemOutcome`, `FixRecord`, `CommitStatus`) and imports none of the
  others; `ai/lib/pr/domains.py` holds the domains and imports it;
  `ai/lib/pr/comments_fix.py` holds the comment domain and imports
  the domains; `ai/lib/pr/state.py` holds the envelope over them, the registry and
  the state file I/O, and imports both — never the other way round
- Each domain is a `pr_domains.Domain` subclass (e.g., `CIDomain`, `RebaseSummary`)
  serialized via generic `serde.to_dict()`/`serde.from_dict()`
- **Adding a domain is two lines in two files**: subclass `Domain` in `pr_domains`
  and add a field for it on `PRState`. The registry, the `apply` routing, and the
  `apply_state_update` domain name are all derived from that field's annotation
- Updated via `pr_state.apply(state, summary)` + `pr_state.save_state()`.
  `apply` routes by type to the field annotated with it
- A write replaces the stored domain, except for the `fix` record every domain
  carries — `Domain.merge_into` folds that one in for everybody. A domain with
  more to accumulate overrides `merge_into` and chains through `super()` (see
  `FixSummary` in `pr/comments_fix.py`)
- What a fix pass did about one item is a `pr.fix.ItemOutcome` on that record, not
  a new field on the domain. A fact about the item as the domain fetched it — a
  reviewer login, a job name — is not an outcome; keep it on the domain keyed by
  outcome id (see `FixSummary.reviewers`) rather than widening `ItemOutcome` with
  a field the other passes leave empty
- Scripts own their state updates — Python scripts import `pr_state` directly
- **Every reader goes through `pr_state.load_state()`** — never `json.load` on
  `state.json`. The dataclasses in `pr/domains.py` are the schema; a raw-dict
  reader duplicates it and silently blanks when a field is renamed
- `load_state()` returns `None` for a missing file and an unreadable one alike,
  warning on the latter. Callers degrade; they do not need to tell them apart
- `pr_state.load_or_init()` provides DRY state loading across all scripts
- `pr_state.apply_state_update()` provides generic dict-based state updates
