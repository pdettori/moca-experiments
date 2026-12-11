"""Tests for analysis/verdict.py (pytest)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import verdict  # noqa: E402


def rung(h15, h45, xc=1.0, lat=None, restore=60.0, cpu=100.0, busy=5.0, thp=0):
    return {"calls_in_window": 50, "ok_in_window": 50, "crosscheck": {"ratio": xc}, "restore_ms": {"p95": restore},
            "latency": lat or {"py_import": {"first": {"p95": 900}, "second": {"p95": 500}}},
            "readings": {"plus15": {"host_per_vm_mib": {"mean": h15}}, "plus45": {"host_per_vm_mib": {"mean": h45}}},
            "vmm_cpu": {"per_vm_hour": cpu}, "host_cpu_busy_pct_mean": busy, "thp_splits": thp}


def p1cell(tmp, rel, first, second):
    d = tmp.joinpath(*rel.split("/"))
    d.mkdir(parents=True)
    ss = [{"first_send": i, "ok": True, "first_ms": first, "second_ms": second,
           "readings": {"peak": None, "plus15": None, "plus45": None, "tail": None}} for i in range(11)]
    (d / "readings.json").write_text(json.dumps({"sessions": ss}))


def setup(tmp):
    p1cell(tmp, "baked/o-def/ship-300/py_import", 800, 450)
    p1cell(tmp, "baked/o-0/ship-300/py_import", 810, 451.5)  # +1.25% and +1.5 ms
    p1cell(tmp, "baked/o-def/sbx/py_short", 20, 20)
    p1cell(tmp, "baked/o-0/sbx/py_short", 21.9, 20)  # +9.5% but +1.9 ms: the floor passes it
    return str(tmp)


def test_all_hold(tmp_path):
    p1 = setup(tmp_path)
    rungs = {1: rung(400, 344), 2: rung(300, 200), 3: rung(280, 170, cpu=104, busy=5.5), 4: rung(0, 0), 5: rung(0, 0)}
    v = verdict.judge(p1, rungs, {"readings": {"plus45": {"host_per_vm_mib": {"mean": 344.4}}}})
    assert v["criterion1"]["ok"] and abs(v["criterion1"]["saving_plus45"] - (1 - 170 / 344)) < 1e-9
    assert v["criterion2"]["ok"] and v["criterion3"]["ok"] and v["criterion4"]["ok"]
    assert v["control_repeatability"]["ok"] and v["predictions"][2]["held"]  # saving 0.506
    assert v["predictions"][3]["held"]  # (344 - 200) / (344 - 170) = 0.83
    assert v["predictions"][5]["held"] and v["predictions"][6]["held"]


def test_floor_and_failures(tmp_path):
    p1 = setup(tmp_path)
    slow = {"py_shmem": {"first": {"p95": 30.0}, "second": {"p95": 30.0}}}
    base = {"py_shmem": {"first": {"p95": 27.0}, "second": {"p95": 27.0}}}  # +11% and +3 ms: fails
    rungs = {1: rung(400, 344, lat=base), 2: rung(300, 200), 3: rung(280, 170, lat=slow), 4: rung(0, 0), 5: rung(0, 0)}
    v = verdict.judge(p1, rungs, {})
    assert v["criterion2"]["ok"] is False and v["control_repeatability"]["ok"] is None


def test_crosscheck_blocks_criterion1(tmp_path):
    rungs = {1: rung(400, 344, xc=1.2), 2: rung(300, 200), 3: rung(280, 170)}
    v = verdict.judge(None, rungs, {})
    assert v["criterion1"]["ok"] is None and v["criterion4"]["ok"] is None
