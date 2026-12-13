"""Tests for rig/stage_a_corpus.py (pytest)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import stage_a_corpus as sc  # noqa: E402


def source(tmp, classes=("py_short", "py_import", "py_grep", "py_analyze")):
    durs = {"py_short": 60, "py_import": 800, "py_grep": 400, "py_analyze": 16000}
    rows = [{"session": "x", "user": "u", "provider": "claude", "calls": [
        {"i": 7, "class": c, "skeleton": c + "_sk", "dur_ms": durs[c], "work_ms": durs[c], "gap_ms": 5,
         "offset_ms": 9, "out_bytes": 1, "chain": True} for c in classes]}]
    p = os.path.join(tmp, "src.jsonl")
    with open(p, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return p


@pytest.mark.parametrize("t", [0, 5, 35])
def test_five_calls_and_offsets(tmp_path, t):
    out = str(tmp_path / "out")
    sc.main([source(str(tmp_path)), out, "--t", str(t)])
    for c in sc.CLASSES:
        ss = [json.loads(l) for l in open(os.path.join(out, f"t{t}", c, "corpus.jsonl"))]
        assert len(ss) == 11 and ss[0]["session"] == f"e19a-t{t}-{c}-00"
        for s in ss:
            calls = s["calls"]
            assert [x["class"] for x in calls] == [c, "py_analyze", c, c, "py_short"]
            assert [x["i"] for x in calls] == [0, 1, 2, 3, 4]
            assert [x["offset_ms"] for x in calls] == [0, 0, (20 + t + 15) * 1000, 0, 0]
            assert not any(x["chain"] for x in calls)
            assert calls[1]["dur_ms"] == 16000  # copied from the source row


def test_report_span_and_plan(tmp_path):
    out = str(tmp_path / "out")
    sc.main([source(str(tmp_path)), out, "--t", "35", "--classes", "py_import", "--sessions", "5"])
    rep = json.load(open(os.path.join(out, "t35", "py_import", "corpus-report.json")))
    # per session: cap(c) 5 + F offset 70 + S and F caps 10 + close cap 2 = 87 s; five sessions in turn
    assert rep["span_ms"] == 87000 * 5
    assert abs(rep["table"]["mean_span_min"] - 87 * 5 / 60.0) < 1e-9
    assert rep["e19"]["t_s"] == 35 and rep["e19"]["f_offset_ms"] == 70000 and rep["e19"]["close_fallback"]
    assert rep["e19"]["roles"] == ["prime", "prime", "F", "S", "close"]


def test_missing_class_refused(tmp_path):
    src = source(str(tmp_path), classes=("py_short", "py_import"))
    with pytest.raises(SystemExit, match="py_analyze"):
        sc.main([src, str(tmp_path / "o"), "--t", "0", "--classes", "py_import"])


def test_negative_t_refused(tmp_path):
    with pytest.raises(SystemExit):
        sc.main([source(str(tmp_path)), str(tmp_path / "o"), "--t", "-1"])
