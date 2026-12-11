"""pi_sessions.live: live-session markers, process facts and closing."""

import json
import os
import signal
import subprocess
import time

import pi_sessions.live
from pi_sessions.session_file import Header

H = Header(id="s1", cwd="/w/a", timestamp="t")


class _Ps:
    """A stand-in for subprocess.run that records argv/kwargs and answers with OUT / CODE."""

    def __init__(self, out="", code=0):
        self.out, self.code, self.calls, self.kwargs = out, code, [], []

    def __call__(self, argv, **kwargs):
        self.calls.append(argv)
        self.kwargs.append(kwargs)
        return subprocess.CompletedProcess(argv, self.code, stdout=self.out, stderr="")


def _session(tmp_path):
    f = tmp_path / "sessions" / "x_s1.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text('{"type":"session","id":"s1","cwd":"/w/a","timestamp":"t"}\n')
    return f


def test_record_writes_a_marker_under_the_state_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    f = _session(tmp_path)
    ps = _Ps()
    marker = pi_sessions.live.record(4242, f, H, {}, run=ps)
    path = tmp_path / "state" / "pi-sessions" / "live" / "4242.json"
    assert json.loads(path.read_text())["session_id"] == "s1"
    assert marker.session_file == str(f)
    assert ps.calls == []


