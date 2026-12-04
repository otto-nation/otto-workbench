"""Tests for the three renderings of the workbench config surface.

``workbench_config_report`` is the one module of the three that only reads: the
JSON Schema an editor validates against, the key table the docs print, and the
resolved status ``otto-workbench config status`` reports. Nothing here writes a
file or decides whether a key may be written, so unlike the config itself —
where nearly every assertion is "write it, then load it back" and the writes are
tested alongside it — these stand on their own.

What they are guarding is that all three renderings walk ``WorkbenchConfig``
rather than listing its keys a second time. A second listing is not wrong on the
day it is written; it is wrong on the day a field is renamed, in whichever of
the three nobody remembered.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import config.workbench_config
import config.workbench_config_report


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """A sandboxed config root plus an empty project directory."""
    config_root = tmp_path / "config"
    config_root.mkdir()
    monkeypatch.setenv("WORKBENCH_CONFIG_DIR", str(config_root))
    project = tmp_path / "project"
    project.mkdir()
    return config_root, project


def _write(path: Path, text: str) -> None:
    path.write_text(text.lstrip("\n"))


def _row(status: config.workbench_config_report.ConfigStatus, key: str) -> config.workbench_config_report.ResolvedKey:
    return next(row for row in status.keys if row.key == key)


# ── Status ──────────────────────────────────────────────────────────────────


def test_scopes_are_reported_highest_precedence_first(roots):
    config_root, project = roots
    status = config.workbench_config_report.config_status(project)
    assert [s.name for s in status.scopes] == [config.workbench_config.PROJECT_SCOPE, config.workbench_config.GLOBAL_SCOPE]
    assert [s.path for s in status.scopes] == [
        project / config.workbench_config.PROJECT_CONFIG_NAME, config_root / config.workbench_config.CONFIG_NAME,
    ]


def test_the_merge_and_the_report_read_the_same_files(roots):
    """`config_scopes` is the one owner, so neither can gain a file alone."""
    _, project = roots
    reported = [s.path for s in config.workbench_config_report.config_status(project).scopes]
    assert sorted(reported) == sorted(s.path for s in config.workbench_config.config_scopes(project))


def test_a_scope_with_no_file_is_reported_as_absent(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  level: ultra\n")
    status = config.workbench_config_report.config_status(project)
    by_name = {s.name: s for s in status.scopes}
    assert by_name[config.workbench_config.GLOBAL_SCOPE].exists
    assert not by_name[config.workbench_config.PROJECT_SCOPE].exists


def test_outside_a_repo_there_is_only_the_global_scope(roots):
    status = config.workbench_config_report.config_status()
    assert [s.name for s in status.scopes] == [config.workbench_config.GLOBAL_SCOPE]


def test_a_value_names_the_file_that_supplied_it(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  level: ultra\n")
    _write(project / ".workbench.yml", "issues:\n  provider: github\n")
    status = config.workbench_config_report.config_status(project)
    assert _row(status, "reuse.level").scope.name == config.workbench_config.GLOBAL_SCOPE
    assert _row(status, "issues.provider").scope.name == config.workbench_config.PROJECT_SCOPE


def test_an_overridden_value_names_the_file_that_won(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  level: ultra\n")
    _write(project / ".workbench.yml", "reuse:\n  level: lite\n")
    row = _row(config.workbench_config_report.config_status(project), "reuse.level")
    assert row.value == "lite"
    assert row.scope.name == config.workbench_config.PROJECT_SCOPE


def test_a_key_no_file_sets_is_reported_as_a_default(roots):
    _, project = roots
    row = _row(config.workbench_config_report.config_status(project), "reuse.default")
    assert row.value == "full"
    assert row.is_default


def test_a_phase_override_is_reported_under_its_own_key(roots):
    config_root, project = roots
    _write(config_root / "config.yml", """
agent:
  phases:
    scout:
      model: haiku
