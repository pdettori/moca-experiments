"""Tests for rig/phase0_corpus.py (pytest)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import phase0_corpus as pc  # noqa: E402


def source(tmp):
    rows = [{"session": "x", "user": "u", "provider": "claude", "calls": [
        {"i": 0, "class": c, "skeleton": c + "_sk", "dur_ms": d, "work_ms": d, "gap_ms": 5, "offset_ms": 9,
         "out_bytes": 1, "chain": True} for c, d in
        [("py_short", 60), ("py_import", 800), ("py_grep", 400), ("py_analyze", 16000), ("py_test", 62000)]]}]
    p = os.path.join(tmp, "src.jsonl")
    with open(p, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return p


def test_one_session_per_class(tmp_path):
    out = str(tmp_path / "out")
    pc.main([source(str(tmp_path)), out, "--pair", "py_import"])
    for c in pc.DEFAULT:
        (s,) = [json.loads(l) for l in open(os.path.join(out, c, "corpus.jsonl"))]
        assert s["session"] == f"e20p0-{c}"
        assert [x["class"] for x in s["calls"]] == [c, c, "py_short"]
        assert [x["i"] for x in s["calls"]] == [0, 1, 2]
        assert [x["offset_ms"] for x in s["calls"]] == [0, 0, (pc.CAP_S[c] + pc.IDLE_S) * 1000]
        assert all(not x["chain"] for x in s["calls"])
        assert s["calls"][0]["skeleton"] == c + "_sk"  # copied from the point's corpus
        rep = json.load(open(os.path.join(out, c, "corpus-report.json")))
        assert rep["table"]["mean_span_min"] == rep["span_ms"] / 60000.0
        # The idle after call 1 is at least IDLE_S whenever call 1 ends within its cap.
        assert rep["span_ms"] >= (pc.CAP_S[c] + pc.IDLE_S) * 1000
    pair = [json.loads(l) for l in open(os.path.join(out, "pair-py_import", "corpus.jsonl"))]
    assert [s["session"] for s in pair] == ["e20p0-py_import-a", "e20p0-py_import-b"]
    assert len({s["user"] for s in pair}) == 2


def test_phase1_sessions_and_idle(tmp_path):
    out = str(tmp_path / "p1")
    pc.main([source(str(tmp_path)), out, "--classes", "py_import", "--sessions", "11", "--idle", "55", "--prefix", "e20p1"])
    ss = [json.loads(l) for l in open(os.path.join(out, "py_import", "corpus.jsonl"))]
    assert [s["session"] for s in ss][:2] == ["e20p1-py_import-00", "e20p1-py_import-01"] and len(ss) == 11
    assert ss[3]["calls"][2]["offset_ms"] == (pc.CAP_S["py_import"] + 55) * 1000
    rep = json.load(open(os.path.join(out, "py_import", "corpus-report.json")))
    assert rep["span_ms"] == sum(pc.span_ms(s) for s in ss)  # sessions run one after another at N = 1
    out0 = str(tmp_path / "p1x")
    pc.main([source(str(tmp_path)), out0, "--classes", "py_grep", "--sessions", "3", "--idle", "0"])
    ss = [json.loads(l) for l in open(os.path.join(out0, "py_grep", "corpus.jsonl"))]
    assert [len(s["calls"]) for s in ss] == [2, 2, 2]  # per-Exec: no closing call


def test_missing_class_refused(tmp_path):
    src = str(tmp_path / "s.jsonl")
    with open(src, "w") as f:
        f.write(json.dumps({"session": "x", "calls": [{"i": 0, "class": "py_short", "dur_ms": 1}]}) + "\n")
    with pytest.raises(SystemExit):
        pc.main([src, str(tmp_path / "o"), "--classes", "py_import"])
