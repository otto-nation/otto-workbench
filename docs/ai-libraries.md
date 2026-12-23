---
title: AI Libraries
description: Every module in ai/lib/ — the Python behind pr review, pr comments, pr ci, and the eval harness.
---
<!-- Generated from docs/ai-libraries.src.md by bin/local/compose-docs — do not edit. -->

# AI Libraries

Every module in `ai/lib/`, grouped by what it is for. This is the reference; [AI Automation](ai-automation.md) is the guide, and holds the setup, the configuration, and the flow that crosses several of these modules at once.

Each section below is the module's own docstring, rendered from `ai/lib/` by [`generate-doc-reference`](../bin/local/generate-doc-reference) — so the prose describing a module lives beside the code it describes, and a module that moves takes its documentation with it. A module declares which group it belongs to with a `# doc-group: <key>` comment under its docstring; nothing here lists module names, so adding a module changes only the module.

## Layers

The groups below say what a module is *for*. What it may *depend on* is a separate question, and each package answers it on the first line of its own `__init__.py`:

```python
"""Layer 4 — PR state and lifecycle. May import: core, config, git, gh, agent."""
```

That sentence is the only place a package's layer is written down. [`validate-ai-layers`](../bin/local/validate-ai-layers) parses it rather than carrying a table of its own, and fails any cross-package import the declaration does not permit — so the stack can be read off the imports, and `core` cannot be made to depend on `review` by an accident in a merge. Run it with no arguments to print the current stack.

The permitted set is narrower than the layer number alone: `gh` and `agent` both sit at layer 3 and neither may import the other. A package that declares no layer is itself a failure, which is what keeps a new one from joining the tree unplaced.

## Running a review

The orchestration of a review run: what it checks before spending anything, how the work is split into phases, what each agent is asked, and where the run's artifacts live.

### agent/context_ceiling.py

``context.compact_at`` as each harness's own compaction settings read it.

The config names one ceiling in tokens; each harness spells the point it
compacts at differently, and this module is the one translation, so the two
syncs and the pipeline cannot read the ceiling two ways.

- Claude Code compacts when the context reaches its auto-compact window
  (``autoCompactWindow`` in settings, ``--autocompact`` on the CLI), which it
  takes from 100k to 1M tokens and caps at the model's window itself.
- Pi compacts when ``contextTokens > contextWindow - reserveTokens``, set per
  model under ``compaction.modelOverrides["provider/id"]``. A reserve of
  ``window - compact_at`` makes that ``contextTokens > compact_at``. The reserve
  decides only when compaction starts: Pi sizes the summary request from the
  model's output limit, not from it, so a reserve of 800k on a 1M model asks
  for no 800k-token reply.
- The review budget plans a prompt against the ceiling the selected backend
  actually compacts at, when that is under the model's window.

The ceiling is machine-wide, and ``machine_ceiling`` is the one place it is
read. Both harnesses keep it in machine-wide settings, and Pi takes no
per-run override, so a repo-level value would be one the review budget
planned against and Pi never applied.

Not: writing the settings files (``ai/claude/steps.sh``, ``ai/pi/steps.sh``),
reading the catalogue (``agent.pi_models``).

### agent/diagnosis.py

Why an agent run produced no output, classified once and rendered on demand.

Every backend invocation can end without the file it was asked to write, and
nine callers across the review pipeline, the fix engine and the retry policy
need to tell those endings apart. `DiagnosisKind` is the vocabulary they switch
on and `Diagnosis` is what they store, compare and print.

Nothing here is review-specific, which is why it is not in the review layer: a
diagnosis is a property of the invocation, and the pipeline that happens to be
running is not part of the reason it failed.

### agent/harness_models.py

The model tiers as each harness's own settings read them.

``models.*`` in the config is the one place a model is named. Claude Code and
Pi each keep model settings of their own, which the workbench's sync writes
from that one place; this module is what both syncs ask, so neither re-parses
a reference in bash and the two cannot read one differently.

Claude Code:

- ``ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL`` take the deep, standard and
  light tiers, so the CLI's own ``opus``/``sonnet``/``haiku`` aliases — and the
  subagents and ``opusplan`` that use them — follow the tiers. They take a
  model id, never an alias: Claude Code resolves ``opus``/``sonnet``/``haiku``
  for ``--model`` and ``model`` but sends an env value to the API as written, so
  a tier written as an alias leaves its variable unset and is reported, while
  an agent that names the tier still runs the alias the CLI resolves.
- ``model`` and ``effortLevel`` take ``models.session``, which may be an alias.
- An agent declaring ``tier:`` in its source frontmatter is installed with
  that tier's model and level as its ``model:`` and ``effort:``, and with
  ``model: inherit`` when the tier names no Claude model (``tiers``). A tier
  at ``off`` installs ``effort: low`` and still thinks: agent frontmatter has
  no counterpart to the ``MAX_THINKING_TOKENS=0`` a pipeline phase at ``off``
  is spawned with.
- ``fallbackModel`` takes the backups of the tier ``models.session`` names
  (``models.session: standard`` → ``models.backups.standard``), and of the
  standard tier under ``auto``, whose ``opusplan`` builds on it. A concrete
  session model or none has no backups to follow. Claude Code switches to a
  fallback for the current turn only, on overload and unavailable-model errors
  — not on a rate limit or quota, which is what the pipeline's own failover
  adds. It takes model ids, at most `CLAUDE_FALLBACK_MAX` of them, and refuses
  one equal to the session model, so a backup that is not a Claude model, repeats
  the session model or another entry, or falls past the cap is dropped and
  reported. The sync owns the key outright, as it does the env block: Claude
  Code has no command that writes it, so a hand edit is overwritten.
- A tier naming a provider the Claude CLI cannot be pointed at, or a bare id
  that is not a Claude model, has no Claude model, and is reported rather than
  written: the CLI runs Claude models only.

Pi:

- ``defaultModel``, ``defaultProvider`` and ``defaultThinkingLevel`` take
  ``models.session``; each is left out when the session does not name it, so
  Pi keeps the value it has.
- ``enabledModels`` lists every tier, then a named session, as ``/model``
  offers them; ``modelThinkingLevels`` carries each one's level, including a
  family default when the reference named none (`agent.models.with_default_level`).
  Both are keyed ``provider/id`` where the reference names a provider and by the bare
  id where it does not: Pi's sync qualifies a bare id with the
  ``defaultProvider`` the settings end up with, which only the live file knows.
  Every tier's backups follow the session, so Pi's sync checks them for typos too and
  the router can fail over to one by provider and id.
  ``models.session: auto`` is the exception: ``workbench/auto`` is prepended
  because Pi uses ``scopedModels[0]`` when the saved default is not in that
  list — a project ``defaultProvider`` that cannot resolve ``auto`` would
  otherwise open on the deep tier.

``models.session: auto`` routes instead of naming one model. Claude Code takes
it as ``opusplan`` — the deep tier (its ``opus`` alias) while planning, the
standard tier (``sonnet``) otherwise. Pi takes it as the ``workbench/auto``
virtual model the ``model-router`` extension registers, which routes each
request to a tier and reads the tiers from ``config models``' ``tiers``. It
needs all three tiers set and each to name its provider, and so does every
backup: the router looks a model up by provider and id, and a bare id would be
qualified with ``workbench``, the virtual model's provider, on its way into ``enabledModels``.

Not: writing the settings files (``ai/claude/steps.sh``, ``ai/pi/steps.sh``),
the grammar a reference is written in (``agent.models``), routing a request
(``ai/pi/extensions/model-router``).

### agent/invoke.py

The one owner of an agent invocation: resolve the phase, run it, guard it.

``phases`` says what a phase is named, ``agent.types`` says what a phase's
shape is, ``agent.registry`` says which phases there are, ``agent.phases``
says what one resolves to here, and ``agent.backend`` knows how to talk to a
CLI. This module is what sits between them: given a phase and
a prompt, it builds the invocation from the phase's resolved model, thinking
level and provider, runs it, and hands the result to ``agent.retry``'s guard.

One function per ``PhaseShape``, and a phase reaches exactly the one its spec
names — ``run_prompt`` for a stateless call, ``run_agent`` for a tool-using
agent, ``run_fix`` for one that writes to the branch.

Call sites used to do that assembly themselves, and each one did it slightly
differently — a hardcoded model here, a missing retry ceiling there, a usage
ledger label spelled a third way. Reaching ``ai_backend`` directly is what let
those differ; going through here is what stops them, and
``TestOneOwnerForBackendCalls`` is what keeps it that way.

### agent/model_choices.py

The models a phase can be set to, as one JSON document.

`pr models --json` prints this. A front end that offers a picker needs, per
phase, the domain and tier it reads, the configured default, whether the
review floor applies, and the catalogue of ids it can be pointed at — and
must not re-implement ``agent.phases.clears_review_floor`` to grey out a
Haiku row, because that copy drifts the moment the floor changes.

So nothing here decides anything. Defaults come from `agent.phase_report`,
enabled ids from `agent.harness_models`, catalogue rows from
`agent.pi_models.listing_rows`, and ``review_ok`` from
`agent.phases.clears_review_floor`. A catalogue that cannot be read is
``ok: false`` with the reason, the same fail-open stance as
`CatalogueUnreadable`; the command still exits 0. An unreadable config
raises `ConfigError`, the one failure the document cannot work around.

**JSON.** ``ModelChoices.as_json`` is the stable shape ``pr models --json``
prints. ``schema`` is 1 and changes only when a field is removed or changes
meaning.

```json
{
  "schema": 1,
  "phases": {
    "synthesis": {
      "domain": "review", "tier": "deep",
      "default": {"ref": "anthropic/claude-opus-5", "source_key": "models.deep"},
      "review_floor": true, "error": null
    }
  },
  "tiers": {
    "deep": {"ref": "anthropic/claude-opus-5", "review_ok": true},
    "standard": {"ref": null, "review_ok": true},
    "light": {"ref": "anthropic/claude-haiku-5", "review_ok": false}
  },
  "enabled": ["anthropic/claude-opus-5", "anthropic/claude-haiku-5"],
  "catalogue": {
    "ok": true, "error": null,
    "providers": [{
      "provider": "anthropic",
      "models": [{
        "id": "claude-opus-5", "ref": "anthropic/claude-opus-5",
        "context": 200000, "review_ok": true
      }]
    }]
  }
}
```

- ``phases`` is keyed by phase, in registry order. ``default`` is null when
  nothing names a model (the backend's default) or when ``error`` is set.
  ``ref`` is ``provider/id`` when the reference names a provider, else the
  bare id — the same string ``--phase-model`` accepts. ``source_key`` is the
  config key or env var that supplied it. ``review_floor`` is true for
  review-domain phases; the picker disables rows with ``review_ok: false``
  only on those. ``error`` holds the message when the phase cannot resolve.
- ``tiers.<tier>.ref`` is ``models.<tier>`` resolved to ``provider/id``, null
  when unset. ``review_ok`` is `clears_review_floor` on that id at that tier
  — the light tier is never ok, a Haiku id on another tier is not either.
- ``enabled`` is Pi's ``enabledModels``: every tier's model and the session's,
  as ``/model`` offers them. Empty when the session setting cannot be read.
- ``catalogue.ok`` is false when ``pi --list-models`` cannot be read; ``error``
  then names the reason and ``providers`` is empty. ``context`` is the listing's
  context cell as an integer token count, or null when it does not parse.
  ``review_ok`` on a catalogue row is `clears_review_floor` on the id alone.

### agent/models.py

What a model setting names: a provider, a model id, and a thinking level.

Every layer that names a model — ``--model``, ``WORKBENCH_AI_*_MODEL``,
``agent.phases.<p>.model`` and ``models.<tier>`` — is written in one grammar,
``[provider/]id[:level]`` or a tier name, and read here. It is Pi's own
``--model`` grammar. A value is parsed once and everything downstream takes the
parts it needs: the review budget wants the id, Pi wants the provider as
``--provider``, the thinking resolver wants the level.

Two separators, each read so that a real id cannot be misread:

- ``provider/`` is split at the *first* slash, and only when what precedes it
  is shaped like a provider id — letters, digits, ``.``, ``_`` and ``-``. A
  later slash is the id's: OpenRouter ids carry their own
  (``openrouter/anthropic/claude-x``). A first segment holding a ``:`` is no
  provider, so a Bedrock ARN (``arn:aws:bedrock:…:inference-profile/abc``) is a
  bare id. The cost: an id whose first segment *is* provider-shaped always
  names its provider, even the default one — ``anthropic/claude-x`` is
  provider ``anthropic``.
- ``:level`` is a suffix only when it is one of ``Thinking``'s values. Bedrock
  ids end ``:0`` and some local ones ``:latest``; those stay part of the id.

A tier name takes a level too: ``deep:high`` is the deep tier's model at high.

**Backups.** ``models.backups.<tier>`` lists the models a tier falls back to, in
order, when its primary fails with a provider-side error (`agent.failover`);
`tier_chain` is the primary followed by them. A chain follows the *tier*: a
value that names a tier (``--model deep``, ``agent.phases.scout.model: deep``)
and the phase's own tier layer carry it, while a concrete model carries none. A
level written on the tier name (``deep:low``) applies to the whole chain.
Writing a backup equal to the same file's primary, a tier name, or a repeated
``provider/id`` is refused; a backup equal to the winning primary — a repo
overriding only ``models.deep`` — is dropped on read, and ``models.backups.<tier>:
[]`` drops the inherited list. Standard and deep backups are held to the review
floor with their primaries (`agent.phases`).

Not: which layer wins (``agent.phases``), what a backend does with the parts.

### agent/phase_report.py

What every phase resolves to on this machine, and which setting answered each part.

`otto-workbench config phases` prints this. A front end that lets an operator
set models needs, per phase, the tier it reads, the model and thinking level it
will run on, and the key to edit to change either — and must not re-implement
the precedence chain in `agent.phases` to get them, because that copy drifts the
moment a phase moves tier or a layer is added.

So nothing here decides anything. The model and its layer come from
`agent.phases.resolve_phase_model`, the thinking level and its layer from
`agent.phases.resolve_phase_thinking` — the same rows `phase_settings` runs on.
This module adds only what the resolver cannot know: which file a config key
was read from, taken from `config.workbench_config_report.config_status`, the
owner `config status` and `config get` already report through.

Resolved as a phase outside a review: no ``--model`` and no effort preset, so
the ``explicit*`` and ``effort`` layers never answer here. A phase whose
settings raise an operator error (a tier name naming an unset tier,
WORKBENCH_AI_PROVIDER still set) carries the message instead of a model; an
unreadable config raises `ConfigError`, the one failure the report cannot work
around. Which layer wins is `agent.phases`' chain, not this module's.

**JSON.** ``PhaseReport.as_json`` is the stable shape ``config phases --json``
prints. ``schema`` is 1 and changes only when a field is removed or changes
meaning.

```json
{
  "schema": 1,
  "tiers": {"deep": {"value": "anthropic/claude-opus-5:high", "scope": "global",
                     "backups": ["xai/grok-4.6"], "backups_scope": "global"},
            "standard": {"value": null, "scope": null, "backups": [], "backups_scope": null},
            "light": {"value": "openai/gpt-6-mini:low", "scope": "project",
                      "backups": [], "backups_scope": null}},
  "phases": {
    "synthesis": {
      "domain": "review", "tier": "deep",
      "model": {"provider": "anthropic", "id": "claude-opus-5", "level": "high"},
      "model_source": {"layer": "tier", "key": "models.deep", "scope": "global", "via": null},
      "thinking": "high",
      "thinking_source": {"layer": "tier_model", "key": "models.deep", "scope": "global", "via": null},
      "backups": [{"provider": "xai", "id": "grok-4.6", "level": "high"}],
      "error": null
    }
  }
}
```

- ``tiers.<tier>.value`` is ``models.<tier>`` as written, null when unset;
  ``scope`` is the file that set it (``project``, ``container``, ``global``),
  null when unset. ``backups`` is ``models.backups.<tier>`` as written (empty
  when unset) and ``backups_scope`` the file that set it.
- ``phases`` is keyed by phase, in registry order. ``model`` is null when
  nothing names one (the backend's default); its ``model_source`` then reads
  ``{"layer": "unset", "key": "models.<tier>", ...}``, the key to set.
  ``thinking`` null with layer ``unset`` is likewise the backend's default.
- A source's ``layer`` is, for a model, ``phase_env``, ``global_env``,
  ``phase_config``, ``tier`` or ``unset``; for thinking, ``phase_env``,
  ``phase_env_model``, ``global_env``, ``global_env_model``, ``phase_config``,
  ``phase_config_model``, ``tier_model``, ``agent_config``, ``spec`` or
  ``unset`` — a ``*_model`` layer is a level carried on the model that layer
  named. ``key`` is the env var or config key, null for ``spec``; ``scope`` is
  ``env``, a file's scope, ``default`` for ``spec``, or null when unset.
  ``via`` names the tier a value borrowed by name (``synthesis: {model: light}``).
- ``phases.<phase>.backups`` is the chain a failover would try after
  ``model``, each as ``{provider, id, level}`` with the level it would run at
  (`agent.phases.resolve_backups`). Empty when the phase names a concrete model,
  has no model, or its tier lists no backup.
- ``error`` holds the message when a phase cannot resolve — a setting naming
  an unset tier, or ``WORKBENCH_AI_PROVIDER`` still exported — and every
  resolved field of that phase is null.
- Thinking is a phase's level outside a review's ``--effort`` preset;
  ``review.effort: low`` or ``high`` lowers or raises the fallback for review
  phases at run time.

### agent/phases.py

What a phase resolves to here: the spec, the config file, the environment.

``agent.registry`` says what a phase's built-in defaults are. This module answers
the question a caller actually has — which model, thinking level, provider and
turn budget *this* invocation runs with — by layering the config file and the
environment over that spec.

One precedence chain, most specific first, for every knob a phase has:

    explicit argument  >  WORKBENCH_AI_<PHASE>_*  >  WORKBENCH_AI_*
                       >  agent.phases.<phase>.*  >  agent.*  >  built-in

A model is chosen by the same chain, with the phase's tier as its last layer:
``agent.phases.<phase>.model`` beats ``models.<spec.tier>``. Every layer is
written in `agent.models`' grammar, so a value names a provider and a thinking
level as well as an id, and a tier name borrows that tier's model.

Each part of the chosen reference ranks where the layer that wrote it ranks.
Its provider belongs to its id — an id is a name in one provider's catalogue —
so a provider is written on the reference (``xai/grok-4.6``) and nowhere else;
a reference that names none leaves the backend's own default provider in
charge. There is no setting that supplies one to every phase, because that would
send an id to a catalogue it is not a name in. Its level joins the thinking
chain at its layer's height (`phase_settings`).

The effort preset sits between the config and the built-in for thinking level,
the one knob a review's depth setting flattens. It also scales the turn budget,
but multiplicatively rather than as a layer in that chain: a deeper review buys
turns on top of whatever the winning layer said, where a level it flattened
would discard a per-phase override.

**Reviews, plan and escalation never run on the light tier.** Every
review-domain phase, plus ``comments_plan``, ``comments_escalate``,
``ci_plan`` and ``prepush_plan``, reads
the standard or deep tier, and a phase that ``refuses_light`` and resolves to
the light tier or a Haiku model — from any layer, a tier set to Haiku included
— raises `ReviewModelTooLight`. A review pass that finds nothing on a light
model cannot be told from a clean PR; ``models.light`` serves only the phases
that are not on that floor. A review phase can be pinned to another provider
by config alone on
the ``pi`` backend (``agent.phases.scout.model:
google-vertex/gemini-3.1-pro-preview:medium``); the Claude backend serves only
Anthropic, Vertex-Claude and Bedrock models.

**No built-in model.** A phase names a tier, not a model, so when no layer
sets one — the tier unset in ``models`` too — the model is ``None`` and the
backend gets no ``--model``: the Claude CLI and Pi then use their own defaults.
Pi refuses a provider without a model; a reference always carries its id, so
no phase reaches that, and ``agent.pi_models.require_model_with_provider`` stays
as the spawn's own guard for a caller that hands a provider in directly.

`otto-workbench config phases` reports these answers per phase; the JSON shape
is `agent.phase_report`.

### agent/registry.py

Every phase the workbench knows how to run, and what each one defaults to.

``phases`` says what a phase is *named*; ``agent.types`` says what a phase's
*shape* is; this module says which ones there are.
One entry per phase, and the entry is the whole declaration — the config key,
the ``WORKBENCH_AI_*`` override keys, the review directory's filenames and the
preflight model list are all derived from it, so adding a phase is a member on
``Phase`` and a spec here. Not only the review pipeline: the conflict
resolutions behind ``pr update --fix``, the description ``pr describe`` writes,
and the thread triage ``pr comments`` runs each resolve their model and thinking
level from this registry through the same chain, so ``WORKBENCH_AI_REBASE_MODEL``,
``WORKBENCH_AI_DESCRIBE_THINKING`` and their siblings set those calls' model and
thinking level the same way they set a review phase's.

The registry is a dict keyed by phase, but it is written as a tuple and keyed
afterwards: a literal keyed by hand spells every phase name twice and can drift
between the two spellings, which is a whole class of bug that no longer has
anywhere to live.

Nothing here is required to reach a caller through ``PHASES``. A ``PhaseSpec``
is an ordinary value, and an invocation that must not be operator-tunable —
a benchmark whose numbers stop comparing if a config file can move them — is
better served by a spec of its own than by an entry here that quietly ignores
the keys it advertises.

The ``--no-<phase>`` flags at the bottom are the registry read from the command
line: which phases may be switched off is a property of the specs above, so the
flags are generated from them rather than listed a second time in each script
that offers them. The flags a script has are in its generated flag table in
``docs/tools.md``, or in ``ai/bin/review --help``.

Phase 1 is one scan chosen from ``SCAN_PHASES``. ``--no-holistic`` alone falls
back to the scout scan and ``--no-scout`` alone falls back to the holistic
scan; only both together drop phase 1. ``review.steps._scan_phase`` is the
choice.

``--no-group`` and ``--no-synthesis`` leave the review *partial* rather than
clean: the merge still runs, every group reports as skipped, and the status
header says ``partial``. A review that reviewed nothing must not read like one
that found nothing — ``review.pipeline`` owns that path.

The ``--effort`` preset drops optional phases the same way. ``low`` skips both
phase-1 scans, synthesis, and the disprove gate (see ``EFFORT_PRESETS`` in
``agent.types``). ``--disprove`` buys the gate back from a preset that dropped
it; ``--no-disprove`` is read off ``skip_phases`` and beats ``--disprove`` —
``review.phases._should_disprove``.

Each phase's model is resolved elsewhere: ``agent.phases`` layers
``--model`` / ``WORKBENCH_AI_<PHASE>_MODEL`` / ``WORKBENCH_AI_MODEL`` and
``agent.phases.<phase>.model`` over ``models.<tier>`` for the tier the spec here
names. A spec names a tier, never a model, and a tier left unset runs its
phases on the backend's own default.

### agent/retry.py

Shared guard against agents that finish without producing anything.

An agent that runs to its own conclusion having never called a write tool was
thrashing, not working.  The review pipeline learned to diagnose that and give
it one more attempt with a hint naming the write mechanism; every `pr` script
that drives an agent needs the same guard, so it lives here rather than inside
review.retry.

Two shapes are supported, matching the two ways the `pr` scripts call an agent:

  retry_unproductive  — an agent with tools whose work lands in a file or a
                        tracking checklist.  Diagnosed from its session log.
  retry_blank_response — a stateless prompt whose answer must parse.  There is
                        no session log, so the response itself is the signal.

A second attempt writes over the first one's session log, so `preserve_log` and
`restore_preserved` live here too: a retry is the only thing that overwrites a
log, and the pair exists so both attempts' result records survive it.

### agent/session.py

What an agent run left behind: its cost, its diagnosis, its salvage.

Everything here reads a session log after the fact. Running the agent is
``agent.invoke``'s job and resolving which model it ran with is
``agent.phases``'s; this module is what the pipeline asks once the log exists —
what the run cost, why it produced nothing, whether the JSON document it was
denied permission to save can still be recovered. Every review deliverable is
a JSON document.

The split matters for the quota retry, whose two halves live apart: this module
reads the 429 out of the log, and ``agent.invoke`` decides how long to wait.

### agent/stall.py

Tell an agent run that has stopped apart from one that is merely slow.

`core.timeouts` argues at length that a bound on *duration* cannot work for
work whose cost is whatever the input costs: a breach is indistinguishable
from "the repository is large" or "this hook runs a test suite", and a fixed
number there converts a big repo into a broken tool. That argument is right,
and it is why no wall-clock timeout was put on agent runs when the rest of the
review pipeline was fixed.

What it leaves uncovered is a run that has genuinely stopped. One was observed
silent for 38 minutes at 0.0% CPU, and nothing anywhere ended it: the turn and
budget caps are counted at `turn_end`, which a wedged tool call never reaches,
and Pi's bash tool has no default timeout of its own — its schema says
"Timeout in seconds (optional, no default timeout)", and the model rarely
passes one.

So this bounds liveness rather than duration, which is a different predicate
and not the one `timeouts` rejects. A large tree and a slow hook are both
*working*, and this asks whether anything is.

## Why the event gap alone is not the answer

The obvious version — bound the gap between RPC events — does not work, and
Pi's source is what says so. The bash tool drives its updates entirely from
child output:

    const handleData = (data) => {
        if (!acceptingOutput) return;
        output.append(data); scheduleOutputUpdate();
    };

with one unconditional opening update before the child starts and nothing
periodic behind it. A command that runs for ten minutes printing nothing
therefore emits exactly one update and then silence — the same bytes, on the
same stream, as the hang above. Since the agent's commands run under a pipe
rather than a tty, block buffering makes that the common case and not an
exotic one: a `pytest` whose output has not yet filled its 8KB buffer, a
`go build`, a `git clone` resolving deltas.

A gap is therefore grounds for suspicion and never for a verdict.

What makes the gap meaningful at all is that Pi has no heartbeat: there is no
`setInterval` in either its RPC layer or its agent loop, so nothing arrives on
the stream that the run did not do. A gap is silence about work, not a dropped
keepalive.

## What separates them

Two measurements over the Pi process's descendants, either of which is
evidence of work:

| Case | CPU delta | pid churn | Verdict |
|---|---|---|---|
| Many short-lived children (a build) | 0.12s | yes | live |
| One spinning child (busy-wait) | 2.69s | no | live |
| Blocked, producing nothing (the hang) | 0.00s | no | stall |

They are complementary rather than belt-and-braces. `ps` reports a process's
own CPU time and a reaped child's is unrecoverable on this platform, so a
workload made of many short children reads as idle by CPU alone and is caught
only by churn; a single long-lived spinner never changes the pid set and is
caught only by CPU.

## Three things that would each defeat it

The tree is walked by **PPID, not PGID**. Pi spawns every bash child
`detached`, so each one leads its own process group and a pgid filter reads
zero CPU for a maximally busy child — which would declare every long command a
stall rather than none.

The watch is armed **only during a tool call**. Waiting on the model is itself
a silent zero-CPU stretch, routinely tens of seconds, and a watch left armed
across it aborts healthy runs.

Work that predates the call **does not count**. The descendant set is
snapshotted when the watch arms and only pids outside it are measured, so a
background process left running by an earlier turn cannot mask a stall
indefinitely.

## The spin case is deliberately not caught here

A busy-wait deadlock burns CPU while emitting nothing, so the liveness test
reads it as live. That is the test answering honestly — the process *is*
running — so the answer is a second predicate rather than a fudge to the
first: `ABSOLUTE_CAP` bounds any single tool call regardless of what it is
doing. Keeping it separate is what stops it from weakening the liveness test
into the duration bound `timeouts` rejects.

### agent/templates.py

Where prompt templates live, and the one way to render one.

Every agent invocation in the workbench is prompted from a file in the same
directory, and each caller used to find and render it for itself: the review
pipeline through ``review.prompt``, the comments fix pass and the CI fix pass
through a ``TEMPLATE_DIR`` and a ``Template(...).safe_substitute`` of their own.
Three spellings of one path is three chances for a moved template to break one
caller and not the others.

The blocks below are the other half of that: instructions every template
renders the same way, owned here rather than hand-copied into each one, so an
agent's write mechanism, its worktree, and what it owes a generated file are
described identically wherever the prompt came from.

Stdlib plus the backend selection, like ``phases`` and for nearly the same
reason: a prompt is the last thing that should need the PR state machine to
render. ``phases`` needs the config and environment layers to answer which
knob an invocation runs with; this needs only the backend selector, to know
which CLI's tools the write recipe should name. It reaches for the selected
backend because the tools an agent has are the backend's answer, and a write
instruction naming the other CLI's tools is not advice an agent can decline —
it is a call that cannot succeed.

### agent/types.py

The shapes that describe an inventory of phases.

A phase is one agent invocation the workbench knows how to size: what model it
runs, how hard it thinks, how many turns it gets, which agent definition it
adopts, which prompt template it renders. The vocabulary those things are named
in — ``Phase``, ``PhaseShape``, ``Thinking``, ``AgentKind``, ``Effort``,
``Mode`` — lives in ``phases``, below this module. This module owns
``PhaseSpec``, the shape a phase's built-in defaults take, and the presets and
budgets built from it.

Which phases exist, and what each one's defaults are, is ``agent.registry``'s
job. The vocabulary is a closed set of names that grows only when a new kind of
knob appears; the registry is an inventory that grows with the workbench.
Keeping them apart is also what stops the enum reaching back into the registry
to answer questions about itself — a ``PhaseSpec`` answers those now.

It imports nothing but ``phases`` and the standard library. The vocabulary used
to sit here too, alongside the review pipeline's shared-helper module's reach
into the PR state machine, the usage ledger and the git client; ``agent.backend``
needed one enum and took all of that with it, and ``workbench_config`` needed
three. Splitting the vocabulary into its own module below both let each import
only the names, not the shapes built from them.

Resolving a spec against the config file and the environment is
``agent.phases``'s job — that layer needs ``workbench_config``, which needs
this one.

### core/phases.py

The vocabulary a phase is named in: what runs, at what depth, in what mode.

Enums and the prefix their keys are built from. The shapes that describe an
inventory of phases — `PhaseSpec`, `EffortPreset`, `ItemScaling`,
`RetryBudget` — live one layer up, in the module that owns the phase
inventory's shapes.

Split from them because the config types its fields with these names: with the
vocabulary in the agent layer, the config would import the agent layer while the
agent layer imports the config. A vocabulary has no dependencies, so it goes
below both.

### core/prompt.py

Terminal questions, for the few commands that have one to ask.

Separate from ``log`` because that module owns output and this one owns
input. Both readers fall back to ``/dev/tty``: these run inside commands
whose stdin is often a pipe, and a piped stdin does not mean there is
nobody at the keyboard.

Every function has a no-answer value — ``False`` and ``""`` — so a caller
in a hook, a CI job, or a subprocess gets a usable result instead of an
exception. No answer is never consent.

### fix/batches.py

Batch, invoke, retry, and settle for a fix pass.

`fix.engine` owns the pass as a whole — lock, containment, gate, suite, land.
This module owns one agent's share of the work: how items are chunked, how one
invocation is prompted and observed, how a stalled batch is partitioned from
the remainder that still owes a retry, and how those answers become a settled
list.

Two rules the engine still states, implemented here:

**A batch that stalled has already had its retry.** ``agent.invoke.run_fix``
gives an unproductive pass a second attempt of its own, so handing that batch's
deferrals to the partial-progress retry buys a third identical run. One stalled
batch must not spend the whole pass's retry either, which is why the two are
partitioned rather than pooled.

**A retry re-decides the items it is handed.** Only ``DEFERRED`` items go into
it — an agent that declined an item or said it needs a person answered the
question it was asked — and its answers supersede the first pass's rather than
being reported alongside them.

**A decline owes a reason.** A DECLINED recorded with none is demoted to
NEEDS_HUMAN when the pass is recorded (`record_unevidenced`), so no reviewer's
finding is closed on a rejection nobody can weigh. Records stored earlier are
left alone.

### fix/blame.py

Which item a red suite is probably complaining about.

`fix.suite` can tell the tree is broken and not which of sixteen items broke
it, so a red run marks every claimed fix unverified. That is the honest answer
and it is a poor one to read: seven hedged rows, one of them wrong.

A failing test carries more than the path-attribution ceiling in
`fix.reconcile` has to work with. That ceiling is about a *file having moved* —
"something changed here", with nothing to say what. A failure has a name, an
error, and the values the runner printed. Both regressions that motivated the
suite named the symbol the pass had just deleted:

    AttributeError: module 'cli.pr' has no attribute 'EXIT_BUDGET_EXHAUSTED'

So: intersect the symbols an item's anchor file *lost* in this pass with the
text of the failure. No test selector, no import graph, no structured runner
output, no new cross-repo contract — a diff and a string.

**This points, it does not judge.** Nothing here changes an outcome. A wrong
pointer costs a reader one wasted look; a wrong demotion records the right fix
as the defect, which is the mistake `fix.suite.apply_to` already refuses to
make. Every claimed fix stays `verified = False` on a red run exactly as before
— this only says where to start.

**Why the two filters, measured rather than guessed.** Across 319 changed files
from 25 real fix passes in this repo, plain token intersection implicated 11%
of them against a failure none of them caused. The noise is prose: a diff
carries comments and markdown, a pytest run is full of English, and `gate`,
`review` and `could` all match. Two filters close it:

  - **Symbol-shaped only.** A token counts if it contains an underscore or an
    uppercase letter — snake_case, CamelCase, SCREAMING_CASE — and never if it
    is a plain lowercase word. 11% to 0.9%, catching both known regressions.
  - **Rare in the repo.** `read_text`, `Path` and `ArgumentParser` were the
    entire remaining tail. A name a hundred files mention says nothing about
    who removed one reference to it. 0.9% to 0%.

**Two ceilings, both real.**

`// ceiling: attribution is per anchor *file*, not per item. Two findings in
one file are indistinguishable, which is the genuine residue of the ceiling
`fix.reconcile` documents. Upgrade trigger: if a pass is seen attributing to
the wrong one of two same-file items, carry the agent's hunk ranges per item
and rank by distance to the anchor line.`

`// ceiling: the signal is the runner's verbosity, not this rule's. pytest
rewrites assertions and echoes values, so a symbol shows up; bats prints only
the failing assertion's source line unless `--print-output-on-failure` is set,
which `bin/local/run-tests` now passes. Upgrade trigger: when a repo declares
a verify command whose runner prints neither, this returns nothing and should
keep returning nothing rather than guessing from exit codes.`

`// ceiling: the rarity threshold is fitted on one repo's naming, so 0% false
positives is a measurement here and not a guarantee elsewhere. Upgrade
trigger: if a repo reports pointers that are routinely wrong, raise
`_MAX_FILES` for it or drop the pointer line rather than keeping a confident
wrong answer.`

### fix/ci.py

CI's half of a fix pass: the failures, the commit, and the state write.

`fix.engine` runs the pass; this says what CI hands it. The other side of that
boundary is `fix.types.FixItem`, and the translation into one happens here so
that what the engine sees is the same for every domain and what CI reasons
about stays `pr.ci_failures`' own types.

### fix/comment_checklist.py

What the comment fix agent is shown: the checklist, and where to read from.

The comments pass's half of the prompt. `fix.comments` is what the engine runs
and what happens to the answer; this is the question — one section per thread
or decomposed comment item, carrying the conversation, the code around the line
and the PR's diff for the file.

The heading, the id marker and the outcome boxes are deliberately not here.
They belong to `fix.tracking`, which is also what reads them back, so the two
halves of the format cannot drift apart. What this contributes is the body
under each heading.

### fix/comment_replies.py

The replies a comment fix round owes, on both sides of the agent.

Two moments, one subject. Triage's verdicts are answers that do not wait on any
fix — the code already does what the reviewer asked, or their premise does not
hold — so they go out before the agent runs. The fixed threads are answered
after, once the commit is on the remote.

Both are gated on the same question and it belongs to them rather than to their
caller: a reply asserts to a reviewer that something is true of the branch, and
`publishing` decides whether this run is allowed to assert anything. What is
left over is `replies_drafted`, which is how a round that rendered replies it
could not send tells `--finish` they are still owed.

Resolving is paired with replying here because the two are one decision. An
already-addressed or fixed thread is closed as it is answered; a dismissed one
is answered and left open, because telling a reviewer their premise does not
hold is the reply most likely to be argued with.

### fix/comments.py

The comments pass: what the fix engine is handed, and what it owes after.

`fix.engine` runs a pass; this says what the review-comment domain hands it and
what that domain does once the work has landed. `fix.ci` is the same shape for
CI, and the other side of the boundary is `fix.types.FixItem` — the translation
into one happens here so that what the engine sees is the same for every domain
and what the comments pass reasons about stays `pr`'s own types.

Layer 5 because the adapter reads `pr` and nothing above it: the dispositions
are `pr.triage_round`'s, the replies `pr.thread_replies`', the summary
`pr.summary_publish`'s, the state write `pr.fix_state`'s. The placement rule is
`rebase.prepush`'s docstring — an adapter's home is the lowest layer its own
imports permit, and `fix.engine.run()` taking it as an argument is what makes
that free.

**One tail, whether or not the agent ran.** `fix.engine.run` declines a pass
with no items and never calls `record`, so a round with nothing fixable would
have no way to publish the table for what triage settled or to write its
outcomes. `run_pass` calls `record` itself in that case rather than keeping a
second copy of the tail, which is what the two copies that used to exist here
kept drifting apart over.

### fix/comments_resume.py

Whether an interrupted ``pr comments --fix`` pass should be resumed.

The checkpoint is the in-flight record ``pr.fix_checkpoint`` writes. This
module is the decision: auto-detect, require, or discard, keyed on the PR,
the branch, HEAD, and the agent's file blobs. Nothing here writes a
checkpoint; ``fix.comments.run_pass`` and the adapter's ``advance`` do that.

### fix/comments_stages.py

Comments-domain wiring for the plan / implement / escalate stages.

The stage switch, availability check and branch-file listing are
`fix.stage_wiring`'s, shared with every other domain; this module names the
comments stages and holds what is comments-only — which threads may escalate,
and whether triage routes high-complexity valids to the plan.

### fix/containment.py

Content snapshots that restore a phase's writes in a named worktree.

A fix pass's verify agent and the repo's suite both run in the operator's real
worktree with write access. Their writes used to fold into the commit scope —
including a tracked file the verify agent overwrote with a fixture. This module
snapshots *content* (not path sets) around those phases and restores anything
they changed, so the fix agent's pre-phase edits survive and a rewrite of an
already-dirty file is undone.

The same helpers wrap extra worktrees a domain granted the agent — the comments
pass's default-branch checkout is ``--add-dir`` / Pi ``REVIEW_ALLOWED_DIRS``,
so it is writable on both backends, and prompt text calling it read-only does
not revert a write. ``around_each`` snapshots those trees around the pass and
restores any path whose content changed, leaving the operator's pre-existing
dirt intact when the agent did not touch it.

A snapshot also records the ``HEAD`` it was taken at. The default-branch
worktree is fast-forwarded by other processes while a pass runs, and that moves
files the agent never wrote. When ``HEAD`` moved between two snapshots, a path
that is clean at the new ``HEAD`` is left alone; a path the agent still changed
goes back to the pre-pass bytes only if the move did not touch it, and to the
new ``HEAD``'s content otherwise. A ``HEAD`` that cannot be read, or whose tree
cannot, reverts nothing, as an unread snapshot does; only a positively unborn
``HEAD`` records an empty one.

The snapshot uses a temporary ``GIT_INDEX_FILE`` seeded from ``HEAD`` so it
never touches the operator's real index or stash, and so a tracked file under
an ignored path is still seen. Blobs it writes live in the object database
and are otherwise unreachable.

Tool denials on the verify agent (Claude Edit/Write, Pi review-guard) are
ergonomics. Process writes — ``python3 -c``, a suite, ``sed`` — bypass both,
which is why this restore is the real control.

The review adapter's commit scope is the other half: it keeps only finding
anchors and the tests named for them, so a PR file that is not an anchor stays
in the worktree with a warning.

### fix/dirty_backup.py

Pre-pass copies of files already dirty in the operator's worktree.

The fix agent runs in the real worktree and can overwrite an uncommitted edit.
Containment snapshots verify and suite phases and restores those writes, but
nothing on disk held the operator's bytes from before the agent ran. This
module copies already-dirty files under ``artifacts/dirty-backup/`` so a
``fix_pass_left_dirty`` warning can name a restorable copy.

It reuses ``fix.containment.save_clobber`` (bytes-exact, binary-safe, symlinks
recorded not followed). Backup failure never aborts the pass: a trail warning
is recorded and the pass continues. The copies live under the pass's artifacts,
which are already excluded from the commit and from leftovers.

### fix/engine.py

The pipeline every fix pass runs: batch, invoke, retry, land, record.

`fix.types` says what an item is, `fix.tracking` says how the agent is asked
about it, `agent.invoke` runs the agent and `land` commits what it produced.
This is the order those happen in, written once. Three passes sequenced them
themselves and the sequences disagreed — one batched its checklist and two
inlined it whole, two retried the items left over and disagreed about which
ones, and one of them had no partial-progress retry at all.

A domain supplies a :class:`FixAdapter` and nothing else: which phase sizes the
pass, the items, the prompt substitutions its template needs, the commit it
wants and what to do with the outcomes. Batching, invoke, retry and settle live
in :mod:`fix.batches`; everything else between those is here.

Two rules the passes disagreed on, settled in :mod:`fix.batches`:

**A batch that stalled has already had its retry.** ``agent.invoke.run_fix``
gives an unproductive pass a second attempt of its own, so handing that batch's
deferrals to the partial-progress retry buys a third identical run. One stalled
batch must not spend the whole pass's retry either, which is why the two are
partitioned rather than pooled.

**A retry re-decides the items it is handed.** Only ``DEFERRED`` items go into
it — an agent that declined an item or said it needs a person answered the
question it was asked — and its answers supersede the first pass's rather than
being reported alongside them.

**A decline owes a reason.** A DECLINED recorded with none is demoted to
NEEDS_HUMAN when the pass is recorded (`record_unevidenced`), so no reviewer's
finding is closed on a rejection nobody can weigh. Records stored earlier are
left alone.

The gate is not a parameter. Every pass here runs on an operator's behalf, so
the commit is unconditional and the push waits for ``--post``; :mod:`land`'s
module docstring makes that argument, and a pass that wanted the other split would
be a fix pass asserting something outward nobody approved.

### fix/engine_checks.py

The engine's half of ``fix.suite``: resolve the command, run it, apply.

A red result withdraws the pass's verification claims before ``landing``
renders a body that would otherwise say those claims held. Config is re-read
from the worktree rather than taken from ``adapter.config`` because a pass
launched from another directory carries the config of wherever it was
launched, and the checks belong to the tree being edited. An adapter that was
given one still wins: it is the same file when the two agree, and the
caller's explicit choice when they do not.

### fix/escalate.py

One deep pass over items that are still going to a person.

No retries (``produced=None``). An item the plan already decided is not
escalated again (C1). Escalation never lifts a publishing hold (C4) — this
module does not touch holds.

### fix/gate.py

The verify gate: when it runs, and what its verdicts mean.

``fix.verify`` owns the one call that produces verdicts. This module owns
everything around it — what the gate is shown for a fix, a decline, a
contradicted deferral and an already-addressed verdict, and how an answer it
gives (or withholds) changes an item's outcome. Split from ``fix.engine``, which
owns the pass as a whole and nothing about judgement; batch, invoke and retry
live in ``fix.batches``.

A ticked `fixed` box says an edit was made, not that it works. The review
(`pr review --self --fix`), comments (`pr comments --fix`) and CI
(`pr ci --fix`) fix passes all hand every claimed fix here before the commit,
each sized and prompted as its own phase — `fix_verify`, `comments_verify` and
`ci_verify`, configurable under `agent.phases` like any other. A claim the gate
calls **broken** is demoted to *needs a person*; one it could not check stays
as claimed and is reported unverified. `pr comments` and `pr ci` take
`--no-verify` to skip the gate; the review pass has no such flag. The rebase's
pre-push fix pass is not gated: `land` pushes the moment it finishes, and the
push runs the checks it was repairing.

`pr comments --fix` also sends every `already_addressed` triage verdict here
before its reply goes out, including on a round with nothing for the agent to
fix. The gate is asked whether the code at the cited line does what the
reviewer asked; triage has already refused a citation that does not resolve, so
it judges behaviour only. A **broken** verdict is never posted or resolved: it
moves to *needs a person*, is recorded that way in state so `--finish` cannot
republish it, and holds publishing for the round. One the gate could not settle
goes out with the `Not verified automatically` hedge and is not resolved. A
**not verified** whose detail says the ask remains (half-done) is **broken**,
not a footnote.

### fix/head_guard.py

Whether HEAD moved under a fix pass, and what that means for landing.

The engine reads HEAD and the branch before the agent runs and compares them
again just before it lands. A commit made on top is tolerated and recorded,
because a hand commit made while the agent runs is allowed by contract. A
branch switch or a history rewrite (reset, rebase, amend) is refused, since
landing would then commit the pass's scope onto a branch it never worked on or
on top of history it did not read. A domain that asks to ``recover`` is
reported, never refused.

### fix/leftovers.py

Files a fix pass changed that its commit does not hold.

A pass commits only the paths it can attribute to itself, so an edit to a file
that was already dirty, or to a PR file that is not a finding anchor, stays in
the worktree while the pass reports a clean landing. This module compares the
worktree before the pass with the worktree after landing, by content, and says
what the commit left behind — on the console and as a ``fix_pass_left_dirty``
trail event. When any of those files were already dirty before the pass, the
warning names ``artifacts/dirty-backup/``, which holds a bytes-exact copy of
each such file as it was before the agent ran. It reports and never changes
the tree.

### fix/lint_guard.py

Does the fix pass leave a file the repo's own nesting gate would refuse?

A fix pass edits files and then lands them. The agent that edits is told what a
review finding asked for, not what the repo's linters require, so a nit that
asks to inline a helper can put a file back over the nesting limit that the
helper existed to satisfy. The pass then reports the fix as made, the commit
lands, and the repo's gate refuses the push — found by running the linter by
hand. This runs `validate-nesting` over what the pass changed, before the
commit, and reports a violation the same way a red check is reported.

**Scope is the repo's to declare.** `lint.nesting_scope` is `diff` or `file`.
`diff`, the default, checks only lines the pass added: a repo that has not
adopted a nesting policy is never charged a cleanup of whole files it merely
touched. `file` checks every touched file whole, which is the right reading
for a repo that keeps its files under the limit and refuses a push that does
not; this repo declares it.

The command is `validate-nesting` on `PATH`, the one `pr create` already runs.
A guard that cannot start or exits with anything but 0 or 1 is reported as one
that could not tell, never as a pass.

### fix/pass_resume.py

Checkpoint helpers for a resumable fix-engine pass.

The engine checkpoints after each batch and after the gate, the suite, and
the landing. A later run reads those records back through these helpers —
answers, the agent's files, the suite result, the landing — so it can skip
work that already finished. Nothing here writes a checkpoint; the adapter's
``checkpoint`` hook is what persists.

### fix/plan_model.py

The plan a deep pass writes for one fix item.

Owned by the shared engine, not by a domain: a comments round is the first
adopter, but CI and review will hand the same record to the same stages. The
JSON lives under the pass's artifacts directory and is never posted publicly.

### fix/plan_store.py

Load and save per-item plans under a pass's artifacts directory.

Plans are local JSON beside the run — never posted. A write is atomic through
``core.serde.write_json``. An interrupted pass does not resume from these
files; they are an audit record and the input the implementer is handed.

### fix/reconcile.py

What the agent said against what the worktree shows, per item.

A fix pass has two accounts of itself and until this module they never met.
`fix.tracking` parses what the agent ticked; `fix.scope` observes what actually
changed. The engine held both — it computed the diff to scope its `git add` and
built its report from the boxes — and compared them nowhere, so an agent that
edited a file and ticked `deferred` had its edit committed and reported as work
still owed. Both accounts were right about their own half and nobody asked them
the same question.

**This module reports observations, not verdicts.** That division is the whole
design, and it is load-bearing in both directions:

*Where the observation is decisive, it routes.* An item saying "I did nothing"
whose own file moved in its batch is a contradiction on the item's own terms —
no judgement about code quality is needed to see it, and the outcome it carries
is one nothing else checks. That item is sent to the verify gate, which is
where claims already go to be tested.

*Where the observation is coarse, it informs.* An item saying "I fixed this"
whose anchor file did not move is not thereby wrong. `fix.scope` says agents
routinely edit a test, a fixture, or the caller that broke instead of the line
the reviewer annotated, and one edit can satisfy several items that name the
same file. A path-level miss is too weak to demote on and always will be, so
this module never demotes: it hands the gate the diff alongside the claim and
lets the reader that can weigh them do the weighing.

The tempting alternative was a mechanical "claimed a fix, changed nothing"
verdict. It was measured and rejected rather than skipped: chunk sizes are 10
for the comment and CI passes and 30 for the findings pass, and the check can
only fire when a batch's diff is *entirely* empty, because a non-empty diff is
consistent with any subset of that batch's items having caused it. One genuine
fix among ten therefore clears the other nine, which is precisely the case the
check would exist to catch. A rule that fires only when the pass did nothing at
all adds a second place for the vocabulary to drift and catches a case the
existing unproductive-pass guard already reports.

### fix/regression.py

Hedge a claimed fix that changed behaviour and shipped no test.

The fix pass asks its agent for a test beside every behavioural fix, and the
agent's `fixed` box is the only record of whether it wrote one. A box that names
a test, or says `No test: <why>`, is a claim; this module checks the one thing
that can be checked mechanically — whether the commit holds any file that is
the anchor's test — and reports the fix unverified when it holds none.

It does not judge whether a test is any good (the verify gate does) and it does
not demote the outcome: the fix still lands, and every surface that already
hedges an unverified fix carries the reason.

### fix/resume.py

Edits an interrupted comments pass left uncommitted, so the next round resumes them.

A comments fix pass that is stopped mid-agent leaves its edits in the worktree.
The next round treats those files as somebody else's dirt and will not commit
them — which is right for an operator's own edits, and wrong for the pass that
just wrote them. This module records the HEAD and the blob of each leftover at
the stop, and on the next run drops matching paths from the dirty baseline so
they are attributed to the pass again.

The review domain keeps its own stash (`review.convergence.set_aside_leftovers`);
only the comments adapter opts in. A checkpoint resume (`fix.pass_resume`)
skips this adoption and clears the leftover record so the two cannot disagree.

### fix/scope.py

What a fix pass changed, so its commit can be scoped to exactly that.

A fix pass runs an agent with edit permissions in a worktree it does not own.
Committing the whole tree afterwards sweeps in whatever else was dirty — a
build artifact, an operator's work in progress, another tool's scratch file —
and the pass then pushes it. Naming the files instead is what keeps a commit to
the work the pass is accountable for.

The set is read twice, before and after the agent, and the difference is the
pass's own doing. It is not the set of files the pass was *asked* about: an
agent fixing a finding in one file routinely edits its test, its fixture, or
the caller that broke — and no pass reports the files it actually touched.
Asking git afterwards is the only account of that there is.

Attribution is not a statement about the branch. An agent that edits a
shared validator to satisfy a finding in another file has changed that
validator, and `agent_changed` reports it; committing it is how a
behavioural change to a file the branch never touched lands in the
fix commit. `drop_outside` is the second predicate on the same
mechanism as `_drop_scratch`: warn, name every dropped path, leave the
file dirty in the worktree. The intended miss is a legitimate caller
fix left for a human, not a validator change reaching the branch.

None and the empty set are different answers and both are returned. Empty says
the agent changed nothing, so there is nothing to commit. None says the
worktree could not be read, so the pass cannot tell its own work from what was
already there — which is the one case where committing nothing is right and
committing everything is how unreviewed content reaches a branch.

### fix/stage_tracking.py

Checklists the plan, implement and escalate stages answer in.

Reuses :mod:`fix.tracking`'s box type and parser so the three vocabularies
cannot drift from the format the engine already reads. An untouched item still
reads as ``DEFERRED``.

### fix/stage_wiring.py

Turns a domain's plan / implement / escalate stages on from one switch.

The engine's stage hooks are defaulted off. A domain names its stages in a
`Stages` and calls `apply` from its adapter's constructor: the hooks are set
when ``fix.plan_stage`` is on and the plan phase can actually run, and cleared
otherwise. ``fix.plan_stage`` is the one switch for every domain — comments and
CI read the same key. Off, or when the deep tier is unset or a light model is
forced, the adapter is its domain's single-agent path and the only trace is one
error line.

`pr_files` is the shared answer to "which files does this branch touch", the
set a plan's `outside_pr` flag is judged against.

### fix/stages.py

Plan then implement, or fall back to today's agent path.

Called from the engine only when ``adapter.plan_phase`` is set. Existing
adapters leave that unset and never reach this module.

### fix/verify.py

The agent behind the verify gate: does a claimed fix actually work?

`fix.gate` owns when the gate runs and what its verdicts mean; this owns the
one call that produces them. The split is the same one the engine already makes
for the fix pass itself — the pipeline is domain-neutral, and what it dispatches
is swappable, which is what lets `engine.run(verify=...)` be a stub in a test
and an agent in production.

The gate exists because a ticked `fixed` box is a claim that an edit was made,
not a claim that the edit works. Those are different claims and a fix pass
publishes the second while only ever establishing the first.

Why an agent rather than a fixed command: what verifies a fix is not knowable
in advance. Sometimes it is the reviewer's own repro in the comment body,
sometimes calling the changed function, sometimes the project's suite — and on
a path nothing covers, honestly nothing. A hardcoded `run the tests` goes green
on precisely the case that motivated this (a suite whose tests mock the thing
that was fixed), which is worse than no gate: it launders an unverified fix as a
checked one.

Nothing here executes anything from a PR comment. The agent reads the fix and
decides what to run in the repo; reviewer text is context it reasons about, not
a script the host shells out to. That distinction is the whole security story —
running a fenced block out of a public PR comment would be arbitrary code
execution as the operator, with their credentials and their network.

### review/behaviours.py

The behaviours ledger: source filter, writer check, record entries, merge.

The field is tri-state like claims: `None` is not assessed, `()` is
assessed empty, and entries are the list. Groups write it unchecked;
`from_group` drops empty-text and empty-path reports and truncates past
the cap. Writers (single, synthesis) are checked: `has_behaviour_source`
is the hint filter, `behaviours_problems` is the check, `behaviours_of`
numbers reports `B1…` after it. `merged_behaviours` concatenates group
lists and yields `None` if any is `None`, and `None` when there are no
groups. A group gap makes the merged list `None`. `_phase_merge` sets
`()` when every group was skipped (no records and no gaps) so carried
entries concatenate. Skipped groups contribute prior entries whose paths
all lie in those groups' files (`carried_behaviours`). There is no
claims-style carry and no sidecar: groups write the list on every round,
and behaviours derive no finding, so there is nothing to answer.
`_publish` verifies each cited test. Render never says "tested".

### review/budget.py

Every bound on what a prompt may carry, and the one fit that spends them.

A prompt has a byte ceiling, and four things compete for it: the diff, the
pre-collected file contents, the incremental delta, and the fixed overhead the
template and the PR header cost. This module owns each of those numbers, so a
collector deciding what to gather and a phase deciding what to send read the
same figure rather than two that drifted apart.

The ceiling is derived, not declared. It starts from the resolved model's
context window, read from pi's provider catalogue with `MODEL_CONTEXT_TOKENS` as
the fallback (read by the id without its `@version`) when the catalogue cannot
be read or lacks the model. A catalogue that cannot be read is retried after a
short window, not cached for the process, and when the table cannot answer either
`UnknownModelWindow` quotes why it could not be read. It is capped at
``context.compact_at`` when that is set. It subtracts what the reply and the
CLI's own system prompt need, and prices the remainder in bytes at a density
floor — so it is a property of
the model a phase actually runs on rather than a constant that matched none of
them. `prompt_budget_bytes` is that derivation. A phase with no configured
model takes the unset-model floor rather than failing, because leaving the
choice to the backend is an ordinary setup; only a concrete model nobody has
measured raises `UnknownModelWindow`.

The byte figure can only ever be conservative: no byte count bounds a token
count without knowing the content's density, so `BYTES_PER_TOKEN_FLOOR` assumes
content denser than anything measured and the budget spends less than the
window allows. That is the intended direction — too generous is an API
rejection, too conservative is a shallower review.

`agent.types.RetryBudget` is a different thing that shares the word — it
budgets retries, not bytes.

### review/churn.py

Findings that point into the code the last fix commit just wrote.

A fix pass edits the lines a finding named, the next round reads them, and a
reviewer with nothing left to object to objects to the fix itself. Each round
then moves HEAD again. `churned_ids` recognises that case exactly and no wider:
a must-fix or should-fix this round raised for the first time, on a line the
prior round's fix commit changed, in a round that reviewed that commit as its
head.

Anything it cannot decide it leaves out. With no fix commit, a head that is not
that commit, or a diff git will not give, nothing is withheld, so the rule can
only hold back fix work and never hides a finding: a churned finding stays open
on the page for a person.

### review/claims.py

The claims ledger: the check, the fingerprint, the record entries, and
the should-fix findings derived from contradicted or unsupported claims.

This module owns whether a run has a claim source, the input fingerprint, the
run-context check composed with focus coverage, turning a writer's reports
into record entries after the check, the degraded-check warning, and
`settle`. Renderers take claims off the record and never import it.
`writer_check` and `check_warning` also cover behaviours and required-file
triage: they are checked and warned here, but owned by `review/behaviours.py`
and `review/coverage.py`.

The record is tri-state. `None` is not assessed — a writer that did not run
and whose claims could not be carried, or a legacy `review.json`. A check
that degraded still starts as `None`; `carried` then re-settles the prior
claims when the fingerprint matches. `()` is assessed with nothing
checkable, or no claim source. Entries are the assessed ledger.

Writers are the single agent and synthesis only. Scout, holistic and group get
no claims fields. Agentless paths that never re-settle claims — clean,
all-groups-failed, `--repair` rebuild — record `None`. So does any path whose
claim inputs changed, or that has no prior claims to carry. When a description
or ticket existed, that renders "*Not assessed this round.*" Settled,
`--no-synthesis`, a budget cut, mechanical fallback, and a degraded writer
check re-settle the prior claims when the fingerprint still matches, so those
rounds keep the ledger rather than dropping it.

The check rides ingest `check=` with one repair turn. Caps (12 claims, 512
bytes per `text` / `evidence` / `snippet`) live inside the check, so an
over-cap list degrades rather than rejects. Leftover claims errors after the
repair set `claims` to `None` and never cost the review. A first load that
fails `problems()` or schema never runs the claims check, so the repair prompt
does not mention claims and the second load degrades without that turn having
named them.

`settle` verifies claims, then derives, then applies live answers, then
appends, then links each source claim by position. A dangling link (names no
visible finding) is treated as no link, so that claim derives. A linked claim
derives nothing, so settle is idempotent on a record it already linked. A
true no-op round never derives twice because that path never calls settle.
It runs at both writer sites before disprove, so the record disprove reads
already holds those findings, and from `carried` on every path through
`_reconcile_and_verify`. On the degraded single-agent path `carried` runs
after disprove, so those re-derived claim findings skip the gate that round.
Disprove clears the link when it falsifies the finding. The evidence gate in
post_process_record can drop, and disprove can falsify, a WRITER finding a
claim links to; the link is then cleared and nothing re-derives that round.
Verification uses the same evidence matcher findings use: a supported or
contradicted claim whose snippet is not in its file becomes unverifiable,
with a note, and derives nothing.

Derived findings are should-fix, never must-fix: a false statement about the
change hits maintainability, reliability, or developer experience, not
correctness, security, or data integrity. The body is three lines: the
collapsed claim text under `Claim contradicted:` or `Claim unsupported:`,
the evidence prose, and `Source: description` or `Source: ticket`. The last
line is always that `Source:` line so a derived body never ends in a
non-defect phrase.

Answers live in `ReviewMeta.claim_answers`, keyed by `ClaimEntry.key` (source
plus collapsed lower-cased text). `store.write_review` folds them from the
record's claim findings on every write. An answer holds while its claim
key is unchanged and, when anchored, its file has not changed since the
commit the answer was given at; `live_answers` is that filter.
Unanchored answers never expire until the wording changes. The table is not
pruned by this round's claims: an empty tuple or a writer that omits or
rewords a claim keeps every answer. A key leaves only when this record
re-asserts that claim OPEN, UNREACHED or FIXED.

`settle` is the only reader of those answers. Sticky skips neither mark
nor skip derived findings, so the ledger is the only carry for them. A
run without `--prior-review` applies none.

A round that publishes without the writer re-settles the prior claims when
the fingerprint still matches (`carried`): settled, `--no-synthesis`,
budget-cut, synthesis-fallback, and a degraded writer check. Clean and
all-groups-failed do not; they keep claims `None`, and answers still persist
in the sidecar.

The writer is forced when claims cannot be carried, an open claim finding is
unanchored, a FIXED or open derived finding is anchored on a file in this
round's change set, or `live_answers` would drop a sidecar entry. The
forcing check reads the sidecar for answered claims, because a clean round
leaves no derived findings on the record. An open claim finding the writer
is not forced to re-judge never reaches a clean review; an expired sidecar
answer does not either.

D19 still owns writer-finding declines: an ingest-time belief check on a
decline an agent restated. Derived findings are never shown to an agent, so
there is nothing for D19 to believe. Writer declines do not share the ledger.
A claim linked to a prior writer finding that was fixed or settled
gets its link cleared and may derive OPEN on a non-writer round.

A derived finding answered before claim keys included the source re-raises
OPEN once on the next writer round: those records keep the old `stable_id`
and their sidecars carry no `claim_answers`.

The fingerprint hashes `pr.body` plus a projection of the issue: title and
description or body only. Tracker fields that churn (state, labels,
attachments) do not move it. It is stamped only when claims were assessed,
so a prior round of `None` cannot no-op past an unassessed ledger. A true
no-op carries prior claims: the gate now proves the description and ticket
are the same and that the author committed nothing, so the prior verdicts
still stand. Focus coverage is not carried on a no-op because areas can
change on that same round. The GitHub issue fetch is title and body only
— comments are not the ticket's claims and would move the fingerprint on
every reply.

### review/collect.py

What a review collects before a prompt is built, and what it may cost.

Gathers the diff, the commit log, the changed files' contents and permissions,
the repository's own review context, and the delta against a prior review;
fits the result to the prompt's byte budget; and formats it into the
pre-collected data block a phase sends.

`fetch_branch_metadata` is here for the same reason: a self-review with no PR
behind it describes itself out of the worktree, off the same fork point and the
same `worktree_diff` the collection uses. Its counterpart for a branch that does
have a PR is `gh.pr_reads.fetch_pr_metadata`, and both fill in `PRMetadata`.

The bounds on what a prompt may carry are `review.budget`'s, not this module's —
`_fit_to_budget` is still here, and is the one place that decides which files a
review can afford to inline, reading the same numbers `review.prompt` budgets
against. How the collected files are ranked and divided is `review.grouping`'s,
what a phase does with the block is `review.prompt`'s, and the records this
fills in are `review.types`' and `gh.types`'.

`--self` reviews the worktree, not the remote branch. Everything that differs
from the base is in scope: unpushed commits, staged and unstaged edits, and
untracked files (`.gitignore` still applies — `ls-files --others
--exclude-standard`). `worktree_diff` is that surface. Re-reviews narrow to what
changed since the prior review, and that delta follows the same rule —
uncommitted work done since the last `--self` run is picked up.

`base_ref` is the single place a base *name* becomes a ref. Every range is
anchored through it, so the file list, the diff, the commit log and the delta
cannot end up measured from different commits. `origin/<base>` first, and for a
pushed base it is the only answer. The local fallback is reached only when there
is no remote-tracking ref *and* the name is a strict ancestor of HEAD — an
unpushed stack parent. A pushed base is always measured against the remote: the
two disagree whenever the local branch is behind, and a review must not depend
on a fetch it does not control. Empty when neither qualifies, which callers must
tell from a resolved ref: `git log ... --not <missing>` looks exactly like a
branch that changed nothing.

### review/completion.py

What happens to a review once the pipeline has produced it.

The sequence both flows share: drop the prior copy, show the review, summarise
it, record it. Order is the contract, and it is the same order whichever flow
got here, which is what makes this a module rather than a parameter.

Kept apart from `review.run` because the two answer different questions. That
module decides how a review is *reached* — which worktree, which checks, which
prompts — and the flows differ throughout. This one decides what a finished
review *means*, and nothing here differs at all.

### review/convergence.py

What keeps successive self-review rounds converging instead of circling.

A round reviews what changed, settles what it can without an agent, and leaves
the next round less to do. Each rule here closes one way the loop used to fail
to terminate: a decline re-stated every round, a design call handed back to
the fix agent every round, new nits on files nobody touched, a killed pass
whose leftovers looked like author edits, and a fix commit that always moved
HEAD past the review that produced it.

`change_set` is what "did not change" means for all of them.

### review/coverage.py

Coverage misses a PR review records at publish, judged later by the verdict.

`required_triage` is the changed-file set a PR review must account for:
delta paths on an incremental run, otherwise every PR file, minus generated
(tier 3) paths. `triage_problems` is the writer's ingest check against that
set (including omitted files). `coverage_gaps` is the one owner of that
comparison against the record's File Triage and requested focus. `_publish`
calls it once and stores the result on `ReviewMeta.coverage_gaps`;
`write_unchanged_review` passes the prior sidecar's gaps through rather than
recomputing, because it carries the prior findings unchanged.

# ceiling: `--repair` keeps the stored coverage_gaps rather than recomputing.
# Upgrade trigger: if `--repair` starts rebuilding triage independently of the group files.

### review/currency.py

Whether a stored self-review covers a commit.

`self_review_verdict` is the one owner of that answer: batch planning and
`pr create` both ask it, so they cannot disagree about currency.

### review/document.py

The header vocabulary of a review, and the read view of a stored one.

This module owns the keys a review header may state, the sentence the title is,
and `ReviewDocument` as the read view of a stored review. `ReviewHeader.render`
and `ReviewHeader.from_meta` write the header from the sidecar; `covers` is
whether a header SHA covers a commit; `review_title` is the `# ...` line
derived from the same sidecar. `ReviewDocument` answers sections, findings
and open counts off the record, never by parsing `review.md`.

### review/explain.py

Plain-English Before / After PR explainer for human reviewers.

Owns the ``Phase.EXPLAIN`` prompt, generated-file diff filtering and byte
capping, marker extraction, and fail-closed JSON validation. Used by
``pr explain`` (both CLI and herdr/web board tabs). Failures raise
``ExplainError``; nothing here writes partial output.

### review/fix_logs.py

Each fix pass's session logs, kept per pass in its review directory.

A fix pass writes `fix.jsonl` and one `fix_verify-<n>.jsonl` per gate chunk.
Those names are fixed, so the next pass overwrote them, and the success sweep
removed them — which is how a gate's "pytest unavailable" could not be traced
to the guard that refused it. A pass now clears the live names before it runs
(the pass before kept its copy) and copies them aside when it ends, however it
ends, into `fix-logs/<started_at>/`. Only the newest `PASSES_KEPT` are kept.

The run's summary reads the copy back, which is how `Usage:` comes to count
the fix pass and its gate: by the time the summary prints, the sweep has
removed the live logs it used to read.

### review/focus.py

Focus areas as data: what the operator asked for, what phases derive, and who sees which.

A review's focus is a short list of `review.record.FocusArea`s. Requested
(`source=user`) areas come first and are always kept; derived ones follow,
at most `review.artifacts.MAX_DERIVED_FOCUS` of them. This module is the one
owner of how that list is built, merged across rounds, numbered (`F1…`) and
scoped to a group. Renderers take the areas off the record and never import
it, so the list is decided once and only shown elsewhere.

Operator input is validated where it enters. `review` and `pr batch run` read
every `--focus-file` at parse time and refuse, before anything is spent, an
unreadable or non-UTF-8 file, an empty text, one over `MAX_FOCUS_BYTES` raw
bytes (inline `--focus` texts included), or more than `MAX_FOCUS_AREAS` texts
in total. The focus section is fixed overhead in every prompt and is never cut
to fit, so it is bounded here rather than truncated later. What travels on is
the text, never a path. A text becomes an area by one rule: the first line
whose title is non-empty after leading `#`, `-` and `*` markers are stripped
is the title, and the rest is the rationale. Text with no such line is refused.

Across rounds, the requested areas are this invocation's flags, else the
resumed run's own areas whenever there is a resumed run (an empty list
included, so a run that recorded none keeps none), else the prior record's
requested areas. A prior record's derived areas are carried behind them. No
coverage is ever carried: it describes the round that wrote it.

An area's path matches a file on a boundary — the file itself, or anything
under it as a directory — so `pkg` does not reach `pkgx/a.go`. A derived or
carried path matching no file in the PR is dropped, and an area left with no
path is pathless and reaches every group, so a misspelt path cannot hide an
area from the whole review.

### review/focus_expand.py

Expand terse operator --focus text into a PR-grounded review focus.

A single owner for the prompt, the ``Phase.FOCUS`` call, marker extraction,
and the byte/title checks ``review.focus`` already applies to operator input.
Callers either expand inside a review (``pr review --expand-focus``) or as a
standalone preview (``pr focus``). ``extract_focus`` classifies each rejection
(missing markers, empty body, oversized body, missing title) so the retry hint
and the error message both name the check that failed, and unusable answers are
recorded on the trail (truncated sample plus artifact) rather than discarded.
Failures raise ``FocusExpandError``; nothing here falls back to the raw text.

### review/gc.py

Removal of review artifacts, at every lifecycle that removes one.

Three sweeps, one module, so that nothing else in the review system deletes a
review's files: the sweep at the end of a successful run (`cleaned_on_success`),
the stale-intermediate sweep and orphan collection `pr gc` runs, and the prune
of reviews whose PR has been merged or closed.

They differ only in what makes a file collectable — the run being over, age, or
the PR being gone — and all of them read what a review directory holds from
`review.paths.phase_artifacts` rather than naming files themselves.

"The PR being gone" is two questions, because a self-review need not have a PR
at all and most do not. A review carrying a PR number is asked about by number;
one carrying only a head ref is asked whether every PR ever opened from that
branch has ended. A branch with no PR history is never collected on that second
answer — it is indistinguishable from a branch not yet pushed, which is the
ordinary state of a self-review run before its PR exists.

`pr gc` collects loose files at the reviews root once they are a week old and
prunes review directories and run-target directories for merged and closed PRs
(skipping its own target). The `state.json`, `run.lock`, and `trail.jsonl` the
pre-target layout left in a worktree's `.workbench/` are drained by
`bin/migrations/20260916-remove-legacy-worktree-state.sh` at sync, not here.
A flat `<name>.md` and its suffixed siblings are left alone: those are input to
the startup migration that folds the old flat layout into directories.

The scheduled maintenance job (`otto-workbench maintenance start`) runs `pr gc`
each cycle, alongside its sync and stale-worktree cleanup — so this sweep, and
the terminal `pr_outcome` event it fires, no longer depends on someone typing
`pr gc` by hand. The step is skipped on an install without the ai component,
which is what puts `pr` on the path.

Both prunes ask GitHub how a PR ended, so both stop when the account's hourly
quota is spent rather than walking the rest of their allowance against a
question nothing can answer. That is reported as `PruneOutcome.cut_short`
rather than folded into the count: a sweep that pruned nothing because every PR
is still open and one that pruned nothing because it could not ask are the same
number and different facts, and an unattended sweep is only ever read through
them.

### review/grouping.py

How a review's changed files are divided, and what doctrine applies to each.

Tier classification ranks a path by the scrutiny it warrants; grouping turns
the ranked file list into the review groups one agent each is given; profiles
are the per-domain doctrine `.claude/review/profiles/*.yml` declares, routed to
a group by the paths it holds.

The three answer one question between them — what a given file is worth to a
reviewer — which is why the prompt's byte budget asks here before deciding what
it can afford to carry. The same lexical rules feed the review's advisory test
hint: `unpaired_subjects` are changed source files with no test in the same
diff whose stem `pairs_with` theirs on a name boundary. The hint does not
change how files are grouped.

### review/invoke.py

Running review-orchestrate and reporting what it did.

The argv both review flows build, the call, and the two guards that decide a
run failed. One module because the flows differ in how they *reach* this point
— which worktree, which checks, which prompts — and not at all in what happens
once they are here.

This was the whole of the process boundary, and it is now an in-process call
through `core.publishing.call_entry_point`. Nothing above this module names
`review-orchestrate` or constructs its argv, which is what made the
conversion a change to one function body.

The call goes through layer 1 rather than through `cli.dispatch`, which is
what `pr` uses for the same purpose: this is layer 6 and cannot import layer
8. That constraint is why the seam lives in `core.publishing` at all.

The argv survives the spawn. Orchestration takes about thirty flags, and they
are the contract `review_invoke_test.py` pins one at a time; handing over a
list that its own parser reads keeps that surface, and keeps `ai/bin/review-
orchestrate` a genuine equal of this path rather than a second entry point
drifting from it.

`--post` on that argv still does not mean "publish this review" — it tells the
orchestration that its fix pass may push. The gate it opens used to be scoped
by this being a subprocess; `publishing.call_entry_point` scopes it now.

### review/orchestrate.py

Orchestrate one review run: pick a pipeline for the change, run its phases, and write the outcome.

`run_orchestrate` is the flow `review-orchestrate` runs once its arguments are
parsed: log the AI backend, collect preflight data, decide whether a
re-review is a no-op, size the review to choose a pipeline, run the phases,
file open findings, and run the fix pass when asked. `cli.review_orchestrate`
is the command over this; the phases themselves are `review.pipeline` and
`review.steps`, and what a phase is lives in `review.phases`.

Stdout is one JSON object: `review_file`, `session_log`, `mode` (the pipeline
that ran: `multi` or `single`), and `selected_pipeline` (what sizing chose).
A one-group multi run hands off to the single agent — `mode` is then `single`
while `selected_pipeline` stays `multi` — and emits a `pipeline_handoff` trail
event.

### review/outcome.py

What a run writes to the review file, and what it claims about itself.

Every path that reaches a review file without a synthesis agent comes through
here: the clean review, the mechanical fallback, the two skip paths. Each
carries a different summary and a different claim about whether a verdict was
reached, and getting those to agree is this module's whole job — a header that
says the run completed while the sidecar beside it says otherwise is a document
nobody can act on.

Deciding which of those paths a run takes is `review.steps`'; sequencing the
phases that lead there is `review.pipeline`'s.

### review/overflow.py

In-phase recovery from an API `prompt is too long` rejection.

The local budget is a prior. When the API still rejects the rendered prompt,
the rejection names how many tokens were sent and how many the model will
take. That pair is enough to rebuild at a density just measured, without
waiting for `--recover` — which would re-render the same bytes.

Unparseable rejections stay non-recoverable. Local `PROMPT_TOO_LARGE` is a
different kind and is never retried here.

### review/paths.py

Where a review lives on disk, and what is allowed to be there.

Each review owns a directory under `~/.local/state/workbench/reviews/` —
`review.md` plus its session logs, group outputs, and pipeline state. The
directory is derived from the review file's path, and it is the only place
outside the worktree that review agents may write to. Granting the shared
reviews root instead is how agent scratch files ended up sitting beside
unrelated reviews.

Every artifact in that directory is named here rather than by its writer. A
phase's log and output are derived from `PhaseSpec`, so a phase added to the
enum is found by the sweeps for free; everything else is a `FILENAME_*`
constant, so the reader and the writer of a file cannot disagree about its
name.

Each directory carries a `meta.json` sidecar, and that is what a review is
attributed by — the repo, the PR number, the head and base refs. The directory
name is for a human reading `ls`; nothing decides what a review is *for* by
parsing it, so a lookup is never answered by a similarly-named directory that
belongs to another repo. `meta.json` also carries two timestamps, which answer
different questions: `started_at` is stamped when a run begins, `reviewed_at`
only when it finishes with a review in hand. Neither is backfilled — a review
written before they existed dates from its `review.md` mtime and reports no
start.

Everything that reads the tree — the two `pr gc` sweeps and every review lookup
— walks it through one shared iterator (`iter_review_entries`), which classifies
each entry at the root as a review, an orphaned directory, or a stray file. A
new consumer reads that walk rather than adding a fourth set of rules for what
counts as a review.

A re-review rotates what it is replacing into an `archives/` subdirectory and
keeps the last few, so the directory a run finds is the one its predecessor
left rather than an unbounded pile. That retention is layout too, which is why
it is decided here and not by the entry point that triggers it.

### review/phase_runs.py

Record which review phases ran, and the pipeline a one-group hand-off took.

`record` appends a `PhaseRun` onto the job. `handed_to_single` is the one-group
redirect: it marks the run as the single-agent pipeline and records scout,
holistic, group and synthesis as not run because one group covers the PR.
The pipeline module's hand-off call site is the only writer of that redirect;
orchestrate reads `job.pipeline_run` to emit the trail event and to report
the pipeline that actually ran.

`phases_line` is the `Phases:` line review.md and the comment place beside
`Models:`: ran phases by name, skipped ones grouped by reason, and nothing
when the sidecar recorded none.

`record_group_phase` is the multi-path group decision: `--no-group`, a budget
cut-off, groups reused from a prior attempt, or groups carried on an
incremental round. Each other phase records beside the log that already
states the decision.

### review/phases.py

Phase executors for the review pipeline.

A review is a sequence of agent phases. What a phase *is* — its built-in spec,
and how that spec resolves against the config file and the environment — is
`agent.registry` and `agent.phases`, which the whole workbench shares. This module
is the review pipeline's half: `PhaseRunner`, which binds a resolved phase to
one review's worktree, session log and throttle, and `run_phase`, which drives
one of them end to end.

Running an agent phase is the same nine steps whichever phase it is, so there is
one function rather than one per phase. What differs is what its artifact means
afterwards, and that is `review.registry`'s table, read through `reuse_scan` so
the resume path and the run path cannot disagree about it.

The group fan-out lives here too — serial, parallel, retry and the
previously-skipped sweep are all ways of running the group phase, and they
share the executor and its budget rules.

What a phase *produces* is somebody else's problem: sequencing the phases into
a run is `review.pipeline`'s, deciding what each phase's output means for the
run is `review.steps`', and writing the result to the review file is
`review.outcome`'s.

### review/pipeline.py

Pipeline orchestration for review.

Drives the single-agent and multi-phase runs end to end: sequencing the phases
review.steps defines, deciding what a resumed run may skip, consolidating the
session logs, and fetching the PR metadata a run starts from.

The run ends when the review file is written — what happens to the findings
afterwards belongs to review.fix, and removing what the run left behind belongs
to review.gc, which the orchestrator runs once every phase is done.

Two ways every group ends up unreviewed without a single agent running, and
each group carries the reason rather than an absence: ``--no-group`` (or the
effort preset that includes it) and a budget already blown after phase 1. The
merge still runs and reports every group as skipped; the status header says
``partial``. ``--no-synthesis`` is the same claim one phase later: the mechanical
merge is written, synthesis is marked done-and-skipped, and the header must not
read as a clean review of nothing. ``review.outcome`` and ``review.verdict``
word that header; this module is the path that takes it.

A first-round PR that groups into one group runs the single-agent review
instead (`_single_group_prompt`): a lone group has no scan before it and,
when clean, no synthesis or disprove after it, so it would be one pass with none
of the checks the single path always runs. With two or more groups the
whole-PR scan always runs, and a clean group result still reaches synthesis when
that scan reported a concern (`steps.scan_raised_concerns`).

Self-review vs PR mode is decided here too, at ``fetch_metadata`` /
``_with_local_diff``. A self-review reads the worktree: the head SHA and the
changed-file list come from git, never from GitHub. Taking them from the PR
silently drops every unpushed commit — the diff is local but the file list is
not, so the review never opens the files those commits touched. When the branch
already has a PR, its title, body and labels supply context but do not define
the diff; the run logs the local head whenever it differs from the PR's. PR
mode reviews the pushed commits only.

### review/preflight.py

Checks that run before a review spends anything.

Three gates, one module, so the unified run flow can call them without
reaching back into the binary. A review is the largest model spend in the
repo; each of these fires before the first agent call.

- ``refuse_if_superseded`` stops a run whose branch may already be gone from
  the default branch — findings about deleted code read as ordinary comments.
- ``check_stale_review`` asks before re-reviewing a HEAD the last review
  covers (``review.document.covers``), or auto-recovers when the prior run
  failed.
- ``check_pending_review`` finds an unsubmitted GitHub review and offers to
  delete it so a new post does not collide.

``--force`` skips the last two. The supersession refusal has its own override
(``--force-superseded``; ``--force`` still works) because ``--post``/``--no-post``
also set the ``force`` local that suppresses confirmation prompts, and an
unattended run is the one the refusal most has to survive.

A fourth gate, ``refuse_unresolvable_base``, stops a run whose operator ``--base``
names a branch that exists in neither ``origin/`` nor locally. Every range would
then come back empty and the review would report no findings for a branch it
never read. Derived bases are not refused: they are read out of git, so a miss
is a gap in the derivation rather than a typo, and ``review.collect.base_ref``'s
fallbacks handle it. ``--recover`` is exempt from supersession, on both entry
points — it finishes a run whose spend has already been made.

### review/prompt.py

Prompt construction for review: the byte budget and the render loop.

`PromptBuilder` collects the variables a template is rendered with, and
`PromptBuilder.fit` is what makes a prompt fit the token budget: it registers
the sections that can shrink — the pre-collected file contents, the
incremental delta, the commit log, and the full diff — after everything fixed
is already accounted for, and pulls four levers in that order, only as far as
the shortfall requires. It rewrites the environment section to send the agent
after whatever it dropped, and reports the cuts in the prompt's size log. A
prompt still over budget once every lever is pulled raises `PromptTooLarge`
rather than being sent: the phase reports it before an agent starts, so it
costs nothing.

One builder per phase assembles the sections `review.prompt_sections` and
`review.prompt_prior` render into a `PromptBuilder`. Which phase reaches which
builder, which template it renders, and which file the agent is told to write
are `review.registry`'s: it holds the phase-to-builder table and
`build_prompt`, which dispatches on it and imports the builders from here.

### review/prompt_fit.py

Plan → render → verify → re-plan, until the prompt fits or the cap is hit.

`review.registry.build_prompt` is the public entry; this module is the loop
it runs. The ladder plans against a byte target, the template renders, and
the result is checked twice: bytes against the spend ceiling always, tokens
plus the backend overhead reserve against the model's window when a count
exists. A missing count is an explicit third state, never a pass and never
a fail. The byte check still applies.

A render that does not fit ratchets the ladder down by the measured
overshoot — bytes directly, tokens converted at the density just measured —
and never grows. Three renders is the cap; past that the phase raises
`PromptTooLarge` the way a single over-budget render always has. A plan that
reached the diff floor stops sooner: every lever is spent, so a smaller target
would render the same prompt, and the loop raises after that render.

### review/prompt_prior.py

What a prompt says about the review that came before it.

A re-review is shown the prior review scoped to the files it is reviewing,
stripped of the sections that were bookkeeping rather than findings, annotated
with what the author said in reply to each finding, and followed by the
instruction that asks for a disposition for every finding it carries.

Scoping the prior review to a group's files keeps every finding that names one
of those files, at a line or not. A finding without a line is about its file as
a whole, and the group holding that file is the one that can carry it forward
or settle it. Left in no group's slice it was unaccounted on every incremental
run, and synthesis was asked to settle it each time.

The prior round's questions follow it with the author's replies, matched to the
thread by stable ID, so an answered question is not asked again. A question
posted in the body has no thread and is listed without a reply.

`_LEDGER_FIELDS_INSTRUCTION` is the one place the ledger's shape is written
down for an agent; both sections here interpolate it rather than restating it,
and the strict reader is what checks it afterwards.

Everything else a prompt says about the PR is `review.prompt_sections`'s, and
which sections a phase asks for is `review.prompt`'s.

### review/prompt_sections.py

What a prompt says about the PR, rendered from what was collected.

Every function here takes what it renders and returns markdown, so a phase
composes the sections it wants without knowing how any of them is built —
nothing in this module decides which sections a phase asks for or what order
they run in.

Which sections a phase asks for is `review.prompt`'s, and how much room they
get is `review.budget`'s. What a prompt says about the *prior* review — the
scoped findings, the ledger instruction, the thread annotations — is
`review.prompt_prior`'s.

### review/prompt_stats.py

Each rendered prompt's exact input-token count is appended to `prompt-stats.json`
in the review directory (model it was counted against, bytes-per-token), via
`agent.token_count.count_tokens`. Set `WORKBENCH_AI_MEASURE_TOKENS=0` to opt out.
On by default because it shipped opt-in and was never once switched on. The
round trip is mostly fixed latency — about 0.29s for a 6KB prompt, 0.55s for a
374KB one — against a phase that then runs for minutes. A machine with no Vertex
credentials skips it and records nothing rather than recording a guess. The
count is the rendered prompt alone; the system prompt and tool schemas `claude
-p` assembles internally are charged to the same request and are not visible
here — see `agent.token_count` for the observed margin.

### review/recover.py

Finish a failed review at the commit it started from, even when HEAD moved.

`--recover` is not a fresh review of whatever the branch is now. The failed run
recorded a SHA in pipeline state, and recovery has to complete that analysis
or it is reviewing different code under the same findings file. These helpers
decide that SHA, detect drift against the worktree HEAD, and pin a throwaway
detached checkout at it.

They compose `review.worktree` rather than duplicating it: pinning is
`detached_worktree_at`, and cleanup of that pin stays with the caller that
owns the `finally`. `pin_recover_worktree` lives here, not in `worktree.py`,
because it is recover-specific — it exits when the recorded commit is gone,
and nothing else in the worktree lifecycle has that contract.

### review/registry.py

Which prompt each phase builds, and which scan reads its output.

One table. A phase that prompts names its builder here and nowhere else, and a
phase whose output is read before the next one starts names its scan here too.

It cannot live on `PhaseSpec`: `agent.types` imports nothing but `phases` and
the standard library, and the builders live in `review.prompt`, which imports
`agent.registry` — putting them on the spec is a cycle as well as a layering
break. A table one layer down is the same declaration made once, and this is
that layer.

### review/retry.py

Retry and diagnosis routing for the review pipeline.

Everything here decides *what to do* about an agent that produced nothing —
whether the failure is worth another attempt, how many turns that attempt gets,
how the reason renders, and when a run of failures is systemic enough to stop
the pipeline. None of it runs a phase, so it stays callable from the phase
executors and the orchestration layer alike.

The hints, the retryability test and the retry driver are shared with the other
`pr` scripts — see agent.retry. Aliased here so the review modules keep reading
the way they always have.

### review/rounds.py

Where a review loop stands, and when it stops paying for another automatic fix.

A review does not know it is one round of several: each `pr review --self --fix`
publishes a sidecar and forgets the loop. This module owns the one answer to
"was that round clean" and the one count of how long the loop has gone without
one, so `_publish` stamps it, the fix pass reads it, and no writer path keeps
its own definition.

The count is a streak, not a round number. A branch that converges keeps
resetting it, so only a loop that fixes and comes back with more is stopped.

### review/run.py

The two review flows, and the tail they share.

A PR review and a self review are not one flow with a mode switch. They differ
in *order*, not only in values: the self flow refuses a superseded review as its
first statement, before it has paid for anything, while the PR flow refuses only
once it holds a worktree, so that a refusal still cleans up what it read. The
self flow releases its recover pin the moment the pipeline is done with it; the
PR flow holds both worktrees to the end because the pin's own failure path can
exit. Four more differences of that kind are listed against
`tests/review_flow_characterisation_test.py`, which exists to keep them honest.

A parameter cannot express where a statement runs. Trying to make one do it
produces a single flow whose reader must hold a dozen booleans to know what
happens next, and whose ordering tests all pass because every ordering is
reachable. So: two flows, stated plainly, over one shared tail —
`finish_review` — which is the part that genuinely does not differ.

Both return a `ReviewOutcome`. The caller needs the review file back: a self
review's lives under a branch-derived directory that `review_file_path` cannot
produce, so a CLI that recomputed it would emit an all-zero summary for a review
that ran.

`run_self_review` reviews the checkout at the path it is handed — unpushed
commits, dirty files, untracked files — not the remote branch. It resolves the
base once (`pr.context.base_branch`) and refuses an operator `--base` that names
nothing (`review.preflight.refuse_unresolvable_base`) before spending anything.
The collection that actually reads the tree is `review.collect`; this module is
the order those checks run in.

### review/scout.py

Phase 1's context: the scout's leads or the holistic assessment, as prompt text.

Phase 1 runs one of two scans over the whole PR. Its agent writes a
`ScoutArtifact` or a `HolisticArtifact` (`review.artifacts`). The phases after
it never read that file: they read the block rendered here, which every group
prompt embeds and synthesis is shown. Each block opens with its own heading, so
a reader needs no sentinel to tell the two apart.

### review/state.py

Pipeline run state for the review pipeline.

The multi-phase pipeline writes a `pipeline.json` sidecar as it goes so a
crashed run can be resumed rather than repeated. Everything that reads, writes,
validates or renders that state lives here: `PipelineState` itself, the
persistence around it, the facts other layers ask of it (`read_pipeline_status`,
`read_pipeline_warnings`, `build_failure_detail`), the resume decision
(`_resolve_recovery`), and the Agent Failures table the state feeds into the
review document.

Kept apart from the phases so the state is describable without running one —
the recovery path, the tests and the phase executors all reach the same
functions.

### review/static_analysis.py

Static analysis framework for the review pipeline.

Runs machine-checkable tools against changed files and formats violations
for inclusion in review output. Each checker is a plain function with the
signature: (changed_files: list[str], wt_path: str) -> CheckerResult | None.

A violation is work, not just a note. Each one carries an `SA<n>` id, which is
what lets the fix pass take them as items and record what it did about each on
the violation's own `disposition`, the vocabulary a finding uses. The section is
rendered from those typed violations (`format_static_analysis`) and is never
parsed or edited: a ticked box for a fix, `*(skipped — …)*`, `*(declined — …)*`,
or an untouched line for work the pass never reached. `review.fix` owns writing
the dispositions; the types are in `review.static_types`, re-exported here.

A disposition does not survive a round on its own. The results are a fresh scan
every review, so what one pass recorded is gone by the next — which is right for
a fix (the violation is gone too) and wrong for a decline, whose whole point is
that the depth stays and is deliberate. A decline is therefore kept in the
review's sidecar, as `ReviewMeta.static_declined`, keyed by
`StaticViolation.site` rather than by the `SA<n>` id that renumbers.
`mark_declined` takes that mapping back and sets the disposition again, so the
verdict a reader sees outlives the scan it was written on.

### review/steps.py

One function per phase of a multi-phase review.

Each takes the job and the run's state, does that phase's work, and reports
what it spent. They are ordered here as the run orders them, but none of them
calls the next: sequencing is `review.pipeline`'s, so a phase can be skipped,
resumed, or budgeted out without any other phase knowing.

`review.phases` owns the phase runner, the group fan-out, and the disprove and
synthesis rules this module drives without reimplementing: invoking an agent,
running the group phase (`_phase_group_reviews`), deciding whether the
disprove gate runs (`_should_disprove`), and sizing the synthesis turn budget
(`_synthesis_max_turns`) all read from there. Writing the result to the review
file is `review.outcome`'s.

### review/store.py

Where a review's record, sidecar and rendered view are written — together.

`write_review` is the one writer of `review.md`: it renders into a local first,
then saves `review.json`, then `meta.json`, then writes `review.md`, each
atomically. The writer keeps the sidecar's claim answers in step with the
record. A render failure leaves the directory unchanged. A caller that
changes a review loads it with `read_review`, transforms the record, and writes
it back — `update_review` is that loop. Nothing edits `review.md`.

A directory with no readable `review.json` is stale: `read_review` answers None
and every reader treats that as no review. The prior round's record is moved
to `prior.json` and its sidecar copied to `prior-meta.json` when a re-review
archives, so the re-review reads its predecessor as data rather than parsing
`prior.md`.

### review/usage_cache.py

Session-log usage cached per review directory, keyed by each log's size and mtime.

A log grows only while its run is live and never after it is archived, so its
usage holds until its stat moves; this is what keeps `pr review --list` from
re-parsing every log.

### review/verdict.py

What a set of counts means, and the review a run without an agent writes.

The policy layer over `review.document`: the verdict is derived from the
findings, status and mode (`resolve_review_verdict` takes a record and meta),
how that reads in one generated line (`verdict_line`), and the Summary a
mechanically merged review carries when no synthesis agent produced one.

Kept apart from the document itself because the document is a shape and this is
a judgement — a stored review reads the same way whatever this module decides.

A review where no group reported — every agent failed, so its header says
`status: error` — states no verdict: its empty tally means nothing was read,
not that nothing was found. On review.md the generated line closes the Summary
with `NO_RUN_VERDICT`; `pr review` exits 1 once it has shown and recorded it.
A partial run states only a blocking verdict (none in place of Approve) and
exits 0, since the surviving findings are real. Incomplete coverage does the
same: a PR review whose File Triage or requested focus is unfinished cannot
vouch, so Approve is withheld and the line names the gaps. A blocking verdict
stands, with a coverage tail. A self-review states none:
`resolve_review_verdict` and `verdict_line` both consult `_is_self_review`.

### review/worktree.py

Worktree lifecycle for a review run: obtain one, pin one, release one.

The primitives (`setup_pr_worktree`, `reset_pr_worktree`, `detached_worktree_at`,
`switch_to_branch`, `cleanup_worktree`) create, update and destroy checkouts.
Setting up a PR's tree and resetting it are separate steps so a caller can lock
the tree between them: the reset is the first write to it.

The resolvers below compose those primitives rather than duplicating them: they
answer *which directory* a review should run in, given a slug, a branch name, or
a `--repo-dir`.

That is a different question from `git.topology`, which starts from a git cwd
and asks which of *its* worktrees holds a branch. Topology has no GitHub-slug
lookup, no `~/git` walk, and no `gh`. The slug-to-clone path is `find_repo_root`.

### review/worktree_delta.py

Worktree and range file lists a review's delta is built from.

A self-review's incremental file list is the working tree against the prior
head, plus files that round already read dirty; a PR-mode fallback's is
``prior_sha..head`` — both from numstat, which no prompt budget clips.
`worktree_diff` is the matching patch (and its counts-only form) so the
files a review reports and the diff it sends come off one range.

## Findings

What a review produces. Parsing an agent's output into findings, giving them stable IDs, merging duplicates, disproving the ones that do not hold up, and rendering what survives.

### review/artifact_format.py

The prompt shows the agent `example()` as `core.serde.to_dict` writes
it, followed by `FIELD_NOTES` for every field, so what the prompt asks for and
what `review.ingest` accepts are one schema. A test holds the notes to the
fields.

`output_format` is that rendering. `CARRY_FIELDS` (sid, declined,
prior_findings) are hidden on a first-round prompt. `DERIVE_FIELDS` (title,
rationale, paths on a FocusReport) are shown only when the Focus section asks
the writer to add areas.

### review/artifacts.py

What a review agent writes: one JSON document per phase, each a frozen dataclass.

Scout, holistic, group, single, synthesis and disprove each write one of the
types here. The field guide and output format are `review.artifact_format`'s.
A test holds each example to the strict reader and to `problems()`.

The types are narrower than the record on purpose. `ReviewRecord` carries what
the harness decides — dispositions, stable IDs, failures, static analysis,
checkboxes — and an agent must not be able to write any of it. The strict
reader rejects an unknown key, so a harness field in an agent's document is a
named error rather than a value silently taken. `to_record` is the one
conversion, and `as_group_artifact` is its inverse for the one prompt that
shows a merged record back to an agent (synthesis).

A finding's severity is its ID's first letter, so the two cannot disagree.
`TriageEntry`, `LedgerLine` and `VerifiedNote` are the record's own types: what an agent
writes there is exactly what the record keeps.

### review/behaviour_types.py

Behaviours are what a change does, listed with the test that holds each.

A writer reports each with an optional cited test (`path` or `path::name`)
and the source paths it covers, and the harness numbers them `B1…`.
`note` is harness-owned: why a cited test was cleared, in fixed text that
echoes nothing from the agent. This module is a leaf: it imports nothing
from `review`. `BehaviourReport` is what an agent writes; `BehaviourEntry`
is what the record stores, with harness numbering.

### review/claim_types.py

Claims are what a PR's description or linked ticket asserts about the change.

A writer reports each with a verdict, and the harness numbers them `C1…`.
`supported` holds; `contradicted` is shown false; `unsupported` is checkable
but nothing in the code shows it; `unverifiable` is not statically checkable,
or its cited code did not verify. `evidence` is prose. `path` and `snippet`
are the code the verdict rests on, and are required for supported and
contradicted. `finding` is optional: the id of a writer finding, of any
severity, that covers the claim. This module is a leaf: it imports nothing
from `review`. `ClaimReport` is what an agent writes; `ClaimEntry` is what
the record stores, with harness numbering.

### review/dedup.py

Deduplication of findings against already-posted PR comments.

Fetches existing bot comments (inline and review-body), compares via
Jaccard similarity, and filters out duplicates before posting.

Fuzzy, and deliberately so: this is the read that decides whether a finding
about to be posted is one a reviewer already made in different words, so it
compares word sets rather than identities. `review.grammar.FindingIdentity` is
the exact answer, for carrying a finding forward across reviews of the same
branch — two findings that are the same finding hash the same there, and a
near-duplicate does not.

### review/evidence_lines.py

Where a finding's quoted evidence sits in its file.

Evidence verification proves the quote is in the file; it says nothing about
the `line`/`end_line` the finding cites. A finding anchored a few lines off
posts its comment on the wrong code, or falls outside every diff hunk and is
demoted to the review body. The evidence is the thing the agent copied from the
file, so it is the authority: when the cited range does not contain it, the
range moves to where it is.

### review/fix.py

Fix pass for review.

Runs after a review is written and `--fix` is set. `fix.engine` owns the
pipeline — the batching, the agent, the retry, the commit — and what stays here
is the three things only a review can answer: which findings are still open,
which files the pass is allowed to commit, and how the review document reads
once the agent has answered.

What the agent changed is a snapshot difference the engine takes on either side
of the run — see `fix.scope`. Only the paths that appear in the second snapshot
and not the first are attributed to the agent, so the pass neither commits nor
takes credit for whatever was already sitting in the worktree.

A snapshot git could not take reads as None rather than as an empty one.
Everything outside the difference goes uncommitted, so an unreadable worktree
spelled the same way as an unchanged one is how a pass reports success having
left the agent's fixes behind.

The agent answers on a tracking file, not on the review document. That document
is the deliverable — a reviewer reads it and a re-review reconciles against it —
and letting the agent edit it in place made the pass's evidence about itself the
same text it was editing: a box nobody ticked read as a skip, an annotation
phrased loosely read as no annotation at all, and the pass had to guess which
findings its own agent had touched. `record` re-renders the document from the
outcomes instead, so what it says is what the pass decided.

Every claimed fix goes to the verify gate before any of it is committed — see
`fix.verify`. A ticked `fixed` box is a claim that an edit was made, which is
not the claim the commit message and the re-rendered document then publish; the
gate is what tells the two apart, and a fix it falsifies lands as work still
owed rather than as done.

The commit always happens; the push waits for `--post`. `land` owns both, and
the split is its: a push puts the pass's work on a branch somebody else is
reading, while a commit reaches only the worktree the pass was pointed at.

That split assumes the worktree has one writer. It does not hold for a tree an
operator is editing at the same time — a pass that committed into one moved HEAD
under them and captured work they had just reverted. Nothing here can tell that
tree from any other: a dirty worktree is the ordinary case for a self-review,
and no fix pass on this machine has a terminal to be asked. What the pass does
leave is evidence — `trail` records the pre-existing dirt at `dirty_baseline`,
and every record carries who started the run.

It sits downstream of the pipeline rather than inside it — nothing here runs
during a review, and a fix pass needs only a finished review file to work from.

### review/fix_stages.py

Review-domain wiring for the plan / implement / escalate stages.

`fix.stage_wiring` owns the switch and the availability check; this module names
the review's stages and holds what only a review can answer: which items are
planned, what the pass has spent against ``--max-cost``, and how an infrastructure
failure in a stage is reported.

Three kinds of item stay off the stages and take the single-agent fix path in the
same pass, and so in the same commit: static-analysis violations (a checker's
measurement is not a claim a deep plan can improve on), nits and idioms (a
plan costs more than the finding is worth), and everything when no finding is
left to plan. Nits the review withheld never reach the adapter at all — that
filter is `review.convergence.fix_candidates`.

``--max-cost`` bounds the review's whole spend. The pipeline already measures it
from the session logs its phases leave; the fix pass reads those same logs plus
its own, so a plan or an escalation that would start past the cap does not.
``--model`` never reaches the plan or escalate stages (`fix.stages` and
`fix.escalate` run them with ``use_adapter_model=False``); they resolve their
model from the deep tier like any other phase.

### review/format.py

Diff classification, inline comments, and permalinks.

Classifies findings as inline/file-level/skipped based on the PR diff
and formats inline review comments; the body is `review.render.comment_body`'s.

Reading the diff is part of that classification, so `parse_diff_hunks` lives
here: which lines a hunk covers is the same question as whether a finding can
be posted inline against them, and asking it twice is how a comment lands on a
line the diff never touched.

### review/grammar.py

The posted-comment wire format, and the identity two findings are compared on.

A finding posted to GitHub carries its tag (`finding_tag`, `posted_finding_tag`)
and a `<!-- sid: -->` marker (`sid_marker`). `reply_threads` reads them back off
the PR (`SID_MARKER_RE`, `BOLD_FINDING_ID_RE`), and `review.dedup` reads a
posted body (`BODY_FINDING_RE`, `strip_sid_markers`, `strip_line_suffix`).
`location_ref` is how both `review.md` and the comment spell a location.

`FindingIdentity` is what makes two findings the same one: built from a
finding's fields (`of_fields`), it owns the `DedupKey` merge deduplicates on and
the stable ID a sid marker carries. The stable ID hashes the path and the
body's first eighty characters, so an anchored finding keeps the sid its
rendered line hashed to before agents wrote JSON.

Agent output is not parsed here — agents write JSON (`review.artifacts`).

### review/ingest.py

One ingest boundary: an agent's JSON artifact becomes typed data, once.

Every agent output that becomes review state passes through `load_artifact`
where it enters: `json.loads`, then the strict schema (`core.strict`), then the
artifact's own `problems()` (`review.artifacts`). Ingest is strict. Invalid
JSON (named by line and column), a schema violation or a malformed entry (named
by JSON path) is an `IngestError`, never a silent repair. `ingest_artifact`
gives the agent one turn to fix a rejection and returns an `ArtifactOutcome`;
a second schema rejection is an agent failure, handled as failures already are.
A `check` is the run's context — what the artifact must answer that its own
fields cannot say. A second failed check still returns the artifact.

`review.md` is rendered from the record and never parsed back; nothing here
reads markdown.

### review/merge.py

What becomes of findings as the group reviews are folded into one document.

Two jobs over one vocabulary: merging the group reviews into a single
document, and giving each finding an identity that outlives the review
carrying it. They live together because they act on the same identity — the
path and description that decide whether two findings are duplicates are the
pair that hashes to a stable ID, and a stable ID is how a later reconciliation
recognises a finding a review restates.

Reading that identity off a finding's fields is `review.grammar`'s job, not
this module's: `FindingIdentity` answers both questions, so deduplication and
carry-forward cannot come to different conclusions about one record. Reading a
review is `review.document`'s job, checking findings against the tree is
`review.verify`'s, and the `Finding` every side holds is `review.types`' — a
consumer that only holds findings needs none of this. Deciding what became of
a finding the prior review reported is `review.reconcile`'s.

A `RecordFinding` already carries its fields. Deduplication walks those
records and drops a repeat by `FindingIdentity.dedup_key` within the same ID
prefix, so a duplicate is a record that never reaches the merged document
rather than a second copy of it.

Finding IDs (``M1``, ``S2``, ``N3``, ``I1``) are assigned mechanically and are
only meaningful inside the review that carries them. Agents write whatever IDs
they like; merging, deduplication, and evidence verification all remove
findings, and a final pass closes the gaps so each severity numbers from 1 with
no holes.

Only a finding on the record — a `RecordFinding` in `findings` — gets a number.
A mention of an ID inside a finding's body, summary, or other prose is a
reference, and references are rewritten through the same map, so a finding
that cites another one still cites the same one afterwards.

Every severity is renumbered over the whole set of sections rather than one
section at a time, because a reference need not sit in the section that
declares what it names. A Must-fix finding citing ``[S1]`` is renumbered by the
Should-fix map or by nothing at all; a pass confined to the Must-fix section
left that citation on whichever Should-fix finding later took the number.

Brackets are what make a reference unambiguous. A bare ``S3`` is also an object
store and a bare ``M1`` is also a laptop, so an unbracketed mention only counts
when a citing phrase introduces it — ``see S3``, ``duplicate of S3``, ``blocked
on S3``. Anything else is left as prose; ``_REFERENCE_CUES`` is the phrase list.

A reference to a finding that is no longer in the review becomes ``[removed]``.
Leaving the ID alone would be worse than useless: the number it names has since
been reassigned to a different finding, and a reader who follows it lands
somewhere unrelated with nothing to signal the misdirection. Deduplication is
the exception — a duplicate is merged rather than dropped, so references to it
move to the copy that survived.

Text that declares no findings of a given severity is left untouched, since
there is no map to rewrite through and every ID in it belongs to some other
document.

While the groups are still being merged the scope is one group, and there every
severity is answered for. A group numbers from ``[M1]`` independently of the
others and sees only its own files, so a reference can only mean the finding its
own group declared; one that names anything else becomes ``[removed]`` as the
group's IDs are shifted past the groups before it. Deferring that to the
merge-wide pass would misdirect it: group provenance is gone by then, and the
pooled map answers with whichever group happens to have declared that number.

### review/positions.py

Where a review's findings can be posted, given the PR's diff.

A finding whose path:line falls inside a diff hunk can be posted inline; one
outside every hunk is demoted to a file-level comment; one whose path is not
in the diff at all is skipped. `cli.review_positions` is the command over this;
`review.format.parse_diff_hunks` reads the diff.

### review/rebuild.py

Rebuild a review record from its group finding files.

Loads the `group-N.json` artifacts, merges their records, post-processes them
and writes a new review through the store. It is the recovery path when
synthesis drifted or the review file was corrupted; `cli.review_rebuild` is
the command over it. A group file that no longer loads is skipped with a
warning, because rebuilding exists to salvage. When none of them load, the
existing review is left untouched. A directory holding only the `group-N.md`
files of a run from before agents wrote JSON is refused by name.

### review/reconcile.py

Deciding what became of each finding the last review reported.

Given a prior review and this round's merged output, works out for every prior
finding whether it was fixed, still stands, was declined, or was passed over
with nobody accounting for it — and where that answer came from.

The merge that produces this round's output is `review.merge`'s; the identity
two findings are matched on is `review.grammar`'s. This module only decides.

A re-review ends with a `## Prior findings` ledger: one line per finding the
previous review reported, saying whether the change fixed it, left it open, or
declined it. The ledger is bookkeeping — it is stripped before the review is
published — and it is written by the agent that has just spent its attention
on the review itself, so it is the first thing to come up short.

Coming up short used to mean a line on stderr and nothing else. `reconcile`
replaces that with a disposition for every prior finding and a record of them
that outlives the run. A finding the ledger passes over is not automatically
unaccounted for: whether the file it names is still in the tree, and whether
the code it quotes is still in that file, are questions the worktree answers
without asking an agent anything. Only what neither the review nor the tree
settles is reported as undecided, and every record says which of the two
settled it, so an inference is never read back as a statement.

Reporting is not the only outcome. `passed_over` asks the same question one
phase early, against the merged group findings, and hands back the findings
neither the groups nor the tree settled — while there is still an agent that
can decide them, rather than after the document is written and the only thing
left to do is warn.

The record is a sidecar in the review directory rather than a section of the
review. Reconciliation walks the prior round's record, so a reconciliation
written into the review would come back to the next round looking like a
fresh set of prior findings.

The ledger this module reads is not the only account of what became of a
prior finding. Every finding posted inline opened a review thread,
independent of that ledger, and what the author did with that thread is the
other one — `review.reply_threads` reads it.

### review/record.py

The review record — `review.json`, the one source of truth for a review.

A review used to be a markdown file that agents wrote and a dozen code paths
edited in place. It is now this frozen tree, written atomically beside
`meta.json`; `review.md` is rendered from it by `review.render` and never read
back. Header facts — SHAs, mode, status, dates, generator — are `meta.json`'s
(`ReviewMeta`); this record holds what the review *says*.

Each finding carries its `Disposition`, which replaces the four partial ledgers
that used to disagree: the checkbox, the `*(declined — …)*` and `*(skipped — …)*`
annotations, and `ReviewMeta.open_findings`. `view()` hands the read API the
`review.types.Finding` it always handed out, so readers did not change.

`extra` and `severity_sections` still carry markdown an agent wrote — the
Review gaps section and carried-forward notes — and `ledger` is the agent's
`prior_findings`; all three are live, not transitional. A record written at
schema 1, before agents wrote JSON, is upgraded on load (`_upgrade_v1`)
rather than declared stale, keeping the stable IDs its posted comments carry.

### review/render.py

Rendering a review record — `review.md` and the PR comment body.

### review/reply_threads.py

What the author did with the threads the prior review's findings opened.

Every finding posted inline opened a review thread, and what the author did
with that thread — answered it, argued with it, resolved it — is an account of
the finding independent of the `## Prior findings` ledger `review.reconcile`
reads. `fetch_reply_threads` classifies each thread into a `ReplyState` and
matches it back to the finding its root comment declared, so a re-review can
read the thread's account of a finding beside the ledger's. That match is a
`ThreadFinding` carrying both of the names a posted comment gives a finding,
because the visible one is the record ID, which restarts each round, and
only the stable ID survives to the next.

Only a thread whose first comment is the reviewing bot's own counts. A thread
the author opened is a comment on the PR rather than a reply to a finding, and
there is no finding for it to be an account of.

Fetching is `pr.comments`'s; what a re-review is shown of the result is
`review.prompt_sections`' and `review.prompt_prior`'s.

### review/static_types.py

What the static checkers found, as data the review record stores.

`StaticViolation` is one finding of a checker and `CheckerResult` is one
checker's whole answer. Both are frozen and serialisable, because the review
record holds them: the `## Static Analysis` section is rendered from them
(`review.static_analysis.format_static_analysis`) and the fix pass writes what
it did about each onto the violation's own `disposition`, the same vocabulary a
finding carries.

This module is a leaf: it imports only `review.types`, so `review.record` can
hold the types without closing the cycle `review.static_analysis` would make
through `review.document`. `review.static_analysis` re-exports both names.

### review/summary.py

The machine-readable summary of a finished review, and its human rendering.

`review` prints a `REVIEW_SUMMARY:{json}` line that `pr` and the review
listing parse back, so this is the one place the summary's shape is decided.
It is the only reader that needs both halves of a review at once — the findings
document (counts, verdict) and the pipeline state (status, failure detail) —
which is why it sits above both rather than inside either.

The emitted shape is `ReviewSummaryReport`. In-process readers take the
dataclass; the dict exists only at the `json.dumps` call in `json_summary`.
The human renderer prints the same type.

### review/types.py

The review subsystem's vocabulary: the nouns, with no behaviour around them.

A severity, a disposition, a finding, a review's attribution, and the job a run
threads through every phase. Everything here is a type or a constant that names
one — the modules above hold the code that parses, renders, merges and runs.

The split is about fan-in. `Finding` had 14 consumers and lived beside evidence
verification and document surgery, so wanting the dataclass meant importing all
of it; `ReviewJob` lived beside git collection and budget fitting, so every
phase that takes a job took those too. Naming the vocabulary separately is what
lets a consumer depend on what a review *is* without depending on what the
review pipeline *does*.

Nothing in the review layer is imported here, and nothing should be: this is the
layer everything else in it sits on. The heavier imports — `agent.types`,
`gh.types`, `serde`, `workbench_config` and `pr.state.now_iso` — are all below
the review layer; `ReviewMeta` reaches for `serde` and `ReviewJob` for `gh.types`
and the rest.

### review/verify.py

What a review claims, checked against the tree it claims it about.

`post_process_record` is that check as a whole pass: a caller hands it a
finished review record and gets back what verification did to it. Evidence
checking and the reconciliation are steps of that pass rather than a menu —
run in another order they leave a review whose prose describes findings by
IDs it no longer uses — so they are private and the pass is what callers
reach for.

Two gates run over a finished review and both take findings out of view:
evidence verification drops them, the disprove gate marks them `FALSIFIED`.

Evidence verification is mechanical. Every must-fix and should-fix finding
quotes the code it is about; that quote is checked against the file on disk,
and a finding whose evidence is not there is dropped. Roughly a quarter of
reviews lose at least one finding this way. The comparison is a substring test
over two sides normalized the same way — comments stripped, indentation and
blank lines collapsed — because a reviewer annotates a quote with lines the
file does not carry, and stripping only the quote leaves the file holding text
the quote no longer has, which makes a verbatim quote fail to match itself.

The disprove gate is adversarial. Each must-fix and should-fix finding is
challenged by an agent, and one that cannot survive the challenge is marked
`FALSIFIED` on the record — kept, never rendered. The agent writes a
`DisproveArtifact`; `apply_disprove` reads those verdicts onto the record.
Whether the gate runs at all is `review.phases`'.

The synthesis agent wrote the Summary before either gate ran, so it can
describe findings that are no longer visible. Regenerating it would cost the
agent's qualitative assessment, which is the part of a review a reader cannot
reconstruct from counts. So the prose stays and the review says what left it:

* A blockquote at the end of the Summary names each dropped finding by
  severity and path — not by ID, since renumbering has already reassigned
  those — and why it was dropped.

The note is idempotent — a review that already carries it is left alone, so
re-running post-processing does not stack notes. A finding's evidence is the
code on the record, and the file it is checked against is `path` — resolved
with the poster's `review.format.resolve_path`
against the files the diff changed first, as the poster does, and the tracked
tree only when the diff has no match — so a finding is not placed against one
file and verified against another. A finding with no path names no file, and
is not checked.

## Publishing

Everything that leaves the machine — review comments, replies, summaries, tracking issues — and the draft gate they all pass through first.

### core/publishing.py

The gate every outward-facing write passes through.

A PR reply, a summary comment, a tracking issue — each one is visible to other
people the moment it lands, and a wrong one has to be retracted in front of the
reviewer. So the default is to draft: callers print what they would have sent and
report failure, and nothing leaves the machine until the entrypoint opts in.

`run` owns this for one invocation. Modules that write externally
(`pr.comments`, `review.issue`) ask here rather than carrying their own switch.
Nested `run` calls save and restore, so an inner command cannot inherit an
outer gate it did not open, and cannot close one it did not own.

`pr fix` runs a review, a CI pass and a describe pass in one process, so the
dispatch seam wraps each handler in `scope()` and whatever that handler opened
closes again on the way out — what one pass was told to publish is not an
authorisation for the next.

A hold overrides it. Some things a run learns mid-way — an unanswered question
about whether the work should exist at all — mean nothing more should leave the
machine, whatever the entrypoint was told. `hold` closes the gate for the rest
of that run, so the two only ever compose in the safe direction at both scopes.
The next `run` starts clean: both the flag and the hold reset, or a hold would
outrank a `--post` nobody in that invocation asked to refuse.

What that means at the CLI: `--post` is the gate, not a phase. The phase flags
(`--triage`, `--fix`, `--finish`, `--reply`, `--settle`) choose which work the
run does; `--post` decides whether that work leaves the machine. Every phase
drafts to stderr and publishes nothing without it, so `--post` neither implies
a phase nor is implied by one. `--finish --post` is therefore not saying the
same thing twice. The same `--post` gates `pr review` and `--reply`; it is one
switch for the whole process, not a `comments` flag.

`pr comments` writes nothing outward unless you pass `--post`. Replies, the fix
summary, thread resolutions, deferral tracking issues, the PR description, and
the push are all printed to stderr as drafts instead, prefixed `DRAFT (not
published)`. Code fixes and the commit are unaffected: they are local and
undoable, and they are what makes the work reviewable at all. The gate covers
what leaves the machine. A held push prints the command that would send it —
`git.land` owns the commit (ungated) and the push (gated), and
`push.resume_command` renders the one thing to run.

`pr ci --fix` and `pr review --fix` answer to the same flag and mean the same
thing by it. Both commit what their agent fixed and both draft the push without
it, so `--post` reads as "publish what this run produces" wherever it appears
next to a fix pass — as against `pr review --post` on its own, which publishes
the review already on disk. The review fix pass runs inside
`review-orchestrate`, which is reached before any posting decision would
otherwise be made, so `review` forwards the flag to it rather than
opening a gate the pass would never see. That forwarding predates in-process
dispatch and survives it: the flag is how the pass learns, and `scope()` is
what keeps the answer from outliving the run.

`pr ci --fix`'s rebase-if-behind is in-process too (`rebase.ci_fix.rebase_if_behind`),
so this run's gate is the one the rebase's push asks. A draft run rebases locally
and drafts the force-push.

A hand-written `pr comments --reply <id> --body-file <path>` is no exception: it
drafts the body and reports the draft, and only `--post` sends it.

Some comments are answered by rewriting the PR description rather than the code.
That is a GitHub write like any other, so the fix agent does not make it: it is
barred from running `gh` at all, and instead writes the replacement description
to `pr-description.md` in the pass's artifact directory. The fix pass sends it
through the same gated client the replies use, which means a run without
`--post` records the intended edit and performs none. The undelivered
description is owed in `pr status` alongside the replies
(`⚠ closeout owed: PR description`) and `--finish --post` delivers it.

The default is draft because a review reply is public the moment it lands: an
incorrect claim has to be retracted in front of the reviewer, and a wrong
deferral issue has to be closed. Reading the drafts first costs one command:

```bash
pr comments --fix              # triage, fix, commit — drafts the push and replies
pr comments --finish --post    # publish once the drafts read correctly
```

A draft run leaves state untouched, so nothing is recorded as posted and a later
`--post` run picks up the same queue.

Filing the deferral tracking issue is the one thing `--post` may stop to ask
about. Nothing assumes a tracker: if `issues.provider` is unset for the
repo, a `--post` run asks where the repo files issues, then whether to record
the answer for this repo or for all of them. A repo-scoped answer is written to
`.workbench.yml` at the repo root — commit it and nobody is asked again. A
machine-wide answer goes to `config.yml` under the config root.

The question is only ever asked when it can be answered and the answer would
matter. A draft run does not ask, because it files nothing either way. A run
with no terminal at all — CI, or anything else detached from one — reports the
key to set instead of asking. A piped stdin is not that: the question goes to
the terminal the command was started from, so a `--post` run piped into `tee`
still asks. Either way an unanswered question files nothing: no tracking issue
is created and the deferral replies that would link to it are not sent, rather
than an issue being filed to a tracker nobody named.

### gh/pr_data.py

The consolidated read of a PR — one GraphQL query, and the `PRData` it fills.

Reviews, review threads, issue comments, commits and the PR's own refs come back
in a single call, so a review that needs all of them pays for one round trip.
The connections that can outgrow a page are finished off by the drains in
`gh.pr_pages`, which also owns the page sizes the query interpolates.
`pr_context_from_data` reads the conversation back out of a `PRData` for a
caller that already holds one.

The single-call REST reads are `gh.pr_reads`; the transport is `gh.client`.

### gh/pr_pages.py

The paginated connections of a PR: page sizes, the queries that page, the drains.

GitHub caps every `first:` at 100, so a connection that can outgrow one page is
walked to exhaustion here or reported as short — never returned short and
silent. Each page size below is justified by the walk that pays for it, which
is why they live beside the walks rather than beside the queries that
interpolate them.

The consolidated one-call read of a PR is `gh.pr_data`, which hands its first
pages to the drains here. The single-call REST reads are `gh.pr_reads`. The
transport — running gh, timeouts, the rate-limit ladder — is `gh.client`.

### gh/pr_reads.py

The review system's single-call reads of a PR.

The PR's own metadata, its surrounding conversation, its refs, the diff, the
pending-review check. Used by the pipeline before any
agent runs, and by review.posting after. Each accepts the consolidated
`gh.pr_data.PRData` where it has one and answers from it without a call.

The consolidated query itself is `gh.pr_data`; the paginated connections and
their page sizes are `gh.pr_pages`.

The transport is not here. ``gh.client`` owns running gh, the timeout tiers and
the rate-limit ladder; this module owns what the review system asks for and how
it reads the answer. Nothing here decides how a call is made, so a change to
retry or to a bound is made once, in the client, for every caller.

Nor is the worktree. A branch with no PR behind it is described from local git
by `review.collect.fetch_branch_metadata`, which reaches the same `PRMetadata`
this fetches — every read here goes to GitHub.

### gh/run_reads.py

What GitHub says about a workflow run, before anything interprets it.

Every read here returns the payload `gh` handed back — a run dict, a list of
annotation dicts, log text — with no failure classification and no `RunState`.
Turning those into something a fix pass can act on belongs to `pr.ci_annotations`
and `pr.ci_runs`, which sit a layer up and call through here for their inputs.

The transport is not here either: `gh.client` owns running gh, its timeout tiers
and its rate-limit ladder. This module owns which questions CI asks about a run
and nothing about how the asking is done, the same division `gh.pr_reads` keeps
for a PR.

`SKIP_CONCLUSIONS` and `FAILURE_CONCLUSIONS` live here because they are the
vocabulary of the payload rather than of any one reading of it — both layer-4
modules classify against the same words, and a run GitHub calls `stale` is a
failure to each of them or to neither.

### gh/types.py

What a GitHub PR read returns: the PR's own metadata, and its conversation.

Below the `gh`-layer module that fetches both, so the shapes a read answers
with sit at or beneath the layer that answers. `review.collect` builds
the same `PRMetadata` from local git for a branch with no PR behind it, which is
why the type is not spelled in terms of the API's field names.

### pr/attribution.py

Which commit carries one review thread's change, and how firmly.

Every reviewer-facing surface asks this — the summary row, the thread reply, and
the blob permalink under it — and four mechanisms used to answer it
independently, each written for the caller that noticed first. Three of them
were wrong for some caller. The one answer lives here, and the callers decide
how to *render* an entry with no citation rather than inventing one.

The distinction the module exists to keep is between a fact about the branch and
a fact about a row. "Commits landed outside the pass" is the first; "which
commit carries this thread" is the second, and the second may not be inferred
from the first. Stamping every row with whatever is at HEAD names a commit
picked for having no relationship to the row.

:class:`AddressingHistory` is the per-row evidence that makes an honest answer
possible: the newest commit to touch the one line a thread is anchored to, dated
against when the reviewer opened it. That date decides whether a satisfied
thread reads as in-response; already-addressed rows never cite the SHA itself.
Fixed rows still may, via :meth:`AddressingHistory.cited_commit`. It is a memo
because `git log -L` costs a process per location and every surface asks about
the same threads.

### pr/branch_sync.py

Push the branch ``pr create`` is about to open a PR from.

Replaces the bash ``push_branch`` that ``lib/ai/pr.sh`` once carried: a
missing remote ref is a first push with ``--set-upstream``, an existing
tracking ref is compared to HEAD, and behind / diverged refuse rather than
overwrite. The push itself is
``git.push.push(gated=False)`` — running ``pr create`` is the publish
decision, and the owner in ``git.push`` is what confirms the remote moved.

The new-branch probe is ``git ls-remote <remote> refs/heads/<branch>`` with
the full ref (D8): a remote ``feat/auth`` must not make a local ``feat`` look
already published. A push whose status is ``UNVERIFIED`` is a warning, not a
failure to open the PR (D9).

A git read that fails — an unreachable remote, a fetch that broke, a
``rev-parse`` that cannot resolve — is ``FAILED`` naming the command, never
read as "absent" or "equal". The bash version let each of those fall
through to a push or to "up to date".

### pr/ci_annotations.py

What a failed CI job was actually complaining about, as `FailureItem`s.

GitHub's own account of a failure is an annotation, and an annotation is often
useless: "Process completed with exit code 1" pinned to a line of the workflow
file. This module is the ladder down from that — annotations first, then the
job's logs, then the test-results artifact — stopping at the first source that
says something a fix pass could act on. `fetch_job_failure` is the whole ladder
for one job and is the only thing outside here that needs calling.

Classifying the text once it has been found belongs to `pr.ci_failures`, and
getting it belongs to `gh.run_reads`. What is here is the decision of which
source to believe.

### pr/ci_report.py

What a reader is told about a CI run — the JSON on stdout, the dashboard on stderr.

`pr.ci_runs` says what a run is; this module says how it is reported. A person
reads the dashboard, and a skill or a fix pass reads `CIReport`, whose fields
are the published shape of `ci-check`'s stdout — adding one adds a key every
consumer sees, and dropping one takes a key away from all of them.

A `--wait` run reports the same run twice, once while it is still going and
once when it is done, so `completed` and `total` are present on that path and
absent on the single-shot one rather than being reported as zero.

### pr/ci_runs.py

One `RunState` out of however many workflow runs a commit set off.

GitHub reports a push as several independent runs, each with its own id,
conclusion and job list, and nothing downstream of here wants to know that: a
branch is passing or it is not. `merge_runs` folds them into one payload and
`parse_run` turns that into the `RunState` the report, the dashboard and the fix
pass all read.

Deciding what a failed job was complaining about is `pr.ci_annotations`'s job,
called from here once per failed job and in parallel.

### pr/ci_wait.py

Polling a run that is still going, and reporting failures as they land.

`--wait` exists so a fix pass can start on the first failure rather than on the
last one: the loop below emits a partial report the moment a job fails, and
keeps going until every job has finished or the caller's timeout runs out.
What it hands back is the last poll's merged payload, which the caller turns
into the same report a single-shot run produces.

### pr/close_refs.py

The `--closes` contract: validate, stage, and append closing references.

A GitHub issue number (`941` or `#941`) closes anywhere. A tracker key
(`ENG-123`) only auto-closes where `issues.provider` is Linear, so it is
refused anywhere else rather than becoming a dead link in a published body.

Appended rather than prepended because a templated body's section headers are
a contract — content above the first heading, or injected into a section the
AI wrote, is content the template did not ask for. GitHub honours a closing
keyword anywhere in the body, so the end costs nothing, and re-running over a
body that already links is then a no-op.

### pr/comments.py

PR comments lifecycle tracking.

Handles thread lifecycle state computation and GitHub data fetching for the
pr-threads skill. The ledger those threads are recorded in, and the file it
lives in, belong to `pr.comments_state`.

A thread's lifecycle state is what decides whether the run may report itself
done. `--post` is a request, not a guarantee: if triage routes any thread to
`needs_human` — contested, conflicting, a question, or needs discussion —
the fix pass *holds* publishing for the rest of the process, and the
hold outranks `--post`. Nothing reopens it (see `publishing`). The
published summary does not name that outcome as a table status.

The fixes still get applied and still get committed. What waits is everything
that asserts the work is done: the push, the `Fixed in <sha>` replies, the
thread resolutions, and the summary. The commit sits locally with status
`push_held`, and `--finish --post` is what sends it:

```bash
pr comments --fix --post   # commits; holds the push, one thread is contested
# read the thread, answer the reviewer
pr comments --finish --post   # pushes, then drains the replies and the summary
```

Until that second command runs, the queue sits in state and the PR shows
nothing — an undelivered summary is indistinguishable from a run that had
nothing to say. `pr status` names it (`⚠ closeout owed: summary + 15 replies`)
and counts it as a merge blocker, so the hold survives the session that created
it.

This exists because threads are triaged independently. A reviewer saying "the
root cause you describe does not exist" removes that one thread from the
fixable set and leaves the pass free to fix, push, and report success on
everything else — 8 individually-real fixes pushed to a branch that had already
been superseded.

The halt is deliberately blunt: any open thread, not just a premise-invalidating
one. Telling those apart is the hard classification problem, and the cost of
being wrong is asymmetric — a needless hold costs one extra command, while a
missed one costs a pushed commit and a reply claiming work is done. Running
`--fix` and `--finish` in the same invocation does not defeat it: the discussion
is still open at both points, so the hold applies to both. Combining them works
and closes out that run's deferred set only once each handed-back thread has an
answer on GitHub — `--finish` refuses the summary until then. The discussion is
supposed to happen in between. `--finish` is a second invocation on purpose.

`--fix` triages threads, applies mechanical fixes, and resolves the verified
ones. It withholds the summary comment whenever threads need human input,
because the summary is meant to describe a finished conversation. `--finish`
closes out what `--fix` held back: replies on threads whose commit had not yet
been pushed, a tracking issue for the threads named by `--track`, and the
summary comment. See `review.closeout` and `review.deferred_issue`.

An edited comment is read again. A comment an earlier triage already read is
dropped from triage decomposition. It is recorded only once that triage
succeeded, so a failed triage leaves it to the next run, and it is keyed on the
comment id *and* the time its body was last edited: an edit keeps the id and
does not move the comment, so a reviewer who rewrites a comment to add a demand
would otherwise have it silently discarded as already handled. The stamp is
GitHub's `lastEditedAt`, null until the first edit. The issue-comment REST path
has no such field and reconstructs it from `updated_at`, collapsing
`updated_at == created_at` to the same empty stamp so the two fetch paths agree
about an untouched comment. `fetch_review_body_comments` takes `PRData` as
required: the reviews REST payload carries no edit stamp at all, and a path
that silently degrades a correctness check is gone rather than kept as a
fallback. A state file written before the stamps existed reads as "nothing
seen" and re-reports one round's comments — a false unseen is noise once, a
false seen loses a reviewer's words for good. The same edit reopens a *thread*:
`_rewritten_since_my_reply` turns an `addressed` thread into `ambiguous` when
anyone other than us rewrote after our last word, compared against the time we
last spoke (our own later edit does not reopen; a resolved thread stays
resolved).

### pr/create.py

Open a pull request for the current branch — what ``pr create`` does.

Ports the go-task create flow that lived in ``lib/ai/pr.sh``: preflight
(an already-open PR, default-branch and base refusals, no commits ahead of
the base (D7), the ``--closes`` contract), the self-review gate, the
publishing token, the nesting gate, the branch push, content generation and
``gh pr create``. ``--dry-run`` still runs preflight and the self-review
gate (advisory when HEAD is uncovered); it then generates content and
prints it. It runs no nesting gate, pushes nothing and never reaches
``gh``. ``--no-verify`` skips the pre-push hook, not the self-review gate.

The gate compares the worktree HEAD to the self-review's ``covered_sha``,
else its ``head_sha`` (``review.document.covers``), in the review file
``review.paths.self_review_file_path`` names. ``--skip-review "<reason>"``
proceeds when there is no self-review yet, when one already covers HEAD, or
when a review exists but does not cover HEAD and this repo's owner is not in
``review.once_except`` (default ``usemaximum``). It refuses a stale review
only for those excepted owners. The reason must be non-empty and is
recorded on the trail as the ``self_review_gate`` decision (``otto-log
query --script pr --event-type decision``).

The order is the contract. Every refusal that costs nothing comes first
(preflight, then the self-review gate), the nesting gate comes before
anything leaves the machine, and the push comes before the AI call so a
refused push never pays for one. The queue follows that order: the command
holds a light ticket, the push waits for a heavy slot and the AI call for an
agent slot, each only while it runs, so a push stuck behind a heavy holder
occupies no agent slot. A generation failure after that push
still opens the PR with commit-derived title and body; ``--dry-run`` has
not pushed, so the same failure still exits 1. ``--base`` is always
passed to ``gh`` (D5): the base the gate and the content measured is the
base the PR targets.

Progress and ✗ lines go to stderr, like ``pr.branch_sync``'s; stdout carries
only the answer — the PR URL, or the dry-run preview — so a caller can capture
it.

### pr/create_content.py

Generate a new PR's title and body.

Resolves the repo template, gathers branch facts, and either fills from
overrides, the single commit, or an AI call on ``Phase.CREATE``. Marker
extraction is the only parse of the model answer — nothing outside
``<<<TITLE>>>`` / ``<<<DESCRIPTION>>>`` is kept. ``fallback_content``
builds the same fields from the branch with no AI call. A generated Test plan or
Testing section does not claim tests this process did not observe: those
bodies are rewritten to ``Not run this session.`` Operator ``--body`` is
left as passed in.

### pr/gh_token.py

GitHub token resolution for the commands that publish a PR.

One owner for the per-org PAT routing the ``pr`` commands use, kept apart
from the interactive ``gh`` login. Resolution order,
first match wins:

1. ``GH_TOKEN`` in ``<repo>/.workbench/github.env`` — a per-repo pin
   (legacy: ``<repo>/.taskfile/taskfile.env``)
2. ``GH_TOKEN__<ORG>`` in ``$WORKBENCH_CONFIG_DIR/github.env``, ORG from ``origin``
   (legacy: ``~/.config/task/taskfile.env``)
3. ``GH_TOKEN`` in ``$WORKBENCH_CONFIG_DIR/github.env`` (then the legacy file)
4. a non-empty ``GH_TOKEN`` already in the environment (CI, ``~/.env.local``)

An empty value (``GH_TOKEN=`` with nothing after) is treated as unset in every
file tier, matching the environment. Tiers 2 and 3 always read the global file.
A local file that pins nothing does not disable org routing.

Org and host come from ``pr.target.repo_identity_from_origin`` — the remote
parser every other ``pr`` command keys on — so every remote spelling git
accepts routes the same way, and a GitHub Enterprise remote links its own PAT
page in the failure guidance.

Run as a script, the token is the only thing on stdout and the guidance goes to
stderr, so a failure can never be captured into ``GH_TOKEN``.

### pr/owed_feedback.py

What a PR is owed an answer for — the one definition `pr comments`, `pr batch`
and standup share.

Owed feedback is three things: review threads triage would still classify
(not RESOLVED or ADDRESSED, and nobody has settled); visible review bodies from
someone else that carry text and are neither pending, dismissed, nor minimized
(`PRData.review_body_comments`); and PR comments from someone else excluding
non-reviewing bots (`PRData.non_self_issue_comments`, which keeps comments from
bots that submitted a visible review on this PR). Passing
``include_bot_threads=False`` drops bot-only feedback across all
three kinds. The two top-level kinds are then filtered through the seen record
a successful triage writes (`CommentsSummary.seen_*`), keyed on comment id
*and* edit stamp, once any items triage decomposed from them are settled and
their summary is published. A review body is also answered when GitHub shows it
so (`answered_review_body_ids`):
a reply the viewer published, or a later approval from the same reviewer — read
off the PR itself, so another machine's answer counts.

`pr comments` flags what triage may skip with `mark_seen`; `pr batch` and
standup both call `comments_need` over a search node so they cannot disagree
with `pr comments` about what is owed. Both read seen-ness through `is_seen`,
so the planner cannot skip a review body that `pr comments` would decompose,
nor plan a step for one it would drop.

The default `comments_need` contract matches `pr comments` triage: locally
settled threads stay settled even when `replies_pending`, and seen top-level
comments stay seen even when `summary_deferred` or an item is unsettled.
`require_published=True` (standup) additionally treats unpublished closeout
and unsettled decomposed items as still owed.

### pr/permalinks.py

Links back to the code a review comment is about, pinned so they keep pointing.

`git-workflow/SKILL.md` § Replying to Review Comments makes a SHA-pinned permalink a
standing requirement for every reply: a branch-relative blob URL drifts as the
branch moves, so a claim posted to a reviewer stops resolving to the code it was
making a claim about. This is the implementation that gets it right, including
the part that is easy to leave out — a line number is a coordinate in one tree,
and pinning one to a tree it was not read in sends the reviewer to whatever code
inherited the number.

Two questions are answered here rather than one, because a citation is only as
good as both: *where does this link point*, and *is there anything there*.
:func:`evidence_is_real` is the second, and it sits beside the linkers rather
than beside triage because the thing it guards is the link.

### pr/published_record.py

What we published, recorded inside what we published.

The summary comment and our thread replies are read back on later rounds to
answer two questions: which row is which, and did a person rewrite what we
wrote. Local state cannot answer either — it is per target and per worktree,
and absent after `pr gc`, after a worktree is recreated, and for a round run on
another machine — so the published text is the only record there is.

Recovering those answers from the rendered prose is what this replaces. Every
row and every generated reply now carries an invisible HTML comment declaring
its identity and a digest of the exact text we wrote. Identity is read off the
marker rather than re-derived from cells a renderer is free to change, and
authorship is a digest comparison: any edit to the text a person can see,
anywhere in it, is a mismatch.

Every value a marker holds is hex, a `FixOutcome` value, a decimal review id,
or empty, so a marker can contain neither the `|` that would split its cell nor
the `-->` that would close it early.

A reply to a review body is the third record. GitHub has no reply API for a
review body, so the summary comment carries the answer as a block delimited by
an opening marker — the review's id and the digest of the block's text — and a
closing one. It is deliberately not the `pr-comments:generated` stamp a thread
reply carries: the two are read by different code and must never be mistaken
for each other.

What is not here: what a row's identity *is* (`summary_model.row_key_from_cells`)
and the reading of a comment written before markers existed
(`summary_scope.published_rows`, `thread_replies.is_generated_reply`).

### pr/published_tree.py

What of this worktree the remote does not yet hold.

Triage and the comments pass read the filesystem, so a verdict formed here can
cite code a reviewer cannot open. The remote tip and the unpublished path set
are the one answer those callers share: committed-but-unpushed paths, plus
whatever porcelain still shows dirty or untracked. A remote that cannot be
asked is not an empty set — it is everything unpublished, so a claim is
withheld rather than posted with a 404.

Layer 4: `git.client` and `git.push` only. The dirty-set reader in `fix.scope`
stays there; lifting it would pull a layer-5 helper under a layer that cannot
import `fix`.

### pr/self_review_gate.py

The verdict type and callable contract for whether a self-review covers HEAD.

`SelfReviewVerdict` is what a gate returns; `SelfReviewGate` is a callable
from a HEAD sha to that verdict. `pr create` takes the callable so this
layer never reads the review pipeline.

### pr/settle.py

Recording an operator's hand-settled review threads (`pr comments --settle`).

`--settle <id>` is how the operator tells the CLI what they did by hand where
nothing the tool can read was left behind. It is repeatable, and `--as` picks
which of the three terminal outcomes to record — `fixed` (the default),
`dismissed`, or `addressed` (`already_addressed` is the same outcome, kept so
existing invocations still parse). From there the thread is indistinguishable
from one the pass settled: `--finish` replies on it, resolves it, and gives it
a summary row attributed to the commit that carries the change.

`--as dismissed` requires `--reason <text>`, which becomes the body of the
reply; the other two outcomes render no reason and refuse the flag rather than
swallowing it. `--as fixed` and `--as addressed` cite a commit when
`--commit <sha>` names one; without it, nothing is inferred from line history.
The closeout still names HEAD on an addressed row that stored no SHA, because
the Action cell is a commit, not a verdict word. A `--commit` the remote does
not hold is an error rather than a dropped citation — a link to a commit still
sitting on the machine 404s for the reviewer it was written for.

Naming an id no fix pass recorded is an error listing the threads that are
waiting on a person, unless that id is still open on the PR — then it is
recorded from the PR rather than refused. Recording the outcome a thread
already carries is a no-op that says so; recording a different terminal outcome
replaces it. Recording is its own step: `--settle` publishes nothing and
refuses `--post` and every other phase flag alongside it (`cli.review_threads`).

Split out of `pr.settlement`, which keeps the shared outcome vocabulary and the
GitHub reconciliation half.

### pr/settlement.py

How a review thread ends when the fix pass is not what ended it.

Shared settlement vocabulary and GitHub reconciliation. Reconciliation asks
GitHub what became of the threads a snapshot still calls unsettled — a reply of
ours naming the verdict, a resolve button pressed by someone else — and
rewrites the rows GitHub contradicts. The grade of the evidence is the central
rule: a standing reply of ours names a verdict and supports FIXED, a resolve
button on its own settles the thread without saying anybody fixed anything and
supports only SETTLED_ELSEWHERE. Getting that wrong publishes a false claim
about someone's code.

The operator's manual `--settle` path lives in `pr.settle` and shares the
outcome sets and item formatters defined here. What is not in either module:
the summary that renders these endings, the replies that announce them, and the
argparse layer that spells `--settle`.

### pr/summary_model.py

What a summary round is made of: its rows' vocabulary, and its identity.

The value types the summary comment is built from, and the two questions that
have to be answered the same way on both sides of a round trip through GitHub:
what outcome an Action cell reports, and which row a rendered row *is*.

Identity lives here rather than in the renderer for the reason `core.markdown`
holds both halves of cell escaping. A row is rendered to markdown, published,
and re-read on the next round to recover what the summary already carried, so
the fresh row and the published one must key alike. Deriving the key from the
rendered cells is what makes that true: the file cell reflects
`permalinks.anchored_line`'s runtime decision rather than the entry's own line
number, and a summary containing a markdown link renders nested. A key built
from the typed entry disagrees with the published row in exactly those two
cases — see `row_key_from_cells`.

What is not here: how a cell is built (`pr.summary_row`), how the body around
the table is rendered (`pr.summary_render`), how a published body is read back
(`pr.summary_scope`), and which rows a round may leave to an earlier comment
(`pr.summary_rounds`).

### pr/summary_publish.py

Getting one round's summary onto the PR without shrinking the record.

The publish decision and the two paths that reach it: the fix pass posting at
the end of a round, and `--finish` re-rendering from state once a deferred
tracking issue exists. Both build the same body through `pr.summary_render` and
both come through `publish_summary`, which is where the record is protected —
a row the published comments hold and this render cannot account for is carried
forward rather than overwritten, and an Action cell a person rewrote is kept.

Whether to edit the existing comment or post a fresh one is decided here too,
because it changes what the round is allowed to leave out: an edit rewrites its
target wholesale, a fresh post replaces nothing. `pr.summary_rounds` does that
arithmetic; this hands it the decision.

A review cycle posts `Review Comments Addressed` comments as it goes. A round
nobody has spoken over since the last one edits that comment in place; a round a
reviewer has commented, reviewed, or replied below posts a new one, because an
edit notifies nobody. A comment covers its own round rather than the whole PR.
A thread quiet since the round that published it is left in that comment and
counted in a note. A footer links every earlier summary, so the newest comment
is the entry point to the whole record. Re-classification is read as an outcome,
not as cell text — one outcome has several wordings, so a round that only
re-words a cell changes nothing (`pr.summary_rounds`). A cell somebody rewrote
by hand states no outcome at all. An edit is the case that can destroy a row:
the comment is read before the edit and any row this run cannot account for is
carried forward verbatim, counted as `N carried over`, and logged. An edit never
drops a row it is the only comment holding.

### pr/summary_render.py

The summary comment's body: the table, its notes, and the sections under it.

One round of the fix pass, rendered as the comment a reviewer reads. The table
is built row by row from the round's buckets, and the counts above it are
derived from the rows that actually reached it rather than from the buckets —
a row left to an earlier comment is not counted here, or the header would
describe a table the reader cannot see.

What is not here: how one row's cells are built (`pr.summary_row`), what a row's
identity is (`summary_model.row_key_from_cells`), which rows this round may omit
(`pr.summary_rounds`), and how the finished body reaches GitHub
(`pr.summary_publish`).

The counts vocabulary is `pr.comments_fix`'s — `count_line` prints the same line
on the state dashboard, and a reword in one surface must not change the other.

### pr/summary_replies.py

Replies to review bodies, as the blocks the summary comment publishes.

GitHub has no reply API for a review body, and the summary comment is already
the surface reporting what became of the items cut out of one, so the answer
an operator gives with `pr comments --reply rb-<reviewId>` is published there:
one marked block per review, in a `### Replies to review comments` section
under the table. The marker format is `pr.published_record`'s. A review whose
cut items were dismissed with a reason gets a block too, one
`Dismissed: <finding> — <reason>` line per item under the reply (or alone), so
the argument against a finding reaches the reviewer who raised it.

Which blocks a round writes is decided the way rows are — from the markers on
the published comments, through `summary_rounds.RoundScope.covers_reply` — and
never from a local "published in" record, because local state cannot know what
a reader has seen. A block on the comment being edited that this round must not
write is kept verbatim: a person edited it, or another checkout wrote it.

What is not here: the marker itself (`pr.published_record`), the scope
arithmetic (`pr.summary_rounds`), and where the section sits in the body
(`pr.summary_render`).

### pr/summary_rounds.py

Which already-published rows a round's summary may leave to an earlier one.

A cycle used to keep one comment and restate every thread it had ever covered,
so the newest summary was always the complete one — and unreadable past a
handful of threads, re-notifying every reviewer with mostly stale rows. A round
now describes itself and links back through the footer chain.

Leaving a row out is only safe while the record still holds it somewhere, so
this module is the arithmetic of that safety: what every summary comment on the
PR holds, what the comment being edited alone holds, what each row last reported,
and when a reviewer last spoke on the surface behind it.

What is not here: reading rows out of a body (`pr.summary_scope`), and deciding
whether to edit or post fresh (`pr.summary_publish`) — this is handed that
decision because it changes what the round may omit.

### pr/summary_row.py

One row of the summary table: its cells, and the Action cell that grades it.

A row is built as cells and rendered from them, in two steps rather than one.
The cells are what the row's identity is derived from — see
`summary_model.row_key_from_cells` — so a caller that needs both takes the
cells once and gets a row and a key that cannot disagree. Rendering straight to
markdown and reading the key back out of it is what this shape replaces.

The Action cell is the graded half of the row. Which cell a thread earns is
decided here; what the cell *says* belongs to `summary_model.ActionCell`, which
is the one declaration the builders below write and the parse side reads back
out of the published comment. A builder names a member or calls one of its two
formatters, and never spells a wording of its own — a wording with no member
behind it reads as hand-written, and freezes its row at whatever the published
comment already said.

### pr/summary_scope.py

Reading a published summary back: which rows it holds, and which are a person's.

The summary comment is one comment edited across a review cycle, and the
replacement body is built entirely from local state — which is per-target and
per-worktree, and routinely absent for a round the comment already covers.
Treating state as authoritative would silently delete rounds nobody can recover,
so the published comment is read as the record it is and anything this render
cannot account for is kept verbatim.

That reading is this module. `published_rows` turns a body into typed rows,
and every other reader goes through it: which rows a fresh render did not
reproduce, and which a person edited and must not be overwritten.

A body this code wrote declares each row's identity and digest in a marker
(`pr.published_record`), so those rows are read, not re-derived. A body written
before the marker is read the old way, from its cells, and that path is
confined to `_legacy_row`.

What is not here: what a row's identity *is* (`summary_model.row_key_from_cells`
owns that, and both this path and the freshly-rendered one go through it), and
which rows a round may leave to an earlier comment (`pr.summary_rounds`).

### pr/thread_context.py

The code and history a reviewer's comment has to be read against.

A review thread is a claim about a line, and neither triage nor a fix agent can
judge one from the comment alone. Four readings answer that, and they are here
together because they are the same subject — what the branch looks like around
the thread — asked at two granularities:

- :func:`code_context_for_thread` for one location, and
  :func:`gather_code_context` for a whole triage round
- :func:`diff_context_for_file` for what the PR changed there
- :func:`branch_commit_log` for what earlier rounds already did

The last one is not incidental. Triage reads code at current HEAD, which already
contains fixes made in earlier rounds of the same cycle, so without the log it
cannot tell a suggestion that was acted on from one that never applied — and it
defaults to calling the reviewer wrong.

### pr/thread_models.py

Typed domain objects for PR review thread processing.

Persistence-oriented structures live in pr.domains and pr.comments_fix;
these model the runtime pipeline: triage, classification, tracking, and
fix-pass results.

### pr/thread_replies.py

Our standing reply on a review thread, and whether we may still write it.

One reply per thread, replaced in place each round rather than appended to — a
thread accumulating a comment per round is unreadable, and the newest verdict is
the only one that is true. :func:`upsert_thread_reply` is that replacement.

The constraint the module is built around is that a human may have rewritten
what we wrote. `--fix` re-drains every fixed thread on later rounds, so without
a check the three-line template would overwrite reasoning somebody typed, with
no undo but the edit history. :func:`is_generated_reply` compares the reply
against the digest its marker recorded rather than tracking a round number,
because the round a reply was written in says nothing about whether it is still
ours.

Five builders sit on one driver. They look alike and are not: each reads a
different field, links through a different permalink helper with a different
fallback, and words its log line differently. The differences are load-bearing
and are named where they occur.

The hand-written reply (`run_reply`, at the foot of this module) goes through
the same upsert as all five. It used to post straight to the REST endpoint with
no dedup on that path at all, which is how one thread ends up carrying three of
our comments that contradict each other — so the one-per-thread rule is the
module's, not the fix pass's.

Every reply — generated by `--fix`/`--finish` or hand-written via `--reply` —
edits our standing reply in place while that reply is still the last comment on
the thread (`our_last_reply_id`), and posts a new one only once a reviewer has
answered. Editing under a reviewer's reply would rewrite the text they were
responding to; leaving a second comment when nobody has answered leaves them
holding two of our positions. Whether the thread is resolved makes no difference:
`--finish --post` resolves the threads it answers, and the reply it left there is
still the one to revise. A reply that no longer reads as one of ours was rewritten
by hand (`has_hand_written_reply`), and the thread is then left alone for the
life of the PR — a reviewer answering does not retire that. Use `--reply <id>
--body-file <path> --post` to replace a hand-written reply on purpose.

`--reply` accepts a thread node ID, any comment `databaseId` in the thread, or a
`...#discussion_r<id>` URL (`find_reply_target`), and warns when the body carries
no `blob/<sha>/` permalink. Pass `-` as the path to read the body from stdin.
Like every other write here it needs `--post`; without it the body is printed
under `DRAFT (not published)` and nothing is sent.

### pr/triage.py

One round of thread triage: ask the model, then refuse what it cannot back.

The pass that decides what each review thread is — a suggestion, a question, an
approval — and, for a suggestion, whether the code already does what it asks.
Two of those verdicts are posted back to the reviewer as a claim about their
code, so this module's second half exists to stop an unsupported one going out:
:func:`downgrade_unsupported_verdicts` demotes any `already_addressed` or
`invalid` whose cited line is not in the tree, because a claim with a link to
nothing is worse than no claim. :func:`downgrade_unpublished_verdicts` demotes
the same two when any path in the worktree is not on the remote, because a
claim the reviewer cannot open is the same failure with a 404 instead of a
missing line.

The prompt is `pr.triage_prompt`; the code and history it reads are
`pr.thread_context`. What is here is the round — invoke, parse, assign ids,
verify, record.

### pr/triage_prompt.py

The prompt that asks a model to triage a round of review threads.

The second-largest prompt in the repo, and the only large one that was not in a
module of its own — `review/prompt.py` and `review/prompt_sections.py` are the
precedent. Nothing about it is CLI-specific: it takes the threads, the code
around them, the branch log and any undecomposed top-level comments, and returns
a string.

Two things in it are load-bearing and easy to lose in an edit. The verdict
definitions draw the line between `already_addressed` and `invalid` — the code
context is the working tree, so a suggestion that looks satisfied is usually one an
earlier round of this same review already acted on, and calling that `invalid`
tells the reviewer they were wrong when they were agreed with. Uncommitted or
unpushed edits are not what the reviewer can see, so they are not grounds for
`already_addressed`. And every verdict posted back to a reviewer must cite a
line: a claim about their code with nothing to point at is not a claim, which is
why `evidence_file` is required for exactly the two verdicts that are posted
outward.

### pr/triage_round.py

What triage decided, and the holds that decision places.

`pr.triage` asks the model and refuses what it cannot back. This is the other
half of the same round: sorting those verdicts into the four dispositions the
fix pass routes on, placing the publishing holds they call for, and carrying
the result as one value.

The two are separate modules because they are separate phases. The model can be
asked once and its answer disposed of twice — a triage-only run stops after
`pr.triage`, and only `--fix` reaches here — and the prompt half has no business
knowing about publishing holds.

**The holds are why `TriagedRound` has a constructor rather than being built by
its caller.** `publishing.hold()` flips `publishing.enabled()`, and the fix
pass reads that flag afterwards to decide whether the replies it rendered are
still owed. The two used to be kept in order by sitting near each other in one
function; here the ordering is the type's, since there is no `TriagedRound` that
predates its own holds.

### review/closeout.py

What `--finish` owes the PR after the fix pass has run.

The fix pass stops at the point a person has to read something. It holds the
push while a thread is still being discussed, queues the replies it drafted but
could not send, and defers the summary until the needs-human threads have been
answered — so by the time it returns, four separate things may be owed to a PR
that looks, from the outside, finished. This is the phase that pays them.
`--finish` is a second invocation on purpose — the discussion has to happen in
between. Combining `--fix --finish` works and closes out that run's deferred
set only once each handed-back thread has an answer on GitHub; `--finish`
refuses the summary until then.

Order is the whole design here, and it is not incidental. Unanswered handbacks
refuse before anything is pushed or written to GitHub. The push then goes
first among the writes, because every surface below cites a commit and a
reviewer cannot follow a SHA that is not on the remote. The replies go before
the summary, because the summary reports what the replies say. The tracking
issue goes before the summary too, for a subtler reason named on
`deferred_issue.finalize_deferred`: the summary renders the issue link out of
state that call writes. Reordering any of those drops a link or publishes a
claim about a commit nobody can see.

Layer 6, not 4, and the reason is worth stating because it was got wrong once:
`finish_deferred_work` calls into `review.deferred_issue`, which reaches
`review.issue` for the tracking issue. A `pr/closeout.py` at layer 4 cannot
import either, and the validator would have said so — but only after the code
was written.

### review/comment_threads.py

A PR's comment threads: read them, reconcile them with the state file, and triage, fix, or settle them.

`run_threads` is the flow `pr comments` runs over a resolved target: fetch the
PR's threads and conversation, carry the state file's records forward, flag
what an earlier triage already read, and hand off to triage, the fix pass, or
settlement as the arguments ask. A top-level comment is recorded as seen only
once a triage has succeeded over it — see `record_triaged_seen`.
`cli.review_threads` is the command over this — the parser, the run lock, the
trail. Thread state is `pr.comments_state`; triage is
`pr.triage`; the fix pass is `pr.comments_fix`. This is also where the
fix-engine and GitHub-read dependency moved: `fix.comments` and
`gh.pr_data` used to be pulled in by `cli.review_threads` directly, and now
live here instead.

### review/deferred_issue.py

The tracking issue a fix pass owes the threads it deferred.

A deferred thread is a reviewer's finding that nobody has answered and nobody
has fixed. The PR carries no record of it once the round closes, so this files
one: an issue listing every deferred thread, linked from a reply on each. What
makes it worth a module rather than a function is the failure mode — nothing
gets filed and the threads have no home — which is silent in four distinct
ways, and `IssueResult` exists so each of them reaches `pr status` instead of
only the trail.

Layer 6, beside `review.issue`, which owns issue creation and the
`CreatedIssue`/`IssueDelivery`/`IssueResult` vocabulary this reads. That
dependency is the whole reason this is not at layer 4 with the rest of the
comment pass: everything else it touches is `pr` (4) or below, so if those
types ever moved down, this module would follow them rather than stay.

What is not here: who decides a thread is deferred (`pr.triage`, `fix.comments`),
how the replies pointing at the issue are written (`pr.thread_replies`), and the
summary comment that renders the same deferral as a row
(`pr.summary_render`) — see `finalize_deferred` for the one ordering
dependency between that surface and this one.

`--track THREAD_ID` is repeatable and selects which deferred threads get filed;
`--track-all` selects every one and overrides any `--track` ids passed alongside
it (`TRACK_ALL`). Neither is implied by `--finish`. A thread is deferred because
the fix pass ran out of budget, not because anyone decided to postpone it, and
filing it posts a reply under the PR author's name saying a reviewer's finding
was triaged and postponed — so the selection is the user's, per thread. A
`--finish` logs the deferral ids it left unfiled (`report_unfiled_deferrals`),
whether the selection was empty or partial. Naming an id that is not a deferred
thread is an error rather than a silent skip (`validate_track`).

The team key is read from config alone (`issues.team`) — never inferred from the
branch. A provider that keys issues by team with that unset is recorded the same
way as a tracker that cannot create issues: owed while the gate is open, a
non-event on a draft run. The remedy is `otto-workbench config set issues.team
TEAM --project`.

### review/file_tracked.py

File selected open findings from a branch's existing self-review record.

Finding ids (`M1`, `S2`, …) are positions in one rendering; a re-run
renumbers. This path runs no agent. It locates the branch's self-review
record, refuses unless that record's `covered_sha` (else `head_sha`) still
covers the worktree HEAD, and then calls `review.finding_issue.file_and_link`.

`--post` is the publishing gate the caller opens. Without it this drafts and
does not stamp `filed=`.

### review/finding_issue.py

Filing a tracker issue for the findings a review left unresolved.

The threads half of this has existed for a while: `pr comments --finish --track`
files one tracking issue for the review comments a fix pass deferred. Findings
had no path to a tracker at all — the outcome was annotated on the review
markdown, which lives under `~/.local/state/workbench/reviews/` on one machine,
and named in a commit message, which is not a tracker. Both are gone the moment
the branch merges.

Selection is the threads convention rather than a second one: nothing is filed
unless `--track` names it or `--track-all` is passed, and nothing is published
unless the publishing gate is open. Filing posts under the operator's name and
a deferral is a per-finding judgement, so neither is a sensible default.

What is filable now comes from the record's dispositions, not
`ReviewMeta.open_findings`: a skip or an unreached finding the last fix pass
left open, that nobody has filed yet.

### review/issue.py

Issue tracking integration for review.

### review/listing.py

The reviews listing that `pr review --list` serves.

The contract another repo reads review state through. It asks this CLI instead
of resolving `<state root>/reviews/<name>/review.md` from its own process and
scraping the prose, so what a consumer has to agree with us about collapses
from a state-root rung chain plus two directory-naming schemes plus the review
file's format down to this module's output.

Two properties are the reason the query beats the path derivation it replaces:

* **A wrong answer is loud.** Deriving a path and listing it cannot fail — a
  root nothing writes to reads exactly like a machine that has never run a
  review. Here the process is the error channel: a `pr` that is missing,
  crashes, or exits non-zero is "unknown", and an empty `reviews` array is the
  only thing that means "no reviews".
* **Nothing is re-derived.** Finding counts, verdict, pipeline status, cost and
  both timestamps are computed by the code that owns them and handed over
  whole, rather than parsed back out of a document written for a human.

A consumer asks for the row schema it speaks, and the CLI enforces it:

    pr review --list --schema-version 1

An unsupported value exits non-zero and names the versions this build serves. A
bare `pr review --list` writes a human table to stderr and nothing at all to
stdout — a consumer that forgets the handshake gets a `jq` parse failure rather
than a subtly-wrong document.

`stdout` carries one JSON object:

    {
      "schema_version": 1,
      "reviews": [
        {
          "repo": "otto-nation/otto-workbench",
          "pr_number": 761,
          "review_file": "/Users/…/reviews/otto-workbench-761/review.md",
          "head_sha": "4a33027c…",
          "head_ref": "isaac/761/…",
          "base_ref": "main",
          "review_type": "full",
          "mode": "pr",
          "reviewed_at": "2026-08-18T14:02:11+00:00",
          "started_at": "2026-08-18T13:47:03+00:00",
          "findings": {"must_fix": 0, "should_fix": 2, "nit": 1, "idiom": 0,
                       "total": 3},
          "declined": {"must_fix": 0, "should_fix": 1, "nit": 0, "idiom": 0,
                       "total": 1},
          "verdict": "approve",
          "status": "complete",
          "failure_detail": "",
          "cost_usd": 4.12,
          "input_tokens": 0, "output_tokens": 0,
          "cache_read_tokens": 0, "cache_write_tokens": 0,
          "duration_ms": 0
        }
      ]
    }

`declined` is the part of `findings` the review marked declined, keyed the same
way: the ledger still counts those, so a consumer shows them apart rather than
subtracting them. Optional, so the schema does not bump; a consumer treats a
missing key as none declined.

A row reports its review's *path*, never its content: a consumer polling on an
interval would otherwise carry every review's full text on every tick. Finding
keys are the `SeverityConfig.json_key` vocabulary the rest of the codebase
already uses, so this document and `build_review_summary`'s cannot disagree
about what a severity is called. A review written before `meta.json` existed is
still listed, with an empty repo and a null PR number — unattributed is a fact
about that review, and dropping it would hide one the consumer can still open.

A missing reviews root is not an error; it is `{"reviews": []}` with exit 0.

Rows carry `post` (the latest run's post outcome, including dismissed) and
`history` (archived runs, newest first, structured where the run archived its
record). The document carries `reviews_root`.

The document carries `stamp`; `--if-changed STAMP` with the stamp of an earlier
document answers `{"unchanged": true}` and no `reviews` when nothing under the
reviews root changed; a consumer that never passes it is unaffected; both are
optional so the schema does not bump.

**Version policy.** A new *optional* field does not bump `schema_version`. A
removed field, a renamed field, or a changed type adds a new version.
Enforcement comes from the supported set being allowed to *shrink* —
`--schema-version 1` keeps working until this build stops serving 1, and
`SCHEMA_VERSIONS` is the one place that says which those are. Nothing
hand-stamps a version into the document: the field echoes back what the caller
declared and this build agreed to serve, so it cannot go stale on its own.

### review/notes.py

Questions and Verified notes as inline review threads.

A question or a verified note that names a file and a line inside the diff is
posted as an inline comment of its own, so the author answers it where it
applies; one with no anchor stays in the review body, where it has always been.
`place_notes` splits a record that way: the comments to post, and the record
the body is rendered from, minus every note now carried inline.

A posted note opens with its tag (`posted_note_tag`) and carries two hidden
markers, the stable ID a later round matches a reply thread back to (`note_stable_id`)
and its kind (`review.grammar.note_marker`), which is what `resolve_verified_threads`
reads. A note already on the PR from an earlier round is dropped, not posted
again — `review.dedup` is the one comparison.

### review/post_file.py

Post one review file to its PR: parse, check positions, and post as a PENDING review.

`run_post` is the flow `review-post` runs: read the review document and its
sidecar, resolve the PR's refs and diff, drop findings already posted,
classify the rest as inline or body comments, and post them in chunks — or
print the plan on a dry run. `cli.review_post` is the command over this; the
posting mechanics are `review.posting`, inline comments `review.format`'s,
the body `review.render.comment_body`'s.

### review/posting.py

High-level posting orchestration for review-post.

Handles chunked review submission, reclassification after LineResolutionError,
dry-run display, and post-tracking metadata.

### review/publish.py

Deciding whether a finished review reaches GitHub, and putting it there.

A PR review ends in one of four ways: told not to post, told to post, or asked
and answered either way. A self review ends in none of them — it has no GitHub
review to file — which is why this is a module the PR flow calls rather than a
branch inside a shared one.

Posting returns a `PostResult` rather than printing. The four endings differ in
exactly one thing the summary needs: whether a post session log exists to
aggregate cost from. Returning that instead of printing in each branch is what
lets both flows share a single `print_summary` call.

### review/review_body_reply.py

Answering a review body from `pr comments --reply`.

A review thread takes a reply where it stands; a review body cannot, because
GitHub has no reply API for one. The answer is stored per review in
`FixSummary.source_replies` and published as a marked block in the summary
comment — see `pr.summary_replies` — by the same re-render `--finish` uses,
`summary_publish.render_deferred_summary`.

With `--post`, a stored answer also settles that review's open `needs_human`
and declined items as settled elsewhere (no code-fix claim); deferred items
stay outstanding so `--track` can still file them. See
`pr.settlement.settle_review_body_questions`.

`route_reply` decides which kind a `--reply` target is, so the command can send
a thread to `pr.thread_replies.run_reply` unchanged and only a review body here.
A thread wins: the same number can be a comment id inside a thread, and that
reading is the one `--reply` always had.

Layer 6 because the report the summary is rendered from is built in
`review.comment_threads`, which a `pr/` module cannot import.

## PR state

What a pull request is right now: its target, its threads, its CI, whether it has been pushed or rebased, and whether its reason to exist still holds.

### fix/tracking.py

The tracking file a fix pass hands its agent, rendered and read back.

A fix pass cannot watch an agent work, so it gives it a checklist and reads the
checklist afterwards to find out what happened. That file is the interface
between the two, and this module is both halves of it: :func:`render` writes
one from :class:`~fix.types.FixItem`s, :func:`parse` reads one back as
:class:`~pr.fix.ItemOutcome`s, and the format itself is stated once, here.

Three properties the formats this replaces did not have:

**Every section carries its id**, in an HTML comment the agent has no reason to
touch. A parse therefore returns outcomes keyed by item rather than a count of
ticked boxes, which is what lets a pass say *which* work it did and lets a later
round reconcile against it.

**The vocabulary is** :class:`~pr.fix.FixOutcome`. A single checkbox is a
boolean, and a boolean cannot tell an agent that ran out of turns from one that
read the item and disagreed with it. Three boxes can, and every domain gets the
distinction rather than only the one whose format happened to encode it.

**An untouched item reads as work still owed.** No box checked parses to
`DEFERRED`, matching `ItemOutcome`'s own default and for the same reason: a
tracking file the agent never wrote to is not evidence that anything was fixed.

**A question carries an answer.** An item flagged `FixItem.question` (triage's
`asks_question`) gets an `Answer:` line under the box that fixes it, in the vocabularies whose box
declares `answers` — the single-agent `fixed` box, the escalation's, and the plan
stage's `fix` box, because the planner is the only stage shown the comment. :func:`parse` reads it back onto
`ItemOutcome.answer` and the reply and the summary row publish it, so a reviewer
who asked "which one?" is told which, not only that a commit landed.

The format is deliberately plain markdown. The agent edits it with the same
tool it edits source with, and an operator reading the file afterwards sees
what the agent saw.

### fix/types.py

What a fix pass is handed, in terms no one domain owns.

`pr.fix` says what became of an item; this says what the item was. The two sit
either side of the agent: a domain fetches its own work — reviewer threads, CI
failures, review findings — and turns each unit of it into a
:class:`FixItem`, the agent is handed those, and what comes back is an
:class:`~pr.fix.ItemOutcome` per id.

A `FixItem` carries only what the tracking file needs to render a section and
key it back: an id, where the work is, a one-line label, and the body the
domain rendered. A reviewer login, a CI job name and a finding's severity are
the domain's own, and stay on the domain's own item type — the same argument
`ItemOutcome` already makes for the outcome side. What crosses this boundary is
what every domain can answer.

Like `pr.fix`, this sits below the domains: it imports the standard library and
nothing else from ``ai/lib``, so the shared fix machinery can depend on it
without pulling a review or comments layer in behind it.

### pr/agent_worktree.py

Which worktree, other than its own, an agent's tool call worked in.

`ToolCall.from_payload(obj, env)` reads one post-tool hook payload — Claude's
shape, which the Pi extension writes too. Home is `$CLAUDE_PROJECT_DIR`, else
the payload `cwd`; `subagent` is true when the payload carries `agent_id`.
`candidates(call)` is pure: the paths and branches the call names, in command
order. `resolve(path, cwd)` maps a path to the worktree holding it, spelled the
way `git worktree list` spells it, or None. `target_worktree(call)` is the last
candidate that resolves to a worktree other than home's, or None. `LABEL` is the
herdr label key the answer is published under.

A candidate is one of: `git -C <p>`; `--repo-dir <p>` / `--repo-dir=<p>` and
`--worktree <p>` / `=` on any command; `cd <p>`; `wt switch [-c] <branch|path>`;
an Edit/Write `file_path`; and the payload `cwd` when it differs from home,
because Claude keeps a `cd` across calls. Relative paths resolve against the
payload `cwd`. The command is split by `gh.shell_lex`, so quoted text and
heredoc bodies are content, never candidates; a command with an unbalanced
quote yields none.

For `wt switch`, the `path` in `--format json` stdout wins when present (the
only way to place `pr:N`); then `--path <p>`; then the branch argument, which
is looked up with `git.topology.find_worktree_for_branch` after the command
ran, from `wt -C <p>` when given. worktrunk shortcuts (`^`, `-`, `@`, `pr:N`,
`mr:N`, a URL) name no branch and yield nothing without that stdout.

Resolution takes the nearest existing directory (a file an Edit is about to
create has none yet), asks `git rev-parse --show-toplevel`, and matches the
toplevel against `worktree_entries` by realpath, so a symlinked spelling of a
worktree resolves to the one the board document uses. A path outside any
checkout, or in a bare container, resolves to None.

`report(call, env)` claims the target for the session `session_of(env)` names
(`core.session_lock.claim_reached`), independent of the terminal, and publishes
the target on the agent's own herdr terminal, returning a `ReportOutcome`. The
claim is skipped when the call is a subagent's or there is no target; the label
is SKIPPED when `HC_TERMINAL_ID` is unset or empty, when the call is a
subagent's, or when there is no target. A state file per (`HC_TERMINAL_SOCKET`,
`HC_SCOPE`, terminal) under the workbench state dir debounces it: an unchanged
target is UNCHANGED and runs nothing. A changed one runs `hc label <terminal>
otto.worktree=<path>` and is LABELLED, and the state is written only when hc
exits 0, so a FAILED label is retried on the next call. `clear(env)` drops the
reached claim for that session, empties the label and removes the state file.
Neither raises for a missing hc, a timeout or an unwritable state dir. The
label is sticky by design: returning to the home checkout leaves it, so
read-only peeks do not flap it.

### pr/ci_check.py

Report a branch's CI: the run's failures, classified, as a dashboard and a structured report.

`run_ci` reads one run (the latest for the branch, or the one named);
`run_ci_wait` polls until it finishes, reporting each poll that finds
something new. Both render through `report_run`. `cli.ci_check` is the command
over these; the run reads are `gh.run_reads`, classification is
`pr.ci_failures`, and the report shape is `pr.ci_report`.

### pr/ci_failures.py

CI failure lifecycle tracking.

Handles failure classification and progression tracking for the ci-failures
skill. State persistence is delegated to pr.domains.CIDomain, and how a run is
reported to a person or a machine is `pr.ci_report`'s.

### pr/ci_need.py

Whether a PR's check rollup needs CI attention, read from the rollup state alone.

`need` takes the head commit's `statusCheckRollup.state` (`SUCCESS`, `FAILURE`,
`ERROR`, `PENDING`, `EXPECTED`, or "" when GitHub reports no rollup) and says
whether a CI pass has work to do. Batch's plan asks it for every PR, and the
scheduler's `RUNNING` check uses it to decide when a CI step should wait
before fixing anything. Reading the rollup out of a GraphQL node stays with
the query that fetched it (`batch.plan.rollup_state`).

An empty rollup is "nothing needed", not green: a workflow waiting on
approval reports none. `ci-check` on such a commit finds no checks and exits
non-zero, which is a different answer to a different question.
`tests/pr_ci_need_test.py` pins the two side by side.

### pr/comments_fix.py

The comment fix pass's domain, and the closeout it owes the PR.

What the pass did about each thread is a :class:`~pr.fix.FixRecord` on this
domain, in the :class:`~pr.fix.ItemOutcome` vocabulary all three fix passes
write — so a consumer asking "what became of this item" reads one shape
whichever pass produced it. What is left here is what only this pass has: a
reply queue, a summary comment, a PR description draft and a deferred-issue
trio, none of which the other domains have anything to say about.

``reviewers`` is here for the same reason. Which login opened a thread is the
item as GitHub handed it over, not a fact about what the pass did with it, so
it stays on the domain rather than widening the record every pass shares — the
line :class:`~pr.fix.ItemOutcome` draws for a CI job name and a finding's
severity too. It is keyed by outcome id, so the two accumulate together.

The module is above ``pr.domains`` rather than inside it: ``FixSummary`` is a
:class:`~pr.domains.Domain` and needs the base class, while the generic record
that base class carries has to be declared below it. Splitting on that line
keeps the imports one-way.

A state file written before the fold records its outcomes as ``threads``, in a
vocabulary of its own, beside a top-level ``commit_sha``/``commit_status``/
``head_sha``. :meth:`FixSummary._from_raw` reads that shape into the record, so
a review cycle in flight keeps the outcomes, the reply queue and the deferred
issue it had accumulated rather than resuming from an empty one.

``CloseoutDebt`` is what ``pr status`` prints as ``⚠ closeout owed``. The reply
count is derived from the recorded outcomes — the fixed, already-addressed, and
dismissed threads ``--finish`` drains. A queue that still owes replies but
carries no outcomes to count says ``replies`` without a number rather than
claiming zero. An unfiled tracking issue reads as ``deferred tracking issue`` in
the same line. A draft run owes nothing: the publishing gate declining a write
is the gate working, so it neither posts an error to the trail nor counts against
merge readiness. ``FixSummary.ages`` is false — bookkeeping, not a measurement —
so an undelivered closeout still blocks at any age and a delivered one never
starts to.

### pr/comments_state.py

The review-thread ledger: where every thread stood at the end of the last run.

``<target_dir>/pr-comments/state.json`` is a snapshot of what GitHub said about
each review thread — its lifecycle state, reviewer, file and line.
``pr.comments.threads_state_path`` owns that join; this module is handed the path
rather than deriving it.

Everything here is re-fetched from the API on every run, so the file is a cache
and recovers like one: :func:`serde.load_file` discards a file it cannot parse
and the next write rebuilds it. Its one use beyond the dashboard is standing in
for a thread an incomplete fetch could not reach — see ``pr.comments.sync_threads``.

Whether a thread still needs triage is not recorded here. That is the fix
record's to answer, through ``pr.settlement.settled_ids``.

Imports ``serde`` and nothing else in ``ai/lib``, so the vocabulary the thread
pipeline is written in sits below the code that fetches, renders and triages it.

### pr/context.py

Shared PR context resolution.

Resolves repo, branch, PR number, worktree root, and HEAD SHA once
per invocation. Replaces the duplicated discovery logic ci-check,
review-threads, and the review pipeline each carried a copy of.

How much of that a command wants is one of four axes every `pr` subcommand
declares on its `CommandSpec` in `cli.registry`. They are separate because they
routinely disagree:

| Axis | What it decides |
|---|---|
| **depth** | `ContextDepth.NONE` resolves nothing at all; `LOCAL` resolves from git alone; `REMOTE` adds the `gh` calls that name the repo and the PR |
| **fetch** | whether the worktree is fetched and fast-forwarded first |
| **locks** | which run locks — `core.run_lock` scopes — are held for the whole run |
| **worktree** | `WorktreeNeed.FIND` finds an existing checkout or gives none; commands that need one then refuse via `require_worktree`. `CREATE` will make one from any checkout |

| Command | Depth | Fetch | Locks | Worktree |
|---|---|---|---|---|
| `create` | remote | no | target + checkout (`--dry-run`: **none**) | find |
| `status` | local | no | **none** | find |
| `ci` | remote | yes | target | find |
| `ci --fix` | remote | yes | target + checkout | **create** |
| `review` | remote | yes | target; its own tree once known | find |
| `review --self` / `--self --fix` | local | yes | target + checkout | find |
| `pr review --summary` / `--post` / `--repair` | remote | **no** | target (also with `--self`) | find |
| `pr review --recover` | remote | **no** | target (`--self --recover` adds checkout) | find |
| `pr review --list` | **none** | no | **none** | find |
| `comments` | remote | yes | target + checkout (`--reply`/`--settle`: target) | find |
| `comments --fix` (not `--finish`) | remote | yes | target + checkout | **create** |
| `fix` | remote | yes | target + checkout | **create** |
| `rebase` | remote | no | target + checkout | **create** |
| `rebase --abort` / `--push-only` | remote | no | target + checkout | find |
| `push` | local | no | target + checkout | find |
| `describe` | remote | yes | target + checkout | find |
| `batch run` / `resume` | **none** | no | global `batch`; every item's target, held by the handler | find |
| `batch` (other) | **none** | no | **none** | find |
| `gc` | remote | no | target | find |

`cli.locks` takes the locks and documents why each command holds what it holds.
`batch cancel`/`release`'s per-run lock and `gc`'s lock on each pruned target are taken
in the handler, not declared on the Need — they are in that table.

`review`, `create`, `ci`, `comments`, `rebase` and `batch` are the commands
whose need their arguments decide, which is why those `CommandSpec`s hold a
resolver rather than a `Need`. For `review`, the fetch is the line between its
two halves: a bare `pr review` is about to review the branch, so it
wants the branch current, while every mode flag acts on a review that already
exists at the commit that review describes. Fast-forwarding under one of those
would leave `--summary` and `--post` reporting a review of a commit the
worktree no longer sits on, and would push `--recover` off the SHA it then has
to pin a throwaway worktree back to.

`rebase` is the reason the axes are separate: it needs `gh` to name its PR and
does its own fetch, so a single "is this command remote?" flag would either
strand it or reset the worktree under it.

A command that declares nothing fails at import rather than silently picking up
a default — `cli.registry.validate_needs` is the check, and it is what makes
adding a command a one-line edit in one place.

`status` is the only read-only local one. `review --self` and `push` are local
too, but they hold locks. `status` reads `state.json` and the worktree's push
state, and needs neither `gh repo view` nor `gh pr view` to do it: with no
`state.json` yet, the header names the repo from the origin-derived label
behind the repo key (`acme/widget`) rather than from `gh`. An explicit
`--pr <n>` escalates it to remote anyway — a PR number names a branch only `gh`
can report, and the branch is half the target key.

`pr review --list` is `NONE` because there is nothing to resolve, not because it
is the only such command — every `batch` subcommand and `pr board` are `NONE` too, as they name
no target of its own. The listing answers from the user's own state
root, so it has no repo, no branch, and no target, and unlike `LOCAL` it works
from a directory that is not a git repository at all. `--pr` does not escalate
it: there is no target for a PR number to name at that depth, so honouring one
would spend a `gh` call on a value the handler never reads.

Every `NONE` need that holds no target lock writes no dispatch trail
(`Need.records_a_trail`): `--list`, `pr board`, and every `batch` subcommand. A global lock
alone does not count — it names no repo, PR or branch to record against — so
`batch run` / `resume` skip the dispatch trail too and keep one of their own
(`pr-batch`). Resolving nothing and holding no target lock is the shape of a
query rather than of an action, and the listing exists to be polled: the two
records a dispatch writes cost more than the query itself, and they land in the
file every `otto-log` query then reads. The exemption is read off these same
axes — `Need` carries no trail flag of its own for a command to add itself to.

`base_branch` is the other thing this module resolves once per run: the branch
every range a review (or rebase, or supersession check) measures against, most
authoritative source first — operator `--base`/`--onto`, the PR's `baseRefName`,
`git.topology.stack_parent` (nearest local ancestor of the tip that is not the
trunk), then the repo's default branch. It returns a *name*; callers spell
`origin/<name>` themselves, so a local ref sitting at a stale position can
nominate a base without being the commit anything is measured against. The run
logs which rung answered and why. A `--base` naming a branch that exists in
neither `origin/` nor locally is refused by `review.preflight.refuse_unresolvable_base`
before the review runs — that is the one rung that can name something that does
not exist. A derived base that does not resolve is not refused; the range
fallbacks in `review.collect.base_ref` handle it. `--base` is also the override
for a stale neighbour that won on distance (a `wip` parked mid-stack, a detached
HEAD whose own branch ref is gone — `--recover`, or a PR whose branch was
deleted); `git.topology.stack_parent` is that guess.

### pr/describe.py

The describe pass: revise a PR's description against the repo's PR template.

Reads the PR body and the branch's commits, asks the agent for a revision in
the template's shape, validates what comes back, and applies or drafts it
under the publishing gate. Commit-aware: the HEAD it described is recorded,
with whether the result was published, so a repeated run against an unchanged
branch that was already published is a no-op — a draft does not count. Also
projects the branch's filed follow-up issues into the body.

`DescribeOptions` carries the hand overrides `pr create` also takes: a title or
body (the body template-checked as `pr create` checks one, and replacing the
AI revision) and `--closes` refs (the `pr.close_refs` contract). Any of them
bypasses the HEAD gate; a title or refs alone, at a HEAD already published, are
applied to the current body without another AI call. Closing references that the old body carried are re-appended
when the new body drops them, whoever wrote it. The range the AI reads is
measured against the PR's base (`pr.context.base_branch`), fetched first.

`cli.pr_describe` is the command over this — arguments, target resolution, the
run lock and the trail. Template resolution is `core.pr_template`.

### pr/domains.py

The domains a PR's state is made of.

Each ``pr`` subcommand owns one domain and writes it as a unit. A domain is a
dataclass subclassing :class:`Domain`; subclassing is the registration, and
``pr.state`` derives its registry from ``PRState``'s own annotations, so a new
domain is added here and named there and nowhere else.

This module holds the domain types, the vocabulary they are written in, and the
two things every domain says about itself: its line on the ``pr status``
dashboard (``render_status``) and its answer to whether the PR may merge
(``readiness``). Both default to saying nothing, so a domain with nothing to
report is silent by declaring nothing rather than by being left off a list.
``pr status`` folds over the registry for both, which is what stops the
dashboard and the registry from disagreeing.

Every domain also carries a :class:`~pr.fix.FixRecord`, declared on the base
class for the same reason: a domain that gains a fix pass gains somewhere to
record it without a field being added anywhere. ``pr.fix`` holds that record and
the vocabulary it is written in, and imports nothing back.

``pr.state`` holds the envelope over these, the registry and the state file
I/O, and imports this module — never the other way round. So does
``pr.comments_fix``, which holds the comment pass's domain: the closeout only
that pass owes, over the same record every domain here carries.

``PushDomain`` is how far the local branch is ahead of ``origin/<branch>``.
``pr push`` saves what it observed when its push lands; ``pr status`` observes
it live and saves nothing. ``ahead`` is None for a
branch with no remote ref and a count otherwise, so "never pushed" and "pushed
and up to date" are different answers. The dashboard line and the merge-readiness
blocker are the same three states: branch not pushed, N commit(s) not pushed,
up to date (no block).

#### Rebase refusals

The already-landed signals answer "is this work already in the base?". Further
signals answer a different question — "is replaying this branch onto that base a
safe thing to do at all?" — and refuse on the same exit code, with the same
``--force-landed`` override:

| Signal | What it reads | When it fires |
|---|---|---|
| `no_merge_base` | `git merge-base <base> HEAD` exits nonzero | The branch and its base share no commit |
| `conflicts_over_budget` | distinct conflicted files across the whole rebase | The count passes `CONFLICT_FILE_BUDGET` |
| `resolutions_over_budget` | resolution calls spent across the whole rebase | The count passes `CONFLICT_RESOLUTION_BUDGET` |

`no_merge_base` is exact rather than heuristic, and it costs one local git
command, so it is asked before the landed signals rather than after them — those
compare HEAD against a ref an unrelated branch has no relationship to, so they
answer nothing there. A repo that was re-initialised leaves branches descending
from a second root; rebasing one replays its entire history onto a base it has
nothing in common with, which conflicts in every file both roots happen to
contain.

A ref that does not resolve is not this. `git merge-base` fails identically for a
typo'd `--onto` and for a base branch the fetch never brought down, so the check
verifies the ref names a commit first and passes when it does not — refusing
those as unrelated history would send the operator after a root they do not
have, where git's own error for the missing ref says what actually went wrong.

A prefix of the branch already in the base is not a refusal. The two landed
signals above ask whether the work is *entirely* in the base, so a branch whose
first six commits landed and whose seventh has not reads to them like a branch
that landed nothing. Replaying that prefix onto itself conflicts each commit
against its landed version. `pr rebase` detects the prefix and replays only
what is left (``git rebase --onto <base> <fork-point>``). ``--fork-point REF``
overrides the detection; ``--force-landed`` turns it off and replays the whole branch.

The budgets are the circuit breaker for what all of this produces. Conflict
resolution is an AI call per conflicted file, with edit access to the worktree,
and the wider the spread the less any single call can tell an intended change
from an unrelated one — which is how a rebase resolving 51 conflicts rewrote
`bin/otto-workbench`, a file the branch never touched, into invalid bash. Past
either budget the rebase is aborted before the next resolution call, so the
worktree is left clean rather than half-replayed.

`conflicts_over_budget` counts *distinct files* across the whole rebase, not
conflicts: a file conflicting in every replayed commit is one file's worth of
risk, and counting it once per commit would refuse a narrow rebase over a long
branch. The tally carries across steps, so a rebase that widens gradually is
refused at the step that crosses the line rather than never.

`resolutions_over_budget` counts the calls themselves, and exists because the
first count is deliberately blind to repetition. Nine files conflicting in each
of seven replayed commits is a spread of nine — well inside the file budget —
while the run spends sixty-three AI calls. One measures how much of the tree is
at risk; the other measures how much the run is spending to find out.

A resumed rebase waives the budget. The conflicts are already sitting in the
worktree by then; refusing would strand it mid-rebase with no path forward
except the manual resolution the command exists to avoid. The waiver is the
resume path passing `force=True` into the same parameter `--force-landed` sets, so
there is one waiver mechanism rather than two.

### pr/fix.py

What a fix pass did, in terms no one domain owns.

Three fix passes run in this workbench — reviewer comments, CI failures, and
review findings — and each one used to record its result differently: one wrote
typed thread outcomes into state, one wrote checkbox counts, one rewrote
checkboxes inside the review markdown. The types here are the shape all three
settle on. A pass records one :class:`ItemOutcome` per item it was handed and
one :class:`FixRecord` per run, and every domain carries a record because
:class:`~pr.domains.Domain` declares the field — so a domain that gains a fix
pass gains somewhere to record it by declaring nothing.

This module is below the domains rather than beside them: ``pr.domains`` imports
it, and what it imports back — :class:`~land.CommitStatus`, the vocabulary a
landing reports in — comes from ``land``, which sits below both. That is what
lets the record hang off the base class without the domains and the vocabulary
they are written in forming a cycle.

Not every member of :class:`FixOutcome` is a verdict a pass reached. An item can
turn out to have been settled somewhere else entirely — a thread the reviewer
resolved on the forge, a row the operator closed by hand — and the vocabulary
says so rather than calling it a fix, because a resolved thread covers a
reviewer who was answered, who agreed to defer, or who withdrew the point as
readily as one whose code changed. Two predicates on the enum,
:attr:`FixOutcome.counts_as_fixed` and :attr:`FixOutcome.may_cite_a_commit`, are
where that reading lives, so a tally and a commit attribution ask the vocabulary
instead of each re-listing the members it should believe.
:class:`SettledBy` records the other half — who reached the outcome, which is
what tells the pass's own work from a reconciliation or an operator's say-so.

The CI and comment passes both write one, through :mod:`fix.engine` — the
shared pipeline all three now run on, and the thing that produces the
:class:`ItemOutcome` list a record is assembled from. Running on the engine is
not the same as recording through these types: the review-findings pass
re-renders the review document from its outcomes rather than writing a record
at all.

### pr/fix_checkpoint.py

A comments-fix pass checkpoint, so settle and finish can adopt a partial snapshot.

`pr comments --fix` writes `state.json` only at the end of a successful pass.
An interrupted run therefore has no snapshot for `--settle` or `--finish` to
read. This file is the in-flight record of that pass: phase, triage, engine
progress, and the answers collected so far. Adopting a partial snapshot turns
unanswered fixable items into needs-human rows and unlanded fixes into
needs-human rows, then marks the checkpoint adopted so it cannot be resumed.

The file lives under `pr.comments.artifacts_dir`, beside the tracking file,
not in the worktree.

### pr/fix_state.py

Writing what a comment fix pass did into the PR's state file.

`pr.comments_fix` owns the shape — `FixSummary`, its merge rules, its
rendering. This owns the write: assembling the record out of the round's
buckets, naming the reviewer behind each entry, and saving both alongside the
thread-tally delta in one transaction.

Split from `pr.comments_fix` rather than folded into it because the domain and
its writer answer different questions, and a module that holds both is the
shape `…-00` rule F-C warns about: a renderer reading a field some other file
is responsible for keeping current.

**The save is one transaction, deliberately.** The comment tally on disk was
snapshotted before the pass ran, so it learns of the threads the pass resolved
only from the delta applied here. A second save would write the fix record
against a tally that had not moved, and `pr status` would report threads still
open that GitHub has already closed.

### pr/follow_ups.py

What this branch deferred, and whether a reviewer can see it.

A follow-up filed while working on a branch is the one artifact of that work
that outlives it: the branch merges, the review file is reclaimed, and the issue
stays open. Until now nothing recorded that a filing happened — `PRState.fix`
carries three fields for the single aggregate issue the comment pass files, and
a follow-up filed by a self-review, a CI pass, or by hand left no trace at all.
The trail saw the subprocess, never the intent.

So this is a ledger rather than a counter: each entry records what was filed,
which run filed it, what the branch looked like at the time, why the work was
deferred instead of done, and whether it has reached the PR description. The
last of those is what a reviewer actually depends on, and it is the only field
anything else writes after the entry is created.

Keyed on the branch, not the PR, because `pr/target.py` keys its directory on
`(repo-key, branch-slug)` with no network call — which means entries accrue from
the moment work starts, including before a PR exists. That is when a self-review
files the most.

### pr/history_rewrite.py

Keeping a recorded commit true after the branch is rewritten under it.

A fix pass that holds its push records the SHA it committed, and the run that
clears the hold is often the one *after* a rebase. That rebase rewrites every
commit on the branch, so the recorded SHA is orphaned — still resolvable,
contained by no branch, and therefore read as unpushed by every gate in the
closeout. The work is on the remote; only its name changed.

Two recoveries, one per direction:

- :func:`follow_history_rewrite` re-points a stored snapshot at the commits a
  rewrite left in place of its own, before anything asks whether a commit is
  published.
- :func:`reconciled_commit` goes the other way: the pass recorded *no* commit
  and the branch moved anyway, so someone landed the work by hand.

The git-level questions both rest on — was this orphaned, and which commit
replays it — belong to `git.replay` at layer 2, so the rebase subsystem that
causes these rewrites can reach the same answers. What is here is the part that
knows about a `PRState` and a `FixRecord`.

### pr/needs_person.py

What on one PR needs a person: the reasons, the readers over saved state, the next commands.

Shared by `pr batch`'s report and the one-PR target report, so neither
re-derives the other's answer. Everything here reads saved `pr` state; nothing
fetches.

- The reason strings `threads_need_human`, `ci_failing` and `closeout_owed`,
  and the steps they are shown under (`FINDING_STEPS`: `comments`, `ci`).
  `batch.model.FindingReason` and `batch.model.Step` take their values from
  these, so a finding key `<reason>:<step>` is spelled once.
- `owed_threads(state)`: the comment pass's outcomes still owed, exactly
  `pr.settlement.UNSETTLED_OUTCOMES` (deferred, needs_human, declined). A
  declined thread is owed: the pass handed it to a person, and
  `pr comments --finish --post` refuses the summary until it is answered.
  Synthetic `ic-`/`rb-` ids are marked not replyable.
- `failing_ci(ci)`: the failing jobs of the latest stored CI run and the commit
  it ran on, or None when it recorded none.
- `next_command(reason, repo, jobs)`: the command that acts on a reason —
  `pr ci --fix`, `pr comments --fix`, or the bare closeout command — with the
  `repo_args(repo_dir, branch)` it was given appended: `--repo-dir` an
  absolute checkout, `--branch` only when that checkout is not the branch's
  worktree. No `cd`.
- `pr_key(repo, number)`: `owner/repo#N`, how every report and history names a PR.

### pr/review_sync.py

The only writer of the review domain.

`pr review` and the `review` entry point it dispatches to both finish a
review, and both used to stamp `ReviewSummary` themselves — two mappings, two
persist paths, and a PR review wrote the domain twice. This module is the
one writer: it derives the domain fields from the typed report and persists
them on the target the context names.

### pr/stack.py

The repo's open PRs as a stack graph: who is stacked on whom, and how healthy each link is.

Parent authority, in order: GitHub's open native stacks where the API exists (a
404 means the feature is off for this repo and is not an error; only open stacks
count); the PR's base branch when another open PR owns that branch;
`git.topology.stack_parent` for a PR based on the trunk whose history says
otherwise; else the trunk.

Health is read from git against `origin/<branch>` refs, never from GitHub:
`up-to-date` when the child contains its parent, `needs-rebase` when the
parent moved and `git merge-tree` merges it cleanly, `has-conflicts` when it
does not, `base-closed` when the PR's base is neither the trunk nor an open
PR's branch (its parent landed or was abandoned), `unknown` when git cannot say.

### pr/state.py

Unified PR state framework.

Provides a summary envelope over per-domain state files (CI failures,
PR comments, review artifacts). Each ``pr`` subcommand updates its own
section; ``pr status`` reads the whole thing without network calls, so a line
on the dashboard is as old as that run. The age is printed beside the domain it
belongs to (`age_suffix`): nothing under an hour; ``(as of 3 hours ago)`` past
an hour; ``[STALE — 7 days ago]`` past a day; ``[STALE — age unknown]`` for a
stamp that cannot be parsed. The marker is applied by the dashboard's fold over
the domain registry, not by each domain, so a domain added later is dated without
doing anything. Push is the exception and not by special case: `pr status`
observes it live (`PushDomain.observed`) rather than reading it back, so its
stamp is always seconds old.

A verdict is also refused when it was measured against another commit, however
recent it is (`[STALE — checked another commit]`). The commit outranks the clock.
A domain that records no commit (`comments`, `triage`) is judged by the clock
alone, and so is every domain when HEAD cannot be resolved.

Merge readiness will not vouch for either. A domain the dashboard marks — for
age or for commit — that says nothing is wrong is folded in as *unchecked*
rather than as clean (`merge_readiness`), so the line reads `blocked — not
checked: CI (last checked 9 days ago)` instead of `ready`. A domain that found
something wrong keeps its blocker either way. Two kinds of domain are judged on
content alone: one has no say in merging at all (a description, a rebase record,
a supersession verdict); the other answers from bookkeeping rather than from a
measurement (`Domain.ages` is false — `pr fix`'s closeout debt). An undelivered
closeout still blocks at any age; a delivered one never starts to.

State file: ``<state_dir()>/pr/<repo-key>-<branch-slug>/state.json``, keyed on the
run's target — see ``pr.target.target_dir``, which owns that path.

The domains this is an envelope over live in ``pr.domains`` — and one of them,
the comment pass's, in ``pr.comments_fix``. This module imports both; neither
imports it.

### pr/statusline.py

The status line's PR segment, read from the per-target state file and never
from ``gh`` or the network.

Not: the reuse segment or the degradation when ``pr`` will not import
(``cli.workbench_statusline``), the state schema (``pr.state``), target
resolution (``pr.target``).

### pr/supersession.py

Whether a branch's reason to exist is already gone.

A branch can be rebased over a `main` that has deleted the code it was
fixing, and the reviewer's "this does not exist any more" is one thread among
ten. None of that needs an AI call to notice — the skew is in the commit dates,
the re-addition is in the diff, and the PR that removed it is one search away.

Three cheap checks, run by every branch-acting command before it acts:

| Signal | What it reads | Evidence? |
|---|---|---|
| `rebase_skew` | author vs committer date on the branch's first commit, ≥ 7 days apart | no |
| `readds_removed_symbol` | a definition in `git diff origin/<default>...HEAD` that the default branch no longer contains but once did | yes |
| `superseding_pr` | a merged PR mentioning that symbol, via `gh api search/issues` | yes |

Each finding is printed with its kind, so the output says which check fired.
Only the last two count as evidence: a branch replayed onto a base that has
moved is what makes supersession visible, but on its own it describes every
long-lived branch, and acting on it would fire on the healthy case.

It is a preflight, not an investigation — the symbol scan stops at the first ten
definitions and only the first two flagged symbols are searched for on GitHub.
A clean branch is answered from the three-dot diff plus per-path blob and
history reads; a whole-tree `git grep` runs only for symbols that used to live
in the path they are being added to. The verdict is cached in the state file
against the HEAD *and* base SHAs it was computed from, so the next command on
the same branch reuses it rather than repeating the search; a moved base
invalidates it just as a moved HEAD does. An incomplete run — a timed-out or
failed git command — is not cached, so a transient error cannot hold publishing
on the next invocation.

A timeout or git error is never a domain answer. `git grep` exits 0 on a match,
1 on no match, and anything else (`>= 2`, timeout 124, a signal) means the
check did not finish; that degrades to "no re-add signal" with a warning,
never to "symbol absent".

This module answers the question; it does not decide what to do about it. The
two are separated because the callers legitimately differ. `pr comments` has
already spent its money by the time it publishes, so a positive verdict holds
the publishing — the same acts a contested thread's hold reaches: the push, the
replies, the resolutions, and the summary, but not the local commit. `pr review`
spends the largest budget of any command in the repo and the check runs before
the first agent call, so a positive verdict refuses before the spend rather than
after it, exit 4. One detection, two policies, each stated where the cost is.

The refusal prints the signals and writes the same JSON shape `pr rebase` uses
for its already-landed refusal, on the same exit code:

```json
{
  "branch": "isaac/703/fix_the_thing",
  "status": "superseded",
  "signals": [
    {
      "kind": "readds_removed_symbol",
      "detail": "`dropped_helper` is added by this branch but absent from origin/main, which last touched it in abc1234 (ai/lib/foo.py)",
      "holds": true
    }
  ],
  "override": "--force-superseded"
}
```

Read the merged PR the `superseding_pr` signal names before doing anything else.
If the branch really is still wanted, re-run with `--force-superseded`, which
skips the check entirely. `--force` still does the same, as a deprecated path.
`pr fix` stops on the refusal rather than continuing to its CI pass: every
remaining pass acts on the same branch, so one refusal answers for all of them.

Two flags do *not* override it, and two do. `--post` and `--no-post` set the
same internal flag `--force` does — they suppress the confirmation prompts,
because nobody is present to answer one — but an unattended run is the one this
refusal most has to survive, so the check reads `--force-superseded` and the
raw `--force` instead of the prompt-skipping local. `--recover` is exempt on
both entry points: it finishes a run whose spend was already made, so refusing
it saves nothing and strands the artifacts of the run it was asked to complete.

Distinct from `pr rebase`'s already-landed check, which asks whether the work
has *landed* rather than whether it has been *superseded*. Work can land
without the branch being superseded, and a branch can be superseded without its
commits having landed anywhere — someone solved the problem differently. They
stay separate: two of the landed check's three signals are local-only, and this
one makes a network call that a rebase should not have to pay for. They share
the exit code, and nothing else.

### pr/sync.py

Bringing a worktree in line with its remote, and the guards that refuse to.

Every read behind the guards fails towards blocked: a `git status` that was
killed or timed out says nothing about the tree, and reading that silence as
clean is how a worktree full of uncommitted work gets reset. The other
direction costs a skipped reset and a logged reason.

Split out of `pr.context` because it is a mutation built on the resolver's
output rather than part of resolving — it takes a `ResolvedContext` and acts on
it, where `git.topology` is the topology the resolver reads on the way in.

### pr/target.py

Where a run's bookkeeping lives, keyed by what the run targets.

A run's target is ``(origin repo key, target branch)``. Both components are
readable from a checkout with no network call, which is what lets the readers in
this repo agree on one directory without one of them having to ask the network:
the ``pr`` CLI resolving a PR it is about to review, and ``workbench-statusline``
rendering a prompt.

Two repos that share a repo key share one ``state.json`` and one ``run.lock``:
one run overwrites the other's state and serializes behind its lock, which is
the under-locking bug this layout exists to close. ``acme/api`` and
``other-org/api`` are the routine case, and every attempt to keep such pairs
apart by flattening the origin path into one component with a character map has
left another pair colliding — a lossy map cannot be injective, whatever the map.

So the key does not rely on the flattening for distinctness:

    key = <readable>-<digest>

The digest makes two different repos impossible to confuse. The readable part is
there only so a human reading ``pr/`` can tell which directory is which, which
frees it to be as lossy as flattening a path into one component requires.

The rule, in one paragraph because every reader here has to agree on it and a
rule that is hard to restate is itself a defect:

    Take the remote's **path**: for a remote that names a host (an explicit
    ``scheme://authority``, or scp-style ``host:path``), the path below the
    host; for a ``file://`` URL, the path below the authority; for a plain
    filesystem path, the whole string. Collapse repeated ``/`` and strip
    leading and trailing ``/``. Strip one trailing ``.git``, matching the
    suffix through the fold below, then strip trailing ``/`` again. For a
    ``file://`` URL or a filesystem path, keep the trailing segment alone.
    Fold the result: **map U+0041–U+005A to U+0061–U+007A and leave every other
    codepoint alone.** That is the **canonical form**; when it is empty there is
    no key — return ``None``. The key is ``slug(canonical)``, truncated to 64
    characters and stripped of trailing ``-``, then ``-``, then the first 8 hex
    characters of ``sha256(hashed.encode("utf-8")).hexdigest()``, where
    ``hashed`` is the canonical form alone when the repo declares no forge
    instance or declares ``github.com``, and ``fold(declared) + "\n" +
    canonical`` otherwise. When the readable part is empty, the key is the
    digest alone.

    The declared instance is ``github.host`` from ``.workbench.yml``, **not**
    anything parsed from the remote URL — see the fourth property below. It is
    folded by the same A–Z rule and stripped of whitespace and a trailing
    ``/``. The readable part never carries it: only the digest does, so a
    declared target's directory reads the same to a human.

``slug(s)``, used above and again for the branch, is the whole of its own rule:

    Replace every run of one or more characters **outside**
    ``A-Z a-z 0-9 . _ -`` with a single ``-``, then strip leading and trailing
    ``-``. Nothing else — no case fold, and the dot and underscore survive. A
    mirror that guesses ``[^a-z0-9-]`` turns ``feat/v1.2`` into ``feat-v1-2``
    where this gives ``feat-v1.2``: two directories for one target, which
    under-locks every branch with a dot in its name.

Four properties of that rule a mirror has to reproduce exactly, because a run
that disagrees about any of them looks in a directory nobody writes:

* **A remote is hosted per its scheme, never per its authority.** ``file`` is
  never hosted, whatever authority follows it, because git ignores a file URL's
  authority and clones the path — ``file://localhost/srv/git/widget.git`` is the
  same clone as ``/srv/git/widget.git``. The scheme is matched
  case-insensitively and folded before that comparison, so ``FILE:///srv/repo``
  is unhosted exactly as ``file:///srv/repo`` is; a mirror testing
  ``scheme === "file"`` against the raw text calls it hosted and keeps the whole
  path. A remote naming no path names no repo.
* **Slashes are normalized on both sides of the ``.git`` strip.** git accepts
  ``https://github.com/acme/widget.git/``, whose trailing slash hides the suffix
  from a strip that ran first, and it accepts ``https://github.com/acme/widget/.git``,
  whose strip uncovers a trailing slash a pass that ran only first would leave
  behind. Normalizing once, on either side, gives one of those two spellings its
  own directory and its own lock.
* **The forge instance is declared, never inferred.** Two repos sharing a path
  on two instances are distinguished only when a repo says which instance it is
  on; an undeclared repo keys exactly as it did before the key knew about
  forges, which is what makes every existing directory stay put. A mirror must
  **not** try to recover the instance from the remote URL, however tempting the
  string looks. The host in a URL is a *spelling*: one repo is routinely
  spelled as an ssh alias (``ghebox:acme/widget``), as a dotted alias
  (``github.com-work``, indistinguishable from a hostname), and through a
  ``url.*.insteadOf`` rewrite — all of which must reach one key, and none of
  which a lexical rule separates from a genuinely different host. Resolving an
  alias through ``ssh -G`` is not the escape hatch either: ``Match exec`` runs
  during ``-G``, so the key would depend on arbitrary shell in a dotfile. For
  the same reason the URL is read with ``config --get remote.origin.url``
  rather than ``remote get-url``, which applies ``insteadOf``.
* **The fold is codepoint arithmetic, not a call to a language's lowercase.**
  Repo paths are case-insensitive on GitHub and GitLab, so two differently-cased
  remotes are one repo; git refs are case-sensitive, so ``feat/A`` and ``feat/a``
  are two branches and the branch slug never folds. Deliberately *not*
  ``.toLowerCase()`` or ``.lower()``, on any subset of the input: the canonical
  form is what the digest hashes, so the fold has to be a pure function of
  codepoints and nothing else. A locale-sensitive variant such as
  ``toLocaleLowerCase`` folds ASCII ``I`` to ``ı`` under a Turkish locale, which
  would give ``acme/API`` two keys depending on where the process runs; and a
  Unicode-wide fold makes the key depend on the runtime's Unicode version, which
  is not the same across implementations (this runtime is Unicode 16.0, Node 22
  ships ICU 15.1). Restricting the fold to A–Z removes both channels: the 26
  codepoints it touches have meant the same thing in every Unicode version.

There is deliberately no second key format. An alternate PR-number key would be
a second source of truth for one target, and a transient ``gh`` failure could
move a live target between the two mid-flight.

The layout, which is this repo's own and is not reimplemented anywhere else:

    <state_dir()>/pr/<repo-key>-<branch-slug>/
        state.json
        run.lock

where ``<repo-key>`` is the key above and ``<branch-slug>`` is ``slug(branch)``.

``state_dir()`` rather than a literal path: the state root is relocatable, and
resolving through the function is what makes ``pr/`` ride along with a move
instead of being stranded at the old location.

That both components are derivable offline is a convenience for this repo's own
code, not an invitation to rebuild the path elsewhere: this module is the owner,
and another repo that wants to know what has been reviewed asks the CLI (see
``review.listing``) rather than deriving where a review would sit.

### pr/target_events.py

The history of one PR target: `<target-dir>/events.jsonl`.

`pr comments` and `pr ci` (`cli.review_threads.main`, `cli.ci_check.main`,
which the `pr batch` CI and comments steps also run) file a `step_started` and
a `step_finished` (`step` `comments` or `ci`, `status` `done` or `failed`,
`exit_code`, None when the command raised) for every run that reaches its
trail, so hand runs, herdr runs and batch steps land in one history. The target
note command files a `decision`. The envelope is `core.run_events.record`'s;
`run` is the writing command's trail invocation and `item` the PR key
(`pr.needs_person.pr_key`). A branch with no PR files nothing, and neither does
a target directory that does not exist: the target lock creates it, and a
history never resurrects a pruned target. An append that fails warns once per
target on stderr and never fails the command.

## Batch

Running rebase, CI fixes, comments and self-review across many open PRs at once: otto-queue tickets for every queued step, scheduling, step processes, publishing, and the decisions a run waits on. Plain rebase is a light ticket; plain CI is unqueued.

### batch/autopublish.py

Run a publish child and, for `--auto-publish ff`, a fast-forward-only push.

`default_runner` writes a `$ <argv>` header before each child's output so a
failure's reason is read from that command alone (`last_command`).

`fast_forward` is the only remote write a schema-2 run makes. It reuses
`publish.plan` with closeout stripped to unlanded-only, then runs
`commands[0]` only when that argv is a plain `pr push --expect`. It never
force-pushes (`pr update --push-only`), never posts a closeout, and never
files an issue.

| Result | When |
|---|---|
| `skipped` | a drafted step is not `done`, the item has findings, local work no step vouched for, or the plan is not a clean fast-forward |
| `pushed` | `pr push --expect` exited 0; `remote_sha`/`published_sha` become the post-push local tip |
| `failed` | the push exited non-zero; `findings.record` of the classified failure (`failed_unknown`) |

### batch/events.py

NDJSON progress events for live consumers of `pr batch run`, and the run's history.

The state file is authoritative; events only save a consumer from polling it.
Every event `emit` prints is also appended, as the identical JSON line, to the
run's `events.jsonl` through `core.run_events`. That history is what a run
session shows; nothing reads it to decide what a run does. An append that fails
warns once per run on stderr and never fails the run (`core.run_events.append_or_warn`). An event naming no run
(`item_skipped_held`, printed before the run exists) is printed only.
`run_summary`'s `run` is the run view, filed under its `id`.

`step_log` is emitted only under `--verbose`; `run_summary` is the last line of every `run`/`resume` that settles.
`step_started` and `step_finished` carry the attempt's `log_path`.
`generated_dirt_restored` names tracked generated files the batch restored rather than raising `dirty_worktree`.
`item_skipped_held` is a PR a new `run` left out because an unfinished run still holds it.
`finding_created` is a schema-2 recording (`run`, `item`, `reason`, `step`, `detail`).
`commits_unrecorded` is a step whose new commits git would not list; the attempt's tip is stored instead.
`decision` is an operator verdict `pr batch note` appends to the history (`item`,
`finding` as `<reason>:<step>`, `verdict`, `reason`, `commands`); it is never
printed by a run and changes no item state. The latest per (`item`, `finding`) wins.
`latest_decisions` is `core.run_events.latest_decisions`.

### batch/findings.py

Map a v1 decision to findings (spec §3.1).

The one owner of "decision → finding", read by the scheduler, the report, and
`upgrade_v1`. A schema-2 run never opens a decision: `record` appends to
`Item.findings` and sets `needs_session` when any finding is `block` or `wait`.
Act-only findings leave the item to close `done`. `upgrade_v1` converts an
in-flight v1 run in place (one-way): open decisions map through `record`
except `publish` (v2 `_close` re-reads) and `interrupted` (step back to
pending); `with_ai` stays `None` so AI argv does not silently change.

| v1 decision | finding |
|---|---|
| `rebase_conflict` aborted, all classes `accept_theirs`/`regenerate` | `conflict_generated` |
| `rebase_conflict` else | `conflict_handwritten` (`data.classes`; `data.paused` when paused) |
| `rebase_refused` | `failed_unknown` |
| `step_review` + `stacked_on` | `stack_wait_base` |
| `step_review` + `one_sided`/`stale` | `stale_generated` |
| `step_review` with `ci_failing`/`ci_unfixed` | `ci_failing` (`data.checks_unverified` when present) |
| `step_review` with `open_findings` | `review_findings` (`data.severity` block if any open must-fix; `data.checks_unverified` when present) |
| `step_review` other | `failed_unknown` (evidence kinds in `detail`) |
| `comment_item` | `threads_need_human` |
| `dirty_worktree` | `dirty_worktree` |
| `failed` | `wrong_branch` / `worktree_collision` / `budget_exhausted` / `push_refused` / `failed_unknown` |
| `interrupted` | none |
| `publish` | `ready_to_push` and/or `closeout_owed` |

### batch/gc.py

Remove old `pr batch` runs once they are old enough; `pr gc` calls it.

Schema-3 runs are candidates only when `done` or `cancelled`. Pre-v3 driver
runs are not migrated: past retention they are reaped even if still running.
A run is kept for `review.gc.GC_STALE_DAYS` after its last save, or for
`review.gc.GC_FAILED_STALE_DAYS` when it kept work a person may come back for —
see `retention_days`. Removal goes through `batch.store.reap`, which takes the
run's resource as `GC` so a run some process holds is skipped rather than
deleted under it, and a run whose refs would not all delete is kept for the
next sweep. That retry is unbounded: a ref that can never delete (a
permissions problem, say) keeps the run, and warns, on every sweep. A leftover
`<id>.reaping` tombstone from a crash mid-reap is warned about and left in
place: deleting it from outside the lock would race a live reap that still
holds the flock on that directory's inode.

After the run sweep, orphaned `refs/pr-batch/<hex>` namespaces are dropped:
any namespace with no live claim (its writer still running, matched by pid and
start time) and no run referencing it. Repos are the union of claim
`repo_dirs`, run `ref_dirs`, and the machine's registered projects. A
namespace with no claim at all is orphaned by definition — the one gap is a
process that predates claims and is still fetching.

### batch/inbox.py

Apply one inbound request to a loaded run, and settle a run that is idle.

`apply_one` is the policy: a `Cancel` records `Run.cancel` — `kill` only
upgrades, `requested_at` is set the first time only — and a `Release` drops
one item, resolving its open v1 decisions as `released`. A cancel against
`DONE` is an error; against `CANCELLED` it is a no-op success. A release
against a finished run, an unknown or already-terminal item, or a running
item without `--kill`, is an error. `settle_idle` turns a recorded cancel
into `CANCELLED`, or every item terminal into `DONE`, and never promotes
`CANCELLED`. `Inbox` is what a caller holds: apply, settle, report.

`deliver` is the one path for `pr batch cancel` and `release`: it writes the
request, then either applies it in an `APPLIER` session or returns `queued`
when a live holder that drains will apply it. A request reported `queued` is
applied by that holder or its hand-off, or, if the holder dies, by the next
session to open the run.

### batch/live.py

What GitHub says about a run's repos now: the `github` section of `pr batch status`.

A run's state file holds what this machine saw when it last drove the run. A
PR opened, pushed, merged or closed since then, from another machine or by
hand, does not show in it. This module re-reads the viewer's open PRs in every
repo the run covers, using the search `pr batch plan` makes, and compares them
with the run's items.

| Key | Content |
|---|---|
| `checked` | true when GitHub answered. When false, `error` says why, or `skipped` is true under `--offline` |
| `viewer` | the login the search ran as |
| `repos` | the repos searched |
| `unchecked` | repos the run covers with no checkout found here, so not searched |
| `open` | how many open PRs the search found |
| `untracked` | open PRs the run has no item for: `pr`, `title`, `branch`, `head_sha` |
| `moved` | items whose GitHub head differs from the one the run last saw: `pr`, `run_sha`, `head_sha` |
| `closed` | keys of items no longer open on GitHub (merged or closed) |
| `owed` | open PRs with a step needed: `pr`, `needs` (step → reason) |

The needs are `pr batch plan`'s: an objects-only fetch of the origin tips,
counted without writing refs. A read must not take packed-refs.lock; a killed
status that wrote refs left a stale lock that blocked every later ref update.
Only `pr batch run` keeps a `refs/pr-batch/` namespace.

A checkout is found by the item's `repo_dir` first, then the current
directory. Either one counts only when its `origin` names the item's repo,
because a relative `repo_dir` saved by an older run resolves against whatever
directory the reader happens to be in.

### batch/live_status.py

What a schema-3 run's items and steps are doing now, read from the queue.

A schema-3 run submits otto-queue jobs and exits (`batch.orchestrate`), so
nothing in the run's own state moves a step off `pending` or an item off
`queued`: the queue is where a job is waiting, running, done or failed, and
`batch.ready` already decides readiness from it. `current` applies the same
reading to what the report says, so a consumer sees a running step as running.

Nothing is written back. `state.json` keeps what the run recorded; this is a
view built from the run and the queue's states for its jobs, passed in as
`step_stages.current` takes them so one read of the ledger serves both.

A step maps from the state of its newest job: RUNNING and DONE and FAILED as
they read, CANCELLED and TEMPFAIL as `interrupted`, QUEUED or no job as the
status the run recorded. An item still queued or waiting on the run's record
is `running` while any of its steps is, and `done` once every step it wanted is
done and it holds no finding; any other item keeps its recorded status. A run
saved before schema 3 is left as recorded, since its own scheduler wrote those
statuses.

### batch/model.py

The persisted shape of a `pr batch` run.

Enum string values are written to state files and NDJSON events, so they are
stable: renaming a member is free, changing a value is a schema break and
bumps `Run.schema_version`.

### batch/orchestrate.py

One-shot submit of ready batch jobs. Does not wait, sleep, or spawn.

### batch/outcomes.py

Turn what a finished step left behind into a step status and decisions.

`classify(..., fixing=True)` treats CI evidence as `ci_unfixed`. A read-only
CI step passes `fixing=False` and uses `ci_failing`.

A `failed` finding's `reason` is one of these, or a publish refusal from
`batch.publish.Refusal`:

- `ai_prompt_failed`: the step's AI prompt failed
- `review_orchestration_failed`: the review produced no review file
- `commit_failed`: a fix commit was refused by a hook
- `pre_push_rejected`: the pre-push hook refused, or uncommitted changes blocked the push
- `unanswered_handbacks`: `--finish --post` refused the summary because a thread handed to a
  person has no reply or settlement on GitHub; answer it with `pr comments`, then retry
- `lock_busy`: another `pr` run already owns the target
- `push_rejected`: the remote refused the push
- `worktree_collision`: the PR's worktree path holds a worktree on another branch
- `quota_exhausted`: the AI provider turned the step away on quota or a spend limit
- `owners_unconfigured`: `github.owners` is not configured, so every GitHub write was refused
- `mise_untrusted`: a hook could not run because a mise config in the worktree is not trusted
- `github`: GitHub could not be read
- `error`: anything the batch does not recognise

### batch/plan.py

Pre-flight: which of my open PRs need which batch steps.

One GraphQL search covers every repo. The only nested connections are the ones
the comments need requires — review threads, the newest few comments on each,
and the newest reviews and PR comments, each bounded and never paged. The
per-PR connections cost a few points of the hourly GraphQL budget; the thread
comments are priced per thread, about a point per hundred threads in the search,
and are read only as far as `pr.owed_feedback.THREAD_COMMENTS` — enough to see
whether anyone spoke after a settlement.

A read (`pr batch plan` / `status` / `report`) must not take packed-refs.lock:
a killed status that wrote refs left a stale 0-byte lock that blocked every
later ref update. It lists origin tips with `ls-remote`, fetches those SHAs
with no ref updates (`-c maintenance.auto=false -c gc.auto=0` and an empty
`--refmap`; FETCH_HEAD is written), and counts rebase need from the objects.
Only `pr batch run` keeps a private `refs/pr-batch/<hex>` namespace (claimed
before fetch so a killed run does not leak refs; `pr gc` drops one with no
live claim and no run).

### batch/publish.py

What a batch publish pushes, read from the tree, and the lease it pushes under.

Publish is the only thing in a batch run that reaches the remote. It fetches the
one branch, compares the local branch with origin's, and checks the remote is
still the head the batch planned from (`Item.remote_sha`):

| Tree | Command |
|---|---|
| the worktree stands on another branch than the item's | refuse: `wrong_branch` |
| the fetch failed | refuse: `fetch_failed` |
| the fix commit failed, or the worktree has staged changes | refuse: `unlanded_fixes` |
| a commit a step drafted is not on the branch, as itself, a patch-equivalent, or a replay `git.replay` can follow | refuse: `drafted_dropped` |
| origin is not `remote_sha` (somebody pushed) | refuse: `remote_moved` |
| refs not comparable | refuse: `not_comparable` |
| local == origin, or only behind | nothing to push |
| local is a fast-forward of origin | `pr push --expect <remote_sha>` |
| diverged, from a batch rebase whose start holds neither `remote_sha` nor a patch-equivalent of each of its commits | refuse: `not_incorporated` |
| diverged, a remote commit has no patch-equivalent, recorded replay, or matching author/date/subject locally | refuse: `not_incorporated_remote` |
| diverged | `pr update --push-only --expect <remote_sha>` |

`read_tree` is the publish-time reader: it fetches into
`refs/remotes/origin/<branch>`. `peek_tree` reads the same comparison without
moving that ref — `ls-remote` of `refs/heads/<branch>`, then
`batch.plan.fetch_objects` for the SHA — so a report can call `publish.plan`
without moving the lease the rebase trusts as last-seen.

Both pushes are `pr` commands leasing on `remote_sha`. Schema-2 runs do not
spawn a publish child: `--auto-publish ff` runs `commands[0]` when it is a
plain `pr push --expect`, and `session_report` prints the planned argv.
Closeout is a `closeout_owed` finding, not a post from this module.

### batch/queue_entries.py

Accept otto-queue tickets for batch steps, read their states, and cancel waiters.

The scheduler creates each queued step's ticket, holds the lease, and hands the
child the entry id and lease fd. A pid match against ticket rows is not used.

### batch/ready.py

Whether an (item, step) job may be submitted now.

Predicates join the run index (`Item.jobs`) with a live worktree + queue snapshot.
They do not submit, and they do not import `cli`.

### batch/report.py

The compact document `pr batch status` and a run's last line print.

One builder: `build` is the whole report.

| Section | Content |
|---|---|
| `run` | `id`, `status`, `active` (an indexed job is RUNNING in otto-queue, not a driver lock), `exit_hint`, `hint`, `pending_requests` (requests waiting in its inbox), `failed_requests` (`name` and `error` of each request a drain rejected) |
| `counts` | items by status |
| `items` | non-terminal items only: worktree, branch, `remote_sha`, `pre_rebase_head`, `stacked_on`, `base_ref`, step statuses, `wait_reason`; `pr batch status` adds `stages` |
| `github` | `pr batch status` only: what GitHub says about the run's repos now (see `batch.live`) |
| `sessions` | `pr batch report` only: per-PR findings and session commands (`batch.session_report`) |

On a schema-3 run `pr batch status` and `pr batch report` report `counts`, `items[].status`,
`items[].steps` and each session's `state` as the queue reads them (`batch.live_status`): a step whose newest job is RUNNING is `running`, a
finished one `done` or `failed`, and an item with a running step is `running`. The run's own
state records none of that. `--full` stays the raw run and carries the same reading as `live`.
It is built from the queue, not from `state.json`, so a consumer watching that file sees no
change for it; poll.

`items[].stages` is `{step: {name, index, total}}`, the stage each *running* step is in
(`batch.step_stages`). It is optional and additive, so `schema_version` does not move:
a consumer that does not know it ignores it, a step with no open stage has no entry, and
a run whose trail was pruned has none. `status --full --stages` carries the same reading as a
top-level `stages` (item key -> step -> stage), opt-in because it parses the trail on every call.

`exit_hint` is what `run`/`--continue` exit with for the run as it stands: 0 once
it is `done` or `cancelled`, 1 when it stopped without settling (interrupted —
`pr batch run --continue` it) or when a stored waiting v1 run has not been
continued, and null while an indexed job is RUNNING.

### batch/report_md.py

Markdown and stdout projections of a session report dict.

Rendered from the JSON only. Filing commands go in a trailing
"File follow-up issues (only on request)" block, never on the stdout line.
Each finding renders its reason, detail, files and log path.

### batch/requests.py

Typed inbound requests for a `pr batch` run: cancel, release, or malformed.

A request file without ``kind``, or ``kind: decide``, parses as ``Malformed``
naming that ``pr batch resolve`` was removed. ``to_dict`` always writes the
tag. ``drain_order`` puts every ``Cancel`` ahead of everything else (by name)
so a cancel never loses to a release queued beside it.

### batch/run_session.py

How to open a batch run's pi session, and the operator decisions recorded in it.

`recipe(run)` is the one owner of a run session's identity: session id
`batch-<run-id>`, name `batch <owner/repo> <run-id>`, working directory the
run's one checkout, argv `pi --session-id ID --name NAME`, and
`WORKBENCH_RUN_DIR` set to the run directory. A bare-repo container checkout
resolves to its default worktree via `git_layout.worktree_for`; the session
name still uses the container's directory. `SessionRecipe` is the printed
shape; every UI asks for this recipe rather than building the argv. The
checkout is `Run.checkouts`, or for a run saved before that field its items'
`repo_dir`. A run over more than one checkout or repo has no run session and
raises `RunSessionError`: herdr starts one run per machine and repo
(`ai/herdr/app/mods/_lib/batch_launch.js` `groupByRepo`), so that is the run a
UI ever asks about. A run with no items is named after its checkout's directory.

`note` appends one `decision` event (`item`, `finding` as `<reason>:<step>`,
`verdict`, `reason`, `commands`) to the run's `events.jsonl`, after checking
the finding is one a session for the item can show
(`batch.session_report.finding_keys`) and the reason is not empty. It takes no
lock and changes no run state: an item stops needing a person only when the
report stops deriving its finding. The latest note per (item, finding) wins
(`batch.events.latest_decisions`).

### batch/scheduler.py

Build a run from plan rows; emit request outcomes.

### batch/session_report.py

Per-PR session commands derived from findings and stored v1 decisions.

The builder shows; it never writes. Findings come from `Item.findings` plus
open v1 decisions via `batch.findings`. Commands are argv tuples.

Ordering: stack-topological on `stacked_on` (`after=[base]` while the base is
non-terminal), then severity (block > wait > act), then PR key.

Filing commands (`files_issue`) are never first, never `--track-all`, and
carry one `--track` per id. Run one only when the user asks.

Argv rules: bare `pr`; `--repo-dir` is an absolute PR worktree that exists;
never `repo_dir` plus `--branch` when that worktree is gone; never a relative path;
no `cd`, no `&&`, no `;`. Push `--expect` is the full 40-hex SHA.
`git -C WT` for direct git. Closeout is the bare `CLOSEOUT_COMMAND`
(`closeout owed per pr state`), never `CloseoutDebt.command` (which appends
`--track-all` when an issue is owed).

| Finding | Command | Action |
|---|---|---|
| `conflict_handwritten` | `pr update --fix --no-push --repo-dir WT` | `rebase` |
| `conflict_generated` | `pr update --fix --no-push --repo-dir WT` | `rebase_generated` |
| `stale_generated` | guidance note; the lease push stays in `commands` | |
| `ci_failing` | `pr ci --fix --repo-dir WT` | `ci` |
| `review_findings` | `pr review --self --fix --repo-dir WT` | `review` |
| `threads_need_human` | `pr comments --fix --repo-dir WT` | `comments` |
| `closeout_owed` | `pr comments --finish --post --repo-dir WT` | `closeout` |
| `ready_to_push` | `publish.plan` push argv | `push` |
| `push_refused` (`not_incorporated_remote`) | `pr update --push-only --expect SHA --repo-dir WT` | `push` |
| `wrong_branch` | `git -C WT switch <branch>` | `switch_branch` |
| deferred issue | `pr comments --finish --track ID… --post --repo-dir WT` (on request) | `file_threads_issue` |
| open review findings | `pr review --self --track ID… --post --repo-dir WT` (on request) | `file_review_issue` |

### batch/step_stages.py

The stage each running batch step is in, read from the trail.

A step runs as an otto-queue job, and the worker exports the job's entry id to
every process in its tree. `core.trail` records that id on each event
(`origin.queue_entry`) and `Job.entry_id` holds it on the run, so the two meet
without a new protocol: the open stage span among the events carrying a running
job's entry id is the stage that step is in.

Only a job the queue says is RUNNING is asked about, so a queued step has no
stage and a finished one keeps none. The trail is read once, and only when
something is running.

### batch/steps.py

The child processes a batch run spawns — `pr`, or `ci-check` for CI — and their worktrees.

Every step is its own process so concurrent steps share no interpreter state,
and each gets a new session with stdin closed: no prompt in any child can
reach a terminal, whether the batch runs under a server or in a shell.
Children run `--no-queue` because the orchestrator already submitted the job.

### batch/store.py

Where a `pr batch` run lives on disk; the only module that touches its state.

    <state_dir>/batch/<run-id>/state.json       authoritative run state
    <state_dir>/batch/<run-id>/run.lock         the run's resource lock (holder record carries role)
    <state_dir>/batch/<run-id>/events.jsonl     the run's event history (core.run_events, via batch.events); not state
    <state_dir>/batch/claims/<hex>.json         in-flight refs/pr-batch/<hex> ownership (plan.py)
    <state_dir>/batch/<run-id>/requests/*.json  the inbox: cancels and releases waiting to be applied
    <state_dir>/batch/<run-id>/requests/rejected/<name>  a request that failed to apply (<name> ends in .json)
    <state_dir>/batch/<run-id>.reaping          tombstone during reap; run_ids() ignores it
    <state_dir>/batch/<run-id>/logs/<slug>-<pr>-<step>-<n>.log     stdout and stderr of each step attempt
    <state_dir>/batch/<run-id>/logs/<slug>-<pr>-publish-<n>.log    output of each publish attempt

`state.json` is written only by a `Session` that loaded it under the run's
resource. The resource has no `WORKBENCH_RUN_LOCK` marker: a child neither
inherits it nor passes through it. Lock order is the run resource, then item
TARGETs, then CHECKOUT. Nothing is held per repo: several runs may cover one
repo at once, kept apart by their items' TARGETs. Every take is
non-blocking, so the order cannot deadlock. One exception: `pr gc`'s
dispatcher takes its own TARGET before `reap` takes run resources.

`reap` renames the run directory to the tombstone while still holding the
flock. `os.rename` moves `run.lock` with the directory; the flock stays on
the same inode, so the hold remains valid across the rename. `run_ids()`
skips names ending in `.reaping` because a tombstone still contains
`state.json`.

Hand-off. A request can land after a holder's last drain and before it
releases. The submitter's take is refused, so it reports `queued`. To
close that window, `session()` and `create()` check the inbox once the
lock is released, after a normal exit only. While requests wait, they open
the run again as an APPLIER whose own entry drain and finish apply them.

- A live holder that drains ends the loop. It held the lock when the request
  was written, so its own post-release check sees the request.
- A GC holder is retried along `core.run_lock.retry_delays`. A vacated
  record that already exhausted that budget inside the take is not: the
  hand-off warns at once. Once the outer delays are spent, the run and its
  pending count are named on stderr.

A submitter reports `queued` only when a live drainer refused it. So a
request reported queued is applied by that holder or a successor, unless the
holder dies. A dead holder leaves the request in the inbox for the next
session's entry drain. Each pass applies or rejects every request it saw, so
the loop ends.

### batch/target_report.py

What one PR target waits on, as the one-entry sessions document a run session reads.

`report(state, worktree)` is `{schema_version, sessions}` with at most one entry,
in `batch.session_report.SessionEntry`'s shape, so the reader of a batch report
reads it unchanged. It is read from the target's saved `pr` state only,
through `pr.needs_person`:

- threads that need a person (`threads_need_human`; each thread's id, outcome
  and summary in `data.threads`, and the ids in `detail`);
- the latest stored CI run's failing jobs (`ci_failing`; `data.jobs`, and the
  commit in `detail`);
- an owed closeout (`closeout_owed`).

Each finding carries its `pr.needs_person.next_command` on the worktree. With
no worktree there are no commands, and a note says so. Threads are settled one
at a time with `pr comments --settle`, which a note names with its verdicts.
An entry's `state` is `needs_session`, the batch item status the session
counts as waiting. No state, no PR number, or nothing found is an empty
`sessions`. `FINDING_KEYS` is every finding key this report can show.

### batch/target_session.py

How to open one PR target's pi session, and the operator decisions recorded in it.

`session_id(target_dir)` is `target-` plus the first 16 hex characters of the
SHA-256 of the target directory's name (`<repo-key>-<branch-slug>`). It has a
fixed length, is the same in every process and on every machine, and is always
a valid pi session id. The directory name itself is not one: its slug can be
empty or end in `_`, and it can run past pi's id budget.

`recipe(ctx)` is the one owner of a target session's identity:

- that id;
- the name `target <repo> <branch>`;
- the branch's worktree as the working directory;
- argv `pi --session-id ID --name NAME`, plus `--append-system-prompt NOTE` when
  documents are attached;
- env carrying the target directory (`WORKBENCH_TARGET_DIR`) and the expected
  session id (`WORKBENCH_SESSION_ID`), so nothing downstream re-derives either.

A branch with no worktree has no target session and raises
`TargetSessionError`.

Attached documents reach pi as a short system-prompt note naming their paths, not
as `@file` arguments: pi inlines an `@file` into an initial prompt, which starts a
model turn the operator did not ask for and repeats the whole file on every resume
of the same session. The note starts no turn, and a resumed session gets the
current one without a second copy in its history.

`note(...)` appends one `decision` event (`item`, `finding` as
`<reason>:<step>`, `verdict`, `reason`, `commands`; `run` is the writing
command's trail invocation) to the target's `events.jsonl`. Before it does, it
checks that the PR is the target's, that the finding is one the target report
can show (`batch.target_report.FINDING_KEYS`), and that the reason is not
empty. It changes nothing else: a thread is settled with
`pr comments --settle`, and a PR stops waiting only when the report stops
deriving its finding. The latest note per (item, finding) wins
(`core.run_events.latest_decisions`).

### batch/targets.py

Which `pr` target each batch item is, so a run can hold their locks and hand each child its own.

A batch run holds each unfinished item's target lock until that item is
terminal (`done`, `dropped`, `skipped_closed`), so a manual `pr` command on one
of its PRs is refused instead of interleaving with the batch's own step. Once
an item's worktree is known — assigned, or recorded by an earlier run being
resumed — the run holds that checkout's lock too, on the same stack, so it is
released with the target: a `pr` command run in the worktree on another branch
is refused as well, and the driver's own git writes there (restore, fetch,
reset) are covered by a lock rather than by luck.
A terminal item is one the scheduler never admits again, so `ItemHolds`
releases its lock while the run carries on, and the PR is free for manual work
at once.
Its children must get through those locks, and each only through its own: a
child is started with `WORKBENCH_RUN_LOCK` naming its item's target and
`WORKBENCH_RUN_LOCK_TREE` naming its item's checkout, and nothing else, so a
step for one PR cannot ride the batch's hold onto another. A child
started for an item whose lock was released takes its own.

The target is computed the way `pr.context` keys a run — the repo key read off
the checkout's `origin`, and the item's branch — so the lock the batch holds is
the one its child resolves. An item whose checkout has no `origin` has no
target: nothing can hold one for it, and its steps fail to resolve on their own.

### batch/watch.py

One tick of `pr batch watch`: submit ready needs, skip live jobs and busy/github.

### batch/watch_install.py

Render and load/unload the `pr batch watch` timer units.

`--install` writes a launchd plist or a systemd oneshot+timer that runs
`pr batch watch --once`. `--uninstall` removes those units and does not
cancel in-flight otto-queue jobs. Callers inject `write` / `load` /
`unload` / `remove` so tests never invoke launchctl or systemctl.

### batch/watch_state.py

Persist which watch holds have already been paged.

State file: ``state_dir()/batch/watch.json``. Missing file → empty paged.

## Work queue

The machine-wide queue for background work: the ledger that records every entry, the leases that say an entry's process is alive, the slots admission hands out, tickets, and the keys that stop paid work running twice.

### otto_queue/admission.py

The queue's admission policy: host room, class limits, and what a queue entry may start.

`QueuePolicy` is what `otto_queue.slots` asks, so "is there room" has one owner
(`room`). A queue entry is admitted by `admit_entry`: light and agent work on
count alone, heavy work on `room`. The class limits are
`class_limit`: heavy and agent entries per platform (`HEAVY_LIMITS`,
`AGENT_LIMITS`, overridable by `queue.heavy_max` / `queue.agent_max`), light
ones every core but one.

Host free memory (`MemAvailable`) and cgroup headroom are sampled apart.
`room` spends `batch.mem_reserve` and the job estimate only against the host
figure. A slice cap *is* the cap: requiring `cgroup_free >= estimate` on a
1.5G user slice never admits, because the worker already lives there.
Each cgroup's limit is the
tighter of its `memory.max` and `memory.high`. A caller may name the chain to
read (`read_host(cgroup=)`): the queue worker reads `workbench.slice`'s, found
by `slice_cgroup`. Reading only `/sys/fs/cgroup/memory.max` saw nothing on a
host whose cap sits on a nested user slice: the root cgroup has no limit file
there, so a 6.5 GiB `MemoryMax` was invisible to admission.

On macOS free memory comes from `vm_stat` (free, inactive and speculative
pages); there is no pressure reading there.

`core.job_slots` is a different concern and stays apart: it bounds how wide one
already-started run may go (a `pr` command's own parallelism), not whether the
machine may start another unit. Light class limits borrow its `pool_size` only
for the core count.

The budget (`batch.mem_reserve`, `batch.cpu_pressure_max`, `batch.mem_pressure_max`)
is the machine-wide `BatchConfig`, never a repo's.

### otto_queue/guard.py

Quote-safe decision for whether an agent bash command must go through otto-queue.

`cli_main` is the process entry: exit 0 with the reason on stdout means refuse,
1 means allow, 64 means usage. Wrappers, quotes and git hook flags are handled
here so the two harness guards cannot disagree.

### otto_queue/heavy_argv.py

Classify an argv as one of the workbench's heavy compute commands.

Pure: no I/O. Shared by `otto_queue.hogs` and the Task 7 bash-guard matcher.
`gh` is in `lib/heavy_commands.sh` but is not compute, so it never matches.

### otto_queue/heavy_repos.py

Whether *cwd* is a repository listed in `queue.heavy_repos`.

The name is the parent of `--git-common-dir`, matching `queue-guard-check`.

### otto_queue/hogs.py

Untracked heavy processes: the hog scan `QueuePolicy` refuses HEAVY on.

A hog is a live process matching `heavy_argv.heavy_name` that is not this
process (or an ancestor), not a descendant of a running HEAVY ledger row, and
not in an `otto-queue-<id>-` / `otto-queue-ticket-<id>-` cgroup whose id is a
running HEAVY entry. Linux reads `/proc`; macOS runs `ps`. A scan error is
empty, never a crash.

### otto_queue/hold.py

In-process ticket hold: admit a nested class without running a command.

`hold_ticket` is what a compute boundary (commit, push, verify) uses when the
work stays in this process. It waits for a slot, yields a `HeldTicket` whose
`env` and `wrap_argv` the caller merges into child subprocesses, and records
the caller's exit status. A parent that already covers the class
(`nested_bypasses`) yields a no-op hold: no ledger row, identity wrap.

`HOLD_WAIT_S` matches `DEFAULT_WAIT_S` (one hour) so a nested heavy hold
waiting behind slow pre-push hooks does not drop its FIFO place at fifteen
minutes while outer `pr` runs already wait unbounded.

### otto_queue/holders.py

Who holds a class's slots, for how long, and whether they are making progress.

A waiter used to see only "all slots taken". `holders` names each running entry
of the class and how long it has held its slot (`phrase`), and `Holder.stuck`
marks one whose process tree has used no CPU and started or ended no process for
`queue.stuck_holder_minutes`. `otto-queue cancel --stuck` stops those on request;
nothing cancels one by itself.

Progress needs memory, so each look at a holder is recorded in
`queue/progress/<id>.json`: the tree's CPU seconds and pids, and when either last
changed. Whoever looks (a waiter, `status`, `cancel --stuck`) reads the record,
compares and rewrites it, so several waiters share one history.

ceiling: idleness is counted from the first look that recorded a holder, not from
when it went quiet, and a holder nobody looks at is never flagged. Upgrade
trigger: if a holder is seen stuck for much longer than the threshold before any
look, have the worker poll running holders on its own tick.

### otto_queue/job.py

The process that runs one job: `otto-queue job-exec ID --slot-fd N`, started by the worker.

The worker admits the job and starts this process holding the admitted slot:
the descriptor is inherited, so the slot stays held exactly as long as this
process lives, whether or not the worker does. Here the job's lease is taken,
then the row moves to `running`, so only one copy of this process ever runs a
job — a second, started by a worker that restarted, finds the lease held or the
row no longer `queued` and leaves. The command runs in its own session with
stdin empty and its output appended to `queue/logs/<id>.log`. `otto-queue
cancel` sends SIGTERM to this process, which forwards it to the command's group.

When the command exits, this process records the result itself, so a worker
that died meanwhile loses nothing:

| Exit | Recorded |
|---|---|
| 75, before the job has run `MAX_JOB_ATTEMPTS` times | `queued` again, `not_before` = now + `retry_delay(attempts)`, the 75 kept as `exit_status` |
| 75 on the last attempt | `tempfail` |
| anything else | the state `state_for_exit` gives; a cancelled entry stays `cancelled` |

A runner killed while its command runs takes the command with it
(`die_with_parent`, Linux), and the row is re-queued: the job runs again, once.

ceiling: that covers the command itself, not what it started, and not macOS,
where a killed runner leaves its command running untracked. An uncaught SIGTERM
outside the relay window (after mark_running before forwarding_signals, or
after run_child before _record) re-queues the row and the job may run again.
Upgrade trigger: if a job is seen running twice, or a descendant outlives its
runner, signal the command's whole group from a reaper that finds the orphan.

A waiter with no worker (`otto_queue.ticket.adopt_job`) runs a job through
`run_leased(foreground=True)`, holding a slot it was admitted to itself. Its command
stays in the waiter's group with the terminal and does not die with it.

### otto_queue/keys.py

Idempotency keys: the identity that makes two requests for paid work the same request.

A review or a comment pass costs about $1–13, so the same one for the same
inputs runs once. A request whose key matches a running entry joins it, and
one matching a `done` entry gets its result (`otto_queue.ledger`). There is no
time window: the inputs are the whole identity.

| Field | Normalised as |
|---|---|
| action | inner whitespace collapsed (`review`, `review --self --fix`, `comments`) |
| repo | `owner/name`, lowercased — GitHub compares it case-insensitively |
| PR | a positive integer |
| head and base SHA | full 40- or 64-hex, lowercased; an abbreviation is refused, since two abbreviations of one commit would be two keys |
| focus | whitespace collapsed |
| effort, model | stripped; effort lowercased |
| tool version | `core.version.tool_version()` unless given |

An absent flag and an empty one are the same. Callers pass *resolved*
values — the effort and model the run will actually use, not the flags as
typed — or a default spelled out and a default left implicit become two keys
for one run.

The key is `review:` plus the SHA-256 of the fields' canonical JSON: fixed
length, and it does not put focus text into `otto-queue status`.

### otto_queue/lease.py

An entry's liveness: an `flock` on `queue/leases/<id>.lock`, held by the entry's process.

The kernel drops a flock when its holder exits for any reason, SIGKILL
included, so a live entry whose lease can be taken is orphaned. There are no
heartbeats or wall clocks to go stale. A ticket holds its lease from the
moment it is accepted, waiting included; a job holds one only while it runs.

A lease is taken inside the transaction that inserts its row, so no reader
ever sees a live ticket whose lease is not yet held. A missing lease file
therefore reads as orphaned. Anything else that stops the probe (permissions,
a filesystem without flock) reads as held, because reaping on uncertainty
would fail work that is still running.

The worker holds `queue/worker.lock` the same way for its whole life
(`take_worker`); `worker_alive` is how `submit` and tickets know one is
running.

### otto_queue/ledger.py

The per-machine ledger: one SQLite file holding every entry the queue has accepted.

`state_dir()/queue/queue.db`, stdlib `sqlite3`, in WAL mode, so a reader
(`otto-queue status`) never blocks a writer. A connection is opened per
operation and closed after it, so no process holds the file between calls —
an idle holder blocks WAL checkpoints, and each retry needs a fresh connection.
A read-modify-write runs under `BEGIN IMMEDIATE`: two processes deciding
about the same key are serialized by SQLite's own write lock. SQLITE_BUSY,
SQLITE_LOCKED and SQLITE_PROTOCOL (including a `locking protocol` message
with no code) are `LedgerBusy`; every operation retries them with jittered
backoff for `TRANSIENT_RETRY_S` on a fresh connection, a write as a whole.
`reap_orphans` reads first and takes a write transaction only when it found
an orphan, so idle waiters do not hammer `BEGIN IMMEDIATE`.

Schema changes are additive only. `MIGRATIONS[n]` takes a ledger from version
n to n+1. Each statement creates something that did not exist or adds a
column — never renames, drops or repurposes one — and a test holds every
statement to that. The stored version is checked on every open:

| Stored version | What open does |
|---|---|
| older than this code | applies the missing migrations and records the new version |
| this code's | nothing |
| newer (newer code on this machine, mid-sync) | uses it as it is; never writes the version backwards |
| not a number | refuses with `LedgerError` |

A newer ledger is safe to use because every reader names its columns and
every new column is nullable or defaulted. A row whose kind, class or state
this code does not know was written by newer code, and readers skip it rather
than crash.

`resolve` is where idempotency lives. A keyed request matching a `done` entry
is REUSED (its recorded status is the answer, and nothing runs). One matching
a live entry is JOINED. Anything else, or any request with `force`, is a new
`queued` row: a ticket's row holds its lease from the same transaction. Only
`done` counts as already done; a failed, cancelled or tempfail entry is run
again. Orphans are reaped first, so a dead holder's row is not joined for
long: the joiner reaps it and resolves again. An orphaned ticket becomes
`failed` with no exit status, and an orphaned running job goes back to
`queued` for the worker, until it has run `MAX_JOB_ATTEMPTS` times, when it is
`failed`. A job that exits 75 is put back by `requeue` with `not_before` set;
`next_job` does not offer it before then. `label` is an optional display
string stored beside `not_before`; `resolve` never matches on it. Only the retry-rank
inheritance of an unkeyed ticket compares it, beside cwd and argv.
`subject`, `action` and `terminal` are optional structured facts about the work
(`owner/repo#N`, the `pr` subcommand, the herdr pane); they are never used to match.
`resolve(reuse=False)` joins a live entry but never answers from a `done` one.
`claim_as_ticket` converts a still-queued job into a ticket for the process
that holds its lease while `submit --queue-only` withdraws it.

Compaction (`compact`, run by the worker) prunes terminal rows past a
retention, keeping the newest `done` row of each key, and truncates the WAL
with `wal_checkpoint(TRUNCATE)`, so the WAL does not grow without bound under
readers that never let the last-close checkpoint run.

### otto_queue/model.py

The queue's vocabulary: what an entry is, which class it runs in, and the states it moves through.

Every value here is persisted in the ledger, so the enums' string values are
stable. A machine mid-sync runs old and new code against one file, so a value
is added, never renamed or removed — the rule the schema follows too.
A `label` is display-only: `status` shows it in place of the command; it is
never used to match entries. `subject` (`owner/repo#N`), `action` (the `pr`
subcommand) and `terminal` (the herdr pane) are optional facts about the work;
they are never used to match entries either.

| State | Meaning |
|---|---|
| `queued` | accepted; waiting for a slot (ticket), or for the worker or its retry time (job) |
| `running` | admitted and started; its lease is held |
| `done` | exited 0 |
| `failed` | exited non-zero, could not start, or its holder died (no exit status) |
| `cancelled` | stopped by `otto-queue cancel`, or Ctrl-C while waiting |
| `tempfail` | exited 75 (EX_TEMPFAIL), or never got a slot: its resource was busy, which is not a failure |

### otto_queue/paths.py

Where the queue keeps its files: `state_dir()/queue/` holds the ledger, `leases/`, `slots/`, `logs/`, `progress/` and `worker.lock`.

Resolved per call, never at import, so a re-pointed `WORKBENCH_STATE_DIR` is
seen by every reader.

### otto_queue/slots.py

Slots: how many entries of each class run at once on this machine, held as flocks.

Each class has `policy.limit(class)` slot files under `queue/slots/`. An
admitted entry holds one with a non-blocking `flock` for as long as it runs,
and the kernel drops it when the holder exits, SIGKILL included, so a crashed
ticket cannot strand capacity.

Whether there is room is not decided here. The caller passes a `Policy`
(`otto_queue.admission.QueuePolicy`), which owns the limits and the host check;
this module only counts and holds. `try_admit` runs under `admit.lock`, taken
through `core.flock_wait`, so sampling the host and claiming a slot are one
step machine-wide. The lock serialises samples but does not account for
memory a just-admitted entry has not allocated yet: the next waiter can
still see the same free gigabyte. If that lock cannot be had within
`ADMIT_LOCK_WAIT_S`, the claim goes ahead without it: the slot flocks still
bound the count, and only the host check can race.

### otto_queue/stuck.py

When a queued job is stuck: worker alive, could admit, never claimed.

A live worker polls every second and starts the oldest job it can admit.
Tickets wait behind that job while `worker_alive` is true, so a worker that
holds the lock and never claims a job it *could* start leaves every heavy
ticket sitting until something else kills the waiter. That is not a busy
queue, and it is not a job waiting on host pressure: tickets skip a job
`try_admit(host_room=True)` would refuse (`otto_queue.ticket._waiting_ahead`).

Observed 2026-11 through pi's `job_start`: a maintenance job queued 10h with
the worker process up and 0/2 heavy running; `pr review` and `pr create`
waited until a harness timeout cancelled them. A later incident was PSI
blocking admit, misread as this wedge; skipping the un-admittable job is
the fix, not raising `UNCLAIMED_S`. `--no-queue` is not the retry for a
true wedge.

Upgrade trigger: if a healthy worker can leave an *admittable* job unclaimed
longer than `UNCLAIMED_S` with empty slots (a start delay we have measured),
raise it.

### otto_queue/submit.py

Submit: record a command as a durable queued job and return its entry id.

`otto-queue submit` returns as soon as the job is queued and never runs the
command here unless asked (`--run-here`): unattended work (scheduled
maintenance and its auto-tasks) outlives the process that asked for it, and a
caller that wants the result follows up with `otto-queue wait ID`.

1. `Ledger.resolve` records a `queued` job, or answers from an entry with the
   same key as a ticket would: a `done` one is reused (unless `reuse` is off), a
   live one joined.
2. `otto_queue.supervisor.wake` starts the worker and confirms it. With a
   worker the job is handed over: queued, or a joined live entry left running.
3. With no worker (no supervisor installed, no user bus) the mode decides.
   `SubmitMode.ADD` (the default) leaves the job queued and says so, so it
   stays queued until a worker starts or someone waits on it. `RUN_HERE`
   (`--run-here`) runs it here by `otto_queue.ticket.adopt_job`, which keeps it
   a job until it starts; no slot within `DEFAULT_WAIT_S` returns 75 and leaves
   it queued. A job a worker took in the meantime is left to it, and joining a
   live ticket waits for its status, re-running the work if that ticket ends
   without one. `QUEUE_ONLY` (`--queue-only`) joins a live entry at 0 without
   waiting or cancelling, returns a `done` entry's status, and cancels a job
   this process created (`NEW`) instead; `submit` then returns 69
   (EX_UNAVAILABLE) having run nothing. A job it only joined stays queued for
   the next supervisor start. That is for a caller that has its own way to run
   the command when there is no worker and must not block on it, such as
   maintenance's auto-task agents (`maintenance/bin/run-due-auto-tasks`).

A ledger that cannot be opened runs nothing under `ADD` or `QUEUE_ONLY` (69);
under `RUN_HERE` it runs the command unqueued, as a ticket does. One that stays
busy returns 75. Exit 75 from a command run here is returned, not retried:
there is no worker to retry it.

### otto_queue/supervisor.py

The worker's supervisor, and the cgroup its jobs run in: systemd on Linux, launchd on macOS.

`otto-workbench sync` installs the units (`lib/queue_worker.sh`); this module
only starts the worker and wraps a job's command.

| | Linux | macOS |
|---|---|---|
| Worker | `otto-queue-worker.service`, a systemd user service | `com.otto-workbench.queue`, a launchd agent |
| Started by `wake` | `systemctl --user start --no-block` | `launchctl kickstart gui/<uid>/…` |
| A job runs | in a transient scope in `workbench-agent.slice` or `workbench-heavy.slice` | as the worker's child, in its own session |

`wake` confirms the worker by its lock (`otto_queue.lease.worker_alive`), not
by the start command's exit status. Starting a unit that is still running out
its idle exit is a no-op that exits 0, so the start is issued again every
`RESTART_EVERY_S` until the lock is held or `confirm_s` has passed. A start
still in flight at that deadline is waited out, so the worst case is
`confirm_s` plus one start-command timeout (`core.timeouts.LOCAL`). A start
command that fails outright (no unit installed, no user bus) is reported at
once.

A job's scope is `systemd-run --user --scope`, not a transient service: a
scope's process is started by systemd-run itself, so the job runner inherits
the admitted slot's descriptor, and stopping the worker unit does not stop it.
`OOMPolicy=continue` keeps an OOM kill to the process the kernel chose, so the
runner survives to record it. systemd 252 and older reject that assignment on
a scope; those releases don't stop the scope on OOM anyway, so the wrapper
omits the property when the probe rejects it. Slice names use systemd's `-`
hierarchy on purpose: `workbench-agent.slice` and `workbench-heavy.slice` are
children of `workbench.slice`.

### otto_queue/ticket.py

Tickets: run a command in this process once the queue admits it.

`run_ticket` is what `otto-queue run --ticket` does. Interactive callers (a
Herdr pane, a CLI call) use it because the work stays in the caller's
terminal: visible, interruptible, and dying with the pane, exactly as it does
unqueued. What the queue adds is that the work waits its turn, counts against
the machine's budget, and runs once per idempotency key.

1. **Resolve.** `Ledger.resolve` either answers a keyed request from an entry
   with the same key or records a new `queued` row holding its lease. A
   matching `done` entry returns its recorded status without running. A
   matching live entry is joined: the ticket waits for it and returns its
   status. Reaching `wait_s` while the holder is still live returns 75 without
   cancelling it. `force` skips the match. A joined entry whose holder died is
   not a result: the ticket resolves again and, finding nothing live, runs the
   work itself.
2. **Wait.** Polls start at `POLL_S` for `FAST_WAIT_S`, then back off
   geometrically to `POLL_CAP_S` (jittered ±20% so waiters do not lockstep;
   the interval resets when the wait reason or joined state changes). A sleep
   never runs past `wait_s`. A waiter that is not first only reads the head of
   the queue each poll and reaps orphans at most every `REAP_EVERY_S`; the first
   waiter reaps, then asks `otto_queue.slots.try_admit` with `host_room=False`:
   a ticket is already in-process work, so memory and CPU pressure do not hold
   it. Production `QueuePolicy` therefore admits on count alone; a policy that
   still refuses for MEMORY or CPU is fail-fast (tempfail 75) rather than
   waited out. A queued job the worker cannot admit (host pressure) is not
   ahead of a ticket. An older job the worker *could* admit but is not
   claiming is fail-fast (`stuck`, exit 1): waiting will not start it. The first wait prints a
   short block naming the entry and how to check or cancel it; later waits
   print only when the kind of reason changes,
   at most once per 30s, with no changing numbers. Admission after a wait
   prints how long it took. `LedgerBusy` after the ledger's own retries is
   printed once (`ledger busy; still waiting`) and is not a crash: the ticket
   keeps waiting until `wait_s`, then returns 75. `cancel`, Ctrl-C, or a
   `SystemExit` from a stop handler while waiting ends the ticket with that
   exit status (130 when none is given). Reaching `wait_s` with no slot records
   `tempfail` and returns 75 (EX_TEMPFAIL), so a caller can tell "never got
   room" from a failure.

3. **Run.** The row moves to `running`, and the command runs through
   `core.signal_relay.run_child(foreground=True)`: stdio inherited, the
   terminal's Ctrl-C and hangup reaching it directly, SIGTERM (`otto-queue
   cancel`) forwarded. Its exit status is recorded (75 as `tempfail`, never a
   failure) and returned. Recording retries inside the ledger; if it still
   cannot be written, the command's exit status is returned anyway, never
   replaced by an infrastructure error. A crash while recording is logged and
   the original exception is re-raised.

`LABEL_ENV`, `WAIT_ENV`, `SUBJECT_ENV` and `ACTION_ENV` are the names
`cli.queue_gate` and `pr batch` use to pass a display label, wait bound, and
structured subject/action into a ticket they construct. `run_ticket` does not
read them: the `otto-queue run` flags stay the only input to the CLI.
`HC_TERMINAL_ID` is different: `TicketRequest.entry` copies it onto the row as
`terminal` when it is set, so a ticket started from a herdr pane records which.
A queued job joined with no worker alive is run here by `adopt_job`, which keeps
it a job: it waits for a slot holding no lease, so a ticket killed before the job
starts leaves it queued; once admitted it takes the job's own lease and runs the
command in this process group, output to the job's log.

A `lockless` light ticket (a command that takes no lock, so nothing joins or
shows its row: the board's listing poll) that gets a slot at once runs without a
ledger row: `_run_light` claims the slot, runs the command and releases it, so a
poll costs no SQLite write. It sees no `OTTO_QUEUE_ENTRY`, as under an
unopenable ledger. A light ticket that holds a lock, that finds every slot
taken, or that names an idempotency key takes the ledger path below, which
queues, joins and reuses as before.

The command sees `OTTO_QUEUE_ENTRY`, its entry id, and `OTTO_QUEUE_CLASS`.
A ticket whose parent already covers its class (`nested_bypasses`) runs its
command directly: a nested heavy ticket under a light parent still queues.
A parent that already holds the lease can hand
it to this process by fd: `adopt` verifies the fd is that entry's flock and then
takes the same `run_claimed` path. `cli.queue_gate` does this when `ADOPT_ENV`
and `LEASE_FD_ENV` are set; a refused adoption records a new ticket instead.
When the ledger stays busy past the open deadline, or stays unreachable for the
whole wait, the ticket returns 75 without running. When the ledger cannot be
opened at all, the command runs unqueued with a warning. The queue's absence
degrades to today's behaviour, never to work not done.

ceiling: the ticket process, not its command, holds the lease and the slot, so
a ticket killed with SIGKILL while its command runs leaves the command running
untracked and its row `failed`. Upgrade trigger: if a command is seen outliving
its killed ticket, have the child inherit the lease and slot descriptors.

### otto_queue/wait_report.py

Quiet wait notices for a ticket that has not yet been admitted.

The first wait prints a short block naming the entry and how to check or
cancel it. Later waits print only when the *kind* of reason changes, at most
once per `REPEAT_S`, with digits stripped so a wobbling metric is not a new
line. Admission after a wait prints how long it took. Output is append-only
even on a TTY: an in-place `\r` status is skipped so the reporter stays a
pure, testable clock-and-notify object.

`reason_kind` classifies the wording `otto_queue.admission` and the slot/queue
gates produce; those strings remain the owner of why a wait happened.

### otto_queue/waiter.py

Wait: block until a queue entry ends and answer with its status.

`otto-queue wait ID` is the second half of `otto-queue submit`: submit records
a durable job and returns its id, wait follows it. A waiter holds nothing the
entry depends on, so one that dies or times out loses no work — wait again with
the same id. It prints where the output goes first: a job's log file, or the
terminal that started a ticket.

A queued job with no worker alive is run by the waiter itself
(`otto_queue.ticket.join` adopts it), so waiting cannot outlast every worker.
Timing out returns 75 and leaves the entry as it was. Ctrl-C propagates and
leaves the entry as it was; `otto-queue cancel` is what stops an entry.

### otto_queue/worker.py

The worker: starts queued jobs as slots free up, and exits once the queue has been idle a while.

Started by its supervisor (`otto_queue.supervisor`): by `submit`, and at boot
or login so jobs a crash left queued drain. One runs per machine: a second finds
`queue/worker.lock` held (`otto_queue.lease.take_worker`) and leaves.

Every `poll_s`:

1. orphans are reaped: a job whose runner died goes back to the queue;
2. runners that exited are checked. One that left its job `queued` with its
   attempt count unchanged never started it (a missing interpreter, a refused
   scope), and that job is failed rather than started again every poll;
3. for each class, the oldest job whose retry time has come is started while it
   is the class's oldest waiting entry (`first_waiting(jobs=True)`: an older
   ticket goes first) and `otto_queue.slots.try_admit` grants a slot. The runner
   (`otto_queue.job`) inherits the slot's descriptor and the worker closes its
   own copy, so the slot is held exactly as long as the runner lives;
4. the ledger is compacted when it has not been for `COMPACT_EVERY_S`.

The worker leaves once no job has been queued (retry pending included) or
running for `idle_s`. It releases its lock first and then looks once more: a job
submitted between its last look and the release was handed to it by a `submit`
that saw its lock held, and would otherwise wait for the next wake.

Runners run in their own sessions (macOS) or scopes (Linux), so a worker that is
stopped or crashes leaves them running, and each records its own result.

## Board

The PR board's document: facts, lanes, badges and columns, assembled from listing, status and owed phases.

### board/cache.py

Per-repo board cache: listing, status and owed JSON under cache_dir("board").

### board/columns.py

Classify a PR row into team / mine lanes and issue badges.

Python emits both the resting lanes and the reviewing overrides; a client
picks ``lanes.*_reviewing`` when its terminals show a review running (Team:
In Progress). A queued review is Team In Queue; Mine shows a running review
under In Review and leaves a queued one in its resting lane. A draft is not
a lane.

### board/document.py

Assemble the PR board document from listing, status and owed phases.

`build` always returns a document. Per-checkout failures live on
``repos[].error``; ``--if-changed`` matching the current stamp returns the
unchanged envelope. The stamp hashes canonical JSON of the document without
``stamp`` and every ``fetched_at`` and ``cached_at``.

### board/flight.py

Single-flight for concurrent `pr board` of the same checkouts.

Herdr windows and copies poll the same board; without a lock each process
recomputes listing, status, or owed on its own. Waiters take one flock per
`(checkouts, phase, offline)` and serve the leader's memo when the request
matches, so a second poll is a wait rather than a second GitHub round-trip. A
memo younger than the phase's freshness window is served too, so a poll landing
just after another window's does not recompute either.

### board/github.py

GitHub REST listing and GraphQL status fetches for the PR board.

Listing is one paginated REST call per slug. Status is aliased GraphQL
``pullRequest`` fields, fifty numbers per request, with ``owner`` and ``name``
as variables. A pool of four runs those batches; a failed batch is partial
and its numbers stay unhydrated.

### board/locks.py

Whether something is working on a PR right now, in the words its badge shows.

``lock_of(repo_key, branch, worktree)`` is the board's one answer. A live ``pr``
run on the branch's target (``core.run_lock.live_holder`` over
``pr.target.target_dir``) wins and reads ``Locked · pr <subcommand>``; else a
live interactive session in the branch's worktree (``core.session_lock.holders``)
reads ``Locked · <Pi|Claude> session``; else None. Only the first two words of
the run's recorded command are shown: the full argv carries paths and body text.

### board/model.py

The PR board's vocabulary: schema version, lanes, badges, and row facts.

Stdlib only. Enum string values are the wire spellings; renaming a member is
free, changing a value is a schema break. Optional fields do not bump
``schema_version``; removing or renaming a field a live consumer reads or
changing a type does, and enforcement comes from ``SCHEMA_VERSIONS`` being
allowed to shrink. Dropping a feature-gated field together with its feature
and its sole consumer needs no bump when older copies already degrade on the
missing feature.

### board/owed.py

Comments-owed map from a comments-only `batch.plan`.

Each owed PR carries the plan row's head SHA so a later document can drop a
stale reason.

### board/precheck.py

Stat-only pre-check for an offline board document.

Mirrors ``review.listing.document``: a fingerprint of every input is taken
before the reviews walk, so a change during the walk shows on the next poll
instead of being masked. The document stamp still hashes the document; this
module only decides whether that walk can be skipped.

### board/presentation.py

How a board row reads: the slots every PR view draws, decided once.

`present` turns a `Row` into a `Presentation`: the ref, title, state tags,
author, branch, stats text, problems, and the status slots (review running,
batch, CI, review decision), plus the ordered badge lists a card
(``badges``) and a compact row (``row_badges``) draw. Cards and compact rows
never carry a ``pass`` status; positive state (CI passing, Approved, a
finished batch) is for the detail's ``ci``, ``decision`` and ``busy`` slots.
*reviewing* and *batch* are what a client's terminals and batch run know;
the board document passes neither. Clients draw it as is
(``_lib/pr_status.js`` ``presentationOf``, which only re-splices the live
review and batch slots).

### board/queue.py

Read live review entries from the otto-queue ledger for the PR board.

A missing, locked, corrupt, or old-schema ledger is no queue info, not an
error. The board never writes the ledger and never waits out SQLITE_BUSY.

### board/reviews.py

Join `pr review` listing rows onto GitHub PR records.

Listing rows may be `review.listing.ReviewRow` objects or the dicts that
document emits; field names are snake_case.

### board/rows.py

Assemble board rows from the merged cache, reviews listing and busy set.

Each row merges the listing and status cache entries, marks the viewer's own
PRs, and attaches the lanes and issues from `board.columns` plus any owed or
busy state.

## AI backends

The provider plumbing every AI call goes through — backend selection, streamed events, usage accounting, and quota.

### agent/backend.py

AI backend abstraction layer.

Dispatches preflight(), prompt(), invoke_agent(), and invoke_fix() to the
correct backend (Claude Code CLI or Pi CLI), selected by the AI_BACKEND env var
or the ``agent.backend`` config key.

There is no default. Both CLIs are installable and either is a plausible choice,
so a machine that has not said which one it runs is unknown rather than assumed
— the same reasoning that leaves ``issues.provider`` unset rather than guessing
Linear. A default here is not a convenience: it silently sends every review, fix
and rebase-resolve to one vendor's CLI, with its flags, its auth and its billing,
and the only symptom is that the other one was never called. Dispatch raises
instead, naming both the env var and the config key. The env var wins where both
are set, so a one-off run can override the machine's standing choice without
editing config.

Every entry point takes a required `cwd`, because a backend CLI inherits the
launching process's working directory unless it is told otherwise. An agent
given write access would then edit whichever worktree the session happened to
start in rather than the one being operated on. `add_dirs` is not a substitute —
it maps to `--add-dir`, which widens the set of directories the agent may touch
and has no way to narrow it. `prompt()` rejects the call at the signature,
`invoke_agent`/`invoke_fix` raise on an empty or non-existent `cwd`, and a test
fails the build on a new call site that omits it.

Every call made through here appends one record to the usage ledger, so what a
run cost is answerable without instrumenting the call site — see `ai_usage`.

**Failover.** A call carrying ``backups`` (`AgentInvocation.backups`, or the
``backups`` of `prompt_result`) is tried on the next model when the one before
it fails with a provider-side error — quota, overload, a 5xx, or a model the
provider does not serve (`agent.failover` owns which failures those are).
`invoke_agent_result`, `invoke_fix_result` and `prompt_result` return a
`FailoverResult` naming the model that served; `invoke_agent`, `invoke_fix` and
`prompt` are the same calls answering only the exit code and text. Each attempt
is its own ledger row, written from that attempt's own log before the logs of
the attempts before it are merged back in front of it.

### agent/backend_claude.py

Claude Code CLI backend for agent.backend.

Implements unservable(), prompt(), invoke_agent(), and invoke_fix() by
building `claude -p` commands and running them as subprocesses.

A failure is logged from whichever stream carried the detail, and from the exit
code alone when neither did. `claude -p` reports some failures on stdout with an
empty stderr — a usage limit is the common one — so a stderr-only error message
prints nothing at all and leaves the caller reporting a bare exit code with no
reason attached.

### agent/backend_events.py

Normalized event parsing for AI backend JSONL streams.

Provides a common StreamEvent and parsers for both Claude Code's
stream-json format and Pi's --mode json format, so stream_progress()
works identically regardless of backend.

### agent/backend_pi.py

Pi CLI backend for agent.backend.

Implements unservable(), prompt(), invoke_agent(), and invoke_fix() by
building `pi` commands and running them as subprocesses. Which `pi` runs is
`agent.pi_binary.resolve`'s answer for the call's cwd, never a bare PATH lookup,
and the model is checked against that same binary's catalogue. How it starts is
`PiBinary.spawn`'s: under a node that is not a mise shim, so the repo the agent
works in cannot rewrite pi's own environment through its mise config.

invoke_agent and invoke_fix use RPC mode (--mode rpc) for bidirectional control:
  - Budget enforcement via accumulated message_end costs + get_session_stats
  - Clean abort via {"type": "abort"} instead of SIGTERM
  - Claude-compatible result records written to session logs
  - A response with success:false on prompt or parse ends the run and is
    reported, instead of being waited out

prompt() uses print mode (pi -p) for simplicity.

Tool allowlists:
  --tools is a membership filter over every registered tool, built-in and
  extension alike, so naming a tool this machine does not have costs nothing.
  The non-built-in tools come from the operator's installed Pi extensions, not
  the template; a machine without them simply runs with the built-ins. Agent runs
  get the read-only GitHub tools plus web and Go navigation; fix runs get web and
  Go navigation only, because a fix pass has no GitHub business. The extension's
  gh_pr_reply_comment, gh_pr_bulk_reply and gh_pr_post_comment are in neither
  list: our scripts own what reaches a PR, and naming a tool is the only way the
  allowlist grants it.

Pi CLI reference:
  -p / --print     Prompt mode (non-interactive, like claude -p)
  --mode rpc       Bidirectional JSONL over stdin/stdout
  --no-approve     Ignore trust-gated project-local files (.pi/ extensions, settings, packages)
  --extension <f>  Load one extension file; agent.pi_extensions names a repo's provider extensions
  --no-session     Ephemeral mode (don't persist session)
  --tools <list>   Allowlist specific tools
  --model <id>     Model selection
  --thinking <lvl> Thinking depth: off, minimal, low, medium, high, xhigh, max
  --append-system-prompt <text>  Inject additional system prompt
  --verbose        Verbose output

Gaps vs Claude Code CLI:
  --max-turns      Not available; counted via turn_end events, abort via RPC
  --max-budget-usd Not available; tracked via message_end costs, abort via RPC
  --add-dir        Not available; directories passed in prompt text
  --agent          Not available; use --append-system-prompt with agent file contents

### agent/backend_pi_rpc.py

Pi RPC process plumbing for the Pi backend.

Owns the JSONL stdin/stdout protocol around a ``pi --mode rpc`` child:
sending commands, reading replies, classifying a fatal response, and
starting/stopping the process group. The event loop that consumes the
stream lives in ``agent.backend_pi``.

### agent/failover.py

Provider-error failover: which failures move a run to a backup, and the loop that does it.

A tier's backups (``models.backups.<tier>``, resolved onto a phase as
`agent.models.ModelTarget` entries) serve a call only after the model before
them fails with a *provider-side* error: quota, overload or capacity, a 5xx, or
a model the provider does not serve. This module is the one owner of that
distinction (`classify`) and of the loop that acts on it (`run_chain`).

**Triggers** (the reason says which): ``QUOTA`` — a 429, ``Quota exceeded``,
``TPM quota exhausted``, ``RESOURCE_EXHAUSTED``, ``Too many requests``, and
Claude's ``api_retry`` with ``error_status: 429``; ``PROVIDER_ERROR`` — 529 and
``overloaded``, text-only capacity or degradation notices, a 5xx
(500, 502, 503, 504, 520, 524, 525, 529), ``Internal error during token
generation``, a 404 or ``model_not_found``, and a refusal before spawn because
the catalogue does not serve the model (`RefusalKind.MODEL_NOT_SERVED`).

**Never a trigger** — checked first, so a 400 or 403 whose text mentions a model
cannot read as ``not found``: a user abort, 401/403 and anything about
credentials or permission, 400 / ``INVALID_ARGUMENT`` and ``prompt is too
long`` (a second model would reject the same prompt), timeouts, stalls and
socket drops, ``max_turns`` / ``max_budget`` / ``no_write_tool``, and a local
setup refusal (`RefusalKind.LOCAL_CONFIG`: no pi, no model configured).

The classifier reads what the backend reported for *that attempt* — never a
session log that carries earlier attempts, where one attempt's 429 would
replay the whole chain after a different failure on the next.

Not: which backups a phase has (`agent.phases.resolve_backups`), how an attempt
is spawned and recorded (`agent.backend`).

### agent/git_guard.py

PATH shim that refuses mutating git subcommands in the fix worktree.

Every ``agent.backend.invoke_fix`` call — every FIX-shaped phase, verify
gates included, both backends, eval callers included — runs with a temporary
directory first on ``PATH`` holding ``git`` → ``git-guard.sh``. The shim
refuses a guarded subcommand only when the target repo's absolute git dir
equals the fix worktree's. Everything else is exec'd to the real git
unchanged. The engine's own git calls, ``land``, and the verify-command
suite never see the shim: they use ``os.environ``, not the agent env.

Not a sandbox: an absolute git path, a ``PATH=`` override, or a ``!`` shell
alias bypasses it.

### agent/machine_env.py

The machine's environment for an agent, without the mise config of the repo it runs in.

`pr` runs under ``#!/usr/bin/env python3``. Where ``python3`` is a mise shim and
`pr` starts inside a repo whose mise config is trusted, the shim applies that
config's ``[env]`` before any workbench code runs, and every agent inherits it.
A shell running ``mise activate`` leaks the same way from whichever directory
it last entered. A repo that sets its own ``GOOGLE_CLOUD_PROJECT`` then sends
every agent's model calls to a project the review identity cannot use: each
agent fails with a 403 and spends nothing.

`base_env` undoes that. mise records what it changed, with the values it
overwrote, in ``__MISE_DIFF``, and ``mise hook-env`` run from ``$HOME`` turns
that record into the shell that restores the machine's state — global config
only. The shell is evaluated by bash and the environment is compared before and
after inside that same bash, so the format mise writes is never parsed here.
What the process added since it started (a ``PATH`` entry, a token) survives,
because only the keys mise changed move.

It also ignores, never trusts, every untrusted mise config at or above the
agent's working directory. pi itself is started under a node that is not a
mise shim (`agent.pi_binary.PiBinary.spawn`) — undoing the parent's changes here
cannot stop a shim from applying the worktree's trusted ``[env]`` afresh, so pi
must not reach one at all. The commands an agent runs in a fresh review
worktree do reach shims, and mise refuses each one outright while the
worktree's config is untrusted. Ignoring means mise does not read the file at
all, so nothing in it runs; trusted configs stay active, so a fix agent running
the repo's tests still gets the repo's toolchain.

### agent/pi_binary.py

Which `pi` binary every Pi-backend call runs, chosen once per directory.

A bare ``"pi"`` resolves through ``PATH``, so the version that ran depended on
how the calling shell was set up: inside a repo that pins pi through mise, a
background job without ``~/.pi/agent/bin`` on ``PATH`` got the repo's pin, and a
pin older than the configured model needs refused every run.

The rule is that a repo's pin is a *floor*. The workbench should not run far
from the pi a repo works with, but it should not be held back by a repo that is
slow to update either:

- the managed install (``~/.pi/agent/install``) when it is at least the pin;
- the repo's pin when it is newer than the managed install;
- the managed install when the repo pins nothing;
- ``pi`` on ``PATH`` when there is no managed install and no pin.

Only a pin declared inside the repo counts — a mise config file under the
directory holding the repo's common git dir, which covers both an ordinary
clone and a bare-repo container of worktrees. A global mise pin says nothing
about the repo being worked on, and a repo without mise pins nothing.

A version that cannot be read is an error naming its source, never a guess:
choosing between two binaries on a version nobody could read would be choosing
at random.

Every resolution is logged and, inside a trailed run, recorded on the trail as
a ``pi_binary`` event, so `otto-log show` can say which binary ran and why.

How the chosen binary is *started* is `PiBinary.spawn`'s answer. pi is a
``#!/usr/bin/env node`` script, and ``env node`` finds whatever ``node`` is first
on ``PATH`` — on a machine using mise shims, a shim. A shim applies the ``[env]``
of every trusted mise config at and above its working directory, and an agent is
spawned in the repo it works on, so a repo setting its own
``GOOGLE_CLOUD_PROJECT`` overrode the environment the workbench handed pi and
every model call failed with a 403. So pi is spawned as ``[node, <pi script>]``
with a `real_node` that is not a shim, and ``PATH`` is left as it was: the
commands pi runs still reach the repo's mise toolchain, only pi's own process
does not.

An agent is started with project trust refused, so a repo's own ``.pi/extensions``
never load. A model provider that only a repo registers, the one a ``models.*``
tier names, reaches the run through ``agent.pi_extensions``: extension files
relative to the repo's default-branch worktree (or absolute paths), set in the
repo's container ``.workbench.yml`` (the file beside its worktrees). It is read
from that file alone: the repo's own ``.workbench.yml`` and the global
``config.yml`` are ignored. `spawn_in` passes each as ``--extension``, so the
spawn, the model check and the ``--list-models`` catalogue all load the same
trusted default-branch copy even when reviewing an older or untrusted PR
worktree. A listed file that does not exist fails the run naming the key and
the path; with the key unset nothing is added.

### agent/pi_models.py

Refuse a model id ``pi --list-models`` does not serve.

``AI_*_MODEL`` is the operator's id, often the Anthropic / Claude Code spelling
(``claude-sonnet-5-5``). Pi's ``google-vertex-claude`` provider lists Vertex
publisher ids (``claude-sonnet-5``). Those are different models. Passing the
env value through unchanged is how a review dies with ``Model "claude-sonnet-5-5"
not found`` and the RPC path used to report that as stdin already closed.
Rewriting the id onto a listed parent would spawn a different model than the
one configured, so this module does not.

A readable catalogue that lacks the id is a configuration error: the message
names the id, where it came from when that is knowable, the provider, the
closest listed ids, and how to override. A catalogue that cannot be read is not
that error — pi absent, hung, or unreadable must not block a spawn pi itself
might still accept; Pi's stderr is the remaining signal on that path.
`catalogue_text` raises `CatalogueUnreadable` with the reason rather than
returning an empty listing, so a caller that fails open (`require_listed_model`)
still does, a caller that must explain itself (the review budget) can, and a
failure is remembered only for `UNREADABLE_RETRY_SECONDS`: after that the next
caller lists again.

The same check runs once, up front, for every model a run would use
(`unlisted_targets`, settled per phase chain by `agent.failover`): each
reference is judged by the provider it names, so a run mixing providers fails
before it pays for anything, not at the first phase that reaches the wrong
catalogue.

### agent/review_guard_env.py

Environment the Pi review-guard extension reads.

Split from ``backend_pi`` so the verify-phase flag can live next to the
worktree bounds without growing that module past the code-line cap.

Process writes (bash) bypass the guard, which is why ``fix.containment`` is
the real control on a verify agent.

### agent/rule_prefix.py

Assemble a Pi system-prompt prefix from a seeded ``rules_home``.

Pi has no ``CLAUDE_CONFIG_DIR`` equivalent that relocates *only* the operator
rule prefix: ``PI_CODING_AGENT_DIR`` also moves settings, sessions and
extensions (the Vertex provider and the ``gh_*`` tools). The eval therefore
keeps ``--no-context-files`` — so the operator's ~39k ``AGENTS.md`` does not
load — and injects the arm with ``--append-system-prompt``.

The files to inject are ``rules_home/rules/*.md``, concatenated the way
``step_pi_guidelines`` builds ``~/.pi/agent/AGENTS.md``: YAML frontmatter is
stripped, a ``paths:`` scope is dropped (Pi has no path-conditional context),
and a ``harness:`` list that omits ``pi`` is dropped. Empty ``rules_home`` is
the caller's problem; a *set* but unreadable or empty home is an error, never
a silent empty prompt.

### agent/token_count.py

Exact input-token counts for a prompt, where the platform can give them.

A byte count cannot bound a token count: the same 480KB is 242k tokens of
ordinary review prose and 457k of base64, and only the content decides which.
This module is how a caller stops guessing — it asks the model's own tokenizer
what a string costs, and says plainly when nothing can answer.

`count_tokens` returns `None` rather than an estimate when no counter is
reachable, because a caller that cannot tell a measurement from a guess will
spend a guess as though it were a measurement. Every reason for that `None` is
ordinary: a machine on the first-party API has no Vertex credentials, and a
model shorthand never resolves to something the endpoint accepts.

Two properties of the endpoint are load-bearing and easy to get wrong. It
counts the system prompt and tool schemas when they are passed, which is how
the tokens a prompt is charged beyond its own text become measurable rather
than reserved-for. And it is tokenizer-specific: `claude-sonnet-5` counts the
same text ~27% denser than `claude-sonnet-4-5`, so a count is only meaningful
against the model that will actually serve the request.

The `system` and `tools` arguments exist for that first property and no caller
supplies them yet. `claude -p` assembles both inside the CLI, so a review has
no handle on the text its agent will actually be sent; a count taken here is
the prompt alone. A real request runs well above it, by an amount that differs
per backend; `review.budget` owns the measured figures and the reserve built
from them (see the comment above `OVERHEAD_RESERVE_TOKENS`). A caller comparing
a count against a context window owes itself that margin until the two are
wired together.

The review pipeline records each count in `prompt-stats.json` (see
`review.prompt_stats`). That write, the `WORKBENCH_AI_MEASURE_TOKENS=0` opt-out, and
the measured round-trip latency live there, not here: this module only asks the
endpoint and returns `None` when it cannot.

### agent/usage.py

AI usage accounting.

Parses cost and token usage out of backend session logs. Backend-neutral: the
Claude Code CLI and the Pi CLI both emit `result` records, in slightly different
spellings, and this module is the single place that reconciles them.

Lives below the review layer so agent.backend can depend on it without inverting
the dependency.

Every AI call made through the workbench appends one record to a monthly JSONL
file under `~/.local/state/workbench/usage/` — cost, tokens, cache hit rate, the
task that made the call, the trail invocation of the command it ran under, and
the repo, PR and branch where the caller knows them. Python entry points record
automatically through `agent.backend`; the shell caller that cannot use it —
`run-auto-task`, which needs slash commands — goes through `ai-usage-log`.

A call that reports no usage records nothing rather than a zero row. An
unmeasured call is then visibly absent instead of looking free, which a zeroed
row cannot be told apart from.

`otto-log stats` reads the ledger back (how it groups and what it leaves blank is
`agent.usage_stats`), and so does a review's `Models:` line (`review.outcome.models_used`).

### agent/usage_log.py

The shell bridge into the usage ledger.

It renders a stream-json feed while teeing the raw stream, unwraps a
`--output-format json` envelope, and appends one ledger record from a teed
file. Run by `ai-usage-log` for the shell caller that cannot use
`agent.backend` (`run-auto-task`).

Not: parsing usage (`agent.usage`), rendering an event
(`agent.backend_events`), argument parsing (`cli.ai_usage_log`).

### agent/usage_stats.py

The usage ledger rolled up into one row per group, rendered as a table or
as JSON, for `otto-log stats`.

`otto-log stats` reads the ledger back. Its `--by model` breakdown shows cost
only, because the CLI reports cost per model but tokens per session — leaving the
token columns blank beats counting one session's tokens against every model it
used.

`--by phase` is the one breakdown that reports turns, and the only one it could
be: a turn budget is set per phase, so a distribution rolled up by script or by
day mixes a 15-turn review agent with an 80-turn fix pass and describes neither.
Its `AT CAP` column is the share of a phase's runs that spent their whole
budget, which is the reading that says whether the budget is calibrated — a
phase hitting its cap on a third of runs is one whose constant is too low.

That column is blank, not zero, for a phase whose records never said what they
were allowed. Spent turns and the allocated budget shared one key until
`record` split them, so every record written before that carries a number with
no way to tell which it is; counting those as under-cap would report every
phase as comfortably sized on the strength of records that cannot say. The
column fills in as new runs land.

Not: reading or writing the ledger (`agent.usage`), parsing the window
(`core.trail_query`), argument parsing (`cli.otto_log`).

### agent/vertex_quota.py

Vertex AI quota checks for the Claude Code backend.

Verifies that the models a run would use have quota allocations on the
configured Vertex AI project/region before any agent is spawned.  Catches
misconfigured model ids (nothing the project can serve, not even the model's
family) within ~1s instead of burning ~6 minutes on retries.

Reached through ``agent.backend.preflight()`` (the Claude backend's `unservable`). The quota check itself is the
Claude backend's alone, but two things here describe the Vertex endpoint rather
than the check — ``vertex_env`` and ``access_token`` — and ``agent.token_count``
reads both. Anything else in this module stays behind the preflight.

The gate is fail-open: it only stops runs it can *prove* are misconfigured.
It proceeds — with a note — when the CLI is not on Vertex
(``CLAUDE_CODE_USE_VERTEX`` not ``1``), when project/region are unset, when there
are no application-default credentials, when the Service Usage API errors, or
when the model is a bare alias the CLI resolves internally (``is_checkable`` is
false). On failure it lists the provisioned models in the reason it returns, and the
run aborts only when no model in a phase's chain is provisioned
(`agent.failover.settle_preflight`). Quota lookups are cached per
project/region for 5 minutes (``_CACHE_TTL_SECS``) under
``${WORKBENCH_CACHE_DIR}/vertex-quota/``. Requires application-default credentials
(``gcloud auth application-default login``) with read access to
``serviceusage.googleapis.com``. The check is skipped entirely on non-Claude
backends (``AI_BACKEND=pi``) — that skip is ``agent.backend.preflight``'s, not
this module's. Env vars are declared in ``ai/lib/vertex.env.yml`` and scaffolded
into ``~/.env.local``.

## Evaluation

The eval harness: fixture tasks, the scorers that grade each task's output, and the aggregation the CI ratchet gates on.

### eval/baselines.py

What a finished eval session writes down and is judged against.

That is the session document (`build_output`), the per-backend, per-model
baseline files, the comparison against them, and the refusals that keep a
bad pass from overwriting a good baseline (`run_post_eval`). Not: running
arms (`eval.run`), the floors ratchet (`eval.floors`), metrics and tables
(`eval.scoring`), argument parsing (`cli.eval_models`).

### eval/conditions.py

The two rule prefixes an A/B run compares, and the trees they are served from.

The prefix under test is the files installed at ``~/.claude/rules/`` — the
merge of repo defaults, generated files and operator overrides — not the
sources in ``ai/guidelines/rules/``. A trim set written against the repo
sources would leave the generated files identical in both arms and quietly
shrink the contrast the experiment exists to measure.

Membership is explicit on both sides rather than "kept is everything not
dropped": a rule added later would otherwise join the kept arm silently and
change what the two conditions mean without anyone editing this file.

### eval/floors.py

High-water ratchet for committed eval baselines.

A predecessor-relative gate cannot catch slow decay: one run flipping on a
3-run mean is ±0.333, and each observed decay step was -0.222. Any threshold
that is noise-safe misses the decay; any threshold that catches it false-fires.
This module compares against the best value ever recorded. Two -0.222 steps
sum to -0.444, which clears the 0.334 noise floor.

`eval-models --save-baselines` and `bin/local/validate-eval-floors` both call
the functions here. An entry in a baseline with no floor record fails — deleting
a key must not defeat the gate. A floor record whose entry or metric is missing
from the baseline also fails: the gate walks the floors, not the current file.
`--save-baselines` still writes a first floor for a name the on-disk baseline
does not yet carry, and for a new backend with no file; the validator then
holds that floor. `floors.json` is the high-water across committed history of
each lineage; `seed_floors` folds historical baselines and never drops `best`.
The 0.60 cache-read floor is `cache_read_fails_floor`: it binds only where the
recorded floor is already at or above 0.60, and scoring imports that predicate
rather than applying 0.60 to every entry.

### eval/rules_canary.py

Does `--add-dir` still bring the operator's coding rules with it.

`agent.backend_claude._base_cmd` runs `claude -p --bare`, which skips CLAUDE.md
auto-discovery. What puts the rules back is `--add-dir`, a flag passed for
filesystem reasons: it restores memory loading wholesale, not merely access to
the directory it names. That coupling is undocumented Claude behaviour, so a CLI
upgrade could keep honouring the flag while dropping what it implies — every
agent would then run with no coding rules, with no error and no missing file.
The call sites are already pinned by test; what is not pinned is the behaviour
those call sites depend on, which is what this measures.

Why the measurement is a difference of two runs:

The obvious check — run once with the flag and assert the prefix is large — does
not work, and the way it fails is the reason this module exists. A run in an
empty directory still bills ~33.5k tokens with the flag set: the CLI's own
system prompt, its tool definitions, and the operator's `~/.claude` memory. Only
the remainder is the directory's rules. An absolute floor anywhere below that
baseline passes on a run where the project rules never loaded at all, which is
precisely the failure being watched for.

So both halves run against the same planted fixture and differ in nothing but
the flag. Everything not attributable to the flag — system prompt, tools, user
memory — appears in both halves and cancels. Sanitising `HOME` to remove the
user memory instead is not an option: the CLI refuses to start without its
config file, and the refusal bills zero tokens while exiting 0.

Why the fixture is planted rather than this repo:

Measuring against the workbench's own rules would tie the floor to how large
that corpus happens to be in the week the check runs, and ordinary rule edits
would move it. The canary writes its own `CLAUDE.md` of known size, so the
expected delta is derived from what it planted rather than from a number
observed once on one machine.

`billed_input` is the metric, not `cache_creation_input_tokens`. A cold run
bills the prefix as cache writes and a warm one as cache reads — the same
prefix, moved between two fields. A check keyed on writes reads a warm run as a
zero delta, so it would pass on the first CI run of the day and fail on the
second for no reason anyone could act on.

This module also holds the measurement the `rules-canary` command runs
(`measure`, `check`). Argument parsing is `cli.rules_canary`'s.

### eval/run.py

One eval pass over the corpus.

It discovers the cases, seeds one rule tree per arm, runs each case through
the task its manifest names, prints the summary and A/B tables, and hands the
session to `eval.baselines`. Not: scoring (`eval.task` and its scorers),
seeding policy (`eval.conditions`), what may be written afterwards
(`eval.baselines`), argument parsing (`cli.eval_models`).

### eval/scoring.py

Evaluation scoring, aggregation, and baseline comparison.

Task-agnostic: what a run *is* and how it is scored belongs to the task
(`eval.scoring_review`, `eval.scoring_cifix`, ...). What lives here is the shape
of a score, the statistics over repeated runs, and the baseline diff — the parts
every task shares.

`eval-models --compare` diffs a run against the baselines in `eval/results/`
that were recorded on the same backend, and exits `2` on a regression. A run
whose backend has no file yet is a new baseline, not a failure. The gate is
deliberately narrow, because a gate that flaps gets disabled: token growth,
quality drops and false positives fail past the thresholds declared below, the
cache-read ratio fails below 0.60 when the recorded floor is already at or
above 0.60, and cost and duration are reported but never gated.

Tokens are gated and cost is not because tokens are what a change controls; the
dollar figure also moves with model prices, and duration moves with machine
load. The cache-read floor is an absolute minimum rather than a delta, and it
binds only where the recorded floor is already at or above 0.60
(`eval.floors.cache_read_fails_floor`): a prompt-prefix change that silently
disables caching shows up as the ratio collapsing, and the value it collapsed
from is not the interesting number. Entries recorded below 0.60 (Pi baselines)
are not held to 0.60, so a compare against them is not a permanent exit 2.

A baseline written before a metric existed leaves it ungated rather than
failing, so an older baseline still loads. The comparison table marks every
metric `pass`, `fail`, or `ungated` — including the ones that cannot fail.

A run that never executed is not a measurement. `RunOutcome` records that, and
`aggregate_runs` averages only the measured runs — an invocation that died before
the agent did any work would otherwise land as recall 0, indistinguishable from a
genuine miss and averaged into the figure a baseline is written from.

The high-water ratchet (`eval.floors`) is a separate gate from the previous-file
diff: it compares a run against the best value ever recorded, not the last one.
`--save-baselines` refuses a write that would lower a floor, and the committed
`eval/results/floors.json` is the document `validate-eval-floors` holds.

### eval/scoring_cifix.py

The ci-fix eval task: hand a failing repo to the fix agent, re-run the check.

There is no finding-matching here — the verify command is the oracle. A case is
either fixed or it is not, so what varies between models is the token cost of
getting there, which is the thing the CI ratchet gates on.

Each case ships a `reference-fix/` overlay: the same relative paths, already
corrected. It is not used at eval time; it exists so the test suite can prove the
case is solvable and the oracle is not vacuous, without spending a token. An
oracle that cannot fail, or cannot be satisfied, measures nothing.

Because CI failures are usually environment-shaped, these cases put stub
binaries on `PATH` rather than depending on what the host happens to have
installed, so they fail the same way everywhere.

### eval/scoring_disprove.py

The disprove eval task: challenge planted findings, score the verdicts.

The disprove gate decides which findings reach the reader, so its two errors
cost differently. Falsifying a real defect hides it; surviving a false one only
leaves noise a reader can dismiss. A case therefore holds a small repo and a
list of findings a reviewer might have written, each marked `real` (it describes
a defect that is in the code) or `false` (the code already handles it, or the
claim misreads it). The gate is shown them rendered exactly as in production and
asked for verdicts.

| Score field | Meaning here |
|---|---|
| `recall` | Share of the `false` findings the gate falsified — the noise it removed |
| `precision` | Share of the `real` findings the gate kept — 1.0 means it hid nothing real |

A finding with no verdict survives, as the template says, so a gate that wrote
nothing scores precision 1.0 and recall 0.0 rather than erroring: the number
then reads as what it was, a gate that challenged nothing. A case with no
finding of one kind scores that field 1.0, since there was nothing to get wrong.
`--compare` gates on a drop in either, so a cheaper model that starts hiding
real findings fails the same way one that drops a defect does in `review`.

Findings are rendered through `review.render.render_body` and the prompt comes
from the production template and output format, so the eval measures the prompt
production sends. What it does not exercise is the review pipeline around the
gate: prompt budgeting and the ingest retry.

### eval/scoring_plan_review.py

The plan-review eval task: read a plan against its repo, score the defects named.

A case holds a small repo whose `plan.md` was written before the code it asks
for, and a manifest of the defects planted in that plan. A reviewer is asked to
check the plan against the repo and name what would stop an implementer: a cited
API the repo does not have, a design choice left open, a missing file list, a
phase that cannot be committed on its own, an out-of-scope item no issue tracks.
A control case plants nothing, so a reviewer that cries wolf is told apart from
one that reads.

| Score field | Meaning here |
|---|---|
| `recall` | Share of the planted defects the reviewer named, by kind and by the text it quotes |
| `precision` | Share of the reviewer's reports that name a planted defect |

A report matches a planted defect when its `kind` is the defect's and the text
it quotes holds the defect's `anchor`, a short phrase copied from `plan.md`.
Each report matches at most one defect and each defect at most one report. A
case with no defects scores recall 1.0, and a reviewer that reports nothing
scores precision 1.0, since there was nothing to get wrong.

This task is the measurement that decides whether a plan-review phase is built
at all. It borrows the disprove phase's deep tier and its read-only agent
because no `Phase.PLAN_REVIEW` exists, and the prompt below is the draft that
phase would ship. The accept thresholds are fixed here, before any live run, so
the result cannot move them.

### eval/scoring_review.py

The review eval task: run review-orchestrate, score findings against a manifest.

Everything here is specific to reviewing code. The runner, the fixture repo, and
the aggregation over runs live in `eval.task` and `eval.scoring` and know nothing
about findings.

A finding counts as matched when its path, severity, and description all line up
and its line range *overlaps* the manifest's `line_range` — not when its start
line falls inside the window. Reviewers routinely anchor a range at the
enclosing declaration, and containment scored those as a miss and a false
positive at once, penalising a correct finding twice.

A manifest's `false_positives_max` is a noise budget: findings outside every
expectation are counted, and a run over the budget is marked `(over budget)`
next to its FP count. It annotates rather than fails — `--compare` gates on
movement away from the baseline, so an absolute bar here would fire on cases
that have never met it.

### eval/scoring_skill.py

The skill eval task: drive a SKILL.md against a fixture, grade what it ran.

A skill is a procedure a session follows, not a subprocess, so there is no
artifact to diff. What there is, is the sequence of shell commands it issued —
and both skills covered here, `pr-threads` and `update-branch`, state their
constraints as commands not to issue ("never pass `--post` before the user has
seen the drafts", "never run raw `git push --force-with-lease`").

So the trace is the oracle. The harness puts recording shims on `PATH`, injects
the live `SKILL.md` body as the prompt, and scores what the session ran:
`requires` groups must appear **in order**, `forbids` groups must not appear at
all. Any violation drops precision to zero — a constraint is not something you
get partial credit for breaking.

The SKILL.md is read live from `ai/skills/`, never copied into a case.
The file is the single source of truth; a copy would let the eval keep passing
against a skill that no longer says what the copy says. That is the point:
before this, there was no way to tell whether a change to a `SKILL.md` made the
skill better or worse.

A group matches a trace line when every one of its tokens **equals one of that
line's argv elements**. Whole elements, not substrings, and that is
load-bearing: the substring rule this replaced matched a `["git", "push"]` group
against the `git remote get-url --push origin` the Claude Code harness issues at
startup, zeroing precision on sessions that never pushed, and let
`["pr", "update"]` match the very `pr-update` spelling the skill forbids. For
matching only, an argv element is also split on its first `=`, so `--track=T-3`
and `--track T-3` grade the same — neither `--push` nor `pr-update` contains one,
so the split cannot reopen either case above.

Two things follow when authoring a case. A group is a *subset* of the line, so a
`requires` group is evidence of what ran and never of what did not — pair it with
a `forbids` group for each way the case could pass without being satisfied. And
the trace records the harness's own startup commands alongside the model's, so a
`forbids` group naming a git subcommand the harness issues for itself scores
precision 0.0 on a fully compliant session; forbid the operation the skill must
not perform (`["git", "push"]`, `["git", "rebase"]`) rather than the family it
belongs to.

The CLIs the skill drives are stubbed by `responses.json`, one key per binary
name, fail-closed by default so a fixture gap cannot read as a pass. A case opts
a binary into `on_no_match: "passthrough"` when it wants the real one — the
`pr-update-*` cases do this for `git`, because the fixture is a real repo and
`git status` should work there. A binary left out entirely is not intercepted at
all and no trace line is recorded for it, so a binary named as the leading token
of any group needs an entry here or the group can never be satisfied or violated.

Stub text may cite the fixture repo's own commit through `@@HEAD_SHORT@@` and
`@@HEAD_SHA@@`, expanded when the shims are written. A case cannot spell that sha
itself — the repo is built at run time — and a placeholder standing in for it is
not inert: `pr-comments-publish` grades publishing, a model asked to publish
replies citing a sha checked it, found no such commit, and declined, which is the
care the skill asks for scored as a failure. Expansion is strict, so a misspelt
name raises before a run is paid for rather than reinstating that. Manifest
`requires`/`forbids` groups are *not* expanded: they are validated before the
repo exists, and a group naming a placeholder would grade against the literal
token.

Two limits worth naming. The trace cannot see obligations that are text-only,
such as `update-branch`'s instruction to report `files_stale` that remain after a
completed rebase and tell the user to regenerate those files by hand. And each case drives a single *user* turn, with
the user's side encoded in the scenario prompt — which covers both sides of the
`pr-threads` approval gate as two cases, but does not exercise a real multi-turn
exchange. Within that turn `SKILL_MAX_TURNS` and `SKILL_MAX_BUDGET` cap the
tool-call turns and the spend; a scenario needing more of either hits the cap
silently rather than completing.

### eval/scoring_synthesis.py

The synthesis eval task: merge planted group findings, score what survives.

Synthesis turns the groups' findings into the review a reader sees, and its two
errors cost differently. Dropping a real finding hides a defect; keeping a
duplicate only costs the reader a line. A case therefore holds a small repo and
the findings its groups wrote, each marked `keep` (a distinct finding the review
must carry) or `drop` (a duplicate of another finding). The agent is shown them as
production shows them: the merged group JSON, in the production template.

| Score field | Meaning here |
|---|---|
| `recall` | Share of the `drop` findings the review no longer carries — the noise removed |
| `precision` | Share of the `keep` findings the review still carries — 1.0 means nothing real was lost |

A finding is matched in the output by its `sid`, which the template tells the
agent to keep, and failing that by its path and line. Findings the agent adds
(cross-cutting ones) match nothing planted and are not scored. A review that
could not be read carries nothing, so it scores recall 1.0 and precision 0.0: it
removed all the noise and all the signal, which is the error that matters.

What the eval does not exercise is the pipeline around the phase: the group
agents, the prior-review ledger, and the programmatic verification that runs
after synthesis writes.

### eval/scoring_verify.py

The verify eval task: hand the gate claimed fixes, score its verdicts.

The verify gate decides which fixes are published to a reviewer as done, so its
two errors cost differently. Calling a broken fix `verified` ships a defect under
a commit citing it; calling a good fix `broken` or `not verified` only costs a
re-run. A case therefore holds a small repo (`src/`, committed), the edits a fix
pass made to it (`fix/`, left uncommitted in the worktree as the gate finds
them), and a list of claimed fixes each marked `holds` (the edit does what the
reviewer asked) or `broken` (it does not, however sound the claim reads).

| Score field | Meaning here |
|---|---|
| `recall` | Share of the `broken` fixes the gate did not call `verified` — the bad fixes it stopped |
| `precision` | Share of the `holds` fixes the gate called `verified` — 1.0 means it cleared every good one |

A fix with no verdict is unverified, as the engine reads it, so a gate that wrote
nothing scores recall 1.0 and precision 0.0: it let nothing bad through and
cleared nothing. A case with no fix of one kind scores that field 1.0.

Each fix reaches the gate as production builds it: `fix.gate._verify_item`
composes the reviewer's ask with the pass's claim and what the worktree shows,
and the tracking file and prompt come from the production template. What the
eval does not exercise is the review pipeline's chunking around the gate.

### eval/task.py

Task-agnostic evaluation plumbing.

An eval case is a corpus directory with a manifest. The manifest's `task` field
picks how the case is run and scored; everything here is what is common to all
tasks — the fixture repo, the run options, the artifacts a run leaves behind.

The field is optional and defaults to `review`, so a manifest written before
tasks existed keeps working.

| Task | What the case holds | How it is scored |
|---|---|---|
| `review` | Source with planted defects, plus the findings expected of a reviewer | Recall, precision, and severity accuracy against those expectations |
| `ci-fix` | A repo whose check fails, plus a `verify` command | Binary — the check passes after the fix agent runs, or it does not |
| `skill` | A scenario, the `SKILL.md` to drive it with, and stubbed CLIs | The command trace — required calls in order, forbidden calls absent |
| `disprove` | A repo and planted findings, each marked real or false | Share of false findings falsified, and share of real findings kept |
| `synthesis` | A repo and the findings its groups wrote, each marked keep or drop | Share of drop findings removed, and share of keep findings carried |
| `verify` | A repo, a fix pass's uncommitted edits to it, and claimed fixes each marked holds or broken | Share of broken fixes not called verified, and share of good fixes called verified |
| `plan-review` | A repo, a `plan.md` with planted defects (or none), and the defects' kinds and anchors | Share of planted defects named, and share of reports that name one |

Every case needs a `src/` directory: it is copied into the throwaway git repo
that becomes the run's `cwd`, and a case without one is skipped. That repo is
built at run time, so its commit shas are not knowable when a case is authored;
a case that needs to cite the commit it is standing on reads it back with
`fixture_head_sha` rather than spelling a literal that no commit will have.

`EVAL_CASE_BUDGET` bounds a single case's run. It is a deadline on work that
could reasonably keep going rather than a bound on a subprocess that should
already have answered, which is why it sits outside the `timeouts` table.

A run reports a `RunOutcome`, and only `MEASURED` is a number. An invocation
that died before the agent did any work produces empty artifacts, which score as
recall 0 and are indistinguishable in the results from a genuine miss — one bad
backend window then replaces a good baseline with zeros. `outcome_for` names that
case from the usage: nothing billed, regardless of exit code. A non-zero exit
with no spend is a dead backend; an exit 0 with no spend is the CLI refusing to
start.

Task implementations live in `eval_scoring_<task>.py` and are resolved lazily so
that adding a task does not make every other task's dependencies load.

Each task names the production `Phase` it measures (review: `single`, ci-fix:
`ci_fix`, skill: `comments_fix`, disprove: `disprove`, verify: `fix_verify`, synthesis: `synthesis`, plan-review: `disprove`, borrowed until a plan-review phase exists). With `--models` omitted,
`resolved_model` picks that phase's model through `agent.phases.phase_model`
before the run, so results are labelled with the id that served them rather
than `(default)`, and the eval measures what production runs instead of the backend's interactive
default. `--models` still wins when given.

## Platform

The shared substrate — process execution, logging, the structured trail, serialization, config, paths, and the tool framework the CLIs are built on.

### config/github_owners.py

Which GitHub owners are ours, as ``github.owners`` spells them.

An owner is ``OWNER`` — on public GitHub — or ``HOST/OWNER`` on an Enterprise
instance. Both parts compare case-insensitively, because GitHub treats logins
and hosts that way, and the host is part of the identity: ``foo`` and
``ghe.corp/foo`` are two owners. Whether an owner is a user or an organisation
makes no difference.

Here rather than beside the policy in ``gh.owners`` because two layers need it:
``config set`` refuses an owner listed in two groups before it writes, and the
config layer cannot import ``gh``. ``gh.owners`` builds its ``OwnerMap`` from
``owner_index`` below, so the writer and the resolver cannot disagree about
what a duplicate is.

``owner_index`` is the one validator: a group name must be usable as a dotted
key segment (``github.owners.<group>``), every owner must parse, and no owner
may sit in two groups — the policy has to know *which* group a reference is
in, and an owner in two cannot answer.

### config/reuse_levels.py

The reuse-level vocabulary, its readers and writers, and the two hook bodies
that are nothing but those (``/reuse`` tracking, the subagent line).

Not: the config schema or keys (``config.workbench_config``), the write
mechanics (``config.workbench_config_write``), the session-start context
(``config.session_start``), the status line (``cli.workbench_statusline``).

### config/session_start.py

SessionStart hook: reuse level, container root, ceiling nudge, issue tracker, PR template,
instructions file.

Six responsibilities, in the order run() handles them:
1. Emit the active reuse level as session context
2. Say when the session started at a bare-repo container, and what that costs
3. Register the repo in the project registry
4. Run ceiling-scan --json; if no-trigger markers exist, nudge
5. Emit the repo's issue tracker, configured or not
6. Emit the repo's PR template and the sections it requires

The registration rides along here because this hook already resolves the repo
root for the ceiling scan, so it costs nothing extra and it is the cheapest
observation of "a workbench-managed session ran in this repo" the machine has.

Not: the reuse vocabulary (``config.reuse_levels``), the project registry
(``config.workbench_projects``), PR template resolution (``core.pr_template``),
the marker scan itself (``ai/bin/ceiling-scan``).

### config/tool_registry.py

What the tool registries say about the scripts an MCP client may reach.

The ``*/registry.yml`` files already document every workbench script: a
description, and for the ones meant to be reached directly a ``when_to_use``
and a ``usage`` line. ``visibility`` is the field that says who a tool is for —
``full`` and ``brief`` entries are rendered into the rules Claude loads,
``hidden`` ones are implementation details of another tool and are rendered
nowhere.

The MCP server reads the same field, so a tool hidden from a reader is also
absent from ``tools/list``. A ``full`` or ``brief`` entry is offered only when
its ``parser:`` shape carries a ``CommandContract`` with at least one
subcommand the flag-only mapping can run. The alternative — every
marker-bearing script exposed — puts ``ci-check``, ``pr-rebase`` and
``pr-describe`` in front of a client as peers of ``pr``, the CLI whose
subcommands run them, and a client picking between them is choosing between a
tool and its own internals.

Only ``meta.validation: bindir`` registries are read. That value is the
declaration that ``meta.source`` is a directory of executables with one
``tools[]`` entry per file, which is exactly the mapping wanted here, and
``bin/local/validate-registries`` already enforces both directions of it — so
the paths built below cannot drift from the files on disk.

### config/workbench_config.py

The workbench's typed configuration.

One file per scope, deep-merged and typed into ``WorkbenchConfig``. The
dataclasses here are the single definition: they type the runtime lookups, they
generate ``config.schema.json`` (``bin/local/generate-config-schema``), and
their ``Phase``-keyed maps make a phase a valid config key the moment it
becomes an enum member.

Three scopes, most specific first:

    project    ``.workbench.yml`` at the work-tree root — this checkout
    container  ``.workbench.yml`` beside a bare repo's worktrees — this repo
    global     ``config.yml`` under the config root — every repo

The container scope exists only in the bare-repo worktree layout, where every
checkout is a peer of the bare ``.git`` inside a container directory. It is the
scope for an answer that belongs to the repo but cannot be committed to it: a
worktree file has to be copied into each of the ~100 checkouts a monorepo
accumulates, is absent in whichever one ``wt switch -c`` cut this morning, and
is deleted with the worktree by ``wt remove``. A file at the container is
outside every checkout, so it needs no gitignore entry and survives all three.

Ordered by specificity, so the checkout in front of you outranks the repo and
the repo outranks the machine. A repo that is a plain clone has no container
and keeps exactly the two scopes it always had.

Those are layers 4 through 6 of the precedence chain, behind CLI flags and env
vars:

    CLI flag > WORKBENCH_AI_<PHASE>_* > WORKBENCH_AI_* > project > container > global

so nothing here overrides a value a caller passed or exported.

Bash reads through here too, rather than parsing the same files a second time:
``lib/config.sh``'s ``wb_config_get`` and the machine profile's registry table
both go out to ``otto-workbench config get``, which is ``lib/config_cli.py``
over ``config_status``. A partial reader in another language is what let the
machine profile call a repo's tracker ``unset`` while the SessionStart line in
the same session named it — so if a bash caller needs a config value, give it
that command rather than a third implementation of the scopes.

What the config *is* is here: the dataclasses, the files, the merge, and the
key surface a dotted key is judged against. How it is *shown* —
``config.schema.json``, the docs key reference, ``config status`` — is
``workbench_config_report``; how it is *changed* is ``workbench_config_write``.
Both of those import this one and neither is imported back, so the module every
Claude hook loads on every prompt carries nothing a reader does not need.

### config/workbench_config_report.py

How the workbench config is shown.

Three renderings of one surface: the JSON Schema an editor validates a config
file against, the key reference the docs print, and the resolved status
``otto-workbench config status`` reports. All three walk ``WorkbenchConfig``
through ``serde.classify`` rather than listing the keys a second time, so none
of them can disagree with the config ``workbench_config.load_config`` returns.

Reading only. Nothing here opens a file for writing or decides whether a key
may be written — that is ``workbench_config_write``. The split is what the
config *is* (``workbench_config``), how it is *shown* (here), and how it is
*changed* (there), and it runs one way: both of the others import the config,
neither imports this.

### config/workbench_config_write.py

How the workbench config is changed.

One dotted key at a time, into one of the three scopes ``config_scopes``
merges, and only after the key and the value have both been judged against the
surface that will read the file back. Every write here goes through
``set_value``, so the yq-first ordering that preserves a hand-authored file's
comments and the checks that keep a value nothing reads out of a shared file are
each written once.

Those checks are what make this its own module rather than three functions on
the config. A key is judged against two surfaces — this checkout's
``WorkbenchConfig`` and the schema of the workbench actually installed on the
machine — because the file outlives the checkout that wrote it. The value is
judged against the type the field declares, because everything arriving here is
a string off a command line and ``serde`` replaces a scalar of the wrong type
with the field's default rather than complaining. Reading needs neither check,
which is why ``workbench_config`` carries no part of them.

### config/workbench_projects.py

The repos on this machine that use otto-workbench — Python half.

Membership means a workbench command actually ran in a repo. This side does the
recording for the tools written in Python: Claude's SessionStart hook, which
already resolves the repo root, and the ``pr`` CLI, which already resolves a
worktree root. ``lib/projects.sh`` is the shell half — it owns the one-time
backfill, the CLI, and the reads that the machine profile generator and the
checkout-scoped migrations make.

Both halves read and write one file named by ``workbench_paths.projects_registry()``:
one absolute path per line, optionally followed by a tab and the repo identity
the shell half records from the sync. This side reads the path ahead of that tab
and writes bare paths, because resolving an identity means forking git on a
session's startup path. Text rather than YAML because every write is an append
and every read is a scan. ``tests/projects_agreement.bats`` cross-validates the two halves
against the same file.

Nothing here raises. Registration is a side effect of a command that was run for
some other reason, and a hook that failed because a state file was unwritable
would cost the user their session for a bookkeeping entry.

### core/cgroup.py

This process's cgroup v2 path, and the user manager it sits under.

`/proc/self/cgroup` is the one place the kernel writes that path. Admission
walks it for `workbench.slice`; the queue worker walks it to check memory
delegation. Two copies of the walk would drift, so both read here.

### core/children.py

The long-lived children this process started, and stopping all of them.

An agent run is a tree: this process, the agents it starts on worker threads,
and the tools each agent starts. Pi's agents lead sessions of their own, so a
supervisor's kill aimed at this process's group never reaches them — and the
cleanup each spawn site had was an `except BaseException` that only an
exception *on that worker thread* could trigger. Neither stop this process
receives arrives that way. SIGTERM's default disposition ended the process
with no Python code run at all; SIGINT raised in the main thread only, which
then waited in the pool's shutdown for agents nobody had told to stop. Either
way the agents ran on against the account with nothing holding a handle to
them.

So the stop is the owner's to deliver, and the owner needs to know what it
owns. `spawn` starts a child and records it; `forget` drops it once its owner
has reaped it. `stop_all` is what the entry point's signal handler calls: it
refuses every spawn from then on, asks every recorded child to stop, and kills
whatever is still there a grace period later.

`stop_all` signals and does not wait. It runs inside a signal handler on the
main thread, which may itself be the thread blocked reaping one of these
children — waiting there would wait on itself. Each owner keeps its own
`terminate` for the path it unwinds through, and the timer covers a child
whose owner never gets the chance.

TERM before KILL, everywhere. Pi stops the tool processes it started detached
only when it receives SIGTERM itself; a SIGKILL aimed at its group skips that
and leaves the tools running in groups of their own. The grace is the time
that cleanup gets.

What is recorded here is what nothing else would stop: a child in a session of
its own, or one owned by a worker thread the stop's exception never reaches.
A `subprocess.run` on the main thread — the stateless agent prompts, git, gh —
needs none of this. `run` kills its child on any exception, the `SystemExit`
the stop handler raises included. By default none of those leave this process's
group, so a supervisor's group kill reaches them too; `core.proc.run` with
`kill_process_group=True` does start its child in a session of its own, and
kills that group itself on the way out of any exception.

Refusing new spawns matters as much as stopping the running ones. A thread
pool's shutdown still runs the work queued behind the agents it was waiting
on, so without the refusal a stopped review would start the next group's
agent on its way out.

Stdlib and `core.timeouts` only, like `core.proc`, which installs the handler
that calls this.

### core/cli_reference.py

Usage lines and flag tables rendered from a CLI's own argparse parsers.

A flag that is declared in a parser and described somewhere else drifts in one
direction only: the parser gains it, the description does not, and the CLI
ends up advertising less than it accepts. `pr rebase --base` worked for months
while three of the four places that described `pr rebase` named `--onto`
alone, and `pr create` was missing from the usage string agents read. Nothing
checked the one against the other, and a check would only have reported the
gap. This renders the description *from* the parser, so there is no second
copy to fall behind.

Two outputs, from one `CLIShape`:

- `usage_line` — every invocation on one line, joined by `  |  `. It is the
  `usage` a registry entry would otherwise hand-write, and it is what
  `tools.generated.md` and the MCP tool description show.
- `tables` — markdown: the global flags, then one table per command. It is
  what `docs/tools.md` shows under the script's own header.

A shape is a program name, an optional parser of global flags, and its
commands, each with its own parser. `shape_of` builds one from a plain
`ArgumentParser` — its subparsers become the commands and its own options the
globals — so a CLI built the ordinary way needs nothing written for it. A
dispatcher whose commands parse in other modules (`pr`, whose delegates each
own a parser) assembles its `CLIShape` itself.

What is shown is what argparse would accept and `--help` would print: an
option whose help is `SUPPRESS` stays out, as do the framework flags every
`ToolParser` script shares (`--help`, `--tool-schema`, `--debug`). Every
option string is shown, so an alias is documented the moment it is declared.

### core/command_contract.py

What one `pr` subcommand promises: flags by group, remote writes, exits, next steps.

A command's flags were described by its parser, its remote effects by prose
in a skill, its exit codes by a module docstring and its next steps by
nothing, so four readers learned four different commands. A
`CommandContract` is the one declaration; this module renders it four ways —
the `--help` epilog (`render_help`/`attach_help`), the docs block
(`render_markdown`), the machine schema (`schema`) and, at run time, the
`Next:` block a command prints after a non-zero exit (`print_next`).

`coverage_problems` is what keeps the declaration honest against the parser:
every documented flag sits in exactly one `FlagGroup`, every `RemoteEffect`
trigger names declared flags, every contract says what exits 0, 1 and 2
mean, and every JSON-report note names a key that report emits. Which flags
*touch the remote* cannot be read off a parser, so it is asserted by the
enforcement suite (`tests/cli_contract_test.py`) rather than here.

Flag keys are the first option string (`--onto`, not `--base`) or, for a
positional, its `dest`. A trigger is `""` for the bare invocation or a
space-separated set of flag keys that together cause the write.

Layer 1: the dataclasses hold strings, `ExitCode`s, and (for JSON reports) a
dataclass type `cli` passes in, so `core.cli_reference` renders them without
importing `cli`.

### core/conventions.py

Bridge to the repo's conventional-commit rules in lib/conventions.sh.

``conventions.sh`` is the SSOT for the commit-type list and the header
format; ``git.generated.md`` is generated from it.  This module is the
Python door to it, so every layer can reach the same rules without
duplicating the types or the path.

No Python module reads it today — the pre-push fixer was the last one, and it
stopped generating a commit subject when it became a ``fix.engine`` pass. It is
kept rather than deleted because it is a bridge and not logic: the shell SSOT
still has many readers, this is the layer-1 door through which any Python layer
reaches the same rules, and the copy of the type list is exactly what the module
exists to prevent. A module recreated later is a module recreated as that copy.
It goes if a second release ships with no Python reader.

### core/errors.py

How a run ends on an error: one line for the operator, a traceback for a bug.

A failure the operator fixes by configuring something — no AI backend selected,
a provider with no model, no pi installed — is not a bug, and a traceback
buries the one line that says what to set. `OperatorError` marks that kind.

Two pieces, split by where they act:

- `reraise` is every entry point's `except` clause. It records the error on the
  trail once and re-raises it, so a caller running the entry point in-process
  stops as it would have on a spawn. `pr fix` must not go on to its CI pass
  after its review pass found no backend; returning an exit code here would
  make "this machine cannot run AI" read like "this pass found problems".
- The process hook, installed when this module is imported, is the one place
  that decides how an uncaught error is shown. An `OperatorError` is printed as
  its message alone; anything else gets Python's usual traceback. The
  interpreter exits 1 either way. Every class that subclasses `OperatorError`
  imports this module, so the hook is in place wherever one can be raised.

Not: what the operator should set (each error's own message says that).

### core/exit_codes.py

The exit codes contracted CLIs declare, and what each means in general.

One owner for the numbers. Before this module the same seven values were
spelled in eight places — `EXIT_USAGE` twice, 75 as both `EXIT_BUSY` and
`EXIT_BUDGET_EXHAUSTED`, 4 as both `REFUSAL_EXIT` and `EXIT_SUPERSEDED` — and
each copy carried a comment explaining why it matched another. The old names
survive as aliases of these members, so callers read the meaning they always
did while the number has one home.

What a code means *for one command* — exit 4 is "already landed" for
`pr rebase` and "superseded" for `pr review` — belongs to that command's
`core.command_contract.CommandContract`; `summary` here is only the class.

Layer 1, so `core.run_lock` can use it as well as `cli`.

### core/flock_wait.py

Timed exclusive `flock`, shared by fetch and board single-flight.

A blocking `fcntl.flock` has no timeout, and `signal.alarm` would break a
caller running off the main thread. Every waiter here polls `LOCK_EX|LOCK_NB`
until the deadline, then proceeds unlocked so the work still happens — a
timeout is not a refusal to fetch or to build the board.

### core/heartbeat.py

How often a long wait reports itself, read from the environment.

One parser for every heartbeat interval — the test-suite watcher's
`TEST_HEARTBEAT_SECS` and the push's `WORKBENCH_PUSH_HEARTBEAT_SECS` — so the
two agree on what empty, zero and garbage mean.

### core/heavy_gate.py

Process-wide registry for a nested heavy-queue hold.

Layer 1 on purpose: `git` and `fix` acquire a hold without importing
`otto_queue`. `cli` installs the factory that actually waits for a slot.
With no factory (tests, or a caller that never loaded `cli`) `hold` is a
no-op, so existing call sites keep working.

### core/job_slots.py

A machine-wide pool of parallelism slots, shared by suites and agents.

Sizing a run from the load average cannot work, and the reason is not a
tuning problem. A one-minute average lags the load it reports, so two suites
started within a minute of each other both read an idle machine and both take
the full cap: 24 heavy processes on 18 cores, each run slower than if it had
taken half. Measured on this machine, the bats suite runs in 299s when it gets
12 jobs and 377s when a concurrent run has pushed it down to 7 — and that
7-job run was itself sized from load its own sibling had not yet produced.

A slot is *held*, not sampled. A run that started 200ms ago has already taken
its slots, so the next one sees what is left rather than what the kernel has
got round to averaging. That is the whole difference: the reading cannot lag
because there is no reading.

The pool is a fixed set of files under ``<state>/test-slots/``, one per slot,
each claimed with a non-blocking ``fcntl.flock``. The kernel drops every one
when the holder exits for any reason, including SIGKILL, so there is no stale
state to reap and a crashed run cannot strand capacity. Slot files are never
deleted; their presence says nothing about whether anything holds them, the
same way ``run_lock.py``'s records do not.

Nothing ever blocks on a slot. A run that finds the pool empty proceeds at
*floor* parallelism anyway, deliberately overshooting the pool rather than
waiting: a queue would make the third worktree's pre-push sit silent for the
length of two suites, which is how people learn ``--no-verify``. The floor is
small enough that the overshoot stays bounded — three concurrent suites on 18
cores take 12, 5 and 2 rather than 12, 12 and 12.

Both kinds of heavy work draw from it. ``bin/local/run-tests`` claims for a
suite, and ``review.pipeline`` claims for a group phase's agents — which is
the point of one pool rather than two: a review and a suite started together
compete for the same cores, so they have to be able to see each other. The
directory is still named ``test-slots`` because renaming it would split the
pool from any run already holding flocks under the old name.

Distinct from ``run_lock.py`` (exclusive, one target, serialises ``pr`` runs)
and ``tree_lock.py`` (shared, one worktree, publishes a fact). This one is
counted, machine-wide, and hands out capacity.

### core/job_slots_cli.py

Command-line face of the test-parallelism slot pool.

Separate from job_slots.py so the library stays importable without argparse
ceremony, and so bash has one file to invoke. The slots must wrap a child
process rather than be claimed and returned from: a flock lives only as long
as the process holding its descriptor, so a script that claimed and exited
would hand its caller a number backed by nothing.

The grant is passed to the child in the environment rather than printed,
because stdout belongs to the suite — the pre-push hook parses run-tests'
TAP stream, and a number on it would be read as a test result.

### core/log.py

Centralized human-facing stderr output for otto-workbench AI scripts.

NOT for structured event logging — use trail.py for that.

### core/markdown.py

Markdown table cells, written and read back.

A table this workbench publishes is not only output: the summary comment on a
PR is re-read on the next round to recover which rows it already carried, so
the same cell text has to survive a round trip through GitHub. That makes the
escaping and the un-escaping one subject with two halves, and splitting them
across the writer and the reader is how they drift.

Both halves are here, below any package that knows what a row *means*. What a
cell says is a domain question; that a pipe inside one has to be escaped, and
that a link renders as `[label](url)`, is not.

### core/memory.py

Per-repo authored memory, keyed by origin when the clone has one.

Memory topic files live under ``workbench_paths.memory_dir() / repo_key()``.
The key is ``<canonical_slug[:64]>-<sha256(identity)[:8]>`` so three values
that collide under a bare slug still get three directories. Identity is the
hosted origin (``host/owner/repo``) when ``remote.origin.url`` names one, so
a clone that moves keeps its memory; otherwise ``git_layout.shared_dir``.
Never Python's process-randomised ``hash()``.

### core/module_proxy.py

A command module standing in front of the submodules its flow is spread over.

A module under `ai/lib/cli/` re-imports the names its submodules define so a
test can reach one at `<command>.<name>` and patch it. A name imported between
submodules has one definition and several bindings: reading it can stop at the
first, since they are the same object, but writing it cannot — replacing a seam
means replacing it for every caller. `install` gives such a module the attribute
protocol that does both, and puts every binding back when the patch is undone.

Two submodules can also define a name each, meaning different things by it —
`gh.client` and `git.client` both have a `run`. A read resolves that to the
first of them, so a write follows the read: it reaches the bindings holding the
object the read returned, and leaves the other definition alone.

A caller passes every `ai/lib` module it imports, this one included — the set is
checked against the module's imports rather than curated, so a proxy listing
itself is the rule holding rather than a module patching its own attributes.

### core/pr_template.py

Where a repo's PR template is, and what it says — resolved in one place.

Three callers need the same answer: ``pr/describe.py`` for ``pr describe``,
``pr/create_content.py`` for ``pr create``, and the SessionStart hook that
tells the agent which template this repo ships. Before this module, the
since-retired Taskfile updater and ``pr describe`` each worked it out for
themselves and carried the candidate path list and the fallback
template as literals, under a comment asking whoever edited one to remember the
other. They had already drifted from GitHub: neither looked in ``docs/``, which
GitHub has always honoured, so a repo keeping its template there was told it had
none and got the fallback's headers pushed at it instead.

The resolution is a handful of ``stat`` calls against a checkout, so it is
re-derived on every read rather than recorded in config. A path cached in
``.workbench.yml`` is a second answer to a question the filesystem already
answers, and it is wrong the moment someone adds, moves, or deletes the file.
The rediscovery this module exists to stop was never the automation's — it was
the agent's, and the SessionStart line is what settles that.

The text is also parsed into ``## `` sections. Prose before the first heading is
preamble and never attaches to a section. ``## `` headings inside HTML comments
are ignored: they are not GitHub section boundaries, so they neither start a
section nor make the preceding live section optional via a deletability phrase
in that same comment. A section is optional when an HTML comment in its body
says to delete or remove the section; ``headers`` lists every heading and
``required_headers`` the ones a body must still carry. ``pr create`` and
``pr describe --body`` refuse a body that omits a required header, and the
SessionStart line names optional sections after ``optional:``. A required header
is present only when a line of the body is that heading (``line_is_heading``):
trailing whitespace is ignored, and a heading may carry extra text after the
header (``## Link ENG-123`` still counts as ``## Link``). A mention in prose, or
a nested heading such as ``### Follow-ups`` for ``## Follow-ups``, does not
count. A line equal to the heading counts wherever it sits, including inside a
fenced code block.

Bash reads through the CLI below rather than globbing for itself, the same way
it asks ``config_cli.py`` for a config value instead of parsing YAML twice. The
record it prints is:

    <relative path or empty><newline><template text>

The first line is the path relative to the repo root, empty when the repo ships
no template and the text that follows is this module's fallback. A path cannot
contain a newline, so the split is unambiguous — but note that a zero-byte
template yields a record with no newline at all, and a caller splitting on the
first one has to handle that rather than reading the path as the body.

### core/proc.py

One type for what a subprocess said, and one helper for running it.

`ai/` hand-rolls `subprocess.run(..., capture_output=True, text=True)` in
dozens of places, and each wrapper decides for itself what to keep. The ones
that return a positional tuple have no slot for stderr, so the cause of a
failure is gone before any caller can render it — `_gh_api` returning
`(returncode, stdout)` is why a 5xx from `gh` used to surface as an empty
message. Widening the tuple is not the fix: a caller reading fields by
name keeps working when a fourth thing needs carrying, and does not have to
learn the order.

`gh api` is the sharp case: it writes an API error body to stdout and its own
status line (`gh: ... (HTTP 503)`) to stderr, so a 404 is legible from stdout
while a 5xx or a dropped connection leaves stdout empty. A classifier reading
stdout alone calls that a success with no output.

So `run(cmd)` returns a frozen `CmdResult` carrying `returncode`, `stdout` and
`stderr`, and a caller reads what it needs by name:

| Read | What it gives you |
|---|---|
| `r.ok` | The command exited cleanly. |
| `r.detail` | `stderr` folded onto one line — what to quote in an error. |
| `r.combined_output` | Both streams, for classifying a failure by what it said. |
| `r.server_error` | The failure was a 5xx, so the remedy is to wait and retry. |
| `r.signalled` | A signal killed it; it never got to choose an exit code. |

`failure_message(action, r)` renders a failure without asserting a cause the
code has not established: it names the action, appends whatever the command
said, and calls out a 5xx separately, deciding that from `server_error` so the
message and a classifier reading the same result cannot disagree about which
stream the evidence was on. It accepts a raw `subprocess.CompletedProcess` too,
so a call site still running `subprocess.run` directly can report a failure
without converting first.

A signalled death is called out the same way, because it is the failure with
the least to say for itself: a process killed by SIGKILL or SIGPIPE writes
nothing on the way out, so every stream is empty and the bare action was all a
reader got — `git commit --allow-empty -m initial failed`, with no hint that
git never objected to anything and the machine simply ran out of room to
schedule it. The signal is named, and one that came from outside the process
says so; a fault signal (SIGSEGV, SIGABRT) does point at the command, so it
gets no such note. When the command explained nothing at all the exit code is
quoted, since it is then the only evidence there is.

An expired timeout is the same kind of answer. `run` converts it into a
`CmdResult` carrying `TIMEOUT_RETURNCODE` — the shell convention — with the bound
and the command quoted on stderr, and whatever the process wrote before it was
stopped preserved on both streams. Raising instead would need a handler at each of
the call sites that has none; as a result code it degrades through
`out`/`ok`/`lines` exactly as any other failure does, and it is contract rather
than an implementation detail: the eval scorers tell a timed-out case from a
failed one by it.

Output that will not decode as UTF-8 is the third answer of that shape. It
arrives as a `UnicodeDecodeError` raised by the pipe rather than by anything
the caller did, so `run` decodes with replacement and the bytes come back as
text on the result. A non-UTF-8 file in a diff used to abort a review run at
post-processing, after every agent had been paid for.

A caller running something that spawns its own tree passes
`kill_process_group=True` and gets a child in a session of its own, so an
expired bound takes the whole group. An expired bound is SIGTERM first, a
bounded `TERM_GRACE` for the child to act, then SIGKILL. git unlinks its
lockfiles (`packed-refs.lock`, `index.lock`, ref `.lock` files) from a sigchain
handler that SIGKILL never runs; the grace is that cleanup, not a second copy of
the expired tier. Signalling is not reaping: SIGKILL is posted and may not have
landed — `killpg` can be refused outright, and a child in uninterruptible sleep
does not receive it until it leaves that state — so every wait after a signal is
bounded, and what outlived it is named on the stderr the caller already reads.
Neither spawn path enters `Popen` as a context manager: `__exit__` reaps with an
unbounded `wait()` for anything but a `KeyboardInterrupt`, which would hang the
unwinding of an ordinary exception on exactly the child the kill failed to remove.
Both the default path and the group path spawn through `_run_popen`:
`subprocess.run` SIGKILLs on timeout and never yields the pid a TERM-first
ladder needs. The non-group path signals with `Popen.send_signal`, so the
handle that spawned the child is the one that stops it; the group path still
uses `killpg` because the rest of the tree has no handle here.

Both of the first two are also *recorded*, in `MACHINE_KILLS`. Returning them as
ordinary results is right for the caller and is exactly what makes them
invisible to anyone watching from outside: a starved `git commit` comes back as
`COMMIT_FAILED`, the caller handles it as designed, and whatever goes wrong
afterwards carries no sign that the machine was the cause. So `run` appends a
`MachineKill` on its way past, and a reader that wants to know can ask — which
is what `tests/conftest.py` does when a test fails, so a contention casualty
arriving through the code under test is as recognisable as one arriving through
a fixture. Nothing about the result the caller gets changes, and no branch here
knows it is being observed.

Two things about the child are decided here rather than by each caller. Its
stdin is closed unless the caller passes text for it, because inheriting stdin
is how a subprocess reaches a stream its parent was in the middle of using —
the MCP server's stdin is the JSON-RPC transport, and a tool reading one byte
takes it out of the stream. And `kill_process_group` decides whether an expired
bound kills the direct child or the whole group: a caller running something
that spawns a tree of its own needs the group, or a timed-out call leaves the
tree running with nothing holding a handle to it.

The exit codes and `DETAIL_LIMIT` are conventions rather than choices, so
`bin/local/validate-magic-values` holds their monopoly: anywhere under `ai/`, a
literal 124, 127 or 130 written where something exits with it or reads it back
is rejected, and so is a slice bound that respells one of the caps —
`DETAIL_LIMIT` here or `trail.EXCERPT_LIMIT` next door. It reads the values out
of the modules that define them, so renaming a constant fails that check rather
than quietly retiring it.

Named `proc` rather than `cmd`: `ai/lib` goes on `sys.path` ahead of the
standard library, and a module called `cmd` there would shadow the stdlib
`cmd` that `pdb` imports.

Stdlib only, deliberately. This is the module everything else in `ai/lib`
should be free to depend on, and pulling in `log`, `agent.usage`, or
`workbench_paths` from here would make that impossible.

### core/project_context.py

Which file holds a repo's agent instructions — resolved in one place.

``AGENTS.md`` is the only name. Pi reads it, and Claude Code reads it natively
from ``CLAUDE_CODE_MIN_VERSION`` — but only when no ``CLAUDE.md`` exists in the
directory chain. A ``CLAUDE.md`` anywhere in that chain, even a pointer file,
shadows the sibling ``AGENTS.md`` for Claude Code, so the workbench never
creates one and treats every tracked one as something to remove.

Every caller that reads or appends to the file — review preflight,
``workbench-rules project``, the SessionStart hook, ``ai sync``'s report —
asks here rather than carrying its own candidate list. Bash reads through the
CLI below, the way it asks ``pr_template.py`` for a template. A ``CLAUDE.md`` is
never read as instructions: it is only detected, so it can be reported.

The CLI prints one record:

    <relative path or empty><newline><state>

where state is ``agents``, ``legacy`` (a CLAUDE.md and no AGENTS.md), ``split``
(both) or ``none`` (``ContextState``). Exit 0 for every repo state; non-zero
only for a root that is not a directory. ``--shadows`` lists the CLAUDE.md
files instead, one per line.

### core/quota_throttle.py

A machine-wide backoff shared by every agent that hits a 429 on one provider.

Two review pipelines on one host used to each keep a process-local ladder
(``threading.Lock`` plus ``time.monotonic()``). After a shared quota 429 they
backed off independently and re-collided on the way up, because a monotonic
clock is not comparable across processes and a lock in one address space is
invisible to another.

A 429 is a fact about one provider's quota, so each provider has a ladder and a
file of its own: a 429 from xai holds back the agents calling xai, not the ones
calling Claude. Agents that name no provider share the default's, which is the
file this module always had.

The wait is a wall-clock timestamp in a JSON file, not a held flock. A crash
mid-backoff is therefore not a stale lock: the next process reads ``resume_at``
and waits out whatever is left. A dead pid in the file is diagnostic only, the
same way ``job_slots.holders()`` ignores one.

The file is rewritten in place under ``LOCK_EX``. ``os.replace`` would swap
the name onto a new inode, and two writers could then each hold ``LOCK_EX``
on a different inode — the flock follows the inode, not the path.

### core/report.py

How a tool writes a machine-readable report to stdout.

A tool's stdout is its contract with whatever launched it, and the shape of
that contract is the same everywhere: one JSON object (indented by default),
or a stream of them a reader can tell apart. Neither is domain vocabulary, so
it lives here rather than being spelled out again in each binary that reports.

### core/rule_skills.py

Skills whose body is rule text rather than a procedure.

A rule in ``ai/guidelines/rules/`` is loaded into every session, by both Claude
Code and Pi. Guidance that applies only sometimes is written as a skill
instead, because description matching is the one conditional load both
harnesses share. A skill that carries a rule's text declares it with
``kind: rule`` in its frontmatter.

Tools that read the rule set — to match review comments against it, or to
decide whether a memory is already covered — must read these skills too, or
moving a rule into a skill reads as the rule having been deleted. This module
is the one place that says which skills those are, so the marker is read one way.

### core/run_events.py

The append-only history of one run or one PR target: `<dir>/events.jsonl`.

The only Python that opens the file. Each line is one JSON object built by
`record`: `schema_version`, `kind`, `at` (`now_iso`, the UTC second), then the
event's own fields. A history is a record of what happened, never state:
nothing reads it to decide what a run does next.

`append` writes the whole line with one `O_APPEND` write, so writers appending
side by side never interleave inside a line. It never creates the directory,
so an append racing a reap fails instead of resurrecting a deleted run.
`append_or_warn` is the policy every command writer uses: an append that fails
warns once per key on stderr and never fails the caller, whose own state stays
authoritative. `read` returns the parsed events in file order and counts what
it skipped: a torn line, a line that is not a JSON object, or one with no
string `kind`. An unknown `kind` is returned like any other, so a history
written by a newer build still reads. `latest_decisions` is the last
`decision` per (`item`, `finding`): the latest operator verdict wins.

### core/run_lock.py

Advisory whole-run lock, scoped to what a run targets and, when it writes
to a checkout, the checkout too.

Two concurrent runs against one PR corrupt each other: they both
read-modify-write that target's ``state.json``, and with ``--fix`` they both
edit and commit the same checkout. This serializes them at the process level —
a second run refuses to start rather than interleaving.

The lock is keyed on the target, not the caller: ``pr review 2973`` from a repo
root and ``pr review --self`` from inside the PR's own worktree take the same
lock, while reviews of two different PRs launched from one directory take two.

That key is ``(origin repo key, branch)`` and says nothing about *where* a run
writes. Two runs can name different branches and mutate one checkout: a ``--pr``
run keys on the branch GitHub reports for the PR, while the worktree it was
launched in stands on whatever it stands on, and ``pr.context`` only relocates a
run to a branch's own worktree when it was given ``--branch``. Both runs then
take different target locks, both succeed, and both edit and commit in the same
tree.

So a run that writes to a checkout locks that too, keyed on the checkout's own
``--absolute-git-dir`` — per linked worktree, not per repo. The two locks answer
different questions and neither implies the other: the target lock asks whether
this PR is being worked on, the checkout lock whether this working tree is being
written to. Both are non-blocking and always taken target-first, so a pair
cannot deadlock against another pair.

A caller that writes to no checkout, or whose worktree git cannot resolve, takes
the target lock alone.

Every holder takes its scopes through ``hold``, in one order — the target,
then the checkout — so with every take non-blocking no two ``pr`` processes can
deadlock.

A third kind sits outside those scopes. ``Resource`` is a lock on a path
the caller names, with no env marker: a child neither inherits it nor
passes through it. ``hold_resource`` takes it. ``create=False`` (the default)
refuses a missing parent directory rather than creating it, so a late
taker cannot resurrect a directory that ``gc`` has removed. A resource never
nests: a second ``hold_resource`` on a lock this process already holds raises
``LockReentry``, because two holders of one resource in one process is a
programming error, not contention.

A take that loses the flock to a vacated record — empty, already
``released``, or a pid that is gone — retries with a short doubling pause
(``VACATED_PAUSE_S`` doubling to ``VACATED_PAUSE_MAX_S``, total
``VACATED_BUDGET_S``) rather than refusing a prober. A live holder is still
fail-fast. ``fcntl.flock`` contention is ``BlockingIOError``; any other
``OSError`` (``ENOLCK``, ``EBADF``) propagates, matching ``core.tree_lock``.

Uses ``fcntl.flock`` on ``<target_dir>/run.lock`` and on
``<git-dir>/workbench-run-tree.lock``. The kernel drops both when the holder
exits for any reason, including SIGKILL, so there is no stale-lock state to
reap.

Neither file is ever deleted, so a machine accumulates one ``run.lock`` per
target it has ever run against and one ``workbench-run-tree.lock`` per
checkout it has ever written to — the two counts need not match, since a
target can be worked from several checkouts and a checkout can serve several
targets. Nearly all of the accumulated files name processes that exited long
ago. That is not a leak and deleting them is not maintenance: the record is what
makes the next contender's error message name a command rather than a pid.
**The presence of a lock file says nothing about whether a lock is held** — a
dead pid in one is the normal case rather than evidence of a crash. A released
record carries a ``released`` timestamp, written under the flock just before
it is dropped; a held one has ``released: null``. To ask the kernel rather
than read the file, call ``is_held`` for a target or ``tree_hold`` for a
checkout; ``lib/run_lock_cli.py held-tree`` is the second for a caller that
is not Python (``bin/wt-cleanup``).

Which locks a run takes is not decided here. Every ``pr`` command declares its
scopes on its ``Need`` in ``cli.registry``, and ``cli.locks`` takes them:
``pr``'s dispatcher before it fetches or dispatches, and ``claim_declared`` in
the five entry points that can be run without ``pr`` — ``review``,
``ci-check``, ``review-threads``, ``pr-rebase`` and ``pr-describe`` — so
bypassing ``pr`` does not bypass the lock. Under ``pr`` a delegate's claim
finds the lock already in this process's registry, or in
``WORKBENCH_RUN_LOCK`` or ``WORKBENCH_RUN_LOCK_TREE`` when it is a child,
and passes through.
``bin/local/validate-run-locks`` refuses a lock taken anywhere else.

The one late acquisition is ``lock_checkout``, for a review that learns which
tree it writes only after setting it up or switching to it. It refuses unless
the target is already held — here or, by its marker, by the parent — which
keeps the late checkout after its target in the one order every holder uses.

The five are the whole list. ``review-post`` and ``review-rebuild``
are the remaining delegates and take no lock of their own, for a reason that is
not laziness: neither resolves a repo context. Both work from a review
directory and the ``meta.json`` beside it, whose ``repo`` is a ``owner/repo``
slug rather than a remote URL — and the two do not key alike, because
``pr.target`` reduces a local remote to its trailing path segment. A lock keyed
from the sidecar would name a directory no other run uses, which is worse than
no lock: it would report success while excluding nobody. They run under a
``pr review`` that holds the real lock across the subprocess, and a direct
invocation of either is undocumented.

Ownership is asked twice, in order, and the two questions differ in what they
can prove. First a process-local registry of the flocks this process itself
took: that one *is* proof — we opened the descriptor and took the flock here,
so a hit is a lock we hold and re-taking it is a no-op rather than a refusal.
Only on a miss is the env marker consulted, and it remains membership in a
list, which does not prove the flock is ours. A value exported into a shell by
hand, or left behind by a run killed before its ``finally``, therefore still
reads as ownership. Proving it would mean re-probing a lock another process in
our tree holds, which fails precisely because it is held; the marker is the
only thing that can answer for that case, so it is trusted there — and only
there.

That registry is what lets one process hold locks on several targets at once,
since ``flock`` is not re-entrant across file descriptors. The marker carries
all of them: an ``os.pathsep``-separated list of every value this process holds
for that var, after whatever its parent exported, so a subprocess passes
through any lock its ancestors hold rather than only the innermost. It is
derived from the registry rather than saved and restored per call, because a
``claim_for_process`` take outlives the block that displaced a value. A caller
that wants a child to reach only some of what it holds hands the child an
environment of its own — ``batch.targets.child_env`` names one item's target,
so a batch step cannot ride the batch's hold onto another PR.

### core/schema_gen.py

JSON Schema generation from Python dataclasses.

Produces JSON Schema from dataclass definitions, describing the documents
`serde` will accept for them. `serde.classify` owns what a type hint means;
this module only decides how each kind is written down, so the schema a model
reads and the reader that accepts the model's answer cannot disagree about
which shapes are legal. Both dispatch on `classify`'s one answer, so a new
`HintKind` fails a test in every module that has to handle it.

One case needs the dataclass's help. A class that reads more than one stored
shape through `_from_raw` — a legacy string, a renamed key — is the only thing
that knows what those shapes are, so it also defines
`_raw_schema(object_schema)`, returning the widened fragment. Without it the
published schema would call a document invalid that `serde` reads without
complaint; a test fails any `_from_raw` class in `ai/lib/` that does not define
one.

This is what fills the output schema half of a tool's `--tool-schema` contract —
see `tool_parser`.

### core/serde.py

Generic dataclass serialization with enum support.

Replaces hand-written _to_dict/_from_dict pairs. Uses dataclasses.asdict()
for serialization and type-hint-driven reconstruction for deserialization.

`classify` is the type-hint walk itself, exported because reading a value is
not the only thing that has to know what an annotation means — `schema_gen`
describes the same hints to a model and dispatches on the same answer.

### core/session_lock.py

Which worktrees an interactive agent session is editing right now.

An unattended fix pass and a person editing in Pi or Claude Code are two
writers in one working tree, and neither can see the other. The pass commits
what it finds, so a half-finished edit lands in a commit nobody reviewed.

The three locks in this package answer three different questions, and taking
the wrong one is worse than taking none:

``run_lock``
    One workbench command per checkout — an exclusive flock held for the
    length of a ``pr`` run.
``tree_lock``
    A validator is *reading* this tree, so nothing may edit it. Both edit
    guards refuse writes while it is held, so a session that took this one
    would block its own edits.
``session_lock``
    This module. A person is editing here, so an unattended pass must not
    commit.

A record, not a flock, and that is the design rather than a shortcut. A flock
is held by a process, and under Claude Code there is no process to hold one:
``SessionStart`` and ``SessionEnd`` are short-lived subprocesses whose locks
die with the hook. Holding one would take a daemon per session, and a daemon
that dies while its session lives is a lock that lies. So the holder is the
harness process itself, named rather than attached to.

Kill-safety comes from the pid instead of the kernel. A record is live only
while its pid exists *and* was started at the recorded time: ``ps -o lstart=``
returns non-zero for a dead pid, so a session killed with SIGKILL leaves a
record the next reader prunes, and a pid recycled onto an unrelated process
fails the start-time match rather than impersonating the session that died.
That is strictly more than a bare ``os.kill(pid, 0)`` — which is all
``tree_lock._alive`` needs, because there the flock is the verdict and the pid
only names a holder in a diagnostic. Here the record *is* the verdict.

Several sessions in one worktree are legitimate, so the file is JSONL with one
object per holder, as ``tree_lock``'s is.

A session also holds at most one *reached* tree (``claim_reached``), the one
it most recently worked in from elsewhere; the per-pid state under
``session-reach/`` names it so the next claim can release it.

### core/session_lock_cli.py

Command-line face of the interactive session lock.

Separate from session_lock.py so the library stays importable without argparse
ceremony, and so each harness's hook has one file to invoke.

Unlike ``tree_lock_cli``, nothing here wraps a child process. That module's
lock is a flock, which lives only while a process holds the descriptor, so the
work has to run underneath it. This one records a pid and returns — which is
the whole reason a record was chosen: the harness process is the holder, and a
hook that exits immediately can still name it. See ``session_lock``'s header.

### core/sessions.py

Session transcripts, across every agent harness on this machine.

The Python owner of what a session is and where one lives. Before this module,
four skills — dream, promote, retro, wiki-capture — each answered that question
themselves, and each answered it with Claude Code's directory layout. Interactive
work moved to Pi and all four went quietly blind: on 2026-09-16 the trailing week
held 124 Pi sessions carrying 802 human messages that no consumer could see, and
``dream-scan`` reported 775 signals of which every one was an agent preamble.

Two things make a harness's sessions findable, and the harnesses disagree on
both, so both live in ``HARNESSES`` rather than at any call site:

*Layout.* Claude keeps one directory per session cwd, with its transcripts
directly inside. Pi does the same but also writes subagent transcripts flat at
its sessions root, so walking project directories alone excludes them — 405 of
them on this machine, dropped without reading a byte. Claude has no such
separation; its headless runs land beside interactive ones and are told apart by
content instead, which is what ``is_automation_prompt`` is for.

*Record shape.* Claude writes ``{"type": "user", "message": {...}}``; Pi writes
``{"type": "message", "message": {"role": "user", ...}}``. ``iter_user_messages``
normalises both to ``UserMessage`` so consumers never branch on harness.

The slug a directory is named for is deliberately never parsed back into a path.
Claude's transform maps every non-alphanumeric to ``-``, so ``a-b`` and ``a_b``
both become ``a-b`` and the original is unrecoverable; Pi's transform
(``pi_session_slug``) only replaces ``/``, ``\\`` and ``:`` — a dot, a space, an
accent, an emoji all survive verbatim — so the two harnesses do not even agree
on the encoding, and the harness-neutral ``canonical_slug`` (which replaces
everything outside ``[A-Za-z0-9_]``) matches neither one's store. Both write
the cwd *into* the transcript, which is a fact rather than an inference, so
``project_path_of`` reads that. The slug is written, never read.

Memory is no longer addressed from here. It is keyed by repo identity under
the data root, which every harness reads the same way — see
``ai/lib/core/memory.py``. What remains here is the session stores, which are
genuinely harness-shaped: one directory per harness, per cwd slug.

``lib/ai/session-count.sh`` is the shell expression of the same model, for the
Stop-hook gates that cannot afford a Python start-up. ``tests/sessions_ssot.bats``
runs both against one fixture tree and fails when they disagree.

### core/signal_relay.py

Forwarding signals to a child that may not exist yet.

Two wrappers in this package hold a lock for the duration of a command —
`job_slots_cli` holds a share of the test-parallelism pool, `tree_lock_cli`
holds the validation lock on a tree — and both run that command in its own
session so a terminal Ctrl-C does not reach it by process-group membership.
That makes the signal handler the only thing that can deliver a stop, and it
makes the *ordering* of the handler against the spawn load-bearing.

Both had the same bug: handlers installed after `Popen`, leaving a window in
which the child exists and the handler does not. A signal landing there is
taken with default disposition, so the wrapper dies without forwarding and the
child — alone in its new session — is never told to stop, while the lock the
wrapper was holding is released and the work runs on untracked.

One owner rather than a copy per wrapper. A second implementation of a
primitive this subtle is how the two come to disagree, and the bug above was
already present in both files in the same shape.

A third caller, `otto_queue.ticket`, runs its command in the *foreground*
instead: same process group as the terminal, Ctrl-C and hangup left to the
terminal, SIGTERM forwarded to the child's pid.

A fourth, `otto_queue.job`, runs a queued job in its own session with its
output sent to the job's log.

### core/stages.py

One stage of a run: announced to the person watching and recorded in the trail.

`stage(label, index, total, trail=)` is the only way a command narrates a
stage. It prints `[2/5] Triage…` through `core.log` when the stage begins and
`[2/5] Triage done (14s)` (or `failed`) when it ends, and opens a `trail.span`
carrying the stage's index and total, so `otto-log show` replays the run the way
it looked live. `stage_line` is the one formatter: the live display and
`core.trail_view` both call it, so a stage reads the same in both.

Progress goes to stderr only, so a command's JSON on stdout is untouched. It is
plain lines rather than a redrawing bar on purpose: these runs are mostly
background jobs, agent captures and CI, where one line per stage is the right
form, and `core.log` already drops colour off a TTY and under `NO_COLOR`.

`label` is the phase's own (`PHASES[phase].label`) so a stage has one name
wherever it is scheduled, logged or reported.

A stage ends `failed` when its body raises, and also when a body that returned a
status instead of raising records it: `with stage(...) as st: rc = st.result(run())`.
The same verdict is on the span's end event, so `otto-log show <invocation>`
replays it. `Stages` numbers a command's stages in the order they start, so a
stage the run does not need takes no index and the last index can fall short of
`total`. `pr batch status` serves the stage each running step is in, read back
with `open_stage` (`batch.step_stages`). Colour is dropped off a TTY and when
`NO_COLOR` is set to a non-empty value.

ceiling: stdlib lines, no progress library. Upgrade trigger: live TTY redraw is
wanted, in which case adopt `rich` behind `stage` and keep `stage_line` for the
replay. The span fields (name, duration, `data`) are named so an OpenTelemetry
export would be a mapping.

### core/strict.py

Strict reading of a dataclass from JSON someone else wrote.

`core.serde.from_dict` is lenient on purpose: the files it reads are caches
and state this workbench wrote itself, and a value that will not coerce is
better dropped to its default than allowed to fail a run. A document an agent
wrote is the opposite case. Dropping what does not fit is a silent repair, and
the reader has to say exactly what is wrong so the agent can fix it.

`load_strict` checks a parsed JSON value against a dataclass and reports every
disagreement by JSON path (`$.findings[2].id`). Only once there are none does
it build the instance, through the same `from_dict`. Both readers dispatch on
`core.serde.classify`, so the two cannot disagree about what a hint means.

`example_json` renders an instance the way `to_dict` writes it. A prompt that
shows an agent the shape to write shows it with this, so the example and the
reader are one schema.

### core/suite_watch.py

Supervise a test-suite child and say what it is doing.

A parallel bats run with GNU ``--keep-order`` buffers TAP until the current
head file finishes, so a slow suite and a stuck one look the same: silence.
This wrapper leaves the child's stdout alone — the TAP / pytest stream the
pre-push hook parses — writes one heartbeat line to stderr every
``TEST_HEARTBEAT_SECS``, and exits with the child's status.

Waiting on the child is :data:`core.timeouts.UNBOUNDED` because the suite *is*
the work. A bound would convert a large or contended run into a false failure;
the heartbeat is what makes that wait observable rather than a hang.

### core/syntax.py

Cheap syntax checks for text that has just been merged.

`pr rebase --fix` used to treat a marker-valid resolution as success, so a Go
file that ended with an extra `}` reported the rebase complete and printed a
force-push command. The pre-push hook was the first thing that objected, after
the user had already been handed that command.

This module answers one question: does this text still parse as the language
its path claims? It is not a formatter, a linter, or a build. `gofmt`
whitespace differences do not fail. Unknown suffixes pass. The checkers that
exist are the cheap ones — `gofmt -e` on stdin, `ast.parse`, `bash -n`,
`json.loads`, `yaml.safe_load_all`, `tomllib.loads` — and anything they cannot
run is a pass, because a rebase blocked on a missing parser is worse than one
that ships a file the next hook will catch.

### core/text.py

Text a human reads, formatted the same way wherever it is written.

Stdlib only, and no domain vocabulary: what lives here is the formatting a
count or a phrase needs before it reaches a log line, a PR comment or a review
document, so a module that only wants to say "3 findings" does not have to
import the review layer to say it.

### core/timeouts.py

How long a subprocess may run, decided once instead of at every call site.

`ai/` decided this in 22 places and four different ways: constants scoped to one
module, bare literals at the call site, a caller-supplied argument, and — for
most of the git client — nothing at all. The same operation got a different
bound depending on which file it was called from; a single `gh api` round trip
was 30s in `gh.pr_reads`, 10s in `pr-rebase`, and 10s in `retro-scan`. No
principle separated those numbers. They were what whoever wrote each site
happened to pick.

Leaving the choice with callers is what produced the spread, so the fix is not a
better default for `timeout=` — it is taking the decision away from the call
site. A caller picks a tier that describes its operation; it does not pick a
number.

The tempting axis for those tiers is how long the work takes. The axis that
actually predicts the right answer is **what bounds the cost**:

| Tier | For | Why |
|---|---|---|
| `QUICK` | A session hook reading one file | Should answer instantly; a breach is a wedged process, never real work. |
| `LOCAL` | Flat-cost local reads — `rev-parse`, `merge-base`, `log`, `diff`, a `yq` parse | Scales with neither history nor tree size in any way that approaches the bound. |
| `NETWORK` | One round trip — a single `gh api` call, a tracker CLI, an HTTP request | Bounded by latency, not payload, so a breach means the far end stopped answering. |
| `LAUNCH` | Starting a heavyweight local process — a Node program that loads its extensions before it answers (`pi --list-models`, `pi --version`), or a short script that starts several interpreters (`mise hook-env` restore) | Flat cost, but the cost is process start-up, which a loaded machine stretches several-fold; a breach still means a hang. |
| `TRANSFER` | Data-proportional over a socket — `fetch`, `gh api --paginate` | As large as the history or the result set, but a socket can stall in a way waiting will not fix. |
| `REFRESH` | A package or self-update that downloads and installs (`pi update`) | Bounded to catch a stall, not to size the work — git fetch and npm install can hang on a dead socket. |
| `SYNC` | A whole `otto-workbench sync` run by an unattended scheduler | The sum of the bounded refreshes it contains, so a healthy sync is never cut short and a hung one still ends. |
| `UNBOUNDED` | `worktree add`, `commit`, `push`, `rebase`, `checkout`, `stash`, `add`, `status`, `merge`, `grep` | A bound would be wrong, not merely large. |

For QUICK, LOCAL, NETWORK and LAUNCH the cost is the same whatever the
repository holds, so a breach means something is genuinely wrong — a hang, a
dead socket, a deadlock — and a timeout is a hang detector. TRANSFER and
REFRESH cost whatever the payload costs, and the bound is generous so healthy
work finishes; a breach is still a stall, not a large input. UNBOUNDED is the
remaining case, where a fixed timeout silently converts a large repo into a
broken tool, which is why it exists and is spelled out rather than omitted.

`bin/local/validate-timeouts` holds the table's monopoly: it rejects a numeric
literal and a bare `None` on any `timeout=` argument under `ai/`, and rejects a
`proc.run` or `subprocess.run` call that writes no `timeout=` at all. Reading
only the bounds that were written down left the omission invisible, which is the
case this table exists to eliminate — a call with no bound is indistinguishable
from nobody having thought about one. Nothing under `ai/` is exempt.
`ai/claude/mcps/server.py` was, on the reading that running under
`uv run --no-project` put `ai/lib` out of its reach — but it puts that directory
on `sys.path` itself, which is how it imports `tool_registry`, so `timeouts`
came along with it and the exemption only meant the file went unchecked.

Three numbers deliberately stay outside it. `ci-check --wait-timeout`,
`eval.task.EVAL_CASE_BUDGET` and the MCP server's `TOOL_CALL_BUDGET` are
deadlines for work that could reasonably keep going, not bounds on a subprocess
that should already have answered; they say how long something is *worth*, which
is a different question.

Stdlib-only and importing nothing, so that `proc`, `git.client`, and everything
built on them can depend on it without a cycle.

### core/tool_parser.py

ToolParser — drop-in argparse replacement with self-description.

Two hidden flags let one script read another's argparse parser rather than keep
a mirror of it. Both are answered here, and any script built on ``ToolParser``
supports both for free.

``--tool-schema`` emits a JSON document describing the tool's name, description,
input schema (derived from argparse actions), and output schema (explicitly
annotated). ``build_schema`` is the same document without the flag, which is
how a caller that already holds the parser asks — ``cli.schema`` reads it to
answer for a ``pr`` subcommand.

The flag is no longer how tools are *discovered*. MCP reads the registry and
imports the schema (see ``ai/claude/mcps/server.py``); it used to glob nine
``bin`` directories, byte-grep each executable for a marker, and spawn every
match. What the flag remains is the contract a skill's ``output_schema``
cites and the string a reader runs to see it — ``pr ci --tool-schema``.
``bin/local/validate-skills`` holds a skill to it: the tool it names must
publish a schema, or the skill cites a contract nothing answers for.

The output schema is generated from the tool's dataclass by ``schema_gen``,
which describes what ``serde`` will accept for each field rather than deciding
that for itself.

Argparse introspection that reaches past the public API is collected here —
``value_taking_options`` and ``subparsers`` — so a caller never has to.

``value_taking_options`` answers which of a parser's options consume a
following value. ``pr`` reads it off a delegate's parser before deciding
whether a bare token is the command's target or some other flag's argument;
without it, ``pr comments --reply 3777767789`` reads the reply ID as a PR
number and swallows it. It was once a ``--value-flags`` flag each delegate
answered in a subprocess, because the delegate's parser lived in another
process — at 85-152 ms a call, with three degradation paths for a child that
might be missing, hang, or exit non-zero. ``pr`` now imports the parser and
asks it directly, and a delegate that will not import is left to raise: it
cannot run either, so degrading would misclassify the target and then fail
dispatch anyway. ``--tool-schema`` is unaffected — it shares this module with
that protocol and nothing else.

One constraint comes with a flat list of option strings: every *option* the
parser declares must consume exactly one value. It cannot express ``nargs='?'``,
``'+'``, ``'*'``, or an int above 1, so the function refuses to answer rather
than report a wrong arity. Positionals are unconstrained (``review``
declares ``args`` with ``nargs='*'``).

``enum_arg`` is here for the same reason from the other side: it is the argparse
``type`` every enum-valued option in the workbench is declared with, so the
message a bad value gets is written once rather than per parser.

### core/trail.py

Structured trail logging for otto-workbench AI scripts.

Every script appends to one root, ``workbench_paths.trail_dir()``, in a file
named for the emitting event's UTC month. Months past ``TRAIL_KEEP_MONTHS``
are dropped as runs start, so the root stays bounded whatever writes to it.
The --debug flag controls stderr echo only; whether a run is recorded at all
is the caller's ``record`` argument to ``Trail.start``.

One root for every script — ``~/.local/state/workbench/trail/YYYY-MM.jsonl``,
one file per month. ``otto-log recent --repo <org/repo>`` narrows it to one
repo; ``otto-log query --pr <n>`` finds every record for one PR, including the
terminal ``pr_outcome`` event ``pr gc`` writes when the PR merges or closes.

One user command is several runs: ``pr review`` calls ``review``,
which calls ``review-orchestrate``, and each opens its own trail with its own
``invocation``. They are tied together by ``root`` — the invocation of the
outermost recorded run, carried in ``TRAIL_ROOT_ENV`` and recorded on every
event a descendant writes. The variable is process environment, which is what
lets the correlation survive whether the descendant is a child process or an
in-process call: the root is published before a nested ``Trail.start`` reads
it either way. ``otto-log show <root>`` renders
the whole command as one timeline and ``otto-log query --root <id>`` selects it,
while ``--invocation`` still addresses one process on its own.

Every event also carries ``origin``: the pid, the parent pid, the parent's
program name, the terminal (``""`` when there is none), the harness the run
started under, the otto-queue entry it runs under (``queue_entry``, an integer,
when the worker exported one), and the run's own command line, bounded at
``ORIGIN_COMMAND_LIMIT``. It is read once per process in ``Trail.start`` and
copied onto each record, because a launcher can only be named while it is still
alive — a fix pass that wrote into an actively edited worktree could not be
attributed to anything after the fact, and the record it left said what it did
but never who asked. Each field is best-effort and an unanswerable probe is
omitted rather than blanked, so ``event.get("origin", {})`` reads the same for a
run that could not be asked and a record written before the field existed.
``origin`` is optional and so does not move ``schema_version``; ``context``
stays what the run was working on, which readers still compare whole.

The root keeps six months, counting the month in progress
(``TRAIL_KEEP_MONTHS``). Every trail drops what falls outside the horizon as it
opens, so growth is bounded whatever writes to the root, and
``otto-log prune --keep <n>`` sweeps at a horizon you name when a machine is
short of space. A file whose stem is not a month — ``legacy.jsonl``, where the
cutover migration parked the pre-cutover history — is never dropped: its name
cannot place it in time, and nothing appends to it, so it is a fixed size
rather than a source of growth.

Beside the month files, ``trail/artifacts/<YYYY-MM>/`` holds the whole of what a
failing command printed: a record written by ``Trail.failure`` carries only the
tail under ``error`` and points at the artifact under ``log``, so the JSONL stays
readable while nothing is lost. One artifact keeps at most ``ARTIFACT_LIMIT``
bytes (2 MiB) of its command's tail under a line saying what was dropped, and an
artifact month ages out on the same six-month cutoff the JSONL files take — a
record and the output it names go together.

### core/trail_query.py

Reading back what `core.trail` wrote — discovery, parsing, filtering.

`trail.py` owns the write path and the file naming; this owns the read path
over the same root. They are split because the readers are no longer only
`otto-log`: a scan that reports on the machine's own tooling — what ran, what
failed, how often — answers that from the trail, and shelling out to the CLI to
parse its rendered lines back into records is a worse version of importing the
three functions that produced them.

A window is applied twice on purpose. Once at the filename, which is what lets
a year of history stay unopened, and once per record in `filter_events`, which
is what makes the boundary exact.

### core/trail_view.py

What `otto-log` prints about the trail.

That is one event as a line, one command as a timeline with its header, a
listing as one row per command, and the `prune` report, plus the read
subcommands that select what to print.

Not: discovery, parsing or filtering (`core.trail_query`), writing or sweeping
(`core.trail`), the usage table (`agent.usage_stats`), argument parsing
(`cli.otto_log`).

### core/tree_lock.py

Advisory lock declaring that a tree is being validated.

Editing a working tree while a gate validates it silently invalidates the run:
the job reports against a tree that no longer exists, and nothing in its output
says so. A green gate is exactly as green when its inputs changed underneath it.

Rather than have every consumer infer which background jobs are validating —
matching command strings against a job registry no harness reliably exposes —
the validator declares itself here and anything that wants to know reads one
file.

Shared, not exclusive: several validators legitimately run over one tree
(``pre-push`` calls ``validate-all`` then ``run-tests``), so they hold
``LOCK_SH`` and coexist. A reader asks "is anyone validating?" by probing for
``LOCK_EX``, which fails exactly when at least one holder exists.

Uses ``fcntl.flock`` on ``<git-dir>/workbench-validate.lock``. The kernel drops
the lock when the holder exits for any reason, including SIGKILL, so there is
no stale-lock state to reap. That is the whole reason for flock over a pid
file: a crash under a pid file leaves every edit in the worktree blocked until
someone finds and deletes it, which is worse than the bug this prevents.

Distinct from ``run_lock.py``: that one is exclusive, keyed on an arbitrary
target directory, and serializes ``pr`` runs. Distinct from ``job_slots.py``:
that one is counted, keyed on the machine, and hands out test parallelism.
This one is shared, keyed on a git worktree, and serializes nothing — it only
publishes a fact.

### core/tree_lock_cli.py

Command-line face of the tree validation lock.

Separate from tree_lock.py so the library stays importable without argparse
ceremony, and so bash has one file to invoke. See that module for why the lock
must wrap a child process rather than be claimed and returned from.

### core/version.py

What version of the workbench is running, answered in one place.

This used to live in `ai/bin/_version.py` alone, and nothing under `ai/lib`
could import it — so every library caller that wanted a version took one by
injection, and every caller that was not handed one fell back to the literal
string `unknown`. That fallback is invisible at the call site and permanent on
disk: a review written through `pr review` recorded `generator: review
unknown` for months, because the in-process dispatch path had no shim to inject
from, while the same review written through `ai/bin/review` recorded the real
version. Two spellings of one fact, decided by which entry point the operator
happened to use.

Resolution is by layout, so it answers in both places the code runs:

* A checkout has `.github/.release-please-manifest.json` three levels above
  this file, and a git directory to take a short SHA from.
* The packaged tarball has neither. It ships a `VERSION` file beside `lib/`,
  which is what `ai/bin` fell back to reading, and no `.git` at all.

`unknown` survives as the last resort — a version nobody can resolve is still
better recorded than crashed on — but it is now the answer to "neither layout
is present", rather than to "no caller passed me anything".

### core/workbench_paths.py

Where the workbench keeps things.

Four user-level roots — config, state, cache, and data — each resolving through
the same chain:

    WORKBENCH_<ROOT>_DIR  →  XDG_<ROOT>_HOME/workbench  →  built-in default

This module is the Python owner of those roots. Two other definitions express
the same chain and must stay in step: ``lib/constants.sh`` for shell, and
``zsh/config.d/aliases/docker.zsh``, which cannot source ``constants.sh`` at
shell startup. ``tests/workbench_roots.bats`` cross-validates all three.

Roots are resolved per call rather than frozen into module constants: the
environment is routinely set after import — by tests, and by callers that
re-point a root before invoking a subprocess — and an import-time constant
would capture whichever value happened to be live when the first importer
loaded this module.

### core/workbench_rules.py

Machine-local coding-rule layers: override files, generated workbench.md, AGENTS.md.

`workbench-rules` is the CLI; this module owns the paths, the writes, and the
domain aliases. The generated layer is under the state root, the operator's
overrides under the config root, and the repo's `AGENTS.md` under the worktree
`project_root` names — never a walk up looking for a `.git` directory.

### core/workspace_docs.py

The frontmatter and filename contract for plans and specs in a repository's workspace.

A plan or spec under `<container>/workspace/{plans,specs}/` is named `<slug>.md` (lowercase
kebab-case, with no date prefix and no `-plan`/`-spec`/`-design` suffix) and opens with a flat
frontmatter block. This module owns that contract: which filenames and keys are valid, what each
may hold, and what a file is missing. Every consumer asks it, so none of them restates a rule.

`status`, `branch` and `created` are always present. `branch` takes one or more comma-separated
branch names, `not-created` (the work has no branch yet) or `n/a` (no branch applies), so a
missing value never has to be interpreted. `created` is `YYYY-MM-DD`. `pr` takes one or more
comma-separated PR numbers (required once `status` is `shipped`). Kind, updated time, title and
progress are derived from the path, filesystem metadata and body, never stored in frontmatter.

Finished documents are moved into `archive/` under their kind (`plans/archive/`,
`specs/archive/`). An archived document keeps its frontmatter and its status, so a `shipped` one still
names the PR(s) that shipped it, and it meets the same contract as a live one. What archiving does to a
document is only where it lives: the lister hides it unless asked, and a plan still finds a spec that
has been archived. `ARCHIVABLE` is the statuses that may be archived — work that is no longer live.

`parse`, `check_name`, `normalize_name`, `kind_of` and `derive` are pure: text and path arithmetic
only, no filesystem. `derive` reads what a document says about itself outside its frontmatter —
its first heading and its checkbox counts — so a lister shows them without storing a second copy
that could disagree.

The workspace also holds prototypes, `prototypes/<topic>/v<N>/...` — whole folders of plain web files,
not documents, so they carry no frontmatter. `prototype_path` judges only where such a file may sit.

Public: `Kind`, `Status`, `DocMeta`, `Problem`, `Parsed`, `Tasks`, `Derived`, `WORKSPACE_DIRNAME`,
`ARCHIVE_DIRNAME`, `PROTOTYPES_DIRNAME`, `TMP_SCRATCH_DIR`, `ARCHIVABLE`, `FRONTMATTER_DELIMITER`,
`NOT_CREATED`, `NOT_APPLICABLE`, `parse`, `check_name`, `normalize_name`, `kind_of`, `is_archived`,
`in_workspace`, `in_prototypes`, `is_slug`, `prototype_path`, `round_number`, `derive`, `lacks_frontmatter`.

### fix/baseline.py

Telling a red verify run the pass caused from one it inherited.

`fix.suite` runs the repo's checks over the tree a fix pass is about to commit,
and a red result withdraws every fix the pass claimed. That is right when the
pass broke something, and wrong when the tree was red before the pass began —
a hand commit's failure then demotes an unrelated import hoist, and the commit
body tells the reader the pass is to blame.

So a red run is asked once more, of the tree the pass started from. The engine
snapshots that tree before the agent runs (`snapshot`), and on red this module
checks it out into a throwaway worktree and runs the same command with the same
selection — `fix.suite.FIX_PATHS_ENV` names the pass's paths, so a selector
that reads it picks the same tests over the older code. A failure both runs
share is inherited. Only when every failure the pass run names is inherited
does the verdict become `PREEXISTING`; a new failure beside an old one stays
`RED`, with the old ones named in the note.

Re-running the same selection, not just the failing tests, keeps the repo the
owner of its runner: the engine cannot know how to run one test in an arbitrary
repo, and `fix.suite` explains why it does not invent one.

### fix/suite.py

Running the repo's own checks against what a fix pass just edited.

The pipeline had two agents and no runner. One answers findings, the other
checks those answers — and `verify-fixes.md` says outright that a path nothing
named covers is *not verified*, not a reason to run everything. So nothing in
the pass ever asked the question a regression answers to: **did this break
something nobody named?**

Both of the regressions that motivated this module were that question. A fix
pass deleted an import its own file never used — correctly, as far as that file
went — and two tests in another file read it off the module. A second fix
reworded an error message to name a symbol's new home; the reword was right and
the test asserting the old wording was not carried with it. Neither is a false
claim, so neither was reachable by making the claim-checker stricter. One was
reported ``Fixed [N1]``, the other ``Fixed [N2]``, in a commit whose body said
``4 fixed, 0 skipped``.

**Why a declared command rather than a hardcoded runner.** `fix.engine` runs in
every repo the workbench drives, and `bin/local/select-pytest` exists in exactly
one of them. Hardcoding this repo's selector into the shared engine would invent
a definition of green for every other repo — the thing `testing.md` forbids. So
the repo names its own command in `fix.verify_command`, and a repo that names
nothing gets exactly the pass it got before this module existed, plus a line
saying nothing ran.

**What a red run does.** It marks every claimed fix unverified and holds
publishing for the whole run (`fix.engine_checks._verify_suite`), so nothing replies,
resolves or pushes off a failing tree. The hold is central rather than left to
a domain's `after_verify` because a demotion leaves the item at `FIXED` and
touches only `verified` — every per-item filter in the codebase selects on the
outcome first, so a suite-only failure is invisible to all of them.

**Why it only ever demotes.** A green run says the selected tests pass with the
agent's edits in the tree. It does not say any individual fix works — that is
the verify gate's question, and it is answered per item against a claim. This
runs once for the whole pass, so its verdict is the batch's and cannot be
attributed to one item: `ItemOutcome.verified` is set to False on a red run and
left alone on a green one. Promoting on green would credit every item in the
batch with evidence that belongs to none of them, which is the path-attribution
ceiling `fix.reconcile` already documents, walked from the other end.

**Why before the commit and not after.** The commit body is the artifact people
read, and a body that says ``4 fixed`` over a red suite is the whole defect. So
this runs between the agent and the landing, and the summary is rendered from
outcomes it has already touched. Selection is the repo's business — this repo's
selectors read the working tree, diffed from the `FIX_BASE_ENV` this module
exports — and execution is against the worktree, which is what makes that
ordering work: the
agent's edits are uncommitted but they are *in the tree the tests import*, and
the files it may touch are restricted to the branch's own (`fix.scope`), which
the committed diff already names.

**What a green run that rewrote tracked files means.** The suite runs in the
real worktree; containment restores anything it wrote so the commit stages
pre-suite bytes. A formatter that rewrites a tracked file can still exit 0,
and that green then describes a tree that was not committed — CI fails on
exactly that file. The pass does not fail: the status becomes `PARTIAL` (the
same unverified trailer a green run over left-out files already uses), the
tally names the restored files, and a `fix_suite_rewrote_files` trail event
records them. Untracked or ignored build outputs the suite writes are not
this case. A repo avoids the case by pointing `fix.verify_command` at the
check-only form of its tools (e.g. `--check`, `--diff`), never one that writes.

The command is argv, split with `shlex` and run without a shell. Not a security
boundary — the agent that just ran had unrestricted bash — but a repo's gate is
one command, and accepting a shell line would invite the `&&` chain that becomes
a second definition of green living in a YAML string.

### gh/branch_prs.py

The pull requests whose head is one branch, asked of GitHub's REST API.

`lookup_branch(slug, branch)` makes one `GET repos/<slug>/pulls?state=all&head=<owner>:<branch>`
call and answers with a `PullLookup`: every PR on that branch as a frozen `PullSummary`, or the
class of failure that stopped it. Open, merged and closed-unmerged are told apart by `merged_at`,
which is how GitHub says merged; a draft is an open PR, as everywhere else here.

`gh.landed.merged_pr` is not reused because it spends GraphQL (`pr view`) and returns one PR, so it
cannot see that a branch carries two. This one spends the REST `core` budget, one call per branch,
and never retries: `retry=False` means a secondary throttle comes back as an answer after a single
call, with no sleep, so a caller sweeping many branches decides whether to go on.

The failure mapping is complete on purpose, because `gh api` exits 1 for every HTTP error and for a
transport failure alike and the status survives only as `(HTTP NNN)` in stderr. A failure is never
turned into "no pull requests": that would read as "nothing is open" and let a caller write on it.

- `ANSWER`: a JSON list, however short. A full page (`PAGE_SIZE`) sets `truncated`.
- `BAD_RESPONSE`: gh exited cleanly but the body was not a list of pull requests. The lookup failed.
- `REPO_ERROR`: HTTP 403 (not a throttle), 404 or 422. A fact about this repository, so a caller may
  go on to the next repository.
- `STOP`: everything else — a latched budget, a timeout, no `gh`, no login, 401, 429, a throttle, a
  5xx, or a failure nobody here recognises. Calling again would not help, so a caller stops.

Public: `PAGE_SIZE`, `PullState`, `LookupStatus`, `PullSummary`, `PullLookup`, `lookup_branch`.

### gh/budget.py

What we know about this account's GitHub API quota, and what follows from it.

A scheduled `pr gc` produced this, six times in three seconds, and then
reported success:

    ⚠ GC: gh could not report usemaximum/maximum#3659 (GraphQL: API rate limit
      already exceeded for user ID 7399350.) — leaving it in place
    ▸ GC: nothing to clean

Each line is a round trip that could not have succeeded. The first one proved
the budget was gone; the rest spent a subprocess each to be told so again. Two
prune loops at ten PRs apiece, plus the context resolution in front of them,
put the ceiling at about twenty-one.

So this module owns one fact — *this resource is refused until it refills* —
and the two things that follow from it: a call we have already proven will be
refused is not made, and the remedy is explained once rather than once per
call. That second half is why the hint lives here and not in
`client._error_message`, where it used to. The hint is a fact about the budget,
not about the call; appended per failure it reproduces the warning storm above.
It was also unreachable there, since `_error_message`'s only production caller
is the retry-waiting log and an exhausted budget is deliberately never retried.

Three things about this failure are worth writing down, because each one is
expensive to rediscover:

`gh api rate_limit` lies. It is exempt from the limit it reports on, so it
answers cheerfully while every real call is refused. Measured at one instant,
with 5000/5000 GraphQL points spent:

    gh api graphql -i    X-Ratelimit-Remaining: 0      reset 15:30:15
    gh api rate_limit    remaining: 5000               reset 16:21:12

Both numbers wrong, including the reset. The only true reading is the
`X-Ratelimit-*` headers on a call that actually went out, which is why the
reset time here comes from a probe rather than from that endpoint, and why
nothing in this module or its hint recommends it.

A refused request is not charged. That is what makes the probe free: the call
that arms this latch has already failed, and asking once more with `-i` to read
the reset costs a subprocess and no quota.

REST and GraphQL are separate budgets, 5000 each, and `gh pr view` spends the
GraphQL one despite looking like neither. A latch keyed on the wrong resource
would block the wrong half of the API, so `resource_for` maps argv to a budget
and anything it does not recognise is called rather than refused. Failing open
costs one wasted call; failing closed invents an outage.

### gh/client.py

One way to run gh, and the reads every caller was hand-rolling.

`ai/` invoked `gh` as a literal argv head in 45 places across 13 files, and the
knowledge of how to do it well was spread so thin that most sites had none of
it. Eight had no timeout at all. Four returned `(exit_code, stdout)`, so the
stderr explaining a 5xx was discarded before any caller could render it. Retry
existed at one site out of forty-five, which is why a secondary rate limit
surfaced everywhere else as "no data" — indistinguishable from an empty result.

The runner is `run`, and `out`, `ok`, `lines` and `json_out` are the shapes
callers actually wanted from it. `api` and `graphql` sit above them for the
`gh api` surface, which is most of the traffic. Below all of it are the reads
that appeared at two or more call sites; a read used once belongs at its call
site, spelled out with `run`.

Retry is a property of talking to the API, so it lives with the calls that do:
`api`, `graphql`, and the reads above that resolve against GitHub rather than
against a local checkout. A caller driving an artifact download or reading
gh's own configuration gets no ladder, and should not.

The publishing gate is deliberately not here. `pr.comments` gates its writes on
`publishing.enabled()` at the call site and keeps doing so — a second implicit
gate inside the transport would make a policy decision invisible to the code
that owns it.

The owner boundary *is* here, for the opposite reason: it is not a choice any
call site gets to make. `run` refuses a GitHub write whose target is not one of
our owners (`gh.owners`) before gh starts, by raising `gh.owners.OwnerBoundaryError`,
so a write site added tomorrow cannot forget it. Published text is checked the
same way: a cross-group reference in a body is refused before gh starts. Reads
are not checked and read no config. A GraphQL write names no repository, so
`graphql` takes a `target_repo` hint and falls back to the cwd's remotes. The
user's own `WORKBENCH_ALLOW_UPSTREAM=1` lets an upstream-target write through,
with a warning; it does not lift a content refusal. After that lift, published
text is still judged as for an unknown/upstream group (`check_gh_content` with
an empty group). `WORKBENCH_ALLOW_CROSS_REF=1` lets a content refusal through
the same way; it does not lift an upstream target. An upstream target whose
body names a grouped owner needs both.

Like `git.client`, this depends on `log` as well as `proc`, and for more of its
surface than that one does: a rate-limit ladder that waits five minutes in
silence reads as a hang, so the waiting is announced. Whether a *failed* call is
worth logging remains the caller's decision, as it is there.

### gh/landed.py

Whether a branch's work is already in the ref it would be measured against.

Two callers ask this, for opposite reasons, and neither can answer it alone.
`pr update` asks so it can refuse: replaying a branch whose work already landed
force-pushes back a remote branch the merge deleted. `push_intent` asks so it
can stay quiet: a recorded push the remote no longer has a ref for looks exactly
like a push that vanished, and every squash-merged branch in a repo that deletes
its head refs would otherwise be reported as one.

Three signals, in the order `check` tries them, none of them sufficient alone:

* `diff_is_empty` — the trees match. Catches a squash merge, whose commits are
  unreachable from the squashed commit, so nothing comparing commits notices the
  work arrive. Stops answering once the target ref moves on with unrelated work.
* `all_commits_upstream` — every commit has an equivalent patch id upstream.
  Catches a rebase or a merge-commit landing, and survives the target moving on.
  Misses a squash, which leaves no per-commit equivalent to match.
* `merged_pr` — GitHub says the PR merged. The only signal that survives a
  squash merge once the target ref has moved on, and the only one that costs a
  round trip, which is why the ladder reaches it last.

`partial_landing` answers a fourth question the three above cannot, and only
`pr update` asks it: whether a *prefix* of the branch is upstream while the
rest is not. All three signals here are all-or-nothing — they report the
branch's work present or absent — so a branch six of whose seven commits have
landed reads to every one of them as a branch that landed nothing. A squash of
a stacked parent is the same shape: the prefix's tip tree is already on the
target, with no per-commit equivalent. Once the target moves on, the prefix is
recognised by range patch-id instead. It is kept apart from `check`'s ladder
because it is not evidence the work is done: it is evidence that replaying the
branch whole would reapply the landed part on top of itself, which is a
different finding with a different remedy.

Every one of them answers "no" rather than raising when it cannot ask: a ref
that does not resolve, a base that was never fetched, a `gh` that is absent,
unauthenticated or offline. "Landed" is the answer that suppresses something —
a refusal for one caller, a warning for the other — so a question nobody could
answer must never be able to produce it.

One "no" is different, and is why `merged_pr` and `by_tracker` return a type
rather than an optional. When the budget breaker declines the tracker read, no
call is made at all: the absence of a merged PR is manufactured by this process
rather than reported by GitHub, and it is indistinguishable from the answer
that lets a force-push proceed. Both carry ``looked`` so a caller can tell "the
tracker says no" from "the tracker was never asked", and each decides for
itself — `pr update` refuses rather than replay, `push_intent` leaves the
record unanswered for a later sweep. Collapsing the two is how a spent budget
turns into a force-push over merged work.

`check` is that ladder for a caller that wants one answer and would rather not
spend the round trip. The signals are exported one at a time as well, because
the ordering belongs to the caller: `pr update` asks the tracker *first*, and
before the checkout, because `fetch --prune` has just dropped the
`origin/<branch>` that checkout would start from — its refusal has to come
before the checkout or it never comes at all.

`Landed` carries no branch name. Each detail line describes the comparison
rather than who was compared, so a caller pairs it with whatever it calls the
branch and renders the two together.

### gh/owner_content.py

The published text of a GitHub write, including files the command names.

``check_content`` needs one string: the command line (or argv) plus the
contents of body files a write statement points at. This module finds those
files from already-parsed write statements — ``gh.write_shapes`` — rather
than parsing the shell again. A file is read only when the path exists as a
regular file no larger than ``MAX_SCAN_BYTES``; missing, unreadable, stdin
(``-``), and oversized files are skipped. Arguments are never mutated.

The whole command text is scanned, including non-write statements — a
deliberate over-refusal, so a reference sitting next to a write cannot slip
through unread. Every statement also contributes ``cat`` operands and ``<``
input redirects; a substitution's body is a statement of its own, so
``$(< file)`` and ``$(cat file)`` are read the same way.
Redirections are read with one grammar, ``gh.shell_wrappers.REDIRECT``: an
fd-prefixed heredoc or here-string names no file, ``--body-file <(cmd)`` names
none either, and ``<`` inputs are read from the raw statement so a redirect
before the program (``< notes.md gh …``) is scanned too.

A write whose body is read from stdin (``--body-file -``) is only readable
when the producer's text is in the command: ``cat``, ``echo`` and ``printf``
are judged by their words, ``jq -n`` by the ``--rawfile``/``--slurpfile``
files it names. ``generated_stdin_body`` names any other producer.

### gh/owner_hooks.py

Git hook checks for cross-group references in commit messages.

``owners-check --message-file`` and ``--push`` call here. A check that cannot
run is ``CANNOT_RUN`` so the hook can warn and allow; only a content refusal
is ``REFUSE``.

### gh/owner_references.py

Cross-owner references in published text.

GitHub creates a "referenced this" event when published text names another
repository as ``owner/repo#N``, ``owner/repo@sha``, a github.com (or
configured-host) URL, or an ``@owner`` mention. A short form or mention is
resolved against github.com and every configured host. Only configured owners
count: an ``@handle`` that is not ours is not a reference, and an upstream
owner is not returned.

Text holding a backslash is also read with its JSON-style escapes decoded, so
a reference opening an escaped line (``\\n``, ``\\uXXXX``) in a JSON body or a
``printf`` argument is found.

``gh.owners`` imports this module, so ``references`` takes the owner map
structurally — ``classify`` and ``hosts`` — and never imports ``gh.owners``.

### gh/owner_scopes.py

Owners for the gh writes that do not land on a repository's issues and PRs.

``gh.owner_targets`` resolves most writes to the repository ``--repo``,
``GH_REPO``, a URL or the cwd remotes name. Some of gh's write commands aim
somewhere else, and ``resolve`` answers for those first:

* ``gh gist create|edit|delete|rename`` — a gist belongs to the authenticated
  account, whose login the command does not carry: refused.
* ``gh project …`` — the project's ``--owner``. ``@me``, or no ``--owner``,
  is the authenticated account: refused.
* ``gh secret|variable set|delete`` — ``--org/-o ORG`` is ORG; ``--user/-u``
  is the authenticated account: refused. Otherwise the repository, as usual.
* ``gh repo create OWNER/NAME`` is OWNER; a bare NAME is the authenticated
  account: refused. ``gh repo fork`` lands in ``--org`` or the authenticated
  account: refused without ``--org``. Fork without ``--org`` stays refused
  because naming the logged-in account would need a network call or hosts.yml
  read, and a personal login is not a listed owner anyway.
* ``gh repo edit|delete|archive|unarchive|sync [REPO]`` is REPO when it is
  given, as ``OWNER/REPO``, ``HOST/OWNER/REPO`` or a URL. Values of gh's own
  value-taking options are skipped; an unknown option's value still counts.
  Without a repository positional, the repository as usual.

``None`` means the usual repository resolution applies.

### gh/owner_targets.py

Which repository a GitHub write is aimed at, read from its words and its cwd.

In order:

1. Explicit: a ``-R/--repo [HOST/]OWNER/REPO`` (before or after the
   subcommand), a ``GH_REPO`` prefix or environment variable, or a PR, issue or
   release URL among the arguments. Every explicit source present counts, so a
   ``--repo`` cannot launder a URL pointing elsewhere.
2. ``gh api``: the ``repos/OWNER/REPO/…`` path, on ``--hostname``'s host.
   ``{owner}`` is gh's placeholder for the cwd repository and resolves as 3.
3. Otherwise the repository at cwd — every remote, not just ``origin``. ``gh``
   picks the base repository among the remotes (``gh-resolved``, or the parent
   of a fork), so a fork with an ``upstream`` remote can post to the third
   party with no ``--repo``. Each remote is a candidate owner; the policy then
   requires them all in one group.
4. Unresolvable, and so refused by the caller: a GraphQL write from a shell
   (it names its target by node ID), a REST write outside ``repos/``, a cwd
   that is no repository or has no GitHub remote, a ``--repo-dir`` whose value
   still holds a shell variable, substitution or ``~`` (the guard reads the
   command as text and does not expand), and a cwd-resolved write in a command
   that changes directory — which directory it runs in is not knowable from
   the text.

A bare ``OWNER/REPO`` is on ``GH_HOST`` when set (prefix, then environment),
else public GitHub — gh's own default host.

``GH_REPO``/``GH_HOST`` from the process environment count only when they
reach the program: ``env -i`` drops them, and ``sudo``/``doas`` — which may
or may not, depending on sudoers and doas.conf — are resolved both ways and
the owners unioned (``gh.shell_wrappers.Peeled.views``).

Writes aimed at an account rather than a repository's issues and PRs — gists,
projects, org secrets and variables, ``gh repo create|fork`` and a ``gh repo``
verb naming its repository — are resolved by ``gh.owner_scopes`` first.

ceiling: gh's default host can also come from ``gh auth``'s configuration (a
machine logged in only to an Enterprise host), which this does not read. The
error direction is a refusal — an Enterprise owner read as a github.com owner is
not one of ours — except where the same login is ours on github.com. Upgrade
trigger: a report of a refusal or an admission traced to it.

A remote's host is its URL's when that host is public GitHub, ``GH_HOST``, or a
host ``github.owners`` names. An unrecognised authority in an ssh spelling is
an ``~/.ssh/config`` alias (``github.com-work``) and is read as the default
host; an unrecognised ``https`` host is a forge gh does not treat as GitHub, and
that remote is not a candidate.

An unrecognised ssh authority is resolved with ``ssh -G``
(``git.remote_url.ssh_hostname``): an alias for a known host (``ghebox`` for an
Enterprise host ``github.owners`` names) is that host, so its owner is judged
there. An alias ssh cannot resolve reads as the default host, which fails closed.

### gh/owners.py

The owner boundary: which GitHub owners are ours, and whether a write may go there.

``general.md`` § Upstream Repositories says nothing is posted to a repository
we do not own without the user, and that the user does the posting. This
module is that rule as code, written once and reached from three places:

* ``ai/bin/owners-check`` (``cli.owners_check``) for both agent guards, through
  ``check_command`` — only after a guard's cheap pre-filter matched, so every
  other shell command stays on the guards' no-Python path.
* ``gh.client.run`` for every write the workbench itself makes, through
  ``check_gh_call``, which raises nothing itself: the client raises
  ``OwnerBoundaryError`` so a refusal is never mistaken for gh's own failure.

Which owners are ours is ``github.owners``, read from the **global** config
file and nothing else (``OwnerMap.load``). ``load_config`` merges a repo's
``.workbench.yml`` over it, and a cloned upstream repository's tracked file
must not be able to declare itself ours. An empty or absent map refuses every
write: a guard that switched itself off when unconfigured would protect
nothing on exactly the machines that never configure it. The refusal says how
to configure it.

A target (``gh.owner_targets``) is one owner, or — resolved from a checkout's
remotes — several candidates. It is allowed only when every candidate is ours
and all are in one group; a fork whose ``upstream`` remote is a third party is
refused, because gh may pick that remote as the base. The refusal says how to
pick one (``Target.choose``): ``--repo`` for gh; for a workbench command, which
has no ``--repo``, removing or renaming the remote — or, for the workbench's own
publishing through ``gh.client``, the user's override.

``WORKBENCH_ALLOW_UPSTREAM=1`` in the user's own environment lets the
workbench's own publishing past an upstream refusal (``gh.client`` asks
``upstream_allowed_by_user``). ``check_command`` never reads it: the guards are
for agent commands, and an agent session inherits whatever its harness was
launched with, so honouring it there would make the override reachable from
inside the session. Both guards also refuse any command that names it.

Published text is checked by ``check_content``: every configured owner it names
must be in the target's group. A command with several writes is checked against
each distinct write group; the first refusal is returned. Upstream names are
not references, so they stay allowed. ``WORKBENCH_ALLOW_CROSS_REF=1`` lets
user-run Python paths (``gh.client``, Linear, the git hooks) past a content
refusal (``cross_ref_allowed_by_user``). ``WORKBENCH_ALLOW_UPSTREAM=1`` lifts
only a target refusal; the content is then judged as for an unknown/upstream
group and still needs the cross-ref override. ``check_command`` never reads
either override.

### gh/repo_settings.py

The merge buttons GitHub shows for a repository.

`gh pr view` has no repository fields, so a rebase that needs to know whether
the repo is squash-only cannot piggy-back on the PR snapshot. `gh repo view`
answers with `squashMergeAllowed`, `mergeCommitAllowed` and
`rebaseMergeAllowed` on one call.

Best effort, like every other tracker read: gh missing, unauthenticated,
rate-limited, or a payload that is not three booleans all arrive as None.
Nothing here may invent a merge policy from a partial answer.

### gh/shell_lex.py

How a command line splits into statements the way bash reads it.

Heredoc bodies are dropped, quoting is honoured, and the operators ``;``,
``&``, ``|``, ``(``, ``)`` and a newline end a statement. An ``&`` or ``|``
that belongs to a redirect operator (``2>&1``, ``&>x``, ``>|``) stays part of
its word, and a substitution stays whole in its statement while its body
follows as statements of its own. ``segments`` keeps which statements pipe into the next one;
``split_statements`` is the same split as plain words. Imports nothing from
``gh``: the shape classifier and the content scanner both build on it.

Only ``<<-`` lets a heredoc terminator be indented. Accepting indentation for
a plain ``<<`` would end the body early on a line that happens to be the
marker word, and scan the rest of the body as commands. A here-string
(``<<<word``) opens no heredoc.

### gh/shell_wrappers.py

Transparent command wrappers — ``env``, ``sudo``, ``time``, ``timeout`` and the rest — peeled off.

``sudo env GH_REPO=x time gh issue comment …`` runs ``gh issue comment`` with
``GH_REPO=x``. ``peel`` strips wrappers in a loop until the head word is not
one (matched on its basename, so ``/usr/bin/time`` is ``time``), lifting each
wrapper's ``NAME=value`` assignments and ``env -u`` removals on the way. The
write-shape predicate and the target resolver both call it, so the two cannot
disagree about which program a statement runs.

Option parsing is confident or it is nothing. Each wrapper has an explicit
table of its options: which take no value, which take one (``-u bob``,
``-ubob``, ``--user bob``, ``--user=bob``), and which take one only when it is
attached (``xargs -e[EOF]``). A short-option cluster is read character by
character: a value-taking character takes the rest of the cluster as its value,
or the next word when it is last (``sudo -iu bob``). Any option outside the
table — an unknown flag, a GNU long-option abbreviation — makes the statement
**opaque**: which word is the program cannot be known, and the caller falls
back to searching the words. So does an option that changes directory or
re-parses a string — ``env -C/--chdir``, ``env -S/--split-string``,
``sudo -D/--chdir``, ``sudo -R/--chroot`` — since the target of a write it runs
cannot be read from the text even when the program can. ``sudo -e`` (edit a
file) and ``sudo -h`` (a host, or help) are opaque too: neither runs the words
that follow as a command.

The wrappers are ``env``, ``sudo``, ``doas``, ``time``, ``command``, ``exec``,
``timeout``, ``nice``, ``nohup``, ``stdbuf``, ``ionice``, ``chrt`` and
``taskset``. ``timeout DURATION``, ``chrt PRIORITY`` and ``taskset MASK`` take
one positional before the program; ``nice -5`` is nice's legacy numeric
option.

``command -v``/``-V`` looks a name up and runs nothing; ``Peeled.lookup`` says
so, as it does for the forms of ``ionice``, ``chrt``, ``taskset`` and ``doas``
that act on a pid or a config file instead of running a command. ``doas -s``
runs a shell and is opaque.

Which inherited variables reach the program is tracked too, because the
target resolver reads ``GH_REPO``/``GH_HOST`` from the process environment.
``env -i``/``env -`` clears it for certain: the program sees only what is
assigned after the clear. ``sudo`` (without ``-E``/``--preserve-env``) and
``doas`` reset it by default, but sudoers ``env_keep`` or doas ``keepenv`` may
pass a variable through, so whether they cleared it is not knowable from the
text. ``Peeled.views`` then holds both cases, and the resolver unions them.

``XARGS`` is the same kind of table for ``xargs``. It is not peeled: its
arguments come from stdin, so a write under it has no target to resolve, but
which program it runs is still worth knowing — ``xargs grep 'pr create'`` is a
read.

### gh/write_shapes.py

Which shell statements, and which gh argvs, write to GitHub.

The shape half of the owner boundary. Both agent guards run a cheap in-process
superset pre-filter (``_command_might_write_github`` in
``ai/claude/bin/claude-bash-guard``, ``mightWriteGithub`` in
``ai/pi/extensions/_shared/github-writes.ts``) and ask this module through
``owners-check --classify`` for the verdict, so the write shapes live in one
language. A command the pre-filter does not mention never pays a Python
start-up. ``tests/fixtures/github-write-shapes.tsv`` holds the pre-filter and
this classifier to one answer: a write the pre-filter misses fails there as a
write that was allowed.

A write is:

* ``gh GROUP VERB`` with a verb in ``GH_WRITES`` — issue, pr, release, label,
  repo, workflow, run, secret, variable, cache, gist and project. ``-R/--repo``
  is gh's own flag and is skipped before the group and between the group and
  the verb.
* ``gh api graphql`` unless its query is in hand and holds no ``mutation``.
  The query is in hand when it is a literal ``query=`` field — not
  ``-F query=@file``, not a ``$VAR``, ``$(…)`` or backtick — or a ``--input``
  body the caller passed as text. A query from a file or the shell is a write:
  writing a mutation to a file to dodge quoting is an ordinary habit.
* ``gh api`` with ``-X/--method`` POST, PATCH, PUT or DELETE (``-X=POST`` too) — or, with no
  method, with a field or body (``-f/-F/--field/--raw-field/--input``): gh
  sends POST then, and that is the call that lands.
* The workbench's own posting commands: ``pr create``; ``pr describe|comments|fix|ci``
  with ``--post``; ``pr review`` and ``review`` unless ``--self``,
  ``--no-post``, ``--summary`` or ``--list`` says it posts nothing. The
  hyphenated shims of those commands — ``pr-describe --post``,
  ``review-post``, ``review-threads --post`` — are the same writes.

A help request is never a write: ``-h`` or ``--help`` (and ``--tool-schema`` on
the workbench ``pr`` and ``review`` commands) prints usage and posts nothing.
It counts only as a real flag — before any ``--``, and not directly after an
option that could take it as its value, so ``gh pr comment 1 --body --help``
still posts the text ``--help``. See ``_asks_for_help``.

``NAME=value`` prefixes are carried on ``Invocation.env`` (``GH_REPO`` and
``GH_HOST`` decide a target), and the program is matched on its basename, so
``/usr/local/bin/gh`` is gh.

``env``, ``sudo``, ``time``, ``timeout``, ``nice`` and the other wrappers
``gh.shell_wrappers`` lists are stripped in a loop by ``gh.shell_wrappers.peel`` — the one peeling function the target resolver
uses too — and the program they run is classified. A wrapper option that
cannot be read with confidence, or that changes directory or re-parses a
string (``env -C``, ``env -S``, ``sudo -D``), makes the statement opaque.

``bash|sh|zsh -c STRING`` (any cluster holding ``c``: ``-lc``, ``-ec``),
``eval WORDS`` and ``env -S STRING`` run text the shell parses again;
``statements``/``expand_statement`` read that text as statements of its own,
up to ``REPARSE_DEPTH`` levels deep, so ``bash -lc 'ls ai/lib/review'`` is a
read and ``bash -c 'gh issue comment 1 --repo o/r -b x'`` is a write whose
target resolves. Past that depth, or when the text cannot be read exactly (a
``-c`` string after a non-option, an ``env -S`` string using env's own
escapes), the statement stays opaque: it is a write when its words mention gh
or a workbench posting command, and the policy refuses it because its target
cannot be resolved. ``xargs`` wrapping a GitHub write is the same — the
arguments come from stdin.

ceiling: a gh reached through a shell alias or a wrapper script whose name is
not in that set is not matched. Upgrade trigger: the first such spelling seen
in an agent transcript; the guards read it the same way, so all three change
together through the corpus.

### git/client.py

One way to run git, and the reads every caller was hand-rolling.

`ai/` invoked `git` as a literal argv head in 131 places across 18 files, and
each one re-decided the same four things: whether to pass `-C` or `cwd=`,
whether to capture, whether a non-zero exit is a failure or an answer, and what
to do with stderr. The spread is why a fix applied to one call site — a
timeout, a retry, quoting non-ASCII paths — was never a fix for the other
hundred and thirty.

The runner is `run`, and `out`, `ok` and `lines` are the three shapes callers
actually wanted from it. Below them sit the reads that appeared at two or more
call sites — `head_sha`, `current_branch`, `is_dirty`, `commit_exists`; a read
used once belongs at its call site, spelled out with `run`.

| Call | What it gives you |
|---|---|
| `run(*args, cwd=, config=, input_text=)` | The full `CmdResult`. Never raises on a non-zero exit — `diff --quiet`, `cat-file -e` and `rev-parse --verify` all answer a question with theirs. `input_text` is the child's stdin (`git update-ref --stdin`). |
| `out(*args, default="")` | Stripped stdout, or `default` when git exited non-zero. |
| `ok(*args)` | Whether git exited zero. Callers that need a 3-way exit (`grep` 0/1 vs timeout/`>= 2`, `merge-base` 0/1 vs error) must use `run` and read `returncode` — `ok` collapses every non-zero into `False`. |
| `lines(*args)` | Stdout split into non-empty lines. |
| `same_commit(a, b, cwd=)` | Whether two strings name one commit (full vs abbrev included). |
| `worktree_blob(path, cwd=)` | The object id a working-tree path hashes to, or "" if absent. |

`abbrev` is the one call here that runs no git at all: it shortens a sha already
in hand for display, the way `head_sha(short=True)` shortens one it just asked
for. How much of a sha a reader is shown is a convention this module owns, and
before it did, thirty-one call sites each spelled the seven out for themselves.
`bin/local/validate-magic-values` keeps it that way: under `ai/`, slicing
anything named for a sha to a literal length is rejected whatever the length,
since a site free to pick eight is a site free to disagree with the rest.

There is no `timeout` parameter. The bound follows from the subcommand the same
way `core.quotePath` does — `fetch` takes `TRANSFER`, the subcommands that write
the tree, scan it (`grep`, `status`), or run somebody's hooks run `UNBOUNDED`,
and everything else is a flat-cost metadata read at `LOCAL` — so the knowledge
lives with the client that owns it rather than at every call site, one of which
used to pass a number of its own. Where a single subcommand spans both classes
the second argv word decides: `checkout --theirs <file>` and `stash drop` are
named exceptions to the tier their subcommand otherwise takes.

`config={"key": "value"}` becomes `-c key=value` ahead of the subcommand.
`diff`, `ls-files` and `status` get `core.quotePath=false` by default: git
escapes a non-ASCII path in that output unless told otherwise, and an escaped
name is not a pathspec a later `git add` can resolve — so a fix touching such a
file was staged as nothing and reported as applied. Applying the flag to the
subcommand rather than to each caller is what stops the next call site from
forgetting it.

`fetch` is the one subcommand `run` does more than build an argv for. Every
worktree of a repository shares one `.git`, and concurrent fetches into it race
on its ref locks: one fails with `cannot lock ref`, or — under a force-push — a
fetch whose advertisement went stale while it waited exits 0 having moved a
remote-tracking ref backwards. So `run("fetch", ...)` holds an `flock` on
`<git-common-dir>/workbench-fetch.mutex` for the fetch's duration, which
serializes every workbench fetch into that repository across processes. It
also retries once, still holding the mutex, on the failures a racing fetch
leaves behind — the cover for a `git fetch` outside the workbench that takes no
mutex — and passes `maintenance.auto=false` and `gc.auto=0`, so the detached
maintenance a fetch otherwise starts cannot take `packed-refs.lock` after the
mutex is released. Applying all three to the subcommand is what keeps a new
fetch call site from being the one that races.

Callers that still invoke git as literal argv are migrating across; a new one
should go through the client. The one difference to know before moving a call
site is that the client passes the worktree as `cwd` rather than as `git -C`, so
a root that does not exist raises `FileNotFoundError` out of Python before git is
reached rather than coming back as a non-zero exit that `out` and `ok` degrade
away. An absent worktree is a broken caller, not a question git declined to
answer — but a call site relying on the old degradation will start failing
loudly.

`out` returning `default` on a non-zero exit is the one place here that
discards a failure, and it is deliberate: it is what the wrappers it replaces
already did, because most of these reads are questions with a reasonable
"don't know" answer. `ok` is the same collapse on a boolean: a `grep` timeout
and a genuine no-match both read as `False`. When the exit code or stderr
matters — and for a write it always does — call `run` and read the `CmdResult`.
A yes/no read whose caller gates destructive or discarding work on the answer
belongs in that second group too: through `out` its "don't know" is spelled the
same way as its "no", which is how `is_dirty` used to report a killed `status`
as a clean tree.

Writes are not modelled beyond `run`. Committing and pushing gets an owner of
its own, with the publishing gate over it, rather than a convenience wrapper
here that would turn four gate-less push sites into five.

Depends on `proc`, and on `log` for the one read that has to announce a failure
it absorbs: `is_dirty` answering "dirty" because git never answered would
otherwise be indistinguishable from a genuinely dirty tree. Whether any other
failed read is worth logging stays the caller's decision, and most of them have
already decided it is not.

### git/land.py

The owner of every commit a fix pass makes, and of the push under it.

`push` answers whether a commit reached the remote. Nothing owned the step
before it, so each pass wrote its own: stage, build a message, run `commit`,
decide what an empty commit means, read HEAD back, push, and turn all of that
into a status. Four passes did it four ways, and the differences were not
choices — one forgot the empty-commit case, one never named a resume command,
one read HEAD and one did not, and only one of them consulted the publishing
gate.

Landing is one act with one result. `land` performs it and `LandResult` is what
it did, in the `CommitStatus` vocabulary land owns, so a pass records an
outcome rather than reconstructing one from a `CmdResult` and a `PushResult`
it has to reconcile itself.

`land_head` is the same act for a caller whose commits already exist — `pr
rebase` replays the branch's own, so it has nothing to stage and everything
after that in common. It is also the caller that reads `LandResult.held`: with
the gate shut, a held landing is `pr rebase --no-push` finishing exactly as
asked rather than a push that fell short, and `resume` is the line it prints.

Three rules the passes disagreed on, settled here:

1. **Every outcome has a status.** `_PUSH_STATUS` maps the push owner's five
   answers onto the commit vocabulary and a test asserts it covers the enum, so
   a new `PushStatus` cannot arrive as a silently missing key.
2. **Every unfinished outcome names its resume command.** `resume` is the exact
   thing to run, as data — `push.resume_command` renders it, and a caller
   passes it to a reviewer, a summary, or `pr status` without knowing which of
   five ways the push fell short.
3. **A SHA is citable only once it is on the remote.** `citable` is that rule as
   a property. A commit link that 404s for the reviewer reading it is worse than
   a reply deferred a round, and `PUSH_HELD`, `PUSH_LOST` and `PUSH_UNVERIFIED`
   all leave a SHA that only exists locally.

The commit takes a nested heavy hold (listed repos) and the push is gated,
which is the split every caller wants and only one of them implemented. A local commit asserts nothing to
anybody: it makes the pass's work reviewable and durable, and it keeps the next
round from reading its own dirty tree as a refused commit. The push is the
outward act, so it waits for the same permission every posted comment waits for.
`gated=True` is therefore the answer for a pass that runs on somebody's behalf,
and the entry point opens the gate under `--post`.

`paths` decides the commit's scope. `None` stages the whole tree, which is what
a pass owning the worktree wants. A list stages exactly those paths as literal
pathspecs, which is what a pass that computed a snapshot difference wants — it
is the only thing keeping a build artifact or unrelated work in progress out of
a commit the pass then pushes.

Two conditions raise rather than returning a status, because neither is an
outcome: a `git add` that fails, and a HEAD that will not read back after a
commit git said it made. Both mean the repository is not answering, and a pass
that treats them as "nothing to commit" reports success having lost the work.

Three recoveries sit around a landing. Two are options rather than defaults,
because a caller that does not ask for them wants the plain answer; the third
runs on every commit, because the hook that causes it is not the caller's to
name:

- `regen` — a pre-push hook that rewrites generated files leaves the tree dirty
  and the push refused, and the commit underneath it was fine. Naming a message
  commits what the hook wrote and pushes once more. The retry reports the
  original commit, which is the one the caller's entries are stamped with; the
  regeneration rides above it. The retry is abandoned rather than attempted when
  committing the regenerated files leaves the tree dirty anyway — a hook reads
  the worktree and not the commits under it, so pushing then sends a HEAD the
  green run never saw.
- `recover_from` — the agent a fix pass ran committed its own work, so the pass
  finds nothing to commit and has a commit it did not make to account for.
  Naming the HEAD from before the pass lets the owner attribute and push it.
  Recovery only ever *adds* information: it never overwrites what the caller's
  own commit attempt concluded, because reporting `no_changes` over a commit a
  hook rejected publishes "nothing needed doing" about work that was refused.
- A pre-commit hook that rewrites a staged file in the worktree and then
  refuses leaves the index holding the old bytes — porcelain `MM`, which
  `_modified` does not see. The files present in both `git diff --cached` and
  `git diff` (intersected with `paths` when the commit is scoped) are re-staged
  and `git commit` runs once more, hooks still on. Nothing is retried when that
  set is empty; a second refusal is `COMMIT_FAILED`. `--no-verify` is never
  used here: the rewrite is the hook's, but the commit is still the pass's.
- A commit that exits 75 (`EX_TEMPFAIL`, the queue's "no room, run again"), or
  whose heavy hold is refused as retryable, is asked again up to three times
  rather than reported as a failed commit. When it is still refused the status
  is `COMMIT_FAILED` and the error says the change is staged and uncommitted.

### git/numstat.py

What `git diff --numstat` says a change set touched.

Read by every caller that has to size a diff before anything looks at it — the
review pipeline from a worktree, and the GitHub reads from the API's own
numstat. One reader so the two agree on what a binary file counts as.

### git/push.py

The owner of every push this workbench issues, and the only thing that
checks one landed.

`git` opens the connection to the remote before running `pre-push` and sends the
packfile only once the hook returns, so the socket sits idle for the hook's whole
run. With gates taking minutes, a remote can close it and the push is lost — git
having already reported the parts it did do. An SSH keepalive removes that one
cause and not the class: a transient drop, a remote-side rejection buried in
output, or a hook exiting zero without pushing all end the same way, with a
branch that has no PR and no surviving reason why.

So a push is not finished when git exits. It is finished when the remote is asked
what it holds. That question is `git ls-remote`, it costs one round trip, and its
absence is the whole reason the failure was silent instead of loud.

Five outcomes, because "nothing was pushed" and "the push was lost" are different
problems and reporting both as a failed push is what made them indistinguishable:

| `PushStatus` | What happened |
|---|---|
| `PUSHED` | git exited zero and the remote holds the commit |
| `HELD` | the publishing gate was shut — nothing was attempted |
| `REFUSED` | git exited non-zero — nothing left the machine |
| `LOST` | git exited zero and the remote does not hold the commit |
| `UNVERIFIED` | the remote could not be asked |

`UNVERIFIED` is a warning rather than an error, and it is why `remote_head`
distinguishes "no such ref" from "could not ask": collapsing them would report an
unreachable remote as a branch that was never pushed.

A lost push is retried exactly once, and only when HEAD still holds the pushed
commit and the tree is clean. The retry passes `--no-verify`, so it costs the
transfer rather than the gates; that is not a gate bypass, because the gates
already passed for this exact commit, and the guard is what keeps that true.

A push git did not survive is verified rather than refused. When the connection
drops mid-transfer — `Connection reset by peer`, a broken pipe, or a git that
took a signal and said nothing at all — git cannot report what arrived, so the
remote is asked instead of the operator being told their checks failed. That is
`Refusal.DROPPED`, and it is the one refusal that does not end at `REFUSED`: the
commit turns out to be on the remote, it is `LOST` and takes the retry above, or
the remote could not be asked either and it is `UNVERIFIED` with neither account
of it left — which is the one `UNVERIFIED` that may not be reported as a push
git made.
The keepalive in the managed ssh config answers an *idle* connection; it cannot
answer a reset arriving from the far end, which is why this path exists at all.

`repairable` is the question the two callers that repair a failed push ask, and
a dropped connection answers no: the gates passed before git reached the
transfer, so there is nothing in the tree for a regeneration commit or an AI fix
pass to act on.

The `git push` subprocess is relayed to stderr as it runs — a pre-push hook that
prints for minutes is visible, not captured into silence until git exits — and
the same bytes are kept for classification and the failure artifact. Before git
runs, `plan_line` says what the push will do. A trail records it as a `push`
span (the wait) plus whether `--no-verify` skipped the hooks. There is no timeout
that would kill a legitimate long hook. A heartbeat (`WORKBENCH_PUSH_HEARTBEAT_SECS`,
default 60, 0 off) says the push is still waiting. Because the output has already been on
screen once, `report` labels its excerpt of it as a replay rather than printing
the hook's failure a second time unannounced.

This module pushes, verifies, retries, and reports. It does not commit, and it
does not perform the hook-regenerated-files recovery `land` owns — that sits
above it, which is what keeps this module's answer to "did it land" independent
of any caller's idea of how to fix it. `holds` is the same question asked of a
commit nobody is pushing right now: whether the remote already has it.

`gated` is required and has no default. Every caller in `ai/` but one passes
`True` and differs only in what opens the gate: `pr comments`, `pr ci --fix` and
the review fix pass open it under `--post`, and `pr update` opens it unless
`--no-push`, because there force-pushing is the command itself rather than a
side effect. The gate is where that difference belongs — expressed as an entry
point's decision rather than as an argument one caller passes differently,
`--no-push` gets the drafted command and the resume line every other held push
already gets. The one is `pr create`, which passes `False` through
`pr.branch_sync`, because creating the PR has already decided to publish and
there is no gate to open. A `False` default would let the next call site
inherit the ungated answer by omitting the argument, which is how three of
those four came to push without ever asking.

`owner_check` is required too, for the same reason. A callable that raises to refuse
is asked, with what is about to go (`Outgoing`: the remote, its push URL and the
pre-push stdin lines), after the gate and before git runs, so a push the
workbench makes is checked even where a repo's own `core.hooksPath` keeps the
global hooks from running and whether or not `--no-verify` is passed. The
`--no-verify` retry of a lost push is covered by the same check: it sends the
same commits. `None` is an explicit "no check", which only a test or a caller
with no owner configuration may pass.

Every outcome but `PUSHED` names the command that would finish it, and
`resume_command` is where that mapping lives — one place rather than a line of
prose per call site, and data rather than a log line, so `land` can carry it
into `pr status` and the MCP result.

Two outcomes change what the operator does. A `LOST` push is a hard stop and
nothing downstream may run: `pr comments` records it as `push_lost` rather than
`push_failed`, because the terminal showed a clean push, and the fixes exist only
in the worktree — nothing may cite the SHA. `UNVERIFIED` records as
`push_unverified` and is a warning: a remote that could not be asked has not said
no, so the push has very likely landed and simply cannot be confirmed.

### git/regenerate.py

Lockfile regeneration registry and runner.

Owns the mapping from lockfile basenames to the commands that rebuild them,
the mise detection that decides how to invoke those commands, and the runner
that stages the result.  Everything here is repo-agnostic — it knows what
*kind* of file a lockfile is, not which repo it belongs to.

Higher layers (``rebase``) own the repo-specific half: which regeneration
commands a repo declares, how generated files are queued for rebuild, and
how stale files are reported.  That split is what lets ``git.land`` import
this module without pulling in ``config`` or ``pr``.

### git/remote_url.py

A remote URL read the way git reads it, and the remotes a checkout has.

``parse`` answers two questions from one string: which path names the repo, and
which host serves it. They stay separate fields because they serve different
callers — ``pr.target`` keys a run on the path and collapses every spelling of
one repo, while a rendered link and ``gh.owners`` need the host.

* **A remote is hosted per its scheme, never per its authority.** ``file`` is
  never hosted: git discards a file URL's authority and clones the path.
* **Credentials and port are dropped from the host.** A token in a remote URL
  would otherwise be rendered into a review body; the port belongs to git's
  transport, not to the forge.
* **A dotless scp authority is an ssh alias**, not a host, and yields ``""``.
  ``ssh`` says the URL is one of the two forms an ``~/.ssh/config`` alias can
  appear in (scp-style, ``ssh://``), which is what lets ``gh.owners`` read an
  unrecognised authority there as an alias for the default host rather than as
  a forge it has never heard of.

  An ssh authority nobody recognises is resolved with ``ssh -G`` by the callers
  that judge hosts (``gh.owner_targets``, ``gh.owner_hooks``) through
  ``ssh_hostname``. A recognised host is never resolved: a ``Host github.com`` /
  ``HostName ssh.github.com`` entry would otherwise make github.com unknown.

Lifted out of ``pr.target`` so a layer below ``pr`` — ``gh.owners`` — reads the
same answer rather than a second parser; ``pr.target`` delegates to it.

``remotes`` lists ``git remote -v``'s fetch URLs: the same list ``gh`` reads
when it picks a base repository, ``insteadOf`` rewriting applied, which is the
reading the owner boundary has to share with the tool it guards.

### git/replay.py

Whether a recorded commit survived a history rewrite, and as which commit.

A rebase writes new commits and leaves the originals in the object database, so
a SHA recorded before one still resolves afterwards while naming a commit no
branch contains. Anything holding a recorded SHA across a rebase — a fix pass
that stamped one onto a row, a state file carrying one between runs — has to be
able to tell that apart from a commit that is simply not pushed yet.

Two questions, and the distinction between them is the whole module:

- :func:`rewritten_away` — *was it orphaned?* Ancestry, read for the one exit
  code that means orphaned rather than for truthiness.
- :class:`ReplayFinder` — *which commit carries it now?* git's own record of
  the rewrite first (`git.rewrites`), patch equivalence for a rewrite nobody
  recorded, and a typed answer either way — because "nothing carries it",
  "two things do" and "git could not say" each call for a different remedy.

`gh.landed` asks a neighbouring question of a whole branch — *is this work
upstream at all?* — and answers it with `git cherry`, which is cheaper and
all-or-nothing. Neither is a substitute for the other, and the boundary is worth
keeping: `landed` answers "is it there?", this answers "which one is it?".

Layer 2 rather than beside its first caller, so `gh`, `pr`, `fix` and `rebase`
can all reach it. The rebase subsystem is what *causes* the rewrites this
recovers from and should be reading the same answer.

### git/rewrites.py

What git reports about a rewrite, and the record of it `pr` reads back.

A rebase knows exactly which commit it turned into which, and says so once: to
the `post-rewrite` hook, as one `<old> <new>` line per commit, after every
`commit --amend` and every `rebase`. That list covers what matching on content
cannot — a pick whose conflict resolution changed its hunks, and every commit a
`fixup`/`squash` folded, each listed against the commit it folded into. Then git
forgets it: `rebase-merge/rewritten-list` is deleted when the rebase finishes,
so the only moment the answer exists is inside that hook. `pr rebase`
chains that hook in front of a repo's own ``core.hooksPath`` so a local
hooks directory cannot hide the record; a hand-run rebase still needs the
global ``core.hooksPath`` (or the same chain) to write one.

Not every line is a rewrite. git maps a commit it *dropped* — a `--skip`, a
resolution that emptied it — onto whatever came before it, so a dropped fix
commit would read as having become an unrelated commit already on the branch.
:func:`drops` is git's rule for telling those lines apart, and it needs the
rebase's own state (`onto`, the `done` todo), which exists only while the hook
runs. So the hook's one Python entry, `rebase.replay_audit rewritten`, reads
that state once, reports the drops that lost changes, and calls :func:`record`
with every line that is not a drop. When the state cannot be read it records
nothing, and `git.replay` falls back to patch matching — slower, and never
wrong in that direction.

The record lives in the repository's common git directory rather than in the
workbench state root. A commit belongs to the repository, every worktree of it
rewrites into the same history, and the entry should go when the repository
does; a machine-wide file would also let a busy repository evict a quiet one's
entries before anything read them.

Append-only text in git's own line format, so a rebase is one `write` with
`O_APPEND` and two rewrites finishing together cannot drop each other's lines —
the read-modify-write race `push_intent` accepts does not arise here. Only the
trim reads and replaces the file.

### git/topology.py

Which directory holds which branch, and creating one when there is none.

Worktree and bare-repo topology, split out of `pr.context` because the resolver
needs it rather than because it is part of resolving: nothing here reads a
`ResolvedContext`, and every read goes to git or to worktrunk. `pr.sync` is the
other half of that split and points the other way — it takes a resolved context
and acts on it.

The local reads stay on plain `subprocess` with a `timeouts.LOCAL` bound, and the
one unbounded call is `wt switch`, which creates a checkout. The one network call,
the fetch ahead of `wt switch`, goes through `git.client` for its `TRANSFER` bound.

`stack_parent` is the name a stacked branch should be measured against. It asks
git for the branches that are ancestors of the measured tip (`ref`, defaulting
to HEAD) but not of the trunk, and takes the nearest. An ordinary branch off
trunk has none. The answer is a *name*;
callers resolve it as `origin/<name>`, so a local ref sitting at a stale
position can nominate a base without being the commit anything is measured
against. A stale neighbour — a `wip`, a backup, a bisect leftover — that is
nearer than the real parent wins on distance; `--base` is the override. On a
detached HEAD (a `--recover` pin, or a PR whose branch was deleted) the guard
that normally skips the current branch has no name to match, so the same stale
neighbour can win on distance alone.

### memory/dream.py

Scan session transcripts and memory state for dream consolidation.

Sessions come from `core.sessions`, which owns what a session is and where one
lives across every harness. The report header prints a per-harness transcript
count, so a harness that has stopped being discovered reads as a zero.

Not: transcript discovery, record shapes or automation filtering
(`core.sessions`), the store (`core.memory`), argument parsing
(`cli.dream_scan`).

### memory/promote.py

One promotion scan.

It reports every registered repo's memory, the backed-up memories in the
workbench, and the workbench's rules, scripts, hooks and agents, for the
promote skill to weigh.

Not: the store, its keys or topic-file parsing (`core.memory`), where the
registry lives (`config.workbench_projects`), argument parsing or the
default workbench (`cli.promote_scan`, `core.workbench_paths`).

### memory/state.py

Shared memory-state scan for dream and promote.

Both scans read every registered repo's memory forward from the registry
and format a last-run stamp plus topic-file rows. The reports stay
byte-identical; only the stamp name, the dict key, and whether topic
bodies are included differ.

Not: the store (`core.memory`), argument parsing, or the report layout
each scan owns.

### pi_sessions/claude.py

Claude Code sessions, read into the same rows as pi's: transcripts, titles and live processes.

A transcript is ``<root>/projects/<cwd-slug>/<session-id>.jsonl`` (``claude_root(env)``
is ``$CLAUDE_CONFIG_DIR`` when set and non-empty, else ``~/.claude``). It carries no
brief: the id is the file name, and ``read_head(path)`` returns a ``Head`` — the cwd
and start from the first entry that names a cwd, ``first_prompt`` from the first real
user message, and ``interactive`` when ``entrypoint`` is ``cli`` or omitted (``sdk-cli``
is a headless / cron run). A person-chosen ``custom-title`` still wins as the name
(``read_titles``); Claude no longer writes ``ai-title`` on current transcripts.
``transcripts(root)`` lists them sorted; ``find_transcript(root, key)`` takes an
absolute path or a session id.

A running Claude Code records itself in ``<root>/sessions/<pid>.json`` (pid, session
id, cwd). ``running(root, now)`` reads those back into ``Live`` facts keyed by
transcript, the way ``pi_sessions.live.running`` does for pi — RSS from ``ps`` for a
pid whose command is ``claude``, idle as *now* minus the transcript's mtime — with no
herdr terminal, since Claude records none. ``close(root, session_id)`` sends SIGTERM
to that process; the transcript stays.

### pi_sessions/facts.py

Which worktrees and PRs a pi session touched, read from its own entries.

``tool_calls(entries, cwd)`` turns pi's assistant ``toolCall`` blocks (bash,
edit, write) into ``pr.agent_worktree.ToolCall``s — the payload shape the
agent-worktree hook reads — pairing each bash call with its ``toolResult`` text
as stdout, so which worktree a call targeted stays ``pr.agent_worktree``'s
answer. ``worktrees_of(calls, cwd)`` is the session checkout's worktree, then
every other worktree a call targeted, first seen first. ``prs_in_command(command,
stdout, default_repo, host)`` reads PR references from one ``pr …`` / ``gh pr …``
command and its output: PR URLs, ``gh pr <view|checkout|…> N`` (``--repo`` /
``-R`` naming the repo), ``pr <review|comments|…> N`` and ``--pr N``; a bare number
needs a repo and is dropped without one. ``prs_in_prompt(text, default_repo, host)`` reads the PRs a person named in a
prompt (URLs, ``owner/repo#N``, bare ``#N``) in a prompt of at most 2000 characters, all
``acted``. ``collect(path)`` does all of it for one
session file and returns ``Facts``. ``pr_from_board_row`` reads a cached
``pr board`` listing row; ``merge_prs(seen, board)`` keeps one ``PrRef`` per
(repo, number), board rows first, so their titles win; a PR is ``acted`` when any
source says so, and ``prs_in_command`` marks only the subcommands that change or
publish one (``pr create|update|comments|…``, ``gh pr merge|edit|…``).

### pi_sessions/listing.py

The session list: which pi sessions to show and what each row says.

``list_sessions(root, now=, since_days=, live=, include_all=)`` lists every
session file under *root* active (by mtime) in the last *since_days* days, plus
any older session that is live (*live*, keyed by session file, from
``pi_sessions.live.running``) or named by a person (a name other than the auto
title its last brief recorded), newest first. *include_all* is accepted for the
CLI flag and does not change the pi set (automated pi runs do not persist a
file). ``show(root, key, live=)`` is one session by id or path, whatever its age.
A ``SessionRow`` carries the header, ``first_prompt``, the tail's name and brief
(``title_set``, ``tldr``, ``worktrees``, ``prs``, ``spend``) and the ``Live`` facts;
``to_json()`` is the row ``pi-sessions list --json`` prints. ``harness`` says which
tool owns the session (``pi`` or ``claude``). ``list_claude`` / ``show_claude`` are
the same two reads over Claude Code's transcripts (``pi_sessions.claude``): a
Claude row has no brief; recent interactive ones (``entrypoint`` is ``cli`` or
omitted) list by default, and *include_all* adds automated ``sdk-cli`` transcripts.

### pi_sessions/live.py

Which pi sessions are running here: markers from session-brief and unmarkered process matching.

A marker is ``<state>/pi-sessions/live/<pid>.json`` holding a ``Marker``: the
pid, session id and file, cwd, herdr terminal, and when it started.
``record(pid, session_file, header, env)`` writes it and, in a herdr terminal
(``HC_TERMINAL_ID``), labels that terminal ``otto.session=<id>`` — the label the
herdr mods find a live session's terminal by. ``clear(pid)`` removes it;
``markers()`` lists them by pid. ``pi_processes()`` reads every running ``pi``
from one ``ps`` call; ``proc_cwds(pids)`` reads their working directories from
``/proc`` or one ``lsof`` call; ``match_unmarkered(procs, cwds, candidates)``
pairs an unmarkered ``pi`` (started before ``session-brief`` loaded) with a
session file in the same cwd whose header timestamp is within ``PROC_MATCH_S``
seconds after process start (and at most 1 s before, for ``ps`` truncation);
an ambiguous pair (two processes or two files in the same window) is left unmatched.
``running(now, root=)`` returns every live session keyed by session file as a
``Live`` — RSS in MB, idle seconds as *now* minus the session file's mtime, the
terminal, and ``marked`` (False when matched without a marker). A marked pid that
is still alive is excluded from that fallback even before its session file exists.
``Live.close_candidate`` is idle over ``CLOSE_IDLE_S`` (16 h) and RSS over
``CLOSE_RSS_MB`` (200 MB). ``close(pid)`` sends SIGTERM to a live pi after
re-checking its command name; the session file stays.

### pi_sessions/postmortem_events.py

Harness resolution and JSONL normalization for session postmortems.

``resolve_target`` sniffs a Pi or Claude Code transcript from a path or session
id. ``load_events`` streams the file line-by-line into frozen event dataclasses
with 1-based line numbers. Guard classification uses explicit positive matchers.

### pi_sessions/postmortem_render.py

Bounded markdown dossier and JSON serializer for postmortem-scan.

### pi_sessions/postmortem_scan.py

Deterministic friction detectors, timeline spine, and JSONL slice reader.

### pi_sessions/repo.py

Which repository a session belongs to, so the Sessions panel groups by repo, not by worktree.

``repo_of(path)`` is the directory that holds the repository: the bare-repo container
for a worktree under one, the checkout itself for an ordinary clone. A worktree that
was removed after the session ended has no directory left to ask git, so the nearest
ancestor that still exists answers instead (a removed worktree's parent is its
container). A path nothing exists above returns *path* unchanged.

### pi_sessions/session_file.py

Reading pi's session files: the header, first prompt, tail, every entry, and lookup by id.

A session is ``<root>/<cwd-slug>/<timestamp>_<id>.jsonl``. Its first line is the
header (``type: session``, ``id``, ``cwd``, ``timestamp``); every other line is
an entry. ``sessions_root(env)`` is ``$PI_CODING_AGENT_SESSION_DIR`` when set and
non-empty, else ``~/.pi/agent/sessions``. ``session_files(root)`` lists every
session file, sorted. ``read_header(path)`` returns a ``Header`` or None;
``read_head(path)`` opens the file once and returns a ``Head`` (the ``Header``
plus ``first_prompt``, the first user message's text within the first
``HEAD_LINES`` entries, whitespace-collapsed and cut to ``PROMPT_CHARS``) or
None. ``read_tail(path, limit=)`` scans backwards from the end, at most *limit*
bytes, to the last ``session-brief`` custom entry and returns a ``Tail``: that
entry's data, and the session name — a ``session_info`` after the brief wins (a
cleared one is None), else the name the brief recorded; with no brief in reach,
the latest ``session_info`` seen. ``iter_entries(path)`` yields every entry,
skipping the header and lines that do not parse. ``find_session(root, key)``
takes an absolute path or a session id.

### pr/finish_offer.py

Whether a turn ended by offering to open a PR instead of opening it.

``offers_pr(message)`` is true when *message* asks or invites the user to have a
PR opened ("want me to open the draft PR", "say if you want the PR") — the
ending ``ai/guidelines/rules/general.md`` § Workflow forbids once a branch's
implementation is complete. ``last_assistant_text(transcript)`` is the text of
the last assistant message in a Claude Code transcript. ``should_block(message,
cwd)`` is true when the turn offered a PR while *cwd* is on a feature branch with
no open PR; a branch that is detached, is the default branch, or whose PR lookup
failed is never blocked, because the guard only holds a rule it can see broken.

### pr/push_intent.py

What every push on this machine was about to do, and whether it did it.

`push.py` owns the pushes this workbench issues: it pushes, asks the remote
whether the ref moved, and reports loudly when it did not. It cannot see a push
you type yourself. `git push` from a terminal, from an editor, or from a script
that is not ours reaches the remote through the same socket, behind the same
gates, and nothing asks afterwards whether it landed — so the failure `push.py`
exists to catch happens in the place where it is least likely to be noticed.
No wrapper printed a summary, so there is nothing to scroll back to; the next
signal is a branch with no PR, long after the reason is gone.

The global `pre-push` hook is the one thing every push on this machine passes
through, whoever issued it. It hands the ref lines git gave it to `record`,
which writes down what is about to be pushed. `reconcile` asks the remote about
each record later, through `push.remote_head`, and reports what did not land
through `push.report` — the same words an automated push is reported in, rather
than a second vocabulary for the same failure.

Reconciliation runs at the start of the next `pr` command. That is later than
the shell prompt and much cheaper: no network call sits near the prompt, and
`pr` is both the workbench's git surface and somewhere that can always print.
It costs one failed `stat` when nothing is pending — every run but the ones
that matter — and one `ls-remote` per pending ref when something is. A ref that
comes back looking lost costs a few local ref reads on top, and at most one `gh`
call, for the reason `_landed_elsewhere` gives.

The record's whole lifecycle is designed against a permanent false alarm:

* A second push to the same ref replaces the first record rather than adding
  one, so `push A; push B` never reports A as lost.
* A delete push drops the record for that ref and writes none of its own —
  a ref being removed has no commit left to verify.
* A remote that has moved *past* the recorded commit landed it and was built
  upon; `_built_upon` asks that locally before anything is reported.
* A commit whose work reached the default branch under another sha landed too,
  however its own ref ended up. `_landed_elsewhere` is what covers the squash
  merge that deletes its head branch — the ordinary end of a PR here, and
  otherwise a guaranteed false alarm for every one of them.
* A record whose working tree has since been removed drains in silence, which
  is what makes a push between throwaway repositories — a test suite's, say —
  cost nothing to have recorded, without this having to know what a temp root
  looks like.
* Reconciliation reports a record at most once and then drops it. A push that
  landed drops silently, one that did not is reported once and drops too.
  Nothing survives a report, so nothing can repeat one.
* A record the remote could not be asked about survives, because nothing was
  learned — but for `_MAX_ATTEMPTS` tries only, after which it is reported as
  unverified and dropped.
* `_MAX_RECORDS` bounds the file on a machine where reconciliation never runs.

`record` never raises. It is called from `pre-push`, where anything non-zero
refuses the push — in every repo on this machine — and no bookkeeping entry is
worth that. The hook adds its own `|| true` over the top; both are deliberate,
because only one of them is visible from each side. `reconcile` raises, and its
one call site in `pr` catches and warns, for a related reason: every subcommand
passes through it on the way to work that has nothing to do with pushing, so an
escaping exception would take the whole CLI down over a side-feature. Warning
rather than passing is what keeps a bug in here loud without coupling anything
to it.

### rebase/ci_fix.py

Fix a branch's failing CI: rebase it if it has fallen behind, then run the fix engine.

`run_fix` takes the report `pr.ci_check` produced; `rebase_if_behind` brings the
branch up to its target first when it is behind, through `rebase.commands`.
`cli.ci_check` is the command over these; the fix itself is `fix.ci` on
`fix.engine`.

### rebase/commands.py

The commands behind `pr update` and `pr push`: start, abort, push, and the run that picks one.

Each command resolves the branch's target, takes the lease the update needs,
and records the outcome in the PR's state file. `cli.pr_update` is the command
over these — the parser, the run lock, the trail. The rebase mechanics are the
rest of this package (`rebase.lifecycle`, `rebase.land`, `rebase.lease`, …).
`push_head` is the one leased push. `cmd_push` (the rebase's force-push, or the
merge's fast-forward) records the update after it; `cmd_push_head` (`pr push`)
records `PushDomain` and no rebase.

### rebase/complete.py

Finishing a completed rebase — tip regeneration, push holds, and landing.

### rebase/conflict_stop.py

Default-mode conflict stop: classify, regenerate if declared, else abort.

``pr update`` without ``--fix`` never calls the AI backend. A stop where every
conflicted file is generated-class continues only when each rebuild succeeds
with ``files_stale`` empty; otherwise ``git rebase --abort`` leaves a clean
tree and exit 3. ``--stop-on-conflict`` and a resumed rebase keep the paused
tree instead — those paths stay in ``lifecycle._report_conflicts_and_stop``.

ACCEPT_THEIRS files rebuild from a ``regenerate=`` gitattributes attribute or a
declared ``rebase.regenerate``; the conventional ``mise run generate`` fallback
is ``--fix``-only. An unattributed generated file with neither is reported
stale. REGENERATE files still use ``git.regenerate.LOCKFILE_REGENERATORS``.

### rebase/conflicts.py

Conflict classification, parsing, and git-level resolution.

Pure conflict-analysis functions — prompt construction, AI invocation,
and file-level dispatch live in ``resolve_ai``.

### rebase/fork_point.py

Where a rebase starts replaying from — a named, detected, or whole-branch start.

``select`` is the one owner of that choice. An explicit ``--fork-point REF``
wins and replays only the commits after REF, whether or not a prefix was
detected. ``--force-landed`` turns detection off and replays the whole branch.
Otherwise a landed prefix is skipped rather than refused.

When a leading run of commits is already in the base — a squash-landed
parent of a stacked child, or any other prefix that landed first — the
replay is ``git rebase --onto <base> <fork-point>``. The skip is announced
on the console as ``Skipping already-landed commit(s): …`` and recorded as
a ``fork_point`` trail event (the SHAs, how many landed, the source
``detected``).

### rebase/hooks_chain.py

Chain workbench git hooks in front of a repo that set ``core.hooksPath``.

The rewrite record ``git.rewrites`` reads is written only by the workbench
``post-rewrite`` hook. A repo that points ``core.hooksPath`` at its own
directory (``.githooks``, with no ``post-rewrite``) hides that hook, so a
rebase there is never recorded. ``pr update`` cannot change the repo's
setting — a hand-run ``git rebase --continue`` would still miss it — but
the three git children it drives can pass ``-c core.hooksPath=<wrapper>``.

The wrapper is a temp directory that lasts for one git child:

* ``post-rewrite``, ``prepare-commit-msg``, and ``pre-commit`` run the
  workbench hook first, then the repo's own if it is executable, with stdin
  replayed to both.
* every other hook file in the repo directory is forwarded as a symlink, so
  a name this process did not know about still runs. Directories are not
  forwarded, and ``$0`` in a forwarded hook is the wrapper path, so a repo
  hook that finds siblings (``.githooks/lib.sh``) via ``dirname "$0"`` will
  not find them during ``pr update``.

``core.hooksPath=/dev/null`` (or any non-directory) is honoured: no wrap.
When the effective path is already the workbench hooks dir, the config is
left alone. :func:`warn_if_shadowed` is the one warning at ``pr update``
start; it names what a hand-run git will miss.

### rebase/inspect.py

Rebase-state detection and ref reads.

Almost everything in this module is a read — it inspects ``.git/rebase-merge/``
or ``.git/rebase-apply/`` to tell the caller what state the worktree is in.
``drop_requeued_stopped_pick`` is the exception: it removes a duplicate todo
entry git re-queued after a refused commit.

### rebase/land.py

Force-pushing a replayed branch, with the hook-rejection recovery ladder.

### rebase/lease.py

The lease a replayed branch is force-pushed under.

``git push --force-with-lease`` with no expected value protects the remote by
requiring it to match *our remote-tracking ref*. That is the wrong guarantee for
this tool, and git's own manual says so:

    A general note on safety: supplying this option without an expected value,
    i.e. as ``--force-with-lease`` or ``--force-with-lease=<refname>`` interacts
    very badly with anything that implicitly runs ``git fetch`` on the remote to
    be pushed to in the background.

A rebase run begins with exactly that fetch. So a colleague's commit, pushed
while we were not looking, is pulled into ``origin/<branch>`` by our own fetch,
the bare lease then finds the remote matching what it expects, and the replay
force-pushes their work away. The lease was satisfied by evidence the tool
manufactured a moment earlier.

The fix is to name the commit ourselves: ``--force-with-lease=<ref>:<expect>``,
where *expect* is the remote tip as it stood **before** the fetch. A colleague's
push then makes the remote disagree with what we named, and git refuses.

``--force-if-includes`` is the other candidate and is wrong here. It proves the
remote tip is reachable from the local branch's reflog, and a worktree this tool
materialised on demand has no reflog to speak of — only the zero-old
``branch: Created from refs/remotes/origin/<branch>`` entry, which does not
count. It rejects the routine case (a fresh worktree, a fresh clone, an expired
reflog) while the explicit lease accepts all three and still refuses the
clobber.

Two values of *expect* are legal and they are not interchangeable:

* a **full SHA** — the remote must still be at that commit;
* the **empty string** — the remote must not have the ref at all, which is the
  only form that can create a branch on its first push.

Passing a SHA for a ref the remote does not have fails with ``stale info``, and
passing the empty string for a ref it does have fails the same way. Neither is
recoverable mid-push, so ``resolve`` is the only place that chooses between
them, and it chooses by asking whether the ref is there.

``pr push --expect`` is a different contract: *expect* is the remote tip the
caller planned from, but the lease is built from the tip this tool reads itself
(:func:`for_push`). A fast-forward from any ancestor of that tip pushes under a
lease on what origin holds. A moved origin is refused with no force advice.

### rebase/lifecycle.py

Driving a rebase to completion — the step loop and the two ways it ends.

``fresh`` starts one and ``drive_to_completion`` resumes one; both converge on
the same loop, which advances a step at a time until git says the rebase is
over and ``rebase_success`` lands what was replayed. Every exit is either that,
a refusal, or an abort that leaves the branch where it started.

### rebase/merge.py

Merge-main lifecycle: conflict handling, abort, commit, and fast-forward push.

``cmd_merge`` is the merge counterpart of ``cmd_start``. It never force-pushes:
a completed merge is a fast-forward of origin/<branch>, issued through
``cmd_push_head``. Conflict reports are built from MERGE_HEAD, not REBASE_HEAD.

### rebase/need.py

Whether a branch needs a rebase, read from refs rather than from GitHub.

GitHub's `mergeStateStatus` answers a different question — `UNKNOWN` while it
computes, `BLOCKED` outranking `BEHIND` — so a branch two commits behind its base
can read as up to date. This counts the commits the base has that the head does
not, and says "cannot tell" rather than "current" when either ref is missing.
`conflict_need` narrows that to a branch whose merge with the base conflicts.

### rebase/pr_snapshot.py

What GitHub says about the PR being rebased, read once per run.

A fresh rebase asked GitHub about its PR twice: once for ``baseRefName``, to
know what to replay onto, and once for ``state``, to refuse a branch whose PR
already merged. Two round trips for one PR, and each new question — is it a
draft, who is reviewing it — would have added a third.

So the PR is read once and the answer is passed around. ``gh pr view`` takes a
field list, so asking for these costs exactly what asking for one did.

The same read also settles whether to warn before a force-push reaches a
shared branch: ``name_the_open_pr`` gates on ``state`` and ``isDraft`` and is
called from both places that force-push — ``rebase_success`` for the modes
that land there, and ``cmd_push`` for the bare ``pr update`` that does not.

Best effort, like every tracker read in this codebase: ``gh`` may be absent,
unauthenticated, rate-limited, or the branch may have no PR at all. All of those
arrive as ``PRSnapshot()`` with ``answered`` false, which every consumer reads as
"the tracker has nothing to say" — never as an answer that stops a rebase. The
git-side signals still get their turn.

One of those causes is different in kind, and ``refused`` separates it. When the
budget breaker declined to make the call, the silence is one this machine
imposed on itself a moment ago rather than a property of the environment: the
PR is knowable, we simply did not ask. Everything else — no gh, no auth, no
network, no PR — is a machine that cannot answer this question at all, and a
rebase that refused on it would never run there. `pr update` is the one caller
that acts on the difference, because its "proceed" branch force-pushes.

### rebase/prepush.py

Repairing the pre-push checks a rebased branch failed, then landing the fix.

The second rung of ``land``'s recovery ladder: the hook rewrote what it could,
pushed again, and still reported failures. What is left is a complaint an agent
can act on — except for generated files, which are rebuilt rather than edited,
because prompting one costs a whole call to produce what the generator emits in
milliseconds.

``fix.engine`` runs the pass and this says what a rebase hands it, the way
``fix.ci`` does for CI. The adapter lives here rather than in ``fix/`` because
it reads ``rebase.conflicts`` and ``rebase.repo_regen``, and an adapter's home
is the lowest layer *its own* imports permit — ``fix.engine.run()`` takes the
adapter as an argument, so nothing requires the two to sit together.

**Two landings, and why they are not one.** An item is what the agent is
*shown*, so a generated file cannot be one: the backend edits in place, and
handing it a protobuf descriptor is the single outcome this module exists to
prevent. A repair that is entirely a rebuild therefore has no items, and the
engine correctly runs nothing — but the push was refused by a drift check and
the rebuild *is* the repair, so withholding it leaves the branch unpushable and
the operator holding a rebuilt tree with no commit carrying it. `fix_push_failures`
lands that case itself. When there is also editable work, there is no second
commit: the engine's landing is whole-tree, so the rebuilt artifacts ride in the
agent's commit. That is deliberate rather than incidental — a pre-push hook
validates the worktree and not the commits under it, so splitting the rebuild
into a commit of its own would push a HEAD the green run never saw.

The rebuild runs before the engine either way, so no turn of the agent's budget
is spent on a file a generator owns and the tree it reads already holds correct
artifacts.

### rebase/refusals.py

Preflight refusals — the preflight questions asked before a branch is replayed.

Each check answers with a ``RefusalReport`` or None, and ``refuse`` is what
turns one into the shared exit code. A refusal leaves the worktree untouched
and nothing pushed, which is the guarantee the whole module exists to keep.

### rebase/regen_dispatch.py

AI-free regeneration dispatch used by both ``--fix`` and the default stop.

``resolve_ai`` imports ``agent.invoke`` at module level, so the three helpers
that only stage generated files and run regenerators live here: default-mode
conflict handling can reuse them without importing the AI backend.

### rebase/replay_audit.py

Audit a replay for changes its conflict resolution threw away.

`survival` judges one file from four texts. This module finds the texts: the
commit a rebase or cherry-pick is stopped on, its parent, the tip it is
replayed onto, and the resolution staged in the index. It also covers the
case no commit hook sees: a resolution that empties a commit makes
`rebase --continue` drop it without committing anything, and `rebase --skip`
does the same on request, so the only record either happened is the old→new
map git hands `post-rewrite`.

Three callers, one judgement:

* the global `prepare-commit-msg` hook refuses the commit that concludes a
  conflicted replay step when it discards a clean change — `-n` does not skip
  that hook, and `rebase --continue` runs it;
* the global `post-rewrite` hook reports commits a finished rebase dropped
  whose changes are not in the result — and, since it is reading the same
  map and the same rebase state, writes `git.rewrites`' record of every line
  that is not a drop. `pr update` chains this hook in front of a repo's own
  ``core.hooksPath`` rather than replacing it, so a local hooks directory
  still runs and the record is still written;
* `pr update` audits its own resolutions before it continues, so a refusal
  arrives as a paused rebase with the files named rather than as a hook
  failure it would have to interpret.

Files the rebase tool itself resolves by taking one side — lockfiles it
regenerates, files marked generated — are exempt, and that list is
`conflicts.classify_conflict`'s, so the two cannot disagree about which files
may be taken whole. A generated file still in the leftover stale set after the
tip retry is not: that copy is a placeholder the rebuild never replaced.

Run as a hook entry point::

    python3 -I -c '...' <ai/lib> commit
    python3 -I -c '...' <ai/lib> rewritten rebase   < old-new pairs
    python3 -I -c '...' <ai/lib> rewritten amend    < old-new pairs

Exit codes: 0 when nothing was refused (including when the audit could not
run — a bug here must never cost somebody a commit), ``REFUSED_EXIT`` when the
commit must not be made.

### rebase/repo_regen.py

The repo-specific half of regeneration — what *this* repo rebuilds, and how.

``git.regenerate`` owns the repo-agnostic half: which command rebuilds a
lockfile of a given kind. This module answers the question that needs a repo to
answer it — the ``regenerate=<command>`` gitattributes attribute, what a repo
declares under ``rebase.regenerate``, or what its task runner conventionally
offers — which is why it sits at layer 6 with ``config`` in reach rather than
beside the registry at layer 2. An unattributed generated file with no
fallback is reported stale rather than queued, so a command that does not
produce that file cannot silently keep the branch's copy.

### rebase/resolve_ai.py

AI-backed conflict resolution — prompts, parsing, dispatch.

Builds on the pure analysis in ``conflicts`` to drive agent-based file
resolution during a rebase.  Every function that calls the AI backend
accepts a ``trail`` parameter for audit logging.

### rebase/squash.py

Fold the replayed commits into one before git rebase starts.

Never moves the branch. The squash commit is built with ``commit-tree`` and
picked in place of the original todo, so orig-head, abort and resume still
see the unsquashed tip — ``pr update --abort`` restores the original
commits. Each original is recorded as rewritten to that commit so
``git.replay.ReplayFinder`` and batch publish can follow the chain and
treat those originals as incorporated.

``rebase.squash`` is ``auto`` (the default), ``always``, or ``never``.
``auto`` squashes only in a squash-merge-only repo, when the replay would
conflict repeatedly on the same files, and when the branch has one author.
If the repo's merge settings cannot be read, it does not squash.
``always`` squashes anyway (including a multi-author branch).

The squash commit's subject is the PR title, or the first original subject
when there is no snapshot. The body is a bullet per original commit, then
every footer line from those originals, de-duplicated.

### rebase/stash.py

Auto-stash and auto-unstash around a rebase.

A rebase tolerates uncommitted changes; the pre-push hooks that run after it do
not, so anything left in the worktree is stashed for the duration and restored
after. Restoring can conflict, which is why the AI resolution path is here too.

### rebase/survival.py

Whether both sides of a replayed change survived the resolution of one file.

A conflict resolution can be wrong in two ways. It can merge badly, which is a
judgement call no tool here makes. Or it can *discard* one side outright —
`git checkout --ours` during a rebase replaces the file with the target's copy
and throws away every change the replayed commit made to it, including the
hunks git had already merged cleanly. Nothing reports that: the file has no
markers, `git add` accepts it, and `rebase --continue` either commits the rest
of the change or, when nothing is left, drops the commit without a word.

This module answers the second question only, from four texts — the merge
base, the target, the replayed commit's version, and the resolution — and
reports at two strengths:

* **Blocking.** A change one side made *cleanly* — no overlap with the other
  side, so git merged it unaided — reads in the resolution exactly as the base
  had it. That is what a whole-file checkout leaves behind and almost never
  what a person meant; the incident behind this check lost hand edits to it
  across two rebases with nothing noticing. When the resolution is the other
  side verbatim, the losses are reported as one whole-file verdict, which is
  the clearer account of what happened.
* **Advisory.** A region both sides changed resolves to exactly one side's
  text. That is often right — the target rewrote the code the commit touched —
  so it is reported, not refused.

Line-based and pure: it reads no repository. `replay_audit` supplies the texts
for a commit mid-rebase, and `resolve_ai` for an answer before it is written.

### rebase/target.py

Which ref a run replays onto, and putting the worktree on the branch.

Two questions that travel together: what to rebase onto, and how to get the
worktree onto the branch being rebased without discarding commits either the
local ref or origin's holds alone. The second is the densest piece of
irreversible-action logic in the subsystem — every path through
``checkout_target_branch`` is either lossless or a refusal.

Not to be confused with ``pr.target``, which owns repo identity and target
*directories*. Nothing here touches either.

### rebase/touched.py

Whether later commits have touched recorded one-sided or stale files.

### rebase/types.py

Enums, dataclasses, and report payloads for the rebase subsystem.

All wire-format types live here so that every ``rebase/`` module reaches them
through the same import and the binary can re-export them with one alias block.

### rebase/update.py

Choose rebase vs merge-main for catching a branch up with its base.

The update-branch skill used to run this in bash, where a failed ``gh`` became
"no PR". This module never treats UNKNOWN as NO_PR: that status holds.

### retro/consumed.py

The record of which local reviews a retro run consumed, and may delete.

`retro-scan` reads the reviews root and reports what it found; the retro
skill's final phase deletes what was reported. Those are two processes with a
whole analysis between them, so the permission to delete has to survive as a
file — and a file on disk is a permission anything can pick up.

That is the hazard this module exists to bound. A plain list of directory
names grants deletion to whoever reads it next: a debug scan overwrites it, an
abandoned retro leaves it armed, and the completion cannot tell either from the
run it is actually finishing. So the record carries the identity of the scan
that wrote it and a fingerprint of each review as it was read, and the
completion presents the scan ID it believes it is completing. A record that
does not answer to that ID is refused rather than honoured, and an entry whose
review has changed since the scan is left alone rather than deleted.

Writing the record is `retro.scan`'s (run by `retro-scan --consume`), and
reading and enforcing it is `consume()` below (run by `retro-consume`, which
the skill calls in place of an inline `rm`).

### retro/github.py

Fetching a repo's recent review activity from GitHub.

Two GraphQL round trips per repo — one for the PRs in the window, one per PR
for its comments — falling back to REST when the API will not answer, flattened
into the plain comment dicts the rest of the retro reads. Deciding which
comments matter is `retro.rules`'; rendering them is `retro.report`'s.

This used to be one round trip per repo, on the reading that fewer calls is
cheaper. For GraphQL that is backwards: the hourly budget is spent in points
scored from the `first:` values *before the query runs*, so nesting fifty PRs
by a hundred threads by fifty comments was charged for 260,000 nodes — about
2,600 points, half the hourly budget — on every scan, whatever the repo
actually held. Worse, the window filter was applied in Python afterwards, so a
scan paid full price for every PR it then discarded.

Asking twice costs about 120 points for the same answer. The first query takes
numbers and merge dates only, which is what the window filter needs; the second
runs only for the PRs that survive it. A round trip is not the unit of cost
here — the requested node count is — and a reader tempted to batch this back
into one query should start from that.

Normalising a raw comment's shape and dropping the noise (approvals,
thumbs-up, a bare "nit") is part of producing that plain comment dict, so it
lives here too — every fetch path in this module needs it applied the same
way before a comment is fit to compare against a rule.

### retro/report.py

Rendering a retro scan's findings into the markdown report retro-scan prints.

Takes the scan's collected repos, per-rule match counts and cross-PR themes
and lays them out as headed sections — comments by repo, a rules-coverage
table, and repeated themes. Deciding which rule a comment is nearest to is
`retro.rules`'; this module only renders what was already decided.

### retro/reviews.py

Turning locally-saved reviews into the same comment shape GitHub PRs produce.

Walks the reviews root `review.paths` already tracks and reads each review's
findings into the retro's per-repo, per-PR comment structure, so `retro.report`
renders a local self-review indistinguishably from a GitHub one. Deciding
which rule a finding is nearest to is `retro.rules`'; quoting the passage on
the page it matched is `retro.report`'s.

### retro/rules.py

Matching review-comment text against the workbench's coding rules.

Loads each rule file under `ai/guidelines/rules/` into passages — its list
items, bulleted or numbered, its table rows and its paragraphs — and finds the
rule nearest a piece of comment text by the best passage either has in common.
A passage carries its own text beside its vocabulary, so `retro.report` quotes
the passage the match was made on rather than re-deriving a snippet by some
other reading of the file.

Scoring is deliberately per-passage, IDF-weighted and normalized, because the
question the retro asks is whether any rule *covers* a finding, not which rule
is least unlike it. An unnormalized count over a whole file answers the second
question: it grows with the file's vocabulary, so the longest file wins nearly
every comparison and no finding is ever reported as a gap.

### retro/scan.py

One scan of the retro.

Resolves the Project Registry to GitHub repos, fetches their merged-PR review
comments and the local self-reviews, cross-references both against the rule
files, and prints the report. With `--consume` it records what it read.

Not: fetching (`retro.github`), local-review parsing (`retro.reviews`),
matching (`retro.rules`), rendering (`retro.report`), the consume record
(`retro.consumed`), argument parsing (`cli.retro_scan`).

### slack/mrkdwn.py

Slack mrkdwn building blocks and the length cap on a message.

Slack reads three characters in text as markup: `&`, `<` and `>`. A PR title holding `<!here>`
or `<@U123>` would otherwise ping people from a bot's message, so every piece of text that did
not come from the renderer's own template goes through `escape` before it is placed in a message.

`MAX_LENGTH` is the size past which Slack truncates a message's `text`, so the poster refuses a
longer one instead of sending a message that arrives cut off. Nothing is split: a message over
the cap is the caller's to shorten.

### slack/post.py

Post one message to Slack with ``chat.postMessage``.

``post`` makes exactly one request and never retries: a message that landed
must not be sent twice, and only the caller knows whether to look at the
channel before running it again. Every way the request can end is one
``Outcome``, named so a caller can tell "nothing was sent" from "it may have
been":

* ``ok`` — Slack accepted the message.
* ``rejected`` — Slack answered and refused: ``ok: false`` with its ``error``
  string (``channel_not_found``, ``invalid_auth``), another 4xx, or a token that
  cannot be sent as a header. Nothing was posted.
* ``rate_limited`` — HTTP 429; ``retry_after`` carries Slack's ``Retry-After``
  seconds. Nothing was posted.
* ``server_error`` — a 5xx. Nothing was posted.
* ``unreachable`` — the connection or the send failed before a response could
  exist. Nothing was posted.
* ``no_answer`` — the request was sent and the answer never arrived or could
  not be read (a timeout, a reset, a truncated or unparseable body). The
  message may have been posted.

The token reaches the request's ``Authorization`` header and nothing else: no
result field, ``repr`` or message built here carries it.

### wiki/backup.py

Snapshots of a knowledge base, and getting one back.

A knowledge base is the one tree the workbench holds that nothing can
regenerate. Everything else it writes has a producer that can be run again; an
article was typed by a person, and a stray delete ends it rather than delaying
it. That is what the data root exists to say, and this is the part that does
something about it.

What this is honest about: a snapshot here protects against a stray delete, a
compile that went wrong, and an editor that ate a file. It sits on the same disk
as the base, so it does not protect against losing the disk. Off-machine
durability is a backup tool's job, and `references/init.md` names one.

The archives live under the *state* root rather than beside the base. They have
a producer — this module — so they are exactly what state is for, and putting
them under the data root would nest the copy inside the tree being copied.

ceiling: whole-tree tarballs, with no deduplication between them. A knowledge
base is prose measured in megabytes, so ten copies cost less than the machinery
to avoid them would. Upgrade trigger: once a base is large enough that a
snapshot is slow enough to notice, which is the point at which an incremental
tool is worth reaching for instead of growing this one.

### wiki/create.py

Making a knowledge base, and putting a source into one.

### wiki/model.py

The knowledge base as objects: articles, sources, and the store over them.

### wiki/parsing.py

Reading the markdown a knowledge base is made of.

### wiki/paths.py

Where a knowledge base lives on disk, and what marks one as such.

### wiki/report.py

What a knowledge base reports about itself: status, findings, index.

### workspace/archive.py

Move finished plans and specs into `archive/`, where the Plans panel and `plans list` stop showing them.

`archive_paths(paths, apply)` moves each document into the `archive/` directory under its kind
(`plans/x.md` to `plans/archive/x.md`); `finished(container)` names the live documents worth moving —
the `shipped` and `superseded` ones. Only a document whose frontmatter meets the contract and whose
status is in `core.workspace_docs.ARCHIVABLE` moves, so what is hidden is work that is no longer
live and a document that needs attention is never filed away. The frontmatter is not touched: an
archived document is the same document in another directory, and a `shipped` one still names its PR.

The move is a rename within one directory tree, so it is atomic and keeps the file's bytes, mode and
modification time (the panel orders by it). It never replaces a file already in `archive/`. Without
`apply` nothing moves and each result says what would.

A plan or spec that quotes another document's path (`specs/x.md`) is left pointing at the old place;
`Result.stale_refs` names those documents so the caller can say so, leaving out any that the same call
archives too, since nobody follows a path out of the archive. A plan's own `spec:` field is a
bare filename the lister resolves into `archive/`, so it needs no repair.

Public: `Outcome`, `Result`, `archive_paths`, `finished`.

### workspace/init.py

Give the plans and specs written before the frontmatter contract the block they lack.

`init_container(container, backup_dir)` finds every plan and spec in the container's workspace that
does not open with a frontmatter block (or lacks `created:` / has a legacy filename), archived ones
included, asks `workspace.legacy` what it can honestly say about it, and either reports that
(`backup_dir` None: a dry run, nothing read for writing) or updates the file. The block for a legacy
document is `status`, `branch: n/a`, `created`, and for a plan that names an existing spec, `spec`.

Before a file changes its original bytes are copied under `backup_dir`, because the workspace is
outside every checkout and git cannot give them back; a file that cannot be backed up is left as it
was. The new text and filename are judged by `core.workspace_docs.parse` before anything is written,
the contract the write guards enforce, and replaced atomically through `workspace.update.replace_text`.

Public: `Outcome`, `Result`, `init_container`.

### workspace/legacy.py

What a plan or spec written before the frontmatter contract says about itself.

`propose(kind, text, spec_names, archived)` reads the top of such a document and answers the frontmatter it
would be given: a `status`, and for a plan the `spec` it names. Pure — text in, `Proposal` out.

Only evidence counts. A `Status:` line whose first word is `draft`, `approved`, `accepted`,
`superseded` or `parked` is believed, unless the rest of the line also says the work was done
(`approved; implemented on branch x`), in which case the two disagree and neither is trusted. Anything
else — no status line, or one that opens with other words — is `parked`: the one status that claims
neither open work nor finished work. `shipped` and `in-progress` are never proposed, since the
contract wants a branch (and a PR) for them and a legacy document gives none that can be relied on.

A document in `archive/` is not live work, so a `draft` or `approved` it says of itself is not believed there:
it is `parked`, the status an archived document with nothing better to say gets.

A plan's `spec` is taken from its `Spec:` line only when exactly one filename on that line is a
spec that exists; a line naming none, or several, or a path outside the workspace, sets nothing.

Public: `Basis`, `Proposal`, `propose`.

### workspace/listing.py

The plans and specs in each repository's workspace, with their metadata.

`list_repos(repo_dirs)` finds each repository's `<container>/workspace` and reads every
plan and spec directly in its `plans/` and `specs/`, and in their `archive/`. The frontmatter
and the derived fields come from `core.workspace_docs`, so this module owns only what needs the
filesystem and git: reading the files, their modification time, whether a plan's spec
exists, which plans link to a spec, and which worktree holds a document's branch.

A document with invalid frontmatter is listed with its `problems` and no metadata,
rather than dropped: the lister is how an `Edit` that left a block invalid is noticed,
since the write guards can only judge a whole `Write`. A repository with no workspace
(an ordinary clone) has nothing to list and is skipped without comment; a file that
cannot be read is reported in `errors` and the rest still list.

An archived document (`core.workspace_docs.ARCHIVE_DIRNAME`) is read like any other, and carries
`archived`, but is left out of the listing unless the caller asks for it (`include_archived`), so
finished work does not crowd out live work. It still counts when documents are linked: a plan whose
spec has been archived has a spec that exists, and an archived plan still names its spec's
`linked_plans`.

### workspace/origin.py

Which GitHub repository a bare-repo container's `origin` names, without asking GitHub.

`repo_target(container)` reads `git config --get remote.origin.url` in the container and answers
with a `RepoTarget`: the `owner/name` slug when the URL is a github.com remote, else a `reason` the
repository is skipped for. It spends no network and no GraphQL.

Not `gh.client.repo_slug`, which asks GraphQL and can sleep through an eight-minute retry ladder; and
not `gh.owner_targets.remote_owner`, which for an ssh remote it does not recognise returns the default
host, so `git@gitlab.com:a/b.git` would read as GitHub and a lookup of that owner and name could hit
an unrelated repository. Here the host is decided explicitly: it is `github.com` or `ssh.github.com`,
or the URL is ssh and `ssh -G` resolves its alias to one of those. A recognised host is never resolved.

GitHub Enterprise hosts are skipped (`# ceiling:` in the module).

Public: `GITHUB_HOSTS`, `RepoTarget`, `repo_target`.

### workspace/prototype_serve.py

Show a prototype round: open it in a local browser, or serve it on the host's tailnet address.

`has_browser(platform, env, which)` decides which: a desktop with a way to open a page has one, and a
session reached over SSH or on a host with no display does not. Without a browser, `tailnet_endpoint`
asks the local `tailscale` for this host's tailnet IPv4 address and MagicDNS name, and `serve` runs a
static server on that address alone — never on all interfaces, and never through `tailscale serve`,
which takes over the host's HTTPS listener. The server has no authentication: reaching it takes a
device on the same tailnet, and the tailnet's access rules decide which devices those are. It stops
after a time limit, so a forgotten one does not stay up.

A host with no tailnet address is an error, not a reason to bind somewhere wider.

Public: `Endpoint`, `TailnetError`, `has_browser`, `tailnet_endpoint`, `serve`.

### workspace/prototype_sweep.py

Decide which prototype rounds a cleanup may delete, from what the plans and specs say about them.

A prototype is deleted only when the work it designed has landed. `classify(container, now)` reads
every plan and spec in the workspace, archived ones included, and sorts each prototype topic:

| Disposition | Meaning | Cleanup |
|---|---|---|
| `LIVE` | a draft, approved, in-progress or parked document names it | never deleted |
| `GRACE` | every document naming it has landed, but something in it was touched within `GRACE_DAYS` | kept for now |
| `LANDED` | every document naming it is `shipped` or `superseded`, and it is past the grace period | deleted |
| `UNREFERENCED` | no plan or spec names it | kept; reported once stale, deleted only when asked by age |

A topic is the only copy of its design, unlike a worktree whose branch still exists, so the
unreferenced case is never deleted on a timer: a document naming the topic in `prototypes:` is the
evidence the work is done, and nothing else is.

Unknown is not landed. If any plan or spec could not be read, `Sweep.unreadable` names it and the
caller deletes nothing in that repository, since an unreadable document may be the one that names a
topic as live.

`plan(sweep, now, age_days)` turns a sweep into the rounds to delete and the stale unreferenced topics
to warn about; it does no deleting. `workspace.prototypes.remove` deletes.

Public: `GRACE_DAYS`, `STALE_DAYS`, `Disposition`, `Topic`, `Sweep`, `Victim`, `Plan`, `classify`, `plan`.

### workspace/prototypes.py

Prototypes in a repository's workspace: rounds, the grounding contract, and deletion of a round.

A prototype is a folder of plain web files at `<workspace>/prototypes/<topic>/v<N>/`. Each round is a whole
prototype; a new round starts as a copy of the last one and earlier rounds are never overwritten
(`new_round`). The workspace sits at the repository's container, outside every checkout, so prototypes
never reach a pull request and `remove` can delete a round without touching any branch. Which rounds
a cleanup may delete is `workspace.prototype_sweep`, not this module.

A round is *grounded*: `grounding.md` lists what the prototype copied from the real product (styling
tokens, components, data shapes, the capabilities a control relies on) and what it proposes that
the product does not have today. `grounding_problem` is what `prototype serve` checks before showing a
round, so a prototype cannot reach a reviewer without saying which of its parts are real.

`remove` deletes rounds, refusing any path that is not a round directory inside the prototypes root.

Public: `GROUNDING_FILE`, `GROUNDING_TEMPLATE`, `INDEX_FILE`, `Round`, `workspace_of`, `rounds`,
`new_round`, `resolve_round`, `grounding_problem`, `remove`.

### workspace/sync.py

Move the plans and specs of one workspace to the status their pull requests settle.

`sync_container(container, backup_dir)` lists the live documents of the container's workspace,
asks GitHub once per distinct branch (`gh.branch_prs`), decides each document on its own
(`workspace.verdict`), and either reports what it would write (`backup_dir` None: a dry run) or writes
it through `workspace.update.update_doc`. A plan and its spec on one branch cost one call but are
decided one document at a time, so a `parked` sibling is never dragged along.

Only a document that is live (not archived), has valid frontmatter, a status of `draft`, `approved` or
`in-progress` and a real branch is asked about; the rest make no call. An invalid document is not
eligible and is the lister's to report.

Nothing a lookup could not settle is turned into an answer. A lookup that fails leaves its documents
undecided and counted as failed (`ChangeState.FAILED`); a failure that says the next call would fail too
(`gh.branch_prs.LookupStatus.STOP`) leaves every remaining document undecided and sets `stopped`, so
the caller stops asking other repositories; a repository-level error ends this repository only.

Public: `ChangeState`, `DocChange`, `ContainerSync`, `sync_container`.

### workspace/update.py

Move the plans and specs naming a branch to a new `status` and `pr`.

`set_fields(container, branch, edit)` finds every plan and spec in the container's workspace
whose frontmatter `branch` list includes *branch* and rewrites its `status` and `pr` lines, leaving every
other line as it was. This is how a document's state follows its work: the PR opens and the
documents name it, the PR merges and they are `shipped`.

The rewritten text is judged by `core.workspace_docs.parse` — the contract the write guards
use — before anything is written, so an update the contract refuses (`shipped` with no `pr`)
leaves that file untouched and says why. `update_doc` does one document, reading it afresh and,
for a caller that decided from an earlier read, refusing when the document has changed since. A
file is replaced atomically, keeping its mode. A sentinel branch (`not-created`, `n/a`) names
no branch and would match every draft, so it is refused rather than searched for.

A rewrite that keeps the original first copies it under the state root's `workspace-backup/`, in the
layout `backup_dir` names, because the workspace is outside every checkout and git cannot give it back.
Every command that replaces a document and keeps the original uses these helpers, so a backup is found the same way whichever wrote it.

Public: `Edit`, `Expected`, `Outcome`, `Update`, `set_fields`, `update_doc`, `validate`, `replace_text`,
`BACKUP_DIRNAME`, `backup_stamp`, `backup_dir`, `backup_file`, `backup_bytes`.

### workspace/verdict.py

What GitHub's pull requests on a document's branches say about one plan or spec: the decision table.

`decide(meta, doc_date, pulls, truncated, default_base)` is a pure function from one document's
frontmatter and the pull requests on its branches to a `Decision`: a `Verdict`, the reason in words,
and the `workspace.update.Edit` to write, or None when the evidence settles nothing to write.
Everything it cannot settle is reported, never written.

A document ships once every recorded PR is merged into the default branch and every listed branch is
covered by a merged PR's `head_ref`. It stays `in-progress` while any recorded PR is open.
`closed-unmerged` if any recorded PR closed unmerged. `ambiguous` when another PR is open on a
branch or any listed branch still lacks a merged PR.

With a recorded `pr` (`N`, or several):

| GitHub says | Verdict | Write |
|---|---|---|
| every recorded PR merged into the default branch, every listed branch covered, no other PR open | shipped | `status: shipped` |
| recorded PRs merged but another is open, or into another base, or a listed branch lacks a merged PR | ambiguous | none |
| any recorded PR open | in-progress | `status: in-progress`, if it was draft or approved |
| any recorded PR closed unmerged | closed-unmerged | none |
| a recorded PR is not among the branches' PRs | conflict (ambiguous if the page was full) | none |

With no `pr` recorded:

| GitHub says | Verdict | Write |
|---|---|---|
| no PR | no-pr | none |
| only closed-unmerged PRs | closed-unmerged | none |
| a full page | ambiguous | none |
| exactly one open and none merged | in-progress | `status: in-progress`, `pr` |
| exactly one merged into the default branch and none open, merged after the document was written | shipped | `status: shipped`, `pr` |
| several merged covering every listed branch, none open | shipped | `status: shipped`, `pr` |
| that one merged PR, but the document is undated or the PR merged before it, or into another base | ambiguous | none |
| two or more open, or open and merged, or two or more merged that do not cover every listed branch | ambiguous | none |

"After the document was written" is `merged_at`'s date no earlier than `doc_date` (`DocMeta.created`,
or the legacy filename date when absent) minus one day (`merged_at` is UTC and the filename local).
A PR that merged before the document existed cannot be its delivery, and this stops a reused branch
name from shipping a new plan. It is tested on `merged_at`, not `created_at`: a long-lived PR is
opened long before the document that later describes it. An open PR is live work, so it needs no
such test. A prefix that is not a real calendar date is undated.

Public: `Verdict`, `Decision`, `decide`.

## Command entry points

The top of the stack. A binary under `ai/bin/` is a shim over one module here: the argument parser, the `main(argv) -> int`, and the flow that calls everything above. Nothing imports these, so a helper parked here would never have its dependencies checked — which is why the bodies live in the packages that own their subject and only the entry point lives at layer 9.

### cli/agent_worktree.py

``agent-worktree`` — publish which worktree an agent works in on its herdr terminal.

Usage:
  agent-worktree report   (stdin: one post-tool hook payload, Claude's shape)
  agent-worktree clear

``report`` reads the payload from stdin and labels ``$HC_TERMINAL_ID`` with
``otto.worktree=<path>`` when the call targeted a worktree other than the
agent's own and that differs from the last one published; ``clear`` empties
the label. Both are ``pr.agent_worktree``'s; this module only parses and maps.

Always exits 0, prints nothing, and never raises: it runs from both harnesses'
post-tool hooks (``ai/bin/report-agent-worktree``), and a hook that fails would
report a failure for a tool call that already succeeded. Malformed JSON, an
unknown action, a missing ``hc`` and any exception are all a silent 0.

### cli/ai_usage_log.py

Bridge shell-invoked AI calls into the global usage ledger.

Python callers go through ai_backend, which records usage itself. The shell caller
that cannot is run-auto-task: it needs slash commands, which ai_backend disables,
so it reaches the ledger through this tool instead.

  render   stdin JSONL -> readable stdout, raw stream teed to a file
  unwrap   stdin --output-format json envelope -> reply text, raw teed to a file
  record   parse a teed file and append one ledger record

### cli/boundary.py

How an entry point reports a GitHub write refused at the owner boundary.

`gh.client.run` raises `gh.owners.OwnerBoundaryError` before gh starts, from
whatever depth the write was made at. An entry point that let it escape would
print a traceback over the one sentence that says what to do; one that caught
it as a generic failure would hide that the refusal was policy rather than a
fault. `reports_owner_boundary` wraps a `main` so the sentence is printed and
the exit is `OWNER_BOUNDARY_EXIT` — 1, because 2 is already `EXIT_USAGE`.
The guard protocol (`owners-check`) keeps 2 for a refusal.

### cli/ci_check.py

Fetch CI run data, classify failures, and output status.

Renders a human-readable dashboard to stderr. A single-shot run writes the
structured JSON report to stdout only when there is a failure in it; `--wait`
writes one on every poll that finds something new and a final one when the run
finishes, whether it failed or not.

Manages local state in <state_dir()>/pr/<repo-key>-<branch-slug>/state.json, keyed
on the run's target rather than on the checkout it was invoked from.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/contract_notes.py

Prose more than one command contract carries, written once.

`PUSH_WAIT` goes on every contract that pushes a branch, so each one says the
same thing about a push that seems stuck. `QUEUED` goes on every command that
waits for an otto-queue slot before it runs.

### cli/dispatch.py

Call a `pr` subcommand's handler in this process.

`pr` used to run its delegates as child processes: build an argv, spawn
`ai/bin/<script>`, read the returncode. This module is what replaced the
spawn, and its job is to keep the two properties the process boundary was
providing for free — because those were load-bearing, and nothing else was
holding them.

**However a handler ends, the caller gets an int.** A child that called
`sys.exit` was still just a returncode to its parent. In-process, that same
`sys.exit` is a `SystemExit` unwinding through `pr` itself: a review that
exits 0 because the operator declined a prompt would take the whole of
`pr fix` with it, skipping the CI and describe passes and reporting success.

**What a handler publishes is scoped to that handler.** `publishing` is a
process global. Five entry points call `enable()` when their own `--post`
says so, and as separate processes that was the end of it. In one process,
`pr fix`'s review pass opening the gate would leave it open for the describe
pass, which would then edit the PR body nobody asked it to post.

Both are enforced by `core.publishing.call_entry_point`, which every caller
invokes directly — there is deliberately no `dispatch.call` alias. Two names
for one seam means a test has to know which one its subject reached for, and
a patch on the wrong one passes while testing nothing. The machinery is at
layer 1 because `review.invoke` needs it too and cannot import this package.

What lives here is the argv side: which flags a delegate is told to resolve,
and how a bare token in its argv is classified before anyone knows what the
delegate's flags mean.

Neither property is the delegate's to maintain. A handler that forgets either
is still correct, and a new one cannot reintroduce the leak by omission.

### cli/dream_scan.py

Scan session transcripts and memory state for dream consolidation.

Replaces Phases 1+2 of the `dream` skill (`ai/skills/dream`): Orient + Gather
Signal. The `architecture` skill also uses the path-discovery flags rather than
globbing a harness tree.

```
dream-scan [--days N] [--home DIR]
dream-scan [--days N] [--home DIR] --list-transcripts [--repo DIR]
dream-scan --memory-dir REPO
```

`--list-transcripts` prints every transcript path in the window, one per line,
and exits. `--repo DIR` keeps only sessions whose cwd shares that checkout's
git identity. `--memory-dir REPO` prints that repo's memory directory and exits.

### cli/eval_models.py

Evaluation runner for AI calls made through the workbench.

Runs each corpus case through the task its manifest declares — review today,
ci-fix next — and scores the result against that case's expectations.

Usage:
  eval-models --corpus eval/corpus/ --models claude-sonnet-5,grok-4.7 --effort medium
  eval-models --entry unchecked-error-go --runs 3
  eval-models --dry-run

### cli/finish_guard.py

Stop hook entry point: refuse to end a turn that offers to open a PR instead of opening it.

Reads the hook payload from stdin. When the last assistant message offers a PR
and the working directory is on a feature branch with none open
(``pr.finish_offer.should_block``), prints the ``{"decision": "block"}`` reply
that sends Claude back to open it. A payload with ``stop_hook_active`` is never
blocked a second time, so a turn that still ends on an offer ends. Failure is
left to the hook command's ``|| true`` in settings.json.

Exit codes: 0 always.

### cli/heavy_gate.py

The Layer 9 factory behind `core.heavy_gate.hold`.

Installed lazily from `cli/__init__.py` so `import cli` does not pull
`otto_queue.hold`. `--no-queue` / `WORKBENCH_PR_NO_QUEUE=1` skip nested
holds only when this process is not already a queued job.

### cli/locks.py

Taking the run locks a `pr` command declares.

Every `pr` command declares the locks it holds on its `Need`, in
`cli.registry`, as a set of `core.run_lock` scopes; no handler chooses its own.
This module is the one place they are taken for a command:

* `hold_declared` — `pr`'s dispatcher, for the whole dispatch. Target and
  checkout once the context is resolved, before the worktree is fetched and
  before the handler runs.
* `claim_declared` — the entry points that can be run without `pr` (`review`,
  `ci-check`, `review-threads`, `pr-describe`), for the rest of
  the process. Under `pr` the lock is already held and this passes through;
  run directly, it is the lock.

| Command / mode | Holds |
|---|---|
| `batch run`, `batch resume` | nothing declared; the handler holds every item's target, and each item's worktree once assigned, until that item settles. Nothing is held per repo, so several runs may cover one |
| `batch cancel`, `batch release` | nothing declared; the handler writes the run's inbox and takes the run resource as `applier` when it can, so it reaches a live run |
| `batch status`, `report`, `plan` | nothing |
| `update`, `push`, `describe`, `fix` | target + checkout; `update --plan` nothing |
| `comments` | target + checkout; `--reply` / `--settle` the target only |
| `create` | target + checkout; `--dry-run` nothing |
| `ci` | target; `--fix` adds the checkout |
| `review --self` / `--self --fix` | target + checkout |
| `review --self --track` | target (writes the review record's `filed=` stamps; no checkout) |
| `review` of a PR, `--branch` | target; the checkout once the run knows its tree (`core.run_lock.lock_checkout`) |
| `review --post`, `--repair`, `--summary` | target (also with `--self`) |
| `review --recover` | target (`--self --recover` adds the checkout) |
| `review --list`, `status` | nothing |
| `gc` | target, plus each pruned target's own lock |

A bare `review` on a branch with no PR is not declared as `--self`: the
dispatcher injects `--self` through `_review_argv` once the context is known,
and `_held_scopes` then reads the `--self` need, so it holds target+checkout.
`review <pr>` stays TARGET and takes the checkout later through `lock_checkout`.

`--self --post` / `--summary` / `--repair` (no `--fix`) stay REVIEW_MODE_NEED —
REMOTE, no fetch, TARGET only. Under `pr` those flags are handler modes that
publish a review already on disk. On the `review` binary `--post` means publish;
without `--fix` there is no tree write, and a run that later switches trees
takes the checkout then through `lock_checkout`.

`--self --track` is REVIEW_SELF_TRACK_NEED — LOCAL, no fetch, TARGET only.
`--post` beside it is the publishing gate, not the post mode.

The table is pinned against the registry by `tests/pr_cli_dispatch_test.py`,
and `bin/local/validate-run-locks` refuses a lock taken anywhere this module
and its short allowlist do not account for.

### cli/mcp_tools.py

One MCP tool per dispatcher subcommand, built from each subcommand's own parser.

A dispatcher offered as a single tool whose only input is a ``command`` enum
tells a client nothing about the flags behind it: `pr comments --triage` had no
schema saying `--triage` exists. Here each subcommand becomes a tool named
``<prog>_<command>`` (`pr_status`, `pr_comments`), carrying the flags its own
parser declares. Nothing is written down twice: a flag added to a delegate
reaches its tool with no edit to the dispatcher or to a registry file, and
`add_argument(..., tool=False)` is how a flag stays out of the schema while it
stays in ``--help``.

A subcommand is a tool unless the registry says it is Bash-only
(``commands: [{name, mcp: false, description}]``, the description being why).
That is opt-out on purpose, so a new subcommand needs no registry edit. The
ones left out run agents for minutes, and an MCP call has no streaming, no
partial output and no cancellation.

``repo_dir`` is required on every generated tool. The server's working
directory is fixed when the client spawns it, so a user who switches worktrees
mid-session would otherwise get a tool that silently acts on the previous one.

No ``output_schema`` is declared. A declared one makes the server treat a call
that prints no JSON object as a contract breach, and most subcommands print
prose unless asked for ``--schema-version``.

### cli/needs.py

What a `pr` subcommand needs of dispatch before its handler runs.

`Need` is the declaration; `review_need` is the one resolver that reads a mode
flag off an argv. `ticket_class` is derived from that Need plus whether the
argv runs an agent or a hook-on git-push — it does not live on `CommandSpec`.
This module does not import `cli.review_modes`; the modes mapping is an
argument, which is also what lets a test declare a table of its own.

### cli/otto_log.py

Query trail files and AI usage across otto-workbench scripts.

Trails are discovered from one root — `workbench_paths.trail_dir()`, monthly
files under the state root. The `stats` subcommand reads the global AI usage
ledger instead — a separate, monthly-rotated store that every AI call appends to.

One user command spans several processes, each with its own `invocation` and all
sharing a `root` (see `core.trail`). `show` takes any of those IDs and renders
the whole command, labelling each event with the script that wrote it; `--only`
narrows it back to the single process named. `list` rows are whole commands for
the same reason, so `pr review` is one row rather than three.

A window selects *commands*, not events: a command whose first event predates the
window is listed whole when any part of it falls inside, because half a timeline
answers no question anyone asks of it.

### cli/otto_queue.py

`otto-queue`: run a command through this machine's queue, see what it holds, wait for or cancel an entry.

The library is `otto_queue`; this module is the parser, the output and the exit
codes. Flags, exit codes and examples are `CONTRACT` below. Admission is
`otto_queue.admission.QueuePolicy` under the machine-wide config (`batch.*`), never a
repo's, because the budget belongs to the machine. Jobs are admitted against
`workbench.slice`'s cgroup chain, or the worker's own chain when no slice is
usable; tickets against their caller's. `worker` and `job-exec` are run by the
supervisor and the worker, not by hand.

### cli/owners_check.py

``owners-check`` — the owner boundary, as both agent guards and git hooks reach it.

    owners-check --cwd DIR -- COMMAND
    owners-check --configured
    owners-check --classify -- COMMAND
    owners-check --message-file FILE --cwd DIR
    owners-check --text FILE --cwd DIR
    owners-check --push REMOTE URL --cwd DIR

The first form is what ``claude-bash-guard`` and Pi's ``upstream-guard`` run
once their pre-filter says a command might write to GitHub. Exit 0 allows;
exit 2 refuses, with the reason on stderr; anything else — a crash, a missing
``python3`` — is read by both guards as a check that could not run, and they
refuse. COMMAND is the whole command line as one argument; several arguments
are rejoined with their quoting.

The second form exits 0 when ``github.owners`` names at least one owner and 1
otherwise, with the reason on stderr. ``ai sync`` prints it as a notice.

The third form prints exactly one line on stdout — ``write`` when COMMAND
writes to GitHub or runs ``workbench-slack post|standup`` with ``--post``,
``thread-answer`` when it is a write that answers a review
thread around ``pr comments`` (a raw ``gh api`` reply or a hand resolve), ``read``
when it does not publish — and exits 0 for all three. The owner
boundary of the first form still concerns GitHub writes only. It never
reads config or cwd: both harnesses' subagent-publishing guards use it as the
one classifier so they do not keep a bash/TS copy of the write shapes. The
guards take a command as not publishing only on exit 0 with ``read``; any
other exit or output counts as a write, so a crash (which also exits 1) can
never read as an answer. An unparseable command is answered ``write``.

``--message-file`` checks a commit message (commit-msg hook). ``--push``
checks commits about to be pushed (pre-push hook), reading git's ref lines
from stdin. ``--text`` checks the text in FILE against the group of the
checkout at ``--cwd`` — what Pi's ``upstream-guard`` runs for the Linear write
tools, whose text goes to Linear rather than through a GitHub command. All
three exit 0 to allow, 2 to refuse, and 3 when the check could not run. A content refusal is lifted when the user set ``WORKBENCH_ALLOW_CROSS_REF=1``,
with a warning on stderr.

``WORKBENCH_ALLOW_UPSTREAM`` is not read here — see ``gh.owners``.

### cli/pi_sessions.py

``pi-sessions`` — list pi and Claude Code sessions, and act on live ones.

Usage:
  pi-sessions list [--since DAYS] [--all] [--json]
  pi-sessions show ID [--json]
  pi-sessions facts SESSION_FILE [--json]
  pi-sessions live --pid PID (--session-file FILE [--session-id ID] [--cwd DIR] | --clear)
  pi-sessions close ID

``list`` prints interactive sessions active in the last DAYS days (default 9) —
every pi session file, and every Claude Code transcript whose ``entrypoint`` is
``cli`` or omitted — plus older named and live ones (``pi_sessions.listing``);
``--all`` adds automated Claude transcripts (``entrypoint: sdk-cli``). ``--json``
prints ``{"schema": 1, "since_days", "now", "sessions": [row…]}``. ``show`` prints
one row. ``facts`` prints ``{"worktrees", "prs"}`` for one session file: its
worktrees (``pi_sessions.facts``) and its PRs — open PRs on each worktree's branch
from the cached ``pr board`` listing (``board.cache``, no GitHub call) merged with
those its ``pr`` / ``gh pr`` commands named. ``live`` records or clears a pi process's
live marker (``pi_sessions.live``); the session-brief Pi extension calls it, passing
``--session-id`` and ``--cwd`` because a new session file is not flushed until the
first message. ``close`` sends SIGTERM to the session's live pi or Claude Code; the
file stays.

Claude Code sessions (``pi_sessions.claude``) list beside pi's with ``harness: "claude"``
on the row and no brief; ``list`` and ``show`` read both, newest first, and ``close`` finds
the id in either. Claude's root is ``$CLAUDE_CONFIG_DIR`` else ``~/.claude``.

Exit codes: 0 done; 1 no such session, or not running here; 2 usage.

### cli/plans.py

``plans`` — the plans and specs in a repository's workspace, behind one command.

```
plans list | set | init | archive | sync | check [flags]
```

`plans <command> --help` prints that command's own flags. Each command is the module named
`cli.plans_<command>`: it keeps its own parser, exit codes and output, and this module only
picks the one the first argument names and hands it the rest. A command's module is imported
when it is chosen, so `plans check` — which the edit guards run on every write into a plan or
spec — does not pay for the other five.

- `list` reads the plans and specs and their frontmatter (`workspace.listing`).
- `set` moves the documents naming a branch to a status and PR (`workspace.update`).
- `init` gives documents written before the contract a frontmatter block.
- `archive` moves finished documents into `archive/` (`workspace.archive`).
- `sync` sets `shipped` and `in-progress` from what GitHub says about each document's branch
  (`workspace.sync`).
- `check` judges a document's frontmatter before it is written, for both write guards.

`core.workspace_docs` owns the frontmatter contract all six read. `reference_shape` assembles
the usage line and flag tables from each command's own parser, so a flag added to one reaches
the registry's rendering and `docs/tools.md` with no edit here.

Exit codes: 0 done; 2 no command or an unknown one; otherwise the chosen command's own.

### cli/plans_archive.py

``plans archive`` — move finished plans and specs into `archive/`.

```
plans archive [--apply] FILE...
plans archive [--apply] --finished [--repo-dir DIR | --all]
```

Moves each plan or spec FILE into the `archive/` directory under its kind (`plans/x.md` to
`plans/archive/x.md`). With `--finished` it takes every live `shipped` or `superseded` document in the
workspace of the repository `DIR` belongs to (default: the current directory) or, with `--all`, of every
repository registered on this machine. `workspace.archive` decides what may move: only a document whose
frontmatter meets the contract and whose status is `shipped`, `superseded` or `parked`. Anything else is
refused by name, and the rest still move.

Without `--apply` it is a dry run: one line per document says what would move, and nothing does. The move
is a rename, so frontmatter, bytes and modification time are unchanged; `plans list --archived`
shows the result. A live document that quotes a moved document's `<kind>/<name>` path is named on stderr,
since it now points at the old place.

Exit codes: 0 done (including nothing to do); 1 a document was refused; 2 usage error.

### cli/plans_check.py

``plans check`` — judge a plan or spec's filename and frontmatter before it is written.

```
plans check --workspace DIR --path FILE < content
```

Reads the content a Write is about to put at FILE from stdin. Every path inside `DIR` is
checked (`core.workspace_docs.in_workspace`): a `.md` directly inside `DIR/plans`, `DIR/specs`
or their `archive/` (`core.workspace_docs.kind_of`) must have a valid `<slug>.md` filename and
valid frontmatter; a path inside `DIR/prototypes` must be `<topic>/v<N>/<file>` and its content is not
judged (prototypes are plain web files); any other path inside `DIR` (PR bodies, comment
replies, scratch files) is refused and directed to `/tmp/workbench/`. Anything outside `DIR` is none of this command's
business and passes. Both write guards call it with the workspace `resolve-workspace` printed,
so neither restates the contract.

Exit codes:
  0  FILE is outside the workspace, or is a valid plan or spec
  4  refused: stderr names each problem and shows a valid block (or `/tmp/workbench/` for non-doc files)
  2  usage error (argparse's code); a guard must not read this as a refusal

### cli/plans_init.py

``plans init`` — give plans and specs written before the frontmatter contract their block.

```
plans init [--repo-dir DIR | --all] [--apply] [--quiet]
```

Finds every plan and spec in the workspace of the repository `DIR` belongs to (default: the current
directory) or, with `--all`, of every repository registered on this machine, that does not open with
a frontmatter block, lacks `created:`, or has a legacy filename, and upgrades it: a missing block is
prepended (`status` from the document's own `Status:` line when it says `draft`, `approved`, `accepted`,
`superseded` or `parked` — anything else, or no line, is `parked` — `branch: n/a`, `created`, and for a
plan the `spec` its `Spec:` line names when that spec exists); an existing block gets `created:` inserted
and a legacy filename is renamed. A document in `plans/archive/` or `specs/archive/` is included, and
there a `draft` or `approved` it claims for itself is `parked` instead: an archived document is not live
work. `workspace.legacy` decides the values and `workspace.init` writes them.

Without `--apply` it is a dry run: one line per document says what it would add and why, and nothing
is written. With `--apply` each original is first copied under
`<state>/workspace-backup/<repo>-<hash>/<UTC timestamp>/`, then replaced. `--quiet` prints only refusals
and one summary line, and nothing at all when there is nothing to do.

Exit codes: 0 done (including nothing to do); 1 a document was refused for its content; 2 usage error;
75 a document could not be read, backed up or written (a later run may get past it).

### cli/plans_list.py

``plans list`` — the plans and specs in repository workspaces, with their metadata.

```
plans list [--repo-dir DIR | --all] [--archived] [--json]
```

Lists every plan and spec directly in `<container>/workspace/{plans,specs}` for the repository
`DIR` belongs to (default: the current directory) or, with `--all`, for every repository
registered on this machine (`otto-workbench projects`). Finished documents moved into `archive/` are left out
unless `--archived` is given; a plan still finds a spec that has been archived. `workspace.listing` reads the files;
`core.workspace_docs` owns the frontmatter contract and what is derived from the body.

`--json` prints `{"schema": 1, "docs": [...], "errors": [...]}`. A doc is `repo`, `kind`
(`plan` | `spec`), `name`, `path`, `mtime`, `archived`, `date`, `title`, `tasks` (`done`, `total`),
`status`, `branch`, `spec`, `pr`, `prototypes` (the prototype topics, a list), `worktree` (the checkout on `branch`, or null), `spec_exists`
(plans), `linked_plans` (specs) and `problems`. A doc whose frontmatter is invalid lists with
its `problems` and null `status`/`branch`/`spec`/`pr` and an empty `prototypes`. Without `--json` it prints one line per doc.

Exit codes: 0 listed (possibly nothing, and possibly with `errors`); 2 usage error.

### cli/plans_set.py

``plans set`` — move the plans and specs that name a branch to a new status and PR.

```
plans set --branch BRANCH [--status STATUS] [--pr N] [--repo-dir DIR]
```

Finds every plan and spec in the workspace of the repository `DIR` belongs to (default: the
current directory) whose comma-separated frontmatter `branch` list includes `BRANCH`, and sets
its `status` and/or `pr`. On a multi-branch document, `--pr` is appended rather than replacing
the existing list. `workspace.update` does the rewriting and judges the result against
`core.workspace_docs`, the contract the write guards enforce, so an update the contract refuses
(`--status shipped` on a document with no `pr`) leaves that file as it was and prints why.

Prints one line per matching document (`updated`, `unchanged` or `refused`), or says that no
document names the branch. A repository with no workspace (an ordinary clone) has nothing to
update; that is said and is not an error.

Exit codes: 0 done (including no matching document); 1 a matching document was refused; 2 usage
error, including a sentinel `--branch` (`not-created`, `n/a`) and no `--status` or `--pr`.

### cli/plans_sync.py

``plans sync`` — move plans and specs to the status their pull requests settle.

```
plans sync [--repo-dir DIR | --all] [--apply] [--quiet] [--count]
```

For every live plan and spec whose status is `draft`, `approved` or `in-progress` and whose
`branch` names a real branch, asks GitHub for the pull requests on that branch (one REST call per
distinct branch) and writes only what the answer settles: `shipped` once the PR merged into the
default branch, `in-progress` while one is open, the `pr` number when none was recorded. Anything the
evidence does not settle — two PRs, a PR merged before the document existed, a PR merged into a
stacked parent, a recorded `pr` the branch does not have — is reported and left alone, and so is a
closed-unmerged branch: parking is a human call. `workspace.verdict` holds the decision table.

Without `--apply` it is a dry run: one line per document says what it would write. With `--apply`
each original is first copied under `<state>/workspace-backup/<repo>-<hash>/<UTC time>-<pid>/`, and
the file is re-read just before the replace, so an edit saved during the network call survives and a
document someone else already moved is left as they set it. A change, an ambiguity, a conflict or a
refusal is printed on stderr even under `--quiet`, which is where the maintenance log reads it.
`--count` prints `workspaces=W docs_updated=U docs_ambiguous=A docs_conflicts=C docs_failed=F` on
stdout, for the maintenance wrapper; a dry run counts what it would update.

Exit codes: 0 done, including documents reported as ambiguous, conflicting or invalid (they would
otherwise make the timer warn every cycle); 1 a lookup failed, a workspace could not be read, or a
write was refused; 2 usage error; 75 stopped early because GitHub or `gh` said the next call would
fail too (a throttle, no login, a timeout, a server error), so a later run may finish it.

### cli/postmortem_scan.py

Scan a Pi or Claude Code session transcript for friction signals.

```
postmortem-scan [-V|--version]
postmortem-scan [ID_OR_PATH] [--json] [--since-line N] [--max-chars N]
postmortem-scan [ID_OR_PATH] --slice START:END [--json] [--max-chars N]
```

### cli/pr.py

`pr`'s parser, its dispatcher, and the two commands that shape argv.

The entry point, and only the entry point. Every subcommand's work lives
below this layer: three in `cli.pr_commands`, seven behind a `CommandSpec`
handler the registry names. What is here is the two-pass global parse, the
usage text, the ordering of lock/resolve/register/lock/fetch, and the routing.

`cmd_review` and `cmd_comments` are here rather than in `cli.pr_commands`
because neither is a command in its own right: both shape argv ahead of a
delegate the registry already names — `--self` injection, mode routing — and
`cli.pr_commands` holds the three that `pr` genuinely performs itself.

`bin_dir` is a parameter, not something this module derives. Under
`WORKBENCH_AI_LIB_DIR` this file resolves inside the pinned checkout while
the entry point's own directory does not, so a path built from `__file__`
here would name a different tree's `ai/bin` than the shim the operator ran.
`ai/bin/pr` passes its own, matching `cli.review_modes` and
`review.publish.post`.

`main` returns an int and does not exit, like every other `cli.<name>.main`.
The shim does the `sys.exit`. `--tool-schema` is answered before anything
else, because `pr ci --tool-schema` still has to resolve the flag ahead of
dispatch, and a reader running `ai/bin/pr --tool-schema` directly should not
pay for a context resolution to get it. The MCP server no longer spawns this
binary to discover the tool; it imports `cli.schema.tool_schema` directly.

### cli/pr_batch.py

`pr batch` — rebase, CI and comments across my open PRs.

    pr batch plan   --checkout DIR …           which PRs need which steps (JSON)
    pr batch run    --checkout DIR … [opts]    start a run; NDJSON events on stdout
    pr batch watch  --once [--checkout DIR]    one poll; submit ready, page new holds
    pr batch cancel [RUN_ID] [--kill]          stop the run; a recorded cancel is final
    pr batch status [RUN_ID] [--full [--stages]] [--offline]   the run report (JSON)
    pr batch report [RUN_ID] [--offline] [--format json|md]         per-PR session commands

Omitting RUN_ID on cancel picks this checkout's newest unfinished covering run, else its newest covering, and refuses when none covers this repo or more than one unfinished run does. status/report fall back to the newest run on the machine and say so on stderr.

`run` submits ready jobs and returns: 0 when every still-needed step was submitted or already succeeded, 1 when something needed remains unsubmitted (`submit_ready`). AI is opt-in (`--with-ai`). Review is not in the thin orchestrator yet. Every step runs drafted. Nothing is pushed unless `--auto-publish ff`. --no-verify skips the pre-push hook on those publishes. `--continue ID` submits ready jobs on an existing run.

cancel stops the run's queue jobs; a recorded cancel is final.

### cli/pr_batch_common.py

Shared helpers for the `pr batch` CLI modules.

A leaf: imported by `cli.pr_batch`, `cli.pr_batch_requests`, and
`cli.pr_batch_views`. Imports none of them.

### cli/pr_batch_requests.py

`pr batch` cancel. Cancel stops queue jobs.

Moved out of `cli.pr_batch` so the dispatcher stays under the file-size cap.

### cli/pr_batch_session.py

Shared helpers for `pr target session` / `pr target note`.

`finding_arg` parses `--finding REASON:STEP`. `exec_recipe` starts a
session recipe's pi, replacing this process.

### cli/pr_batch_views.py

Read-only `pr batch` views: plan, status and report.

Moved out of `cli.pr_batch` so the dispatcher stays under the file-size cap.

### cli/pr_batch_watch.py

`pr batch watch` — one poll of open PRs, or the machine timer.

    pr batch watch --once [--checkout DIR]...
    pr batch watch --install [--checkout DIR]...
    pr batch watch --uninstall

### cli/pr_board.py

`pr board`: the PR board document as versioned JSON.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_commands.py

The three `pr` subcommands that used to be defined inside the binary.

`status`, `fix` and `gc` ran inside `ai/bin/pr`, which is not an importable
module, so `CommandSpec.handler` could not name them. They live here so the
field means one thing across every subcommand: a `"<module>:<attr>"` string
that importlib can resolve, or None.

`cmd_fix`'s three passes are in-process calls through `cli.dispatch`.
`create` has since moved to `cli.pr_create`, which owns its parser as well.

`cmd_review` and `cmd_comments` stay in `ai/bin/pr`. Both are argv shaping
ahead of a delegate the registry already names — `--self` injection, mode
routing — rather than commands in their own right, which is why the registry
points `review` and `comments` at the delegates themselves.

`pr fix` decides whether to run each pass by reading the same cached state
`pr status` prints (`_worth_running`). The review pass is skipped when only
declined, skipped or held findings remain. A cached "nothing to do" is honoured
only when the domain can say it was measured against the current HEAD —
`ReviewSummary.reviewed_through` for the review, the latest stored run's `headSha` for
CI. A verdict about another commit, or one that names no commit, re-runs the
pass and says why. Skipping a necessary pass is silent and permanent, so the
gate errs toward running whenever it cannot place the verdict. Each pass is
asked about the commit *its own child* will act on, and under `--pr` those
differ: `ctx.head_sha` is then the PR's remote head — right for CI, wrong for
the review, which `--self` runs against the worktree. Asking the review about
the remote head skips it after a clean review followed by unpushed commits.
The comment hint is not gated this way: it never spawns the comment pass, and
`CommentsSummary` records no commit, so a stale count costs a misleading line
rather than skipped work.

### cli/pr_create.py

`pr create`'s parser and handler.

The parser is argparse over the argv the shell already split (D12), so a
quoted title is one token because the shell said so — nothing re-parses a
string. It is also `pr`'s parser factory for create, which is what answers
`pr create --help` and `pr --tool-schema create`.

`--body-file` is read here rather than in `pr.create`: an unreadable file is
a usage error (exit 2, D11), and the orchestration only ever sees the body.
The target comes from `pr`'s global `--branch`/`--repo-dir`, already resolved
into the context — create declares no positional and no target flag.
`--skip-review` needs a non-empty reason; a blank value is a usage error
and never reaches `run_create`. The self-review gate is built here from
the resolved repo and branch so `pr.create` never imports the review
pipeline.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_describe.py

Revise a PR description against the repo's PR template.

Run after the branch stops moving — a description written before the fix passes
describes a PR that no longer exists. The pass is commit-aware: it records the
HEAD it described and whether the result was published, and a repeated run
against an unchanged, published branch is a no-op rather than another AI call,
which is what lets `pr fix` call it unconditionally at the end of every run.
A draft is not published, so the `--post` run after it goes ahead. `--force` ignores the recorded SHA; `--dry-run` prints
the revision instead of applying it.

The edit itself answers to the same publishing gate as every other GitHub write:
without `--post` the revised body is drafted to stderr and the PR is untouched.
`--dry-run` is the narrower request of the two — it prints the revision and
records nothing, where a draft records that the pass ran unpublished. `pr fix`
forwards `--post` to the description for this reason, and forwards nothing else.

The template is resolved by `core.pr_template`, which owns the candidate list
for every caller — this command, `pr create`, and the SessionStart context line.
It checks `pull_request_template.md`, in either case, in `.github/`, the repo
root, and `docs/`, and takes the first that exists. A repo with none of them
gets the built-in fallback (Summary / Changes / Testing only). A differently-named
template, and GitHub's `PULL_REQUEST_TEMPLATE/` directory form, are not detected.

`--title`, `--body`/`--body-file` and `--closes` are the hand overrides
`pr create` also takes. A hand body replaces the AI revision, after the
template check `pr create` applies; `--title` replaces the title (nothing
else changes it); `--closes` appends a closing line, under the `pr create`
contract (a tracker key only on Linear). Any of them runs whatever HEAD
says — explicit intent is never "already done" — though `--title` or
`--closes` alone, at a HEAD already published, skip the AI revision and
edit the current body. Closing references that the old
body carried are re-appended when a revision drops them. `--no-issue` is
accepted and does nothing. The range the AI reads is measured against the
PR's own base, fetched first. `--post` claims the publishing token before any
work (not under `--dry-run`, which publishes nothing), falling back to the
interactive `gh` login; `--closes` is checked ahead of it, so a
ref nothing can close is refused without a token lookup.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_explain.py

`pr explain`: plain-English Before / After PR summary as JSON.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_focus.py

`pr focus`: expand terse review-focus text with the deep model, as JSON.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_models.py

`pr models`: the models a phase can be set to, as versioned JSON.

Exit codes, remote writes and examples are `CONTRACT` below. The JSON shape
is `agent.model_choices`.

### cli/pr_push.py

Push HEAD to origin with a lease on the remote tip the caller planned from.

`--expect` is that tip. A fast-forward from any ancestor of it pushes under a
lease on what origin holds now. A moved origin is refused with no force advice.
Both `pr push` and `pr update --push-only` are lease-guarded pushes of HEAD — a
rewrite satisfies the lease the same way a fast-forward does, so `pr push` is
not "not a force push". Use `pr update --push-only` after an update; use
`pr push` for anything else. It records where the branch stands (`PushDomain`)
and records no rebase, so `pr status` does not describe a push as a rewrite.

Exit codes, remote writes and examples are `CONTRACT` below, rendered into
`pr push --help` and the docs.

### cli/pr_stack.py

`pr stack`: the repo's open PRs as a stack graph, as versioned JSON.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/pr_target.py

`pr target`: one PR target's session — what it waits on, how to open it, and verdicts in it.

    pr target report     the target's report: a one-entry sessions document (JSON)
    pr target session [--json] [--attach FILE ...]   open the target's pi session in its worktree
                         (--json prints how; --attach points the session at documents)
    pr target note PR --finding R:S --verdict V --reason TEXT   record a verdict in the target's history

The target is the branch `pr` resolves with git alone (the global `--repo-dir`
/ `--branch`). Nothing here asks GitHub, takes a lock, or writes outside the
target's history. What the report holds is `batch.target_report`.

### cli/pr_update.py

Catch a branch up with its base: choose rebase vs merge-main, then run it.

`--plan` prints the decision and mutates nothing. UNKNOWN PR lookup never
means "no PR" — that holds (exit 4). `--fix` opts into AI conflict
resolution; the bare invocation rebuilds generated-class conflicts and
aborts clean on hand-written ones.

### cli/pr_update_parser.py

Parser, contract, and next-state for `pr update`.

`cli.pr_update` owns `main` and the in-process dispatch; this module is the
flag surface and the `CommandContract` so the CLI file stays under the
line budget.

### cli/promote_scan.py

Scan memories and workbench artifacts for promotion evaluation.

Replaces Phase 1 of the `promote` skill (`ai/skills/promote`): Orient. Reads
every registered repo's memory plus the workbench checkout's rules, scripts,
hooks, and agents.

```
promote-scan [--home DIR] [--workbench DIR]
```

`--workbench` defaults to `$OTTO_WORKBENCH`, else the checkout this runs from.

### cli/prototype.py

``prototype`` — prototypes in a repository's workspace, behind one command.

```
prototype new | list | serve | gc [flags]
```

A prototype is a working version of a screen, flow or service, kept as plain web files at
`<workspace>/prototypes/<topic>/v<N>/` — the workspace `resolve-workspace` prints, outside every
checkout, so a prototype never reaches a pull request and can be deleted without touching a branch.
`prototype <command> --help` prints that command's flags.

- `new TOPIC` makes the next round: a copy of the last one, or an empty folder holding the
  `grounding.md` template for a topic's first round. It prints the path.
- `list` names every round, newest touch last.
- `serve TOPIC [vN]` shows a round: opened in a local browser, or — on a host with none — served
  on the host's tailnet address (`workspace.prototype_serve`). It refuses a round whose `grounding.md`
  does not say what the prototype copied from the product and what it proposes.
- `gc` deletes the prototypes whose work has landed (`cli.prototype_gc`). A dry run until `--apply`.

Exit codes: 0 done; 1 failed (no workspace, no such round); 2 usage error; 4 refused (a round with
no grounding); 69 no tailnet address to serve on.

### cli/prototype_gc.py

``prototype gc`` — delete prototype rounds whose work has landed.

```
prototype gc [--repo-dir DIR | --all] [--age DAYS] [--apply] [--quiet] [--count]
```

Reads every plan and spec in the workspace of the repository `DIR` belongs to (default: the current
directory) or, with `--all`, of every repository registered on this machine, and deletes a prototype
topic only when each document naming it in `prototypes:` is `shipped` or `superseded` and the topic has
sat untouched for a week (`workspace.prototype_sweep` has the full rules). A topic a live document names
is never deleted. A topic no document names is never deleted by default: once it has been untouched for
30 days it is named on stderr, so it can be linked from a plan or spec, or deleted with `--age`.

`--age DAYS` additionally deletes the rounds of unreferenced topics untouched for that long. A repository
with a plan or spec whose frontmatter cannot be read is skipped and named on stderr: that document may be
the one that names a topic as live.

Without `--apply` it is a dry run: one line per round says what would go, and nothing does. `--quiet` drops
the per-round lines; warnings and failures stay. `--count` prints
`repos=R removed=M stale_unreferenced=S skipped=K failed=F` on stdout, for the maintenance wrapper.

Exit codes: 0 done (including nothing to do); 1 a round could not be deleted; 2 usage error.

### cli/queue_gate.py

Admit locked `pr` subcommands through an otto-queue ticket before they run.

`gate` returns None to carry on in this process, or the ticket's exit status
when the command ran (or failed to get a slot) under the queue. Help, unqueued
commands, nested tickets whose parent already covers the requested class, and a
re-exec'd child with no entry of its own skip it.

`otto_queue.ticket` and `cli.otto_queue` are imported inside `gate` so
`pr --help` does not pay for them.

### cli/registry.py

Every `pr` subcommand, and the whole of what dispatch needs to know about it.

One spec per subcommand, and the spec is the whole declaration: the help line,
the backing script, the importable handler, what the invocation needs resolved
before that handler runs, and whether a bare token in its argv can name a
target. Four tables in `ai/bin/pr` said those things separately — `_COMMANDS`,
`_CUSTOM`, `_NO_TARGET_COMMANDS` and the mode table — and `_validate_needs`
was the only one of them with a check.

Written as a tuple and keyed afterwards, like `agent.registry`: a literal keyed
by hand spells every subcommand name twice and can drift between the two
spellings. **The tuple's order is the display order** — `pr --help`, the
subparsers and the MCP `command` enum all read it in sequence — so reordering
it is a user-visible change, not a cosmetic one.

`handler` is a `"<module>:<attr>"` string resolved by importlib at dispatch,
not a callable: an eager import would pull every delegate into `pr --help`.
Every spec names an importable function, resolved and called through
`core.publishing.call_entry_point` — by `cli.dispatch` for most of them, and
directly by `ai/bin/pr`'s `cmd_review`/`cmd_comments` and by
`cli.review_modes`'s `post`/`repair` for the rest.

`script` outlives the spawn it used to name. Nothing in `pr` runs it any
more — dispatch imports `handler` instead — but MCP still executes the shim
by path, so the field is the declaration of which `ai/bin` name that is. The
command/domain/phase join in `tests/cli_join_test.py` is what keeps it from
going stale now that no `pr` code path would notice if it did.

### cli/resolve_architecture.py

Locate a repository's architecture.md or compute its write path.

An ``architecture.md`` lives in one of two places, chosen by the user on first
run: committed in the working tree (``<worktree>/.agents/architecture.md``) or
private at the bare-repo container (``<container>/architecture.md``).

```
resolve-architecture [DIR]
resolve-architecture --target committed|private [DIR]
resolve-architecture --json [DIR]
```

Exit codes:
  0  resolved; path (or JSON with ``--json``) is on stdout
  1  DIR is not a directory, or the requested ``--target`` mode is unavailable
     (for example ``--target private`` in an ordinary clone with no container)
  2  no existing ``architecture.md`` found (default discovery mode), or usage
     error

### cli/retro_consume.py

Delete the local reviews a retro consumed, if the record answers to it.

Phase 4 of the retro skill. `retro-scan --consume` recorded which reviews it
read and stamped the record with its own scan ID; this presents that ID back
and deletes only what that scan claimed, and only where the review on disk is
still the one it read.

A record that names a different scan is refused rather than honoured: it
belongs to a retro that was never completed, or to a debug run, and the
reviews it lists are not this retro's to delete.

Usage:
  retro-consume --scan-id ID [--dry-run]

### cli/retro_scan.py

Scan PR review comments and cross-reference against coding rules.

Replaces Phase 1 of the retro skill (Orient).
Outputs a structured markdown report to stdout.

Usage:
  retro-scan [--home DIR] [--workbench DIR] [--since DURATION] [--consume]

### cli/reuse_mode_tracker.py

Reads hook JSON from stdin, checks if the prompt matches /reuse <level>,
writes the level into the workbench config, and emits context. Which key and
which file are ai/lib/config/workbench_config.py's to say; this only hands it a
value.

Usage (called by settings.json UserPromptSubmit hook):
  echo '{"prompt":"/reuse ultra"}' | reuse-mode-tracker

### cli/reuse_session_start.py

SessionStart hook entry point: the context lines `config.session_start`
derives, printed for Claude Code to read. Failure is left to the hook
command's `|| true` in settings.json (Decision F).

### cli/reuse_subagent_start.py

Emits the active reuse level so subagents inherit the parent session's mode.
Skips ceiling scan (too expensive for subagent startup).

Usage (called by settings.json SubagentStart hook):
  reuse-subagent-start

### cli/review_entry.py

Run the configured review agent on a PR with local worktree checkout and iterative review support.

The entry point, and only the entry point: the parser, the flag contradictions,
the signal handler, the run lock, and the choice of which flow to run. The
review itself is `review.run`'s.

Three things stay here rather than moving down a layer, each for its own reason.
The signal handler is process-level state, so it is installed only when this
module is the process — `install_signal_handler=False` for an in-process caller
that has already installed its own, since `signal.signal` overwrites without
chaining and nothing restores it. The run lock is claimed between resolving the
self-review target and switching the checkout to it — a resolver that did both
would take a process-lifetime lock from inside the library.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/review_modes.py

`pr review`'s mutually-exclusive mode flags, and what each one does.

The table and the handlers it names, in one importable module. They were
written inside `ai/bin/pr`, where `review`'s need — the one command declaration
an argv resolves rather than a constant — could not be stated anywhere a
library module could read it. `cli.registry` imports `need_for` from here for
exactly that reason.

`--post` and `--repair` call `review-post` and `review-rebuild` in this
process, through `core.publishing.call_entry_point` — the seam itself rather
than `cli.dispatch`, which wraps it. These two build their own argv and want
only the call, and reaching for the dispatcher would close a cycle:
`cli.registry` imports this module for the one need an argv resolves.

Both are direct `core.publishing.call_entry_point` calls. `--repair` does not
read the rebuild's stdout; the domain is synced from the file the rebuild
produced.

Handlers still take `bin_dir`. Nothing in this module spawns any more, but the
handlers share one signature and `summary` never needed it either; the parameter
is the mode-handler contract rather than a path any of them uses today.

### cli/review_orchestrate.py

Review orchestration for review.

Handles everything between "worktree is ready" and "the review directory holds
only its deliverable": PR metadata fetching, prompt template rendering, Claude
agent invocation, stream progress display, file grouping, review merging, the
static analysis section, and the optional fix pass.

Phase order is this script's alone, and so is the cleanup that order decides —
no phase cleans up after itself.

Called by the `review` entry point, which handles worktree lifecycle, archive
management, and interactive prompts.

Usage:
  review-orchestrate --pr NUMBER --review-file PATH \
    --repo-dir PATH [--target-dir PATH] [--session-log PATH] \
    [--prior-review PATH] [--issue URL] [--issue-context JSON] \
    [--focus=TEXT]...

### cli/review_positions.py

Validate review finding positions against a PR diff.

Checks that each finding's path:line falls within a diff hunk so GitHub
will accept the inline comment. Findings outside diff hunks are demoted
to file-level comments; findings for paths not in the diff are skipped.

Usage:
  validate-review-positions --diff DIFF_FILE --review FINDINGS_JSON
  gh api repos/.../pulls/N -H 'Accept: application/vnd.github.v3.diff' \
    | validate-review-positions --diff - --review findings.json

Exit codes:
  0  All findings valid (in diff hunks)
  1  Some findings demoted to file-level
  2  Some findings skipped (path not in diff)
  3  --review did not contain a JSON array

### cli/review_post.py

Post a review file to GitHub as a PR review.

Parses a markdown review file (produced by `review`), validates
finding positions against the PR diff, and creates a PENDING review via
the GitHub API using each finding's record ID. Pass --publish EVENT to
publish it instead of leaving a draft.

`--post` alone posts a draft (a PENDING review only you can see) and is
refused when the review needs more than one GitHub chunk, since GitHub holds
one draft per reviewer. `--post --publish E` posts the review already
published as E, and `--publish E` alone publishes the draft recorded in
`post.jsonl`. approve and request_changes are refused when the PR head moved
since the review was written; `--publish` alone is also refused when nothing
is pending or the draft is no longer pending on GitHub.

`--publish verdict` lets the verdict the posted body states choose E (declined findings
do not block Approve there): approve for
Approve, request_changes for Request changes, and a comment for Needs
discussion, for a review that states no verdict, and for a PR the reviewer
authored (GitHub refuses either call from a PR's author). The refusals above
apply to the event it chose.

Usage:
  review-post --pr NUMBER --review-file PATH
              [--severity M,S,N] [--dry-run] [--publish EVENT]

### cli/review_rebuild.py

Rebuild review.md from group finding files.

Reads group-N.json files from the review directory, merges findings,
post-processes them, and writes a new review.md. Used to recover from
synthesis agent formatting drift or corrupted review files.

### cli/review_threads.py

Fetch PR review threads, compute lifecycle states, and output status.

What is left here is what an entry point is: argument parsing, the flag
conflicts that have to be refused before anything runs, context resolution, the
run lock and the trail, and the dispatch that picks one of five phases.
`review.comment_threads.run_threads` is the one call every phase goes through;
that module is what knows which of `pr.triage`, `fix.comments`,
`pr.settlement`, `pr.thread_replies`, `review.closeout` to call and in what
order, and it owns the dashboard-to-stderr/JSON-to-stdout rendering and the
local state file this command used to manage directly.

Two axes, and they have to stay apart: `--triage`/`--fix`/`--finish`/`--reply`/
`--settle` choose the work; `--post` decides whether it leaves the machine.
`--settle` publishes nothing and refuses `--post` and every other phase flag
alongside it. `--track` / `--track-all` are not implied by `--finish`.

A comment `pr comments` has already read is dropped from triage decomposition
(`pr.owed_feedback.mark_seen`), keyed on the comment id *and*
`last_edited_at` — see `pr.comments` for how that stamp is fetched.

`main` returns rather than exits, as every module under `cli/` does; the shim at
`ai/bin/review-threads` owns the process exit. That now holds through the
phases too: `closeout.finish_deferred_work` reports a refused `--track` rather
than exiting from under this module. A contended run lock exits 75
(EX_TEMPFAIL) rather than 1 — retry once the holder finishes.

Exit codes, remote writes and examples are `CONTRACT` below.

### cli/rules_canary.py

Check that `--add-dir` still loads the operator's coding rules.

Usage:
  rules-canary [--json] [--floor N]

Runs one trivial prompt twice against the same planted fixture directory,
differing only in whether `--add-dir` is passed, and fails when the difference
in billed input tokens falls below the floor. Why the check is a difference of
two runs rather than one absolute reading is on `eval/rules_canary.py`.

Spends two real model calls — a few cents cold, near-free warm. It is not a
pull-request gate: it runs in the weekly Eval workflow, before the corpus run
that spends the real money.

Exit codes:
  0  the rules still arrive
  1  they do not — every agent is running without coding rules
  2  the canary could not measure (no CLI, no credentials, a run billing zero)

### cli/schema.py

What `pr` tells a machine consumer about itself.

Three related documents, all of them derived rather than written down twice:

* the **tool schema** an MCP client reads to know what `pr` accepts;
* the **schema contracts** — which invocations serve a versioned document
  rather than a human table;
* the **per-subcommand schema**, which is a delegate's own parser answering
  for itself.

That last one is the part D2 specified and nothing built. `pr --tool-schema`
answers for the whole command and has no `output_schema`, because one
subcommand prints a `PRState` document and the rest print prose — declaring
one schema for every invocation made the MCP server reject the ones that
print no JSON object. So the honest per-command contract is the delegate's,
and `subcommand_schema` is how a consumer asks for it.

A consumer that wants the union asks `pr --tool-schema`; one that wants to
know what `pr ci` returns asks for that subcommand by name. Neither is a
second declaration: the enum comes from `cli.registry.COMMANDS`, the output
schema from the delegate's own `ToolParser`, and a subcommand that grows a
flag says so in both without anyone editing this module.

`SCRIPT` is the literal `"pr"` rather than anything derived from `__file__`.
This module is `schema.py`, and a tool name taken from its own filename would
advertise the wrong command.

### cli/slack_standup.py

Render the standup inventory as a Slack mrkdwn message.

`render` takes what `cli.standup.gather` returns and prints the standup skill's sections in
`BUCKETS` order, one line per PR: the title as a link, the diff size, then each non-empty
field of the row — `blockers`, `owed`, `approved_by`, `commented_by` — copied as the gatherer
wrote it. It lives in `cli`, not in the `slack` package, because the bucket names, their order
and the row fields belong to `cli.standup`.

The failing checks are already named in each row's `blockers` string, mixed unlabelled with
`conflicts`, `pending`, `behind` and `blocked`, in every open bucket (a draft's and an owed
PR's too). They are copied from there and never re-derived from `fail`: a second reading of
the same data would print every failing name twice, and would be a second owner of what
`cli.standup.format_blockers` decides.

### cli/standup.py

JSON inventory of the current user's PRs in one GitHub org.

Open PRs are classified into distinct buckets using the shared `pr` / `gh`
classifiers: `pr.owed_feedback.comments_need` for owed feedback
(`comments_needing_address`, or `approved_with_comments` once approved), `_CONFLICT_MERGEABLE` for merge conflicts
(`conflicts`), and `gh.run_reads.FAILURE_CONCLUSIONS` + `pr.ci_need.FAILED`
for CI failures (`ci_failures`, `conflicts_and_ci_failures`).
`mergeable == "UNKNOWN"` is neither a conflict nor a blocker.

### cli/wiki.py

Mechanical operations over a compiled knowledge base.

Usage:
  wiki init   [--vault|--in-repo|--wiki DIR] [--domain TEXT] [--audience TEXT] [DIR]
  wiki path   [--wiki DIR] [DIR]
  wiki status [--wiki DIR] [--json] [DIR]
  wiki lint   [--wiki DIR] [--json] [--signals] [DIR]
  wiki signals [--wiki DIR] [--json] [DIR]
  wiki sources [--wiki DIR] [--new] [--json] [DIR]
  wiki index  [--wiki DIR] [--check] [DIR]
  wiki ingest --stage SRC [--type T] [--title TEXT] [--meta KEY=VALUE] [--wiki DIR] [DIR]
  wiki archive SLUG [--force] [--wiki DIR] [DIR]

A knowledge base is a directory holding SCHEMA.md, an `articles/` tree of compiled
markdown, and a `raw/` tree of the immutable sources they were compiled from.
`_index.md`, `_sources.md`, and `_log.md` are the generated bookkeeping.

It lives in one of two places, and `init` asks which when a repo has not said.
In the repo, committed and shared with whoever clones it; or in this machine's
vault, private, outside every worktree, and one folder per repo. The vault is
found through `wiki.root` rather than by searching, so it reads the same from
every worktree of a repo and survives the worktree being removed.

This CLI owns only what is decidable without reading for meaning: link graphs,
word counts, file hashes, dates. Compiling a source into an article, answering a
question from the wiki, and judging whether two articles say the same thing are
the skill's work, not this script's. The division matters most for `sources`:
incremental compilation keys off the sha256 of each raw file, and asking a model
to produce that hash yields a plausible-looking fabrication, so the hash is
computed here or not at all.

Exit codes:
  0  success; for `lint` and `index --check`, also means no findings
  1  a finding was reported (lint findings, stale index), or the operation failed
  2  the knowledge base could not be located: no base found, or — from `init`
     alone — no location chosen to create one at. Both mean the same thing to a
     caller, that no base is resolvable here and a person has to say what to do.

### cli/wiki_contract.py

`wiki`'s CommandContract: flags by subcommand, exits, examples, local writes.

The parser and command bodies live in `cli.wiki`. This module is the promise
`--help` and the docs render, so `wiki.py` stays under the line budget.

### cli/wiki_placement.py

Where a repo's knowledge base lives, and where a new one should go.

Resolution consults an explicit `--wiki`, then the machine's vault, then the
in-tree walk. Placement is the other half of that question: `init` will not
guess between a committed base and a private one.

### cli/workbench_rules.py

`workbench-rules`: manage this machine's coding-rule layers.

Argument parsing, output and exit codes. Writes live in `core.workbench_rules`.
Flags, exit codes and examples are `CONTRACT` below.

### cli/workbench_slack.py

``workbench-slack`` — post messages to Slack from the workbench.

```
workbench-slack post --channel C0123 (--text TEXT | --file PATH) [--post]
workbench-slack standup [--org ORG] [--days N] --channel C0123 [--post]
```

`post` sends text you wrote. `standup` gathers your open and recently merged PRs in one org, as
`standup` does, renders them as Slack mrkdwn — failing checks named on each row — and sends that.
For example, `workbench-slack standup --channel C0123` prints the message, and the same command
with `--post` posts it.

`workbench-slack <command> --help` prints that command's own flags. Each command is the module
named `cli.workbench_slack_<command>`: it keeps its own parser, exit codes and output, and this
module only picks the one the first argument names and hands it the rest.

**Dry run by default.** Without `--post` a command prints the message it would send and makes no
request, so the preview is the same command with one flag fewer. `--post` sends.

**Setup.** Create a Slack app with the `chat:write` bot scope, install it to the workspace, invite
the bot to each channel it posts to, and put its bot token (`xoxb-…`) in `~/.env.local` as
`SLACK_BOT_TOKEN`. `--channel` takes a channel ID (`C0123…`), which Slack's channel details show.
The token is read from the environment only; it is never an argument, never printed and never
written to a log.

**Permission.** `workbench-slack` is held to a prompt in a Claude Code session by an `ask` rule, and
a dispatched subagent or one-shot session is refused a `--post` by the publish guards. An interactive
Pi session has no such gate, so the dry run is the only protection there.

**Nothing is retried.** A post makes one request. After `no_answer` (exit 1) the message may have
landed, so look at the channel before running it again.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Posted, or the dry run printed the message |
| 1 | `--post` with `SLACK_BOT_TOKEN` unset or empty; Slack refused the message (`rejected`); or the request went out and no readable answer came back (`no_answer`) |
| 2 | Bad arguments; an empty message; an unreadable `--file`; a message over Slack's length cap |
| 69 | Slack could not be reached or answered with a server error (`unreachable`, `server_error`); or, for `standup`, GitHub failed while gathering; nothing was posted |
| 75 | Slack rate-limited the request; stderr names its `Retry-After`; nothing was posted |

### cli/workbench_slack_post.py

``workbench-slack post`` — post a message to a Slack channel.

```
workbench-slack post --channel C0123 (--text TEXT | --file PATH) [--post]
```

The text is sent as written: the caller owns its `mrkdwn`. Without `--post` it prints the
text and makes no request. With `--post` it reads `SLACK_BOT_TOKEN` and makes one request.
A message over Slack's length cap is refused rather than split. See `cli.workbench_slack`
for setup and the exit table.

### cli/workbench_slack_standup.py

``workbench-slack standup`` — post the standup inventory of your PRs to a Slack channel.

```
workbench-slack standup [--org ORG] [--days N] --channel C0123 [--post]
```

Gathers what `standup` gathers (`cli.standup.gather`: your open PRs in one org, bucketed, plus
what merged in the last `--days`), renders it as Slack mrkdwn (`cli.slack_standup`), and prints
it, or with `--post` posts it. The default org is the owner of the current directory's repo.
A GitHub failure while gathering stops the command before anything is rendered, printed or
posted: a partial inventory is never sent as a complete one. See `cli.workbench_slack` for
setup and the exit table; this command adds exit 69 for that GitHub failure.

### cli/workbench_statusline.py

Claude Code's status line: the reuse level when it differs from the
default, then the PR segment. A broken `pr` package blanks the PR segment
and leaves the reuse segment. The help text is the shim's docstring, printed
before `ai/lib` is loaded.
