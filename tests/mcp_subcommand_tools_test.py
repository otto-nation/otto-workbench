"""One MCP tool per dispatcher subcommand: the tools, their schemas, the opt-outs."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "claude" / "mcps"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import cli.mcp_tools
import core.cli_reference
import core.command_contract
import core.tool_parser
import server
from config.tool_registry import load_registry_entries
from core.exit_codes import ExitCode
from core.tool_parser import ToolParser

WORKBENCH = server.WORKBENCH_DIR

# The subcommands the registry keeps out of MCP: each spawns agents and runs for
# minutes. Written as literals here, not read from the registry they guard.
BASH_ONLY = ("review", "fix", "ci", "create", "batch")


def _contract() -> core.command_contract.CommandContract:
    return core.command_contract.CommandContract(
        summary="Does the thing.",
        groups=(),
        exits=(core.command_contract.ExitOutcome(ExitCode.OK, "done"),),
        examples=(),
    )


def _shape(*parsers: ToolParser) -> core.cli_reference.CLIShape:
    commands = tuple(
        core.cli_reference.Command(p.prog.split()[-1], f"help for {p.prog}", p, _contract())
        for p in parsers)
    return core.cli_reference.CLIShape(prog="toy", commands=commands)


def _toy_parser(name: str) -> ToolParser:
    parser = ToolParser(prog=f"toy {name}", description=name)
    parser.add_argument("--repo-dir", "--worktree", dest="repo_dir", help="worktree")
    parser.add_argument("--force-landed", dest="force", action="store_true", help="force it")
    parser.add_argument("--as", dest="settle_as", help="record as")
    return parser


@pytest.fixture(scope="module")
def pr_tools() -> dict[str, dict]:
    return {n: t for n, t in server.discover_tools().items() if n.startswith("pr_")}


class TestThePrTools:
    """The workbench's own registry, as a client sees it."""

    @pytest.mark.parametrize("name", ["pr_status", "pr_comments", "pr_update", "pr_describe"])
    def test_the_named_tools_are_offered(self, pr_tools, name):
        assert name in pr_tools

    @pytest.mark.parametrize("command", BASH_ONLY)
    def test_an_agent_spawning_subcommand_is_not_a_tool(self, pr_tools, command):
        assert f"pr_{command}" not in pr_tools

    def test_every_tool_requires_repo_dir(self, pr_tools):
        missing = [n for n, t in pr_tools.items()
                   if "repo_dir" not in t["input_schema"].get("required", [])]

        assert pr_tools
        assert missing == []

    def test_a_tool_carries_its_own_subcommands_flags(self, pr_tools):
        comments = pr_tools["pr_comments"]["input_schema"]["properties"]
        update = pr_tools["pr_update"]["input_schema"]["properties"]

        assert {"triage", "post", "reply", "settle"} <= set(comments)
        assert {"plan", "strategy", "no_push", "force_landed"} <= set(update)
        assert "triage" not in update

    def test_a_flag_is_keyed_by_its_spelling_not_its_dest(self, pr_tools):
        """`--force-landed` stores into `force`; the argument must still run `--force-landed`."""
        update = pr_tools["pr_update"]

        argv = server._tool_argv(update, {"repo_dir": "/w", "force_landed": True})

        assert argv == [update["_script"], "update", "--repo-dir", "/w", "--force-landed"]

    def test_the_subcommand_leads_the_argv(self, pr_tools):
        argv = server._tool_argv(pr_tools["pr_comments"], {"repo_dir": "/w", "triage": True})

        assert argv[1:] == ["comments", "--repo-dir", "/w", "--triage"]

    def test_update_treats_its_conflict_and_refusal_exits_as_answers(self, pr_tools):
        update = pr_tools["pr_update"]

        assert server._ok_codes(update, {}) == {0, 3, 4}


