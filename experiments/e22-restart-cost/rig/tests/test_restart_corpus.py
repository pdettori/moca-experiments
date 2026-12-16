"""Tests for rig/restart_corpus.py (pytest)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import restart_corpus as rc  # noqa: E402


def source(tmp):
    calls = [{"i": 3, "class": c, "skeleton": c, "dur_ms": d, "work_ms": d, "gap_ms": 9, "offset_ms": 7, "out_bytes": 0,
              "chain": True} for c, d in (("py_import", 2000), ("shell_read", 104), ("read", 900), ("write", 30))]
    p = os.path.join(tmp, "src.jsonl")
    with open(p, "w") as f:
        f.write(json.dumps({"session": "x", "calls": calls}) + "\n")
    return p


def test_four_calls_and_the_f_offset(tmp_path):
    out = str(tmp_path / "o")
    rc.main([source(str(tmp_path)), out, "--classes", "py_import,shell_read", "--idle", "45"])
    for c, cap in (("py_import", 5), ("shell_read", 2)):
        ss = [json.loads(l) for l in open(os.path.join(out, c, "corpus.jsonl"))]
        assert len(ss) == 11 and ss[0]["session"] == f"e22r-{c}-00"
        for s in ss:
            assert [x["class"] for x in s["calls"]] == [c] * 4
            assert [x["offset_ms"] for x in s["calls"]] == [0, 0, (cap + 45) * 1000, 0]
            assert not any(x["chain"] for x in s["calls"])


def test_trace_classes_are_one_command(tmp_path):
    out = str(tmp_path / "o")
    rc.main([source(str(tmp_path)), out, "--classes", "read,py_import"])
    r = json.loads(open(os.path.join(out, "read", "corpus.jsonl")).readline())["calls"][0]
    assert r["work_ms"] == 40 and r["dur_ms"] == 40
    p = json.loads(open(os.path.join(out, "py_import", "corpus.jsonl")).readline())["calls"][0]
    assert p["work_ms"] == 2000  # pycache rows stay as E19 ran them
    rep = json.load(open(os.path.join(out, "read", "corpus-report.json")))
    assert rep["e22"]["one_command"] and rep["span_ms"] == (2 + 47 + 4) * 1000 * 11


def test_unknown_class_refused(tmp_path):
    with pytest.raises(SystemExit, match="py_test"):
        rc.main([source(str(tmp_path)), str(tmp_path / "o"), "--classes", "py_test"])
