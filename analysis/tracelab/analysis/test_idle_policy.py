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


def test_decision_rule_on_synthetic_results():
    res = {("4", "kill", None, 300): {"idle_mib": 60.0, "added_ms": {"x": 10.0}},
           ("4", "kill", None, 600): {"idle_mib": 80.0, "added_ms": {"x": 5.0}},
           ("4", "pause", 35, 600): {"idle_mib": 60.0, "added_ms": {"x": 7.0}},  # vs kill 300 at <= 60 MiB: 30% faster
           ("4", "pause", 35, 7200): {"idle_mib": 10.0, "added_ms": {"x": 0.0}}}  # above the ceiling: ignored
    d = M.decision(res, "4", "x")
    assert abs(d["latency_gain"] - 0.30) < 1e-9 and d["step3"] is True
    # 5% faster than kill 300 at equal memory, and 6.25% leaner than kill 600 (64 MiB) at no more latency: neither bar
    res[("4", "pause", 35, 600)]["added_ms"]["x"] = 9.5
    res[("4", "kill", None, 600)]["idle_mib"] = 64.0
    d = M.decision(res, "4", "x")
    assert d["step3"] is False and abs(d["latency_gain"] - 0.05) < 1e-9 and abs(d["memory_gain"] - 0.0625) < 1e-9
    # at 80 MiB the same pause policy is 25% leaner than kill 600 at no more latency: the memory bar alone passes
    res[("4", "kill", None, 600)]["idle_mib"] = 80.0
    assert M.decision(res, "4", "x")["step3"] is True


def test_weighted_profile_mixes_trace_and_pycache(monkeypatch):
    monkeypatch.setattr(M, "PROFILES", {"shell_read": {"resume": 1, "restart_post": 10, "restart_pre": 10},
                                        "read": {"resume": 1, "restart_post": 20, "restart_pre": 20},
                                        "write": {"resume": 1, "restart_post": 30, "restart_pre": 30},
                                        "py_short": {"resume": 2, "restart_post": 40, "restart_pre": 40},
                                        "py_import": {"resume": 2, "restart_post": 40, "restart_pre": 40},
                                        "py_grep": {"resume": 2, "restart_post": 40, "restart_pre": 40}})
    sess = [{"calls": [{"gap_ms": 400000, "class": "a"}, {"gap_ms": 400000, "class": "shell_read"},
                       {"gap_ms": 0, "class": "vcs"}]}]
    prof, w = M.weighted_profile(sess)
    assert w["shell_read"] == 0.5 and w["other"] == 0.5
    assert prof["restart_post"] == 0.5 * 10 + 0.5 * 40 and prof["resume"] == 0.5 * 1 + 0.5 * 2


def test_max_pause_drops_long_pause_policies(tmp_path, monkeypatch):
    import json
    seen = []
    real = M.evaluate
    monkeypatch.setattr(M, "evaluate", lambda sg, kind, t, k, order, ratio=M.ZRAM_RATIO: seen.append((kind, t, k)) or real(sg, kind, t, k, order, ratio))
    monkeypatch.setattr(M.common, "load_corpus", lambda point: [{"calls": [{"offset_ms": 0, "dur_ms": 10, "gap_ms": 50000, "class": "read"},
                                                                          {"offset_ms": 50010, "dur_ms": 10, "gap_ms": 0, "class": "read"}]}])
    monkeypatch.setattr(M.common, "OUT_TAB", str(tmp_path))
    M.main(["--max-pause-s", "240"])
    assert all(k - t <= 240 for kind, t, k in seen if kind == "pause") and any(kind == "pause" for kind, _, _ in seen)


def test_interp_is_flat_outside_and_linear_between():
    pts = [(60.0, 5.0), (120.0, 10.0), (277.0, 30.0)]
    assert M.interp(pts, 40) == 5.0 and M.interp(pts, 90) == 7.5 and M.interp(pts, 1000) == 30.0


def test_resume_by_age_prices_each_resumed_gap(monkeypatch):
    monkeypatch.setattr(M, "PROFILES", {"x": {"resume": 1.0, "restart_post": 0.0, "restart_pre": 0.0}})
    monkeypatch.setattr(M, "RESUME_BY_AGE", {"x": lambda g: g})  # cost = the gap's age
    sg = [(10.0, [100.0, 200.0, 10.0])]  # four commands; gaps 100 and 200 are resumed under pause 35/300
    r = M.evaluate(sg, "pause", 35, 300, "0")
    assert r["resumes_per_1k"] == 500 and r["added_ms"]["x"] == (100 + 200) / 4


def test_load_resume_by_age_scales_the_pycache_classes(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(M, "PROFILES", {"shell_read": {"resume": 9.0, "restart_post": 70, "restart_pre": 70},
                                        "py_import": {"resume": 57.7, "restart_post": 127, "restart_pre": 205}})
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"trace": {"60": 6, "277": 20}, "py_import_277": 157.7, "part3_py_import": 57.7}))
    f = M.load_resume_by_age(str(p))
    assert f["shell_read"](60) == 6 and f["shell_read"](277) == 20
    assert f["py_import"](35) == 57.7 and abs(f["py_import"](277) - 157.7) < 1e-9 and abs(f["py_import"](156) - 107.7) < 1e-9


def test_resume_by_age_needs_inputs(tmp_path):
    import pytest
    with pytest.raises(SystemExit) as e:
        M.main(["--resume-by-age", str(tmp_path / "r.json")])
    assert e.value.code == 2
