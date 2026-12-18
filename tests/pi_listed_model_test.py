"""Pi refuses an unlisted model id instead of rewriting it onto a parent."""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend_pi
import agent.pi_binary
import agent.pi_models
from agent.failover import RefusalKind
from ai_backend_pi_rpc_test import _RefusingProc
from conftest import TEST_PI_ARGV as PI, unreadable_catalogue


LISTING = """\
provider              model                               context  max-out  thinking  images
google-vertex         gemini-2.5-flash                    1.0M     65.5K    yes       yes
google-vertex-claude  claude-opus-5-5                     1M       128K     yes       yes
google-vertex-claude  claude-sonnet-5                     1M       128K     yes       yes
google-vertex-grok    xai/grok-4.6                        120K     32K      yes       no
"""

UNLISTED = "claude-sonnet-5-5"
LISTED = "claude-sonnet-5"
PROVIDER = "google-vertex-claude"


class _DeadStdin:
    def write(self, _data):
        raise BrokenPipeError(32, "Broken pipe")

    def flush(self):
        pass

    def close(self):
        pass


def _dead():
    proc = _RefusingProc([])
    proc.stdin = _DeadStdin()
    return proc


class TestParseListedIds:
    def test_skips_the_header_and_other_providers(self):
        ids = agent.pi_models.parse_listed_ids(LISTING, PROVIDER)
        assert ids == frozenset({"claude-opus-5-5", LISTED})

    def test_an_unfiltered_parse_keeps_every_provider(self):
        ids = agent.pi_models.parse_listed_ids(LISTING)
        assert "gemini-2.5-flash" in ids
        assert LISTED in ids
        assert "xai/grok-4.6" in ids


