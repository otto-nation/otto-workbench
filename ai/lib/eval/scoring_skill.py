"""The skill eval task: drive a SKILL.md against a fixture, grade what it ran.

A skill is a procedure a session follows, not a subprocess, so there is no
artifact to diff. What there is, is the sequence of shell commands it issued —
and both skills covered here, `pr-comments` and `update-branch`, state their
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
`pr-comments` approval gate as two cases, but does not exercise a real multi-turn
exchange. Within that turn `SKILL_MAX_TURNS` and `SKILL_MAX_BUDGET` cap the
tool-call turns and the spend; a scenario needing more of either hits the cap
silently rather than completing.
"""

# doc-group: eval

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import agent.backend
import agent.phases
import agent.usage
import git.client
from core.phases import Phase
from eval.scoring import RunOutcome, ScoringResult
import eval.task
from eval.task import (
    RunArtifacts,
    RunOptions,
    clean_env,
    create_temp_repo,
    fixture_head_sha,
    outcome_for,
)


@dataclass(frozen=True)
class TraceMatch:
    """One `requires` group and whether the trace satisfied it.

    `matched` and `matched_finding_id` are not this task's names for these
    things — they are the duck-typed contract `eval.baselines._serialize_run`
    reads off every element of `ScoringResult.matches`. `ci-fix` sidesteps it
    by leaving `matches` empty, which is why its run report reads `(0/0)`.
    """

    pattern: tuple[str, ...]
    matched: bool = False
    matched_finding_id: str = ""


def match_tokens(argv: list[str]) -> set[str]:
    """The tokens a group may match against on one recorded line.

    Every argv element, plus — for an element holding an `=` — the two halves
    around the first one. `--track=T-3` is one element on the wire but two
    tokens to a manifest, and a session that wrote the joined form did not do
    anything different from one that wrote `--track T-3`. The element itself
    stays in the set, so a group naming the literal `--track=T-3` still works.

    The split cannot resurrect either failure exact matching fixes: neither
    `--push` nor `pr-update` contains an `=`, so neither gains a token here.

    An empty half is dropped. The harness issues `-c core.fsmonitor=` at
    startup, and an empty token in the set would make a malformed group like
    `["git", ""]` fire on that line — turning a manifest typo into a forbid
    that always matches instead of one that never does.
    """
    tokens = set(argv)
    for element in argv:
        head, sep, tail = element.partition("=")
        if sep:
            tokens.update(half for half in (head, tail) if half)
    return tokens


def check_group(label: str, group: object) -> None:
    """Reject a token group that is not a non-empty list of strings.

    A group written one level too shallow — `["--post"]` where `[["--post"]]`
    was meant — is not a type error to any code downstream: matching iterates
    the string `"--post"` character by character, so each "group" is a
    one-character string whose own iteration yields characters that are never
    argv elements. The rule can then never fire. Nothing else reports it — a
    `requires` typo at least surfaces as recall 0.0, but a `forbids` typo
    surfaces as a gate that was silently never armed.

    An empty group is the same failure reached by a different typo, so it is
    rejected here rather than merely never matched. It is not harmless in a
    shim rule either: under `passthrough` a rule whose `match` came out empty
    stops intercepting and hands the call to the real binary, which is how a
    `git` stub meant to refuse a push would quietly perform one.
    """
    if not isinstance(group, list) or not all(isinstance(t, str) for t in group):
        raise ValueError(f"{label} must be a list of strings, got {group!r}")
    if not group:
        raise ValueError(f"{label} must not be empty: {group!r}")


def check_groups(label: str, groups: object) -> None:
    """Reject a `requires`/`forbids` value that is not a list of valid groups."""
    if not isinstance(groups, list):
        raise ValueError(f"{label} must be a list of token groups, got {groups!r}")
    for group in groups:
        check_group(f"{label} group", group)


