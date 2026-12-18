"""Tests for label.py, the E24 v0.2 "what ran out" label (SPEC §4.2).

Run: python3 -m pytest experiments/e24-density-model/analysis/test_label.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import label  # noqa: E402

PARAMS = {"warmup_s": 100, "window_s": 600, "floor_mb": 1536}
FAR_KB = 20 * 1024 * 1024  # 20 GiB, far above the floor
NEAR_KB = (1536 + 2048) * 1024  # exactly the memory (host) threshold


def sample(t=200, **over):
    s = {"t": t, "mem_available_kb": FAR_KB, "psi_cpu_some_avg10": 0.0, "host_cpu_busy_pct": 50.0}
    s.update(over)
    return s


def record(**over):
    r = {"refusals_by_reason": {}, "memory_abort": False, "memory_events_window": None}
    r.update(over)
    return r


def run(rec=None, samples=None, params=None):
    return label.label(record() if rec is None else rec, PARAMS if params is None else params,
                       [sample()] if samples is None else samples)


def test_host_floor_refusal_is_memory_host():
    assert run(record(refusals_by_reason={"host-memory": 1}))["label"] == "memory_host"


@pytest.mark.parametrize("over", [
    {"refusals_by_reason": {"oom_kill": 1}},
    {"refusals_by_reason": {"oom": 2}},
    {"memory_abort": True},
    {"memory_events_window": {"high": 0, "max": 1, "oom_kill": 0}},
    {"memory_events_window": {"high": 0, "max": 0, "oom_kill": 1}},
])
def test_oom_or_abort_or_events_is_memory_host(over):
    assert run(record(**over))["label"] == "memory_host"


def test_memory_high_throttling_alone_is_not_memory_host():
    out = run(record(memory_events_window={"high": 5, "max": 0, "oom_kill": 0}))
    assert out["label"] == "none"


def test_near_floor_is_memory_host():
    assert run(samples=[sample(mem_available_kb=NEAR_KB)])["label"] == "memory_host"
    assert run(samples=[sample(mem_available_kb=NEAR_KB + 1)])["label"] == "none"


def test_budget_refusal_is_memory_budget():
    assert run(record(refusals_by_reason={"memory-budget": 3}))["label"] == "memory_budget"


def test_host_wins_over_budget_and_cpu():
    out = run(record(refusals_by_reason={"memory-budget": 3, "host-memory": 1}),
              samples=[sample(core_occ_lo=1.0)])
    assert out["label"] == "memory_host"


def test_cpu_by_occupancy_or_psi():
    assert run(samples=[sample(core_occ_lo=0.80)])["label"] == "cpu"
    assert run(samples=[sample(core_occ_lo=0.7999)])["label"] == "none"
    assert run(samples=[sample(psi_cpu_some_avg10=1.0)])["label"] == "cpu"
    assert run(samples=[sample(psi_cpu_some_avg10=0.99)])["label"] == "none"


def test_occupancy_is_a_window_mean():
    # mean of [0.0, 1, 1, 1, 1] is exactly 0.8: cpu, though one sample is idle
    samples = [sample(t=200 + i, core_occ_lo=v) for i, v in enumerate([0.0, 1.0, 1.0, 1.0, 1.0])]
    assert run(samples=samples)["label"] == "cpu"


def test_missing_values_are_skipped_not_zero():
    # the second sample has no core_occ_lo: the mean is 1.0 over the first alone, not 0.5
    samples = [sample(t=200, core_occ_lo=1.0), sample(t=300)]
    out = run(samples=samples)
    assert out["label"] == "cpu"
    assert out["evidence"]["core_occ_lo_mean"] == pytest.approx(1.0)


def test_no_occupancy_data_leaves_psi_to_label_cpu():
    out = run(samples=[sample(psi_cpu_some_avg10=1.0)])
    assert out["label"] == "cpu"
    assert out["evidence"]["core_occ_lo_mean"] is None


def test_none_fills_evidence():
    samples = [
        sample(t=200, mem_available_kb=10 * 1024 * 1024, core_occ_lo=0.5, core_occ_hi=0.6,
               psi_cpu_some_avg10=0.2, host_cpu_busy_pct=40.0),
        sample(t=300, mem_available_kb=8 * 1024 * 1024, core_occ_lo=0.7, core_occ_hi=0.8,
               psi_cpu_some_avg10=0.4, host_cpu_busy_pct=60.0),
    ]
    out = run(samples=samples)
    assert out["label"] == "none"
    ev = out["evidence"]
    assert ev["min_mem_available_mib"] == pytest.approx(8192.0)
    assert ev["core_occ_lo_mean"] == pytest.approx(0.6)
    assert ev["core_occ_hi_mean"] == pytest.approx(0.7)
    assert ev["psi_cpu_p95"] == pytest.approx(0.4)
    assert ev["host_cpu_mean"] == pytest.approx(50.0)
    assert ev["refusals_by_reason"] == {}


def test_empty_window_evidence_is_none():
    out = run(samples=[])
    assert out["label"] == "none"
    assert out["evidence"]["min_mem_available_mib"] is None
    assert out["evidence"]["psi_cpu_p95"] is None
    assert out["evidence"]["host_cpu_mean"] is None


@pytest.mark.parametrize("t, expected", [
    (PARAMS["warmup_s"] - 1, "none"),
    (PARAMS["warmup_s"], "memory_host"),
    (PARAMS["warmup_s"] + PARAMS["window_s"], "memory_host"),
    (PARAMS["warmup_s"] + PARAMS["window_s"] + 1, "none"),
])
def test_samples_outside_window_ignored(t, expected):
    assert run(samples=[sample(t=t, mem_available_kb=NEAR_KB)])["label"] == expected


def test_sample_without_time_is_ignored():
    s = sample(mem_available_kb=NEAR_KB)
    del s["t"]
    assert run(samples=[s])["label"] == "none"
