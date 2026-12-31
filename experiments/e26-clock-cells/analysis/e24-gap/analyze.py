#!/usr/bin/env python3
"""The E24 gap analysis tables (NOTE.md) from extract.py's per-rung JSON. Stdlib only.

  python3 extract.py /tmp/kagenti/e24v2/raw /tmp/kagenti/tdd/moca/e26/rungs.json
  python3 analyze.py /tmp/kagenti/tdd/moca/e26/rungs.json OUT_DIR      # writes OUT_DIR/tables.md and the CSVs

Uses E24's rule and robustness-reading code (experiments/e24-density-model/analysis) unchanged: rule.group_slowdowns
(rule 4's grouping, classes >= 20 long calls), results_tables.robust_reading / ROBUST_MIN_CLASS (SPEC §11: seeds
pooled, classes >= 100), holds.percentile (nearest rank). Bootstrap: random.Random(1), 1000 draws, as SPEC §11. clock_points.csv's
worst_p95_s41 is E26 SPEC §4.1's reading (cluster.worst_p95, seeds pooled, classes >= cluster.MIN_CLASS), the target
M's sharing term is fitted on; worst_p95_rule4 (per seed, classes >= 20) is kept as information.
"""
import csv
import json
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..", "e24-density-model", "analysis")))
import results_tables as T  # noqa: E402
import rule  # noqa: E402
from _e15 import holds  # noqa: E402

sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..")))
import cluster  # noqa: E402  E26's §4.1 reading (MIN_CLASS, worst_p95)

CELLS = ("A", "Ap", "B", "C")
CELL_NAME = {"A": "A", "Ap": "A′", "B": "B", "C": "C"}
ARMS = ("e24-resident", "e24-sbx", "e24-lease")
SHORT = {"e24-resident": "resident", "e24-sbx": "sbx", "e24-lease": "lease"}
THRESHOLDS = (1.10, 1.15, 1.20, 1.25, 1.30, 1.40, 1.50, 1.75, 2.00)
CPU_CLASSES = ("build", "test", "interpreter", "vcs", "write", "opaque", "lint_check")
DRAWS, SEED, LIMIT = 1000, 1, 1.25
HOST_THREADS = 96


def f(x, spec="%.2f"):
    return "–" if x is None else spec % x


def p95(v):
    return holds.percentile(v, 95)


