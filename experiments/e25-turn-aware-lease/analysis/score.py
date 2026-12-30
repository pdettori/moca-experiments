#!/usr/bin/env python3
"""E25 scoring: sim.py's totals into the tables the decisions read (SPEC §5, §7). It decides nothing: each pick is
made at a wake budget the caller gives.

  weights      E15's per-user cap (no user above 15% of the sessions), as weights;
  pick         the policy with least memory within a wake budget (and optionally an added-wait cap per user gap);
  bootstrap    users resampled with replacement, the cap re-made and the pick re-made in each resample;
  rule         SPEC §8's criteria 1-3 and the bootstrap share at budget 2 (--verdict adds criterion 4);
  decision 3   SPEC §8 decision 3, with its bootstrap range re-picked per resample;
  transfer     the pick made on Claude's users, scored on Codex's, with an interval;
  fragility    per fixed timeout, the cold-start cost that breaks an added-wait cap, and memory per extra wake;
  matched      a hint policy against the fixed frontier interpolated at its own wake rate, with an interval;
  in budget    the best hint policy within a budget against the best fixed one, re-picked per resample and out of
               bag (bootstrap ranges);
  per user     each user's own best fixed timeout within a budget (unweighted).

Usage: python3 score.py RESULT.json [--budget 1,2,3,4,6] [--gap-cap-ms 100] [--boot 1000] [--drop-heavy 5]
                        [--no-subagents] [--provider claude|codex] [--out FILE.json]
       python3 score.py --verdict MAIN.json RULE-A.json H1800.json --out FILE.json   (score.py outputs)
"""

import argparse
import json

import sim

CAP = 0.15
FLAT_MIB = 150
FLAT_PENALTIES_MS = (300, 2000)


def weights(sessions_per_user, cap=CAP):
    """{user: weight} so that no user holds more than cap of the weighted sessions, the others at weight 1. With too
    few users for the cap (a resample's out-of-bag set can be), every user gets an equal share."""
    w = {u: 1.0 for u in sessions_per_user}
    if sessions_per_user and len(sessions_per_user) * cap <= 1:
        mean = sum(sessions_per_user.values()) / len(sessions_per_user)
        return {u: mean / n for u, n in sessions_per_user.items()}
    while True:
        total = sum(n * w[u] for u, n in sessions_per_user.items())
        over = [u for u, n in sessions_per_user.items() if n * w[u] > cap * total + 1e-9]
        if not over:
            return w
        capped = {u for u, n in sessions_per_user.items() if w[u] < 1.0} | set(over)
        free = sum(n for u, n in sessions_per_user.items() if u not in capped)
        share = cap * free / (1 - cap * len(capped))  # each capped user's weighted sessions
        for u in capped:
            w[u] = share / sessions_per_user[u]


def label(p):
    if not p["hints"]:
        return "fixed %ds" % p["idle"]
    parts = ["idle %ds" % p["idle"], "after %s" % p["after"]]
    if p["waiting"] is not None:
        parts.append("waiting %ss" % p["waiting"])
    return "hints " + ", ".join(parts)


def totals(doc, k, w, keep=None):
    """Policy k's weighted totals over the kept units."""
    out = dict.fromkeys(doc["metrics"], 0.0)
    for j, (user, prov, sub) in enumerate(doc["units"]):
        if keep and not keep(user, prov, sub):
            continue
        for m in out:
            out[m] += w.get(user, 1.0) * doc["metrics"][m][k][j]
    return out


def metrics(t):
    h = t["span_s"] / 3600 or float("nan")
    sched = t.get("wakes_sched", 0.0)
    wakes = t["wakes_user"] + t["wakes_within"] + sched
    ug = t["user_gaps"] or float("nan")
    out = dict(mib=t["mib_s"] / t["span_s"], flat_mib=FLAT_MIB * t["idle_s"] / t["span_s"], wakes_h=wakes / h,
               within_h=t["wakes_within"] / h, user_h=t["wakes_user"] / h, sched_h=sched / h,
               user_wake_rate=t["wakes_user"] / ug,
               added_ms_user_gap=t["pen_user_ms"] / ug, added_ms_h=t["pen_ms"] / h)
    for p in FLAT_PENALTIES_MS:
        out["added_ms_user_gap_at_%d" % p] = p * t["wakes_user"] / ug
    return out


