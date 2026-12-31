"""Tests for cstates.py: E26 SPEC §3's per-core C-state captures and §9's per-thread CPU split (PLAN Task 5)."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cstates as C  # noqa: E402

TD = os.path.join(HERE, "testdata")


def snap(cpus, ts=1000.0):
    """A cpuidle snapshot as cstate.sh writes it: cpus {"cpuN": [(name, usage, time_us, disable), ...]}."""
    return {"ts": ts, "driver": "intel_idle", "governor": "menu",
            "cpus": {cpu: {"online": 1, "states": {"state%d" % i: {"name": n, "usage": u, "time": t, "disable": d,
                                                                    "latency": 0, "residency": 0}
                                                    for i, (n, u, t, d) in enumerate(states)}}
                     for cpu, states in cpus.items()}}


def test_residency_shares():
    # time deltas: cpu0 POLL 10, C1 20, C1E 30, C6 140; cpu1 POLL 0, C1 20, C1E 30, C6 150 -> 400 us of idle
    start = snap({"cpu0": [("POLL", 1, 100, 0), ("C1", 1, 100, 0), ("C1E", 1, 100, 0), ("C6", 1, 100, 0)],
                  "cpu1": [("POLL", 1, 100, 0), ("C1", 1, 100, 0), ("C1E", 1, 100, 0), ("C6", 1, 100, 0)]})
    end = snap({"cpu0": [("POLL", 2, 110, 0), ("C1", 3, 120, 0), ("C1E", 4, 130, 0), ("C6", 5, 240, 0)],
                "cpu1": [("POLL", 1, 100, 0), ("C1", 3, 120, 0), ("C1E", 4, 130, 0), ("C6", 5, 250, 0)]}, ts=2000.0)
    r = C.residency(start, end)
    assert r == pytest.approx({"POLL": 10 / 400, "C1": 40 / 400, "C1E": 60 / 400, "C6": 290 / 400})
    assert sum(r.values()) == pytest.approx(1.0)


def test_residency_reads_snapshot_files(tmp_path):
    start = snap({"cpu0": [("POLL", 0, 0, 0), ("C6", 0, 0, 0)]})
    end = snap({"cpu0": [("POLL", 1, 25, 0), ("C6", 1, 75, 0)]})
    (tmp_path / "s.json").write_text(json.dumps(start))
    (tmp_path / "e.json").write_text(json.dumps(end))
    assert C.residency(str(tmp_path / "s.json"), str(tmp_path / "e.json")) == pytest.approx({"POLL": 0.25, "C6": 0.75})


def test_residency_disabled_state_reads_zero():
    # X2-deep: POLL, C1 and C1E disabled on every CPU; their counters do not move. Each still reads, as 0.0.
    states0 = [("POLL", 5, 50, 1), ("C1", 5, 50, 1), ("C1E", 5, 50, 1), ("C6", 5, 50, 0)]
    states1 = [("POLL", 5, 50, 1), ("C1", 5, 50, 1), ("C1E", 5, 50, 1), ("C6", 9, 950, 0)]
    r = C.residency(snap({"cpu0": states0, "cpu1": states0}), snap({"cpu0": states1, "cpu1": states1}))
    assert r == {"POLL": 0.0, "C1": 0.0, "C1E": 0.0, "C6": 1.0}


def test_residency_offline_cpu_and_missing_cpu():
    # cpu1 offline (SMT off): its states never move and add nothing. cpu2 is in the end snapshot only: left out.
    start = snap({"cpu0": [("C1", 0, 0, 0), ("C6", 0, 0, 0)], "cpu1": [("C1", 7, 70, 0), ("C6", 7, 70, 0)]})
    start["cpus"]["cpu1"]["online"] = 0
    end = snap({"cpu0": [("C1", 1, 10, 0), ("C6", 1, 30, 0)], "cpu1": [("C1", 7, 70, 0), ("C6", 7, 70, 0)],
                "cpu2": [("C1", 1, 1000, 0), ("C6", 1, 0, 0)]})
    end["cpus"]["cpu1"]["online"] = 0
    assert C.residency(start, end) == pytest.approx({"C1": 0.25, "C6": 0.75})


def test_residency_refuses_counter_step_back_and_no_idle():
    a = snap({"cpu0": [("C6", 1, 100, 0)]})
    with pytest.raises(ValueError):
        C.residency(a, snap({"cpu0": [("C6", 1, 50, 0)]}))
    with pytest.raises(ValueError):
        C.residency(a, a)


def test_turbostat_cores_parses_per_core_rows():
    # E24's information rung N=320 (raw data, runs/default/e24-resident/N320-info/turbostat.txt, its first three
    # 10 s intervals): 96 CPUs per interval, the summary rows (Core "-") left out
    rows = C.turbostat_cores(os.path.join(TD, "turbostat-e24-N320-info-head.txt"))
    assert len(rows) == 3 * 96
    assert {r["interval"] for r in rows} == {0, 1, 2}
    assert sorted(r["cpu"] for r in rows if r["interval"] == 0) == list(range(96))
    assert rows[0] == {"interval": 0, "core": 0, "cpu": 48, "Busy%": 17.76, "Bzy_MHz": 3269.0, "C1%": 0.0,
                       "C1E%": 3.18, "C6%": 79.1}
    # PkgWatt is a package counter: only on the package's first CPU's row (one package here)
    assert [(r["cpu"], r["PkgWatt"]) for r in rows if r["interval"] == 0 and "PkgWatt" in r] == [(0, 362.82)]
    # E24's turbostat guard sample (chain/info-turbostat-check.txt): one 1 s interval
    check = C.turbostat_cores(os.path.join(TD, "turbostat-e24-check.txt"))
    assert len(check) == 96 and {r["interval"] for r in check} == {0}
    assert check[1] == {"interval": 0, "core": 0, "cpu": 0, "Busy%": 0.05, "Bzy_MHz": 3545.0, "C1%": 0.0,
                        "C1E%": 0.8, "C6%": 99.16, "PkgWatt": 76.47}


def test_turbostat_cores_e26_columns():
    # E26's --show columns (Core,CPU,Bzy_MHz,Busy%,POLL%,C1%,C1E%,C6%,CoreTmp,PkgWatt), keyed by the header's names
    rows = C.turbostat_cores(os.path.join(TD, "turbostat-e26-synthetic.txt"))
    assert len(rows) == 8
    assert rows[0] == {"interval": 0, "core": 0, "cpu": 0, "Bzy_MHz": 2700.0, "Busy%": 20.0, "POLL%": 0.2,
                       "C1%": 2.0, "C1E%": 4.0, "C6%": 73.8, "CoreTmp": 56.0, "PkgWatt": 200.0}
    # a core's second thread has no core (CoreTmp) or package (PkgWatt) counter; a core's first thread has CoreTmp
    assert rows[1] == {"interval": 0, "core": 0, "cpu": 2, "Bzy_MHz": 2699.0, "Busy%": 10.0, "POLL%": 0.1,
                       "C1%": 1.0, "C1E%": 2.0, "C6%": 86.9}
    assert rows[2]["CoreTmp"] == 54.0 and "PkgWatt" not in rows[2]
    assert [(r["interval"], r["cpu"]) for r in rows[4:]] == [(1, 0), (1, 2), (1, 1), (1, 3)]


def test_turbostat_cores_skips_lines_outside_the_table(tmp_path):
    p = tmp_path / "t.txt"
    p.write_text("turbostat version 2024.05.10 - Len Brown <lenb@kernel.org>\nCPUID(0): GenuineIntel\n"
                 + open(os.path.join(TD, "turbostat-e26-synthetic.txt")).read())
    assert len(C.turbostat_cores(str(p))) == 8
    (tmp_path / "e.txt").write_text("")
    assert C.turbostat_cores(str(tmp_path / "e.txt")) == []


def tick(ts, vms, sampler=(0.5, 1.5), clk=100):
    """One threadcpu.jsonl line: vms [(pid, start, [(tid, comm, utime, stime), ...]), ...]."""
    return json.dumps({"ts": ts, "clk_tck": clk, "vm_procs": len(vms),
                       "vms": [{"pid": p, "start": s, "threads": [{"tid": t, "comm": c, "utime": u, "stime": st,
                                                                    "guest_time": u}
                                                                   for t, c, u, st in th]}
                               for p, s, th in vms],
                       "sampler": {"self_s": sampler[0], "children_s": sampler[1]}})


def test_thread_split_names_vcpu_threads(tmp_path):
    # VM 10: vCPU threads "fc_vcpu 0", "fc_vcpu 1"; the VMM's "firecracker" and "fc_api". Seen twice: its last
    # (cumulative) reading counts, once. VM 20 seen once. Clock ticks at 100 Hz.
    vm10a = (10, 5, [(10, "firecracker", 10, 10), (11, "fc_api", 0, 10), (12, "fc_vcpu 0", 100, 50),
                     (13, "fc_vcpu 1", 50, 0)])
    vm10b = (10, 5, [(10, "firecracker", 20, 20), (11, "fc_api", 0, 10), (12, "fc_vcpu 0", 300, 100),
                     (13, "fc_vcpu 1", 100, 0)])
    vm20 = (20, 6, [(20, "firecracker", 30, 20), (21, "fc_vcpu 0", 200, 0)])
    p = tmp_path / "threadcpu.jsonl"
    p.write_text("\n".join([tick(60, [vm10a]), tick(120, [vm10b, vm20], sampler=(0.75, 2.25))]) + "\n")
    out = C.thread_split(str(p))
    assert out == pytest.approx({"guest_s": (300 + 100 + 100 + 200) / 100, "vmm_s": (40 + 10 + 50) / 100,
                                 "sampler_s": 3.0})
    assert set(out) == {"guest_s", "vmm_s", "sampler_s"}


def test_thread_split_pid_reuse_is_another_vm(tmp_path):
    # the same pid with another start time is a new VM: both count
    a = (10, 5, [(10, "firecracker", 10, 0), (11, "fc_vcpu 0", 100, 0)])
    b = (10, 900, [(10, "firecracker", 5, 0), (11, "fc_vcpu 0", 40, 0)])
    p = tmp_path / "threadcpu.jsonl"
    p.write_text(tick(60, [a]) + "\n" + tick(120, [b]) + "\n")
    assert C.thread_split(str(p)) == pytest.approx({"guest_s": 1.4, "vmm_s": 0.15, "sampler_s": 2.0})


def test_thread_split_empty_file_is_unread(tmp_path):
    # e26-host has no VMs: threadcpu.sh writes an empty file (and a note). Nothing read is null, never 0.
    p = tmp_path / "threadcpu.jsonl"
    p.write_text("")
    assert C.thread_split(str(p)) == {"guest_s": None, "vmm_s": None, "sampler_s": None}
