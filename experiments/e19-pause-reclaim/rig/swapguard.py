#!/usr/bin/env python3
"""E19's swap guard (SPEC §5.3, PLAN step 4): hold memory.swap.max at 0 on every cgroup under ROOT but the slices.

    sudo python3 -I swapguard.py --root /sys/fs/cgroup/e15.slice --open e15-vms.slice --out swapguard.jsonl \
        [--interval 0.1] [--stop FILE]

E19 raises e15.slice and e15-vms.slice to MemorySwapMax=infinity so a probe VM's cgroup can swap during its reclaim
write (the pauser raises that cgroup's own limit for the write alone). Everything else under ROOT -- every VM cgroup,
the worker's and the relay's units -- must not swap. The guard polls ROOT and writes 0 to memory.swap.max ONCE per
cgroup, keyed by (path, inode): a pooled VM cgroup the worker removes and creates again is new and is written again,
but a cgroup the guard has written is never rewritten, so the pauser's raise is never undone mid-write. A write that
fails is retried on the next scan. ROOT itself and each --open slice (relative to ROOT) are left as they are. One
JSON row per attempted write goes to --out.
"""
import argparse
import json
import os
import signal
import sys
import time


def cgroups(root):
    for d, subdirs, files in os.walk(root):
        if "memory.swap.max" in files:
            yield d


class Guard:
    def __init__(self, root, open_rel, out, clock=time.time):
        self.root = os.path.normpath(root)
        self.keep = {self.root} | {os.path.normpath(os.path.join(self.root, r)) for r in open_rel}
        self.out, self.clock, self.seen = out, clock, set()

    def scan(self):
        n = 0
        for cg in cgroups(self.root):
            if os.path.normpath(cg) in self.keep:
                continue
            try:
                key = (cg, os.stat(cg).st_ino)
            except OSError:
                continue  # removed between the walk and the stat
            if key in self.seen:
                continue
            row = {"t": round(self.clock(), 3), "cg": os.path.relpath(cg, self.root), "ino": key[1]}
            try:
                with open(os.path.join(cg, "memory.swap.max")) as f:
                    row["was"] = f.read().strip()
                with open(os.path.join(cg, "memory.swap.max"), "w") as f:
                    f.write("0")
                row["wrote"] = "0"
                self.seen.add(key)  # only after the write succeeds: a failed write is retried next scan
            except OSError as e:
                row["error"] = str(e)
            self.out.write(json.dumps(row, separators=(",", ":")) + "\n")
            self.out.flush()
            n += 1
        return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", required=True)
    ap.add_argument("--open", action="append", default=[], help="a slice under ROOT left open to swap")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=0.1)
    ap.add_argument("--stop", default=None)
    ap.add_argument("--once", action="store_true", help="one scan, then exit (for checks)")
    a = ap.parse_args(argv)
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    with open(a.out, "a", buffering=1) as out:
        g = Guard(a.root, a.open, out)
        while True:
            g.scan()
            if a.once or stopping or (a.stop and os.path.exists(a.stop)):
                break
            time.sleep(a.interval)  # timing: the guard's poll period (SPEC §5.3: 10 Hz)
    return 0


if __name__ == "__main__":
    sys.exit(main())
