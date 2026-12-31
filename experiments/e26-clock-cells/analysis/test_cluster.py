"""Tests for cluster.py: E26 SPEC §4's session-cluster reading, N* and equivalence."""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cluster as C  # noqa: E402

BASE = {"class_medians": {}, "global_median_ms": 0}  # m_class 0: slowdown = observed / planned


def call(trace, s, cls="build", planned=1000, in_window=True, status="ok"):
    """A long call of slowdown s against BASE (no trace key when trace is None)."""
    c = {"session": "s-%s" % trace, "class": cls, "planned_dur_ms": planned, "tail_ms": 0,
         "observed_ms": s * planned, "status": status, "in_window": in_window}
    if trace is not None:
        c["trace"] = trace
    return c


def two_traces():
    return {1: [call("t1", 1.0) for _ in range(50)] + [call("t2", 2.0) for _ in range(50)]}


def test_constants():
    assert (C.MIN_CLASS, C.DRAWS, C.SEED, C.CI, C.EQ_CI, C.DELTA) == (100, 1000, 1, (2.5, 97.5), (5, 95), 0.05)


def test_cluster_groups_count_only_window_ok_long_calls():
    calls = {1: [call("t1", 1.1), call("t1", 9.0, in_window=False), call("t1", 9.0, status="error"),
                 call("t1", 9.0, planned=999)]}
    assert C.cluster_groups(calls, BASE) == {"pooled": {(1, "t1"): [1.1]}}


def test_clusters_resample_whole_traces():
    groups = C.cluster_groups(two_traces(), BASE)
    rng = random.Random(C.SEED)
    for _ in range(200):
        vals = C._draw(groups, rng)["build"]  # 100 calls: a class of its own
        assert len(vals) == 100
        ones, twos = vals.count(1.0), vals.count(2.0)
        assert ones + twos == 100 and ones in (0, 50, 100), "a draw split a trace"
    r = C.cluster_reading(two_traces(), BASE)
    assert r["lo"] <= 1.0 <= r["hi"] and r["lo"] <= 2.0 <= r["hi"]
    assert r["clusters"] == 2 and r["calls"] == 100
    assert r["call_hi"] - r["call_lo"] < r["hi"] - r["lo"]


def test_cluster_within_seed():
    calls = {7: [call("t", 1.1)], 8: [call("t", 1.2)]}
    groups = C.cluster_groups(calls, BASE)
    assert groups == {"pooled": {(7, "t"): [1.1], (8, "t"): [1.2]}}


def test_cluster_draw_keeps_each_seeds_cluster_count():
    calls = {7: [call("a", 1.0), call("b", 1.0), call("c", 1.0)], 8: [call("d", 3.0)]}
    groups = C.cluster_groups(calls, BASE)
    rng = random.Random(C.SEED)
    for _ in range(100):
        vals = C._draw(groups, rng)["pooled"]
        assert sorted(vals) == [1.0, 1.0, 1.0, 3.0]  # seed 8's one cluster is never replaced by seed 7's


def test_cluster_reading_without_trace_is_unread():
    assert C.cluster_reading({1: [call(None, 1.1) for _ in range(10)]}, BASE) is None
    mixed = {1: [call("t1", 1.1), call(None, 1.1)]}
    assert C.cluster_reading(mixed, BASE) is None
    assert C.cluster_reading({1: [call("t1", 1.1, planned=10)]}, BASE) is None  # no long call


def test_single_cluster_group_reads_within_noise():
    r = C.cluster_reading({1: [call("t1", 1.30) for _ in range(30)]}, BASE)
    assert r["p95"] == 1.30
    assert r["reading"] == "within noise"
    assert r["lo"] is None and r["hi"] is None
    assert r["clusters"] == 1


def test_reading_is_deterministic():
    calls = {1: [call("t%d" % (i % 7), 1.0 + (i % 13) / 20.0) for i in range(140)],
             2: [call("u%d" % (i % 5), 1.1 + (i % 11) / 25.0, cls="test") for i in range(120)]}
    assert C.cluster_reading(calls, BASE) == C.cluster_reading(calls, BASE)