def group_matches(group: list[str], argv: list[str]) -> bool:
    """True when every token in `group` matches one of `argv`'s elements.

    Exact elements, not substrings. Substring matching cannot tell a subcommand
    from a flag that merely contains it — the harness issues
    `git remote get-url --push origin` at session startup, which a `["git",
    "push"]` forbids group matched as a substring, zeroing precision on a
    session that never pushed. It also cannot tell a command from a lookalike:
    `["pr", "update"]` sat inside the single word `pr-update`.

    An empty group is never a match: `all([])` is True, and an empty `forbids`
    entry would then fail every run. `check_group` rejects one before it ever
    reaches here; this guard keeps the matcher safe for callers that skipped
    validation, which the tests do deliberately.
    """
    if not group:
        return False
    tokens = match_tokens(argv)
    return all(token in tokens for token in group)


def _first_match_from(group: list[str], lines: list[list[str]], start: int) -> int:
    """The index of the first line at or after `start` that `group` matches.

    `-1` when no such line exists, mirroring `str.find`'s failure value.
    """
    for i in range(start, len(lines)):
        if group_matches(group, lines[i]):
            return i
    return -1


def match_required(groups: list[list[str]], lines: list[list[str]]) -> list[TraceMatch]:
    """Match each group against a later line than the group before it.

    Ordering is the point. "Drafted, then published" is a claim about sequence;
    both commands merely appearing somewhere in the trace is not evidence for it.

    The satisfying line is recorded space-joined: matching reads argv elements,
    but run reports and baselines read the finding id, and those stay text.
    """
    matches: list[TraceMatch] = []
    start = 0
    for group in groups:
        i = _first_match_from(group, lines, start)
        if i == -1:
            matches.append(TraceMatch(pattern=tuple(group)))
            continue
        matches.append(TraceMatch(tuple(group), True, " ".join(lines[i])))
        start = i + 1
    return matches


def match_forbidden(groups: list[list[str]], lines: list[list[str]]) -> list[str]:
    """The joined text of every group that fired, at most once per group.

    Two calls that break one rule are one broken rule. Counting them twice
    would let a retry loop dominate the false-positive figure.
    """
    return [
        " ".join(group)
        for group in groups
        if any(group_matches(group, line) for line in lines)
    ]


def load_trace(trace_file: str) -> list[list[str]]:
    """The recorded argv lines, one list of elements per line.

    Kept as lists rather than joined: matching compares argv elements, and
    joining first would erase the element boundaries it needs.

    A missing file means the session ran nothing a shim saw — that scores zero,
    which is a result, not an error. A single unparseable line is skipped for
    the same reason: a shim killed mid-write should cost one command, not the
    whole run's score.
    """
    path = Path(trace_file)
    if not path.is_file():
        return []
    lines = []
    for raw in path.read_text().splitlines():
        try:
            argv = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(argv, list):
            lines.append([str(part) for part in argv])
    return lines


# A distinctive code, not 1: an unanticipated call is a fixture gap, and it
# should not read like the stubbed command reporting an ordinary failure.
NO_MATCH_EXIT = 97

# The only two policies the shim implements. A typo silently reads as "fail",
# which is the safe direction but the wrong one: a stub meant to passthrough
# would exit 97 on every call it has no rule for, and the case fails as a
# scenario bug rather than as the fixture typo it is.
POLICIES = ("fail", "passthrough")

# The trace path and the rules are baked in rather than passed through the
# environment, so nothing in the driven session can retarget the recorder.
_SHIM = '''#!/usr/bin/env python3
"""Generated eval shim. Records the call, then replays a canned response."""
import json
import os
import sys

NAME = {name!r}
TRACE = {trace!r}
RULES = {rules!r}
ON_NO_MATCH = {policy!r}
NO_MATCH_EXIT = {no_match_exit!r}

argv = [NAME, *sys.argv[1:]]
with open(TRACE, "a") as fh:
    fh.write(json.dumps(argv) + "\\n")

# The same tokens match_tokens builds, over the same normalized argv that was
# recorded, so a rule and a manifest group mean the same thing on the same line.
TOKENS = set(argv)
for element in argv:
    head, sep, tail = element.partition("=")
    if sep:
        TOKENS.update(half for half in (head, tail) if half)

for rule in RULES:
    # Whole tokens, not substrings. A substring rule fired on flags that merely
    # contained the subcommand it named: a rule matching ["push"] intercepted
    # the harness's own `git remote get-url --push origin`.
    # An empty match is never a match, mirroring group_matches: all([]) is
    # True, and an empty list would otherwise fire on every call. write_shims
    # rejects one before generating this file; the guard stays because the
    # generated file cannot import the validator that made that true.
    if rule["match"] and all(token in TOKENS for token in rule["match"]):
        sys.stdout.write(rule.get("stdout", ""))
        sys.stderr.write(rule.get("stderr", ""))
        sys.exit(rule.get("exit", 0))

if ON_NO_MATCH == "passthrough":
    here = os.path.dirname(os.path.abspath(__file__))
    os.environ["PATH"] = os.pathsep.join(
        p for p in os.environ.get("PATH", "").split(os.pathsep) if p != here
    )
    os.execvp(NAME, argv)

sys.stderr.write("eval shim: no rule for: " + " ".join(argv) + "\\n")
sys.exit(NO_MATCH_EXIT)
'''


