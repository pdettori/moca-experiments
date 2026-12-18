"""Tests for judge.py, the E24 v0.2 per-rung judge with the resident lease guard (SPEC §4, §5).

Run: python3 -m pytest experiments/e24-density-model/analysis/test_judge.py -q

testdata/rung-min is E15's metal default resident-inf N16 rung, trimmed: its record.json and params.json (baseline_path
rewritten to the fixture's baseline.json, E15's metal resident-inf N1 baseline), every window call plus 14 warm-up calls,
every 60th sample plus the last. Synthetic, E24-only: worker.leaseEnds {"reset": residentEnded} on every sample but the
first, and resets.jsonl, one ok reset per session at its last call.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import judge  # noqa: E402

FIXTURE = os.path.join(HERE, "testdata", "rung-min")


@pytest.fixture
def rung(tmp_path):
    """A writable copy of rung-min (the judge writes e24-verdict.json into the rung dir)."""
    d = tmp_path / "N16"
    shutil.copytree(FIXTURE, d)
    return str(d)


def read_jsonl(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def edit_samples(rung_dir, fn):
    """fn(i, sample) mutates each sample in place."""
    path = os.path.join(rung_dir, "samples.jsonl")
    rows = read_jsonl(path)
    for i, s in enumerate(rows):
        fn(i, s)
    write_jsonl(path, rows)


def add_lease_ends(rung_dir, ends, from_index=1):
    """Raise the cumulative worker.leaseEnds counters by `ends` from sample `from_index` on."""
    def fn(i, s):
        if i >= from_index:
            le = s["worker"].setdefault("leaseEnds", {})
            for k, v in ends.items():
                le[k] = le.get(k, 0) + v
    edit_samples(rung_dir, fn)


def add_evictions(rung_dir, n):
    def fn(i, s):
        if i >= 1:
            s["worker"]["budgetEvictions"] = s["worker"].get("budgetEvictions", 0) + n
    edit_samples(rung_dir, fn)


def fail_one_reset(rung_dir):
    path = os.path.join(rung_dir, "resets.jsonl")
    rows = read_jsonl(path)
    rows[3]["ok"] = False
    rows[3]["msg"] = "rpc error: code = Unavailable"
    write_jsonl(path, rows)


def run(rung_dir, arm):
    code = judge.main([rung_dir, arm])
    with open(os.path.join(rung_dir, judge.VERDICT)) as f:
        return code, json.load(f)


# --- the resident guard (SPEC §5) ---

@pytest.mark.parametrize("ends", [{"idle": 1}, {"memory_reclaim": 1}, {"max_duration": 1}])
def test_guard_flags_non_reset_end(rung, ends, capsys):
    add_lease_ends(rung, ends)
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["ok"] is False
    reason = next(iter(ends))
    assert v["guard"]["lease_ends"][reason] == 1
    assert v["rig_error"] and reason in v["rig_error"]
    assert v["holds"] is None and v["label"] is None
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and reason in err


def test_guard_flags_budget_eviction(rung):
    add_evictions(rung, 1)
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["ok"] is False and v["guard"]["budget_evictions_delta"] == 1
    assert "eviction" in v["rig_error"] and v["holds"] is None


def test_guard_reset_ends_are_fine(rung):
    add_lease_ends(rung, {"reset": 40})
    code, v = run(rung, "e24-resident")
    assert code == 0
    assert v["guard"] == {"ok": True, "lease_ends": {"reset": 90}, "budget_evictions_delta": 0, "resets_failed": 0,
                          "blind": False, "backwards": []}
    assert v["rig_error"] is None and v["holds"] is True


def test_guard_counts_the_warmup(rung):
    """An idle expiry in the warm-up also makes resident a partial lease: the guard spans every sample."""
    add_lease_ends(rung, {"idle": 1}, from_index=2)  # sample 2 is at t = 112 s, well before warmup_s = 1200
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR and v["guard"]["lease_ends"]["idle"] == 1


def test_guard_flags_failed_reset(rung):
    fail_one_reset(rung)
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["ok"] is False and v["guard"]["resets_failed"] == 1
    assert "reset" in v["rig_error"] and v["holds"] is None


def test_resets_missing_for_resident_is_rig_error(rung):
    os.remove(os.path.join(rung, "resets.jsonl"))
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert "resets.jsonl" in v["rig_error"] and v["holds"] is None


@pytest.mark.parametrize("arm", ["e24-lease", "e24-sbx"])
def test_guard_not_applied_to_lease_and_sbx(rung, arm):
    add_lease_ends(rung, {"idle": 3, "memory_reclaim": 1})
    add_evictions(rung, 2)
    fail_one_reset(rung)
    code, v = run(rung, arm)
    assert code == 0
    assert v["guard"] == {"ok": True, "lease_ends": {"idle": 3, "memory_reclaim": 1, "reset": 50},
                          "budget_evictions_delta": 2, "resets_failed": 1, "blind": False, "backwards": []}
    assert v["rig_error"] is None and v["holds"] is True


def test_resets_missing_for_lease_is_fine(rung):
    os.remove(os.path.join(rung, "resets.jsonl"))
    code, v = run(rung, "e24-lease")
    assert code == 0 and v["guard"]["resets_failed"] == 0 and v["rig_error"] is None


def test_resident_guard_absent_first_key_counts_as_zero():
    samples = [{"worker": {}}, {"worker": {"leaseEnds": {"reset": 7, "idle": 0}, "budgetEvictions": 0}}]
    g = judge.resident_guard(samples, [{"ok": True}])
    assert g == {"ok": True, "lease_ends": {"idle": 0, "reset": 7}, "budget_evictions_delta": 0, "resets_failed": 0,
                 "blind": False, "backwards": []}


def test_resident_guard_skips_samples_without_worker_stats():
    samples = [{"t": 0}, {"worker": {"leaseEnds": {"idle": 2}}}, {"t": 2, "worker": None},
               {"worker": {"leaseEnds": {"idle": 3}}}, {"t": 4}]
    assert judge.resident_guard(samples, [])["lease_ends"] == {"idle": 1}


def test_resident_guard_without_worker_stats_is_not_ok():
    g = judge.resident_guard([{"t": 0}, {"t": 1}], [])
    assert g["ok"] is False and g["budget_evictions_delta"] is None and g["blind"] is True
    assert judge._guard_reason(g) == "resident guard: guard blind: no worker stats"


def test_resident_guard_negative_delta_trips():
    """A counter that went down (a restarted worker) is not a clean resident rung."""
    samples = [{"worker": {"leaseEnds": {"idle": 2}}}, {"worker": {"leaseEnds": {"idle": 0}}}]
    assert judge.resident_guard(samples, [])["ok"] is False


def drop_lease_ends(rung_dir):
    """Every sample's worker stats without leaseEnds, as a worker that does not count leases (omitempty)."""
    edit_samples(rung_dir, lambda i, s: s["worker"].pop("leaseEnds", None))


