"""Tests for tail.py (pytest)."""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(__file__))
import tail as T  # noqa: E402


def row(cls, run, obs, cpu=None, dur=None):
    return {"class": cls, "run_ms": float(run), "observed_ms": float(obs), "cpu_ms": float(cpu if cpu else run),
            "dur_ms": float(dur if dur else run)}


def test_run_bins():
    assert [T.run_bin(x) for x in (0, 99, 100, 999, 1000, 29999, 30000, 1e7)] == [0, 0, 1, 2, 3, 5, 6, 6]


def test_zeta_short_is_ms_long_is_relative_to_run_plus_overhead():
    short = [row("shell_read", 50, 100) for _ in range(20)]  # +50 ms overhead
    long_ = [row("interpreter", 20000, 20000 + 10 + 200) for _ in range(20)] + [row("x", 50, 60)] * 20
    z = T.Zeta(short, long_)
    assert z.overhead_median == 50
    assert z.long_source_overhead_median == 10
    rng = random.Random(1)
    assert z.draw("shell_read", 50, rng) == 50
    # a 40 s interpreter call: this arm's overhead (50) + (200 / 20000) * 40000
    assert abs(z.draw("interpreter", 40000, rng) - (50 + 400)) < 1e-9


def test_zeta_falls_back_to_the_all_class_pool_and_never_mixes_ms_with_relative():
    short = [row("a", 50, 70) for _ in range(20)]
    long_ = [row("b", 5000, 5050) for _ in range(20)] + [row("c", 50, 50)] * 20
    z = T.Zeta(short, long_)
    rng = random.Random(1)
    assert z.draw("unknown", 50, rng) == 20  # all-class short pool of its bin
    # bin 30000+ is empty: falls back to the nearest relative bin below (3000), never to a ms bin
    assert abs(z.draw("unknown", 60000, rng) - (20 + 0.01 * 60000)) < 1e-9


def test_rung_sigma_recovers_a_planted_slowdown():
    short = [row("x", 50, 50) for _ in range(20)]
    z = T.Zeta(short, short + [row("interpreter", 40000, 40000) for _ in range(20)])
    rows = [row("interpreter", 40000, 40000 * 1.03) for _ in range(9)] + [row("shell_read", 40000, 1)]
    s, n = T.rung_sigma(rows, z)
    assert n == 9 and abs(s - 0.03) < 1e-12  # shell_read is not a faithful class


def test_predict_p95_with_no_slowdown_is_the_shortfall_plus_zeta_minus_the_class_median():
    short = [row("x", 50, 60) for _ in range(20)]  # +10 ms
    z = T.Zeta(short, short + [row("y", 2000, 2010)] * 20)
    calls = [{"class": "x", "run_ms": 50.0, "cpu_ms": 50.0, "dur_ms": 70.0} for _ in range(100)]
    med, lo, hi = T.predict_p95(calls, 0.0, z, [[1.0]] * 3, {"x": 5.0}, 0.0, reps=5)
    assert med == lo == hi == (50 - 70) + 10 - 5


def test_predict_p95_scales_with_sigma_on_long_calls():
    short = [row("x", 50, 50) for _ in range(20)]
    z = T.Zeta(short, short + [row("y", 2000, 2000)] * 20)
    calls = [{"class": "interpreter", "run_ms": 100000.0, "cpu_ms": 100000.0, "dur_ms": 100000.0}] * 100
    med, _, _ = T.predict_p95(calls, 0.02, z, [[1.0]] * 3, {}, 0.0, reps=3)
    assert abs(med - 2000.0) < 1e-6


def test_xi_pools_only_take_calls_whose_expected_slowdown_clears_the_noise():
    short = [row("x", 50, 50) for _ in range(20)]
    z = T.Zeta(short, short + [row("interpreter", 2000, 2000)] * 20)
    big = [row("interpreter", 40000, 40000 + 0.02 * 40000 * 1.25)]  # sigma*cpu = 800 ms -> kept, xi 1.25
    small = [row("interpreter", 2000, 2000 + 0.02 * 2000 * 9)]  # sigma*cpu = 40 ms -> dropped
    pools = T.xi_pools([(big + small, 0.02)], z)
    assert pools[2] == [1.25] and pools[0] == []


def test_percentile_is_nearest_rank_like_holds():
    assert T.percentile(list(range(1, 101)), 95) == 95
    assert T.percentile([5], 95) == 5
