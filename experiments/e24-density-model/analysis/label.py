"""E24's "what ran out" label for a failed rung (SPEC §4.2). Pure functions, stdlib only.

The first failed rung of each cell gets one label, in order: memory_host, memory_budget, cpu, none. Only window
samples (warmup_s <= t <= warmup_s + window_s) count. A missing sample value is skipped, never read as 0.
"""
import importlib.util
import math
import os

_HOLDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "e15-session-density", "analysis",
                      "holds.py")
_spec = importlib.util.spec_from_file_location("e15_holds", _HOLDS)
holds = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(holds)

DEFAULT_FLOOR_MB = 1536  # E15's host-floor default, used when params carry no floor_mb
NEAR_FLOOR_MB = 2048  # memory (host): MemAvailable at or below floor + this at any window sample
CORE_OCC_MIN = 0.80  # cpu: mean physical-core occupancy (lower bound), inclusive
PSI_CPU_P95_MIN = 1.0  # cpu: p95 of CPU PSI some avg10, inclusive
HOST_REFUSALS = ("host-memory", "oom", "oom_kill")  # refusals that name the host's memory
BUDGET_REFUSAL = "memory-budget"


def _window(samples, params):
    lo = params["warmup_s"]
    hi = lo + params["window_s"]
    return [s for s in samples if s.get("t") is not None and lo <= s["t"] <= hi]


def _values(samples, key):
    return [s[key] for s in samples if s.get(key) is not None]


def _mean(values):
    return None if not values else math.fsum(values) / len(values)


def _positive(x):
    return x is not None and x > 0


def _memory_host(record, floor_mb, window):
    refusals = record.get("refusals_by_reason") or {}
    if any(_positive(refusals.get(k)) for k in HOST_REFUSALS):
        return True
    if record.get("memory_abort"):
        return True
    events = record.get("memory_events_window") or {}
    if _positive(events.get("max")) or _positive(events.get("oom_kill")):
        return True
    threshold_kb = (floor_mb + NEAR_FLOOR_MB) * 1024
    return any(kb <= threshold_kb for kb in _values(window, "mem_available_kb"))


def label(record, params, samples):
    """The rung's label and the evidence behind it. record: E15's record.json dict; params: params.json dict;
    samples: samples.jsonl dicts. Each evidence value is None when the window has no data for it."""
    window = _window(samples, params)
    floor_mb = params.get("floor_mb", DEFAULT_FLOOR_MB)

    mem_kb = _values(window, "mem_available_kb")
    occ_lo = _values(window, "core_occ_lo")
    psi = _values(window, "psi_cpu_some_avg10")
    occ_lo_mean = _mean(occ_lo)
    psi_p95 = holds.percentile(psi, 95)

    if _memory_host(record, floor_mb, window):
        lab = "memory_host"
    elif _positive((record.get("refusals_by_reason") or {}).get(BUDGET_REFUSAL)):
        lab = "memory_budget"
    elif (occ_lo_mean is not None and occ_lo_mean >= CORE_OCC_MIN) or (
            psi_p95 is not None and psi_p95 >= PSI_CPU_P95_MIN):
        lab = "cpu"
    else:
        lab = "none"

    return {
        "label": lab,
        "evidence": {
            "min_mem_available_mib": min(mem_kb) / 1024 if mem_kb else None,
            "core_occ_lo_mean": occ_lo_mean,
            "core_occ_hi_mean": _mean(_values(window, "core_occ_hi")),
            "psi_cpu_p95": psi_p95,
            "host_cpu_mean": _mean(_values(window, "host_cpu_busy_pct")),
            "refusals_by_reason": record.get("refusals_by_reason"),
        },
    }