def restart_worker_at(rung_dir, at):
    """From sample `at` on the counters count again from 0, as after a worker restart: leaseEnds.reset falls to what
    it gained since, budgetEvictions from 5 to 0."""
    rows = read_jsonl(os.path.join(rung_dir, "samples.jsonl"))
    base = rows[at - 1]["worker"].get("leaseEnds", {}).get("reset", 0)

    def fn(i, s):
        w = s["worker"]
        if i < at:
            w["budgetEvictions"] = 5 if i >= 1 else 0
        else:
            w["budgetEvictions"] = 0
            w.setdefault("leaseEnds", {})["reset"] = w.get("leaseEnds", {}).get("reset", 0) - base
    edit_samples(rung_dir, fn)
    return base


def drop_worker_stats(rung_dir):
    """No sample carries a worker object: the stats endpoint never answered."""
    edit_samples(rung_dir, lambda i, s: s.pop("worker", None))


@pytest.mark.parametrize("arm", ["e24-resident", "e24-lease", "e24-sbx"])
def test_guard_ok_with_worker_stats_and_no_lease_ends(rung, arm):
    """leaseEnds is omitempty on main (ruling R23): worker stats without it mean no lease has ended yet, all zero."""
    drop_lease_ends(rung)
    code, v = run(rung, arm)
    assert code == 0 and v["rig_error"] is None and v["holds"] is True
    assert v["guard"] == {"ok": True, "lease_ends": {}, "budget_evictions_delta": 0, "resets_failed": 0,
                          "blind": False, "backwards": []}


