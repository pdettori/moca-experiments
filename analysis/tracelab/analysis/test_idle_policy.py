"""Tests for analysis/idle_policy.py (pytest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import idle_policy as M  # noqa: E402

C = {"pre": 300.0, "post": 100.0}


def test_running_memory_steps_down_at_the_drop():
    assert M.running_mib_s(10, C) == 3000
    assert M.running_mib_s(30, C) == 9000
    assert M.running_mib_s(50, C) == 9000 + 20 * 100


def test_kill_prices_the_gap_up_to_k_then_restarts():
    assert M.price_gap(20, "kill", None, 60, C, 40) == (6000, None)
    m, ev = M.price_gap(500, "kill", None, 60, C, 40)
    assert ev == "restart" and m == M.running_mib_s(60, C)


def test_pause_runs_to_t_then_holds_the_paused_figure():
    assert M.price_gap(20, "pause", 35, 600, C, 40) == (6000, None)
    m, ev = M.price_gap(100, "pause", 35, 600, C, 40)
    assert ev == "resume" and m == M.running_mib_s(35, C) + 65 * 40
    m, ev = M.price_gap(1000, "pause", 35, 600, C, 40)
    assert ev == "restart" and m == M.running_mib_s(35, C) + 565 * 40


def test_trailing_idle_lives_until_the_policy_destroys_the_vm():
    assert M.price_trailing("kill", None, 300, C, 40) == M.running_mib_s(300, C)
    assert M.price_trailing("pause", 35, 300, C, 40) == M.running_mib_s(35, C) + 265 * 40


def test_evaluate_counts_events_per_command():
    sg = [(100.0, [10.0, 50.0, 4000.0])]  # four commands: gaps 10 s, 50 s, 4000 s
    r = M.evaluate(sg, "pause", 35, 600, "0")
    assert r["commands"] == 4 and r["resumes_per_1k"] == 250 and r["restarts_per_1k"] == 250
    k = M.evaluate(sg, "kill", None, 300, "0")
    assert k["resumes_per_1k"] == 0 and k["restarts_per_1k"] == 250
    # resume and restart penalties land per command
    p = M.PROFILES["py_import"]
    assert abs(r["added_ms"]["py_import"] - (p["resume"] + p["restart_post"]) / 4) < 1e-9


def test_pause_holds_less_than_kill_at_the_same_k():
    sg = [(10.0, [100.0, 200.0])]
    assert M.evaluate(sg, "pause", 35, 300, "0")["idle_mib"] < M.evaluate(sg, "kill", None, 300, "0")["idle_mib"]


def test_paused_figure_keeps_the_rootfs_share():
    assert abs(M.paused_mib("0") - (M.ROOTFS_SHARE + M.ZRAM_RATIO * (97.7 - M.ROOTFS_SHARE))) < 1e-9
    assert M.paused_mib("0") < M.paused_mib("4") < M.CURVES["4"]["post"]


def test_per_exec_splits_gaps_at_the_drop():
    r = M.per_exec([(10.0, [5.0, 40.0])])
    p = M.PROFILES["py_short"]
    assert abs(r["added_ms"]["py_short"] - (p["restart_pre"] + p["restart_post"]) / 3) < 1e-9


def test_span_sums_offsets_from_the_previous_send():
    sess = [{"calls": [{"offset_ms": 0, "dur_ms": 100, "gap_ms": 1900},
                       {"offset_ms": 2000, "dur_ms": 500, "gap_ms": 0},
                       {"offset_ms": 300, "dur_ms": 50, "gap_ms": 0}]}]
    (span, gaps), = M.sessions_gaps(sess)
    # 2000 to the second send, then max(300, 500) = 500 to the third, then its 50 ms
    assert abs(span - 2.55) < 1e-9 and gaps == [1.9, 0.0]


def test_frontier_keeps_only_undominated_points():
    pts = [(10, 5.0, "a"), (20, 3.0, "b"), (25, 4.0, "c"), (30, 1.0, "d"), (12, 6.0, "e")]
    assert [p[2] for p in M.frontier(pts)] == ["a", "b", "d"]


def test_next_after_long_gaps_counts_the_following_command():
    sess = [{"calls": [{"gap_ms": 400000, "class": "x"}, {"gap_ms": 1000, "class": "vcs"},
                       {"gap_ms": 0, "class": "read"}]}]
    mix, n = M.next_after_long_gaps(sess, 300)
    assert n == 1 and mix[0][0] == "vcs"
