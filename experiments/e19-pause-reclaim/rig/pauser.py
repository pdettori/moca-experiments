#!/usr/bin/env python3
"""E19's pauser (SPEC §5.3, PLAN step 3): pause, reclaim and resume each session's lease VM between calls.

    sudo python3 -I pauser.py --worker-log RUN/worker.log --arm ARM --t T --f-offset-ms MS \
        --jail-base /srv/e15/jail --vmcg /sys/fs/cgroup/e15.slice/e15-vms.slice --out pauser.jsonl \
        [--resume-lead-ms 3000] [--stop FILE]

It follows the worker's log (the file may not exist yet, and is truncated when the worker starts):
  'vmpool: lease start workspace_key="K" vm=V ...'      session K's lease VM is V
  'vmpool: exec req=N workspace_key="K" ... vm=V ... start_ms=S dur_ms=D ...'   one finished Exec of K
The n-th exec line of a session is its call n (SPEC §5.3's corpus: 0 prime, 1 py_analyze, 2 F, 3 S, 4 close).
When call 1's line arrives it schedules, on the host's wall clock (the worker's start_ms is Unix ms):
  act     at S1 + D1 + T s      by ARM:
            lease, lease-dax          nothing (the timings are still logged)
            lease-pause               PATCH /vm Paused
            lease-reclaim-noswap      pause, then memory.current -> memory.reclaim, memory.swap.max left at 0
            lease-zram, lease-zram-dax  (SPEC v0.3.3) pause, memory.swap.max = max, memory.stat's anon bytes
                                      with swappiness=max -> memory.reclaim (anonymous memory only: the rootfs
                                      host cache stays), then memory.swap.max = 0 (always: a finally)
            lease-zram-full           as lease-zram, but memory.current -> memory.reclaim: the whole cgroup
            lease-zram-anon           the gate's name for lease-zram's v0.3.3 reclaim
The reclaim write runs in a child process. One still running DEADLINE_MARGIN_MS before the resume is due is killed
(a write can spin: an empty cgroup's did, on the rig) and recorded as reclaim_result "deadline".
  resume  at S1 + F_OFFSET - LEAD   PATCH /vm Resumed, then GET / must say Running
F's line (call 2) closes the cycle: F started before the resume finished is an instrument fault (SPEC §5.3 step 4).
On exit (the --stop file, SIGTERM or an error) every VM it paused is resumed and every swap.max it raised is 0.
One JSON row per event goes to --out. The API socket is <jail-base>/<firecracker exec>/<V>/root/run/firecracker.socket.
"""
import argparse
import glob
import http.client
import json
import os
import re
import resource
import signal
import socket
import subprocess
import sys
import time

# SPEC v0.3.3: lease-zram and lease-zram-dax reclaim anonymous memory only; lease-zram-full reclaims the whole cgroup.
# The gate (before v0.3.3) ran full reclaim as lease-zram and anonymous-only as lease-zram-anon: GATE_ARMS replays it.
ARMS = ("lease", "lease-dax", "lease-pause", "lease-reclaim-noswap", "lease-zram", "lease-zram-dax", "lease-zram-full",
        "lease-zram-anon")
PAUSES = ("lease-pause", "lease-reclaim-noswap", "lease-zram", "lease-zram-dax", "lease-zram-full", "lease-zram-anon")
RECLAIMS = ("lease-reclaim-noswap", "lease-zram", "lease-zram-dax", "lease-zram-full", "lease-zram-anon")
SWAPS = ("lease-zram", "lease-zram-dax", "lease-zram-full", "lease-zram-anon")
ANON_ONLY = ("lease-zram", "lease-zram-dax", "lease-zram-anon")  # memory.stat anon bytes, swappiness=max
WRITER = "import sys\nwith open(sys.argv[1], 'w') as f:\n    f.write(sys.argv[2])\n"
DEADLINE_MARGIN_MS = 1000  # a reclaim write still running this long before the resume is due is killed
LEASE_RE = re.compile(r'vmpool: lease start workspace_key="([^"]+)" vm=(\S+)')
EXEC_RE = re.compile(r'vmpool: exec req=(\d+) workspace_key="([^"]+)" .*?\bvm=(\S+) .*?\bexit=(-?\d+) err=(.*?) '
                     r'start_ms=(\d+) dur_ms=([0-9.]+)')


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout=10):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self.path)
        self.sock = s


