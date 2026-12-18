"""Tests for resource.py (pytest). No schedule binary: demand() runs on a fake run_schedule."""
import importlib.util
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import inputs  # noqa: E402

# by path: the name `resource` is also a stdlib module, which an earlier import may have put in sys.modules
_spec = importlib.util.spec_from_file_location("density_resource", os.path.join(os.path.dirname(__file__),
                                                                                  "resource.py"))
R = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(R)

AB, C = R.LADDERS["A"], R.LADDERS["C"]
MEM_1242 = 1242 * 150 + 8192 + 1536 + 2 * 150  # MemTotal (MiB) at which n_mem is exactly 1242 for held 1.0


def params(**over):
    p = {"c_cpu": 48, "floor_mib": 1536, "reserve_mib": 8192, "standby_depth": 2, "standby_mib": 150,
         "life_core_s": {"e24-sbx": 0.031, "e24-lease": 0.031, "e24-resident": 0},
         "m_vm_mib": {"e24-resident": 150, "e24-sbx": 150, "e24-lease": 150}}
    p.update(over)
    return p


def test_n_cpu():
    assert R.n_cpu(0.1, 48) == pytest.approx(480)


def test_n_mem():
    # the brief writes 1242.4; (196608 - 8192 - 1536 - 300) / 150 is 1243.87
    assert R.n_mem(192 * 1024, 8192, 1536, 2 * 150, 150, 1.0) == pytest.approx((196608 - 8192 - 1536 - 300) / 150)
    assert R.n_mem(192 * 1024, 8192, 1536, 300, 150, 0.5) == pytest.approx(2 * 186580 / 150)


def test_predict_label_and_range():
    p = R.predict("A", "e24-resident", {"cores_per_session": 0.1, "held_per_session": 1.0}, params(), MEM_1242, AB)
    assert p["n_cpu"] == pytest.approx(480) and p["n_mem"] == pytest.approx(1242)
    assert p["range"] == [448, 512] and p["label"] == "cpu"
    p = R.predict("C", "e24-resident", {"cores_per_session": 0.016, "held_per_session": 1.0}, params(), MEM_1242, C)
    assert p["n_cpu"] == pytest.approx(3000)
    assert p["range"] == [1024, 1280] and p["label"] == "memory_host"


def test_range_at_the_ladder_ends():
    assert R.rung_range(1024, AB) == ([1024, 1024], False)  # the top rung alone
    assert R.rung_range(5000, AB) == ([1024, 1024], False)
    assert R.rung_range(512, AB) == ([512, 576], False)  # a rung exactly: it and the next
    # below the first rung: check_predictions only takes [top, top] alone, so the first rung and the next, flagged
    assert R.rung_range(100, AB) == ([128, 192], True)
    p = R.predict("A", "e24-resident", {"cores_per_session": 1.0, "held_per_session": 1.0}, params(), MEM_1242, AB)
    assert p["range"] == [128, 192] and p["below_ladder"] is True and p["label"] == "cpu"


def test_crossover_duty():
    d = R.crossover_duty({"cores_per_session": 0.1, "held_per_session": 1.0}, 0.0954, params(), MEM_1242)
    assert d == pytest.approx(0.0954 * 480 / 1242)  # 0.0369: a fraction, not a percentage
    assert d == pytest.approx(0.0369, abs=1e-4)
    # at d* the scaled CPU term meets the memory term
    assert R.n_cpu(0.1 * d / 0.0954, 48) == pytest.approx(1242)


# the synthetic session: a 10 s call, a 600 s gap, a 10 s call; window [0, 620 s)
def write_corpus(path):
    s = {"session": "t", "calls": [{"i": 0, "class": "interpreter", "dur_ms": 10000, "work_ms": 10000},
                                   {"i": 1, "class": "interpreter", "dur_ms": 10000, "work_ms": 10000}]}
    with open(path, "w") as f:
        f.write(json.dumps(s) + "\n")