def table(hdr, rows):
    out = ["| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def by_rung(R, counted=True):
    """{(cell, arm): {n: [records]}}"""
    out = {}
    for r in R:
        if r["counted"] == counted:
            out.setdefault((r["cell"], r["arm"]), {}).setdefault(r["n"], []).append(r)
    return out


# ---- 1. CPU tax ---------------------------------------------------------------------------------------------------

def overlap(R):
    """Jaccard of window trace sets between arms at equal (cell, n, seed)."""
    idx = {(r["cell"], r["n"], r["seed"], r["arm"]): set(r["traces"]) for r in R if r["counted"]}
    rows = []
    for (c, n, s, a) in sorted(idx):
        if a != "e24-resident":
            continue
        for b in ("e24-sbx", "e24-lease"):
            if (c, n, s, b) in idx:
                x, y = idx[(c, n, s, a)], idx[(c, n, s, b)]
                rows.append((CELL_NAME[c], n, s, "resident vs " + SHORT[b], len(x), len(y),
                             "%.2f" % (len(x & y) / len(x | y))))
    return rows


def ratio(r):
    """Measured worker-slice CPU over the planned work's CPU: the sandbox's CPU per unit of replayed work."""
    return r["slice_cores"] * r["window_s"] / r["planned_work_core_s"]


def tax(R):
    rows, deltas = [], {}
    G = by_rung(R)
    for c in CELLS:
        ns = sorted({n for (cc, a), d in G.items() if cc == c for n in d})
        for n in ns:
            per = {}
            for a in ARMS:
                for r in G.get((c, a), {}).get(n, []):
                    per.setdefault(a, {})[r["seed"]] = r
            if "e24-resident" not in per or len(per) < 2:
                continue
            for a in ARMS:
                if a not in per:
                    continue
                cps = [r["slice_cores"] / n * 1000 for r in per[a].values()]  # millicores per session
                cpc = [r["slice_cores"] * r["window_s"] / r["calls_ok"] for r in per[a].values()]
                pts = [r["slice_cores"] / HOST_THREADS * 100 for r in per[a].values()]
                wrk = [r["planned_work_core_s"] / r["window_s"] / n * 1000 for r in per[a].values()]
                rat = [ratio(r) for r in per[a].values()]
                rows.append((CELL_NAME[c], n, SHORT[a], ",".join(str(s) for s in sorted(per[a])),
                             "%.1f (%.1f–%.1f)" % (statistics.fmean(cps), min(cps), max(cps)),
                             "%.2f (%.2f–%.2f)" % (statistics.fmean(cpc), min(cpc), max(cpc)),
                             "%.1f (%.1f–%.1f)" % (statistics.fmean(pts), min(pts), max(pts)),
                             "%.1f" % statistics.fmean(wrk),
                             "%.2f (%.2f–%.2f)" % (statistics.fmean(rat), min(rat), max(rat))))
                if a != "e24-resident":
                    common = sorted(set(per[a]) & set(per["e24-resident"]))
                    dd = [(per[a][s]["slice_cores"] - per["e24-resident"][s]["slice_cores"]) / HOST_THREADS * 100
                          for s in common]
                    dc = [per[a][s]["slice_cores"] * per[a][s]["window_s"] / per[a][s]["calls_ok"]
                          - per["e24-resident"][s]["slice_cores"] * per["e24-resident"][s]["window_s"]
                          / per["e24-resident"][s]["calls_ok"] for s in common]
                    sp = [r["slice_cores"] / HOST_THREADS * 100 for r in per["e24-resident"].values()]
                    dr = [ratio(per[a][s]) - ratio(per["e24-resident"][s]) for s in common]
                    rep = [str(s) for s in common if "repeat" in per[a][s]["dir"] + per["e24-resident"][s]["dir"]]
                    deltas.setdefault(c, []).append(
                        (CELL_NAME[c], n, SHORT[a] + " − resident", ",".join(map(str, common)),
                         ", ".join("%+.1f" % x for x in dd), ", ".join("%+.3f" % x for x in dc),
                         ", ".join("%+.2f" % x for x in dr), ",".join(rep) or "–",
                         "%.1f" % (max(sp) - min(sp)) if len(sp) > 1 else "–"))
    return rows, [d for c in CELLS for d in deltas.get(c, [])]


# ---- 2/3. pooled tails, crossing, sensitivity ----------------------------------------------------------------------

def pooled_groups(recs):
    return rule.group_slowdowns([(c, s) for r in recs for c, s, _ in r["longs"]], T.ROBUST_MIN_CLASS)


def worst(groups):
    return max(p95(v) for v in groups.values())


def crossing(points, limit=LIMIT):
    """points: [(n, worst p95)] sorted by n. The first upward crossing of limit, linear in N on p95.
    ("x", n*) | ("<", lowest n) when the first rung is already above | (">", top n) when no rung is above."""
    if points[0][1] > limit:
        return ("<", points[0][0])
    for (n1, p1), (n2, p2) in zip(points, points[1:]):
        if p1 <= limit < p2:
            return ("x", n1 + (limit - p1) / (p2 - p1) * (n2 - n1))
    return (">", points[-1][0])


def continuous(R):
    G = by_rung(R)
    rows, est = [], {}
    for c in CELLS:
        for a in ARMS:
            d = G.get((c, a))
            if not d:
                continue
            ns = sorted(d)
            groups = {n: pooled_groups(d[n]) for n in ns}
            pts = [(n, worst(groups[n])) for n in ns]
            kind, val = crossing(pts)
            rng = random.Random(SEED)
            draws = []
            keys = {n: T._group_order(groups[n]) for n in ns}
            for _ in range(DRAWS):
                bp = [(n, max(p95(rng.choices(groups[n][k], k=len(groups[n][k]))) for k in keys[n])) for n in ns]
                k2, v2 = crossing(bp)
                draws.append(v2 if k2 == "x" else (-1e9 if k2 == "<" else 1e9))
            draws.sort()
            lo, hi = holds.percentile(draws, 2.5), holds.percentile(draws, 97.5)
            cens = sum(1 for x in draws if abs(x) == 1e9)

            def show(x):
                return "< %d" % ns[0] if x == -1e9 else "> %d" % ns[-1] if x == 1e9 else "%.0f" % x
            est[(c, a)] = val if kind == "x" else None
            rows.append((CELL_NAME[c], SHORT[a], ", ".join("%d: %.3f" % p for p in pts),
                         ("%.0f" % val) if kind == "x" else "%s %d" % (kind, val), "%s – %s" % (show(lo), show(hi)),
                         "%d%%" % round(100 * cens / DRAWS)))
    return rows, est


def seed_worst(r, thr):
    g = rule.group_slowdowns([(c, s) for c, s, _ in r["longs"]])
    return worst(g) <= thr and not r["nontail_fail"]


def nmax(ns, holds_at):
    """Largest n with it and every smaller run rung holding; '<lowest' when the first fails; '≥top' censored."""
    best = None
    for n in ns:
        if not holds_at(n):
            return ("< %d" % ns[0]) if best is None else str(best)
        best = n
    return "≥ %d" % best


def sensitivity(R, info=False):
    G = by_rung(R)
    rows = []
    for c in CELLS:
        for a in ARMS:
            d = G.get((c, a))
            if not d:
                continue
            ns = sorted(d)
            groups = {n: pooled_groups(d[n]) for n in ns}
            sealed = [nmax(ns, lambda n, t=t: 2 * sum(seed_worst(r, t) for r in d[n]) > len(d[n])) for t in THRESHOLDS]
            pooled = [nmax(ns, lambda n, t=t: worst(groups[n]) <= t) for t in THRESHOLDS]
            rows.append((CELL_NAME[c], SHORT[a], "per-seed majority") + tuple(sealed))
            rows.append((CELL_NAME[c], SHORT[a], "pooled") + tuple(pooled))
    if info:  # cell A resident with the information rungs (seed 1) above 256
        ii = by_rung(R, counted=False)
        d = {n: v for n, v in G[("A", "e24-resident")].items()}
        seed1 = {n: [r for r in v if r["seed"] == 1] for n, v in d.items()}
        for n, v in ii[("A", "e24-resident")].items():
            if n > 256:
                seed1[n] = v
        ns = sorted(seed1)
        rows.append(("A (info, seed 1, to 512)", "resident", "seed 1")
                    + tuple(nmax(ns, lambda n, t=t: all(seed_worst(r, t) for r in seed1[n])) for t in THRESHOLDS))
    return rows


# ---- 4. per-class absolute tails ----------------------------------------------------------------------------------

def class_tails(R, out_dir):
    G = by_rung(R)
    csv_rows, md = [], []
    for c in CELLS:
        for a in ARMS:
            for n, recs in sorted(G.get((c, a), {}).items()):
                by = {}
                for r in recs:
                    for cls, s, ex in r["longs"]:
                        by.setdefault(cls, []).append((s, ex))
                short = [r["short_p95_ms"] for r in recs if r["short_p95_ms"] is not None]
                for cls, v in sorted(by.items(), key=lambda kv: str(kv[0])):
                    csv_rows.append((c, a, n, len(recs), cls, len(v), p95([s for s, _ in v]), p95([e for _, e in v])))
                cells = []
                for cls in CPU_CLASSES:
                    v = by.get(cls, [])
                    cells.append("%.0f / %.2f" % (p95([e for _, e in v]), p95([s for s, _ in v])) if len(v) >= 20
                                 else "–")
                md.append((CELL_NAME[c], SHORT[a], n, len(recs)) + tuple(cells)
                          + ("%.0f" % max(short) if short else "–",))
    with open(os.path.join(out_dir, "class_tails.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(("cell", "arm", "n", "seeds", "class", "long_calls", "p95_slowdown", "p95_excess_ms"))
        w.writerows(csv_rows)
    return md


# ---- 5. capacity in calls/s and work ------------------------------------------------------------------------------

NMAX = {("A", a): 192 for a in ARMS}
NMAX.update({("Ap", a): 448 for a in ARMS})
NMAX.update({("B", "e24-resident"): 256, ("C", "e24-resident"): 768, ("C", "e24-sbx"): 768, ("C", "e24-lease"): 512})


def capacity(R, est):
    G = by_rung(R)
    rows = []
    for c in CELLS:
        for a in ARMS:
            d = G.get((c, a))
            if not d:
                continue
            per = {}
            for n, recs in d.items():
                per[n] = (statistics.fmean(r["calls_ok"] / r["window_s"] for r in recs),
                          statistics.fmean(r["planned_work_core_s"] / r["window_s"] for r in recs),
                          statistics.fmean(r["slice_cores"] for r in recs))
            nm = NMAX[(c, a)]
            x = est.get((c, a))

            def interp(i, x=x):
                if x is None:
                    return None
                ns = sorted(per)
                for n1, n2 in zip(ns, ns[1:]):
                    if n1 <= x <= n2:
                        return per[n1][i] + (x - n1) / (n2 - n1) * (per[n2][i] - per[n1][i])
                return None
            rows.append((CELL_NAME[c], SHORT[a], nm, "%.1f" % per[nm][0], "%.2f" % per[nm][1], "%.1f" % per[nm][2],
                         f(x, "%.0f"), f(interp(0), "%.1f"), f(interp(1), "%.2f"), f(interp(2), "%.1f")))
    return rows


# ---- clock points --------------------------------------------------------------------------------------------------

def worst_s41(recs):
    """SPEC §4.1's reading of a rung's tail: the worst group's p95 over the long calls of the rung's seeds pooled,
    classes with fewer than cluster.MIN_CLASS (100) pooled long calls in "pooled" (cluster.worst_p95). This is the
    reading M's N* is scored on, so it is what M's sharing term is fitted on (review 5106278057)."""
    g = rule.group_slowdowns([(c, s) for r in recs for c, s, _ in r["longs"]], cluster.MIN_CLASS)
    w = cluster.worst_p95(g)
    return None if w is None else w[1]


def rung_pools(R):
    """{id(record): the records of its rung}: a rung is (cell, arm, n, counted); its counted seeds pool, and an
    information rung (counted False) is its one record."""
    by = {}
    for r in R:
        by.setdefault((r["cell"], r["arm"], r["n"], r["counted"]), []).append(r)
    return {id(r): recs for recs in by.values() for r in recs}


def clock_points(R, out_dir):
    hdr = ("cell", "arm", "n", "seed", "counted", "holds", "dir", "busy_mhz", "host_cpu_pct", "core_occ_lo",
           "core_occ_hi", "psi_cpu_mean", "slice_cores", "calls_per_s", "short_share", "worst_p95_rule4",
           "worst_p95_s41", "ts_src", "ts_busy_pct", "ts_bzy_mhz", "ts_c1_pct", "ts_c1e_pct", "ts_c6_pct")
    with open(os.path.join(out_dir, "clock_points.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(hdr)
        pools = rung_pools(R)
        for r in R:
            ts = r.get("turbostat") or {}
            g = rule.group_slowdowns([(c, s) for c, s, _ in r["longs"]])
            short_share = 1 - len(r["longs"]) / r["calls_ok"] if r["calls_ok"] else None
            w.writerow((r["cell"], r["arm"], r["n"], r["seed"], r["counted"], r["holds"], r["dir"],
                        f(r["busy_mhz"], "%.0f"), f(r["host_cpu"], "%.2f"), f(r["occ_lo"], "%.4f"),
                        f(r["occ_hi"], "%.4f"), f(r["psi"], "%.3f"), f(r["slice_cores"], "%.2f"),
                        "%.3f" % (r["calls_ok"] / r["window_s"]), f(short_share, "%.3f"), "%.4f" % worst(g),
                        f(worst_s41(pools[id(r)]), "%.4f"), ts.get("src", ""), f(ts.get("busy_pct")), f(ts.get("bzy_mhz"), "%.0f"),
                        f(ts.get("c1_pct")), f(ts.get("c1e_pct")), f(ts.get("c6_pct"))))


def main(src, out_dir):
    R = json.load(open(src))
    os.makedirs(out_dir, exist_ok=True)
    md = ["<!-- generated by analyze.py; do not edit -->"]
    md += ["### 1a. Do seeds sample the same sessions across arms?", "",
           table(("cell", "N", "seed", "pair", "traces A", "traces B", "Jaccard"), overlap(R)), ""]
    rows, deltas = tax(R)
    md += ["### 1b. Worker-slice CPU per arm (mean, seed range)", "",
           table(("cell", "N", "arm", "seeds", "millicores / session", "core-s / call", "host CPU points",
                  "planned work, millicores / session", "slice ÷ planned work"), rows), "",
           "### 1c. Per-seed deltas against resident (same N, same seed)", "",
           table(("cell", "N", "pair", "seeds", "Δ host CPU points", "Δ core-s / call", "Δ slice ÷ planned",
                  "seeds with a drift-repeat window", "resident seed spread, points"),
                 deltas), ""]
    crow, est = continuous(R)
    md += ["### 2. Continuous capacity: N where the pooled worst-group p95 crosses 1.25", "",
           table(("cell", "arm", "pooled worst p95 by rung", "N*", "bootstrap 95% interval", "draws censored"), crow),
           ""]
    md += ["### 3. N_max as the threshold moves", "",
           table(("cell", "arm", "reading") + tuple("%.2f" % t for t in THRESHOLDS), sensitivity(R, info=True)), ""]
    md += ["### 4. Long-call tails per CPU class: p95 excess ms / p95 slowdown (seeds pooled)", "",
           table(("cell", "arm", "N", "seeds") + CPU_CLASSES + ("short p95 ms (worst seed)",), class_tails(R, out_dir)),
           ""]
    md += ["### 5. Capacity in calls/s and work", "",
           table(("cell", "arm", "sealed N_max", "calls/s", "planned work cores", "measured slice cores", "N*",
                  "calls/s at N*", "planned work at N*", "slice cores at N*"), capacity(R, est)), ""]
    dts = [(CELL_NAME[r["cell"]], SHORT[r["arm"]], r["n"], r["seed"], f(r["distinct_trace_share"]),
            f(r["replayed_duty_median"], "%.4f")) for r in R if r["cell"] == "C" and r["counted"]]
    md += ["### Distinct-trace share, cell C", "", table(("cell", "arm", "N", "seed", "distinct share", "duty median"),
                                                          dts), ""]
    clock_points(R, out_dir)
    with open(os.path.join(out_dir, "tables.md"), "w") as fh:
        fh.write("\n".join(md) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