class TestRequireListedModel:
    def test_an_unlisted_id_names_id_source_and_suggestions(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        monkeypatch.setenv("AI_SONNET_MODEL", UNLISTED)
        with pytest.raises(agent.pi_models.ModelNotServed) as caught:
            agent.pi_models.require_listed_model(UNLISTED, PROVIDER, pi=PI)
        msg = str(caught.value)
        assert UNLISTED in msg
        assert "WORKBENCH_AI_MODEL" in msg
        assert "AI_SONNET_MODEL" not in msg
        assert PROVIDER in msg
        assert LISTED in msg
        assert "--model" in msg
        assert "models.<tier>" in msg

    def test_a_listed_id_passes_untouched(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        assert agent.pi_models.require_listed_model(LISTED, PROVIDER, pi=PI) is None

    def test_an_unreadable_catalogue_skips_validation(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        assert agent.pi_models.require_listed_model(UNLISTED, PROVIDER, pi=PI) is None

    def test_an_unregistered_provider_in_a_readable_catalogue_fails_fast(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        with pytest.raises(agent.pi_models.ModelNotServed) as caught:
            agent.pi_models.require_listed_model(LISTED, "unloaded-provider", pi=PI)
        msg = str(caught.value)
        assert "unloaded-provider" in msg
        assert "--no-approve" in msg
        assert "agent.pi_extensions" in msg
        assert ".workbench.yml" in msg

    def test_unlisted_targets_reports_an_unregistered_provider(self, monkeypatch, tmp_path):
        from agent.models import ModelRef
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        ref = ModelRef(LISTED, provider="unloaded-provider")
        failures = agent.pi_models.unlisted_targets({ref: ["scout"]}, object(), str(tmp_path))
        assert ref in failures
        assert "unloaded-provider" in failures[ref]
        assert "agent.pi_extensions" in failures[ref]


class TestNotServedMessage:
    def test_names_the_model_and_the_override(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        monkeypatch.setenv("AI_SONNET_MODEL", UNLISTED)
        msg = agent.pi_models.not_served_message(
            UNLISTED,
            'Warning: No models match pattern "google-vertex-claude/claude-sonnet-5-5"\n'
            'Error: Model "claude-sonnet-5-5" not found. Use --list-models to see available models.\n',
            PROVIDER, pi=PI,
        )
        assert msg is not None
        assert UNLISTED in msg
        assert "WORKBENCH_AI_MODEL" in msg
        assert "AI_SONNET_MODEL" not in msg
        assert LISTED in msg
        assert "--model" in msg
        assert "models.<tier>" in msg

    def test_other_stderr_is_not_this_failure(self):
        assert agent.pi_models.not_served_message(
            UNLISTED, "No API key found for amazon-bedrock.\n", PROVIDER, pi=PI,
        ) is None

    def test_an_unrelated_not_found_is_not_this_failure(self):
        assert agent.pi_models.not_served_message(
            UNLISTED, "Error: extension file not found: review.ts\n", PROVIDER, pi=PI,
        ) is None

    def test_unknown_provider_stderr_points_to_pi_extensions(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        stderr = (
            'Warning: No models match pattern "google-vertex-claude/claude-sonnet-5-5"\n'
            'Error: Unknown provider "google-vertex-claude". '
            "Use --list-models to see available providers/models.\n"
        )
        msg = agent.pi_models.not_served_message(UNLISTED, stderr, PROVIDER, pi=PI)
        assert msg is not None
        assert PROVIDER in msg
        assert "agent.pi_extensions" in msg
        assert "--no-approve" in msg
        assert "does not serve model" not in msg

    def test_unknown_provider_stderr_extracts_name_when_provider_unset(self, monkeypatch):
        monkeypatch.setenv("WORKBENCH_PI_SETTINGS", "/nonexistent/settings.json")
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        stderr = 'Error: Unknown provider "google-vertex-claude". Use --list-models.\n'
        msg = agent.pi_models.not_served_message(UNLISTED, stderr, None, pi=PI)
        assert msg is not None
        assert "google-vertex-claude" in msg
        assert "agent.pi_extensions" in msg

    def test_pattern_mismatch_with_readable_catalogue_missing_provider_points_to_pi_extensions(
        self, monkeypatch,
    ):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        stderr = 'Warning: No models match pattern "unloaded-provider/claude-sonnet-5-5"\n'
        msg = agent.pi_models.not_served_message(UNLISTED, stderr, "unloaded-provider", pi=PI)
        assert msg is not None
        assert "unloaded-provider" in msg
        assert "agent.pi_extensions" in msg


class TestDefaultProvider:
    def test_is_none_when_the_settings_file_is_unreadable(self, monkeypatch):
        monkeypatch.setenv("WORKBENCH_PI_SETTINGS", "/nonexistent/settings.json")
        assert agent.pi_models.default_provider() is None

    def test_is_none_when_the_settings_name_no_provider(self, monkeypatch, tmp_path):
        settings = tmp_path / "settings.json"
        settings.write_text(json.dumps({"defaultModel": "claude-opus-5-5"}))
        monkeypatch.setenv("WORKBENCH_PI_SETTINGS", str(settings))
        assert agent.pi_models.default_provider() is None

    def test_an_unset_provider_checks_every_provider(self, monkeypatch):
        monkeypatch.setenv("WORKBENCH_PI_SETTINGS", "/nonexistent/settings.json")
        listing = "provider model\nanthropic claude-opus-5-5\nopenai gpt-6\n"
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda pi: listing)
        assert agent.pi_models.parse_listed_ids(listing, None) == {"claude-opus-5-5", "gpt-6"}
        msg = agent.pi_models.unserved_message("gpt-7", frozenset({"gpt-6"}))
        assert msg.startswith("no pi provider serves model 'gpt-7'")

    def test_reads_the_overridden_settings_file(self, monkeypatch, tmp_path):
        settings = tmp_path / "settings.json"
        settings.write_text(json.dumps({"defaultProvider": "custom-provider"}))
        monkeypatch.setenv("WORKBENCH_PI_SETTINGS", str(settings))
        assert agent.pi_models.default_provider() == "custom-provider"


class TestInvokeUsesTheConfiguredId:
    @pytest.mark.parametrize("entry_point", ["invoke_agent", "invoke_fix"])
    def test_a_listed_id_is_passed_untouched(
        self, monkeypatch, tmp_path, entry_point,
    ):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        seen = []

        def fake_popen(cmd, **_kw):
            seen.append(cmd)
            return _dead()

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        getattr(agent.backend_pi, entry_point)(agent.backend_pi.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(tmp_path / "s.jsonl"),
            model=LISTED, provider=PROVIDER,
        ))
        assert seen, "pi was not spawned"
        cmd = seen[0]
        assert cmd[cmd.index("--model") + 1] == LISTED

    @pytest.mark.parametrize("entry_point", ["invoke_agent", "invoke_fix"])
    def test_an_unlisted_id_fails_without_spawning_and_logs_the_session(
        self, monkeypatch, tmp_path, entry_point,
    ):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        monkeypatch.setenv("AI_SONNET_MODEL", UNLISTED)

        def fake_popen(*_a, **_kw):
            raise AssertionError("spawned pi with an unlisted model")

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        session_log = str(tmp_path / "s.jsonl")
        outcome = getattr(agent.backend_pi, entry_point)(
            agent.backend_pi.AgentInvocation(
                prompt="p", cwd=str(tmp_path), session_log=session_log,
                model=UNLISTED, provider=PROVIDER,
            )
        )
        assert outcome.exit_code != 0
        # A model the catalogue does not list is one a backup can serve instead.
        assert outcome.refusal_kind is RefusalKind.MODEL_NOT_SERVED
        assert UNLISTED in outcome.error
        logged = Path(session_log).read_text()
        assert UNLISTED in logged
        assert "WORKBENCH_AI_MODEL" in logged
        assert "AI_SONNET_MODEL" not in logged
        assert LISTED in logged
        assert '"is_error": true' in logged

    def test_prompt_passes_a_listed_id_untouched(self, monkeypatch, tmp_path):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        seen = []

        def fake_run(cmd, **_kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)
        agent.backend_pi.prompt(
            "hi", cwd=str(tmp_path), model=LISTED, provider=PROVIDER,
        )
        assert seen, "pi was not spawned"
        cmd = seen[0]
        assert cmd[cmd.index("--model") + 1] == LISTED

    def test_prompt_fails_without_spawning_on_an_unlisted_id(self, monkeypatch, tmp_path):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)
        monkeypatch.setenv("AI_SONNET_MODEL", UNLISTED)

        def fake_run(*_a, **_kw):
            raise AssertionError("spawned pi with an unlisted model")

        monkeypatch.setattr(subprocess, "run", fake_run)
        _prompted = agent.backend_pi.prompt(
            "hi", cwd=str(tmp_path), model=UNLISTED, provider=PROVIDER,
        )
        reply, exit_code, usage = _prompted.text, _prompted.exit_code, _prompted.usage
        assert exit_code != 0
        assert usage is None
        assert _prompted.refusal_kind is RefusalKind.MODEL_NOT_SERVED

    def test_prompt_surfaces_the_not_served_message_in_its_reply(
        self, monkeypatch, tmp_path,
    ):
        # catalogue is unreadable, so require_listed_model skips the pre-spawn
        # check and pi itself refuses the id over stderr.
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)

        def fake_run(cmd, **_kw):
            return subprocess.CompletedProcess(
                cmd, returncode=1, stdout="",
                stderr=f'Error: Model "{UNLISTED}" not found. Use --list-models '
                "to see available models.\n",
            )

        monkeypatch.setattr(subprocess, "run", fake_run)
        _prompted = agent.backend_pi.prompt(
            "hi", cwd=str(tmp_path), model=UNLISTED, provider=PROVIDER,
        )
        reply, exit_code, usage = _prompted.text, _prompted.exit_code, _prompted.usage
        assert exit_code != 0
        assert UNLISTED in reply
        # Pi's own "model not found" is the same failure as an unlisted one.
        assert _prompted.refusal_kind is RefusalKind.MODEL_NOT_SERVED
        assert UNLISTED in _prompted.error

    def test_an_empty_catalogue_spawns_the_configured_id(
        self, monkeypatch, tmp_path,
    ):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        seen = []

        def fake_popen(cmd, **_kw):
            seen.append(cmd)
            return _dead()

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        agent.backend_pi.invoke_agent(agent.backend_pi.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(tmp_path / "s.jsonl"),
            model=UNLISTED, provider=PROVIDER,
        ))
        assert seen, "pi was not spawned"
        cmd = seen[0]
        assert cmd[cmd.index("--model") + 1] == UNLISTED


class TestOneBinaryForCatalogueAndSpawn:
    """The model is checked by the binary that will run it.

    Two pi versions serve different models: a catalogue read from whichever
    `pi` is first on PATH refused a model the chosen binary serves.
    """

    CHOSEN = "/opt/pi-1.2.0/bin/pi"

    @pytest.fixture(autouse=True)
    def _chosen(self, monkeypatch):
        self.resolved_for = []

        def resolve(cwd):
            self.resolved_for.append(cwd)
            return agent.pi_binary.PiBinary(
                self.CHOSEN, "1.2.0", agent.pi_binary.Source.MANAGED, "test",
            )

        monkeypatch.setattr(agent.pi_binary, "resolve", resolve)
        self.listed_by = []

        def catalogue(pi):
            self.listed_by.append(pi)
            return LISTING

        monkeypatch.setattr(agent.pi_models, "catalogue_text", catalogue)

    @pytest.mark.parametrize("entry_point", ["invoke_agent", "invoke_fix"])
    def test_agent_runs_check_and_spawn_the_chosen_binary(
        self, monkeypatch, tmp_path, entry_point,
    ):
        seen = []
        monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_kw: seen.append(cmd) or _dead())
        getattr(agent.backend_pi, entry_point)(agent.backend_pi.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(tmp_path / "s.jsonl"),
            model=LISTED, provider=PROVIDER,
        ))
        assert self.resolved_for == [str(tmp_path)]
        assert self.listed_by == [(self.CHOSEN,)]
        assert seen[0][0] == self.CHOSEN

    def test_a_prompt_checks_and_spawns_the_chosen_binary(self, monkeypatch, tmp_path):
        seen = []

        def fake_run(cmd, **_kw):
            seen.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(subprocess, "run", fake_run)
        agent.backend_pi.prompt("hi", cwd=str(tmp_path), model=LISTED, provider=PROVIDER)
        assert self.listed_by == [(self.CHOSEN,)]
        assert seen[0][0] == self.CHOSEN

    def test_the_catalogue_lists_with_the_binary_it_is_given(self, monkeypatch):
        import core.proc
        from conftest import _REAL_CATALOGUE_TEXT

        ran = []
        monkeypatch.setattr(core.proc, "run", lambda cmd, **_kw: ran.append(cmd) or core.proc.CmdResult(
            returncode=0, stdout=LISTING,
        ))
        agent.pi_models.forget_catalogue()
        try:
            assert _REAL_CATALOGUE_TEXT((self.CHOSEN,)) == LISTING
        finally:
            agent.pi_models.forget_catalogue()
        assert ran == [[self.CHOSEN, "--list-models", "--no-context-files", "--no-skills", "--no-approve"]]


