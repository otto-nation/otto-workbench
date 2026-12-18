"""agent.pi_extensions: a repo's model-provider extensions reach every pi spawn.

A Pi agent runs with project trust refused, so a provider only the repo's own
`.pi/` registers never loads. `agent.pi_extensions` (container scope) names the
extension files, and `pi_binary.spawn_in` is the one owner of the resulting
`--extension` argv: the builders, the model check and the catalogue listing all
start from it.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend
import agent.backend_pi
import agent.pi_binary
import agent.pi_models
import config.workbench_config
import config.workbench_config_write
import core.proc
import conftest
from conftest import _REAL_CATALOGUE_TEXT, TEST_PI_ARGV, add_worktree

EXT = ".pi/extensions/vertex-claude/index.ts"
BARE = ("--no-context-files", "--no-skills", "--no-approve")
LISTING = (
    "provider            model             context  max-out  thinking  images\n"
    "google-vertex-claude claude-haiku-5-5  200K     64K      yes       yes\n"
)


@pytest.fixture(autouse=True)
def _real_extension_reader(monkeypatch):
    monkeypatch.setattr(
        agent.pi_binary, "provider_extension_args", conftest._REAL_PROVIDER_EXTENSION_ARGS,
    )


def _configure(container: Path, *paths: str) -> None:
    lines = "".join(f"    - {p}\n" for p in paths)
    (container / config.workbench_config.PROJECT_CONFIG_NAME).write_text(f"agent:\n  pi_extensions:\n{lines}")


def _with_extension(worktree: Path) -> Path:
    path = worktree / EXT
    path.parent.mkdir(parents=True)
    path.write_text("export default () => {};\n")
    return path


def _spawn_argv(cwd: Path) -> tuple[str, ...]:
    return agent.pi_binary.spawn_in(cwd, {}).argv


class TestSpawnIn:
    def test_a_configured_file_is_passed_resolved_against_the_default_worktree(self, container):
        ext = _with_extension(container / "main")
        _configure(container, EXT)
        assert _spawn_argv(container / "main") == (*TEST_PI_ARGV, "--extension", str(ext))

    def test_a_feature_worktree_without_the_file_resolves_against_the_default_worktree(self, container):
        main_ext = _with_extension(container / "main")
        other = add_worktree(container, "other")
        _configure(container, EXT)
        assert not (other / EXT).exists()
        assert _spawn_argv(other) == (*TEST_PI_ARGV, "--extension", str(main_ext))

    def test_a_feature_worktree_ignores_its_own_copy_of_the_extension(self, container):
        main_ext = _with_extension(container / "main")
        other = add_worktree(container, "other")
        other_ext = _with_extension(other)
        _configure(container, EXT)
        assert _spawn_argv(other)[-1] == str(main_ext)
        assert str(main_ext) != str(other_ext)

    def test_an_absolute_path_is_accepted_directly(self, container, tmp_path):
        ext = tmp_path / "external.ts"
        ext.write_text("export default () => {};\n")
        _configure(container, str(ext))
        assert _spawn_argv(container / "main") == (*TEST_PI_ARGV, "--extension", str(ext))

    def test_a_missing_default_branch_worktree_is_an_error(self, container, monkeypatch):
        _configure(container, EXT)
        monkeypatch.setattr(agent.pi_binary.git.topology, "worktrees_by_branch", lambda _cwd: agent.pi_binary.git.topology.WorktreeIndex(branches={}, detached_names={}))
        with pytest.raises(agent.pi_binary.PiUnresolvable) as err:
            _spawn_argv(container / "main")
        assert "agent.pi_extensions" in str(err.value)
        assert "default-branch worktree" in str(err.value)

    def test_a_configured_file_that_is_missing_is_an_error_naming_key_and_path(self, container):
        _configure(container, EXT)
        with pytest.raises(agent.pi_binary.PiUnresolvable) as err:
            _spawn_argv(container / "main")
        assert "agent.pi_extensions" in str(err.value)
        assert str(container / "main" / EXT) in str(err.value)

    def test_unconfigured_is_the_argv_it_always_was(self, container):
        assert _spawn_argv(container / "main") == TEST_PI_ARGV

    def test_an_unreadable_config_is_an_error_not_an_unconfigured_run(self, container):
        (container / config.workbench_config.PROJECT_CONFIG_NAME).write_text("agent: [unclosed\n")
        with pytest.raises(agent.pi_binary.PiUnresolvable, match="agent.pi_extensions"):
            _spawn_argv(container / "main")


class TestOnlyTheContainerFileSupplies:
    def _plant(self, worktree: Path) -> Path:
        ext = _with_extension(worktree)
        (worktree / config.workbench_config.PROJECT_CONFIG_NAME).write_text(
            f"agent:\n  pi_extensions:\n    - {EXT}\n"
        )
        return ext

    def test_a_repos_own_workbench_yml_is_ignored(self, container):
        self._plant(container / "main")
        assert _spawn_argv(container / "main") == TEST_PI_ARGV

    def test_the_global_file_is_ignored(self, container, tmp_path, monkeypatch):
        _with_extension(container / "main")
        global_file = tmp_path / "global-config.yml"
        global_file.write_text(f"agent:\n  pi_extensions:\n    - {EXT}\n")
        monkeypatch.setattr(config.workbench_config, "global_config_path", lambda: global_file)
        assert _spawn_argv(container / "main") == TEST_PI_ARGV

    def test_the_container_entry_wins_over_a_repos_own(self, container):
        self._plant(container / "main")
        other = ".pi/extensions/other.ts"
        (container / "main" / other).write_text("export default () => {};\n")
        _configure(container, other)
        assert _spawn_argv(container / "main")[-1] == str(container / "main" / other)

    @pytest.mark.parametrize("body", [
        "agent:\n  pi_extensions: .pi/x.ts\n",
        "agent:\n  pi_extensions: [1, 2]\n",
        "agent:\n  pi_extensions: {a: b}\n",
        "agent: [x]\n",
    ])
    def test_a_wrongly_typed_value_is_an_error_naming_key_and_file(self, container, body):
        file = container / config.workbench_config.PROJECT_CONFIG_NAME
        file.write_text(body)
        with pytest.raises(agent.pi_binary.PiUnresolvable) as err:
            _spawn_argv(container / "main")
        assert "agent.pi_extensions" in str(err.value)
        assert str(file) in str(err.value)

    def test_a_clone_with_no_container_file_adds_nothing(self, tmp_path):
        repo = tmp_path / "clone"
        repo.mkdir()
        conftest.git_in(repo, "init", "-q")
        _with_extension(repo)
        (repo / config.workbench_config.PROJECT_CONFIG_NAME).write_text(
            f"agent:\n  pi_extensions:\n    - {EXT}\n"
        )
        assert _spawn_argv(repo) == TEST_PI_ARGV


class TestFromASubdirectory:
    def test_relative_paths_resolve_against_the_worktree_root(self, container):
        ext = _with_extension(container / "main")
        _configure(container, EXT)
        sub = container / "main" / "deep" / "er"
        sub.mkdir(parents=True)
        assert _spawn_argv(sub) == (*TEST_PI_ARGV, "--extension", str(ext))


class TestPreflight:
    @pytest.fixture(autouse=True)
    def _pi_backend(self, monkeypatch):
        monkeypatch.setattr(agent.backend, "selected_backend", lambda: agent.backend.Backend.PI)
        monkeypatch.setattr(agent.pi_binary, "resolve", lambda cwd: None)

    def test_environment_error_surfaces_a_missing_extension(self, container):
        _configure(container, EXT)
        err = agent.backend.environment_error(str(container / "main"))
        assert err is not None
        assert "agent.pi_extensions" in err

    def test_environment_error_is_none_when_the_extension_exists(self, container):
        _with_extension(container / "main")
        _configure(container, EXT)
        assert agent.backend.environment_error(str(container / "main")) is None


class TestEveryShapeAgrees:
    def _spawn(self, container, monkeypatch):
        ext = _with_extension(container / "main")
        _configure(container, EXT)
        seen = []
        monkeypatch.setattr(
            agent.pi_models, "catalogue_text", lambda pi: seen.append(pi) or LISTING,
        )
        spawn = agent.backend_pi._checked_spawn(
            str(container / "main"), "claude-haiku-5-5", "google-vertex-claude", {},
        )
        return spawn, ext, seen

    def test_the_model_check_lists_with_the_spawns_extensions(self, container, monkeypatch):
        spawn, ext, seen = self._spawn(container, monkeypatch)
        assert seen == [spawn.argv]
        assert spawn.argv == (*TEST_PI_ARGV, "--extension", str(ext))

    def test_the_catalogue_listing_carries_the_extension_and_bare_flags(self, container, monkeypatch):
        spawn, ext, _ = self._spawn(container, monkeypatch)
        ran = []
        monkeypatch.setattr(core.proc, "run", lambda cmd, **_kw: ran.append(cmd) or core.proc.CmdResult(
            returncode=0, stdout=LISTING,
        ))
        agent.pi_models.forget_catalogue()
        try:
            _REAL_CATALOGUE_TEXT(spawn.argv)
        finally:
            agent.pi_models.forget_catalogue()
        assert ran == [[*TEST_PI_ARGV, "--extension", str(ext), "--list-models", *BARE]]

    def test_prompt_agent_and_fix_carry_it_exactly_once_beside_the_bare_flags(self, container, monkeypatch):
        spawn, ext, _ = self._spawn(container, monkeypatch)
        inv = agent.backend_pi.AgentInvocation(prompt="")
        cmds = {
            "prompt": agent.backend_pi._build_prompt_cmd(spawn.argv),
            "agent": agent.backend_pi._build_agent_cmd(spawn.argv, inv),
            "fix": agent.backend_pi._build_fix_cmd(spawn.argv, inv),
        }
        for name, cmd in cmds.items():
            assert cmd.count("--extension") == 1, name
            assert cmd[cmd.index("--extension") + 1] == str(ext), name
            assert all(flag in cmd for flag in BARE), name

    def test_the_review_guard_extension_is_added_beside_it(self, container, monkeypatch):
        spawn, ext, _ = self._spawn(container, monkeypatch)
        cmd = agent.backend_pi._build_agent_cmd(
            spawn.argv, agent.backend_pi.AgentInvocation(prompt=""), extension="guard.ts",
        )
        values = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--extension"]
        assert values == [str(ext), "guard.ts"]


class TestConfigKey:
    def test_it_is_written_at_container_scope(self, container):
        config.workbench_config_write.set_container_value("agent.pi_extensions", f"[{EXT}]", container / "main")
        assert config.workbench_config.load_config(container / "main").agent.pi_extensions == [EXT]

    def test_a_repos_own_file_is_refused(self, container):
        with pytest.raises(config.workbench_config.ConfigScopeError):
            config.workbench_config_write.set_project_value("agent.pi_extensions", f"[{EXT}]", container / "main")

    def test_the_global_file_is_refused(self):
        with pytest.raises(config.workbench_config.ConfigScopeError):
            config.workbench_config_write.set_value("agent.pi_extensions", f"[{EXT}]")

    def test_it_defaults_to_no_extensions(self):
        assert config.workbench_config.load_config(None).agent.pi_extensions == []

    def test_the_committed_schema_lists_it(self):
        schema = config.workbench_config.surface_schema()
        assert config.workbench_config.schema_accepts(schema, "agent.pi_extensions")
