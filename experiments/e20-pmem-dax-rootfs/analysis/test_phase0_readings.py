"""Tests for analysis/phase0_readings.py (pytest)."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import phase0_readings as p0  # noqa: E402

MIB = 1 << 20


def ts(epoch):
    d = datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + "%09d" % (d.microsecond * 1000) + "Z"


def tick(t, priv_mib, cur_mib=None, standby=True):
    vms = [{"cg": "vm-lease", "memory_current": (cur_mib or priv_mib) * MIB,
            "stat": {"file": 10 * MIB, "file_mapped": 4 * MIB, "shmem": 0, "file_dirty": 1 * MIB, "file_writeback": 0},
            "rollup": {"Private_Clean": 0, "Private_Dirty": priv_mib * MIB, "Pss": priv_mib * MIB, "Rss": priv_mib * MIB},
            "pmem": {"Rss": 0}, "majflt": 1}]
    if standby:
        vms.append({"cg": "vm-standby", "memory_current": 2 * MIB, "stat": {}, "rollup": {"Private_Dirty": 1 * MIB}})
    return {"t": t, "host": {"MemTotal": 1000 * MIB, "MemAvailable": 900 * MIB}, "pin": None, "files": {}, "vms": vms}


def calls_file(tmp, t0=1000.0):
    rows = [{"session": "s1", "call": 0, "class": "py_import", "ts": ts(t0), "observed_ms": 2000, "status": "ok"},
            {"session": "s1", "call": 1, "class": "py_import", "ts": ts(t0 + 2), "observed_ms": 1000, "status": "ok"},
            {"session": "s1", "call": 2, "class": "py_short", "ts": ts(t0 + 80), "observed_ms": 50, "status": "ok"}]
    p = os.path.join(tmp, "calls.jsonl")
    with open(p, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return p


def samples():
    # Second call ends at 1000 + 2 + 1 = 1003 s. The private memory peaks during the calls, then falls.
    s = [tick(1000.5, 100), tick(1002.5, 300), tick(1003.5, 280)]
    s += [tick(1003.0 + d, 250 if d < 30 else 60) for d in range(5, 77)]
    return s


def test_readings_offsets_and_vm_choice(tmp_path):
    doc = p0.readings(p0.load_calls(calls_file(str(tmp_path))), samples(), "blk")
    (s,) = doc["sessions"]
    r = s["readings"]
    assert s["class"] == "py_import" and s["ok"] and s["first_ms"] == 2000 and s["second_ms"] == 1000
    assert r["peak"]["private"] == 300 * MIB and r["peak"]["cg"] == "vm-lease"
    assert r["plus15"]["t"] == 1018.0 and r["plus15"]["private"] == 250 * MIB
    assert r["plus45"]["t"] == 1048.0 and r["plus45"]["private"] == 60 * MIB
    assert r["tail"]["t"] == 1079.0  # next call sent at 1080 s, tail is 1 s before
    # charge = memory.current - (file - file_mapped - shmem - file_dirty - file_writeback)
    assert r["plus15"]["charge"] == 250 * MIB - 5 * MIB
    assert r["plus15"]["host_used"] == 100 * MIB


def test_missing_reading_is_none(tmp_path):
    short = [t for t in samples() if t["t"] < 1030]
    doc = p0.readings(p0.load_calls(calls_file(str(tmp_path))), short, "blk")
    assert doc["sessions"][0]["readings"]["plus45"] is None


def test_pair_one_copy(tmp_path):
    rows = []
    for sess, t in (("a", 1000.0), ("b", 1100.0)):
        rows += [{"session": sess, "call": 0, "class": "py_import", "ts": ts(t), "observed_ms": 1000, "status": "ok"},
                 {"session": sess, "call": 1, "class": "py_import", "ts": ts(t + 1), "observed_ms": 1000, "status": "ok"},
                 {"session": sess, "call": 2, "class": "py_short", "ts": ts(t + 80), "observed_ms": 50, "status": "ok"}]
    p = tmp_path / "calls.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    # Session b's second call ends at 1000 + 102 s; its plus15 tick is at 1117 s.
    def vm(cg, priv, rss, pss):
        return {"cg": cg, "memory_current": priv * MIB, "stat": {"file_mapped": 1 * MIB},
                "rollup": {"Private_Dirty": priv * MIB}, "pmem": {"Rss": rss * MIB, "Pss": pss * MIB}}
    tick_ = {"t": 1117.0, "host": {}, "pin": None, "files": {"rootfs": 210 * MIB},
             "vms": [vm("a", 120, 200, 100), vm("b", 130, 200, 100), vm("standby", 2, 0, 0)]}
    d = p0.pair(p0.load_calls(str(p)), [tick_])
    assert [v["cg"] for v in d["vms"]] == ["a", "b"]
    assert d["one_copy"] and d["max_pmem_rss"] == 200 * MIB and d["sum_pmem_rss"] == 400 * MIB
    tick_["files"]["rootfs"] = 400 * MIB  # two copies
    assert not p0.pair(p0.load_calls(str(p)), [tick_])["one_copy"]
    # Pinned: the whole file is resident and charged to the pin; the VMs' pmem Pss is below their Rss.
    tick_["files"]["rootfs"] = 842 * MIB
    tick_["pin"] = 849 * MIB
    assert p0.pair(p0.load_calls(str(p)), [tick_])["one_copy"]


def doc(arm, priv_mib):
    return {"arm": arm, "sessions": [{"class": "py_import", "readings": {"plus15": {"own": priv_mib * MIB}}},
                                     {"class": "py_short", "readings": {"plus15": {"own": 1 * MIB}}}]}


def test_gate_pass_and_fail():
    g = p0.gate(doc("blk", 300), doc("dax", 100))
    assert g["pass"] and g["saving_mib"] == 200.0
    # 32 MiB floor: a 20 MiB saving fails even at 40% of blk.
    assert not p0.gate(doc("blk", 50), doc("dax", 30))["pass"]
    # 10% floor: a 40 MiB saving on 1000 MiB fails.
    assert not p0.gate(doc("blk", 1000), doc("dax", 960))["pass"]


def test_summary_table(tmp_path, capsys):
    d = tmp_path / "baked" / "blk" / "ship-300" / "py_import"
    d.mkdir(parents=True)
    r = {"own": 250 * MIB, "files": {"rootfs": 300 * MIB}}
    (d / "readings.json").write_text(json.dumps({"arm": "x", "sessions": [{
        "ok": True, "first_ms": 812.4, "second_ms": 455.0,
        "readings": {"peak": {"own": 400 * MIB}, "plus15": r, "plus45": None, "tail": {"own": 60 * MIB}}}]}))
    out = p0.summary(str(tmp_path))
    assert "| baked | blk | ship-300 | py_import | yes | 812 | 455 | 400 | 250 | - | 60 | 300 |" in out


def test_ts_epoch_nanoseconds():
    assert p0.ts_epoch("2026-12-10T21:17:53.497817936Z") == pytest_approx(1796937473.497818)
    assert p0.ts_epoch("2026-12-10T21:17:53Z") == 1796937473.0


def pytest_approx(x):
    import pytest
    return pytest.approx(x, abs=1e-5)


def test_own_excludes_the_pmem_vma():
    vm = {"rollup": {"Private_Clean": 100 * MIB, "Private_Dirty": 80 * MIB},
          "pmem": {"Private_Clean": 100 * MIB, "Private_Dirty": 0}}
    assert p0.private(vm) == 180 * MIB and p0.own(vm) == 80 * MIB
    assert p0.own({"rollup": {"Private_Dirty": 5 * MIB}}) == 5 * MIB  # blk: no pmem VMA


def test_exec_vms_and_set_match(tmp_path):
    p = tmp_path / "worker.log"
    p.write_text('2026-12-11T06:09:42Z vmpool: exec req=1 workspace_key="k" kind=command vm=vm-52 cold="x" exit=0\n'
                 '2026-12-11T06:10:11Z vmpool: exec req=2 workspace_key="k" kind=command vm=vm-55 cold="y" exit=0\n')
    assert p0.exec_vms(str(p)) == {"k": frozenset({"vm-52", "vm-55"})}
    tick_ = {"vms": [{"vm_id": "vm-99", "memory_current": 9 * MIB}, {"vm_id": "vm-55", "memory_current": 1 * MIB}]}
    assert p0.the_vm(tick_, frozenset({"vm-52", "vm-55"}))["vm_id"] == "vm-55"
    assert p0.the_vm(tick_, frozenset({"vm-1"})) is None