# the driver plan's CPU per call: not work_ms x a class ratio, so a test sees which one the model used
PLAN = {("t", 0): {"cpu_ms": 7000.0}, ("t", 1): {"cpu_ms": 3000.0}}


class FakePlans:
    """plans.Plans without the schedule binary: records what the model asks for."""
    asked = []

    def __init__(self, cache_dir):
        self.cache_dir = cache_dir

    def get(self, corpus_path, seed, library_path):
        FakePlans.asked.append((corpus_path, seed, library_path))
        return PLAN


def fake_schedule(corpus_path, n, seed, warmup_s, window_s, **_):
    """Every slot replays the synthetic session once, from the warm-up's end."""
    return [{"slot": k, "seq": 0, "trace": "t", "i": i, "send_ms": warmup_s * 1000.0 + t}
            for k in range(n) for i, t in ((0, 0.0), (1, 610000.0))]


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    path = str(tmp_path / "corpus.jsonl")
    write_corpus(path)
    monkeypatch.setattr(R.P, "run_schedule", fake_schedule)
    return lambda arm, window_s=620: R.demand(path, arm, 0, window_s, n_probe=4, params=params(), plan=PLAN)


def test_held_fraction_by_arm(synthetic):
    res, lease, sbx = (synthetic(a) for a in R.ARMS)
    assert res["held_per_session"] == pytest.approx(1.0)
    assert lease["held_per_session"] == pytest.approx((310 + 10) / 620)  # to 300 s after call 1, then call 2
    assert sbx["held_per_session"] == pytest.approx(20 / 620)  # running share: inside a call
    assert 1 > lease["held_per_session"] > sbx["held_per_session"]


def test_resident_holds_one_even_when_a_session_ends_in_the_window(synthetic):
    # the session ends at 620 s, inside a 900 s window: SPEC §10.2 defines resident's h as 1 all the same
    assert synthetic("e24-resident", window_s=900)["held_per_session"] == 1.0
    assert synthetic("e24-lease", window_s=900)["held_per_session"] == pytest.approx(320 / 900)


def test_lifecycle_cpu_by_arm(synthetic):
    work = (7 + 3) / 620  # cores per session from the plan's CPU (10 core-s), not from the class ratios
    assert work != pytest.approx(20 * inputs.class_ratios()["interpreter"] / 620)
    res, lease, sbx = (synthetic(a) for a in R.ARMS)
    assert res["cores_per_session"] == pytest.approx(work)
    assert sbx["cores_per_session"] == pytest.approx(work + 0.031 * 2 / 620)  # every call
    assert lease["cores_per_session"] == pytest.approx(work + 0.031 * 1 / 620)  # call 2 only: a cold restart
    assert lease["calls_per_s_per_session"] == pytest.approx(2 / 620)
    assert lease["life_calls_per_s_per_session"] == pytest.approx(1 / 620)
    assert res["life_calls_per_s_per_session"] == 0


def test_cold_restarts_count_gaps_past_idle_only():
    index = {"t": {i: {"dur_ms": 10000} for i in range(3)}}
    sends = [{"slot": 0, "seq": 0, "trace": "t", "i": 0, "send_ms": 0.0},  # first call: not a restart
             {"slot": 0, "seq": 0, "trace": "t", "i": 1, "send_ms": 300000.0},  # 290 s gap
             {"slot": 0, "seq": 0, "trace": "t", "i": 2, "send_ms": 620000.0}]  # 310 s gap
    assert R.cold_restarts(sends, index, 0, 1000, 300) == 1
    assert R.cold_restarts(sends, index, 0, 600, 300) == 0  # the restart is sent after the window


