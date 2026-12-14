"""Tests for analysis/confirm_verdict.py (pytest)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import confirm_verdict as cv  # noqa: E402


def rung(h45, cpu=485.0, calls=896, ok=None):
    return {"calls_in_window": calls, "ok_in_window": calls if ok is None else ok,
            "readings": {"plus45": {"host_per_vm_mib": {"mean": h45}}}, "vmm_cpu": {"per_vm_hour": cpu}}


# E21 Phase 2's lease rungs: o-def 343.1, o4 140.7 (a 59.0% saving), o0 97.7 (71.5%).
E21 = {"kernel": rung(343.1), "def": rung(140.7), "zero": rung(97.7)}


def test_a_run_that_reproduces_e21_holds_every_criterion():
    v = cv.verdict({"kernel": rung(340.0), "def": rung(139.0), "zero": rung(97.0)}, E21)
    assert [c["id"] for c in v["criteria"]] == ["control", "c1", "c2", "c3", "calls"]
    assert all(c["holds"] for c in v["criteria"]), v
    assert v["holds"]


def test_a_saving_more_than_10_percent_off_e21s_fails_its_criterion():
    # o4 saved 59.0%; 51.0% is 13.6% below it. o0 saved 71.5%; 80% is 11.9% above it.
    v = cv.verdict({"kernel": rung(343.1), "def": rung(168.1), "zero": rung(68.6)}, E21)
    by = {c["id"]: c for c in v["criteria"]}
    assert not by["c1"]["holds"] and not by["c2"]["holds"] and by["control"]["holds"]
    assert not v["holds"]


def test_vmm_cpu_above_10_percent_of_the_kernel_rungs_fails_c3():
    v = cv.verdict({"kernel": rung(343.1, cpu=480.0), "def": rung(140.7, cpu=529.0), "zero": rung(97.7, cpu=500.0)}, E21)
    by = {c["id"]: c for c in v["criteria"]}
    assert not by["c3"]["holds"]
    assert by["c3"]["def_ratio"] > 1.10 and by["c3"]["zero_ratio"] < 1.10


def test_a_control_off_e21s_by_more_than_10_percent_makes_the_comparison_invalid():
    v = cv.verdict({"kernel": rung(390.0), "def": rung(160.0), "zero": rung(111.0)}, E21)
    by = {c["id"]: c for c in v["criteria"]}
    assert not by["control"]["holds"]
    assert not v["holds"]


def test_a_failed_call_in_any_rung_fails_calls():
    v = cv.verdict({"kernel": rung(343.1), "def": rung(140.7, ok=895), "zero": rung(97.7)}, E21)
    by = {c["id"]: c for c in v["criteria"]}
    assert not by["calls"]["holds"]


def test_main_reads_metrics_files_and_writes_json(tmp_path):
    paths = {}
    for name, r in {"kernel": rung(343.1), "def": rung(140.7), "zero": rung(97.7)}.items():
        p = tmp_path / f"{name}.json"
        p.write_text(json.dumps(r))
        paths[name] = str(p)
    e21 = tmp_path / "e21"
    e21.mkdir()
    for k, r in ((1, E21["kernel"]), (2, E21["def"]), (3, E21["zero"])):
        (e21 / f"metrics-{k}.json").write_text(json.dumps(r))
    out = tmp_path / "verdict.json"
    rc = cv.main(["--kernel", paths["kernel"], "--def", paths["def"], "--zero", paths["zero"],
                  "--e21-phase2", str(e21), "--json", str(out)])
    assert rc == 0
    assert json.loads(out.read_text())["holds"]
