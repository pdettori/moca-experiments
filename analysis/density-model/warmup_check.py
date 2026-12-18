"""Does a rung reach a point's steady state? The planned load and held share of a population at several warm-ups,
from the corpus alone (schedule/ at seeds 1-3), against the corpus's own span-weighted figures.

    DMODEL_DATA=<data root> python3 warmup_check.py [--n 128] [--warmups 1200,3600,7200] [--out out/planning/warmup.json]

Why: the driver starts each session at a uniform call index (E15 SPEC §5.7), so a rung's window over-represents a
session's busy stretches until slots have cycled through whole sessions. A gap capped at H outlasts a 35-minute
rung both at H = 1800 s and at H = 7200 s, so the `long` point needs a longer warm-up to differ from `default`.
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
import population as P  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=None)
    ap.add_argument("--n", type=int, default=128)
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--warmups", default="1200,3600,7200")
    ap.add_argument("--points", default="default,long,no-infra")
    ap.add_argument("--out", default=os.path.join(HERE, "out", "planning", "warmup.json"))
    a = ap.parse_args()
    data = datasets.data_root(a.data)
    L = F.Loader(data, os.path.join(HERE, "out", "plan-cache"))
    out = {"n": a.n, "seeds": a.seeds, "window_s": 900, "idle_t_s": 300, "points": {}}
    for pt in a.points.split(","):
        c = os.path.join(data, "corpora", "analysis", "tracelab", "data", "corpora", pt, "corpus.jsonl.gz")
        idx = inputs.index_corpus(inputs.load_corpus(c))
        res = {"corpus_sha256": inputs.sha256_plain(c), "warmups": {}}
        for w in [float(x) for x in a.warmups.split(",")]:
            rows = []
            for seed in [int(x) for x in a.seeds.split(",")]:
                plan = L.plans.get(c, seed, inputs.LIBRARY)
                ev = P.evaluate(P.run_schedule(c, a.n, seed, w, 900), idx, L.plan_cpu_fn(plan, idx), w, 900, 300,
                                0.0, 300.0)
                rows.append({"seed": seed, "cores_per_session": ev["busy_cores"] / a.n,
                             "held_share_t300": ev["held_vms"] / a.n, "calls_per_s_per_session": ev["execs_per_s"] / a.n})
            mean = {k: sum(r[k] for r in rows) / len(rows) for k in rows[0] if k != "seed"}
            res["warmups"][str(int(w))] = {"seeds": rows, "mean": mean}
            print(f"{pt:9s} warm-up {int(w):5d}: " + ", ".join(f"{k} {v:.4f}" for k, v in mean.items()), file=sys.stderr)
        out["points"][pt] = res
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(out, open(a.out, "w"), indent=1)


if __name__ == "__main__":
    main()
