"""Tests for analysis/metrics.py (pytest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import metrics  # noqa: E402


def test_vmm_cpu_per_vm_hour():
    samples = [{"t": t, "vms": [{"vm_id": "vm-1", "cpu_ticks": 1000 + 10 * (t - 100)},
                                {"vm_id": "vm-9", "cpu_ticks": 5}]} for t in range(100, 3701, 5)]
    m = metrics.vmm_cpu(samples, {"vm-1"}, 100, 3700, clk_tck=100)
    # vm-1: 10 ticks a second = 0.1 CPU-s a second = 360 CPU-s per VM-hour; vm-9 is not a lease VM
    assert m["vms"] == 1 and abs(m["per_vm_hour"] - 360.0) < 1e-6


def test_host_busy_and_thp():
    hs = [{"ts": 10, "host_cpu_busy_pct": 4.0}, {"ts": 20, "host_cpu_busy_pct": 6.0}, {"ts": 99, "host_cpu_busy_pct": 50.0}]
    assert metrics.host_busy(hs, 0, 30) == 5.0
    ss = [{"vmstat": {"thp_split_page": 1, "thp_split_pmd": 0}}, {"vmstat": {"thp_split_page": 3, "thp_split_pmd": 1}}]
    assert metrics.thp_splits(ss) == 3 and metrics.thp_splits([{}]) is None
