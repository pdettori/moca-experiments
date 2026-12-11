#!/usr/bin/env python3
"""E20 Phase 0 corpora (SPEC §6 steps 3 and 5): one directory per class, as make_probe.py writes them.

    python3 -I phase0_corpus.py SOURCE_CORPUS.jsonl OUTDIR [--classes py_short,py_import,...] [--pair py_import]
                                [--sessions K] [--idle S] [--prefix e20p0]

Phase 1 (sealed deviation D1) uses the same shape with --sessions 11 (session 00 is the warm-up, excluded),
--idle 55 for lease cells and --idle 1 for per-Exec cells (deviation D1a: the driver's sampler refuses a
corpus without sessions of three calls, so a per-Exec session closes with py_short 1 s after its second call).

For each class C, OUTDIR/C/ holds corpus.jsonl with ONE session, e20p0-C:
    call 0  C                  offset 0
    call 1  C                  offset 0 (sent as soon as call 0 ends)
    call 2  py_short           offset CAP(C) + IDLE_S: at least IDLE_S of idle after call 1 ends, so the
                               +15 s and +45 s readings and the idle tail fall inside the session
and corpus-report.json in make_probe.py's shape (rung.sh reads table.mean_span_min). --pair C also writes
OUTDIR/pair-C/: two such sessions, for step 5's two VMs at once (rung.sh N = 2, E15_START_ZERO=1).
Each call row is copied from the first call of its class in SOURCE_CORPUS (the point's corpus), so the
driver plans it from the point's library as usual; only i and offset_ms are set here.
"""
import argparse
import copy
import json
import os
import sys

IDLE_S = 75
# An upper bound on each class's run time at N = 1 (E17c's N = 1 medians: short 0.06 s, import 0.8 s,
# grep 0.4 s, analyze 16 s, test 62 s), so call 2's offset leaves IDLE_S of idle after call 1.
CAP_S = {"py_short": 2, "py_import": 5, "py_grep": 5, "py_analyze": 30, "py_test": 90}
DEFAULT = ["py_short", "py_import", "py_grep", "py_analyze", "py_test"]


def templates(path):
    t = {}
    for line in open(path):
        s = json.loads(line)
        for c in s.get("calls", []):
            t.setdefault(c["class"], c)
    return t


def session(sid, cls, tmpl, user="e20", idle_s=None):
    idle_s = IDLE_S if idle_s is None else idle_s
    plan = [(cls, 0), (cls, 0)]
    if idle_s > 0:
        plan.append(("py_short", (CAP_S[cls] + idle_s) * 1000))
    calls = []
    for i, (c, off) in enumerate(plan):
        row = copy.deepcopy(tmpl[c])
        row.update({"i": i, "offset_ms": off, "chain": False})
        calls.append(row)
    return {"session": sid, "user": user, "provider": "e20", "calls": calls}


def span_ms(s):
    # make_probe.py's span: the sum of offsets plus the last call's planned duration, plus the class caps of the
    # calls sent back to back (offset 0), which run for up to their cap before the next is sent.
    return sum(c["offset_ms"] for c in s["calls"]) + s["calls"][-1]["dur_ms"] + sum(
        CAP_S.get(c["class"], 0) * 1000 for c in s["calls"][:2])


def write(outdir, name, sessions, cls, sequential=False, idle_s=IDLE_S):
    d = os.path.join(outdir, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "corpus.jsonl"), "w") as f:
        for s in sessions:
            f.write(json.dumps(s, separators=(",", ":")) + "\n")
    sp = sum(span_ms(s) for s in sessions) if sequential else max(span_ms(s) for s in sessions)
    with open(os.path.join(d, "corpus-report.json"), "w") as f:
        json.dump({"probe_class": cls, "H_s": None, "exclude": None, "table": {"mean_span_min": sp / 60000.0},
                   "span_ms": sp, "from_corpus": True,
                   "e20_phase0": {"idle_s": idle_s, "cap_s": CAP_S[cls], "sessions": len(sessions)}},
                  f, indent=2)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("outdir")
    ap.add_argument("--classes", default=",".join(DEFAULT))
    ap.add_argument("--pair", default=None)
    ap.add_argument("--sessions", type=int, default=1)
    ap.add_argument("--idle", type=int, default=IDLE_S)
    ap.add_argument("--prefix", default="e20p0")
    a = ap.parse_args(argv)
    tmpl = templates(a.source)
    classes = [c for c in a.classes.split(",") if c]
    need = set(classes) | {"py_short"} | ({a.pair} if a.pair else set())
    missing = sorted(c for c in need if c not in tmpl or c not in CAP_S)
    if missing:
        raise SystemExit(f"phase0_corpus.py: no call of class {missing} in {a.source}, or no cap for it")
    for c in classes:
        if a.sessions == 1:
            ss = [session(f"{a.prefix}-{c}", c, tmpl, idle_s=a.idle)]
        else:
            ss = [session(f"{a.prefix}-{c}-{k:02d}", c, tmpl, f"e20s{k:02d}", idle_s=a.idle) for k in range(a.sessions)]
        print(write(a.outdir, c, ss, c, sequential=a.sessions > 1, idle_s=a.idle))
    if a.pair:
        c = a.pair
        print(write(a.outdir, f"pair-{c}", [session(f"e20p0-{c}-a", c, tmpl, "e20a"),
                                             session(f"e20p0-{c}-b", c, tmpl, "e20b")], c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
