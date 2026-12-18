"""Predict an arm's ladder from a corpus alone: the path a sealed prediction takes (no measured rung).

    DMODEL_DATA=<data root> python3 predict.py --corpus PATH --arm sbx|resident-inf|resident-300|ship-300
        --zeta-from EXP/POINT/ARM [--n 64,80,...] [--seed 1] [--members 8] [--jitter-ms 250] [--reps 100]
        [--warmup 1200 --window 900 --grace 300] [--limit-ms X] [--out file.json]

For each N: `members` populations from schedule/ at --seed. Calls end at their expected run time on the host
(the plan's run time at the zero-load ratio of its class and run-size bin, E15 metal N <= 24), not at the recorded
dur_ms. Member k > 0 adds a uniform +-jitter_ms to every call's end (jitter seed k): a seeded rung's first N draws
are fixed, but which sessions replace them depends on when sessions end on the host, which a replica cannot
reproduce (per-invocation cache effects). At 2000 ms two members share as much of their window as the replica
shares with the real run (E15 metal default, Jaccard 0.33-0.57 against 0.36-0.55 at N = 64-160), so the members
are a calibrated stand-in for that uncertainty. Each member is evaluated (population.evaluate) and its p95
predicted (model.predict_rung) with fit.json's parameters and xi pools. --zeta-from names the N = 1 calibration
whose per-Exec overhead and limit are used (E24's own calibration once it exists).

Output per N: the members' p95 medians and the share of members within the limit, P(hold at N). Across the
ladder, P(N_max >= n) is the product of P(hold) over the ladder up to n (each rung is its own run, so its own
draw), which gives N_max's distribution at ladder resolution.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import datasets  # noqa: E402
import fit as F  # noqa: E402
import inputs  # noqa: E402
import model  # noqa: E402
import population as P  # noqa: E402
import report  # noqa: E402
import tail as T  # noqa: E402

KINDS = {"sbx": ("per-exec", None), "resident-inf": ("resident", None), "resident-300": ("resident", 300.0),
         "ship-300": ("lease", 300.0)}


def all_arms(data):
    return {a.key: a for a in datasets.e15_metal(data) + datasets.e16(data) + datasets.e17b(data)}


def calibration_arm(root, kind, idle_t):
    """A new calibration (E24's) as an Arm: root holds the arm's N1-s* and N1-probe-* rung directories (each with
    record.json and calls.jsonl[.gz]), N1/baseline.json, and probe-corpora/<class>/corpus.jsonl."""
    n1 = sorted(os.path.join(root, d) for d in os.listdir(root) if d.startswith("N1-") and ".prev-" not in d
                and os.path.exists(os.path.join(root, d, "record.json")))
    if not n1:
        raise SystemExit(f"{root}: no N1-* calibration runs with a record.json")
    return datasets.Arm("calibration", os.path.basename(os.path.dirname(root)), os.path.basename(root), kind, idle_t,
                        root, [], n1, root, root, os.path.join(root, "N1", "baseline.json"),
                        os.path.join(root, "probe-corpora"))


def zeta_for(L, arms, key, kind, low_rows, idle_t=None):
    """key: a dataset arm (e15-metal/default/sbx, ...) or dir:<calibration root> (calibration_arm)."""
    arm = calibration_arm(key[4:], kind, idle_t) if key.startswith("dir:") else arms[key]
    return T.Zeta(L.n1_rows(arm), low_rows[kind]), arm.baseline()


def low_rows_by_kind(L, data):
    low = {"per-exec": [], "resident": []}
    for arm in datasets.e15_metal(data):
        for d in arm.rung_dirs:
            if arm.record(d)["n"] <= F.LOW_N:
                low[arm.kind] += L.rung(arm, d)["rows"]
    low["lease"] = low["resident"]
    return low


def ratio_pools(low_rows):
    """Zero-load observed / run by (class, run bin), and by bin alone, from low-load rungs (all kinds)."""
    by, allb = {}, {}
    for r in low_rows:
        if r["run_ms"] > 0:
            k = T.run_bin(r["run_ms"])
            by.setdefault((r["class"], k), []).append(r["observed_ms"] / r["run_ms"])
            allb.setdefault(k, []).append(r["observed_ms"] / r["run_ms"])
    med = lambda v: sorted(v)[len(v) // 2]  # noqa: E731
    return {k: med(v) for k, v in by.items() if len(v) >= 10}, {k: med(v) for k, v in allb.items()}


def write_durations(path, index, plan, ratios):
    by, allb = ratios
    with open(path, "w") as f:
        for trace, calls in index.items():
            for i, c in calls.items():
                p = plan.get((trace, i))
                if p is None:
                    continue
                k = T.run_bin(p["run_ms"])
                r = by.get((c["class"], k), allb.get(k, 1.0))
                f.write(json.dumps({"trace": trace, "i": i, "ms": p["run_ms"] * r}) + "\n")


def predict(L, corpus_path, kind, idle_t, ns, seed, members, jitter_ms, zeta, base, params, xi, reps,
            warmup, window, grace, limit, ratios, workdir):
    index = inputs.index_corpus(inputs.load_corpus(corpus_path))
    plan = L.plans.get(corpus_path, seed, inputs.LIBRARY)
    cpu = L.plan_cpu_fn(plan, index)
    durs = os.path.join(workdir, f"durations-{inputs.sha256_plain(corpus_path)[:12]}-s{seed}.jsonl")
    if not os.path.exists(durs):
        write_durations(durs, index, plan, ratios)
    life = datasets.LIFECYCLE_CORE_S if kind == "per-exec" else 0.0
    out = {}
    for n in ns:
        mem = []
        for k in range(members):
            sends = P.run_schedule(corpus_path, n, seed, warmup, window, jitter_ms=jitter_ms if k else 0.0,
                                   jitter_seed=k, durations=durs)
            ev = F.attach_plan(P.evaluate(sends, index, cpu, warmup, window, grace, life, idle_t), plan)
            s, (med, lo, hi) = model.predict_rung(params, kind, ev, zeta, xi, base, reps=reps, seed=k + 1)
            mem.append({"member": k, "p95": med, "p95_lo": lo, "p95_hi": hi, "sigma": s, "u": ev["busy_cores"] / 96,
                        "h": model.live_vms(kind, ev) / 96, "judged": len(ev["calls"]),
                        "cores_per_session": ev["busy_cores"] / n})
        ps = sorted(m["p95"] for m in mem)
        out[n] = {"members": mem, "p95_median": ps[len(ps) // 2], "p95_min": ps[0], "p95_max": ps[-1],
                  "share_within_limit": sum(1 for p in ps if p <= limit) / len(ps)}
        print(f"N={n}: p95 median {out[n]['p95_median']:.0f} [{ps[0]:.0f}, {ps[-1]:.0f}] "
              f"within {limit:.0f}: {out[n]['share_within_limit']:.2f}", file=sys.stderr)
    ladder = [n for n in report.LADDER if n in out]
    walk = {"median": model.walk_ladder(ladder, {n: out[n]["p95_median"] for n in ladder}, limit)}
    # P(N_max = n): hold at every rung up to n, fail at the next (independent draws per rung)
    dist, surv = {}, 1.0
    for j, n in enumerate(ladder):
        p = out[n]["share_within_limit"]
        if j == 0:
            dist["below"] = 1.0 - p
        surv *= p
        nxt = out[ladder[j + 1]]["share_within_limit"] if j + 1 < len(ladder) else None
        dist[n] = surv * (1.0 - nxt) if nxt is not None else surv  # the last: N_max >= n (censored)
        if nxt is None:
            dist[f">={n}"] = dist.pop(n)
    walk["distribution"] = dist
    return out, walk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None)
    ap.add_argument("--fit", default=os.path.join(HERE, "out"))
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--arm", required=True, choices=sorted(KINDS))
    ap.add_argument("--zeta-from", required=True,
                    help="a dataset arm (e15-metal/default/sbx) or dir:<root of an N = 1 calibration>")
    ap.add_argument("--n", default="8,16,24,32,40,48,56,64,80,96,128,160,192,256")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--members", type=int, default=8)
    ap.add_argument("--jitter-ms", type=float, default=2000.0)
    ap.add_argument("--reps", type=int, default=100)
    ap.add_argument("--warmup", type=float, default=1200)
    ap.add_argument("--window", type=float, default=900)
    ap.add_argument("--grace", type=float, default=300)
    ap.add_argument("--limit-ms", type=float, default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    data = datasets.data_root(a.data)
    L = F.Loader(data, os.path.join(a.fit, "plan-cache"))
    fit = json.load(open(os.path.join(a.fit, "fit.json")))
    xi_all = json.load(open(os.path.join(a.fit, "xi.json")))
    kind, idle_t = KINDS[a.arm]
    arms = all_arms(data)
    low = low_rows_by_kind(L, data)
    zeta, base = zeta_for(L, arms, a.zeta_from, kind, low, idle_t)
    ratios = ratio_pools(low["per-exec"] + low["resident"])
    limit = a.limit_ms if a.limit_ms is not None else inputs.limit_ms(base)
    ns = [int(x) for x in a.n.split(",")]
    out, walk = predict(L, a.corpus, kind, idle_t, ns, a.seed, a.members, a.jitter_ms, zeta, base, fit["params"],
                        xi_all[kind], a.reps, a.warmup, a.window, a.grace, limit, ratios,
                        os.path.join(a.fit, "plan-cache"))
    res = {"corpus_sha256": inputs.sha256_plain(a.corpus), "arm": a.arm, "kind": kind,
           "zeta_from": a.zeta_from if not a.zeta_from.startswith("dir:") else "dir:" + os.path.basename(
               a.zeta_from.rstrip("/")), "warmup_s": a.warmup, "window_s": a.window, "grace_s": a.grace, "limit_ms": limit, "seed": a.seed, "members": a.members,
           "jitter_ms": a.jitter_ms, "params": fit["params"], "rungs": out, "n_tail": walk}
    print(json.dumps({"n_tail": walk, "limit_ms": limit}))
    if a.out:
        json.dump(res, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
