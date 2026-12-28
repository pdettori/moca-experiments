"""Power test: turbostat summary means over each rung's measured window, beside host CPU and worst tail p95."""
import json, os, sys, statistics as st, collections
sys.path.insert(0, "/srv/e15/src/e24/analysis")
import judge, rule
from _e15 import holds
P = "/srv/e15/e24/pwr"
for name, d in (("C-sbx-1024", "/srv/e15/runs/lowduty/e24-sbx/N1024-pwr"), ("A-resident-256", "/srv/e15/runs/default/e24-resident/N256-pwr")):
    p = json.load(open(d + "/params.json")); lt = p["launch_ts"]; w0, w1 = lt + p["warmup_s"], lt + p["warmup_s"] + p["window_s"]
    rows = []
    hdr = None
    for line in open("%s/%s.turbostat.tsv" % (P, name)):
        f = line.rstrip("\n").split("\t")
        if f[0] == "Time_Of_Day_Seconds": hdr = f; continue
        if hdr and len(f) == len(hdr):
            try: r = dict(zip(hdr, map(float, f)))
            except ValueError: continue
            if w0 <= r["Time_Of_Day_Seconds"] <= w1: rows.append(r)
    m = lambda k: st.mean(r[k] for r in rows)
    calls = judge._read_jsonl(d + "/calls.jsonl"); base = judge._read_json(judge._baseline_path(d, p))
    by = collections.defaultdict(list)
    for c in holds.window_ok_calls(calls):
        if c["planned_dur_ms"] >= 1000: by[c["class"]].append(rule.slowdown(c, base))
    def p95(x): x = sorted(x); return x[min(len(x) - 1, int(.95 * len(x)))]
    worst = max(((k, p95(v)) for k, v in by.items() if len(v) >= 20), key=lambda z: z[1])
    ok = holds.window_ok_calls(calls)
    print("%-15s rows %d | Busy %.1f%% Bzy %.0f MHz Avg %.0f MHz | PkgWatt %.0f W RAMWatt %.0f W | IRQ/s %.0f C1/s %.0f C6/s %.0f | c1 %.1f%% c6 %.1f%% pc6 %.1f%% | PKG_%% %.2f CoreThr %.0f UncMHz %.0f PkgTmp %.0f | calls/s %.1f worst %s %.3f" % (
        name, len(rows), m("Busy%"), m("Bzy_MHz"), m("Avg_MHz"), m("PkgWatt"), m("RAMWatt"), m("IRQ") / 5, m("C1") / 5, m("C6") / 5,
        m("CPU%c1"), m("CPU%c6"), m("Pkg%pc6"), m("PKG_%"), m("CoreThr"), m("UncMHz"), m("PkgTmp"), len(ok) / p["window_s"], worst[0], worst[1]))