def table(doc, w, keep=None):
    return [dict(policy=label(p), **metrics(totals(doc, k, w, keep))) for k, p in enumerate(doc["policies"])]


def frontier(rows):
    """The rows no other beats on both memory and wakes, by memory."""
    out, best = [], float("inf")
    for r in sorted(rows, key=lambda r: (r["mib"], r["wakes_h"])):
        if r["wakes_h"] < best - 1e-12:
            out.append(r)
            best = r["wakes_h"]
    return out


def pick(rows, budget, family, gap_cap_ms=None):
    """The row of the family ("fixed" or "hints") with least memory at wakes_h <= budget (and added wait per
    user gap <= gap_cap_ms); None if none qualifies."""
    ok = [r for r in rows if r["policy"].startswith(family) and r["wakes_h"] <= budget + 1e-12
          and (gap_cap_ms is None or r["added_ms_user_gap"] <= gap_cap_ms)]
    return min(ok, key=lambda r: r["mib"]) if ok else None


def hint_gain(rows):
    """For each idle timeout: [(hint policy, memory change %, wakes per session-hour change)] against the fixed one."""
    fixed = {r["policy"].split()[1]: r for r in rows if r["policy"].startswith("fixed")}
    out = {}
    for r in rows:
        if r["policy"].startswith("hints"):
            idle = r["policy"].split()[2].rstrip(",")
            f = fixed[idle]
            out.setdefault(idle, []).append(dict(policy=r["policy"], mem_pct=100 * (r["mib"] / f["mib"] - 1),
                                                 wakes_h_delta=r["wakes_h"] - f["wakes_h"]))
    return out


class Users:
    """The kept units' totals per user, for resampling users: only users with a kept unit, each user's totals
    unweighted, and counts (sessions per user) for the cap, re-applied to each resample; counts None: no cap."""

    def __init__(self, doc, keep=None, counts=None):
        import numpy as np
        self.labels = [label(p) for p in doc["policies"]]
        self.names = list(doc["metrics"])
        kept = [j for j, (u, pv, sub) in enumerate(doc["units"]) if keep is None or keep(u, pv, sub)]
        self.users = sorted({doc["units"][j][0] for j in kept})
        ix = {u: i for i, u in enumerate(self.users)}
        self.arr = np.zeros((len(self.users), len(self.labels), len(self.names)))
        for m, name in enumerate(self.names):
            vals = np.asarray(doc["metrics"][name])
            for j in kept:
                self.arr[ix[doc["units"][j][0]], :, m] += vals[:, j]
        self.counts = None if counts is None else [counts.get(u, 0) for u in self.users]
        self._mult = {}

    def mult(self, c):
        """Each user's multiplier for draws c: times drawn, by the cap's weight on this resample."""
        import numpy as np
        if self.counts is None:
            return np.asarray(c, dtype=float)
        key = np.asarray(c).tobytes()
        if key not in self._mult:
            w = weights({(i, k): self.counts[i] for i, n in enumerate(c) for k in range(int(n))})
            self._mult[key] = np.array([n * w[(i, 0)] if n else 0.0 for i, n in enumerate(c)])
        return self._mult[key]

    def tot(self, c):
        import numpy as np
        return np.tensordot(self.mult(c), self.arr, axes=1)

    def full(self):
        import numpy as np
        return self.tot(np.ones(len(self.users), dtype=int))

    def rows(self, tot, want=None):
        return _rows(self.labels, self.names, tot, want)

    def draws(self, n, seed):
        return resamples(len(self.users), n, seed)


def bootstrap(U, budgets, n=1000, seed=25, family="fixed", gap_cap_ms=None):
    """{budget: {policy: share of resamples picking it}}: users drawn with replacement, the pick re-made."""
    counts = {b: {} for b in budgets}
    for c in U.draws(n, seed):
        rows = U.rows(U.tot(c))
        for b in budgets:
            r = pick(rows, b, family, gap_cap_ms)
            key = r["policy"] if r else "none"
            counts[b][key] = counts[b].get(key, 0) + 1
    return {b: {k: v / n for k, v in sorted(c.items(), key=lambda kv: -kv[1])} for b, c in counts.items()}