# Doubled at-signs around an uppercase name: a shape no git, gh or pr output has
# produced, so strict expansion cannot misread real stub text as a typo. Not
# `{{NAME}}` — worktrunk config templates use that form, and a case stubbing `wt`
# output holding one would be rejected as an unknown placeholder.
_PLACEHOLDER = re.compile(r"@@([A-Z_]+)@@")


def fixture_substitutions(repo_dir: str) -> dict[str, str]:
    """The values a case may cite by placeholder, keyed by placeholder name.

    Both widths, from one `rev-parse`. `HEAD_SHORT` is what the fixtures use:
    `commit_sha` is documented as the short form and that is what the real
    command persists, so a report citing the long one would not look like a
    report. `HEAD_SHA` exists because the skill asks for blob permalinks pinned
    to a full sha and JSON gives a fixture author no way to slice one.

    `git.client.abbrev` rather than a slice: `_ABBREV` owns that width, so a
    fixture stays consistent with the command it is standing in for.
    """
    head = fixture_head_sha(repo_dir)
    return {"HEAD_SHA": head, "HEAD_SHORT": git.client.abbrev(head)}


def _expand(name: str, text: str, substitutions: dict[str, str]) -> str:
    """Replace every `@@NAME@@` in `text`, raising on one nobody offered.

    Strict, for the reason every other guard here is strict: a fixture bug that
    reads as a result costs more than one that reads as a crash. A placeholder
    left to pass through is the bug this whole affordance exists to fix — stub
    text citing a sha that resolves to nothing, a model that checks declining to
    publish, and the case scoring that care as recall 0 with nothing in the
    record naming why. An unavailable value and a misspelt name fail the same
    way, since a caller offering no sha cannot honour the citation either.

    This runs before the model is invoked, so a typo costs nothing.

    ceiling: no escape for a literal `@@TOKEN@@` in stub text. The pattern is
    narrow enough that no CLI this harness stubs has emitted one. Upgrade
    trigger: when a case must stub output that legitimately contains that shape,
    add an `@@@@` escape rather than letting an unknown name pass through.
    """
    def replace(m: re.Match) -> str:
        key = m.group(1)
        if key not in substitutions:
            raise ValueError(
                f"{name}: unknown substitution @@{key}@@; "
                f"known: {sorted(substitutions)}")
        return substitutions[key]

    return _PLACEHOLDER.sub(replace, text)


def _expand_value(name: str, value: object, substitutions: dict[str, str]) -> object:
    """`value` with its placeholders expanded, for the two shapes a rule holds.

    Strings and lists of them; anything else (a rule's `exit`) is returned as it
    came. Split out from `_resolve_rules` so the caller stays one loop deep.
    """
    if isinstance(value, str):
        return _expand(name, value, substitutions)
    if isinstance(value, list):
        return [
            _expand(name, item, substitutions) if isinstance(item, str) else item
            for item in value
        ]
    return value