""")
    row = _row(config.workbench_config_report.config_status(project), "agent.phases.scout.model")
    assert row.value == "haiku"
    assert row.scope.name == config.workbench_config.GLOBAL_SCOPE


def test_a_phase_nobody_overrode_is_not_reported(roots):
    """Every phase would bury the ones a file actually names."""
    _, project = roots
    keys = [row.key for row in config.workbench_config_report.config_status(project).keys]
    assert not [key for key in keys if key.startswith("agent.phases.")]


def test_the_reported_keys_are_the_documented_keys(roots):
    """One walk over `WorkbenchConfig`, not a second listing of its keys.

    The docs table and the report both derive from the dataclass, so a renamed
    field moves in both at once. The placeholder rows are dropped because the
    report expands those over the entries a file actually holds.
    """
    _, project = roots
    documented = [key for key, _, _ in config.workbench_config_report._reference_rows(config.workbench_config.WorkbenchConfig)
                  if "<" not in key]
    assert [row.key for row in config.workbench_config_report.config_status(project).keys] == documented


def test_a_key_the_surface_does_not_have_is_reported_as_a_stray(roots):
    """The incident this command exists for: the right value, the wrong key."""
    config_root, project = roots
    _write(config_root / "config.yml", "review:\n  issue_tracker:\n    provider: github\n")
    status = config.workbench_config_report.config_status(project)
    assert [(s.key, s.scope.name) for s in status.strays] == [
        ("review.issue_tracker.provider", config.workbench_config.GLOBAL_SCOPE),
    ]
    assert _row(status, "issues.provider").is_default


def test_a_stray_key_does_not_make_the_report_a_failure(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  levl: ultra\n")
    assert config.workbench_config_report.config_status(project).ok


def test_an_unreadable_scope_is_a_problem_and_the_rest_still_reports(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  level: ultra\n")
    _write(project / ".workbench.yml", "reuse: [unclosed\n")
    status = config.workbench_config_report.config_status(project)
    assert not status.ok
    assert str(project / ".workbench.yml") in status.problems[0]
    assert _row(status, "reuse.level").value == "ultra"


def test_a_rejected_value_names_the_one_file_holding_it(roots):
    """The merged failure names every file that exists; this names the culprit."""
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  level: ultra\n")
    _write(project / ".workbench.yml", "reuse:\n  level: sideways\n")
    status = config.workbench_config_report.config_status(project)
    assert not status.ok
    assert status.problems == [
        f"{project / '.workbench.yml'}: 'sideways' is not a valid ReuseLevel",
    ]
    assert status.keys == []


def test_a_rejected_value_still_reports_the_scopes_and_the_strays(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  levl: ultra\n  level: sideways\n")
    status = config.workbench_config_report.config_status(project)
    assert [s.name for s in status.scopes] == [config.workbench_config.PROJECT_SCOPE, config.workbench_config.GLOBAL_SCOPE]
    assert [s.key for s in status.strays] == ["reuse.levl"]


# ── Values the loader dropped ───────────────────────────────────────────────
#
# A key the surface reads, holding a value the field cannot be built from.
# `serde` restores what it can and omits what it cannot, so this is the same
# silent loss a stray key causes, one level down — and the report has to catch
# it for the same reason.

# The same key spelled twice: as the boolean the field holds, and as the quoted
# string it does not. The pair is what every test in this section contrasts.
QUOTED_BOOL = 'github:\n  ssh_over_443: "true"\n'
REAL_BOOL = "github:\n  ssh_over_443: true\n"


def test_a_value_the_field_cannot_hold_is_reported_as_dropped(roots):
    config_root, project = roots
    _write(config_root / "config.yml", QUOTED_BOOL)
    status = config.workbench_config_report.config_status(project)
    assert [(d.key, d.held, d.read) for d in status.dropped] == [
        (config.workbench_config.GITHUB_SSH_443_KEY, "true", "false"),
    ]
    assert status.dropped[0].scope.path == config_root / config.workbench_config.CONFIG_NAME


def test_a_value_the_field_does_hold_is_not_reported(roots):
    config_root, project = roots
    _write(config_root / "config.yml", REAL_BOOL)
    assert config.workbench_config_report.config_status(project).dropped == []


def test_a_value_the_loader_restores_is_not_a_dropped_one(roots):
    """`serde` recovers a string field from a number, so nothing was lost.

    The report derives this from the loader rather than from a type table of
    its own, which is the only way the two can agree about what survived.
    """
    config_root, project = roots
    _write(config_root / "config.yml", "issues:\n  team: 42\n")
    status = config.workbench_config_report.config_status(project)
    assert status.dropped == []
    assert _row(status, "issues.team").value == "42"


def test_a_dropped_value_is_reported_against_the_file_that_won(roots):
    """A value a higher scope overrode is not the one the reader has to fix."""
    config_root, project = roots
    _write(config_root / "config.yml", QUOTED_BOOL)
    _write(project / ".workbench.yml", REAL_BOOL)
    assert config.workbench_config_report.config_status(project).dropped == []


def test_a_dropped_value_does_not_make_the_report_a_failure(roots):
    """Same cost as a stray key, and reported the same way: one value, not the scope."""
    config_root, project = roots
    _write(config_root / "config.yml", QUOTED_BOOL)
    assert config.workbench_config_report.config_status(project).ok


def test_a_stray_key_is_not_also_reported_as_a_dropped_value(roots):
    """The two are disjoint by construction — a stray has no resolved row."""
    config_root, project = roots
    _write(config_root / "config.yml", "reuse:\n  levl: ultra\n")
    status = config.workbench_config_report.config_status(project)
    assert [s.key for s in status.strays] == ["reuse.levl"]
    assert status.dropped == []


def test_render_value_writes_what_a_config_file_would_hold():
    assert config.workbench_config_report.render_value(True) == "true"
    assert config.workbench_config_report.render_value(config.workbench_config.ReuseLevel.FULL) == "full"
    assert config.workbench_config_report.render_value(None) == "—"
    assert config.workbench_config_report.render_value("") == "—"
    assert config.workbench_config_report.render_value(["follow-up"]) == "[follow-up]"


def test_a_mutable_default_is_reported_rather_than_read_as_none():
    """`default_factory` leaves `default` MISSING, which read as no default at all."""
    rows = dict((key, default) for key, _, default in
                config.workbench_config_report._reference_rows(config.workbench_config.IssuesConfig))
    assert rows["labels"] == f"`[{config.workbench_config.FOLLOW_UP_LABEL}]`"


def test_a_list_key_names_what_it_holds():
    """A list key names its element type — `any` told the reader nothing."""
    assert config.workbench_config_report._values_column(list[str]) == "list of string"


def test_a_map_key_names_its_key_and_value_types():
    """``github.owners`` is a map of group to owners — `any` told the reader nothing."""
    assert (config.workbench_config_report._values_column(dict[str, list[str]])
            == "map of string to list of string")


# ── Schema ──────────────────────────────────────────────────────────────────


def test_committed_schema_matches_the_generator():
    """The committed schema is generated, so drift is a test failure.

    CLAUDE.md requires a cross-validation test wherever the same defaults
    appear in two formats. This is that test: renaming a field or adding a
    Phase member fails here until `bin/local/generate-config-schema` is re-run.
    """
    committed = json.loads((REPO_ROOT / config.workbench_config.SCHEMA_PATH).read_text())
    assert committed == json.loads(config.workbench_config_report.schema_json())


def test_composed_docs_carry_the_generated_reference():
    """The key table in the docs is generated from the same dataclass.

    `bin/local/validate-docs-composed` is what fails on a stale artifact; this
    fails on a directive that stopped asking for the block at all, which the
    freshness check cannot see — a doc with no directive is consistent with its
    source and simply has no key reference in it.
    """
    text = (REPO_ROOT / config.workbench_config_report.DOCS_PATH).read_text()
    assert config.workbench_config_report.docs_reference() in text


def test_the_module_header_asks_for_the_reference_block():
    """`lib/config.sh` is where the directive that pulls the block in lives.

    The block name is a string in two files — the directive and `BLOCKS` in the
    generator — so a rename that misses one leaves the composer failing on an
    unknown block. Naming it here means the pair is checked without composing.
    """
    header = (REPO_ROOT / "lib" / "config.sh").read_text()
    assert f"<!-- include: {config.workbench_config_report.GENERATOR_PATH} --emit config-reference -->" in header


def test_every_written_key_resolves_to_a_field():
    """A dotted key nothing answers to writes a field `serde` then drops.

    `set_value` does not check its argument, so the constants naming the keys
    other modules write are checked here instead — against the same walk the
    docs table is built from, so a renamed field fails rather than silently
    stranding the value it used to hold.
    """
    keys = {key for key, _, _ in config.workbench_config_report._reference_rows(config.workbench_config.WorkbenchConfig)}
    assert config.workbench_config.REUSE_LEVEL_KEY in keys
    assert config.workbench_config.REUSE_DEFAULT_KEY in keys
    assert config.workbench_config.ISSUE_PROVIDER_KEY in keys
    assert config.workbench_config.ISSUE_TEAM_KEY in keys
    assert config.workbench_config.ISSUE_LABELS_KEY in keys
    assert config.workbench_config.GITHUB_SSH_443_KEY in keys
    assert config.workbench_config.WIKI_ROOT_KEY in keys
    assert config.workbench_config.FIX_VERIFY_COMMAND_KEY in keys
    assert config.workbench_config.FIX_VERIFY_TIMEOUT_KEY in keys
    assert config.workbench_config.FIX_VERIFY_PROGRESS_INTERVAL_KEY in keys
    assert config.workbench_config.FIX_PLAN_STAGE_KEY in keys
    assert config.workbench_config.REVIEW_ONCE_EXCEPT_KEY in keys


def test_the_generator_banner_names_a_script_that_exists():
    """The schema tells the reader to run `GENERATOR_PATH`, and so does the doc.

    The generator itself compares the constant against its own location, so a
    move it did not follow fails there — but only for someone who runs it. This
    fails for everyone, which is what a banner pointing at nothing deserves.
    The docs half is the `--emit` directive, checked above.
    """
    generator = REPO_ROOT / config.workbench_config_report.GENERATOR_PATH
    assert generator.is_file() and os.access(generator, os.X_OK)
    assert config.workbench_config_report.GENERATOR_PATH in json.loads(config.workbench_config_report.schema_json())["description"]


def test_the_docs_link_to_the_schema_resolves_from_the_docs_directory():
    """The block links to a repo-root file from a doc that is not at the root.

    The `../` depth is derived from `DOCS_PATH`, so moving the doc keeps the
    link pointing at the schema instead of quietly pointing above the repo.
    """
    docs_dir = (REPO_ROOT / config.workbench_config_report.DOCS_PATH).parent
    link = f"({config.workbench_config_report._DOCS_TO_ROOT}{config.workbench_config.SCHEMA_PATH})"
    assert link in config.workbench_config_report.docs_reference()
    assert (docs_dir / f"{config.workbench_config_report._DOCS_TO_ROOT}{config.workbench_config.SCHEMA_PATH}").resolve().is_file()


def _restriction_paragraphs() -> list[str]:
    lines = config.workbench_config_report._scope_restriction_lines()
    return [line for line in lines if line]


def test_keys_sharing_one_rule_are_named_in_one_paragraph():
    maintenance_keys = [k for k in config.workbench_config.scope_rules() if k.startswith("maintenance.")]
    assert len(maintenance_keys) > 1
    paragraphs = [p for p in _restriction_paragraphs() if "maintenance." in p]
    assert len(paragraphs) == 1
    assert all(f"`{key}`" in paragraphs[0] for key in maintenance_keys)
    reason = config.workbench_config.scope_rules()[maintenance_keys[0]].reason
    assert paragraphs[0].count(reason) == 1


def test_a_key_with_its_own_rule_keeps_its_own_paragraph_in_the_old_form():
    rule = config.workbench_config.scope_rules()["github.owners"]
    expected = f"`github.owners` may only be written at {', '.join(sorted(rule.allowed))} scope: {rule.reason}."
    assert expected in _restriction_paragraphs()


def test_two_keys_sharing_a_rule_read_as_a_and_b(monkeypatch):
    shared = config.workbench_config.ScopeRule(frozenset({"global"}), "one reason")
    monkeypatch.setattr(
        config.workbench_config_report,
        "scope_rules",
        lambda: {"b.key": shared, "a.key": shared},
    )
    assert _restriction_paragraphs() == ["`a.key` and `b.key` may only be written at global scope: one reason."]