def test_guard_missing_budget_evictions_counts_as_zero():
    samples = [{"worker": {}}, {"worker": {"leaseEnds": {"reset": 2}}}, {"worker": {"budgetEvictions": 0}}]
    g = judge.resident_guard(samples, [])
    assert g["budget_evictions_delta"] == 0 and g["blind"] is False
    assert g["backwards"] == ["reset"]  # {reset: 2} then absent: back to 0


def test_guard_blind_without_worker_stats_is_rig_error(rung, capsys):
    drop_worker_stats(rung)
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["ok"] is False and v["guard"]["blind"] is True and v["guard"]["budget_evictions_delta"] is None
    assert "guard blind: no worker stats" in v["rig_error"]
    assert v["holds"] is None and v["label"] is None
    assert "guard blind" in capsys.readouterr().err


@pytest.mark.parametrize("arm", ["e24-lease", "e24-sbx"])
def test_guard_blind_recorded_not_judged_for_other_arms(rung, arm):
    drop_worker_stats(rung)
    code, v = run(rung, arm)
    assert code == 0 and v["guard"]["blind"] is True and v["guard"]["ok"] is True and v["rig_error"] is None


def test_guard_lease_ends_then_absent_is_backwards(rung):
    """{reset: 3}, then a worker sample without leaseEnds (a restarted worker's emptied map): backwards, rig error."""
    def fn(i, s):
        if i < 10:
            s["worker"]["leaseEnds"] = {"reset": 3} if i >= 1 else {}
        else:
            s["worker"].pop("leaseEnds", None)
    edit_samples(rung, fn)
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["backwards"] == ["reset"] and v["guard"]["blind"] is False
    assert "counter went backwards: reset" in v["rig_error"]


def test_guard_counter_backwards_is_rig_error(rung):
    """A worker restart mid-rung: from sample 30 on reset counts from 0 again, and budgetEvictions falls 5 -> 0 (a -5
    step). Over the rung, last minus first, neither shows (reset still rose, evictions 0 -> 0): before the fix ok."""
    base = restart_worker_at(rung, 30)
    assert base > 0
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR
    g = v["guard"]
    assert g["ok"] is False and g["backwards"] == ["budgetEvictions", "reset"]
    assert "counter went backwards: budgetEvictions, reset" in v["rig_error"]
    assert v["rig_error"] is not None and v["holds"] is None


def test_guard_backwards_reset_alone_trips():
    samples = [{"worker": {"leaseEnds": {"reset": 40}, "budgetEvictions": 0}},
               {"worker": {"leaseEnds": {"reset": 2}, "budgetEvictions": 0}}]
    g = judge.resident_guard(samples, [])
    assert g["ok"] is False and g["backwards"] == ["reset"] and g["lease_ends"] == {"reset": -38}


def test_guard_backwards_evictions_alone_trips():
    """A -5 budgetEvictions delta, every leaseEnds reason unchanged."""
    samples = [{"worker": {"leaseEnds": {"reset": 1}, "budgetEvictions": 5}},
               {"worker": {"leaseEnds": {"reset": 1}, "budgetEvictions": 0}}]
    g = judge.resident_guard(samples, [])
    assert g["ok"] is False and g["backwards"] == ["budgetEvictions"] and g["budget_evictions_delta"] == -5


def test_guard_backwards_and_back_up_still_trips():
    """A restart that climbs back above the first sample by the last one: last - first alone would not see it."""
    samples = [{"worker": {"leaseEnds": {"reset": 3}}}, {"worker": {"leaseEnds": {"reset": 0}}},
               {"worker": {"leaseEnds": {"reset": 9}}}]
    g = judge.resident_guard(samples, [])
    assert g["ok"] is False and g["backwards"] == ["reset"] and g["lease_ends"] == {"reset": 6}


# --- --guard-only (N = 1 calibration seeds and class probes) ---

def guard_only(rung_dir, arm="e24-resident"):
    code = judge.main([rung_dir, arm, "--guard-only"])
    with open(os.path.join(rung_dir, judge.VERDICT)) as f:
        return code, json.load(f)


def test_guard_only_ok(rung):
    code, v = guard_only(rung)
    assert code == 0
    assert v["holds"] is None and v["rule"] is None and v["label"] is None and v["rig_error"] is None
    assert v["guard_only"] is True and v["guard"]["ok"] is True and v["guard"]["lease_ends"] == {"reset": 50}


def test_guard_only_reads_samples_and_resets_only(rung):
    for name in ("record.json", "params.json", "calls.jsonl", "baseline.json"):
        os.remove(os.path.join(rung, name))
    code, v = guard_only(rung)
    assert code == 0 and v["rig_error"] is None and v["guard"]["ok"] is True


