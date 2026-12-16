#!/usr/bin/env python3
"""E22 part 1 corpora (SPEC §4.2): one directory per class, as E20's phase0_corpus.py writes them.

    python3 -I restart_corpus.py SOURCE_CORPUS.jsonl OUTDIR --classes C1,C2 [--idle 45] [--sessions 11] [--prefix e22r]

For each class C, OUTDIR/C/ holds corpus.jsonl with SESSIONS sessions, e22r-C-<k>, each of four calls:
    call 0  C   offset 0                  prime
    call 1  C   offset 0                  prime: sent when call 0 ends, so the class's files are warm
    call 2  C   offset CAP(C) + IDLE      F: at least IDLE s after call 1 ends
    call 3  C   offset 0                  S: sent when F ends
The driver sends a call at the previous send plus its offset, never before the previous call ends (driver/replay.go).
Rows are copied from the first call of the class in SOURCE_CORPUS. The pycache classes keep their rows as E19 ran
them. The trace classes (shell_read, read, write) get work_ms = dur_ms = 40: the driver fills a call's work with
library commands until less than 50 ms is left, so each call is exactly one library command, as a typical command
after a long gap in the traces is.
"""
import argparse
import copy
import json
import os
import sys

PYCACHE = {"py_short": 2, "py_import": 5, "py_grep": 5}
TRACE = {"shell_read": 2, "read": 2, "write": 2}
CAP_S = {**PYCACHE, **TRACE}
ONE_COMMAND_MS = 40


def templates(path):
    t = {}
    for line in open(path):
        s = json.loads(line)
        for c in s.get("calls", []):
            t.setdefault(c["class"], c)
    return t


def row(tmpl, cls, i, off):
    r = copy.deepcopy(tmpl[cls])
    r.update({"i": i, "offset_ms": off, "chain": False, "gap_ms": 0})
    if cls in TRACE:
        r.update({"work_ms": ONE_COMMAND_MS, "dur_ms": ONE_COMMAND_MS})
    return r


def session(sid, cls, tmpl, idle_s, user):
    plan = [(cls, 0), (cls, 0), (cls, (CAP_S[cls] + idle_s) * 1000), (cls, 0)]
    return {"session": sid, "user": user, "provider": "e22", "calls": [row(tmpl, c, i, o) for i, (c, o) in enumerate(plan)]}


def span_ms(cls, idle_s):
    return (CAP_S[cls] + (CAP_S[cls] + idle_s) + 2 * CAP_S[cls]) * 1000


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("outdir")
    ap.add_argument("--classes", required=True)
    ap.add_argument("--idle", type=int, default=45)
    ap.add_argument("--sessions", type=int, default=11)
    ap.add_argument("--prefix", default="e22r")
    a = ap.parse_args(argv)
    tmpl = templates(a.source)
    classes = [c for c in a.classes.split(",") if c]
    bad = sorted(c for c in classes if c not in CAP_S or c not in tmpl)
    if bad:
        raise SystemExit(f"restart_corpus.py: class {bad} has no cap or no call in {a.source}")
    for c in classes:
        d = os.path.join(a.outdir, c)
        os.makedirs(d, exist_ok=True)
        ss = [session(f"{a.prefix}-{c}-{k:02d}", c, tmpl, a.idle, f"e22s{k:02d}") for k in range(a.sessions)]
        with open(os.path.join(d, "corpus.jsonl"), "w") as f:
            for s in ss:
                f.write(json.dumps(s, separators=(",", ":")) + "\n")
        sp = span_ms(c, a.idle) * len(ss)
        with open(os.path.join(d, "corpus-report.json"), "w") as f:
            json.dump({"probe_class": c, "H_s": None, "exclude": None, "table": {"mean_span_min": sp / 60000.0},
                       "span_ms": sp, "from_corpus": True,
                       "e22": {"idle_s": a.idle, "cap_s": CAP_S[c], "sessions": len(ss),
                               "one_command": c in TRACE}}, f, indent=2)
        print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