class TestSubcommandTools:
    def test_a_new_flag_reaches_the_tool_with_no_other_edit(self):
        """Nothing here names a flag: the parser is the whole declaration."""
        before = _toy_parser("go")
        after = _toy_parser("go")
        after.add_argument("--brand-new", action="store_true", help="added later")

        assert "brand_new" not in cli.mcp_tools.subcommand_tools(
            "toy", _shape(before), {})["toy_go"]["input_schema"]["properties"]
        assert "brand_new" in cli.mcp_tools.subcommand_tools(
            "toy", _shape(after), {})["toy_go"]["input_schema"]["properties"]

    def test_tool_false_keeps_a_flag_out_of_the_schema_and_in_help(self):
        parser = _toy_parser("go")
        parser.add_argument("--max-cost", type=float, tool=False, help="operator knob")

        schema = cli.mcp_tools.subcommand_tools("toy", _shape(parser), {})["toy_go"]

        assert "max_cost" not in schema["input_schema"]["properties"]
        assert "--max-cost" in parser.format_help()
        assert parser.parse_args(["--max-cost", "3"]).max_cost == 3.0

    def test_tool_false_also_hides_it_from_tool_schema(self):
        parser = _toy_parser("go")
        parser.add_argument("--model", tool=False, help="operator knob")

        assert "model" not in parser.build_schema()["input_schema"]["properties"]

    def test_repo_dir_is_required_even_when_the_parser_does_not_say_so(self):
        schema = cli.mcp_tools.subcommand_tools("toy", _shape(_toy_parser("go")), {})["toy_go"]

        assert schema["input_schema"]["required"] == ["repo_dir"]

    def test_a_bash_only_subcommand_is_not_a_tool(self):
        tools = cli.mcp_tools.subcommand_tools(
            "toy", _shape(_toy_parser("go"), _toy_parser("slow")), {"slow": "takes minutes"})

        assert list(tools) == ["toy_go"]

    def test_a_bash_only_name_the_cli_does_not_declare_is_refused(self):
        with pytest.raises(ValueError, match="gone"):
            cli.mcp_tools.subcommand_tools("toy", _shape(_toy_parser("go")), {"gone": "x"})

    def test_a_tool_carries_no_output_schema(self):
        schema = cli.mcp_tools.subcommand_tools("toy", _shape(_toy_parser("go")), {})["toy_go"]

        assert "output_schema" not in schema


class TestRegistryOverrides:
    def test_only_commands_marked_mcp_false_are_bash_only(self, tmp_path):
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin" / "toy").write_text("#!/bin/sh\n")
        (tmp_path / "bin" / "registry.yml").write_text(textwrap.dedent("""\
            meta:
              validation: bindir
              source: bin
            tools:
              - name: toy
                permission: false
                visibility: full
                description: "d"
                when_to_use: "w"
                usage: "u"
                commands:
                  - name: slow [--x]
                    mcp: false
                    description: "takes minutes"
                  - name: quick
                    description: "answers at once"
        """))

        entry = load_registry_entries(tmp_path)[(tmp_path / "bin" / "toy").resolve()]

        assert entry.bash_only == {"slow": "takes minutes"}

    def test_the_workbench_registry_records_why_pr_review_is_not_a_tool(self):
        entry = load_registry_entries(WORKBENCH)[WORKBENCH / "ai" / "bin" / "pr"]

        assert set(entry.bash_only) == set(BASH_ONLY)
        assert all(len(reason) > 20 for reason in entry.bash_only.values())


class TestDuplicateNames:
    def test_the_server_lists_a_duplicate_it_then_drops(self, tmp_path, monkeypatch):
        """`candidate_tools` keeps both so `validate-registries` can fail on them."""
        script = tmp_path / "ai" / "bin" / "pr"
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/sh\n")
        clash = tmp_path / "ai" / "bin" / "pr_status"
        clash.write_text("#!/bin/sh\n")
        (tmp_path / "ai" / "registry.yml").write_text(textwrap.dedent("""\
            meta:
              validation: bindir
              source: ai/bin
            tools:
              - name: pr
                parser: cli.pr:reference_shape
                permission: false
                visibility: brief
                description: "pr"
              - name: pr_status
                parser: cli.otto_queue:reference_shape
                permission: false
                visibility: brief
                description: "an entry that is also a generated name"
        """))
        monkeypatch.setattr(server, "WORKBENCH_DIR", tmp_path)

        names = [n for n, _ in server.candidate_tools(load_registry_entries(tmp_path))]

        assert names.count("pr_status") == 2
