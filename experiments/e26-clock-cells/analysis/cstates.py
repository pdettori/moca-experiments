"""E26's per-core C-state captures (SPEC §3, §6.4) and per-thread CPU split (SPEC §9). Stdlib only.

Readers of what experiments/e26-clock-cells/rig/cstate.sh and threadcpu.sh write into a rung dir:

- residency(cpuidle_start, cpuidle_end) -> {state name: share of idle time}: from cpuidle-start.json and
  cpuidle-end.json (each a dict or a path). Per state name, the sum over CPUs of its sysfs `time` (us) delta, over the
  sum of every state's delta. A CPU in only one snapshot is left out. Every state named in the snapshots reads, a state
  whose counters did not move (disabled, or offline CPUs only) as 0.0. A counter that steps back, or no idle time at
  all, is a ValueError (snapshots that do not belong together).
- turbostat_cores(path) -> [row]: turbostat's per-CPU rows (the summary rows, Core "-", left out), one dict each:
  interval (0-based, one per header line), core, cpu, and each other column the row has, by its header name, as a float.
  turbostat leaves a core's counters (CoreTmp) off all but the core's first thread's row, and a package's (PkgWatt)
  off all but the package's first CPU's: those keys are absent there, never 0. Lines outside the table are skipped.
- thread_split(path) -> {"guest_s", "vmm_s", "sampler_s"}: from threadcpu.jsonl. Each VM (pid and start time, so a
  reused pid is another VM) counts once, at its last reading: per-thread utime + stime are cumulative. guest_s and
  vmm_s are therefore sums of per-VM totals since each VM's boot, at its last sampled tick (a long-lived VM's include
  its CPU before the window; the sample of 32 VMs is drawn afresh each tick). Only their ratio is meant for use
  (controller ruling R18): the guest share of the VM processes' CPU, applied to the arm's cgroup CPU. Threads named
  fc_vcpu* (Firecracker names them "fc_vcpu <index>") are the guest; the rest of the process is the VMM. sampler_s is
  the sampler's own CPU (self and children), cumulative, at its last line. An empty file (e26-host: no VMs) reads all
  None.
"""
import json


def _load(snap):
    if isinstance(snap, dict):
        return snap
    with open(snap) as f:
        return json.load(f)


def residency(cpuidle_start, cpuidle_end):
    a, b = _load(cpuidle_start)["cpus"], _load(cpuidle_end)["cpus"]
    delta = {}
    for cpu in sorted(set(a) & set(b)):
        sa, sb = a[cpu].get("states", {}), b[cpu].get("states", {})
        for st in sorted(set(sa) | set(sb)):
            name = (sb.get(st) or sa.get(st))["name"]
            delta.setdefault(name, 0)
            if st not in sa or st not in sb:
                continue
            d = sb[st]["time"] - sa[st]["time"]
            if d < 0:
                raise ValueError("%s %s (%s): time steps back, %d -> %d" % (cpu, st, name, sa[st]["time"],
                                                                         sb[st]["time"]))
            delta[name] += d
    total = sum(delta.values())
    if total <= 0:
        raise ValueError("no idle time between the snapshots")
    return {name: d / total for name, d in delta.items()}


def _num(v):
    try:
        return float(v)
    except ValueError:
        return None


def turbostat_cores(path):
    rows, header, interval = [], None, -1
    with open(path) as f:
        for line in f:
            fields = line.rstrip("\n").split("\t")
            if "CPU" in fields and "Core" in fields and all(_num(x) is None for x in fields):
                header, interval = fields, interval + 1
                continue
            if header is None or len(fields) > len(header):
                continue
            row = dict(zip(header, fields))
            if row.get("Core") in (None, "-") or row.get("CPU") in (None, "-"):
                continue
            core, cpu = _num(row["Core"]), _num(row["CPU"])
            if core is None or cpu is None:
                continue
            out = {"interval": interval, "core": int(core), "cpu": int(cpu)}
            for k, v in row.items():
                if k in ("Core", "CPU"):
                    continue
                x = _num(v)
                if x is not None:
                    out[k] = x
            rows.append(out)
    return rows


def thread_split(path):
    last = {}  # (pid, start, tid) -> (comm, cpu seconds)
    sampler = None
    with open(path) as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            clk = float(d["clk_tck"])
            for vm in d.get("vms", []):
                for th in vm.get("threads", []):
                    key = (vm["pid"], vm["start"], th["tid"])
                    s = (th["utime"] + th["stime"]) / clk
                    if key not in last or s >= last[key][1]:
                        last[key] = (th["comm"], s)
            smp = d.get("sampler")
            if smp is not None:
                sampler = smp["self_s"] + smp["children_s"]
    if not last and sampler is None:
        return {"guest_s": None, "vmm_s": None, "sampler_s": None}
    guest = sum(s for comm, s in last.values() if comm.startswith("fc_vcpu"))
    vmm = sum(s for comm, s in last.values() if not comm.startswith("fc_vcpu"))
    return {"guest_s": guest, "vmm_s": vmm, "sampler_s": sampler}
