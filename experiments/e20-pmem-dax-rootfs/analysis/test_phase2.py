"""Tests for analysis/phase2.py (pytest)."""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import phase2  # noqa: E402

MIB = 1 << 20


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000000Z")


def call(sess, i, cls, send, ms, win=True):
    c = {"session": sess, "call": i, "class": cls, "ts": iso(send), "observed_ms": ms, "status": "ok", "in_window": win}
    c["send_epoch"] = send
    c["end_epoch"] = send + ms / 1000.0
    return c


def vm(vid, own_mib, cur_mib=None):
    return {"vm_id": vid, "memory_current": (cur_mib or own_mib) * MIB, "stat": {"file": 0},
            "rollup": {"Private_Dirty": own_mib * MIB}, "pmem": {}}


def tick(t, vms, used_mib, rootfs_mib=100, pin=None):
    return {"t": t, "host": {"MemTotal": 10000 * MIB, "MemAvailable": (10000 - used_mib) * MIB}, "pin": pin,
            "files": {"rootfs": rootfs_mib * MIB}, "vms": vms}


def test_readings_latency_crosscheck(tmp_path):
    calls = [call("s1", 0, "py_import", 1000, 2000), call("s1", 1, "py_import", 1100, 500),
             call("s1", 2, "py_short", 1200, 50), call("s2", 0, "py_grep", 1001, 300), call("s2", 1, "py_grep", 1010, 100)]
    starts = {"s1": [(1000.0, "vm-1")], "s2": [(1001.0, "vm-2")]}
    samples = [tick(990, [], 1000)]  # base: before the first call
    for t in range(1000, 1260, 5):
        samples.append(tick(t, [vm("vm-1", 200), vm("vm-2", 50)], 1000 + 2 * (250 + 100) / 2))
    m = phase2.metrics(calls, samples, starts, [50.0, 60.0, 70.0], n=2, lease=True)
    # s1 call 0 ends at 1002; next sent at 1100 > 1002 + 45: both readings; call 1 ends 1100.5, next at 1200: both;
    # s2 call 0 ends 1001.3, next at 1010 < +15: none; s2 call 1 (last): both. py_short (last): both.
    assert m["readings"]["plus15"]["n"] == 4 and m["readings"]["plus45"]["n"] == 4
    # host per VM = own + rootfs 100 MiB / 2
    hp = sorted(r for r in [200 + 50, 200 + 50, 50 + 50, 200 + 50])
    assert abs(m["readings"]["plus15"]["host_per_vm_mib"]["mean"] - sum(hp) / 4) < 1e-6
    assert m["latency"]["py_import"]["first"]["median"] == 2000 and m["latency"]["py_import"]["second"]["p95"] == 500
    assert m["latency"]["py_short"]["post_idle_first"]["n"] == 1  # sent 99.5 s after the previous call ended
    assert m["restore_ms"]["p95"] == 70.0
    # cross-check: host change per VM 350/2 = 175 MiB, VMs + shared = (250 + 100) / 2 = 175 MiB
    assert abs(m["crosscheck"]["ratio"] - 1.0) < 1e-9


def test_vm_at_takes_the_latest_lease_start():
    starts = {"k": [(100.0, "vm-1"), (500.0, "vm-9")]}
    assert phase2.vm_at(starts, "k", 300) == "vm-1" and phase2.vm_at(starts, "k", 499.5) == "vm-9"
    assert phase2.vm_at(starts, "k", 50) is None


def test_lease_starts_and_restores(tmp_path):
    p = tmp_path / "worker.log"
    p.write_text('2026-12-11T05:00:00Z vmpool: lease start workspace_key="k1" vm=vm-3 mode=lease\n'
                 '2026-12-11T05:00:01Z vmpool: restore phases id=vm-4 prep_us=1 total_us=55000\n')
    assert phase2.lease_starts(str(p)) == {"k1": [(datetime.datetime(2026, 12, 11, 5, 0, tzinfo=datetime.timezone.utc).timestamp(), "vm-3")]}
    assert phase2.restores_ms(str(p)) == [55.0]


def test_shared_counts_a_pinned_file_once():
    # Phase 0's pinned record: the pin's charge is the resident file plus its page tables.
    t = {"files": {"rootfs": 882900992}, "pin": 889872384}
    assert phase2.shared(t) == 889872384
    assert phase2.shared({"files": {"rootfs": 100 * MIB}, "pin": None}) == 100 * MIB
    assert phase2.shared({"files": {}, "pin": None}) == 0
