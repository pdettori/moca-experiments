"""Tests for make_predictions.py's rules (pytest), on synthetic distributions."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import make_predictions as M  # noqa: E402


def test_range_is_the_smallest_contiguous_run_reaching_80_percent():
    run, acc, mode = M.nmax_range({96: 0.1, 128: 0.75, 160: 0.15})
    assert run == [128, 160] and abs(acc - 0.9) < 1e-9 and mode == 128
    run, _, _ = M.nmax_range({128: 0.92, 160: 0.08})
    assert run == [128]


def test_range_ties_prefer_more_mass_then_lower():
    run, acc, _ = M.nmax_range({80: 0.4, 96: 0.4, 128: 0.2})
    assert run == [80, 96] and abs(acc - 0.8) < 1e-9
    run, _, _ = M.nmax_range({80: 0.1, 96: 0.45, 128: 0.45})
    assert run == [96, 128]


def test_below_and_censored_outcomes_order_and_count():
    d = {M.BELOW: 0.5, 56: 0.4, (">=", 512): 0.1}
    run, _, mode = M.nmax_range(d)
    assert run == [M.BELOW, 56] and mode == M.BELOW
    assert M.numeric(M.BELOW, 56) == 48 and M.numeric((">=", 512), 56) == 512


def test_ratio_range_on_independent_draws():
    lo, hi = M.ratio_range({128: 1.0}, 56, {128: 0.5, 160: 0.5}, 80)
    assert (lo, hi) == (0.8, 1.0)


def test_movement_claims_the_modal_sign_only_when_the_others_are_below_20_percent():
    claim, p = M.movement({128: 0.92, 64: 0.08}, 56, 80)
    assert claim == "rises" and abs(p["rises"] - 0.92) < 1e-9
    claim, _ = M.movement({128: 0.75, 160: 0.25}, 80, 128)
    assert claim is None  # stays 0.75, rises 0.25
    claim, _ = M.movement({128: 0.85, 160: 0.15}, 80, 128)
    assert claim == "stays"


def test_outcomes_parse_predict_distribution_keys():
    d = M.outcomes({"n_tail": {"distribution": {"below": 0.1, "128": 0.5, ">=512": 0.4}}})
    assert d == {M.BELOW: 0.1, 128: 0.5, (">=", 512): 0.4}
