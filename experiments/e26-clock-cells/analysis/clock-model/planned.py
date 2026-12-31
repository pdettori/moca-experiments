"""M's planned inputs: a session's planned busy cores and calls per second at a point, warm-up and seed, from the
driver's plan alone (E26 SPEC §7). Never a measured counter.

    python3 planned.py recorded [--out planned_inputs.json]
    python3 planned.py replica --point P --corpus C [--library L] --warmups 3600,7200 --seeds 1,2,3 [--n-probe 256]
        [--cache planned_inputs.json]

Two sources fill one cache (planned_inputs.json):
  - `recorded`: what E24 already computed from the replica (analysis/density-model/schedule/ through
    population.evaluate), committed in this repo:
      * the default point: analysis/density-model/out/planning/warmup.json (N = 128, seeds 1-3, warm-ups 1200, 3600,
        7200 s): cores_per_session and calls_per_s_per_session as they are;
      * the lowduty point: E24's sealed resource model (experiments/e24-density-model/predictions.json, model block,
        cell C, N = 256, seed 1, warm-up 3600 s). Its N_cpu is 48 / cores per session, so resident's gives the work
        share, sbx's less resident's over sbx's lifecycle CPU (resource-params.json, 0.031 core-s) gives calls/s, and
        lease's the cold restarts per second;
      * the default point's lease cold-restart rate the same way, from cell A's model block;
      * the pinned points (pin2700, lowduty-pin2700) use their base point's figures (`same_as`): the pinned library's
        per-class CPU share is within 1.7% of the shipped library's, and the plan fills a call's work time.
  - `replica`, a bring-up step: resource.py's probe (schedule/ and schedule -plan on the corpus) per (warm-up, seed),
    for the points E24 never planned (midduty, and the pinned points exactly). It needs the corpus and the built
    binary (analysis/density-model/README.md, "Run").

A lookup (per_session) takes the exact (point, warm-up, seed); a missing seed takes the mean of the warm-up's seeds;
a missing warm-up is interpolated linearly between the recorded ones (the nearest one past either end). Each answer
says how it was found. Per-session figures are applied at every N, as E24's resource model applies its probe's.
"""
import argparse
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))
DMODEL = os.path.join(REPO, "analysis", "density-model")
CACHE = os.path.join(HERE, "planned_inputs.json")
WARMUP_JSON = os.path.join(DMODEL, "out", "planning", "warmup.json")
E24_PREDICTIONS = os.path.join(REPO, "experiments", "e24-density-model", "predictions.json")
RESOURCE_PARAMS = os.path.join(DMODEL, "resource-params.json")
LIBRARIES = {"default": os.path.join(REPO, "experiments", "e15-session-density", "results", "metal", "library.json"),
             "pin": os.path.join(REPO, "experiments", "e24-density-model", "library", "library-pin2700.json")}
ARM_ALIASES = {"resident-inf": "e24-resident", "sbx": "e24-sbx", "lease": "e24-lease"}


class MissingPlannedInputs(LookupError):
    pass


def arm_name(arm):
    return ARM_ALIASES.get(arm, arm)


def load(path=CACHE):
    with open(path) as f:
        return json.load(f)


def _resolve(cache, point):
    """(point entry, notes): follows same_as once."""
    pts = cache["points"]
    if point not in pts:
        raise MissingPlannedInputs(
            f"no planned inputs for point {point!r} (have {', '.join(sorted(pts))}); at bring-up, run "
            f"`python3 planned.py replica --point {point} --corpus <its corpus> ...` (README.md)")
    e = pts[point]
    if "same_as" in e:
        return pts[e["same_as"]], [f"{point} uses {e['same_as']}'s planned inputs"]
    return e, []


