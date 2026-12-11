"""Tests for analysis/phase1_summary.py (pytest)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import phase1_summary as p1  # noqa: E402

MIB = 1 << 20


def cell(tmp, rel, firsts, seconds, own15, own45=None):
    d = tmp.joinpath(*rel.split("/"))
    d.mkdir(parents=True)
    ss = []
    for i, (f, s) in enumerate(zip(firsts, seconds)):
        ss.append({"first_send": 1000 + i, "ok": True, "first_ms": f, "second_ms": s, "readings": {
            "peak": {"own": own15 * MIB}, "plus15": {"own": own15 * MIB},
            "plus45": {"own": (own45 or own15) * MIB} if own45 is not False else None, "tail": None}})
    (d / "readings.json").write_text(json.dumps({"arm": rel, "sessions": ss}))


def test_warmup_dropped_and_nearest_rank_p95(tmp_path):
    # session 0 (the warm-up, 9999 ms) is dropped; ten samples 100..1000
    cell(tmp_path, "baked/blk/sbx/py_import", [9999] + list(range(100, 1001, 100)), [50] * 11, 100)
    st = p1.load(str(tmp_path))[("baked", "blk", "sbx", "py_import")]
    assert st["n"] == 10 and st["first_ms"]["p95"] == 1000 and st["first_ms"]["median"] == 550
    # per-Exec: only the peak reading exists (SPEC §5)
    assert st["own_mib"]["peak"] == 100 and st["own_mib"]["plus15"] is None and st["own_n"]["plus15"] == 0


def test_checks(tmp_path):
    cell(tmp_path, "baked/blk/sbx/py_import", [1] + [100] * 10, [1] + [100] * 10, 100)
    cell(tmp_path, "baked/pmem-dax-pin/sbx/py_import", [1] + [104] * 10, [1] + [106] * 10, 50)
    cell(tmp_path, "baked/pmem-nodax/sbx/py_import", [1] + [100] * 10, [1] + [100] * 10, 111)
    cell(tmp_path, "orig/blk/ship-300/py_import", [1] * 11, [1] * 11, 200)
    cell(tmp_path, "orig/pmem-dax-pin/ship-300/py_import", [1] * 11, [1] * 11, 186)
    ck = p1.checks(p1.load(str(tmp_path)))
    c2 = {(r["call"]): r for r in ck["criterion2_n1"]}
    assert c2["first"]["ok"] and not c2["second"]["ok"]  # 1.04 passes, 1.06 fails
    assert all(not r["ok"] for r in ck["control_nodax"] if r["reading"] == "plus15")  # 1.11 is out
    assert round(ck["prediction6"]["saving"], 3) == 0.07 and ck["prediction6"]["ok"]
    assert "| baked | blk | sbx | py_import | 10 | 10 |" in p1.markdown(p1.load(str(tmp_path)), ck)