def gain_interval(U, against, policy, n=1000, seed=25):
    """Memory change % of policy against the policy labelled against, and its 95% interval over users resampled
    with replacement."""
    import numpy as np
    i, j, mib = U.labels.index(against), U.labels.index(policy), U.names.index("mib_s")

    def change(tot):  # session time is the same under every policy, so memory totals compare directly
        return 100 * (tot[j, mib] / tot[i, mib] - 1)
    lo, hi = np.percentile([change(U.tot(c)) for c in U.draws(n, seed)], [2.5, 97.5])
    return dict(against=against, policy=policy, mem_pct=change(U.full()), ci95=[lo, hi])


def resamples(n_users, n, seed):
    """n bootstrap draws: how many times each user is drawn."""
    import numpy as np
    rng = np.random.default_rng(seed)
    for _ in range(n):
        yield np.bincount(rng.integers(0, n_users, n_users), minlength=n_users)


def fixed_at(rows, wakes, field="mib"):
    """field of the fixed frontier at a wake rate, interpolated between the two fixed timeouts that bracket it; None
    outside the fixed timeouts' range."""
    pts = sorted((r["wakes_h"], r[field]) for r in rows if r["policy"].startswith("fixed"))
    for (w0, m0), (w1, m1) in zip(pts, pts[1:]):
        if w0 <= wakes <= w1:
            return m0 if w1 == w0 else m0 + (m1 - m0) * (wakes - w0) / (w1 - w0)
    return None


def fixed_bracket(rows, wakes):
    """The two fixed timeouts whose wake rates bracket wakes, or None."""
    pts = sorted((r["wakes_h"], r["policy"]) for r in rows if r["policy"].startswith("fixed"))
    return next(([b, a] for (w0, a), (w1, b) in zip(pts, pts[1:]) if w0 <= wakes <= w1), None)


def _rows(labels, names, tot, want=None):
    return [dict(policy=labels[k], **metrics(dict(zip(names, tot[k]))))
            for k in range(len(labels)) if want is None or labels[k] in want]


def _ci(xs):
    import numpy as np
    xs = [x for x in xs if x is not None]
    return [float(v) for v in np.percentile(xs, [2.5, 97.5])] if xs else None


def matched_gain(U, policy, n=1000, seed=25):
    """policy's memory change % against the fixed frontier at its own wake rate, with a 95% interval; and its
    replies meeting a cold start (user_wake_rate) against the fixed frontier's there."""
    want = {l for l in U.labels if l.startswith("fixed")} | {policy}

    def change(tot):
        rows = U.rows(tot, want)
        r = next(x for x in rows if x["policy"] == policy)
        f = fixed_at(rows, r["wakes_h"])
        return None if f is None else 100 * (r["mib"] / f - 1), r, rows
    pt, r, rows = change(U.full())
    draws = [change(U.tot(c))[0] for c in U.draws(n, seed)]
    return dict(policy=policy, wakes_h=r["wakes_h"], mem_pct=pt, ci95=_ci(draws),
                bracket=fixed_bracket(rows, r["wakes_h"]), user_wake_rate=r["user_wake_rate"],
                fixed_user_wake_rate=fixed_at(rows, r["wakes_h"], "user_wake_rate"),
                within_h=r["within_h"], fixed_within_h=fixed_at(rows, r["wakes_h"], "within_h"))


def budget_gain(U, budgets, cap=None, n=1000, seed=25):
    """Per budget: the best hint policy within it against the best fixed one (memory change %): on all users,
    re-picked in each resample (bootstrap range, share at or below -10%), and out of bag (range, share whose hint
    pick stays within the budget on the users left out)."""
    import numpy as np

    def gain(rows_in, rows_out, b):
        f, h = pick(rows_in, b, "fixed", cap), pick(rows_in, b, "hints", cap)
        if not (f and h):
            return None, None
        fo = next(r for r in rows_out if r["policy"] == f["policy"])
        ho = next(r for r in rows_out if r["policy"] == h["policy"])
        return 100 * (ho["mib"] / fo["mib"] - 1), ho["wakes_h"] <= b + 1e-12
    full = U.rows(U.full())
    out = {b: dict(fixed=(pick(full, b, "fixed", cap) or {}).get("policy"),
                   hints=(pick(full, b, "hints", cap) or {}).get("policy"),
                   mem_pct=gain(full, full, b)[0], ins=[], oob=[], oob_ok=[]) for b in budgets}
    for c in U.draws(n, seed):
        ins = U.rows(U.tot(c))
        left = (c == 0).astype(int)
        oob = U.rows(U.tot(left)) if left.any() else None  # every user drawn: no out of bag
        for b in budgets:
            out[b]["ins"].append(gain(ins, ins, b)[0])
            g, ok = gain(ins, oob, b) if oob else (None, None)
            out[b]["oob"].append(g)
            out[b]["oob_ok"].append(ok)
    for b, d in out.items():
        ins = [x for x in d.pop("ins") if x is not None]
        oob, ok = d.pop("oob"), [x for x in d.pop("oob_ok") if x is not None]
        d.update(range95=_ci(ins), share_10pct=float(np.mean([x <= -10 for x in ins])) if ins else None,
                 oob_range95=_ci(oob), oob_within_budget=float(np.mean(ok)) if ok else None)
    return out


