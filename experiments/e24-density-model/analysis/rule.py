"""E24's "holds N" rule (SPEC §4.1). Pure functions, stdlib only.

Conditions 1-3 (no failures, no refusals, pace) are E15's, read from the rung's record.json. Condition 4 is a tail
slowdown limit for calls planned at >= 1 s, judged per class with enough calls and over the pooled rest; condition 5 is
an added-latency limit for sub-second calls. E15's condition 4 is echoed for continuity, not judged.
"""
from _e15 import holds

TAIL_MAX = 1.25  # condition 4: p95 slowdown of long calls, inclusive
LONG_MS = 1000  # a call planned at >= this is long; below it, short
MIN_CLASS_LONG = 20  # a class with fewer long calls joins the pooled group
SHORT_ADDED_MAX_MS = 250  # condition 5: p95 of short calls' added latency minus m_class, inclusive

RULES = ("no_failures", "no_refusals", "pace", "tail_slowdown", "short_added")


def _m_class(call, baseline):
    """The class's N=1 median added latency, else the global median."""
    m = baseline.get("class_medians", {}).get(call.get("class"))
    return baseline["global_median_ms"] if m is None else m


def slowdown(call, baseline):
    """observed / (planned - tail + m_class)."""
    return call["observed_ms"] / float(call["planned_dur_ms"] - call.get("tail_ms", 0) + _m_class(call, baseline))


def long_calls_of(calls):
    """Condition 4's calls: the window's ok calls planned at >= LONG_MS."""
    return [c for c in holds.window_ok_calls(calls) if c["planned_dur_ms"] >= LONG_MS]


def group_slowdowns(pairs, min_class=MIN_CLASS_LONG):
    """{class or "pooled": [slowdown, ...]} from (class, slowdown) pairs, each list in the pairs' order: classes with
    >= min_class calls alone, in the order first seen, the rest pooled last (omitted when empty)."""
    by = {}
    for cls, v in pairs:
        by.setdefault(cls, []).append(v)
    groups, pooled = {}, []
    for cls, vals in by.items():
        if len(vals) >= min_class:
            groups[cls] = vals
        else:
            pooled.extend(vals)
    if pooled:
        groups["pooled"] = pooled
    return groups


def tail_groups(long_calls, baseline):
    """{class or "pooled": {"n", "p95"}} of slowdown: classes with >= MIN_CLASS_LONG calls alone, the rest pooled
    (the pool is judged whatever its size, and omitted when empty)."""
    groups = group_slowdowns((c.get("class"), slowdown(c, baseline)) for c in long_calls)
    return {k: {"n": len(v), "p95": holds.percentile(v, 95)} for k, v in groups.items()}


def judge_rule(record, calls, baseline):
    """Judge one rung. record: E15's record.json dict; calls: calls.jsonl dicts; baseline: baseline.json dict.
    A rule with no calls to judge is None and listed in "unjudged"; holds is the AND of the others, and False when
    the record carries a reason (empty_window, corpus_join_miss)."""
    ok = holds.window_ok_calls(calls)
    long_calls = long_calls_of(calls)
    short = [holds.added_ms(c) - _m_class(c, baseline) for c in ok if c["planned_dur_ms"] < LONG_MS]

    tail = tail_groups(long_calls, baseline)
    worst = max((g["p95"] for g in tail.values()), default=None)
    short_p95 = holds.percentile(short, 95)

    cond = record["conditions"]
    rules = {"no_failures": cond["no_failures"], "no_refusals": cond["no_refusals"], "pace": cond["pace"],
             "tail_slowdown": None if worst is None else worst <= TAIL_MAX,
             "short_added": None if short_p95 is None else short_p95 <= SHORT_ADDED_MAX_MS}
    unjudged = [r for r in RULES if rules[r] is None]
    out = {
        "holds": all(v for v in rules.values() if v is not None) and "reason" not in record,
        "rules": rules,
        "tail": tail,
        "short": {"n": len(short), "p95_ms": short_p95},
        "worst_tail_p95": worst,
        "unjudged": unjudged,
        "e15_condition4": {"p95_excess_ms": record.get("p95_excess_ms"), "limit_ms": record.get("excess_limit_ms"),
                           "pass": cond.get("added_latency")},
    }
    if "reason" in record:
        out["reason"] = record["reason"]
    return out
