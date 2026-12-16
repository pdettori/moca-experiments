"""Tests for analysis/restart.py (pytest), on synthetic cells."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import restart as R  # noqa: E402

T0 = 1_800_000_000.0


def ts(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def cell(tmp, arm, f_ms, sessions=3, break_check=None):
    calls, wl, req = [], [], 0
    for k in range(sessions):
        key, base = f"e15-key-0-{k}", T0 + 100 * k
        first, second = f"vm-{2 * k}", f"vm-{2 * k + 1}"
        wl.append(f'x vmpool: lease start workspace_key="{key}" vm={first} mode=lease')
        for i, (send, dur) in enumerate([(0, 10), (0.01, 10), (47, f_ms), (47 + f_ms / 1000, 9)]):
            calls.append({"session": key, "call": i, "class": "read", "ts": ts(base + send), "observed_ms": dur, "status": "ok"})
            vm = first
            if i == 2 and arm == "ship-30" and k != break_check:
                wl.append(f'x vmpool: lease start workspace_key="{key}" vm={second} mode=lease')
                vm = second
            req += 1
            wl.append(f'x vmpool: exec req={req} workspace_key="{key}" kind=shell vm={vm} cold="" exit=0 err=<nil> start_ms=1 dur_ms={dur}')
    d = tmp / arm / "read"
    d.mkdir(parents=True)
    (d / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    (d / "worker.log").write_text("\n".join(wl) + "\n")
    return d


def write_cycles(d, arm):
    (d / "cycles.json").write_text(json.dumps(R.cycles(str(d), arm)))


def test_lease_checks_and_restart_cost(tmp_path):
    k = cell(tmp_path, "ship-300", 20.0)
    r = cell(tmp_path, "ship-30", 70.0)
    write_cycles(k, "ship-300")
    write_cycles(r, "ship-30")
    s = R.summary(str(tmp_path))
    assert s["cells"]["ship-300/read"]["good"] == 2 and s["cells"]["ship-30/read"]["good"] == 2  # warm-up excluded
    x = s["restart"]["read"]
    assert x["usable"] and x["restart_ms"] == 50.0 and x["S_diff_ms"] == 0


def test_a_ship30_cycle_without_a_new_lease_is_excluded(tmp_path):
    r = cell(tmp_path, "ship-30", 70.0, sessions=4, break_check=2)
    doc = R.cycles(str(r), "ship-30")
    bad = [c for c in doc["cycles"] if c["fault"]]
    assert [c["fault"] for c in bad] == ["no_new_lease"]
    s = R.cell_summary(doc)
    assert s["good"] == 2 and abs(s["excluded_share"] - 1 / 3) < 1e-9 and s["usable"] is False


def test_check_rules():
    assert R.check("ship-300", {"leases": ["a"], "execs": ["a", "a", "a", "a"]}) is None
    assert R.check("ship-300", {"leases": ["a", "b"], "execs": ["a", "a", "b"]}) == "2_leases"
    assert R.check("ship-30", {"leases": ["a", "b"], "execs": ["a", "a", "b"]}) is None
    assert R.check("ship-30", {"leases": ["a", "b"], "execs": ["a", "a", "a"]}) == "f_not_on_new_vm"
    assert R.check("ship-30", {"leases": ["a"], "execs": ["a"]}) == "no_f_exec"
