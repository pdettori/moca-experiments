"""Fit the density model to E15 metal (and the lease term to E17b), then report the fit, its residuals and the
retrospective checks against E16 and E17b's per-command arm.

    DMODEL_DATA=<data root> python3 fit.py [--out out] [--reps 200]

Steps (each output lands in --out):
  1. Per measured rung: the judged calls joined to the driver's plan, the planned load u and live VMs h
     (population.evaluate on the rung's own sends), and the rung's measured sigma (tail.rung_sigma on its long
     calls). -> rungs.json
  2. zeta per arm from the arm's N = 1 calibration (seeds and per-class probes), as E24's calibration will supply.
  3. sigma = u^2 (a + b h + k_exec [per-command]) by weighted least squares over E15 metal rungs with u <= U_MAX and
     at least MIN_LONG long calls (weight = long calls). k_lease is then fitted on E17b ship-300 with a, b, k_exec
     held. Candidate forms are compared by AIC. -> fit.json
  4. xi pools per kind from the fitted experiments' rungs.
  5. In-sample: every fitted rung's p95 predicted from its population and sigma(u, h) (not its measured sigma),
     against the measured p95, and each ladder's N_max walked from the predicted p95s. -> insample.json
  6. Retrospective (not fitted): E16 lowduty (both arms) and E17b per-command, with their own N = 1 zeta and
     limits, the E15 parameters unchanged. -> retro.json
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import datasets  # noqa: E402
import holds  # noqa: E402  (via inputs' path setup)
import inputs  # noqa: E402
import model  # noqa: E402
import plans as plans_mod  # noqa: E402
import population as P  # noqa: E402
import tail as T  # noqa: E402

LOW_N = 24  # the E15 metal rungs that supply the long-call zero-load spread (u <= 0.03)
U_MAX = 0.2  # the fit range: sigma up to ~0.05, where every sealed E15 failure lies (p95 limit ~350 ms)
MIN_LONG = 3


def judged_rows(calls, plan, corpus_index):
    rows = []
    for c in holds.window_ok_calls(calls):
        p = plan[(c["trace"], c["call"])]
        rows.append({"class": c["class"], "observed_ms": c["observed_ms"], "added_ms": holds.added_ms(c),
                     "run_ms": float(p["run_ms"]), "cpu_ms": float(p["cpu_ms"]),
                     "dur_ms": float(corpus_index[c["trace"]][c["call"]]["dur_ms"])})
    return rows


def attach_plan(ev, plan):
    for c in ev["calls"]:
        p = plan[(c["trace"], c["i"])]
        c["run_ms"], c["cpu_ms"] = float(p["run_ms"]), float(p["cpu_ms"])
    return ev


class Loader:
    def __init__(self, data, cache):
        self.data = data
        self.corpora = datasets.Corpora(data)
        self.plans = plans_mod.Plans(cache)
        self.index_cache = {}
        self.lib_sha = inputs.sha256_plain(inputs.LIBRARY)

    def corpus(self, sha):
        path = self.corpora.path(sha)
        if path not in self.index_cache:
            self.index_cache[path] = inputs.index_corpus(inputs.load_corpus(path))
        return path, self.index_cache[path]

    def plan_cpu_fn(self, plan, index):
        """cpu_ms(corpus call) from the plan: the call is found by identity in the corpus index."""
        by_id = {}
        for trace, calls in index.items():
            for i, c in calls.items():
                by_id[id(c)] = (trace, i)

        def cpu_ms(c):
            return float(plan[by_id[id(c)]]["cpu_ms"])
        return cpu_ms

    def rung(self, arm, d):
        rec = arm.record(d)
        if rec["library_sha256"] != self.lib_sha:
            raise ValueError(f"{d}: library {rec['library_sha256']} is not the metal library")
        cpath, index = self.corpus(rec["corpus_sha256"])
        plan = self.plans.get(cpath, rec["seed"], inputs.LIBRARY)
        calls = inputs.rung_calls(d)
        ev = P.evaluate(P.from_rung(calls), index, self.plan_cpu_fn(plan, index), rec["warmup_s"], rec["window_s"],
                        rec.get("grace_s", 300), arm.life_core_s, arm.idle_t_s)
        attach_plan(ev, plan)
        sam = inputs.rung_samples(d)
        w0, w1 = rec["warmup_s"], rec["warmup_s"] + rec["window_s"]
        ma = [x["mem_available_kb"] for x in sam if w0 <= x.get("t", -1) < w1 and x.get("mem_available_kb")]
        hc = inputs.window_mean(sam, rec, "host_cpu_busy_pct")
        return {"dir": d, "rec": rec, "rows": judged_rows(calls, plan, index), "ev": ev,
                "mem_available_min_mib": min(ma) / 1024.0 if ma else None,
                "host_cpu_measured_cores": None if hc is None else hc / 100.0 * model.HOST_VCPU}

    def n1_rows(self, arm):
        self.corpora.add_probe_dir(arm.probe_corpora)
        rows = []
        for d in arm.n1_dirs:
            rec = arm.record(d)
            cpath, index = self.corpus(rec["corpus_sha256"])
            plan = self.plans.get(cpath, rec["seed"], inputs.LIBRARY)
            rows += judged_rows(inputs.rung_calls(d), plan, index)
        return rows


def lstsq(X, y, w):
    k = len(X[0])
    A = [[0.0] * (k + 1) for _ in range(k)]
    for xi, yi, wi in zip(X, y, w):
        for i in range(k):
            A[i][k] += wi * xi[i] * yi
            for j in range(k):
                A[i][j] += wi * xi[i] * xi[j]
    for i in range(k):
        p = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[p] = A[p], A[i]
        for r in range(k):
            if r != i:
                f = A[r][i] / A[i][i]
                A[r] = [a - f * c for a, c in zip(A[r], A[i])]
    return [A[i][k] / A[i][i] for i in range(k)]


def wfit(points, feats):
    X = [feats(p) for p in points]
    y = [p["sigma"] for p in points]
    w = [p["n_long"] for p in points]
    beta = lstsq(X, y, w)
    res = [yi - sum(b * x for b, x in zip(beta, xi)) for xi, yi in zip(X, y)]
    sse = sum(wi * e * e for wi, e in zip(w, res))
    aic = len(points) * math.log(sse / sum(w)) + 2 * len(beta)
    return beta, aic, math.sqrt(sse / sum(w))


FORMS = {
    # name: (features, fitted kinds)
    "u2*(a+b*h+k_exec)": lambda p: [p["u"] ** 2, p["u"] ** 2 * p["h"], p["u"] ** 2 * (p["kind"] == "per-exec")],
    "u2 per arm": lambda p: [p["u"] ** 2 * (p["arm"] == a) for a in ("sbx", "resident-inf", "resident-300")],
    "u,u2,u*h + per-exec*u": lambda p: [p["u"], p["u"] ** 2, p["u"] * p["h"], p["u"] * (p["kind"] == "per-exec")],
    "N2 per arm (N-based)": lambda p: [(p["n"] / 96) ** 2 * (p["arm"] == a) for a in ("sbx", "resident-inf",
                                                                                       "resident-300")],
    "N,N2 per arm (N-based)": lambda p: [f for a in ("sbx", "resident-inf", "resident-300")
                                         for f in ((p["n"] / 96) * (p["arm"] == a), (p["n"] / 96) ** 2 * (p["arm"] == a))],
}


def sigma_points(arm, rungs, zeta):
    pts = []
    for r in rungs:
        s, k = T.rung_sigma(r["rows"], zeta)
        ev = r["ev"]
        pts.append({"arm": arm.name, "kind": arm.kind, "rung": os.path.relpath(r["dir"], arm.rung_root),
                    "n": r["rec"]["n"], "u": ev["busy_cores"] / model.HOST_VCPU,
                    "h": model.live_vms(arm.kind, ev) / model.HOST_VCPU, "sigma": s, "n_long": k,
                    "p95_measured": T.percentile([x["added_ms"] - r["base"]["class_medians"].get(
                        x["class"], r["base"]["global_median_ms"]) for x in r["rows"]], 95),
                    "p95_record": r["rec"].get("p95_excess_ms"), "holds": r["rec"].get("holds"),
                    "busy_cores": ev["busy_cores"], "live_vms": model.live_vms(arm.kind, ev),
                    "host_cpu_measured_cores": r["host_cpu_measured_cores"],
                    "mem_available_min_mib": r["mem_available_min_mib"],
                    "judged": len(r["rows"]), "cut": ev["cut"]})
    return pts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None)
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    ap.add_argument("--cache", default=None, help="plan cache (default <out>/plan-cache, not committed)")
    ap.add_argument("--reps", type=int, default=200)
    a = ap.parse_args()
    data = datasets.data_root(a.data)
    os.makedirs(a.out, exist_ok=True)
    L = Loader(data, a.cache or os.path.join(a.out, "plan-cache"))

    groups = {"fit": datasets.e15_metal(data), "lease": [x for x in datasets.e17b(data) if x.kind == "lease"],
              "retro": datasets.e16(data) + [x for x in datasets.e17b(data) if x.kind == "per-exec"]}
    # the long-call zero-load spread, per kind, from E15 metal's rungs at N <= LOW_N (lease: its warm calls run in
    # a kept VM, so the resident pool)
    low = {"per-exec": [], "resident": []}
    for arm in groups["fit"]:
        for d in arm.rung_dirs:
            if arm.record(d)["n"] <= LOW_N:
                low[arm.kind] += L.rung(arm, d)["rows"]
    low["lease"] = low["resident"]
    state = {}
    for g, arms in groups.items():
        for arm in arms:
            base = arm.baseline()
            n1 = L.n1_rows(arm)
            zeta, nz = T.Zeta(n1, low[arm.kind]), len(n1)
            rungs = [L.rung(arm, d) for d in arm.rung_dirs]
            for r in rungs:
                r["base"] = base
            state[arm.key] = {"arm": arm, "group": g, "base": base, "zeta": zeta, "n_zeta": nz, "rungs": rungs,
                              "points": sigma_points(arm, rungs, zeta)}
            print(f"loaded {arm.key}: {len(rungs)} rungs, zeta from {nz} N=1 calls", file=sys.stderr)

    # 3. sigma fit on E15 metal, then the lease term on E17b
    fitpts = [p for s in state.values() if s["group"] == "fit" for p in s["points"]
              if p["sigma"] is not None and p["n_long"] >= MIN_LONG and p["u"] <= U_MAX]
    forms = {}
    for name, f in FORMS.items():
        beta, aic, rmse = wfit(fitpts, f)
        forms[name] = {"beta": beta, "aic": aic, "wrmse": rmse, "k": len(beta)}
    a_, b_, k_exec = forms["u2*(a+b*h+k_exec)"]["beta"]
    params = {"a": a_, "b": b_, "k_exec": k_exec}
    lpts = [p for s in state.values() if s["group"] == "lease" for p in s["points"]
            if p["sigma"] is not None and p["n_long"] >= MIN_LONG and p["u"] <= U_MAX]
    # sigma - u^2 (a + b h) = k_lease u^2
    num = sum(p["n_long"] * p["u"] ** 2 * (p["sigma"] - p["u"] ** 2 * (a_ + b_ * p["h"])) for p in lpts)
    den = sum(p["n_long"] * p["u"] ** 4 for p in lpts)
    params["k_lease"] = num / den if den else None
    params["lease_points"] = len(lpts)
    params["fit_points"] = len(fitpts)
    params["u_max"] = U_MAX

    # 4. xi pools by kind
    xi = {}
    for kind in ("per-exec", "resident", "lease"):
        src = [s for s in state.values() if s["group"] in ("fit", "lease") and s["arm"].kind == kind]
        pools = [[] for _ in T.SIZE_BINS]
        for s in src:
            ps = T.xi_pools([(r["rows"], p["sigma"]) for r, p in zip(s["rungs"], s["points"])], s["zeta"])
            for i, p in enumerate(ps):
                pools[i] += p
        for p in pools:
            p.sort()
        xi[kind] = pools
    xi["lease"] = xi["lease"] if all(len(p) >= 50 for p in xi["lease"]) else xi["resident"]

    # 5/6. predicted p95 per rung from sigma(u, h)
    report = {}
    for key, s in state.items():
        arm = s["arm"]
        limit = inputs.limit_ms(s["base"])
        rows = []
        for r, p in zip(s["rungs"], s["points"]):
            sig, (med, lo, hi) = model.predict_rung(params, arm.kind, r["ev"], s["zeta"], xi[arm.kind], s["base"],
                                                    reps=a.reps)
            rows.append(dict(p, sigma_model=sig, p95_model=med, p95_model_lo=lo, p95_model_hi=hi,
                             holds_model=med <= limit, holds_c4_measured=p["p95_measured"] <= limit))
        report[key] = {"group": s["group"], "kind": arm.kind, "limit_ms": limit, "zeta": s["zeta"].summary(),
                       "n_zeta_calls": s["n_zeta"], "rungs": rows}
    # capacity terms per arm: planned cores per session, and MemAvailable's marginal cost per session (least squares
    # of the window minimum against N over the arm's rungs); the idle level is E15 metal N = 8's.
    capacity = {}
    for key, s in state.items():
        pts = [p for p in s["points"] if p["mem_available_min_mib"] is not None]
        cps = sorted(p["busy_cores"] / p["n"] for p in s["points"])
        if len(pts) >= 2:
            mx = sum(p["n"] for p in pts) / len(pts)
            my = sum(p["mem_available_min_mib"] for p in pts) / len(pts)
            slope = -sum((p["n"] - mx) * (p["mem_available_min_mib"] - my) for p in pts) / sum(
                (p["n"] - mx) ** 2 for p in pts)
            idle = my + slope * mx
        else:
            slope = idle = None
        capacity[key] = {"cores_per_session_median": cps[len(cps) // 2], "mib_per_session": slope,
                         "mem_available_idle_mib": idle,
                         "n_cpu": model.n_cpu(cps[len(cps) // 2]),
                         "n_mem": model.n_mem(idle, slope) if slope and slope > 0 else None}
    fit = {"params": params, "forms": forms, "u_max": U_MAX, "min_long": MIN_LONG, "capacity": capacity,
           "xi_quantiles": {k: [[p[int(q * (len(p) - 1))] for q in (0.05, 0.25, 0.5, 0.75, 0.95)] if p else None
                                for p in v] for k, v in xi.items()},
           "xi_counts": {k: [len(p) for p in v] for k, v in xi.items()}}
    json.dump(fit, open(os.path.join(a.out, "fit.json"), "w"), indent=1, sort_keys=True)
    json.dump(report, open(os.path.join(a.out, "rungs.json"), "w"), indent=1, sort_keys=True)
    with open(os.path.join(a.out, "xi.json"), "w") as f:
        json.dump(xi, f)
    print(json.dumps(params, indent=1))


if __name__ == "__main__":
    main()
