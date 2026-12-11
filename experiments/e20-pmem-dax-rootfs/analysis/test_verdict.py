"""Tests for analysis/verdict.py (pytest)."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import verdict  # noqa: E402


def rung(host15, host45, xc=1.0, lat=None, restore=60.0, total=1000.0, skew=0, pif=500.0):
    lat = lat or {"py_import": {"first": {"p95": 1000, "median": 800}, "second": {"p95": 500, "median": 400},
                                "all": {"median": 500}, "post_idle_first": {"median": pif}}}
    return {"calls_in_window": 100, "ok_in_window": 100, "crosscheck": {"ratio": xc}, "host_total_mib": total,
            "restore_ms": {"p95": restore}, "latency": lat,
            "readings": {"plus15": {"host_per_vm_mib": {"mean": host15}, "skew_over_100mib": skew},
                         "plus45": {"host_per_vm_mib": {"mean": host45}}}}


P1 = {"cells": {"a": {"n": 10, "ok": 10}},
      "checks": {"criterion2_n1": [{"ok": True}], "control_nodax": [{"ok": True}], "prediction6": {"ok": True}}}


def fast(r, f):
    import copy
    r = copy.deepcopy(r)
    for c in r["latency"].values():
        for k in c:
            for kk in c[k]:
                c[k][kk] *= f
    return r


def test_all_hold():
    blk = rung(200, 180)
    pin = rung(130, 120)
    rungs = {1: blk, 2: fast(blk, 0.8), 3: blk, 4: pin, 5: rung(125, 118), 6: rung(131, 121, skew=3, total=990)}
    rungs[2]["latency"]["py_grep"] = {"all": {"median": 260}, "first": {"p95": 1}, "second": {"p95": 1}}
    rungs[1]["latency"]["py_grep"] = {"all": {"median": 400}, "first": {"p95": 1}, "second": {"p95": 1}}
    v = verdict.judge(P1, rungs)
    assert v["criterion1"]["ok"] and abs(v["criterion1"]["saving"] - 0.35) < 1e-9
    assert v["criterion1b"]["ok"] and v["criterion2"]["ok"] and v["criterion3"]["ok"]
    assert v["control_pin"]["ok"] and v["predictions"][1]["held"] and v["predictions"][8]["held"]
    assert v["predictions"][4]["held"]  # import gain 0.2, grep gain 0.35


def test_crosscheck_failure_means_no_verdict():
    rungs = {3: rung(200, 180, xc=1.2), 4: rung(100, 100)}
    v = verdict.judge(P1, rungs)
    assert v["criterion1"]["ok"] is None and "no verdict" in v["criterion1"]["note"]


def test_latency_and_restore_bars():
    blk = rung(200, 180, restore=60.0)
    slow = fast(blk, 1.06)
    slow["restore_ms"]["p95"] = 64.9  # +4.9 ms: under the 5 ms floor though over 5%
    v = verdict.judge(P1, {1: blk, 2: slow, 3: blk, 4: blk})
    assert v["criterion2"]["restore_sbx_ok"] and not v["criterion2"]["n128_ok"]
    assert v["criterion2"]["ok"] is False
    slow["restore_ms"]["p95"] = 65.1
    assert verdict.judge(P1, {1: blk, 2: slow, 3: blk, 4: blk})["criterion2"]["restore_sbx_ok"] is False


def test_missing_data_is_no_data():
    v = verdict.judge(None, {})
    assert v["criterion1"]["ok"] is None and v["criterion3"]["ok"] is None
    assert "no data" in verdict.markdown(v)
