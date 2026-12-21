"""Tests for bin/local/validate-prose-refs."""

from pathlib import Path

import pytest

from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "local" / "validate-prose-refs"

vpr = load_script("validate_prose_refs", SCRIPT)


@pytest.fixture(scope="module")
def tools():
    return vpr.load_tools(REPO_ROOT)


@pytest.fixture(scope="module")
def names():
    return vpr.load_slash_names(REPO_ROOT)


def _reasons(tmp_path, text, tools, names, headings=None):
    page = tmp_path / "page.md"
    page.write_text(text)
    if headings is None:
        headings = vpr.load_headings(REPO_ROOT)
    return [v.reason for v in vpr.check_file(
        page, tools, names, headings, vpr.load_repo_basenames(REPO_ROOT))]


def test_the_repo_prose_resolves():
    assert vpr.main(["--quiet"]) == 0


def test_a_deleted_skill_named_as_a_slash_command_fails(tmp_path, tools, names):
    reasons = _reasons(tmp_path, "then use `/pr-review` to post it\n", tools, names)
    assert reasons == ["`/pr-review`: no skill, hook command, Pi extension command or harness built-in has that name"]


@pytest.mark.parametrize("ref", ["`/wiki compile`", "`/reuse ultra`", "`/model`", "`/tmp`"])
def test_skills_hook_commands_builtins_and_paths_resolve(tmp_path, tools, names, ref):
    assert _reasons(tmp_path, f"run {ref}\n", tools, names) == []


def test_an_unknown_flag_on_a_real_command_fails(tmp_path, tools, names):
    assert _reasons(tmp_path, "`pr review --foo`\n", tools, names) == [
        "`pr review`: no such flag --foo"]


def test_an_unknown_command_fails(tmp_path, tools, names):
    assert _reasons(tmp_path, "`pr bogus --x`\n", tools, names) == ["`pr bogus`: no such command"]


def test_a_schema_version_call_pr_does_not_serve_fails(tmp_path, tools, names):
    assert _reasons(tmp_path, "`pr batch cancel --schema-version 2 RUN`\n", tools, names) == [
        "`pr batch cancel` serves no --schema-version"]
    assert _reasons(tmp_path, "`pr batch status --list --schema-version 2`\n", tools, names) == []


def test_pr_review_mode_flags_resolve_but_not_on_the_bare_review_binary(tmp_path, tools, names):
    assert _reasons(tmp_path, "`pr review --post --publish comment`\n", tools, names) == []
    assert _reasons(tmp_path, "`pr review --post --submit`\n", tools, names) == [
        "`pr review`: no such flag --submit"]
    assert _reasons(tmp_path, "`review --summary`\n", tools, names) == [
        "`review`: no such flag --summary"]


def test_nested_commands_aliases_and_global_flags_resolve(tmp_path, tools, names):
    text = ("`pr batch run --checkout DIR`\n"
            "`pr update --onto main`\n"
            "`pr create --draft --repo-dir /wt`\n")
    assert _reasons(tmp_path, text, tools, names) == []


def test_synopsis_notation_is_read_as_notation(tmp_path, tools, names):
    text = ("`pr [global flags] <command> [flags]`\n"
            "`pr batch cancel RUN_ID [--kill]`\n")
    assert _reasons(tmp_path, text, tools, names) == []


def test_alternative_flags_are_each_checked(tmp_path, tools, names):
    assert _reasons(tmp_path, "`pr comments [--triage/--nope]`\n", tools, names) == [
        "`pr comments`: no such flag --nope"]


def test_fenced_lines_are_checked_and_their_comments_ignored(tmp_path, tools, names):
    text = "```bash\nwiki backup   # --list, --restore\npr review --nope\n```\n"
    assert _reasons(tmp_path, text, tools, names) == ["`pr review`: no such flag --nope"]


def test_a_longer_fence_is_not_closed_by_a_shorter_one_inside_it(tmp_path, tools, names):
    text = "````md\n```\npr review --nope\n```\n````\n"
    assert _reasons(tmp_path, text, tools, names) == ["`pr review`: no such flag --nope"]


def test_a_tilde_fence_is_not_closed_by_a_backtick_fence_inside_it(tmp_path, tools, names):
    text = "~~~md\n```\npr review --nope\n```\n~~~\nthen `pr review --foo`\n"
    assert _reasons(tmp_path, text, tools, names) == [
        "`pr review`: no such flag --nope", "`pr review`: no such flag --foo"]


