#!/usr/bin/env python3
"""Writes testdata/sbx-real/N192-head/ from a real e24-sbx rung: its first CUT seconds (F3).

  python3 make_sbx_real.py SRC_RUNG_DIR [--cut-s 65]

The source is cell A's e24-sbx N = 192 seed 1 rung (default/e24-sbx/N192, pulled from the rig; not committed). Kept,
both up to CUT s after the rung's start: the worker.log lines the VM identity replays read (restore and destroy phases,
the exec lines naming a VM), cut after the id and its space (restore, destroy) or after dur_ms (exec), and
samples.jsonl's t, ts, vm_mem and worker.inFlight (the worker's /stats, when the sample has it). params.json is a new
minimal one (arm, n, a 20-55 s window inside the cut). Both are gzipped (vm_age reads .gz) with no timestamp, so a
re-run writes the same bytes.

What the cut shows: per-Exec VMs recycling pool-N cgroups (1,600-odd restores on about 460 names), with E16's LIFO
replay explaining every sample up to +58 s and leaving its first samples unattributed at +59 s (test_results.py's
sbx-real tests).
"""
import argparse
import calendar
import gzip
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "sbx-real", "N192-head")
STAMP = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z vmpool: "
KEEP = (re.compile(STAMP + r"(?:restore|destroy) phases id=vm-\d+ "),
        re.compile(STAMP + r'exec req=\d+ workspace_key="(?:[^"\\]|\\.)*" .*?\bvm=vm-\d+ .*?\bdur_ms=[\d.]+ '))
IPV4 = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")


def stamp_s(line):
    return calendar.timegm(time.strptime(line[:19], "%Y-%m-%dT%H:%M:%S"))


def write_gz(path, lines):
    with open(path, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as f:
        f.write("".join(lines).encode())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src")
    ap.add_argument("--cut-s", type=float, default=65.0)
    a = ap.parse_args(argv)
    with open(os.path.join(a.src, "params.json")) as f:
        p = json.load(f)
    t0 = p["rung_start_ts"]
    log = []
    with open(os.path.join(a.src, "worker.log")) as f:
        for line in f:
            m = next((r.match(line) for r in KEEP if r.match(line)), None)
            if m and stamp_s(line) - t0 <= a.cut_s:
                log.append(m.group(0) + "\n")  # keeps the space after the id the replays' patterns end on
    rows = []
    with open(os.path.join(a.src, "samples.jsonl")) as f:
        for line in f:
            r = json.loads(line) if line.strip() else {}
            if r.get("ts") is not None and r["ts"] - t0 <= a.cut_s:
                keep = {"t": r.get("t"), "ts": r["ts"], "vm_mem": r.get("vm_mem") or {}}
                if isinstance(r.get("worker"), dict) and "inFlight" in r["worker"]:
                    keep["worker"] = {"inFlight": r["worker"]["inFlight"]}
                rows.append(json.dumps(keep, sort_keys=True) + "\n")
    leaks = [x for x in log if IPV4.search(x)]
    if leaks:
        raise SystemExit("make_sbx_real.py: an address in a kept line: %s" % leaks[0])
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "params.json"), "w") as f:
        json.dump({"arm": p["arm"], "n": p["n"], "point": p["point"], "seed": p["seed"], "rung_start_ts": t0,
                   "warmup_s": 20, "window_s": 35, "source": "default/e24-sbx/N192 seed 1, first %g s" % a.cut_s},
                  f, indent=1, sort_keys=True)
        f.write("\n")
    write_gz(os.path.join(OUT, "worker.log.gz"), log)
    write_gz(os.path.join(OUT, "samples.jsonl.gz"), rows)
    print("make_sbx_real.py: %d log lines, %d sample rows -> %s" % (len(log), len(rows), OUT))


if __name__ == "__main__":
    main()