def decision3(U, default=300, budget=2.0, cap=None, n=1000, seed=25):
    """SPEC §8 decision 3: the hint policy with least memory at idle default within the budget (and cap), against
    fixed default: memory change % and MiB per session, wakes, the restart cost at which its added wait per user
    gap reaches the cap, and its bootstrap range re-picked in each resample (the saving's lower bound is the range's
    upper end)."""
    import numpy as np
    prefix, base = "hints idle %ds," % default, "fixed %ds" % default

    def best(rows):
        h = min((r for r in rows if r["policy"].startswith(prefix) and r["wakes_h"] <= budget + 1e-12
                 and (cap is None or r["added_ms_user_gap"] <= cap)), key=lambda r: r["mib"], default=None)
        f = next(r for r in rows if r["policy"] == base)
        return h, f, (None if h is None else 100 * (h["mib"] / f["mib"] - 1))
    h, f, pct = best(U.rows(U.full()))
    draws = [best(U.rows(U.tot(c)))[2] for c in U.draws(n, seed)]
    got = [x for x in draws if x is not None]
    rng = _ci(got)
    return dict(default_s=default, budget=budget, cap_ms=cap, fixed=base, hints=h and h["policy"], mem_pct=pct,
                mib=h and h["mib"] - f["mib"], fixed_mib=f["mib"], fixed_wakes_h=f["wakes_h"],
                hint_wakes_h=h and h["wakes_h"],
                breaks_cap_at_ms=(cap / h["user_wake_rate"] if h and cap and h["user_wake_rate"] else None),
                range95=rng, saving_lower_bound_pct=(-rng[1] if rng else None),
                clears_10pct=bool(rng and rng[1] <= -10), share_10pct=float(np.mean([x <= -10 for x in got]))
                if got else None, none_share=1 - len(got) / n)


def per_user_best(doc, budget, cap=None, keep=None):
    """{fixed timeout: number of users whose own sessions pick it within the budget} (each user unweighted)."""
    U = Users(doc, keep)
    out = {}
    for i in range(len(U.users)):
        if U.arr[i].sum() == 0:
            continue
        r = pick(U.rows(U.arr[i]), budget, "fixed", cap)
        k = r["policy"] if r else "none"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def transfer_interval(doc, budget, cap=None, n=1000, seed=25, keep=None, counts=None):
    """Claude's pick scored on Codex's users against Codex's own pick (memory change %), with a 95% interval: each
    provider's users resampled on their own, each capped over its own (counts: {provider: {user: sessions}}). A
    resample where both pick the same timeout costs exactly 0 (share_zero)."""
    import numpy as np
    by = {pv: Users(doc, lambda u, p, s, pv=pv: (keep is None or keep(u, p, s)) and p == pv,
                    None if counts is None else counts.get(pv, {})) for pv in ("claude", "codex")}

    def cost(tc, tx):
        cl, cx = by["claude"].rows(tc), by["codex"].rows(tx)
        theirs, mine = pick(cl, budget, "fixed", cap), pick(cx, budget, "fixed", cap)
        if not (theirs and mine):
            return None
        on = next(r for r in cx if r["policy"] == theirs["policy"])
        return 100 * (on["mib"] / mine["mib"] - 1)
    rng = np.random.default_rng(seed)
    nc, nx = len(by["claude"].users), len(by["codex"].users)
    draws = [cost(by["claude"].tot(np.bincount(rng.integers(0, nc, nc), minlength=nc)),
                  by["codex"].tot(np.bincount(rng.integers(0, nx, nx), minlength=nx))) for _ in range(n)]
    got = [x for x in draws if x is not None]
    return dict(budget=budget, users={"claude": nc, "codex": nx},
                mem_pct=cost(by["claude"].full(), by["codex"].full()), ci95=_ci(draws),
                share_zero=float(np.mean([x == 0 for x in got])) if got else None)