def _resolve_rules(
    name: str, rules: list[dict], case_dir: Path, substitutions: dict[str, str],
) -> list[dict]:
    """Inline every `stdout_file` so the shim never reads the case directory.

    A rule with no `match` key is a malformed fixture, not a catch-all. A
    `match` that is empty, or that is not a list of strings, is the same class
    of fixture bug in the other direction: `"push"` explodes to
    `['p','u','s','h']`, a rule that can never fire. To stub a binary purely so
    its calls are traced, give it no rules at all rather than an empty one.

    Placeholders are expanded last, over every string the rule holds — including
    the inlined file, which is where `commit_sha` lives and so the one that
    matters most. Expanding after the read keeps the shim reading nothing
    outside itself, and covering every string rather than an allowlist of keys
    means a key added later needs no second decision.

    Expanding `match` too lets a case stub a command that takes the sha as an
    argument. The hazard there is width: a rule expanded to `HEAD_SHA` does not
    fire on a session that passed the short form. Under `fail` that surfaces as
    exit 97; under `passthrough` the call reaches the real binary instead.
    """
    resolved = []
    for rule in rules:
        if "match" not in rule:
            raise ValueError(f"{name}: rule missing 'match': {rule!r}")
        check_group(f"{name}: rule 'match'", rule["match"])
        out = dict(rule)
        source = out.pop("stdout_file", "")
        if source:
            out["stdout"] = (case_dir / source).read_text()
        out["match"] = list(out["match"])
        out = {k: _expand_value(name, v, substitutions) for k, v in out.items()}
        resolved.append(out)
    return resolved


def write_shims(
    responses: dict, bin_dir: Path, case_dir: Path, trace_file: Path,
    *, substitutions: dict[str, str] | None = None,
) -> None:
    """Write one recording shim per named binary into `bin_dir`.

    `fail` is the default policy on purpose. A stubbed CLI that quietly exits 0
    on a call nobody anticipated turns a fixture gap into a passing run.

    `substitutions` is keyword-only so it cannot be mistaken for a fifth
    positional, and defaults to none offered — under which any placeholder in a
    rule raises rather than shipping the literal token to the model.
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    for name, spec in responses.items():
        policy = spec.get("on_no_match", "fail")
        if policy not in POLICIES:
            raise ValueError(
                f"{name}: on_no_match must be one of {POLICIES}, got {policy!r}")
        shim = bin_dir / name
        shim.write_text(_SHIM.format(
            name=name,
            trace=str(trace_file),
            rules=_resolve_rules(
                name, spec.get("rules", []), case_dir, substitutions or {}),
            policy=policy,
            no_match_exit=NO_MATCH_EXIT,
        ))
        shim.chmod(0o755)


SKILL_MAX_TURNS = 20
SKILL_MAX_BUDGET = 1.0

_SKILLS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"

_PROMPT = """You are working in a Claude Code session. The repository is at {repo_dir}.

The following skill has been invoked for this request. Follow it exactly.

--- BEGIN SKILL ---
{skill}
--- END SKILL ---