def test_cluster_reading_verdicts():
    hold = {1: [call("t%d" % i, 1.0 + i / 1000.0) for i in range(40)]}
    fail = {1: [call("t%d" % i, 1.5 + i / 1000.0) for i in range(40)]}
    assert C.cluster_reading(hold, BASE)["reading"] == "hold"
    assert C.cluster_reading(fail, BASE)["reading"] == "fail"


def test_n_star_linear():
    assert C.n_star([(192, 1.20), (256, 1.30)]) == {"n": 224.0, "censored": None}
    assert C.n_star([(256, 1.30), (192, 1.20)]) == {"n": 224.0, "censored": None}  # sorted by N


def test_n_star_censored_both_sides():
    assert C.n_star([(192, 1.10), (256, 1.20), (320, 1.25)]) == {"n": None, "censored": ">="}
    assert C.n_star([(192, 1.26), (256, 1.40)]) == {"n": None, "censored": "<"}


def rung(level, traces=20, calls=10):
    """One seed's calls whose worst p95 is near level, spread over traces."""
    return ({1: [call("t%d" % t, level + (t % 5) / 1000.0) for t in range(traces) for _ in range(calls)]}, BASE)


def test_n_star_interval_brackets_point():
    out = C.n_star_interval({192: rung(1.20), 256: rung(1.30)})
    assert out["censored"] is None
    assert 220 < out["n"] < 230
    assert out["lo"] <= out["n"] <= out["hi"]


def test_n_star_interval_censored():
    out = C.n_star_interval({192: rung(1.10), 256: rung(1.15)})
    assert out["n"] is None and out["censored"] == ">="
    assert out["lo"] == out["hi"] == 256  # censored draws count at the ladder end


def test_n_star_interval_unread_rung():
    out = C.n_star_interval({192: rung(1.20), 256: ({1: [call(None, 1.3)]}, BASE)})
    assert out["n"] is None and out["lo"] is None and out["hi"] is None


def spread(shift):
    """Wide clusters: trace t's calls all at 1.0 + t/50 + shift."""
    return ({1: [call("t%d" % t, 1.0 + t / 50.0 + shift) for t in range(20) for _ in range(10)]}, BASE)


def test_equivalence_readings():
    a = rung(1.10)
    assert C.equivalence(a, a)["reading"] == "equivalent"
    b = ({1: [dict(c, observed_ms=c["observed_ms"] + 0.20 * c["planned_dur_ms"]) for c in a[0][1]]}, BASE)
    e = C.equivalence(a, b)
    assert e["reading"] == "a_ahead" and abs(e["diff"] + 0.20) < 1e-9
    assert C.equivalence(b, a)["reading"] == "b_ahead"
    w = C.equivalence(spread(0.0), spread(0.05))
    assert w["reading"] == "inconclusive"
    assert w["lo"] < -C.DELTA < w["hi"]


def test_one_trace_per_seed_reads_within_noise():
    r = C.cluster_reading({7: [call("t", 1.10)], 8: [call("t", 1.12)]}, BASE)
    assert r["clusters"] == 2
    assert r["reading"] == "within noise"
    assert r["lo"] is None and r["hi"] is None


def test_single_cluster_minor_group_does_not_mask_reading():
    calls = {1: [call("t%d" % t, 1.6) for t in range(40) for _ in range(3)] + [call("t0", 1.0, cls="odd")]}
    r = C.cluster_reading(calls, BASE)
    assert r["group"] == "build" and r["p95"] == 1.6
    assert r["reading"] == "fail"
    assert r["lo"] is not None and r["hi"] is not None


def one_trace_rungs(level):
    return ({7: [call("t", level)], 8: [call("t", level)]}, BASE)


def test_n_star_interval_without_interval_has_no_bounds():
    out = C.n_star_interval({192: one_trace_rungs(1.20), 256: rung(1.30)})
    assert 220 < out["n"] < 230 and out["censored"] is None
    assert out["lo"] is None and out["hi"] is None


def test_equivalence_without_interval_is_inconclusive():
    e = C.equivalence(one_trace_rungs(1.10), one_trace_rungs(1.10))
    assert e["reading"] == "inconclusive"
    assert e["diff"] == 0.0 and e["lo"] is None and e["hi"] is None
