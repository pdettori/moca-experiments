"""Fit M, the clock-aware model (E26 SPEC §7), on E24's rungs. Stdlib only.

    python3 fit.py [--points ../e24-gap/clock_points.csv] [--out fit-params.json] [--report in-sample.json]

Three parts, each least squares:
  - occupancy (cells A, B, C): active cores = a x planned busy cores + b x planned calls/s. Active cores is the
    window's mean physical-core occupancy (midpoint of core_occ_lo and core_occ_hi) x 48; the planned figures come
    from planned.py (the driver's plan, keyed by point, N, seed and the rung's warm-up from its params.json);
  - clock (cells A, B, C, shipped clocks): busy MHz = f1 - c x active cores - d x calls/s, on the inputs predict
    uses (ruling R20): the occupancy submodel's predicted active cores and the planned calls/s. calls/s is the
    wake-up proxy;
  - every row with C-state residency (ts_* columns, 7 rungs) is held out of all three parts: SPEC §7 has them check
    the proxy (cstate_check), not fit it;
  - sharing (cell A', pinned, clock ratio 1): worst-group p95 - 1 = g(core occupancy) = g0 + s x max(0, occ - knee),
    the knee found by a grid over the measured occupancies, refined by golden section. The p95 is TARGET, SPEC
    §4.1's reading that M's N* is scored on (each rung's seeds pooled, classes under 100 pooled), not E24's per-seed
    rule-4 tail (review 5106278057).
fit() returns coefficients only (and row counts and residuals), never a row: predict.py reads nothing measured.
"""
import argparse
import csv
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import planned as PL  # noqa: E402

REPO = PL.REPO
CLOCK_POINTS = os.path.normpath(os.path.join(HERE, "..", "e24-gap", "clock_points.csv"))
E24_RESULTS = os.path.join(REPO, "experiments", "e24-density-model", "results")
OUT = os.path.join(HERE, "fit-params.json")
CORES = 48  # E24's host: physical cores, the occupancy's denominator
CELL_POINT = {"A": "default", "B": "default", "C": "lowduty", "Ap": "pin2700"}
CLOCK_CELLS = ("A", "B", "C")  # shipped clocks
SHARING_CELLS = ("Ap",)  # pinned at 2.7 GHz: the clock ratio is 1
NUMERIC = ("n", "seed", "busy_mhz", "host_cpu_pct", "core_occ_lo", "core_occ_hi", "psi_cpu_mean", "slice_cores",
           "calls_per_s", "short_share", "worst_p95_rule4", "worst_p95_s41")
TARGET = "worst_p95_s41"  # the sharing term's target: e24-gap/analyze.py's worst_s41, SPEC §4.1's pooled reading
FORM = ("active = a*planned_busy + b*planned_calls_s; mhz = f1 - c*active - d*calls_s; "
        "p95 = (f(1)/f(N)) * (1 + g0 + s*max(0, active/cores - knee))")


def _num(v):
    if v in (None, "", "–", "-"):
        return None
    try:
        return float(v)
    except ValueError:
        return None


def load_rows(path=CLOCK_POINTS, results=E24_RESULTS):
    """clock_points.csv's rows with numbers parsed and each rung's warm-up from its committed params.json."""
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            row = dict(r)
            for k in NUMERIC:
                row[k] = _num(r.get(k))
            row["n"], row["seed"] = int(row["n"]), int(row["seed"])
            with open(os.path.join(results, r["dir"], "params.json")) as p:
                row["warmup_s"] = float(json.load(p)["warmup_s"])
            rows.append(row)
    return rows


def attach_planned(rows, cache, life_core_s=None):
    """Each row with planned_busy and planned_calls_s (planned.planned at its point, N, seed and warm-up)."""
    if life_core_s is None:
        with open(PL.RESOURCE_PARAMS) as f:
            life_core_s = json.load(f)["life_core_s"]
    out = []
    for r in rows:
        r = dict(r)
        if r["cell"] in CELL_POINT:
            p = PL.planned(cache, CELL_POINT[r["cell"]], r["n"], r["seed"], r["warmup_s"], r["arm"], life_core_s)
            r["planned_busy"], r["planned_calls_s"], r["planned_how"] = p["busy"], p["calls_s"], p["how"]
        out.append(r)
    return out