def rule(res, budget=2.0, base="fixed 300s"):
    """SPEC §8's criteria 1-3 and the bootstrap share of the pick, from one score."""
    T = res["picks"][budget]["fixed"]
    b = next(r for r in res["rows"] if r["policy"] == base)
    t_s = int(T["policy"].split()[1].rstrip("s"))
    return dict(pick=T["policy"], pick_s=t_s, at_least_120s=t_s >= 120, saving_pct=100 * (1 - T["mib"] / b["mib"]),
                saves_10pct=100 * (1 - T["mib"] / b["mib"]) >= 10,
                boot_share=(res["bootstrap"] or {}).get(budget, {}).get(T["policy"], 0.0))


def verdict(main, rule_a, h1800, budget=2.0, sweep=sim.SWEEP_S):
    """SPEC §8's decision rule on three scores (rule B at H = 7200 s, rule A, H = 1800 s)."""
    r = rule(main, budget)
    k = sweep.index(r["pick_s"])
    near = {"fixed %ds" % t for t in sweep[max(0, k - 1):k + 2]}
    picks = {"rule_a": rule_a["picks"][budget]["fixed"]["policy"], "h1800": h1800["picks"][budget]["fixed"]["policy"]}
    crit = {"1_pick": r["pick"], "2_at_least_120s": r["at_least_120s"], "3_saves_10pct": r["saves_10pct"],
            "4_boot_80pct": r["boot_share"] >= 0.8, "4_rule_a_h1800_near": all(p in near for p in picks.values())}
    change = r["pick"] != "fixed 300s" and all(v for k_, v in crit.items() if k_ != "1_pick")
    return dict(criteria=crit, saving_pct=r["saving_pct"], boot_share=r["boot_share"], other_picks=picks,
                failed=[k_ for k_, v in crit.items() if v is False], change_default=change,
                default=r["pick"] if change else "fixed 300s")