@pytest.mark.parametrize("trip,word", [(lambda d: add_lease_ends(d, {"idle": 1}), "idle"),
                                       (drop_worker_stats, "guard blind: no worker stats"),
                                       (lambda d: restart_worker_at(d, 30), "counter went backwards"),
                                       (fail_one_reset, "failed reset")])
def test_guard_only_trips_exit_3(rung, trip, word, capsys):
    trip(rung)
    code, v = guard_only(rung)
    assert code == judge.EXIT_RIG_ERROR
    assert v["guard"]["ok"] is False and v["holds"] is None and v["rule"] is None
    assert word in v["rig_error"] and word in capsys.readouterr().err


def test_guard_only_missing_samples_or_resets_is_rig_error(rung):
    os.remove(os.path.join(rung, "resets.jsonl"))
    code, v = guard_only(rung)
    assert code == judge.EXIT_RIG_ERROR and "resets.jsonl" in v["rig_error"]
    os.remove(os.path.join(rung, "samples.jsonl"))
    code, v = guard_only(rung, "e24-sbx")
    assert code == judge.EXIT_RIG_ERROR and "samples.jsonl" in v["rig_error"]


def test_guard_only_other_arm_recorded_not_judged(rung):
    add_lease_ends(rung, {"idle": 2})
    code, v = guard_only(rung, "e24-lease")
    assert code == 0 and v["guard"]["ok"] is True and v["guard"]["lease_ends"]["idle"] == 2