class TestTheListing:
    def test_a_listing_is_bounded_by_the_launch_tier(self, monkeypatch):
        import core.proc
        import core.timeouts
        from conftest import _REAL_CATALOGUE_TEXT

        bounds = []

        def run(*_a, **kw):
            bounds.append(kw["timeout"])
            return core.proc.CmdResult(returncode=0, stdout=LISTING)

        monkeypatch.setattr(core.proc, "run", run)
        agent.pi_models.forget_catalogue()
        try:
            _REAL_CATALOGUE_TEXT(PI)
        finally:
            agent.pi_models.forget_catalogue()
        assert bounds == [core.timeouts.LAUNCH]

    def test_a_listing_refuses_project_trust(self, monkeypatch):
        import core.proc
        from conftest import _REAL_CATALOGUE_TEXT

        ran = []

        def run(cmd, **_kw):
            ran.append(list(cmd))
            return core.proc.CmdResult(returncode=0, stdout=LISTING)

        monkeypatch.setattr(core.proc, "run", run)
        agent.pi_models.forget_catalogue()
        try:
            _REAL_CATALOGUE_TEXT(PI)
        finally:
            agent.pi_models.forget_catalogue()
        assert ran
        assert "--no-approve" in ran[0]
        assert "--approve" not in ran[0]

    @staticmethod
    def _assert_timed_out(catalogue_text):
        with pytest.raises(agent.pi_models.CatalogueUnreadable) as caught:
            catalogue_text(PI)
        assert "timed out after 60s" in str(caught.value)

    def test_a_timed_out_listing_raises_its_reason_and_is_listed_again_later(
        self, monkeypatch,
    ):
        import core.proc
        from conftest import _REAL_CATALOGUE_TEXT

        calls = []
        listing = False
        now = [1000.0]

        def run(*_a, **_k):
            calls.append(1)
            if listing:
                return core.proc.CmdResult(stdout=LISTING)
            return core.proc.CmdResult(
                returncode=core.proc.TIMEOUT_RETURNCODE,
                stderr="timed out after 60s: pi --list-models",
            )

        monkeypatch.setattr(core.proc, "run", run)
        monkeypatch.setattr(agent.pi_models, "_now", lambda: now[0])
        agent.pi_models.forget_catalogue()
        try:
            self._assert_timed_out(_REAL_CATALOGUE_TEXT)
            now[0] += agent.pi_models.UNREADABLE_RETRY_SECONDS + 1
            self._assert_timed_out(_REAL_CATALOGUE_TEXT)
            assert len(calls) == 2
            listing = True
            now[0] += agent.pi_models.UNREADABLE_RETRY_SECONDS + 1
            assert _REAL_CATALOGUE_TEXT(PI) == LISTING
            assert _REAL_CATALOGUE_TEXT(PI) == LISTING
            assert len(calls) == 3
        finally:
            agent.pi_models.forget_catalogue()

    def test_a_hung_pi_costs_one_bounded_wait_per_window_not_one_per_ask(
        self, monkeypatch,
    ):
        import core.proc
        from conftest import _REAL_CATALOGUE_TEXT

        calls = []
        now = [1000.0]

        def run(*_a, **_k):
            calls.append(1)
            return core.proc.CmdResult(
                returncode=core.proc.TIMEOUT_RETURNCODE,
                stderr="timed out after 60s: pi --list-models",
            )

        monkeypatch.setattr(core.proc, "run", run)
        monkeypatch.setattr(agent.pi_models, "_now", lambda: now[0])
        agent.pi_models.forget_catalogue()
        try:
            for _ in range(5):
                self._assert_timed_out(_REAL_CATALOGUE_TEXT)
            assert len(calls) == 1
            now[0] += agent.pi_models.UNREADABLE_RETRY_SECONDS + 1
            self._assert_timed_out(_REAL_CATALOGUE_TEXT)
            assert len(calls) == 2
        finally:
            agent.pi_models.forget_catalogue()

    @pytest.mark.parametrize("stdout", ["", "provider model context\n", "not a table"])
    def test_a_listing_with_no_model_rows_is_unreadable(self, monkeypatch, stdout):
        import core.proc
        from conftest import _REAL_CATALOGUE_TEXT

        monkeypatch.setattr(
            core.proc, "run",
            lambda *_a, **_k: core.proc.CmdResult(stdout=stdout),
        )
        agent.pi_models.forget_catalogue()
        try:
            with pytest.raises(agent.pi_models.CatalogueUnreadable) as caught:
                _REAL_CATALOGUE_TEXT(PI)
            assert "printed no model table" in str(caught.value)
        finally:
            agent.pi_models.forget_catalogue()


