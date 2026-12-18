"""Tests for rule.py, the E24 v0.2 "holds N" rule (SPEC §4.1).

Run: python3 -m pytest experiments/e24-density-model/analysis/test_rule.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rule  # noqa: E402

BASELINE = {"class_medians": {"test": 100, "read": 20}, "global_median_ms": 50}
OK = {"no_failures": True, "no_refusals": True, "pace": True, "added_latency": True}


def record(**over):
    r = {"conditions": dict(OK), "p95_excess_ms": 10.0, "excess_limit_ms": 50.0}
    r.update(over)
    return r


def call(cls, planned, observed, status="ok", in_window=True, tail_ms=0):
    return {"class": cls, "planned_dur_ms": planned, "tail_ms": tail_ms, "observed_ms": observed,
            "status": status, "in_window": in_window}


def long_at(cls, slowdown, planned=10000):
    """A long call whose slowdown against BASELINE is `slowdown`."""
    m = BASELINE["class_medians"].get(cls, BASELINE["global_median_ms"])
    return call(cls, planned, slowdown * (planned + m))


def short_at(cls, excess, planned=500):
    """A sub-second call whose added latency minus its class median is `excess` ms."""
    m = BASELINE["class_medians"].get(cls, BASELINE["global_median_ms"])
    return call(cls, planned, planned + m + excess)


def judge(calls, rec=None):
    return rule.judge_rule(rec or record(), calls, BASELINE)


def test_constants():
    assert (rule.TAIL_MAX, rule.LONG_MS, rule.MIN_CLASS_LONG, rule.SHORT_ADDED_MAX_MS) == (1.25, 1000, 20, 250)


def test_slowdown_uses_class_median():
    out = judge([call("test", 10000, 12600)])
    assert out["tail"]["pooled"]["n"] == 1
    assert out["tail"]["pooled"]["p95"] == pytest.approx(12600 / 10100)
    # a class with no N=1 median falls back to the global median
    out = judge([call("vcs", 10000, 12600)])
    assert out["tail"]["pooled"]["p95"] == pytest.approx(12600 / 10050)
    # tail_ms is subtracted from planned (older runs slept it after End)
    out = judge([call("test", 10000, 12600, tail_ms=2000)])
    assert out["tail"]["pooled"]["p95"] == pytest.approx(12600 / 8100)


def test_tail_limit_inclusive():
    out = judge([long_at("test", 1.25) for _ in range(20)])
    assert out["tail"]["test"] == {"n": 20, "p95": 1.25}
    assert out["rules"]["tail_slowdown"] is True
    assert out["holds"] is True
    # nearest-rank p95 of 20 is the 19th value: one outlier above it does not count
    out = judge([long_at("test", 1.25) for _ in range(19)] + [long_at("test", 5.0)])
    assert out["rules"]["tail_slowdown"] is True
    # 1.2501 at the p95 rank fails
    calls = [long_at("test", 1.25) for _ in range(18)] + [long_at("test", 1.2501), long_at("test", 5.0)]
    out = judge(calls)
    assert out["tail"]["test"]["p95"] == pytest.approx(1.2501)
    assert out["worst_tail_p95"] == pytest.approx(1.2501)
    assert out["rules"]["tail_slowdown"] is False
    assert out["holds"] is False


def test_small_classes_pooled():
    calls = [long_at("vcs", 1.0) for _ in range(19)] + [long_at("build", 1.0) for _ in range(19)]
    out = judge(calls)
    assert set(out["tail"]) == {"pooled"}
    assert out["tail"]["pooled"]["n"] == 38
    # a class with 20 is judged alone; the pool is judged too, and one failing group fails the rule
    calls = ([long_at("test", 1.1) for _ in range(20)]
             + [long_at("vcs", 1.3) for _ in range(19)] + [long_at("build", 1.0) for _ in range(19)])
    out = judge(calls)
    assert set(out["tail"]) == {"test", "pooled"}
    assert out["tail"]["test"]["n"] == 20
    assert out["tail"]["test"]["p95"] == pytest.approx(1.1)
    assert out["tail"]["pooled"]["n"] == 38
    assert out["tail"]["pooled"]["p95"] == pytest.approx(1.3)
    assert out["worst_tail_p95"] == pytest.approx(1.3)
    assert out["rules"]["tail_slowdown"] is False
    # a pool smaller than 20 is still judged (it is the remainder)
    out = judge([long_at("test", 1.0) for _ in range(20)] + [long_at("vcs", 1.3)])
    assert out["tail"]["pooled"] == {"n": 1, "p95": pytest.approx(1.3)}
    assert out["rules"]["tail_slowdown"] is False
    # no pool at all: the key is omitted
    out = judge([long_at("test", 1.0) for _ in range(20)])
    assert "pooled" not in out["tail"]


def test_long_short_boundary_is_planned_1s():
    out = judge([call("read", 1000, 1500), call("read", 999, 1000)])
    assert out["tail"]["pooled"]["n"] == 1
    assert out["short"]["n"] == 1


def test_short_added_limit():
    out = judge([short_at("read", 250) for _ in range(20)])
    assert out["short"] == {"n": 20, "p95_ms": pytest.approx(250)}
    assert out["rules"]["short_added"] is True
    assert out["holds"] is True
    out = judge([short_at("read", 251) for _ in range(20)])
    assert out["short"]["p95_ms"] == pytest.approx(251)
    assert out["rules"]["short_added"] is False
    assert out["holds"] is False
    # short added uses the global median for a class with none
    out = judge([call("vcs", 500, 500 + 50 + 250)])
    assert out["short"]["p95_ms"] == pytest.approx(250)


def test_only_window_ok_calls_count():
    calls = [long_at("test", 1.0), long_at("test", 9.0) | {"status": "err"},
             long_at("test", 9.0) | {"in_window": False}, short_at("read", 999) | {"status": "err"}]
    out = judge(calls)
    assert out["tail"]["pooled"] == {"n": 1, "p95": pytest.approx(1.0)}
    assert out["short"] == {"n": 0, "p95_ms": None}


@pytest.mark.parametrize("cond", ["no_failures", "no_refusals", "pace"])
def test_conditions_1_to_3_come_from_record(cond):
    rec = record(conditions=dict(OK, **{cond: False}))
    out = judge([long_at("test", 1.0) for _ in range(20)] + [short_at("read", 0)], rec)
    assert out["rules"][cond] is False
    assert out["rules"]["tail_slowdown"] is True and out["rules"]["short_added"] is True
    assert out["holds"] is False
    # and true conditions are not re-derived from the calls (an err call here is not a failure)
    out = judge([long_at("test", 1.0) | {"status": "err"}])
    assert out["rules"]["no_failures"] is True


def test_empty_populations_are_reported_not_passed():
    out = judge([short_at("read", 0)])
    assert out["rules"]["tail_slowdown"] is None
    assert out["tail"] == {}
    assert out["worst_tail_p95"] is None
    assert "tail_slowdown" in out["unjudged"]
    assert out["holds"] is True
    out = judge([short_at("read", 0)], record(conditions=dict(OK, pace=False)))
    assert out["holds"] is False
    out = judge([long_at("test", 1.0)])
    assert out["rules"]["short_added"] is None
    assert out["unjudged"] == ["short_added"]
    out = judge([])
    assert out["unjudged"] == ["tail_slowdown", "short_added"]
    for reason in ("empty_window", "corpus_join_miss"):
        out = judge([long_at("test", 1.0), short_at("read", 0)], record(reason=reason))
        assert out["holds"] is False
        assert out["reason"] == reason
    assert "reason" not in judge([long_at("test", 1.0)])


def test_e15_condition4_echoed():
    rec = record(p95_excess_ms=123.4, excess_limit_ms=100.0, conditions=dict(OK, added_latency=False))
    out = judge([long_at("test", 1.0) for _ in range(20)], rec)
    assert out["e15_condition4"] == {"p95_excess_ms": 123.4, "limit_ms": 100.0, "pass": False}
    assert out["holds"] is True  # continuity only, not a verdict