def fc_api(sock_path, method, path, body=None):
    """One Firecracker API call; returns (status, parsed body or None)."""
    c = UnixHTTP(sock_path)
    try:
        data = json.dumps(body) if body is not None else None
        hdr = {"Content-Type": "application/json", "Accept": "application/json"} if data else {"Accept": "application/json"}
        c.request(method, path, body=data, headers=hdr)
        r = c.getresponse()
        raw = r.read()
        try:
            doc = json.loads(raw) if raw else None
        except ValueError:
            doc = {"raw": raw.decode(errors="replace")}
        return r.status, doc
    finally:
        c.close()


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def write(path, value):
    with open(path, "w") as f:
        f.write(value)


class Host:
    """The pauser's view of the host: the VM cgroups and the Firecracker API. Tests replace it."""

    def __init__(self, vmcg, jail_base, proc="/proc", api=fc_api):
        self.vmcg, self.jail_base, self.proc, self.api_fn = vmcg, jail_base, proc, api

    def cgroup_of(self, vm):
        for name in sorted(os.listdir(self.vmcg)):
            cg = os.path.join(self.vmcg, name)
            for pid in (read(os.path.join(cg, "cgroup.procs")) or "").split():
                if not (read(os.path.join(self.proc, pid, "comm")) or "").startswith("firecracker"):
                    continue
                try:
                    with open(os.path.join(self.proc, pid, "cmdline"), "rb") as f:
                        args = f.read().split(b"\0")
                except OSError:
                    continue
                for i, a in enumerate(args[:-1]):
                    if a == b"--id" and args[i + 1].decode(errors="replace") == vm:
                        return cg
        return None

    def socket_of(self, vm):
        hits = glob.glob(os.path.join(self.jail_base, "*", vm, "root", "run", "firecracker.socket"))
        return hits[0] if len(hits) == 1 else None

    def api(self, vm, method, path, body=None):
        sock = self.socket_of(vm)
        if sock is None:
            raise RuntimeError(f"no single API socket for {vm} under {self.jail_base}")
        return self.api_fn(sock, method, path, body)

    def cg_int(self, cg, f):
        v = read(os.path.join(cg, f))
        if v is None:
            return None
        return None if v == "max" else int(v.split()[0])

    def cg_read(self, cg, f):
        return read(os.path.join(cg, f))

    def cg_write(self, cg, f, value):
        write(os.path.join(cg, f), value)

    def cg_stat(self, cg, key):
        for line in (read(os.path.join(cg, "memory.stat")) or "").splitlines():
            k, _, v = line.partition(" ")
            if k == key:
                return int(v)
        return None

    def cg_reclaim(self, cg, value, timeout_s):
        """Write value to cg's memory.reclaim from a child process. Returns (result, child system CPU seconds):
        "ok", "eagain" (freed less than asked), "deadline" (killed at timeout_s) or "error: ..."."""
        r0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        p = subprocess.Popen([sys.executable, "-I", "-c", WRITER, os.path.join(cg, "memory.reclaim"), value],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            _, err = p.communicate(timeout=max(0.1, timeout_s))
            if p.returncode == 0:
                res = "ok"
            elif b"Resource temporarily unavailable" in err or b"EAGAIN" in err or b"Errno 11" in err:
                res = "eagain"
            else:
                res = "error: " + err.decode(errors="replace").strip().splitlines()[-1][:200]
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            res = "deadline"
        r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        return res, round(r1.ru_stime - r0.ru_stime, 6)


def now_ms():
    return int(time.time() * 1000)


class Pauser:
    def __init__(self, arm, t_s, f_offset_ms, host, out, lead_ms=3000, clock=now_ms):
        if arm not in ARMS:
            raise ValueError(f"arm {arm!r} is not one of {ARMS}")
        self.arm, self.t_ms, self.f_off, self.lead = arm, int(t_s * 1000), int(f_offset_ms), int(lead_ms)
        self.host, self.out, self.clock = host, out, clock
        self.vm = {}          # session -> lease VM
        self.n = {}           # session -> exec lines seen
        self.cyc = {}         # session -> the cycle's state
        self.paused = {}      # vm -> session (paused by us, not yet resumed)
        self.raised = {}      # cgroup -> vm (swap.max raised by us, not yet restored)
        self.seen = set()     # exec req ids and lease lines already fed: rung.sh rewrites worker.log at its end

    def emit(self, row):
        row.setdefault("t_ms", self.clock())
        self.out.write(json.dumps(row, separators=(",", ":")) + "\n")
        self.out.flush()

    # --- the log ---
    def feed(self, line):
        m = LEASE_RE.search(line)
        if m:
            if ("lease", m.group(1), m.group(2)) in self.seen:
                return
            self.seen.add(("lease", m.group(1), m.group(2)))
            self.vm[m.group(1)] = m.group(2)
            self.emit({"event": "lease", "session": m.group(1), "vm": m.group(2)})
            return
        m = EXEC_RE.search(line)
        if not m:
            return
        if ("exec", m.group(1)) in self.seen:
            return
        self.seen.add(("exec", m.group(1)))
        key, vm, start, dur = m.group(2), m.group(3), int(m.group(6)), float(m.group(7))
        i = self.n.get(key, 0)
        self.n[key] = i + 1
        if i == 1:
            end = start + dur
            c = {"session": key, "vm": self.vm.get(key, vm), "call1_start_ms": start, "call1_end_ms": end,
                 "act_due_ms": int(end + self.t_ms), "resume_due_ms": start + self.f_off - self.lead,
                 "state": "scheduled"}
            if c["act_due_ms"] >= c["resume_due_ms"]:
                c["state"] = "no_window"
            self.cyc[key] = c
            self.emit(dict(c, event="schedule"))
        elif i == 2 and key in self.cyc:
            c = self.cyc[key]
            fault = None
            if c.get("resumed_ms") is not None and start < c["resumed_ms"]:
                fault = "f_before_resume"
            elif c["state"] in ("acting", "paused"):
                fault = "f_while_paused"
            elif c["state"] == "no_window" and self.arm in PAUSES:
                fault = "no_window"
            elif c["state"] == "failed":
                fault = "act_failed"
            elif c["state"] == "scheduled" and self.arm in PAUSES:
                fault = "not_acted"
            self.emit({"event": "F", "session": key, "vm": vm, "start_ms": start, "dur_ms": dur,
                       "exit": int(m.group(4)), "err": m.group(5), "idle_ms": start - c["call1_end_ms"],
                       "resume_ms": c.get("resume_ms"), "fault": fault})

    # --- the schedule ---
    def due(self):
        t = self.clock()
        for key, c in list(self.cyc.items()):
            if c["state"] == "scheduled" and t >= c["act_due_ms"]:
                self.act(c)
            if c["state"] == "paused" and t >= c["resume_due_ms"]:
                self.resume(c)

    def act(self, c):
        vm = c["vm"]
        row = {"event": "act", "session": c["session"], "vm": vm, "arm": self.arm, "late_ms": self.clock() - c["act_due_ms"]}
        if self.arm not in PAUSES:
            c["state"] = "done"
            self.emit(row)
            return
        c["state"] = "acting"
        try:
            t0 = self.clock()
            st, doc = self.host.api(vm, "PATCH", "/vm", {"state": "Paused"})
            row["pause_ms"] = self.clock() - t0
            row["pause_status"] = st
            if st // 100 != 2:
                raise RuntimeError(f"pause {vm}: HTTP {st} {doc}")
            self.paused[vm] = c["session"]
            c["state"] = "paused"
            if self.arm in RECLAIMS:
                self.reclaim(vm, row, c)
        except Exception as e:  # noqa: BLE001 -- recorded, and the VM is resumed now rather than left paused
            row["error"] = f"{type(e).__name__}: {e}"
            if vm in self.paused:
                self.resume(c, reason="act_failed")
            c["state"] = "failed"
        self.emit(row)

    def reclaim(self, vm, row, c):
        cg = self.host.cgroup_of(vm)
        if cg is None:
            raise RuntimeError(f"no cgroup holds firecracker --id {vm}")
        h = self.host
        row["cg"] = os.path.basename(cg)
        cur = h.cg_int(cg, "memory.current")
        row["before"] = {"current": cur, "swap": h.cg_int(cg, "memory.swap.current")}
        row["swap_max_before"] = h.cg_read(cg, "memory.swap.max")
        swap = self.arm in SWAPS
        if self.arm in ANON_ONLY:
            anon = h.cg_stat(cg, "anon") or 0
            row["anon_before"] = anon
            value = f"{anon} swappiness=max"
        else:
            value = str(cur)
        row["reclaim_request"] = value
        t0 = self.clock()
        timeout_s = (c["resume_due_ms"] - DEADLINE_MARGIN_MS - t0) / 1000.0
        try:
            if swap:
                h.cg_write(cg, "memory.swap.max", "max")
                self.raised[cg] = vm
            row["reclaim_result"], row["reclaim_stime_s"] = h.cg_reclaim(cg, value, timeout_s)
        finally:
            if swap:
                h.cg_write(cg, "memory.swap.max", "0")
                self.raised.pop(cg, None)
            row["reclaim_ms"] = self.clock() - t0
            row["swap_max_after"] = h.cg_read(cg, "memory.swap.max")
        if row["reclaim_result"].startswith("error"):
            raise RuntimeError(f"reclaim {vm}: {row['reclaim_result']}")
        row["after"] = {"current": h.cg_int(cg, "memory.current"), "swap": h.cg_int(cg, "memory.swap.current")}

    def resume(self, c, reason="due"):
        vm = c["vm"]
        row = {"event": "resume", "session": c["session"], "vm": vm, "reason": reason,
               "late_ms": self.clock() - c["resume_due_ms"]}
        t0 = self.clock()
        try:
            st, doc = self.host.api(vm, "PATCH", "/vm", {"state": "Resumed"})
            row["status"] = st
            if st // 100 != 2:
                raise RuntimeError(f"resume {vm}: HTTP {st} {doc}")
            c["resume_ms"] = self.clock() - t0
            st2, info = self.host.api(vm, "GET", "/")
            row["state"] = (info or {}).get("state")
            if row["state"] != "Running":
                raise RuntimeError(f"{vm} reports {row['state']!r} after resume")
            self.paused.pop(vm, None)
            c["resumed_ms"] = self.clock()
            c["state"] = "resumed"
            row["resume_ms"] = c["resume_ms"]
        except Exception as e:  # noqa: BLE001
            row["error"] = f"{type(e).__name__}: {e}"
            c["state"] = "failed"
        self.emit(row)

    def cleanup(self):
        for cg, vm in list(self.raised.items()):
            try:
                self.host.cg_write(cg, "memory.swap.max", "0")
                self.emit({"event": "cleanup_swap_max", "cg": os.path.basename(cg), "vm": vm})
            except OSError as e:
                self.emit({"event": "cleanup_swap_max", "cg": os.path.basename(cg), "vm": vm, "error": str(e)})
            self.raised.pop(cg, None)
        for vm, key in list(self.paused.items()):
            c = self.cyc.get(key) or {"session": key, "vm": vm, "resume_due_ms": self.clock()}
            self.resume(c, reason="cleanup")
            self.paused.pop(vm, None)


class Follower:
    """Lines appended to a file that may not exist yet and may be truncated (the worker's start does : >)."""

    def __init__(self, path):
        self.path, self.f, self.ino, self.buf = path, None, None, ""

    def lines(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return []
        if self.f is None or st.st_ino != self.ino or st.st_size < self.f.tell():
            if self.f:
                self.f.close()
            self.f, self.ino, self.buf = open(self.path, errors="replace"), st.st_ino, ""
        self.buf += self.f.read()
        *done, self.buf = self.buf.split("\n")
        return done


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--worker-log", required=True)
    ap.add_argument("--arm", required=True, choices=ARMS)
    ap.add_argument("--t", type=float, required=True)
    ap.add_argument("--f-offset-ms", type=int, required=True)
    ap.add_argument("--resume-lead-ms", type=int, default=3000)
    ap.add_argument("--jail-base", required=True)
    ap.add_argument("--vmcg", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--stop", default=None)
    a = ap.parse_args(argv)
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    with open(a.out, "a", buffering=1) as out:
        p = Pauser(a.arm, a.t, a.f_offset_ms, Host(a.vmcg, a.jail_base), out, a.resume_lead_ms)
        p.emit({"event": "start", "arm": a.arm, "t_s": a.t, "f_offset_ms": a.f_offset_ms, "lead_ms": a.resume_lead_ms})
        fol = Follower(a.worker_log)
        try:
            while not stopping and not (a.stop and os.path.exists(a.stop)):
                for line in fol.lines():
                    p.feed(line)
                p.due()
                time.sleep(0.02)  # timing: the pauser's poll period; its lateness is recorded per action
        finally:
            p.cleanup()
            p.emit({"event": "stop"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