def test_record_labels_the_herdr_terminal_with_the_session_id(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    ps = _Ps()
    pi_sessions.live.record(1, _session(tmp_path), H, {"HC_TERMINAL_ID": "T9"}, run=ps)
    assert ps.calls == [["hc", "label", "T9", "otto.session=s1"]]


def test_clear_removes_the_marker_and_markers_lists_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    f = _session(tmp_path)
    pi_sessions.live.record(1, f, H, {}, run=_Ps())
    pi_sessions.live.record(2, f, H, {}, run=_Ps())
    pi_sessions.live.clear(1)
    assert [m.pid for m in pi_sessions.live.markers()] == [2]


def test_close_candidate_needs_both_thresholds():
    assert not pi_sessions.live.Live(pid=1, rss_mb=500, idle_s=pi_sessions.live.CLOSE_IDLE_S, terminal="").close_candidate
    assert not pi_sessions.live.Live(pid=1, rss_mb=pi_sessions.live.CLOSE_RSS_MB, idle_s=pi_sessions.live.CLOSE_IDLE_S + 1, terminal="").close_candidate
    assert pi_sessions.live.Live(pid=1, rss_mb=pi_sessions.live.CLOSE_RSS_MB + 1, idle_s=pi_sessions.live.CLOSE_IDLE_S + 1, terminal="").close_candidate


def test_live_json_carries_the_close_candidate_verdict_and_marked():
    doc = pi_sessions.live.Live(pid=9, rss_mb=300, idle_s=61200, terminal="T1").to_json()
    assert doc == {
        "pid": 9, "rss_mb": 300, "idle_s": 61200, "terminal": "T1", "close_candidate": True, "marked": True,
    }
    unmarked = pi_sessions.live.Live(pid=9, rss_mb=300, idle_s=61200, terminal="", marked=False).to_json()
    assert unmarked["marked"] is False


def test_running_maps_live_markers_and_ignores_dead_ones(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    f = _session(tmp_path)
    os.utime(f, (1000, 1000))
    pi_sessions.live.record(7, f, H, {"HC_TERMINAL_ID": "T1"}, run=_Ps())
    pi_sessions.live.record(8, f, H, {}, run=_Ps())
    monkeypatch.setattr(pi_sessions.live, "pi_processes", lambda **_: {
        7: pi_sessions.live.Proc(pid=7, rss_kb=307200, started=1000.0),
    })
    got = pi_sessions.live.running(now=1000 + 17 * 3600)
    assert got == {
        str(f): pi_sessions.live.Live(
            pid=7, rss_mb=300, idle_s=17 * 3600, terminal="T1", marked=True,
        ),
    }
    assert got[str(f)].close_candidate is True


def test_running_matches_unmarkered_pi_when_root_is_given(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    t0 = 1_800_000_000.0
    root = tmp_path / "sessions"
    f_marked = root / "--w-a--" / "1_s1.jsonl"
    f_loose = root / "--w-b--" / "2_s2.jsonl"
    f_marked.parent.mkdir(parents=True, exist_ok=True)
    f_loose.parent.mkdir(parents=True, exist_ok=True)
    f_marked.write_text('{"type":"session","id":"s1","cwd":"/w/a","timestamp":"2027-01-15T08:00:00.000Z"}\n')
    f_loose.write_text('{"type":"session","id":"s2","cwd":"/w/b","timestamp":"2027-01-15T08:00:00.000Z"}\n')
    os.utime(f_marked, (t0, t0))
    os.utime(f_loose, (t0 + 10, t0 + 10))
    pi_sessions.live.record(7, f_marked, H, {"HC_TERMINAL_ID": "T1"}, run=_Ps())
    monkeypatch.setattr(pi_sessions.live, "pi_processes", lambda **_: {
        7: pi_sessions.live.Proc(pid=7, rss_kb=204800, started=t0),
        8: pi_sessions.live.Proc(pid=8, rss_kb=102400, started=t0 + 1),
    })
    monkeypatch.setattr(pi_sessions.live, "proc_cwds", lambda pids, **_: {8: "/w/b"})
    without_root = pi_sessions.live.running(now=t0 + 60)
    assert list(without_root) == [str(f_marked)]
    with_root = pi_sessions.live.running(now=t0 + 60, root=root)
    assert with_root[str(f_marked)] == pi_sessions.live.Live(
        pid=7, rss_mb=200, idle_s=60, terminal="T1", marked=True)
    assert with_root[str(f_loose)] == pi_sessions.live.Live(
        pid=8, rss_mb=100, idle_s=50, terminal="", marked=False)


def test_close_sends_sigterm_only_to_a_live_pi():
    sent = []
    assert pi_sessions.live.close(7, run=_Ps(out="2048\npi\n"), kill=lambda pid, sig: sent.append((pid, sig)))
    assert sent == [(7, signal.SIGTERM)]
    assert not pi_sessions.live.close(7, run=_Ps(code=1), kill=lambda pid, sig: sent.append((pid, sig)))
    assert len(sent) == 1


def test_pi_processes_parses_ps_lines_and_passes_c_locale():
    out = (
        " 40793     1 214880 Tue Nov 17 12:09:05 2026     pi               pi \n"
        " 31411     1 102400 Sat Nov  7 08:01:02 2026 /usr/local/bin/pi\n"
        " 22222     2  90000 Tue Nov 17 12:09:05 2026     pi\n"
        " 99999     1  50000 Tue Nov 17 12:09:05 2026 /usr/local/bin/node\n"
        "  bad line\n"
    )
    ps = _Ps(out=out)
    got = pi_sessions.live.pi_processes(run=ps, uid=1)
    assert ps.calls == [["ps", "-A", "-ww", "-o", "pid=,uid=,rss=,lstart=,comm="]]
    assert ps.kwargs[0]["env"]["LC_ALL"] == "C"
    assert sorted(got) == [31411, 40793]
    assert got[40793].rss_kb == 214880
    assert got[31411].rss_kb == 102400
    assert got[40793].started > got[31411].started
    assert pi_sessions.live.pi_processes(run=_Ps(out=out, code=1), uid=1) == {}


def test_proc_cwds_reads_lsof_even_on_nonzero_exit_and_procfs_when_present(tmp_path):
    lsof = _Ps(out="p31411\nfcwd\nn/a\np40793\nfcwd\nn/b\n", code=1)
    got = pi_sessions.live.proc_cwds([31411, 40793], run=lsof, proc_root=tmp_path / "no-proc")
    assert got == {31411: "/a", 40793: "/b"}
    assert lsof.calls == [["lsof", "-a", "-d", "cwd", "-Fn", "-p", "31411,40793"]]

    proc = tmp_path / "proc"
    (proc / "31411").mkdir(parents=True)
    (proc / "31411" / "cwd").symlink_to("/w/x")
    unused = _Ps()
    assert pi_sessions.live.proc_cwds([31411, 99999], run=unused, proc_root=proc) == {31411: "/w/x"}
    assert unused.calls == []
    assert pi_sessions.live.proc_cwds([], run=unused, proc_root=tmp_path / "no-proc") == {}


def test_match_unmarkered_pairs_closest_within_tolerance_by_cwd():
    t0 = 1_800_000_000.0
    h1 = Header(id="s1", cwd="/w/a", timestamp="2027-01-15T08:00:00.000Z")
    h2 = Header(id="s2", cwd="/w/a", timestamp="2027-01-15T08:01:09.000Z")
    procs = {
        10: pi_sessions.live.Proc(pid=10, rss_kb=1024, started=t0 + 1),
        20: pi_sessions.live.Proc(pid=20, rss_kb=1024, started=t0 + 70),
    }
    cwds = {10: "/w/a", 20: "/w/a"}
    assert pi_sessions.live.match_unmarkered(procs, cwds, [("/f1", h1), ("/f2", h2)]) == {"/f1": 10, "/f2": 20}





def test_match_unmarkered_refuses_overlapping_same_cwd_pairs():
    t0 = 1_800_000_000.0
    h1 = Header(id="s1", cwd="/w/a", timestamp="2027-01-15T08:00:00.000Z")
    h_close = Header(id="s3", cwd="/w/a", timestamp="2027-01-15T08:00:10.000Z")
    close_procs = {
        10: pi_sessions.live.Proc(pid=10, rss_kb=1024, started=t0 + 1),
        20: pi_sessions.live.Proc(pid=20, rss_kb=1024, started=t0 + 11),
    }
    cwds = {10: "/w/a", 20: "/w/a"}
    assert pi_sessions.live.match_unmarkered(
        close_procs, cwds, [("/f2", h_close), ("/f1", h1)]) == {}


def test_running_does_not_heuristic_match_a_marked_pid_before_its_file_exists(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    t0 = 1_800_000_000.0
    root = tmp_path / "sessions"
    missing = root / "--w-a--" / "1_s1.jsonl"
    f_loose = root / "--w-a--" / "2_s2.jsonl"
    f_loose.parent.mkdir(parents=True, exist_ok=True)
    f_loose.write_text('{"type":"session","id":"s2","cwd":"/w/a","timestamp":"2027-01-15T08:00:00.000Z"}\n')
    os.utime(f_loose, (t0, t0))
    pi_sessions.live.record(7, missing, H, {}, run=_Ps())
    monkeypatch.setattr(pi_sessions.live, "pi_processes", lambda **_: {
        7: pi_sessions.live.Proc(pid=7, rss_kb=204800, started=t0),
        8: pi_sessions.live.Proc(pid=8, rss_kb=102400, started=t0 + 1),
    })
    monkeypatch.setattr(pi_sessions.live, "proc_cwds", lambda pids, **_: {7: "/w/a", 8: "/w/a"})
    got = pi_sessions.live.running(now=t0 + 60, root=root)
    assert str(missing) not in got
    assert [live.pid for live in got.values()] == [8]
    assert got[str(f_loose)].marked is False


def test_match_unmarkered_skips_resumed_or_different_cwd():
    t0 = 1_800_000_000.0
    h = Header(id="s1", cwd="/w/a", timestamp="2027-01-15T08:00:00.000Z")
    resumed = {10: pi_sessions.live.Proc(pid=10, rss_kb=1024, started=t0 + 3 * 3600)}
    assert pi_sessions.live.match_unmarkered(resumed, {10: "/w/a"}, [("/f1", h)]) == {}
    same_time = {10: pi_sessions.live.Proc(pid=10, rss_kb=1024, started=t0 + 1)}
    assert pi_sessions.live.match_unmarkered(same_time, {10: "/w/other"}, [("/f1", h)]) == {}
