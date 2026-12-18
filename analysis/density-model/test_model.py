"""Tests for model.py (pytest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import model as M  # noqa: E402

PARAMS = {"a": 2.0, "b": 0.5, "k_exec": 1.0, "k_lease": 0.25}


def test_sigma_form():
    # u = 9.6 / 96 = 0.1, h = 48 / 96 = 0.5
    assert abs(M.sigma(PARAMS, "resident", 9.6, 48) - 0.01 * (2.0 + 0.25)) < 1e-12
    assert abs(M.sigma(PARAMS, "per-exec", 9.6, 48) - 0.01 * (2.0 + 0.25 + 1.0)) < 1e-12
    assert abs(M.sigma(PARAMS, "lease", 9.6, 48) - 0.01 * (2.0 + 0.25 + 0.25)) < 1e-12


def test_live_vms_by_kind():
    ev = {"running": 10.0, "held_vms": 40.0}
    assert M.live_vms("per-exec", ev) == 10.0 + M.STANDBY_DEPTH
    assert M.live_vms("resident", ev) == 40.0 and M.live_vms("lease", ev) == 40.0


def test_walk_ladder_stops_at_the_first_failure_or_gap():
    ladder = [8, 16, 24, 32]
    assert M.walk_ladder(ladder, {8: 100, 16: 200, 24: 400, 32: 100}, 345) == 16
    assert M.walk_ladder(ladder, {8: 100, 24: 100}, 345) == 8
    assert M.walk_ladder(ladder, {8: 400}, 345) is None


def test_n_max_takes_the_smallest_term_at_ladder_resolution():
    n, bind, _ = M.n_max(96, 1000.0, 4000.0, [64, 80, 96, 128])
    assert (n, bind) == (96, "tail")
    n, bind, _ = M.n_max(1024, 100.0, 4000.0, [64, 80, 96, 128])
    assert (n, bind) == (96, "cpu")


def test_capacity_terms():
    assert abs(M.n_cpu(0.09) - 0.9 * 96 / 0.09) < 1e-9
    assert M.n_mem(1536 + 1000, 10) == 100