class TestNoChoosablePi:
    @pytest.fixture(autouse=True)
    def _unresolvable(self, monkeypatch):
        def resolve(_cwd):
            raise agent.pi_binary.PiUnresolvable("cannot read a pi version from current-version")

        monkeypatch.setattr(agent.pi_binary, "resolve", resolve)

        def no_spawn(*_a, **_kw):
            raise AssertionError("spawned pi with no binary chosen")

        monkeypatch.setattr(subprocess, "Popen", no_spawn)
        monkeypatch.setattr(subprocess, "run", no_spawn)

    @pytest.mark.parametrize("entry_point", ["invoke_agent", "invoke_fix"])
    def test_agent_runs_fail_with_the_reason_in_the_session_log(
        self, tmp_path, entry_point,
    ):
        session_log = tmp_path / "s.jsonl"
        outcome = getattr(agent.backend_pi, entry_point)(agent.backend_pi.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(session_log),
            model=LISTED, provider=PROVIDER,
        ))
        assert outcome.exit_code != 0
        # No pi to run is this machine's setup: no backup model would cure it.
        assert outcome.refusal_kind is RefusalKind.LOCAL_CONFIG
        logged = session_log.read_text()
        assert "current-version" in logged
        assert '"is_error": true' in logged

    def test_a_prompt_fails_without_spawning(self, tmp_path, capsys):
        _prompted = agent.backend_pi.prompt(
            "hi", cwd=str(tmp_path), model=LISTED, provider=PROVIDER,
        )
        reply, exit_code, usage = _prompted.text, _prompted.exit_code, _prompted.usage
        assert (reply, usage) == ("", None)
        assert exit_code != 0
        assert _prompted.refusal_kind is RefusalKind.LOCAL_CONFIG
        assert "cannot choose a pi binary" in capsys.readouterr().err


