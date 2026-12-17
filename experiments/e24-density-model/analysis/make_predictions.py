"""E24's predictions.json from the frozen model's output (SPEC §10), written after calibration, before the seal.

    python3 make_predictions.py --predict sbx=P1.json --predict resident-inf=P2.json ... --fit FIT.json
        --calibration-commit SHA --out ../predictions.json

Each --predict file is analysis/density-model/predict.py's output for one arm at the long point (warm-up 3600 s,
--zeta-from dir:<the arm's E24 N = 1 calibration>). The rules (SPEC §10.1) are implemented here, not by hand:

  N_max range   the smallest contiguous run of ladder outcomes that holds >= 80% of the arm's N_max distribution
                (ties: the one with more mass, then the lower), plus the mode. "below" (failing the start rung) is
                an outcome below the first rung.
  binding       condition 4, with N_cpu and N_mem from the predicted load and fit.json's memory cost far above the
                range's top (claimed only if both are at least 2x the range's top).
  ratios        the central 80% (10th to 90th percentile) of N_max(A) / N_max(B) over independent draws from the two
                arms' distributions.
  movement      sign of N_max(long) - N_max(default measured), per arm: the modal sign is claimed unless another sign
                has P >= 0.20, in which case no claim is made.
"""
import argparse
import itertools
import json
import os

LADDER = [1, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 128, 160, 192, 256, 320, 384, 448, 512, 576, 640, 704, 768,
          896, 1024]
START = {"sbx": 56, "resident-inf": 80, "resident-300": 80, "ship-300": 80}  # SPEC §7: two steps below the default
DEFAULT_MEASURED = {"sbx": (80, "E15 metal results/metal/default/sbx/ladder.json"),
                    "resident-inf": (128, "E15 metal results/metal/default/resident-inf/ladder.json"),
                    "resident-300": (128, "E15 metal results/metal/default/resident-300/ladder.json"),
                    "ship-300": (128, "E17b results/e17b/ladders/default/ship-300/ladder.json")}
RATIOS = [("sbx", "resident-inf"), ("ship-300", "sbx"), ("resident-300", "resident-inf")]
MASS = 0.80
NO_CLAIM_P = 0.20
BELOW = "below"


def outcomes(pred):
    """{outcome: p}: ladder N (int), BELOW, or ('>=', N) for the censored top, from predict.py's distribution."""
    out = {}
    for k, p in pred["n_tail"]["distribution"].items():
        if k == BELOW:
            out[BELOW] = p
        elif k.startswith(">="):
            out[(">=", int(k[2:]))] = p
        else:
            out[int(k)] = p
    return out


def order_key(o):
    if o == BELOW:
        return -1
    if isinstance(o, tuple):
        return o[1] + 0.5
    return o


def label(o):
    if o == BELOW:
        return "below the start rung"
    if isinstance(o, tuple):
        return f">= {o[1]}"
    return str(o)


def nmax_range(dist, mass=MASS):
    """Smallest contiguous run of outcomes (in ladder order) holding >= mass; ties: more mass, then lower."""
    seq = sorted(dist, key=order_key)
    best = None
    for i in range(len(seq)):
        acc = 0.0
        for j in range(i, len(seq)):
            acc += dist[seq[j]]
            if acc >= mass - 1e-12:
                cand = (j - i, -acc, order_key(seq[i]), seq[i:j + 1], acc)
                if best is None or cand[:3] < best[:3]:
                    best = cand
                break
    run, acc = best[3], best[4]
    mode = max(seq, key=lambda o: (dist[o], -order_key(o)))
    return run, acc, mode


def numeric(o, start):
    """An outcome as a number for ratios and signs: BELOW counts as the rung below the start; >= N as N."""
    if o == BELOW:
        i = LADDER.index(start)
        return LADDER[i - 1] if i > 0 else 0
    if isinstance(o, tuple):
        return o[1]
    return o