def _at_warmup(entry, w, seed):
    ws = entry["warmups"][w]
    if str(seed) in ws:
        return dict(ws[str(seed)]), "exact"
    keys = [k for k in ws[next(iter(ws))] if isinstance(ws[next(iter(ws))][k], (int, float))]
    return {k: sum(e[k] for e in ws.values() if k in e) / len(ws) for k in keys}, \
        f"seed {seed} not planned at {w} s: the mean of seeds {', '.join(sorted(ws))}"


def per_session(cache, point, warmup_s, seed):
    entry, notes = _resolve(cache, point)
    ws = sorted(entry["warmups"], key=float)
    w = float(warmup_s)
    if any(float(k) == w for k in ws):
        out, how = _at_warmup(entry, next(k for k in ws if float(k) == w), seed)
        hows = [how]
    elif w < float(ws[0]) or w > float(ws[-1]):
        k = ws[0] if w < float(ws[0]) else ws[-1]
        out, how = _at_warmup(entry, k, seed)
        hows = [f"warm-up {w:g} s not planned: the nearest, {k} s", how]
    else:
        lo = max(k for k in ws if float(k) < w)
        hi = min(k for k in ws if float(k) > w)
        a, ha = _at_warmup(entry, lo, seed)
        b, hb = _at_warmup(entry, hi, seed)
        t = (w - float(lo)) / (float(hi) - float(lo))
        out = {k: a[k] + t * (b[k] - a[k]) for k in a if k in b}
        hows = [f"warm-up {w:g} s interpolated between {lo} and {hi} s"] + sorted({ha, hb} - {"exact"})
    if "lease_cold_per_s_per_session" not in out and "lease_cold_per_s_per_session" in entry:
        out["lease_cold_per_s_per_session"] = entry["lease_cold_per_s_per_session"]
    out["how"] = hows + notes
    return out


def planned(cache, point, n, seed, warmup_s, arm, life_core_s):
    """A rung's planned busy cores (work share plus the arm's lifecycle CPU, E24 SPEC §10.2) and calls/s."""
    arm = arm_name(arm)
    s = per_session(cache, point, warmup_s, seed)
    calls = s["calls_per_s_per_session"]
    life_calls = {"e24-sbx": calls, "e24-lease": s.get("lease_cold_per_s_per_session", 0.0)}.get(arm, 0.0)
    life = float(life_core_s.get(arm, 0.0))  # resident and the host arm: no lifecycle CPU
    return {"busy": n * (s["cores_per_session"] + life * life_calls), "calls_s": n * calls, "how": s["how"]}


def recorded(warmup_json=WARMUP_JSON, predictions=E24_PREDICTIONS, resource_params=RESOURCE_PARAMS):
    with open(warmup_json) as f:
        wj = json.load(f)
    with open(predictions) as f:
        model = json.load(f)["model"]
    with open(resource_params) as f:
        rp = json.load(f)
    c_cpu, life = rp["c_cpu"], rp["life_core_s"]

    def shares(cell):
        m = model["cells"][cell]
        work = c_cpu / m["e24-resident"]["n_cpu"]
        return (work, (c_cpu / m["e24-sbx"]["n_cpu"] - work) / life["e24-sbx"],
                (c_cpu / m["e24-lease"]["n_cpu"] - work) / life["e24-lease"])

    inp = model["inputs"]
    d = wj["points"]["default"]
    default = {"corpus_sha256": d["corpus_sha256"], "n_probe": wj["n"], "source": os.path.relpath(warmup_json, REPO),
               "warmups": {w: {str(r["seed"]): {"cores_per_session": r["cores_per_session"],
                                                "calls_per_s_per_session": r["calls_per_s_per_session"]}
                               for r in v["seeds"]} for w, v in d["warmups"].items()},
               "lease_cold_per_s_per_session": shares("A")[2],
               "lease_cold_source": "E24 predictions.json model, cell A (N = 256, seed 1, warm-up 1200 s)"}
    work, calls, cold = shares("C")
    cw = inp["cells"]["C"]["warmup_s"]
    lowduty = {"corpus_sha256": inp["corpus_sha256"]["lowduty"], "n_probe": inp["n_probe"],
               "source": os.path.relpath(predictions, REPO) + " model block, cell C (resident, sbx and lease N_cpu "
                         "with resource-params.json's c_cpu and life_core_s)",
               "warmups": {str(int(cw)): {str(inp["seed"]): {"cores_per_session": work,
                                                              "calls_per_s_per_session": calls,
                                                              "lease_cold_per_s_per_session": cold}}}}
    why = "library-pin2700's per-class CPU share is within 1.7% of the shipped library's; replace at bring-up"
    return {"spec": "experiments/e26-clock-cells/SPEC.md §7",
            "status": "recorded from E24's committed planning; points E24 never planned come from `planned.py "
                      "replica` at bring-up",
            "points": {"default": default, "lowduty": lowduty,
                       "pin2700": {"same_as": "default", "why": why},
                       "lowduty-pin2700": {"same_as": "lowduty", "why": why}}}


