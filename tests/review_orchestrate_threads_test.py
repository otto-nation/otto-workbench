"""A PR run fetches the open review threads whether or not a prior record exists."""

import sys
from pathlib import Path

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from review_orchestrate_support import ORCHESTRATE_REVIEW, run_orchestrated


def test_open_threads_are_fetched_without_a_prior_record(ro, monkeypatch, tmp_path):
    seen = {}

    def pipeline(job, **_kwargs):
        seen["threads"] = job.reply_threads
        seen["prior"] = job.prior
        Path(job.review_file).write_text(ORCHESTRATE_REVIEW)
        Path(job.session_log).write_text("{}\n")

    run_orchestrated(ro, monkeypatch, tmp_path, pipeline=pipeline)
    assert seen["prior"] is None
    assert seen["threads"] is not None