class TestUndeliveredNamesTheModel:
    def test_model_not_found_stderr_replaces_the_stdin_symptom(
        self, monkeypatch, tmp_path,
    ):
        proc = _RefusingProc([])
        proc.stdin = _DeadStdin()
        proc.stderr = io.StringIO(
            'Warning: No models match pattern "google-vertex-claude/claude-sonnet-5-5"\n'
            'Error: Model "claude-sonnet-5-5" not found. Use --list-models '
            "to see available models.\n"
        )
        monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: proc)
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        monkeypatch.setenv("AI_SONNET_MODEL", UNLISTED)
        log = tmp_path / "s.jsonl"
        agent.backend_pi.invoke_agent(agent.backend_pi.AgentInvocation(
            prompt="p", cwd=str(tmp_path), session_log=str(log),
            model=UNLISTED, provider=PROVIDER,
        ))
        text = log.read_text()
        assert UNLISTED in text
        assert "Model \"claude-sonnet-5-5\" not found" in text
        assert "--model" in text
        assert "models.<tier>" in text
        assert "WORKBENCH_AI_MODEL" in text
        assert "AI_SONNET_MODEL" not in text
        assert "stdin was already closed" not in text
        record = json.loads(text.splitlines()[0])
        assert record["success"] is False
        assert "not found" in record["error"].lower() or UNLISTED in record["error"]


