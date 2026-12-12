"""Tests for rig/vm_sampler.py against fake /proc and cgroup trees (pytest)."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import vm_sampler  # noqa: E402

SMAPS = """\
7f0000000000-7f0040000000 rw-p 00000000 103:02 11 /srv/e15/jail/firecracker/vm1/root/memfile
Rss:              204800 kB
Pss:              102400 kB
Pss_Anon:          51200 kB
Pss_File:          51200 kB
Shared_Clean:     153600 kB
Shared_Dirty:          0 kB
Private_Clean:         0 kB
Private_Dirty:     51200 kB
Swap:                  0 kB
Locked:                0 kB
7f0040000000-7f0060000000 r--s 00000000 103:02 12 /srv/e15/jail/firecracker/vm1/root/rootfs
Rss:               40960 kB
Pss:               20480 kB
Pss_Anon:              0 kB
Pss_File:          20480 kB
Shared_Clean:      40960 kB
Shared_Dirty:          0 kB
Private_Clean:         0 kB
Private_Dirty:         0 kB
Swap:                  0 kB
Locked:                0 kB
"""


def mk(tmp, rel, text):
    p = os.path.join(tmp, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    return p


def fake(tmp):
    proc = os.path.join(tmp, "proc")
    vmcg = os.path.join(tmp, "cg", "e15-vms.slice")
    mk(tmp, "proc/meminfo", "MemTotal: 1000 kB\nMemAvailable: 600 kB\nCached: 100 kB\nMlocked: 10 kB\nOther: 5 kB\n")
    # VM 1: a firecracker process with a pmem mapping.
    mk(tmp, "cg/e15-vms.slice/vm1/cgroup.procs", "101\n")
    mk(tmp, "cg/e15-vms.slice/vm1/memory.current", "123456\n")
    mk(tmp, "cg/e15-vms.slice/vm1/memory.stat", "anon 1000\nfile 2000\nfile_mapped 300\nshmem 0\nother 9\npgmajfault 7\n")
    mk(tmp, "proc/101/comm", "firecracker\n")
    mk(tmp, "proc/101/cmdline", "/firecracker\0--id\0vm-7\0--start-time-us\x001\0")
    mk(tmp, "proc/101/stat", "101 (fire cracker) S 1 101 101 0 -1 4194560 10 0 42 0 1 2 0 0 20 0 1 0 5 0 0\n")
    mk(tmp, "proc/101/smaps", SMAPS)
    mk(tmp, "proc/101/smaps_rollup", "\n".join(l for l in SMAPS.splitlines()[1:11] if l.endswith("kB")) + "\n")
    # The worker's own cgroup: no firecracker, so not a VM.
    mk(tmp, "cg/e15-vms.slice/worker/cgroup.procs", "200\n")
    mk(tmp, "proc/200/comm", "microvm-worker\n")
    return proc, vmcg


def test_vmstat_thp(tmp_path):
    proc, _ = fake(str(tmp_path))
    mk(str(tmp_path), "proc/vmstat", "nr_free_pages 9\nthp_split_page 3\nthp_split_pmd 5\nthp_split_pud 1\n")
    assert vm_sampler.vmstat(proc) == {"thp_split_page": 3, "thp_split_pmd": 5}


def test_meminfo_bytes(tmp_path):
    proc, _ = fake(str(tmp_path))
    m = vm_sampler.meminfo(proc)
    assert m == {"MemTotal": 1024000, "MemAvailable": 614400, "Cached": 102400, "Mlocked": 10240}


def test_vm_entry_and_pmem_vma(tmp_path):
    proc, vmcg = fake(str(tmp_path))
    cgs = vm_sampler.vm_cgroups(vmcg)
    entries = [e for e in (vm_sampler.vm_entry(c, proc) for c in cgs) if e]
    assert [e["cg"] for e in entries] == ["vm1"]  # the worker's cgroup is not a VM
    e = entries[0]
    assert e["memory_current"] == 123456
    assert e["vm_id"] == "vm-7"
    assert e["stat"] == {"anon": 1000, "file": 2000, "file_mapped": 300, "shmem": 0, "pgmajfault": 7}
    assert e["majflt"] == 42  # field 12, with a space in comm
    assert e["cpu_ticks"] == 1 + 2  # fields 14 and 15
    assert e["pmem"]["Rss"] == 40960 * 1024 and e["pmem"]["Shared_Clean"] == 40960 * 1024
    assert e["pmem"]["Private_Dirty"] == 0
    assert e["rollup"]["Private_Dirty"] == 51200 * 1024


def test_main_writes_ticks(tmp_path, monkeypatch):
    proc, vmcg = fake(str(tmp_path))
    out = str(tmp_path / "s.jsonl")
    real = vm_sampler.tick
    monkeypatch.setattr(vm_sampler, "tick", lambda a, f, proc_=proc: real(a, f, proc))
    assert vm_sampler.main(["--vmcg", vmcg, "--out", out, "--ticks", "2", "--interval", "0",
                            "--pin-cg", "", "--pin-bin", ""]) == 0
    rows = [json.loads(l) for l in open(out)]
    assert len(rows) == 2 and rows[0]["vms"][0]["cg"] == "vm1" and rows[0]["pin"] is None