def test_guard_only_cli(rung):
    script = os.path.join(HERE, "judge.py")
    ok = subprocess.run([sys.executable, script, rung, "e24-resident", "--guard-only"], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    add_lease_ends(rung, {"memory_reclaim": 1})
    bad = subprocess.run([sys.executable, script, rung, "e24-resident", "--guard-only"], capture_output=True, text=True)
    assert bad.returncode == 3 and "memory_reclaim" in bad.stderr


# --- the verdict on the fixture (SPEC §4) ---

def test_fixture_verdict(rung):
    """Hand-computed on rung-min: 286 window calls, all ok, and record.json's conditions 1-3 all true. 81 long calls:
    interpreter (21) alone, p95 slowdown 1.0037; the other 60 pooled, p95 1.1164 <= 1.25. 205 short calls, p95 added
    minus m_class 110.917 ms <= 250. So it holds, and carries no label."""
    code, v = run(rung, "e24-resident")
    assert code == 0
    assert v["holds"] is True and v["rule"]["holds"] is True
    assert v["label"] is None and v["rig_error"] is None
    assert v["rule"]["tail"]["interpreter"]["n"] == 21 and v["rule"]["tail"]["pooled"]["n"] == 60
    assert v["rule"]["worst_tail_p95"] == pytest.approx(1.11641, abs=1e-5)
    assert v["rule"]["short"] == {"n": 205, "p95_ms": pytest.approx(110.917)}
    assert v["guard"] == {"ok": True, "lease_ends": {"reset": 50}, "budget_evictions_delta": 0, "resets_failed": 0,
                          "blind": False, "backwards": []}
    assert set(v) == {"holds", "rule", "label", "guard", "rig_error"}


def test_label_only_when_it_fails(rung):
    """A failed rung (pace false) gets label.py's label: at N = 16 the host is far from its floor and idle, so none."""
    path = os.path.join(rung, "record.json")
    with open(path) as f:
        rec = json.load(f)
    rec["conditions"]["pace"] = False
    with open(path, "w") as f:
        json.dump(rec, f)
    code, v = run(rung, "e24-resident")
    assert code == 0
    assert v["holds"] is False and v["rule"]["rules"]["pace"] is False
    assert v["label"]["label"] == "none"
    assert v["label"]["evidence"]["min_mem_available_mib"] > 300 * 1024


def test_gzipped_samples_give_the_same_verdict(rung, tmp_path):
    plain = str(tmp_path / "plain")
    shutil.copytree(rung, plain)
    src = os.path.join(rung, "samples.jsonl")
    with open(src, "rb") as f, gzip.open(src + ".gz", "wb") as g:
        g.write(f.read())
    os.remove(src)
    assert run(rung, "e24-resident") == run(plain, "e24-resident")


def test_relative_baseline_path_is_the_rung_dirs(rung, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # not the rung dir: baseline.json must not resolve against the cwd
    code, v = run(rung, "e24-resident")
    assert code == 0 and v["rig_error"] is None


def test_rung_dir_baseline_copy_preferred_over_baseline_path(rung):
    """rung.sh (E24=1) copies the baseline it judged against into the rung dir; the absolute live path may be gone
    (pulled off the rig) or overwritten by a later calibration."""
    path = os.path.join(rung, "params.json")
    with open(path) as f:
        p = json.load(f)
    p["baseline_path"] = "/srv/e15/runs/default/e24-resident/N1/baseline.json"  # absent here
    with open(path, "w") as f:
        json.dump(p, f)
    code, v = run(rung, "e24-resident")
    assert code == 0 and v["rig_error"] is None and v["holds"] is True
    assert judge._baseline_path(rung, p) == os.path.join(rung, "baseline.json")
    os.remove(os.path.join(rung, "baseline.json"))  # no copy: the absolute path, which is missing
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR and "baseline.json" in v["rig_error"]


def test_baseline_path_used_when_the_rung_has_no_copy(rung, tmp_path):
    elsewhere = tmp_path / "live-baseline.json"
    shutil.move(os.path.join(rung, "baseline.json"), elsewhere)
    path = os.path.join(rung, "params.json")
    with open(path) as f:
        p = json.load(f)
    p["baseline_path"] = str(elsewhere)
    with open(path, "w") as f:
        json.dump(p, f)
    code, v = run(rung, "e24-resident")
    assert code == 0 and v["holds"] is True


# --- unreadable inputs ---

@pytest.mark.parametrize("name", ["record.json", "params.json", "calls.jsonl", "samples.jsonl", "baseline.json"])
def test_missing_input_is_rig_error(rung, name, capsys):
    os.remove(os.path.join(rung, name))
    code, v = run(rung, "e24-lease")
    assert code == judge.EXIT_RIG_ERROR
    assert name in v["rig_error"] and v["holds"] is None and v["label"] is None
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and name in err


def test_corrupt_json_is_rig_error(rung):
    with open(os.path.join(rung, "record.json"), "w") as f:
        f.write("{not json")
    code, v = run(rung, "e24-resident")
    assert code == judge.EXIT_RIG_ERROR and "record.json" in v["rig_error"]


def test_params_without_baseline_path_is_rig_error(rung):
    path = os.path.join(rung, "params.json")
    with open(path) as f:
        p = json.load(f)
    del p["baseline_path"]
    with open(path, "w") as f:
        json.dump(p, f)
    code, v = run(rung, "e24-lease")
    assert code == judge.EXIT_RIG_ERROR and "baseline_path" in v["rig_error"]


def test_missing_rung_dir_exits_3(tmp_path, capsys):
    assert judge.main([str(tmp_path / "nope"), "e24-resident"]) == judge.EXIT_RIG_ERROR
    assert capsys.readouterr().err.count("\n") == 1


# --- the CLI ---

def test_cli_exit_codes(rung, tmp_path):
    script = os.path.join(HERE, "judge.py")
    ok = subprocess.run([sys.executable, script, rung, "e24-resident"], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    add_lease_ends(rung, {"idle": 1})
    bad = subprocess.run([sys.executable, script, rung, "e24-resident"], capture_output=True, text=True)
    assert bad.returncode == 3 and "idle" in bad.stderr
    unknown = subprocess.run([sys.executable, script, rung, "e24-residnet"], capture_output=True, text=True)
    assert unknown.returncode == 2


def test_cli_runs_from_the_rigs_staged_layout(rung, tmp_path):
    """Task 8 stages this directory at $E15_ROOT/src/e24/analysis, beside E15's at src/e15."""
    root = tmp_path / "srv"
    e24 = root / "src" / "e24" / "analysis"
    e15 = root / "src" / "e15" / "analysis"
    e24.mkdir(parents=True)
    e15.mkdir(parents=True)
    for name in ("judge.py", "rule.py", "label.py", "_e15.py"):
        shutil.copy(os.path.join(HERE, name), e24 / name)
    shutil.copy(os.path.join(HERE, "..", "..", "e15-session-density", "analysis", "holds.py"), e15 / "holds.py")
    out = subprocess.run([sys.executable, str(e24 / "judge.py"), rung, "e24-resident"], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