class TestModelWithProvider:
    """Pi refuses --provider without --model; the workbench says so first, clearly."""

    def test_a_provider_without_a_model_is_refused_naming_the_keys(self):
        with pytest.raises(agent.pi_models.ModelNotConfigured) as caught:
            agent.pi_models.require_model_with_provider("xai", None)
        msg = str(caught.value)
        assert "xai" in msg
        assert "models.<tier>" in msg
        assert "WORKBENCH_AI_MODEL" in msg
        assert "--model" in msg

    def test_an_empty_model_counts_as_none(self):
        with pytest.raises(agent.pi_models.ModelNotConfigured):
            agent.pi_models.require_model_with_provider("xai", "")

    @pytest.mark.parametrize("provider, model", [(None, None), (None, "grok-4.7"), ("xai", "grok-4.7")])
    def test_other_combinations_pass(self, provider, model):
        assert agent.pi_models.require_model_with_provider(provider, model) is None

    @pytest.mark.parametrize("entry_point", ["invoke_agent", "invoke_fix"])
    def test_agent_and_fix_refuse_before_spawning(self, monkeypatch, tmp_path, entry_point):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)

        def fake_popen(*_a, **_kw):
            raise AssertionError("spawned pi with a provider and no model")

        monkeypatch.setattr(subprocess, "Popen", fake_popen)
        session_log = str(tmp_path / "s.jsonl")
        outcome = getattr(agent.backend_pi, entry_point)(
            agent.backend_pi.AgentInvocation(
                prompt="p", cwd=str(tmp_path), session_log=session_log,
                model=None, provider=PROVIDER,
            )
        )
        assert outcome.exit_code != 0
        assert outcome.refusal_kind is RefusalKind.LOCAL_CONFIG
        logged = Path(session_log).read_text()
        assert "models.<tier>" in logged
        assert '"is_error": true' in logged

    def test_prompt_refuses_before_spawning(self, monkeypatch, tmp_path):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: LISTING)

        def fake_run(*_a, **_kw):
            raise AssertionError("spawned pi with a provider and no model")

        monkeypatch.setattr(subprocess, "run", fake_run)
        _prompted = agent.backend_pi.prompt(
            "hi", cwd=str(tmp_path), model=None, provider=PROVIDER,
        )
        _reply, exit_code, usage = _prompted.text, _prompted.exit_code, _prompted.usage
        assert exit_code != 0
        assert usage is None

    def test_the_refusal_line_does_not_blame_pi(self):
        line = agent.backend_pi._refusal_line(agent.pi_models.ModelNotConfigured("xai"))
        assert "pi refused" not in line
        assert "models.<tier>" in line


def test_unknown_provider_stderr_names_the_provider_pi_reported(monkeypatch, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"defaultProvider": "other-provider"}))
    monkeypatch.setenv("WORKBENCH_PI_SETTINGS", str(settings))
    msg = agent.pi_models.not_served_message(
        "m", 'Error: Unknown provider "google-vertex-claude"', None, pi=PI,
    )
    assert "google-vertex-claude" in msg
    assert "other-provider" not in msg
