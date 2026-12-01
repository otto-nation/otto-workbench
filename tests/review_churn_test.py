"""A finding on the lines the last fix commit wrote is left open and kept out of the next fix pass."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

from conftest import commit_all  # noqa: E402
from review.churn import carried_churn, changed_lines, churned_ids  # noqa: E402
from review.convergence import fix_candidates  # noqa: E402
from review.record import ReviewRecord  # noqa: E402
from review.store import StoredReview  # noqa: E402
from review.types import Finding, ReviewMeta  # noqa: E402
from review_convergence_support import committed_repo, finding, head, review_job  # noqa: E402

BASE = "".join(f"line {n}\n" for n in range(1, 11))


def _fixed_repo(tmp_path):
    """A repo whose last commit rewrote line 3 of a.py and added line 4 to b.py."""
    wt = committed_repo(tmp_path / "wt", {"a.py": BASE, "b.py": "one\n"})
    (wt / "a.py").write_text(BASE.replace("line 3\n", "fixed 3\n"))
    (wt / "b.py").write_text("one\ntwo\n")
    commit_all(wt, "fix")
    return wt


def _round(wt, *, prior_fix, meta_head=None):
    prior = StoredReview(ReviewRecord(), ReviewMeta(head_sha="p" * 40, fix_commit_sha=prior_fix))
    return review_job(wt, wt.parent / "reviews", head_sha=meta_head or head(wt), prior=prior)


def test_changed_lines_are_the_new_side_of_each_hunk(tmp_path):
    wt = _fixed_repo(tmp_path)
    written = changed_lines(str(wt), head(wt))
    assert written.touches("a.py", 3, 3)
    assert not written.touches("a.py", 2, 2)
    assert not written.touches("a.py", 4, 10)
    assert written.touches("b.py", 2, 2)
    assert not written.touches("c.py", 1, 99)


def test_a_range_overlapping_the_hunk_counts(tmp_path):
    written = changed_lines(str(_fixed_repo(tmp_path)), "HEAD")
    assert written.touches("a.py", 1, 3)
    assert written.touches("a.py", 3, 8)
    assert not written.touches("a.py", 4, 8)


def test_a_deleting_hunk_writes_no_line(tmp_path):
    wt = committed_repo(tmp_path / "wt", {"a.py": BASE})
    (wt / "a.py").write_text(BASE.replace("line 5\n", ""))
    commit_all(wt, "drop a line")
    assert not changed_lines(str(wt), "HEAD").touches("a.py", 1, 10)


def test_an_unreadable_commit_is_none_not_empty(tmp_path):
    wt = _fixed_repo(tmp_path)
    assert changed_lines(str(wt), "0" * 40) is None


def test_a_new_blocking_finding_on_the_fix_lines_is_churn(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(
        finding("M1", "on the fix", path="a.py", line=3),
        finding("S1", "before the added line", path="b.py", line=1),
        finding("S2", "on the added line", path="b.py", line=2),
    ))
    job = _round(wt, prior_fix=head(wt))
    assert churned_ids(job, record, frozenset()) == frozenset({"sidm1", "sids2"})


def test_only_the_written_line_of_a_file_is_churn(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("S1", "before the added line", path="b.py", line=1),))
    job = _round(wt, prior_fix=head(wt))
    assert churned_ids(job, record, frozenset()) == frozenset()


def test_a_finding_end_line_reaching_the_fix_counts(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("S1", "spans", path="a.py", line=1, end_line=3),))
    assert churned_ids(_round(wt, prior_fix=head(wt)), record, frozenset()) == frozenset({"sids1"})


def test_a_finding_off_the_fix_lines_is_not_churn(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("M1", "elsewhere", path="a.py", line=8),))
    assert churned_ids(_round(wt, prior_fix=head(wt)), record, frozenset()) == frozenset()


def test_a_nit_on_the_fix_lines_is_not_churn(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("N1", "rename", path="a.py", line=3),))
    assert churned_ids(_round(wt, prior_fix=head(wt)), record, frozenset()) == frozenset()


def test_a_finding_the_prior_round_already_held_is_not_new(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(
        finding("M1", "carried", path="a.py", line=3),
        finding("M2", "reworded carry", path="a.py", line=3, sid="old"),
    ))
    held = frozenset({"sidm1", "old"})
    assert churned_ids(_round(wt, prior_fix=head(wt)), record, held) == frozenset()


def test_nothing_is_withheld_unless_this_round_reviewed_the_fix_commit(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("M1", "on the fix", path="a.py", line=3),))
    fix = head(wt)
    (wt / "c.py").write_text("later\n")
    commit_all(wt, "author commit after the fix")
    assert churned_ids(_round(wt, prior_fix=fix), record, frozenset()) == frozenset()


def test_nothing_is_withheld_without_a_prior_fix_commit(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("M1", "on the fix", path="a.py", line=3),))
    assert churned_ids(_round(wt, prior_fix=""), record, frozenset()) == frozenset()
    bare = review_job(wt, tmp_path / "reviews", head_sha=head(wt))
    assert churned_ids(bare, record, frozenset()) == frozenset()


def test_a_finding_about_the_whole_pr_has_no_line_to_be_on(tmp_path):
    wt = _fixed_repo(tmp_path)
    record = ReviewRecord(findings=(finding("M1", "whole PR"), finding("M2", "no line", path="a.py"),))
    assert churned_ids(_round(wt, prior_fix=head(wt)), record, frozenset()) == frozenset()


def test_the_churned_set_accumulates_across_rounds(tmp_path):
    wt = _fixed_repo(tmp_path)
    prior = StoredReview(ReviewRecord(), ReviewMeta(churned=("sidold",)))
    job = review_job(wt, tmp_path / "reviews", head_sha=head(wt), prior=prior)
    job.new_churn = frozenset({"sidnew"})
    assert carried_churn(job) == ("sidnew", "sidold")


def _open(fid, severity, stable_id):
    return Finding(id=fid, severity=severity, seq=int(fid[1:]), path="a.py", line=3,
                   end_line=None, body="t", stable_id=stable_id)


def test_the_fix_pass_skips_churn_but_not_other_findings():
    findings = [_open("M1", "M", "sidm1"), _open("M2", "M", "sidm2"), _open("N1", "N", "sidm1")]
    kept = fix_candidates(findings, (), ("sidm1",), quiet=True)
    # N1 shares the stable id by construction here, and only a blocking severity is churn.
    assert [f.id for f in kept] == ["M2", "N1"]


def test_publish_records_churn_and_the_next_round_carries_it(tmp_path, monkeypatch):
    import review.outcome
    from dataclasses import replace
    from review.paths import read_review_meta
    from review.store import read_review
    from review.verify import PostProcessed

    monkeypatch.setattr(review.outcome, "record_prior_findings", lambda *a, **k: None)
    monkeypatch.setattr(review.outcome, "post_process_record", lambda record, *a, **k: PostProcessed(
        replace(record, findings=tuple(replace(f, sid="") for f in record.findings)), None))
    wt = _fixed_repo(tmp_path)
    prior = StoredReview(ReviewRecord(), ReviewMeta(head_sha="p" * 40, fix_commit_sha=head(wt)))
    must = finding("M1", "on the fix", path="a.py", line=3, checkbox=True)

    job = review_job(wt, tmp_path / "reviews", head_sha=head(wt), files=["a.py"], prior=prior)
    review.outcome._publish(job, review.outcome._reconcile_and_verify(job, ReviewRecord(findings=(must,))))
    assert read_review_meta(Path(job.artifact_dir)).churned == ("sidm1",)

    (wt / "c.py").write_text("later\n")
    commit_all(wt, "author commit")
    again = review_job(wt, tmp_path / "reviews", head_sha=head(wt), files=["a.py"],
                       prior=read_review(Path(job.review_file)))
    review.outcome._publish(again, review.outcome._reconcile_and_verify(again, ReviewRecord(findings=(must,))))
    assert read_review_meta(Path(again.artifact_dir)).churned == ("sidm1",)
