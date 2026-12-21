"""Tests for rebase.land — the force-push and its two recovery rungs."""

import sys
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import git.land
import git.push
from git.land import CommitStatus
import rebase.land
import rebase.lease
import rebase.prepush

_LEASE = rebase.lease.PushLease(branch="isaac/feat/x", expect="abc123")


def _pushed(sha="1a2b3c4"):
    return git.land.LandResult(CommitStatus.PUSHED, sha=sha)


def _refused(error="gofmt: server.go"):
    return git.land.LandResult(
        CommitStatus.PUSH_FAILED, sha="1a2b3c4", error=error,
        push=git.push.PushResult(
            git.push.PushStatus.REFUSED, sha="1a2b3c4", branch="isaac/feat/x",
            refusal=git.push.Refusal.HOOK, output=error,
        ),
    )


class TestCheckFailureSeam:
    """The second rung runs only when there is something an agent could repair."""

    @staticmethod
    def _owner_reports(result):
        return mock.patch.object(git.land, "land_head", return_value=result)

    def test_a_refusal_hands_the_output_to_the_fix(self):
        repaired = _pushed(sha="9f8e7d6")

        with self._owner_reports(_refused()), \
             mock.patch.object(rebase.prepush, "fix_push_failures",
                               return_value=repaired) as fix:
            got = rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args,
            )

        assert got is repaired
        fix.assert_called_once_with(
            "/fake", "gofmt: server.go", ["server.go"], args=_LEASE.args,
            trail=None,
        )

    def test_a_fix_that_produced_nothing_leaves_the_refusal_standing(self):
        refusal = _refused()
        with self._owner_reports(refusal), \
             mock.patch.object(rebase.prepush, "fix_push_failures", return_value=None):
            got = rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args,
            )
        assert got is refusal

    def test_a_landed_push_never_reaches_the_fix(self):
        with self._owner_reports(_pushed()), \
             mock.patch.object(rebase.prepush, "fix_push_failures") as fix:
            assert rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args).ok
        fix.assert_not_called()

    def test_no_resolved_files_skips_the_fix(self):
        """Nothing the AI resolved means nothing it has standing to repair."""
        with self._owner_reports(_refused()), \
             mock.patch.object(rebase.prepush, "fix_push_failures") as fix:
            rebase.land.land_rebased("/fake", args=_LEASE.args)
        fix.assert_not_called()

    def test_an_empty_complaint_skips_the_fix(self):
        """An empty complaint is not a prompt — the agent would be guessing."""
        with self._owner_reports(_refused(error="")), \
             mock.patch.object(rebase.prepush, "fix_push_failures") as fix:
            rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args,
            )
        fix.assert_not_called()

    def test_a_queue_timeout_skips_the_ai_fix_pass(self):
        """No hook ran when the queue timed out, so nothing in the tree needs AI repair."""
        timed_out = git.land.LandResult(
            git.land.CommitStatus.PUSH_FAILED,
            sha="abc1234",
            error="entry 18258 found no room in 3600s",
            push=git.push.PushResult(
                git.push.PushStatus.REFUSED, sha="abc1234", branch="feat/x",
                refusal=git.push.Refusal.QUEUE_TIMEOUT,
                output="entry 18258 found no room in 3600s",
            ),
        )
        with self._owner_reports(timed_out), \
             mock.patch.object(rebase.prepush, "fix_push_failures") as fix:
            got = rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args,
            )
        assert got is timed_out
        fix.assert_not_called()


class TestGatedPush:
    def test_it_asks_the_owner_for_a_gated_force_push(self):
        """The publishing gate, not an argument here, decides what reaches origin."""
        with mock.patch.object(
            git.land, "land_head", return_value=_pushed(),
        ) as owner:
            rebase.land.land_rebased("/fake", args=_LEASE.args)

        kwargs = owner.call_args.kwargs
        assert owner.call_args[0][0] == "/fake"
        assert kwargs["gated"] is True
        assert kwargs["args"] == _LEASE.args
        assert kwargs["regen"] == rebase.land.REGEN_MESSAGE


class TestNoVerify:
    """`verify=False` is the operator skipping the hook, and nothing else."""

    def test_the_push_carries_no_verify_ahead_of_the_lease(self):
        with mock.patch.object(
            git.land, "land_head", return_value=_pushed(),
        ) as owner:
            rebase.land.land_rebased("/fake", args=_LEASE.args, verify=False)

        assert owner.call_args.kwargs["args"] == ("--no-verify", *_LEASE.args)

    def test_a_verified_push_does_not_skip_the_hook(self):
        with mock.patch.object(
            git.land, "land_head", return_value=_pushed(),
        ) as owner:
            rebase.land.land_rebased("/fake", args=_LEASE.args)

        assert "--no-verify" not in owner.call_args.kwargs["args"]

    def test_a_refusal_with_the_hook_skipped_is_not_handed_to_the_fix(self):
        """No hook ran, so whatever refused the push is nothing an agent can
        repair in the tree — a stale lease, most likely."""
        refusal = _refused()
        with mock.patch.object(git.land, "land_head", return_value=refusal), \
             mock.patch.object(rebase.prepush, "fix_push_failures") as fix:
            got = rebase.land.land_rebased(
                "/fake", resolved_files=["server.go"], args=_LEASE.args,
                verify=False,
            )

        assert got is refusal
        fix.assert_not_called()