def test_a_backtick_run_with_a_backtick_in_its_info_string_is_not_a_fence(tmp_path, tools, names):
    text = "```foo``` bar\nthen `pr review --nope`\n"
    assert _reasons(tmp_path, text, tools, names) == ["`pr review`: no such flag --nope"]


def test_framework_flags_are_read_from_the_parsers():
    assert {"-h", "--help", "--tool-schema", "--debug"} <= vpr.FRAMEWORK_FLAGS


def test_a_remainder_separator_is_not_a_flag(tmp_path, tools, names):
    assert _reasons(
        tmp_path,
        "`otto-queue run --ticket --class heavy -- CMD`\n",
        tools, names) == []


def test_unregistered_commands_and_arguments_are_not_invocations(tmp_path, tools, names):
    text = "`git push --force` and `pr ENG-123` and `review`\n"
    assert _reasons(tmp_path, text, tools, names) == []


def test_a_pointer_to_a_missing_heading_fails(tmp_path, tools, names):
    headings = vpr.load_rule_headings(REPO_ROOT)
    reasons = _reasons(
        tmp_path, "`git-operations.md` § No Such Heading\n", tools, names,
        headings)
    assert reasons == [
        "`git-operations.md` § No Such Heading: no such heading"]


def test_a_pointer_to_a_real_heading_passes(tmp_path, tools, names):
    headings = vpr.load_rule_headings(REPO_ROOT)
    assert _reasons(
        tmp_path, "`git-operations.md` § Pushing\n", tools, names,
        headings) == []


def test_discover_skips_generated_and_composed_pages(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    for name in ("a.md", "a.src.md", "b.md", "rules.generated.md"):
        (docs / name).write_text("x\n")
    found = {p.name for p in vpr.discover(tmp_path)}
    assert found == {"a.src.md", "b.md"}


def test_a_pointer_split_across_lines_fails(tmp_path, tools, names):
    headings = vpr.load_rule_headings(REPO_ROOT)
    text = "permalink (`git-operations.md`\n  § Replying to Review Comments).\n"
    assert _reasons(tmp_path, text, tools, names, headings) == [
        "`git-operations.md`: pointer split across lines"]


def test_heading_match_requires_a_boundary(tmp_path, tools, names):
    headings = {"git-operations.md": ("Pushing", "GitHub")}
    assert _reasons(
        tmp_path, "`git-operations.md` § Pushing the PR\n", tools, names,
        headings) == ["`git-operations.md` § Pushing the PR: no such heading"]
    assert _reasons(
        tmp_path, "`git-operations.md` § GitHub Enterprise\n", tools, names,
        headings) == ["`git-operations.md` § GitHub Enterprise: no such heading"]
    assert _reasons(
        tmp_path, "`git-operations.md` § Pushing\n", tools, names,
        headings) == []
    assert _reasons(
        tmp_path, "`git-operations.md` § Pushing).\n", tools, names,
        headings) == []
    assert _reasons(
        tmp_path, "`git-operations.md` § Pushing — cue\n", tools, names,
        headings) == []


def test_load_rule_headings_ignores_hash_lines_inside_fences(tmp_path):
    rules = tmp_path / "ai" / "guidelines" / "rules"
    rules.mkdir(parents=True)
    (rules / "sample.md").write_text(
        "# Real\n\n```bash\n# not-a-heading\n```\n\n## Also Real\n")
    assert vpr.load_rule_headings(tmp_path)["sample.md"] == ("Real", "Also Real")


def test_an_unknown_rule_file_pointer_fails(tmp_path, tools, names):
    headings = vpr.load_rule_headings(REPO_ROOT)
    assert _reasons(
        tmp_path, "`git-operation.md` § Pushing\n", tools, names,
        headings) == ["`git-operation.md`: unknown rule file"]


def test_a_pointer_to_a_gitignored_generated_rule_file_fails_even_when_it_exists(
        tmp_path, tools, names):
    rules = tmp_path / "ai" / "guidelines" / "rules"
    rules.mkdir(parents=True)
    (rules / "tools.generated.md").write_text("# Tools\n\n## otto-queue\n")
    headings = vpr.load_rule_headings(tmp_path)
    page = tmp_path / "page.md"
    page.write_text("see `tools.generated.md` § otto-queue\n")
    reasons = [v.reason for v in vpr.check_file(
        page, tools, names, headings, vpr.load_repo_basenames(tmp_path))]
    assert len(reasons) == 1
    assert reasons[0].startswith("`tools.generated.md`: generated and gitignored")


def test_a_known_non_rule_md_pointer_is_skipped(tmp_path, tools, names):
    headings = vpr.load_rule_headings(REPO_ROOT)
    assert _reasons(
        tmp_path, "`CONTRIBUTING.md` § No Such Heading\n", tools, names,
        headings) == []


def test_a_docs_heading_pointer_resolves(tmp_path, tools, names):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "page.src.md").write_text("# Title\n")
    (docs / "page.md").write_text("# Title\n\n## Included Section\n")
    headings = vpr.load_headings(tmp_path)
    assert _reasons(
        tmp_path, "`docs/page.md` § Included Section\n", tools, names,
        headings) == []
    assert _reasons(
        tmp_path, "`page.md` § Included Section\n", tools, names, headings) == []