def ratio_range(da, sa, db, sb, lo=0.10, hi=0.90):
    pts = sorted((numeric(a, sa) / numeric(b, sb), pa * pb) for (a, pa), (b, pb) in
                 itertools.product(da.items(), db.items()) if numeric(b, sb) > 0)
    tot = sum(p for _, p in pts)

    def q(f):
        acc = 0.0
        for r, p in pts:
            acc += p / tot
            if acc >= f - 1e-12:
                return r
        return pts[-1][0]
    return q(lo), q(hi)


def movement(dist, start, default_n):
    up = sum(p for o, p in dist.items() if numeric(o, start) > default_n)
    eq = sum(p for o, p in dist.items() if numeric(o, start) == default_n)
    dn = sum(p for o, p in dist.items() if numeric(o, start) < default_n)
    probs = {"rises": up, "stays": eq, "falls": dn}
    top = max(probs, key=probs.get)
    claim = top if all(v < NO_CLAIM_P for k, v in probs.items() if k != top) else None
    return claim, probs


def capacity(pred, mib_per_session, mem_idle_mib, floor_mib=1536, vcpu=96, frac=0.9):
    cps = [m["cores_per_session"] for r in pred["rungs"].values() for m in r["members"]]
    cps.sort()
    c = cps[len(cps) // 2]
    return {"cores_per_session_median": c, "n_cpu": frac * vcpu / c,
            "n_mem": (mem_idle_mib - floor_mib) / mib_per_session if mib_per_session else None}


def build(preds, fit, cal_commit, model_commit):
    cap_src = {"sbx": "e15-metal/default/sbx", "resident-inf": "e15-metal/default/resident-inf",
               "resident-300": "e15-metal/default/resident-300", "ship-300": "e17b/default/ship-300"}
    P, arms, n = [], {}, 0
    for arm in ("sbx", "resident-inf", "resident-300", "ship-300"):
        if arm not in preds:
            continue
        pred = preds[arm]
        dist = outcomes(pred)
        run, acc, mode = nmax_range(dist)
        fc = fit["capacity"][cap_src[arm]]
        cap = capacity(pred, fc["mib_per_session"], fc["mem_available_idle_mib"])
        top = max(numeric(o, START[arm]) for o in run)
        arms[arm] = {"dist": dist, "run": run, "mode": mode, "cap": cap, "limit_ms": pred["limit_ms"]}
        n += 1
        P.append({"id": f"{n}", "arm": arm, "kind": "n_max",
                  "claim": f"{arm} N_max at long is in [{label(run[0])}, {label(run[-1])}] (mode {label(mode)}).",
                  "range": [label(o) for o in run], "mass": round(acc, 4), "mode": label(mode),
                  "distribution": {label(o): round(p, 4) for o, p in sorted(dist.items(), key=lambda x: order_key(x[0]))},
                  "metric": f"runs/long/{arm}/ladder.json n_max (primary verdict, E15 §8; E16 §8 deciding-rung seeds)",
                  "falsifiedBy": "a measured n_max outside the range; scored in or out, and if out the signed number of ladder steps"})
        n += 1
        bind_claim = cap["n_cpu"] >= 2 * top and (cap["n_mem"] is None or cap["n_mem"] >= 2 * top)
        P.append({"id": f"{n}", "arm": arm, "kind": "binding",
                  "claim": (f"{arm}'s first failed rung at long fails condition 4 only (p95 excess above "
                            f"{pred['limit_ms']:.1f} ms), with no CPU, memory or disk binding."
                            if bind_claim else f"no binding claim for {arm}: N_cpu or N_mem is within 2x of the range"),
                  "n_cpu": round(cap["n_cpu"], 1), "n_mem": None if cap["n_mem"] is None else round(cap["n_mem"], 1),
                  "metric": f"the first failed rung's record.json conditions and binding (runs/long/{arm})",
                  "falsifiedBy": "a first failed rung failing any other condition, or with binding != none"})
    for a, b in RATIOS:
        if a in arms and b in arms:
            lo, hi = ratio_range(arms[a]["dist"], START[a], arms[b]["dist"], START[b])
            n += 1
            P.append({"id": f"{n}", "kind": "ratio", "arms": [a, b],
                      "claim": f"N_max({a}) / N_max({b}) at long is in [{lo:.4f}, {hi:.4f}].",
                      "range": [round(lo, 4), round(hi, 4)],
                      "metric": f"n_max of runs/long/{a}/ladder.json over runs/long/{b}/ladder.json",
                      "falsifiedBy": "a measured ratio outside the range"})
    for arm, st in arms.items():
        dn, src = DEFAULT_MEASURED[arm]
        claim, probs = movement(st["dist"], START[arm], dn)
        n += 1
        P.append({"id": f"{n}", "arm": arm, "kind": "movement",
                  "claim": (f"{arm}'s N_max {claim} from its default ({dn}, {src}) at long." if claim else
                            f"no movement claim for {arm} (another sign has P >= {NO_CLAIM_P})"),
                  "probabilities": {k: round(v, 4) for k, v in probs.items()}, "default_n_max": dn,
                  "metric": f"sign of runs/long/{arm}/ladder.json n_max - {dn}",
                  "falsifiedBy": "the opposite sign (or, for 'stays', any move)" if claim else None})
    n += 1
    P.append({"id": f"{n}", "kind": "per_rung_p95", "reported_not_voted": True,
              "claim": "Measured rungs' p95 excess against each arm's member band (p05..p95 of member p95s).",
              "bands": {arm: {str(k): [min(m["p95"] for m in v["members"]), max(m["p95"] for m in v["members"])]
                              for k, v in preds[arm]["rungs"].items()} for arm in arms}})
    e15 = [
        {"id": "E15-4", "kind": "e15_restated",
         "claim": "Longer gaps help SBX and resident 300 s, not resident ∞. At H = 7200 s, SBX's and resident 300 s's N_max rise; resident ∞ stays within one ladder step of its default.",
         "metric": "ladder.json n_max at the long point vs the default point, per arm",
         "falsifiedBy": "SBX or resident 300 s n_max at H=7200 not above its default n_max, or resident ∞ moving more than one ladder step",
         "source": "experiments/e15-session-density/predictions-metal.json id 4 (verbatim)",
         "note": "E24 (recorded before measurement): scored under E24's 3600 s warm-up (SPEC §4.1); defaults are E15 metal's measured 80, 128, 128."},
        {"id": "E15-5", "kind": "e15_restated",
         "claim": "Removing host-infrastructure sessions and chains moves both arms the same way. Neither point reverses the default result.",
         "source": "experiments/e15-session-density/predictions-metal.json id 5 (verbatim)",
         "note": "E24 runs long only (D1): not tested; reported as untested."},
    ]
    return {"experiment": "E24", "spec": "experiments/e24-density-model/SPEC.md", "section": "§10",
            "sealed": False, "point": "long", "warmup_s": 3600,
            "model": {"code": "analysis/density-model", "commit": model_commit, "params": fit["params"]},
            "calibration_commit": cal_commit,
            "rules": {"mass": MASS, "no_claim_p": NO_CLAIM_P, "start_rungs": START,
                      "below": "a failure at the start rung steps down the ladder until a rung holds (E16 §8)"},
            "predictions": P + e15}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--predict", action="append", required=True, help="ARM=predict.py output json")
    ap.add_argument("--fit", required=True)
    ap.add_argument("--calibration-commit", required=True)
    ap.add_argument("--model-commit", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    preds = {}
    for x in a.predict:
        arm, path = x.split("=", 1)
        preds[arm] = json.load(open(path))
    out = build(preds, json.load(open(a.fit)), a.calibration_commit, a.model_commit)
    json.dump(out, open(a.out, "w"), indent=1, ensure_ascii=False)
    print(os.path.abspath(a.out))


if __name__ == "__main__":
    main()