def fragility(rows, caps_ms=(100, 250, 500, 1000)):
    """Per fixed timeout: the cold-start cost at which each added-wait cap per user gap breaks, and the memory saved
    per extra wake against 300 s."""
    fixed = [r for r in rows if r["policy"].startswith("fixed")]
    base = next(r for r in fixed if r["policy"] == "fixed 300s")
    out = []
    for r in fixed:
        dw = r["wakes_h"] - base["wakes_h"]
        out.append(dict(policy=r["policy"], user_wake_rate=r["user_wake_rate"],
                        breaks_at_ms={c: (c / r["user_wake_rate"] if r["user_wake_rate"] else None) for c in caps_ms},
                        mib_saved_per_extra_wake_h=((base["mib"] - r["mib"]) / dw if dw > 1e-12 else None)))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("result", nargs="+")
    p.add_argument("--verdict", action="store_true", help="SPEC §8's rule on MAIN, RULE-A and H1800 scores")
    p.add_argument("--budget", default="1,2,3,4,6")
    p.add_argument("--gap-cap-ms", type=float, default=100.0, help="added wait per user gap; 0 for none (SPEC §8)")
    p.add_argument("--boot", type=int, default=1000)
    p.add_argument("--drop-heavy", type=int, default=0)
    p.add_argument("--no-subagents", action="store_true")
    p.add_argument("--provider", choices=("claude", "codex"))
    p.add_argument("--no-cap", action="store_true")
    p.add_argument("--out")
    a = p.parse_args(argv)
    if a.verdict:
        docs = []
        for path in a.result:
            with open(path) as f:
                docs.append(json.loads(f.read(), object_hook=_float_keys))
        text = json.dumps(verdict(*docs), indent=1)
        with open(a.out, "w") as f:
            f.write(text + "\n")
        print(text)
        return
    with open(a.result[0]) as f:
        doc = json.load(f)
    spu = doc["sessions_per_user"]
    heavy = set(sorted(spu, key=lambda u: -spu[u])[:a.drop_heavy])
    counted = doc["sessions_per_provider_user"].get(a.provider, {}) if a.provider else spu  # the cap within a provider
    counts = None if a.no_cap else {u: n for u, n in counted.items() if u not in heavy}
    w = {u: 1.0 for u in spu} if a.no_cap else weights(counts)

    def keep(user, prov, sub):
        return user not in heavy and not (a.no_subagents and sub) and (a.provider is None or prov == a.provider)

    budgets = [float(b) for b in a.budget.split(",")]
    cap = a.gap_cap_ms or None
    rows = table(doc, w, keep)
    U = Users(doc, keep, counts)
    both = a.provider is None  # the transfer and per-provider tables need both providers
    pv_counts = {pv: (None if a.no_cap else {u: n for u, n in c.items() if u not in heavy})
                 for pv, c in doc["sessions_per_provider_user"].items()}
    pv_w = {pv: {u: 1.0 for u in spu} if c is None else weights(c) for pv, c in pv_counts.items()}
    claude = table(doc, pv_w.get("claude", {}), lambda u, pv, s: keep(u, pv, s) and pv == "claude") if both else []
    codex = table(doc, pv_w.get("codex", {}), lambda u, pv, s: keep(u, pv, s) and pv == "codex") if both else []
    transfer = {}
    for b in budgets if both else ():
        mine, theirs = pick(codex, b, "fixed", cap), pick(claude, b, "fixed", cap)
        if mine and theirs:
            on_codex = next(r for r in codex if r["policy"] == theirs["policy"])
            transfer[b] = dict(claude_pick=theirs["policy"], codex_pick=mine["policy"],
                               codex_mem_pct=100 * (on_codex["mib"] / mine["mib"] - 1),
                               codex_wakes_h=on_codex["wakes_h"], codex_within_budget=on_codex["wakes_h"] <= b)
    ranked = sorted(counted.values(), reverse=True)
    res = dict(params=doc["params"], sessions=doc["sessions"], gap_cap_ms=cap, checks=doc.get("checks"),
               heaviest_share={k: sum(ranked[:k]) / sum(ranked) for k in (1, 5)},
               weights={u: round(v, 4) for u, v in w.items() if v < 1},
               dropped=sorted(heavy), rows=rows, frontier=frontier(rows),
               picks={b: {f: pick(rows, b, f, cap) for f in ("fixed", "hints")} for b in budgets},
               hint_gain=hint_gain(rows), fragility=fragility(rows), transfer=transfer,
               by_provider={pv: {b: {f: pick(t, b, f, cap) for f in ("fixed", "hints")} for b in budgets}
                            for pv, t in (("claude", claude), ("codex", codex)) if both},
               bootstrap=bootstrap(U, budgets, a.boot, gap_cap_ms=cap) if a.boot else None,
               hints_at_default=[gain_interval(U, "fixed 300s", "hints idle 300s, after %d" % s, a.boot)
                                 for s in (30, 60, 120)] if a.boot else None,
               matched=[matched_gain(U, "hints idle 300s, after %d" % s, a.boot)
                        for s in (30, 60, 120)] if a.boot else None,
               in_budget=budget_gain(U, budgets, cap, a.boot) if a.boot else None,
               decision3=decision3(U, 300, 2.0, cap, a.boot) if a.boot else None,
               per_user=per_user_best(doc, 2.0, cap, keep),
               transfer_ci=transfer_interval(doc, 2.0, cap, a.boot, keep=keep, counts=pv_counts) if a.boot and both else None)
    res["rule"] = rule(res) if 2.0 in budgets else None
    text = json.dumps(res, indent=1, default=str)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text + "\n")
    for b in budgets:
        pk = res["picks"][b]
        print("budget %g wakes/session-h: " % b + "; ".join(
            "%s → %s (%.0f MiB, %.2f wakes/h)" % (f, r["policy"], r["mib"], r["wakes_h"]) if r else f + " → none"
            for f, r in pk.items()))


def _float_keys(d):
    """JSON object keys that are budgets back to floats (picks, bootstrap)."""
    out = {}
    for k, v in d.items():
        try:
            out[float(k)] = v
        except ValueError:
            out[k] = v
    return out


if __name__ == "__main__":
    main()
