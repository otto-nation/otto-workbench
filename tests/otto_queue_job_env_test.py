"""Tests for the environment a queued job's command runs with (`env_allow`)."""

import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.otto_queue  # noqa: E402
import otto_queue.job  # noqa: E402
import otto_queue.submit  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import EntryKind, NewEntry  # noqa: E402

PY = sys.executable


def _dump_env_argv(path):
    return (PY, "-c", f"import json, os; open({str(path)!r}, 'w').write(json.dumps(dict(os.environ)))")


def _run(argv, env_allow=()):
    ledger = Ledger.open()
    res = ledger.resolve(NewEntry(argv=tuple(argv), cwd=os.getcwd(), kind=EntryKind.JOB,
                                  env_allow=tuple(env_allow)), force=False, pid=None)
    otto_queue.job.run_job(res.entry.id, None)
    return res.entry.id


def test_an_empty_allow_list_inherits_the_whole_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("OTTO_TEST_SECRET", "inherited")
    out = tmp_path / "env.json"
    _run(_dump_env_argv(out))
    assert json.loads(out.read_text())["OTTO_TEST_SECRET"] == "inherited"


def test_an_allow_list_passes_only_the_named_variables_and_the_queue_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("OTTO_TEST_SECRET", "must not leak")
    monkeypatch.setenv("OTTO_TEST_KEPT", "kept")
    out = tmp_path / "env.json"
    entry_id = _run(_dump_env_argv(out), env_allow=("OTTO_TEST_KEPT", "OTTO_TEST_UNSET"))
    seen = json.loads(out.read_text())
    assert "OTTO_TEST_SECRET" not in seen
    assert "OTTO_TEST_UNSET" not in seen
    assert seen["OTTO_TEST_KEPT"] == "kept"
    assert seen["OTTO_QUEUE_ENTRY"] == str(entry_id)
    assert seen["OTTO_QUEUE_CLASS"] == "heavy"


def test_submit_env_flag_collects_each_name_in_order():
    args = cli.otto_queue.build_parser().parse_args(["submit", "--env", "A", "--env", "B", "--", "true"])
    assert args.env_allow == ["A", "B"]


def test_submit_request_carries_env_allow_into_the_new_entry():
    request = otto_queue.submit.SubmitRequest(argv=("true",), cwd="/", env_allow=("X",))
    assert request.entry().env_allow == ("X",)