def solve(A, y):
    """Least squares by the normal equations (A is a list of rows, a handful of columns), Gauss-Jordan with partial
    pivoting."""
    k = len(A[0])
    M = [[math.fsum(r[i] * r[j] for r in A) for j in range(k)] + [math.fsum(r[i] * v for r, v in zip(A, y))]
         for i in range(k)]
    for c in range(k):
        p = max(range(c, k), key=lambda i: abs(M[i][c]))
        if abs(M[p][c]) < 1e-12:
            raise ValueError("singular least-squares system: the regressors are collinear")
        M[c], M[p] = M[p], M[c]
        for i in range(k):
            if i != c:
                f = M[i][c] / M[c][c]
                M[i] = [a - f * b for a, b in zip(M[i], M[c])]
    return [M[i][k] / M[i][i] for i in range(k)]


def _rmse(A, y, beta):
    return math.sqrt(math.fsum((v - math.fsum(b * x for b, x in zip(beta, r))) ** 2 for r, v in zip(A, y)) / len(y))


def occ(row):
    return (row["core_occ_lo"] + row["core_occ_hi"]) / 2.0


def hinge(x, y):
    """(g0, s, knee, sse) for y = g0 + s*max(0, x - knee), knee inside the data's range."""
    def at(k):
        A = [[1.0, max(0.0, v - k)] for v in x]
        try:
            g0, s = solve(A, y)
        except ValueError:
            return None
        return g0, s, k, math.fsum((v - g0 - s * a[1]) ** 2 for a, v in zip(A, y))

    xs = sorted(set(x))
    if len(xs) < 2:
        raise ValueError(f"the sharing term's knee needs at least 2 distinct core occupancies, got {len(xs)}")
    grid = []
    for i in range(len(xs) - 1):  # ten points between each pair of measured occupancies
        grid += [xs[i] + (xs[i + 1] - xs[i]) * j / 10.0 for j in range(10)]
    cand = [r for r in (at(k) for k in grid) if r is not None]
    best = min(cand, key=lambda r: r[3])
    i = grid.index(best[2])
    lo, hi = grid[max(0, i - 1)], grid[min(len(grid) - 1, i + 1)]
    phi = (math.sqrt(5) - 1) / 2
    a, b = hi - phi * (hi - lo), lo + phi * (hi - lo)
    fa, fb = at(a), at(b)
    for _ in range(80):
        if fa is None or (fb is not None and fb[3] < fa[3]):
            lo, a, fa = a, b, fb
            b = lo + phi * (hi - lo)
            fb = at(b)
        else:
            hi, b, fb = b, a, fa
            a = hi - phi * (hi - lo)
            fa = at(a)
    ref = [r for r in (fa, fb, best) if r is not None]
    return min(ref, key=lambda r: r[3])


def has_residency(row):
    """A rung with turbostat C-state residency (ts_* columns): SPEC §7's proxy check, held out of every fit."""
    return _num(row.get("ts_c6_pct")) is not None


def fit(points):
    """points: dicts with cell, planned_busy and planned_calls_s (A, B, C), core_occ_lo/hi, busy_mhz and
    TARGET (worst_p95_s41). Rows with C-state residency are held out (they check the calls/s proxy, SPEC §7). Returns M's
    coefficients.

    The clock term is fitted on the inputs predict feeds it (ruling R20): the occupancy submodel's predicted active
    cores and the planned calls/s, never the rung's measured calls/s."""
    abc = [r for r in points if r["cell"] in CLOCK_CELLS and not has_residency(r)
           and r.get("planned_busy") is not None and r.get("busy_mhz") is not None
           and r.get("core_occ_lo") is not None]
    A = [[r["planned_busy"], r["planned_calls_s"]] for r in abc]
    act = [occ(r) * CORES for r in abc]
    a, b = solve(A, act)
    Ac = [[1.0, min(float(CORES), a * r["planned_busy"] + b * r["planned_calls_s"]), r["planned_calls_s"]]
          for r in abc]
    mhz = [r["busy_mhz"] for r in abc]
    f1, mc, md = solve(Ac, mhz)
    sh = [r for r in points if r["cell"] in SHARING_CELLS and not has_residency(r)
          and r.get(TARGET) is not None and r.get("core_occ_lo") is not None]
    g0, s, knee, sse = hinge([occ(r) for r in sh], [r[TARGET] - 1.0 for r in sh])
    return {"spec": "experiments/e26-clock-cells/SPEC.md §7", "form": FORM, "cores": CORES,
            "occupancy": {"a": a, "b": b, "rows": len(abc), "rmse_cores": _rmse(A, act, [a, b])},
            "clock": {"f1": f1, "c": -mc, "d": -md, "rows": len(abc), "rmse_mhz": _rmse(Ac, mhz, [f1, mc, md]),
                      "inputs": "predicted active cores, planned calls/s"},
            "sharing": {"g0": g0, "s": s, "knee": knee, "rows": len(sh), "rmse": math.sqrt(sse / len(sh)),
                        "target": TARGET},
            "held_out": "rows with C-state residency (ts_*): the proxy check"}


