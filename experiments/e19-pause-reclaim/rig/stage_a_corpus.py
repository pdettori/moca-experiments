#!/usr/bin/env python3
"""E19 Stage A corpora (SPEC §5.3): one directory per (T, class), as E20's phase0_corpus.py writes them.

    python3 -I stage_a_corpus.py SOURCE_CORPUS.jsonl OUTDIR --t T [--classes py_short,py_import,py_grep]
                                 [--sessions 11] [--prefix e19a]

For each class C, OUTDIR/t<T>/C/ holds corpus.jsonl with SESSIONS sessions, e19a-t<T>-C-<k> (session 00 is the
warm-up), each of SPEC §5.3's five calls:
    call 0  C            offset 0          prime: warms the class's files
    call 1  py_analyze   offset 0          prime: sent when call 0 ends; leaves the heaviest state
    call 2  C            offset F_OFFSET   F: F_OFFSET = (ANALYZE_CAP_S + T + 15) s after call 1's send
    call 3  C            offset 0          S: sent when F ends
    call 4  py_short     offset 0          the closing probe (SPEC §5.3's fallback: the point's library has no
                                           py_vmstat class, so the drop is read from the samples)
The driver sends a call at the previous call's send plus its offset, never before the previous call ends
(driver/replay.go), so call 2 goes at call 1's send + F_OFFSET whenever py_analyze ends within ANALYZE_CAP_S.
corpus-report.json is make_probe.py's shape (rung.sh reads table.mean_span_min), plus e19 with the plan.
Each call row is copied from the first call of its class in SOURCE_CORPUS; only i, offset_ms and chain are set.
"""
import argparse
import copy
import json
import os
import sys

# py_analyze's cap: E21 Phase 1's slowest py_analyze on the baked fixture was 17.9 s (o-0, N = 1).
ANALYZE_CAP_S = 20
# Upper bounds on the other classes' run times at N = 1 (E20's phase0_corpus.py CAP_S).
CAP_S = {"py_short": 2, "py_import": 5, "py_grep": 5, "py_analyze": ANALYZE_CAP_S}
CLASSES = ["py_short", "py_import", "py_grep"]
CLOSE = "py_short"
F_IDLE_PAD_S = 15  # SPEC §5.3: F at cap + T + 15 s, so the pauser has T, a pause window, and 3 s to resume


def f_offset_ms(t_s):
    return (ANALYZE_CAP_S + t_s + F_IDLE_PAD_S) * 1000


def templates(path):
    t = {}
    for line in open(path):
        s = json.loads(line)
        for c in s.get("calls", []):
            t.setdefault(c["class"], c)
    return t


def plan(cls, t_s):
    return [(cls, 0, "prime"), ("py_analyze", 0, "prime"), (cls, f_offset_ms(t_s), "F"), (cls, 0, "S"),
            (CLOSE, 0, "close")]


def session(sid, cls, t_s, tmpl, user):
    calls = []
    for i, (c, off, _) in enumerate(plan(cls, t_s)):
        row = copy.deepcopy(tmpl[c])
        row.update({"i": i, "offset_ms": off, "chain": False})
        calls.append(row)
    return {"session": sid, "user": user, "provider": "e19", "calls": calls}


def span_ms(cls, t_s):
    # call 1's send is at most CAP(cls) after the session starts; F, S and the close follow it.
    return (CAP_S[cls] + f_offset_ms(t_s) // 1000 + 2 * CAP_S[cls] + CAP_S[CLOSE]) * 1000


def write(outdir, cls, t_s, sessions, prefix):
    d = os.path.join(outdir, f"t{t_s}", cls)
    os.makedirs(d, exist_ok=True)
    ss = sessions
    with open(os.path.join(d, "corpus.jsonl"), "w") as f:
        for s in ss:
            f.write(json.dumps(s, separators=(",", ":")) + "\n")
    sp = span_ms(cls, t_s) * len(ss)  # one session after another at N = 1
    with open(os.path.join(d, "corpus-report.json"), "w") as f:
        json.dump({"probe_class": cls, "H_s": None, "exclude": None, "table": {"mean_span_min": sp / 60000.0},
                   "span_ms": sp, "from_corpus": True,
                   "e19": {"t_s": t_s, "f_offset_ms": f_offset_ms(t_s), "analyze_cap_s": ANALYZE_CAP_S,
                           "sessions": len(ss), "close": CLOSE, "close_fallback": True,
                           "roles": [r for _, _, r in plan(cls, t_s)]}}, f, indent=2)
    return d


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("outdir")
    ap.add_argument("--t", type=int, required=True, help="the idle delay T in seconds (SPEC §4)")
    ap.add_argument("--classes", default=",".join(CLASSES))
    ap.add_argument("--sessions", type=int, default=11)
    ap.add_argument("--prefix", default="e19a")
    a = ap.parse_args(argv)
    if a.t < 0:
        raise SystemExit("stage_a_corpus.py: --t must be >= 0")
    tmpl = templates(a.source)
    classes = [c for c in a.classes.split(",") if c]
    need = set(classes) | {"py_analyze", CLOSE}
    missing = sorted(c for c in need if c not in tmpl or c not in CAP_S)
    if missing:
        raise SystemExit(f"stage_a_corpus.py: no call of class {missing} in {a.source}, or no cap for it")
    for c in classes:
        ss = [session(f"{a.prefix}-t{a.t}-{c}-{k:02d}", c, a.t, tmpl, f"e19s{k:02d}") for k in range(a.sessions)]
        print(write(a.outdir, c, a.t, ss, a.prefix))
    return 0


if __name__ == "__main__":
    sys.exit(main())
