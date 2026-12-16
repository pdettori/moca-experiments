"""Tests for analysis/stage_a.py (pytest), on a synthetic cell."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import stage_a as A  # noqa: E402

MIB = 1 << 20
T0 = 1_800_000_000.0


def ts(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def vm(vid, own_mib, swap_mib=0, cg="cg-1"):
    return {"cg": cg, "vm_id": vid, "memory_current": own_mib * MIB, "swap_current": swap_mib * MIB, "swap_max": 0,
            "rollup": {"Private_Clean": 0, "Private_Dirty": own_mib * MIB}, "pmem": None, "stat": {}}


def write_cell(tmp, sessions=("s-00", "s-01"), arm="lease-zram", contaminate=False, host_extra_swap=0):
    d = str(tmp)
    calls, wl, pauser, samples = [], [], [], []
    for k, s in enumerate(sessions):
        base = T0 + k * 100
        vid = f"vm-{k}"
        wl.append(f'2026-12-13T00:00:00Z vmpool: lease start workspace_key="e15-key-0-{k}" vm={vid} mode=lease')
        # call 0 at +0 (1 s), call 1 at +1 (17 s), F at +71 (0.5 s), S at +71.5, close at +72
        for i, (send, dur) in enumerate([(0, 1000), (1, 17000), (71, 500), (71.5, 400), (72, 50)]):
            calls.append({"session": f"e15-key-0-{k}", "trace": s, "call": i, "class": "py_import",
                          "ts": ts(base + send), "observed_ms": dur, "status": "ok"})
        act_end = base + 18 + 35 + 0.2
        res_t = base + 68
        pauser += [{"event": "F", "session": f"e15-key-0-{k}", "vm": vid, "fault": None, "t_ms": int((base + 71.6) * 1000)},
                   {"event": "act", "session": f"e15-key-0-{k}", "vm": vid, "pause_ms": 5, "reclaim_ms": 150, "t_ms": int(act_end * 1000),
                    "late_ms": 3, "reclaim_stime_s": 0.1, "reclaim_result": "eagain",
                    "before": {"current": 80 * MIB, "swap": 0}, "after": {"current": 10 * MIB, "swap": 70 * MIB},
                    "swap_max_after": "0"},
                   {"event": "resume", "session": f"e15-key-0-{k}", "vm": vid, "resume_ms": 4, "t_ms": int(res_t * 1000), "late_ms": 1}]
        for t in range(0, 100):
            tt = base + t
            if tt < act_end - 0.2:
                v = vm(vid, 80)
            elif tt < base + 71:
                v = vm(vid, 10, 70)
            else:
                v = vm(vid, 40, 40)
            if contaminate and k == 1 and t == 30:
                v = vm(vid, 80, 5)  # swap before the act window
            sw = v["swap_current"]
            samples.append({"t": tt, "host": {"MemTotal": 1, "MemAvailable": 1, "SwapTotal": 1 << 40,
                                              "SwapFree": (1 << 40) - sw - host_extra_swap},
                            "zram": {"orig_data_size": 70 * MIB, "mem_used_total": 25 * MIB}, "vms": [v]})
    for name, rows in (("calls.jsonl", calls), ("pauser.jsonl", pauser), ("samples.jsonl", samples)):
        with open(os.path.join(d, name), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    with open(os.path.join(d, "worker.log"), "w") as f:
        f.write("\n".join(wl) + "\n")
    return d


def test_cycle_figures(tmp_path):
    d = write_cell(tmp_path)
    doc = A.cycles(d, "lease-zram", 35)
    cs = {c["session"]: c for c in doc["cycles"]}
    assert cs["e15-key-0-0"]["warmup"] and not cs["e15-key-0-1"]["warmup"]
    c = cs["e15-key-0-1"]
    assert c["ok"] and c["fault"] is None
    assert c["F_ms"] == 500 and c["S_ms"] == 400 and c["resume_ms"] == 4 and c["F_total_ms"] == 504
    assert abs(c["idle_s"] - 53.0) < 1e-6  # call 1 ends at +18, F sent at +71
    bf = c["before_F"]
    assert bf["own"] == 10 * MIB and bf["swap"] == 70 * MIB
    assert abs(bf["zram_ratio"] - 25 / 70) < 1e-9
    assert abs(bf["net"] - (10 * MIB + 70 * MIB * 25 / 70)) < 1  # 35 MiB
    assert c["plus25"]["own"] == 80 * MIB
    assert c["act"]["reclaim_result"] == "eagain"
    assert doc["contamination"] == []


def test_summary_counts_only_good_cycles(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01", "s-02"))
    s = A.cell_summary(A.cycles(d, "lease-zram", 35))
    assert s["cycles"] == 2 and s["good"] == 2 and s["failed"] == 0 and s["fault_share"] == 0
    assert abs(s["before_F_net_mib"]["median"] - 35.0) < 1e-6
    assert s["F_total_ms"]["median"] == 504 and s["reclaim_freed_mib"]["median"] == 70


def test_swap_rise_outside_window_flags_the_cycle(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01"), contaminate=True)
    doc = A.cycles(d, "lease-zram", 35)
    c = [x for x in doc["cycles"] if x["session"] == "e15-key-0-1"][0]
    assert c["fault"] == "swap_rise_outside_window"
    assert A.cell_summary(doc)["good"] == 0


def test_host_swap_not_held_by_vms_is_flagged(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01"), host_extra_swap=64 * MIB)
    doc = A.cycles(d, "lease-zram", 35)
    assert any(f["kind"] == "host_swap_not_vms" for f in doc["contamination"])
    assert [x for x in doc["cycles"] if x["session"] == "e15-key-0-1"][0]["fault"] == "host_swap_not_vms"


def test_short_session_is_a_failure(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01"))
    rows = [json.loads(l) for l in open(os.path.join(d, "calls.jsonl"))]
    with open(os.path.join(d, "calls.jsonl"), "w") as f:
        for r in rows:
            if not (r["trace"] == "s-01" and r["call"] == 4):
                f.write(json.dumps(r) + "\n")
    s = A.cell_summary(A.cycles(d, "lease-zram", 35))
    assert s["failed"] == 1 and s["good"] == 0


def test_windows_open_until_resume():
    w = A.windows([{"event": "act", "vm": "v", "pause_ms": 10, "reclaim_ms": 990, "t_ms": 11_000},
                   {"event": "resume", "vm": "v", "t_ms": 20_000},
                   {"event": "act", "vm": "w", "pause_ms": 0, "reclaim_ms": 0, "t_ms": 30_000}])
    assert w["v"] == [(10.0, 20.0)] and w["w"][0][1] == float("inf")


def test_host_swap_below_the_vms_is_read_skew_not_a_flag(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01"), host_extra_swap=-64 * (1 << 20))
    doc = A.cycles(d, "lease-zram", 35)
    assert doc["contamination"] == []


def test_host_swap_inside_an_act_window_is_not_a_flag(tmp_path):
    d = write_cell(tmp_path, sessions=("s-00", "s-01"))
    samples = [json.loads(l) for l in open(os.path.join(d, "samples.jsonl"))]
    act_t = T0 + 100 + 18 + 35  # session 1's act window starts about here
    for smp in samples:
        if abs(smp["t"] - act_t) < 0.6:
            smp["host"]["SwapFree"] -= 64 * MIB  # meminfo ahead of the cgroup during the write
    with open(os.path.join(d, "samples.jsonl"), "w") as f:
        for smp in samples:
            f.write(json.dumps(smp) + "\n")
    assert A.cycles(d, "lease-zram", 35)["contamination"] == []


def test_warmup_is_the_first_session_sent_not_the_corpus_00(tmp_path):
    # the driver ran trace s-01 first: it is the warm-up, whatever its name
    d = write_cell(tmp_path, sessions=("s-01", "s-00", "s-02"))
    doc = A.cycles(d, "lease-zram", 35)
    warm = [c["session"] for c in doc["cycles"] if c["warmup"]]
    assert warm == ["e15-key-0-0"]