def test_cli_refuses_null_params(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(R.P, "run_schedule", lambda *a, **k: called.append(a) or [])
    pf = tmp_path / "params.json"
    pf.write_text(json.dumps(params(standby_mib=None, m_vm_mib={"e24-resident": 150, "e24-sbx": None,
                                                                "e24-lease": 150})))
    out = tmp_path / "model.json"
    with pytest.raises(SystemExit) as e:
        R.main(["--params", str(pf), "--corpus-default", "x", "--corpus-lowduty", "y", "--mem-full", "386000",
                "--mem-capped", "196000", "--out", str(out)])
    assert "standby_mib" in str(e.value) and "m_vm_mib.e24-sbx" in str(e.value)
    assert not out.exists() and not called


def check_predictions(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(R.REPO, "experiments", "e24-density-model", "analysis"))
    import check_predictions as CP
    return CP


def test_ladders_are_check_predictions_ones(monkeypatch):
    CP = check_predictions(monkeypatch)
    assert R.LADDERS == CP.LADDERS and set(R.ARMS) == set(CP.ARMS3) and tuple(R.MODEL_CELLS) == CP.MODEL_CELLS


def test_zero_demand_is_a_clear_error():
    with pytest.raises(ValueError, match="cores_per_session"):
        R.predict("A", "e24-sbx", {"cores_per_session": 0.0, "held_per_session": 0.1}, params(), MEM_1242)
    with pytest.raises(ValueError, match="held_per_session"):
        R.predict("A", "e24-sbx", {"cores_per_session": 0.1, "held_per_session": 0.0}, params(), MEM_1242)


def test_cli_writes_the_model_block(tmp_path, monkeypatch):
    CP = check_predictions(monkeypatch)
    path = str(tmp_path / "corpus.jsonl")
    write_corpus(path)
    sched = []
    monkeypatch.setattr(R.P, "run_schedule", lambda *a, **k: sched.append(a) or fake_schedule(*a, **k))
    monkeypatch.setattr(R.plans, "Plans", FakePlans)
    FakePlans.asked = []
    sha = inputs.sha256_plain(path)
    monkeypatch.setattr(R, "POINT_SHA256", {"default": sha, "lowduty": sha})
    pf = tmp_path / "params.json"
    pf.write_text(json.dumps(params()))
    out = tmp_path / "model.json"
    R.main(["--params", str(pf), "--corpus-default", path, "--corpus-lowduty", path, "--mem-full", "386000",
            "--mem-capped", str(MEM_1242), "--out", str(out)])
    with open(out) as f:
        model = json.load(f)
    # one probe per cell, the plan for the probe's corpus and seed, from the driver's library
    assert [(a[0], a[1], a[2]) for a in sched] == [(path, 256, 1), (path, 256, 1)]
    assert FakePlans.asked == [(path, 1, inputs.LIBRARY)] * 2
    # the work share is the plan's: 10 core-s over the A window (cell A's warm-up 1200 s, the session from it)
    assert model["terms"]["A"]["e24-resident"]["cores_per_session"] == pytest.approx(10 / 900)
    assert set(model["cells"]) == {"A", "C"} and all(set(model["cells"][c]) == set(R.ARMS) for c in "AC")
    assert 0 < model["crossover_duty"] < 1
    pred = {"sealed": False, "capped_sealed": False, "freq": {"n160_max": 1.01, "n256_max": 1.03},
            "claims": dict.fromkeys(CP.CLAIMS, True), "model": model,
            "cells": {c: {a: {"range": [CP.LADDERS[c][0], CP.LADDERS[c][1]], "label": "cpu"}
                          for a in CP.CELL_ARMS[c]} for c in "ABC"}}
    assert CP.check_predictions(pred) == []


def test_cli_refuses_a_swapped_corpus(tmp_path, monkeypatch):
    path = str(tmp_path / "corpus.jsonl")
    write_corpus(path)
    monkeypatch.setattr(R.P, "run_schedule", fake_schedule)
    pf = tmp_path / "params.json"
    pf.write_text(json.dumps(params()))
    with pytest.raises(SystemExit) as e:
        R.main(["--params", str(pf), "--corpus-default", path, "--corpus-lowduty", path, "--mem-full", "386000",
                "--mem-capped", "196000", "--out", str(tmp_path / "m.json")])
    assert "default" in str(e.value)
