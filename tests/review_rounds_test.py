"""The review loop counts its non-clean rounds and stops paying for fixes at the cap."""

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import review.outcome  # noqa: E402
from pr.domains import ReviewStatus  # noqa: E402
from review.paths import read_review_meta, write_review_meta  # noqa: E402
from review.record import ReviewRecord  # noqa: E402
from review.rounds import ROUND_CAP, fix_gate, is_clean, next_round  # noqa: E402
from review.store import StoredReview, write_review  # noqa: E402
from review.types import CoverageGap, ReviewMeta, RoundState  # noqa: E402
from review_convergence_support import committed_repo, finding, head, review_job  # noqa: E402
from review_fix_pass_support import _run  # noqa: E402

NONE = {"M": 0, "S": 0, "N": 0, "I": 0}


def _gap() -> CoverageGap:
    return CoverageGap(kind="untriaged", subject="a.py")


class TestIsClean:
    def test_a_completed_round_with_nothing_blocking_is_clean(self):
        assert is_clean(ReviewStatus.COMPLETED, NONE, ())
        assert is_clean(None, NONE, ())

    @pytest.mark.parametrize("key", ["M", "S"])
    def test_an_open_must_or_should_fix_is_not_clean(self, key):
        assert not is_clean(ReviewStatus.COMPLETED, {**NONE, key: 1}, ())

    @pytest.mark.parametrize("key", ["N", "I"])
    def test_a_nit_never_decides_it(self, key):
        assert is_clean(ReviewStatus.COMPLETED, {**NONE, key: 3}, ())

    @pytest.mark.parametrize("status", [ReviewStatus.PARTIAL, ReviewStatus.ERROR])
    def test_a_round_that_did_not_complete_is_never_clean(self, status):
        assert not is_clean(status, NONE, ())

    def test_a_coverage_gap_is_not_clean(self):
        assert not is_clean(ReviewStatus.COMPLETED, NONE, (_gap(),))


class TestNextRound:
    def test_the_first_round_has_no_recorded_state(self):
        assert next_round(ReviewMeta(), clean=False, same_head=False) == RoundState(
            number=1, streak=1)
        assert next_round(ReviewMeta(), clean=True, same_head=False) == RoundState(
            number=1, clean=True, streak=0)

    def test_a_fix_that_landed_grows_the_streak(self):
        prior = ReviewMeta(rounds=RoundState(number=2, streak=2), fix_commit_sha="f" * 40)
        assert next_round(prior, clean=False, same_head=False) == RoundState(number=3, streak=3)

    def test_a_prior_round_that_fixed_nothing_leaves_it_where_it_was(self):
        prior = ReviewMeta(rounds=RoundState(number=2, streak=2))
        assert next_round(prior, clean=False, same_head=False) == RoundState(number=3, streak=2)

    def test_a_clean_round_resets_it(self):
        prior = ReviewMeta(rounds=RoundState(number=3, streak=3), fix_commit_sha="f" * 40)
        assert next_round(prior, clean=True, same_head=False) == RoundState(
            number=4, clean=True, streak=0)

    def test_a_review_of_the_same_commit_adds_no_round_and_grows_no_streak(self):
        prior = ReviewMeta(rounds=RoundState(number=2, streak=2), fix_commit_sha="f" * 40)
        assert next_round(prior, clean=False, same_head=True) == RoundState(number=2, streak=2)

    def test_a_review_of_the_same_commit_can_still_turn_clean(self):
        prior = ReviewMeta(rounds=RoundState(number=2, streak=2), fix_commit_sha="f" * 40)
        assert next_round(prior, clean=True, same_head=True) == RoundState(
            number=2, clean=True, streak=0)


class TestFixGate:
    def test_it_allows_below_the_cap_and_refuses_at_it(self):
        assert fix_gate(RoundState(number=2, streak=ROUND_CAP - 1)).allowed
        refused = fix_gate(RoundState(number=3, streak=ROUND_CAP))
        assert not refused.allowed and "audit" in refused.reason.lower()

    def test_a_sidecar_with_no_state_is_never_held_back(self):
        assert fix_gate(None).allowed


class TestPublish:
    """`left` is the sidecar the previous round left on disk, `head_sha` the commit it reviewed."""

    def _publish(self, tmp_path, left, record, *, prior=None, same_head=False):
        wt = committed_repo(tmp_path / "wt", {"a.py": "x = 1\n"})
        job = review_job(wt, tmp_path / "reviews", head_sha=head(wt), files=["a.py"], prior=prior)
        if left is not None:
            reviewed = head(wt) if same_head else "0" * 40
            write_review_meta(Path(job.artifact_dir), replace(left, head_sha=reviewed))
        review.outcome._publish(job, record)
        return read_review_meta(Path(job.artifact_dir))

    LEFT = ReviewMeta(rounds=RoundState(number=2, streak=2), fix_commit_sha="f" * 40)
    SMELL = ReviewRecord(findings=(finding("S1", "smell", path="a.py", line=1),))

    def test_a_round_with_an_open_must_fix_is_stamped_non_clean(self, tmp_path):
        record = ReviewRecord(findings=(finding("M1", "bug", path="a.py", line=1),))
        assert self._publish(tmp_path, None, record).rounds == RoundState(number=1, streak=1)

    def test_a_clean_round_after_a_fix_resets_the_streak(self, tmp_path):
        assert self._publish(tmp_path, self.LEFT, ReviewRecord()).rounds == RoundState(
            number=3, clean=True, streak=0)

    def test_the_streak_grows_across_publishes(self, tmp_path):
        assert self._publish(tmp_path, self.LEFT, self.SMELL).rounds == RoundState(
            number=3, streak=3)

    def test_a_run_with_no_prior_review_keeps_the_loop_it_belongs_to(self, tmp_path):
        """`job.prior` is None without `--prior-review`; the sidecar on disk still counts."""
        assert self._publish(tmp_path, self.LEFT, self.SMELL, prior=None).rounds.streak == 3

    def test_republishing_the_same_commit_does_not_advance_the_loop(self, tmp_path):
        out = self._publish(tmp_path, self.LEFT, self.SMELL, same_head=True)
        assert out.rounds == RoundState(number=2, streak=2)


class TestTheFixPass:
    def _job(self, tmp_path, rounds):
        wt = committed_repo(tmp_path / "wt", {"a.py": "x = 1\n"})
        job = review_job(wt, tmp_path / "reviews", head_sha="abc1234", files=["a.py"])
        write_review(Path(job.review_file), ReviewRecord(findings=(
            finding("M1", "bug", path="a.py", line=1, checkbox=True),)), ReviewMeta(rounds=rounds))
        return job

    def test_it_runs_the_agent_below_the_cap(self, tmp_path):
        job = self._job(tmp_path, RoundState(number=2, streak=ROUND_CAP - 1))
        assert _run(job, {"M1": "fixed"}).call_count == 1

    def test_it_does_not_run_the_agent_at_the_cap(self, tmp_path):
        job = self._job(tmp_path, RoundState(number=3, streak=ROUND_CAP))
        assert _run(job, {"M1": "fixed"}).call_count == 0

    def test_a_sidecar_with_no_state_still_fixes(self, tmp_path):
        job = self._job(tmp_path, None)
        assert _run(job, {"M1": "fixed"}).call_count == 1