def _resource():
    """analysis/density-model/resource.py, loaded by path (its name is also a stdlib module)."""
    if "density_resource" in sys.modules:
        return sys.modules["density_resource"]
    saved = list(sys.path)  # its siblings (inputs, plans, population) import by name; density-model also has a
    sys.path.insert(0, DMODEL)  # fit.py and predict.py, so the path is restored after loading
    try:
        spec = importlib.util.spec_from_file_location("density_resource", os.path.join(DMODEL, "resource.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = saved
    sys.modules["density_resource"] = mod
    return mod


def replica(corpus, warmups, seeds, n_probe=256, library=None):
    """One cache entry from the replica: per (warm-up, seed), a probe at N = n_probe through resource.py."""
    R = _resource()
    params = R.load_params(R.PARAMS)
    plan = None
    if library is not None:
        plans = sys.modules["plans"]  # analysis/density-model's, loaded with resource.py
        plan_fn = plans.Plans(os.path.join(DMODEL, "out", "plan-cache")).get
    out = {"n_probe": n_probe, "warmups": {}}
    for w in warmups:
        for seed in seeds:
            if library is not None:
                plan = plan_fn(corpus, seed, library)
            pr = R.probe(corpus, float(w), R.WINDOW_S, n_probe, seed, plan=plan)
            res = R.arm_demand(pr, "e24-resident", params)
            lease = R.arm_demand(pr, "e24-lease", params)
            out["warmups"].setdefault(str(int(w)), {})[str(seed)] = {
                "cores_per_session": res["cores_per_session"],
                "calls_per_s_per_session": res["calls_per_s_per_session"],
                "lease_cold_per_s_per_session": lease["life_calls_per_s_per_session"]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recorded")
    r.add_argument("--out", default=CACHE)
    x = sub.add_parser("replica")
    x.add_argument("--point", required=True)
    x.add_argument("--corpus", required=True)
    x.add_argument("--library", default=None, help="a library other than E15's (the pinned points')")
    x.add_argument("--warmups", required=True)
    x.add_argument("--seeds", default="1,2,3")
    x.add_argument("--n-probe", type=int, default=256)
    x.add_argument("--cache", default=CACHE)
    a = ap.parse_args(argv)
    if a.cmd == "recorded":
        cache = recorded()
        path = a.out
    else:
        sys.path.insert(0, DMODEL)
        import inputs  # noqa: E402
        cache = load(a.cache)
        e = replica(a.corpus, [float(w) for w in a.warmups.split(",")], [int(s) for s in a.seeds.split(",")],
                    a.n_probe, a.library)
        e["corpus_sha256"] = inputs.sha256_plain(a.corpus)
        e["source"] = "planned.py replica"
        cache["points"][a.point] = e
        path = a.cache
    with open(path, "w") as f:
        json.dump(cache, f, indent=1, sort_keys=True)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