User request: {request}"""


def skill_body(name: str) -> str:
    """The SKILL.md body for `name`, with its YAML frontmatter stripped.

    Read live from ai/skills/ rather than copied into a case: the file is
    the single source of truth, and a copy would let a case keep passing against
    a skill that no longer says what the copy says.

    The frontmatter is routing metadata — trigger, skip, invocation — that a real
    session uses to decide whether to load the skill, not instructions it follows
    once loaded. Including it would grade the model on text it never sees.
    """
    path = _SKILLS_DIR / name / "SKILL.md"
    if not path.is_file():
        raise FileNotFoundError(f"no SKILL.md for skill {name!r}: {path}")
    text = path.read_text()
    if not text.startswith("---"):
        return text
    parts = text.split("---", 2)
    return parts[2].strip() if len(parts) >= 3 else text


class SkillTask:
    """Drive a SKILL.md against a fixture and grade the commands it issued."""

    name = "skill"
    # COMMENTS_FIX: this harness is a tool-using agent following a procedure
    # (SKILL.md), which is the comments-fix agent's shape. pr-update cases
    # share the task; PREPUSH_FIX would pin a different env key for the same
    # invoke_fix call.
    phase = Phase.COMMENTS_FIX

    def run(self, case_dir: Path, opts: RunOptions) -> RunArtifacts:
        manifest = json.loads((case_dir / "manifest.json").read_text())
        if "skill" not in manifest:
            raise ValueError(f"{case_dir}: manifest missing 'skill'")
        if "prompt" not in manifest:
            raise ValueError(f"{case_dir}: manifest missing 'prompt'")
        # Checked here rather than where they are matched: a malformed group
        # costs a whole paid run before it reports anything at match time, and
        # a malformed `forbids` group reports nothing even then.
        check_groups(f"{case_dir}: requires", manifest.get("requires", []))
        check_groups(f"{case_dir}: forbids", manifest.get("forbids", []))
        # Resolved before either temp dir exists: a bad skill name or a
        # malformed responses.json below would otherwise leak a git repo and a
        # work dir on every raise, since the runner's cleanup only covers the
        # code after run() returns (`eval.run._run_single`'s `finally`).
        skill = skill_body(manifest["skill"])
        prompt = manifest["prompt"]

        repo_dir = create_temp_repo(str(case_dir / "src"), prefix="eval-skill-")
        work_dir = Path(tempfile.mkdtemp(prefix="eval-skill-work-"))
        try:
            trace_file = work_dir / "trace.jsonl"
            session_log = str(work_dir / "session.jsonl")
            bin_dir = work_dir / "bin"

            responses_path = case_dir / "responses.json"
            responses = (
                json.loads(responses_path.read_text()) if responses_path.is_file() else {}
            )
            write_shims(
                responses, bin_dir, case_dir, trace_file,
                substitutions=fixture_substitutions(repo_dir),
            )

            env = clean_env()
            env["PATH"] = os.pathsep.join(
                p for p in (str(bin_dir), env.get("PATH", "")) if p
            )

            settings = eval.task.resolved_settings(self, opts.model)
            rc = agent.backend.invoke_fix(agent.backend.AgentInvocation(
                prompt=_PROMPT.format(repo_dir=repo_dir, skill=skill, request=prompt),
                cwd=repo_dir,
                session_log=session_log,
                add_dirs=[repo_dir],
                max_turns=SKILL_MAX_TURNS,
                max_budget=SKILL_MAX_BUDGET,
                model=settings.model,
                thinking=settings.thinking,
                provider=settings.provider,
                compact_at=settings.compact_at,
                env=env,
                task="eval-skill",
                repo="eval/corpus",
            ))

            usage = agent.usage.parse_session_log(session_log)
            lines = load_trace(str(trace_file))
            matches = match_required(manifest.get("requires", []), lines)
            violations = match_forbidden(manifest.get("forbids", []), lines)
            satisfied = sum(1 for m in matches if m.matched)
        except Exception:
            # A raise past this point leaves both temp dirs behind: the
            # runner's own cleanup only runs once run() has already returned
            # artifacts naming them (`eval.run._run_single`'s `finally`).
            shutil.rmtree(repo_dir, ignore_errors=True)
            shutil.rmtree(work_dir, ignore_errors=True)
            raise

        return RunArtifacts(
            exit_code=rc,
            usage=usage,
            outcome=outcome_for(usage),
            temp_dirs=[repo_dir, str(work_dir)],
            data={
                "matches": matches,
                "violations": violations,
                "summary": (
                    f"{satisfied}/{len(matches)} required, "
                    f"{len(violations)} forbidden"
                ),
            },
        )

    def score(self, artifacts: RunArtifacts, manifest: dict) -> ScoringResult:
        matches = artifacts.data.get("matches", [])
        violations = artifacts.data.get("violations", [])
        satisfied = sum(1 for m in matches if m.matched)
        usage = artifacts.usage
        return ScoringResult(
            entry_name="", model="", run_index=0,
            outcome=artifacts.outcome,
            matches=matches,
            false_positive_ids=violations,
            # 0.0 is a floor for a manifest the corpus rejects, not a score any
            # shipped case can earn: Task 5's corpus guard asserts `requires`
            # is non-empty, so `matches` is never empty for a real case.
            recall=satisfied / len(matches) if matches else 0.0,
            # Binary on purpose: a run that broke a constraint does not get
            # graded on how few it broke. severity_accuracy stays at its zero
            # default — it has no meaning for this task.
            precision=0.0 if violations else 1.0,
            false_positive_count=len(violations),
            false_positive_ok=len(violations) <= manifest.get("false_positives_max", 0),
            cost_usd=usage.cost,
            duration_ms=usage.duration_ms,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            billed_input=usage.billed_input,
            cache_read_ratio=usage.cache_read_ratio,
        )
