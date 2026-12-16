"""Tests for analysis/resume.py (pytest), on synthetic cells."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import resume as M  # noqa: E402

T0 = 1_800_000_000.0


def ts(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def cell(tmp, arm, f_ms, age=60, sessions=6, early_f=None, no_pause=None, new_lease=None):
    d = tmp / arm / "shell_read" / f"a{age}"
    d.mkdir(parents=True)
    calls, wl, pauser, req = [], [], [], 0
    for k in range(sessions):
        key, base, vm = f"e15-key-0-{k}", T0 + 1000 * k, f"vm-{k}"
        wl.append(f'x vmpool: lease start workspace_key="{key}" vm={vm} mode=lease')
        f_vm = vm
        if k == new_lease:
            wl.append(f'x vmpool: lease start workspace_key="{key}" vm=vm-x{k} mode=lease')
            f_vm = f"vm-x{k}"
        for i, (send, dur) in enumerate([(0, 10), (0.01, 10), (age + 0.02, f_ms), (age + 0.02 + f_ms / 1000, 9)]):
            calls.append({"session": key, "call": i, "class": "shell_read", "ts": ts(base + send), "observed_ms": dur, "status": "ok"})
            req += 1
            wl.append(f'x vmpool: exec req={req} workspace_key="{key}" kind=shell vm={f_vm if i >= 2 else vm} cold="" '
                      f'exit=0 err=<nil> start_ms=1 dur_ms={dur}')
        if arm == "paused" and k != no_pause:
            pauser += [{"event": "act", "session": key, "vm": vm, "pause_ms": 1, "reclaim_ms": 200, "t_ms": int((base + 35.3) * 1000)},
                       {"event": "resume", "session": key, "vm": vm, "resume_ms": 2, "t_ms": int((base + age - 3) * 1000)},
                       {"event": "F", "session": key, "vm": vm, "fault": "f_before_resume" if k == early_f else None,
                        "t_ms": int((base + age + 1) * 1000)}]
    (d / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    (d / "worker.log").write_text("\n".join(wl) + "\n")
    (d / "pauser.jsonl").write_text("".join(json.dumps(r) + "\n" for r in pauser))
    return d


def write(d, arm):
    (d / "cycles.json").write_text(json.dumps(M.cycles(str(d), arm)))


def test_resume_cost_per_age(tmp_path):
    write(cell(tmp_path, "kept", 20.0), "kept")
    write(cell(tmp_path, "paused", 30.0), "paused")
    s = M.summary(str(tmp_path))
    assert s["cells"]["kept/shell_read/a60"]["good"] == 5 and s["cells"]["paused/shell_read/a60"]["good"] == 5
    r = s["resume_cost"]["shell_read"]["60"]
    assert r["usable"] and r["resume_cost_ms"] == 12.0  # 30 + 2 ms resume, less 20


def test_exclusions_and_the_usable_rule(tmp_path):
    d = cell(tmp_path, "paused", 30.0, early_f=2, no_pause=3, new_lease=4)
    doc = M.cycles(str(d), "paused")
    faults = {c["session"][-1]: c["fault"] for c in doc["cycles"]}
    assert faults["2"] == "f_before_resume" and faults["3"] == "no_pause" and faults["4"] == "2_leases"
    s = M.cell_summary(doc)
    assert s["good"] == 2 and s["usable"] is False  # three of five excluded


def test_kept_cells_have_no_resume(tmp_path):
    doc = M.cycles(str(cell(tmp_path, "kept", 20.0)), "kept")
    assert all(c["resume_ms"] == 0 and c["F_total_ms"] == c["F_ms"] for c in doc["cycles"])