def test_a_renamed_docs_heading_fails(tmp_path, tools, names):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "page.md").write_text("# Title\n\n## Included Section\n")
    headings = vpr.load_headings(tmp_path)
    assert _reasons(
        tmp_path, "`docs/page.md` § Renamed Section\n", tools, names,
        headings) == ["`docs/page.md` § Renamed Section: no such heading"]


def _skill_tree(root):
    skill = root / "ai" / "skills" / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo\n---\n\n# Demo\n\n## Pushing\n")
    return vpr.load_headings(root)


def test_a_skill_heading_pointer_resolves_in_both_spellings(tmp_path, tools, names):
    headings = _skill_tree(tmp_path)
    # A skipped pointer also yields no reasons, so a bare empty result proves
    # nothing: the skill's own keys must be what resolves it.
    assert headings["demo/SKILL.md"] == ("Demo", "Pushing")
    assert headings["ai/skills/demo/SKILL.md"] == ("Demo", "Pushing")
    assert _reasons(tmp_path, "`demo/SKILL.md` § Pushing\n", tools, names, headings) == []
    assert _reasons(
        tmp_path, "`ai/skills/demo/SKILL.md` § Pushing\n", tools, names, headings) == []


def test_a_renamed_skill_heading_fails_not_skipped(tmp_path, tools, names):
    # SKILL.md exists elsewhere in the repo, so without the skill's own key the
    # pointer falls through as a "known non-rule .md" and is never checked.
    headings = _skill_tree(tmp_path)
    assert "SKILL.md" in vpr.load_repo_basenames(REPO_ROOT)
    page = tmp_path / "page.md"
    page.write_text("`demo/SKILL.md` § Renamed\n")
    reasons = [v.reason for v in vpr.check_file(
        page, tools, names, headings, vpr.load_repo_basenames(REPO_ROOT))]
    assert reasons == ["`demo/SKILL.md` § Renamed: no such heading"]


def test_a_skill_heading_follows_the_heading_boundary_rule(tmp_path, tools, names):
    headings = _skill_tree(tmp_path)
    assert _reasons(
        tmp_path, "`demo/SKILL.md` § Pushing the PR\n", tools, names,
        headings) == ["`demo/SKILL.md` § Pushing the PR: no such heading"]


def test_pi_extension_registered_slash_command_resolves(tmp_path, tools, names):
    assert _reasons(tmp_path, "run `/otto-handoff standard` to cross vendors\n", tools, names) == []


def test_pi_extension_commands_are_discovered_dynamically_from_wire(tmp_path):
    ext = tmp_path / "ai" / "pi" / "extensions" / "demo"
    ext.mkdir(parents=True)
    shared = REPO_ROOT / "ai" / "pi" / "extensions" / "_shared" / "extension-names.ts"
    (ext / "wire.ts").write_text(
        f'import {{ registerWorkbenchCommand }} from {str(shared)!r};\n'
        'const SLUG = "demo-check";\n'
        'export function wire(pi) {\n'
        '  registerWorkbenchCommand(pi, SLUG, { description: "demo", handler() {} });\n'
        '}\n'
    )
    assert vpr._pi_extension_commands(tmp_path) == {"otto-demo-check"}


def test_pi_extension_commands_wraps_missing_node_and_invalid_json(tmp_path, monkeypatch):
    ext_root = tmp_path / "ai" / "pi" / "extensions"
    ext_root.mkdir(parents=True)

    def no_node(*args, **kwargs):
        raise FileNotFoundError("node")

    monkeypatch.setattr(vpr.subprocess, "run", no_node)
    with pytest.raises(RuntimeError, match=str(ext_root)):
        vpr._pi_extension_commands(tmp_path)

    def bad_json(*args, **kwargs):
        return vpr.subprocess.CompletedProcess(args, 0, stdout="not json", stderr="")

    monkeypatch.setattr(vpr.subprocess, "run", bad_json)
    with pytest.raises(RuntimeError, match=str(ext_root)):
        vpr._pi_extension_commands(tmp_path)