def in_sample(params, rows):
    """Per fitted row: the parts' predictions beside the measured values (information, not a score)."""
    import predict as P  # noqa: E402
    out = []
    for r in rows:
        if r["cell"] not in CELL_POINT or r.get("planned_busy") is None:
            continue
        rate = {"busy": r["planned_busy"] / r["n"], "calls_s": r["planned_calls_s"] / r["n"]}
        host = {"cores": CORES, "pin_mhz": 2700 if r["cell"] == "Ap" else None}
        st = P.state(params, r["n"], rate, host)
        out.append({"cell": r["cell"], "arm": r["arm"], "n": r["n"], "seed": r["seed"], "counted": r["counted"],
                    "held_out": has_residency(r), "active_pred": st["active"], "active_meas": occ(r) * CORES,
                    "mhz_pred": st["mhz"], "mhz_meas": r["busy_mhz"], "p95_pred": st["p95"],
                    "p95_meas": r[TARGET], "planned_how": r.get("planned_how")})
    return out


def cstate_check(params, rows):
    """The rows with turbostat residency, held out of the fit: the clock term's prediction from planned inputs (as
    predict computes it) beside the measured clock and the C1/C1E/C6 shares. A check of the calls/s proxy."""
    import predict as P  # noqa: E402
    out = []
    for r in rows:
        if not has_residency(r) or r["cell"] not in CLOCK_CELLS or r.get("planned_busy") is None:
            continue
        rate = {"busy": r["planned_busy"] / r["n"], "calls_s": r["planned_calls_s"] / r["n"]}
        st = P.state(params, r["n"], rate, {"cores": CORES, "pin_mhz": None})
        out.append({"cell": r["cell"], "arm": r["arm"], "n": r["n"], "dir": r["dir"], "occ_meas": occ(r),
                    "calls_per_s": r["calls_per_s"], "planned_calls_s": r["planned_calls_s"],
                    "mhz_meas": r["busy_mhz"], "mhz_pred": st["mhz"], "residual_mhz": r["busy_mhz"] - st["mhz"],
                    "p95_meas": r[TARGET], "p95_pred": st["p95"],
                    "c1_pct": _num(r.get("ts_c1_pct")), "c1e_pct": _num(r.get("ts_c1e_pct")),
                    "c6_pct": _num(r.get("ts_c6_pct"))})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--points", default=CLOCK_POINTS)
    ap.add_argument("--cache", default=PL.CACHE)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--report", default=None, help="in-sample rows and the C-state check, as JSON")
    a = ap.parse_args(argv)
    rows = attach_planned(load_rows(a.points), PL.load(a.cache))
    params = fit(rows)
    params["fit_data"] = {"points": os.path.relpath(a.points, REPO), "planned": os.path.relpath(a.cache, REPO)}
    with open(a.out, "w") as f:
        json.dump(params, f, indent=1)
        f.write("\n")
    if a.report:
        with open(a.report, "w") as f:
            json.dump({"in_sample": in_sample(params, rows), "cstate_check": cstate_check(params, rows)}, f, indent=1)
            f.write("\n")
    o, c, s = params["occupancy"], params["clock"], params["sharing"]
    print(f"occupancy a {o['a']:.4f} b {o['b']:.4f} ({o['rows']} rows, rmse {o['rmse_cores']:.2f} cores)\n"
          f"clock f1 {c['f1']:.0f} c {c['c']:.2f} d {c['d']:.2f} ({c['rows']} rows, rmse {c['rmse_mhz']:.0f} MHz)\n"
          f"sharing g0 {s['g0']:.4f} s {s['s']:.3f} knee {s['knee']:.4f} ({s['rows']} rows, rmse {s['rmse']:.4f})",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
