"""E26 SPEC §4: the session-cluster reading of condition 4, N* and equivalence. Pure functions, stdlib only.

A rung's long calls (E24's rule.long_calls_of: in-window, ok, planned >= 1 s) of its seeds are pooled and grouped as
E24's robustness reading (rule.group_slowdowns, classes with fewer than MIN_CLASS pooled long calls in "pooled"). The
bootstrap unit is the call's trace within its seed, a cluster (seed, trace): each draw resamples, per seed, that
seed's clusters with replacement to its cluster count, takes every long call of each drawn cluster in every group,
then pools the seeds. E24's call bootstrap (results_tables.robust_reading) is reported beside it as information.

Inputs: seed_calls {seed: [calls.jsonl dicts]}; baseline: E24's N = 1 baseline.json dict (rule.slowdown).
"""
import random

from _e24 import holds, results_tables, rule

MIN_CLASS = 100  # a class with fewer pooled long calls joins "pooled" (SPEC §4.1; E24 §11's ROBUST_MIN_CLASS)
DRAWS = 1000  # bootstrap draws
SEED = 1  # random.Random's seed
CI = (2.5, 97.5)  # the reading's 95% interval: these percentiles (holds.percentile, nearest rank) of the draws
EQ_CI = (5, 95)  # equivalence's 90% interval (two one-sided tests at 5%)
DELTA = 0.05  # equivalence margin on the difference of worst-group p95 (SPEC §4.2)
LIMIT = rule.TAIL_MAX  # 1.25
HOLD, FAIL, NOISE = results_tables.HOLD, results_tables.FAIL, results_tables.NOISE
EQUIVALENT, A_AHEAD, B_AHEAD, INCONCLUSIVE = "equivalent", "a_ahead", "b_ahead", "inconclusive"


def _long_calls(seed_calls):
    """[(seed, call)] of the long calls, seeds in sorted order, each seed's in calls.jsonl's order."""
    return [(s, c) for s in sorted(seed_calls) for c in rule.long_calls_of(seed_calls[s])]


def _traced(seed_calls):
    """True when every long call carries a trace."""
    return all(c.get("trace") is not None for _, c in _long_calls(seed_calls))


def cluster_groups(seed_calls, baseline):
    """{group: {(seed, trace): [slowdown, ...]}}: rule.group_slowdowns's groups (min_class MIN_CLASS) of the seeds'
    pooled long calls, each group's slowdowns split by cluster. ValueError when a long call has no trace."""
    pairs = []
    for s, c in _long_calls(seed_calls):
        if c.get("trace") is None:
            raise ValueError("seed %s: a long call has no trace" % s)
        pairs.append((c.get("class"), ((s, c["trace"]), rule.slowdown(c, baseline))))
    out = {}
    for g, members in rule.group_slowdowns(pairs, MIN_CLASS).items():
        by = out[g] = {}
        for key, v in members:
            by.setdefault(key, []).append(v)
    return out


def _p95s(groups):
    """{group: p95} over each group's values (a list, or a {cluster: list} dict pooled); empty groups omitted."""
    out = {}
    for g, vals in groups.items():
        if isinstance(vals, dict):
            vals = [v for k in sorted(vals) for v in vals[k]]
        if vals:
            out[g] = holds.percentile(vals, 95)
    return out


def worst_p95(groups):
    """(group, p95) of the worst group (ties: the first in E24's _group_order); groups as cluster_groups's or
    _draw's. None when no group has a value."""
    p = _p95s(groups)
    if not p:
        return None
    g = max(results_tables._group_order(p), key=lambda k: p[k])
    return g, p[g]


def _clusters_by_seed(groups):
    """{seed: [(seed, trace), ...] sorted}: every cluster of any group, by its seed."""
    out = {}
    for key in sorted({k for by in groups.values() for k in by}):
        out.setdefault(key[0], []).append(key)
    return out


def _draw(groups, rng, by_seed=None):
    """One bootstrap draw: {group: [slowdown, ...]} from each seed's clusters resampled with replacement to that
    seed's cluster count (seeds in sorted order), every drawn cluster's calls in every group, the seeds pooled."""
    by_seed = _clusters_by_seed(groups) if by_seed is None else by_seed
    drawn = [k for s in sorted(by_seed) for k in rng.choices(by_seed[s], k=len(by_seed[s]))]
    return {g: [v for k in drawn for v in by.get(k, ())] for g, by in groups.items()}


def _draw_worst(groups, rng, by_seed):
    return worst_p95(_draw(groups, rng, by_seed))[1]


def _worst_draws(groups, rng, draws=DRAWS):
    by_seed = _clusters_by_seed(groups)
    return [_draw_worst(groups, rng, by_seed) for _ in range(draws)]


def has_interval(groups):
    """True when the worst group's draws can vary: at least one seed has >= 2 clusters with calls in the worst group
    (a seed's single cluster is redrawn every time, so with none the bootstrap repeats the point)."""
    by = groups[worst_p95(groups)[0]]
    per_seed = {}
    for seed, _ in by:
        per_seed[seed] = per_seed.get(seed, 0) + 1
    return any(k >= 2 for k in per_seed.values())


def _readable(seed_calls, baseline):
    """cluster_groups, or None when a long call has no trace or there is no long call."""
    if not _traced(seed_calls):
        return None
    groups = cluster_groups(seed_calls, baseline)
    return groups or None


def cluster_reading(seed_calls, baseline):
    """SPEC §4.1's condition 4 on a rung's seeds pooled: {"group", "p95", "lo", "hi", "reading", "clusters", "calls",
    "call_lo", "call_hi"}. group/p95: the worst group; lo/hi: the session-cluster bootstrap's CI over DRAWS draws from
    random.Random(SEED), read by results_tables.robust_verdict; clusters/calls: the (seed, trace) clusters and long
    calls over all groups; call_lo/call_hi: E24's call bootstrap (results_tables.robust_reading), information.
    When no seed has >= 2 clusters in the worst group (has_interval) no interval can be formed: lo and hi are None,
    the reading within noise.
    None (unread) when there is no long call or a long call has no trace (old records)."""
    groups = _readable(seed_calls, baseline)
    if groups is None:
        return None
    group, p95 = worst_p95(groups)
    if not has_interval(groups):
        lo = hi = None
        reading = NOISE
    else:
        stats = _worst_draws(groups, random.Random(SEED))
        lo, hi = holds.percentile(stats, CI[0]), holds.percentile(stats, CI[1])
        reading = results_tables.robust_verdict(lo, hi)
    call = results_tables.robust_reading([(c.get("class"), rule.slowdown(c, baseline))
                                          for _, c in _long_calls(seed_calls)], MIN_CLASS)
    return {"group": group, "p95": p95, "lo": lo, "hi": hi, "reading": reading,
            "clusters": sum(len(v) for v in _clusters_by_seed(groups).values()),
            "calls": sum(len(v) for by in groups.values() for v in by.values()),
            "call_lo": call["lo"], "call_hi": call["hi"]}


def n_star(points, limit=LIMIT):
    """{"n", "censored"}: the N where the worst p95 first crosses limit upward, linear in N between the two rungs
    that bracket it (points [(N, worst p95)], sorted here by N). Not extrapolated: censored "<" with n None when the
    first rung is already above limit, ">=" when no rung is."""
    pts = sorted(points)
    if not pts:
        return {"n": None, "censored": None}
    if pts[0][1] > limit:
        return {"n": None, "censored": "<"}
    for (n1, p1), (n2, p2) in zip(pts, pts[1:]):
        if p1 <= limit < p2:
            return {"n": n1 + (limit - p1) / (p2 - p1) * (n2 - n1), "censored": None}
    return {"n": None, "censored": ">="}


def n_star_interval(rungs):
    """N* with its session-cluster bootstrap CI. rungs: {N: (seed_calls, baseline)}. {"n", "lo", "hi", "censored"}:
    n and censored are n_star's on the rungs' worst p95; per draw d, each rung's d-th draw from its own stream
    random.Random(SEED + N) gives that draw's points and N*. A censored draw counts at the ladder end (the lowest N
    for "<", the top for ">="); censored is the point's, else the side of the censored draws when more than 2.5% of
    draws are censored (the larger side if both). All None when a rung is unread (cluster_reading's None); lo and hi
    None when a rung has no interval (has_interval: its draws would repeat its point)."""
    unread = {"n": None, "lo": None, "hi": None, "censored": None}
    ns = sorted(rungs)
    if not ns:
        return unread
    groups = {}
    for n in ns:
        groups[n] = _readable(*rungs[n])
        if groups[n] is None:
            return unread
    point = n_star([(n, worst_p95(groups[n])[1]) for n in ns])
    if not all(has_interval(groups[n]) for n in ns):
        return {"n": point["n"], "lo": None, "hi": None, "censored": point["censored"]}
    draws = {n: _worst_draws(groups[n], random.Random(SEED + n)) for n in ns}
    stars, below, above = [], 0, 0
    for d in range(DRAWS):
        x = n_star([(n, draws[n][d]) for n in ns])
        if x["censored"] == "<":
            below += 1
            stars.append(ns[0])
        elif x["censored"] == ">=":
            above += 1
            stars.append(ns[-1])
        else:
            stars.append(x["n"])
    censored = point["censored"]
    if censored is None and max(below, above) > CI[0] / 100.0 * DRAWS:
        censored = "<" if below > above else ">="
    return {"n": point["n"], "lo": holds.percentile(stars, CI[0]), "hi": holds.percentile(stars, CI[1]),
            "censored": censored}


def equivalence(a, b):
    """SPEC §4.2: arms a and b (each (seed_calls, baseline)) at one rung. {"diff", "lo", "hi", "reading"}: diff is
    a's worst p95 minus b's; lo/hi the EQ_CI percentiles over DRAWS draws of the difference of the two resampled worst
    p95s (one random.Random(SEED), each draw a's then b's). equivalent when -DELTA <= lo and hi <= DELTA; a_ahead
    (a's p95 lower) when hi < -DELTA; b_ahead when lo > DELTA; else inconclusive. All None when an arm is unread; lo and hi None and the reading inconclusive when an arm has no
    interval (has_interval)."""
    ga, gb = _readable(*a), _readable(*b)
    if ga is None or gb is None:
        return {"diff": None, "lo": None, "hi": None, "reading": None}
    if not (has_interval(ga) and has_interval(gb)):
        return {"diff": worst_p95(ga)[1] - worst_p95(gb)[1], "lo": None, "hi": None, "reading": INCONCLUSIVE}
    rng = random.Random(SEED)
    sa, sb = _clusters_by_seed(ga), _clusters_by_seed(gb)
    diffs = [_draw_worst(ga, rng, sa) - _draw_worst(gb, rng, sb) for _ in range(DRAWS)]
    lo, hi = holds.percentile(diffs, EQ_CI[0]), holds.percentile(diffs, EQ_CI[1])
    if -DELTA <= lo and hi <= DELTA:
        reading = EQUIVALENT
    elif hi < -DELTA:
        reading = A_AHEAD
    elif lo > DELTA:
        reading = B_AHEAD
    else:
        reading = INCONCLUSIVE
    return {"diff": worst_p95(ga)[1] - worst_p95(gb)[1], "lo": lo, "hi": hi, "reading": reading}
