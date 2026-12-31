"""M's prediction: N* (the N at which the predicted worst-group p95 slowdown crosses 1.25) per cell and arm, from
planned inputs only (E26 SPEC §7). Stdlib only.

    python3 predict.py [--params fit-params.json] [--out predictions-M.json]

predict(params, point, arm, ladder, host) chains fit.py's three parts on planned.py's per-session busy cores and
calls/s at the point:
    active(N) = min(cores, a x busy(N) + b x calls(N))
    f(N)      = f1 - c x active(N) - d x calls(N)          (shipped clocks; a pinned host has no clock term)
    p95(N)    = f(1) / f(N) x (1 + g0 + s x max(0, active(N) / cores - knee))
N* is found by bisection between the ladder's ends. With no crossing inside them it is censored (">=top" or
"<bottom"), never extrapolated. For a host with mem_total_mib, N_mem = (MemTotal - reserve - floor - standby) /
memory per session (sbx: no standby term, its measured figure already includes the standbys) (E24 SPEC §10.2, with E24's measured memory per session, MEM_PER_SESSION below). The range is
the rung at or below min(N*, N_mem) and the next; the label is memory_host when N_mem comes first, else cpu when the
predicted core occupancy at the first failing rung is at least 0.80 (E24's cpu label), else none; None when no rung
on the ladder is predicted to fail.

predict never takes or reads a measured column: its inputs are the fitted coefficients, the point, the arm, the
ladder, the host and the planned-input cache (and the sealed E24 constants in resource-params.json).
"""
import argparse
import hashlib
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import planned as PL  # noqa: E402

rung_range = PL._resource().rung_range  # analysis/density-model/resource.py's: [rung <= n, next], below flag

LIMIT = 1.25  # E26 SPEC §4.1, the tail limit
CPU_LABEL_OCC = 0.80  # E24 analysis/label.py CORE_OCC_MIN
OUT = os.path.join(HERE, "predictions-M.json")
PARAMS = os.path.join(HERE, "fit-params.json")

# E24's measured VM memory per session (MiB; summed session-VM memory / N, window median), from
# experiments/e24-density-model/results/RESULTS.md, column "VM MiB per session", every row with a valid VM mapping
# (sbx: the summed figure, standbys included). By base point: default = cells A, B and A'; lowduty = cell C.
MEM_ROWS = {
    "default": {"e24-resident": [91.8, 94.0, 99.1, 97.2, 107, 104, 93.5, 95.3, 98.2, 90.5, 111, 95.8, 88.2,
                                 90.6, 89.9, 90.0, 85.0, 96.4, 87.4, 89.5],
                "e24-sbx": [23.0, 22.3, 21.1, 23.5, 21.0, 22.5, 20.3, 23.3, 19.8, 20.4, 19.9, 18.4, 19.9, 18.7,
                            21.1],
                "e24-lease": [65.2, 61.7, 64.9, 61.1, 62.4, 61.7, 62.3, 60.1, 55.5, 61.4]},
    "lowduty": {"e24-resident": [106, 106], "e24-sbx": [19.8, 19.4, 20.5, 21.1], "e24-lease": [38.7, 41.1]},
}
MEM_PER_SESSION = {p: {a: statistics.median(v) for a, v in arms.items()} for p, arms in MEM_ROWS.items()}
STANDBY_INCLUDED = {"e24-sbx"}  # its per-session figure is the summed VM memory, standbys in it: not subtracted again
BASE_POINT = {"default": "default", "pin2700": "default", "lowduty": "lowduty", "lowduty-pin2700": "lowduty"}

# E26 SPEC §6's warm-ups, when the host gives none: 1200 s at the default points (A, H, X1), 3600 s at the low- and
# mid-duty points, 7200 s for every resident rung there (C', D).
LONG_POINTS = ("lowduty", "lowduty-pin2700", "midduty")


class NotSealed(ValueError):
    """An extension (SPEC §7) that is sealed before its own part, not part of M's minimum."""


def warmup_of(point, arm, host):
    if host.get("warmup_s") is not None:
        return float(host["warmup_s"])
    if point in LONG_POINTS:
        return 7200.0 if PL.arm_name(arm) == "e24-resident" else 3600.0
    return 1200.0


def _resource_params():
    with open(PL.RESOURCE_PARAMS) as f:
        return json.load(f)


def planned_rate(point, arm, host, cache, life_core_s=None):
    """Per-session planned busy cores and calls/s, the mean over the host's seeds (default 1, 2, 3)."""
    if life_core_s is None:
        life_core_s = _resource_params()["life_core_s"]
    w = warmup_of(point, arm, host)
    per = [PL.planned(cache, point, 1, s, w, arm, life_core_s) for s in host.get("seeds", (1, 2, 3))]
    how = sorted({h for p in per for h in p["how"]})
    return {"busy": math.fsum(p["busy"] for p in per) / len(per),
            "calls_s": math.fsum(p["calls_s"] for p in per) / len(per), "how": how, "warmup_s": w}


def state(params, n, rate, host):
    """The model's chain at N sessions: active cores, occupancy, busy clock, clock ratio, sharing excess, p95."""
    cores = host.get("cores", params["cores"])
    o, c, s = params["occupancy"], params["clock"], params["sharing"]

    def active(k):
        return min(float(cores), o["a"] * k * rate["busy"] + o["b"] * k * rate["calls_s"])

    def mhz(k):
        return c["f1"] - c["c"] * active(k) - c["d"] * k * rate["calls_s"]

    act = active(n)
    if host.get("pin_mhz"):
        f, ratio = float(host["pin_mhz"]), 1.0
    else:
        f = mhz(n)
        ratio = mhz(1) / f
    occ = act / cores
    g = s["g0"] + s["s"] * max(0.0, occ - s["knee"])
    return {"n": n, "active": act, "occ": occ, "mhz": f, "ratio": ratio, "g": g, "p95": ratio * (1.0 + g)}


def clock_ratio(params, n, rate, host):
    return state(params, n, rate, host)["ratio"]


def p95_at(params, n, rate, host):
    return state(params, n, rate, host)["p95"]


def n_mem(point, arm, host, mem_per_session=None, rp=None):
    arm = PL.arm_name(arm)
    table = MEM_PER_SESSION if mem_per_session is None else mem_per_session
    base = BASE_POINT.get(point, point)
    m = table.get(base, {}).get(arm)
    if m is None or host.get("mem_total_mib") is None:
        return None
    rp = rp or _resource_params()
    free = host["mem_total_mib"] - rp["reserve_mib"] - rp["floor_mib"]
    if arm not in STANDBY_INCLUDED:
        free -= rp["standby_depth"] * rp["standby_mib"]
    return free / m


def predict(params, point, arm, ladder, host, *, planned=None, mem_per_session=None):
    if host.get("smt") is False and host.get("smt_off") is not True:
        raise NotSealed("SMT off (X1): the sharing term at 48 logical CPUs is the X1off extension, sealed before X1: "
                        "pass the host flag smt_off=True (SMT_OFF_FORM)")
    if host.get("smt_off") is True:
        if host.get("smt") is not False or not host.get("pin_mhz") or host.get("cores", params["cores"]) != 48:
            raise ValueError("the X1off extension is defined for SMT off (smt=False) at a pin, on 48 logical CPUs")
    ladder = sorted(int(r) for r in ladder)
    cache = PL.load() if planned is None else planned
    rp = _resource_params()
    rate = planned_rate(point, arm, host, cache, rp["life_core_s"])
    lo, top = ladder[0], ladder[-1]

    def excess(k):
        return p95_at(params, k, rate, host) - LIMIT

    n_star, censored = None, None
    if excess(lo) >= 0:
        censored = f"<{lo}"
    elif excess(top) < 0:
        censored = f">={top}"
    else:
        a, b = float(lo), float(top)
        while b - a > 1e-9 * b:
            m = (a + b) / 2.0
            if excess(m) < 0:
                a = m
            else:
                b = m
        n_star = (a + b) / 2.0
    nm = n_mem(point, arm, host, mem_per_session, rp)
    tail = n_star if n_star is not None else (math.inf if censored.startswith(">=") else None)
    memory_first = nm is not None and tail is not None and nm < tail and nm <= top
    below = False
    if memory_first:
        rng, below = rung_range(nm, ladder)
        n_max, label = nm, "memory_host"
    elif censored and censored.startswith(">="):
        rng, n_max, label = [top, top], None, None
    else:
        if censored:
            rng, below, n_max = [lo, ladder[1] if len(ladder) > 1 else lo], True, None
        else:
            rng, below = rung_range(n_star, ladder)
            n_max = n_star
        first_fail = rng[1] if not below else rng[0]
        label = "cpu" if state(params, first_fail, rate, host)["occ"] >= CPU_LABEL_OCC else "none"
    return {"point": point, "arm": PL.arm_name(arm), "n_star": n_star, "censored": censored, "n_mem": nm,
            "n_max": n_max, "range": rng, "below_ladder": below, "label": label,
            "planned": {"busy_per_session": rate["busy"], "calls_s_per_session": rate["calls_s"],
                        "warmup_s": rate["warmup_s"], "how": rate["how"]},
            "curve": [state(params, r, rate, host) for r in ladder]}


# The cells M predicts (SPEC §6, §7). Hosts: E24's measured MemTotal (predictions.json model inputs).
MEM_FULL, MEM_CAPPED = 386535.0, 190983.75
FULL = {"cores": 48, "mem_total_mib": MEM_FULL, "pin_mhz": None, "smt": True}
CAPPED = dict(FULL, mem_total_mib=MEM_CAPPED)
LAD_AB = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]
LAD_C = [512, 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072]
E26_CELLS = {
    "Cp": {"point": "lowduty-pin2700", "host": dict(CAPPED, pin_mhz=2700), "arms": ["resident-inf", "sbx", "lease"],
           "ladder": [768, 1024, 1280, 1536, 1792, 2048, 2560, 3072], "scored": True},
    "D": {"point": "midduty", "host": CAPPED, "arms": ["resident-inf", "sbx", "lease"],
          "ladder": [256, 320, 384, 448, 512, 640, 768, 1024], "scored": True},
    "H": {"point": "default", "host": FULL, "arms": ["host"],
          "ladder": [128, 160, 192, 224, 256, 288, 320, 384, 448, 512], "scored": True,
          "note": "the host arm as M's minimum: no lifecycle CPU; its extension is sealed before H"},
}
E24_CELLS = {  # in-sample, information only
    "A": {"point": "default", "host": FULL, "arms": ["e24-resident", "e24-sbx", "e24-lease"], "ladder": LAD_AB},
    "B": {"point": "default", "host": CAPPED, "arms": ["e24-resident"], "ladder": LAD_AB},
    "C": {"point": "lowduty", "host": CAPPED, "arms": ["e24-resident", "e24-sbx", "e24-lease"], "ladder": LAD_C},
    "Ap": {"point": "pin2700", "host": dict(FULL, pin_mhz=2700), "arms": ["e24-resident", "e24-sbx", "e24-lease"],
           "ladder": LAD_AB},
}
PENDING = {"X1-smt-off": "extension (the sharing term at 48 logical CPUs), sealed before X1",
           "E28": "extension (E28's platform inputs), sealed before E28's first rung"}


# Minor 5 of the final review: the base file's H cell is the H extension's starting point, not what H is scored on
H_ROLE = ("the H extension's starting point (ruling R26): H is scored from M.extensions.H, its own file sealed at "
          "full_sealed, not from this cell")


# The extensions (SPEC §7: "each sealed before its part"; ruling R26: each its own file and sha256 under
# predictions.json's M.extensions). predict.py writes them beside the base file, which they leave unchanged.
EXT_FILES = {"H": os.path.join(HERE, "extension-H.json"), "X1off": os.path.join(HERE, "extension-X1off.json")}
H_FORM = ("the host arm (SPEC §5, §7): no lifecycle CPU (planned.py: none for resident and host, so its planned busy "
          "cores are the work share alone) and guest overhead zero (no term adds one); otherwise M's shipped-clock "
          "form unchanged, on cell A's conditions (full host, shipped clocks, point default, warm-up 1200 s)")
SMT_OFF_FORM = ("SMT off (X1, SPEC §6.3, §7: the sharing term at 48 logical CPUs). With SMT off there are 48 logical "
                "CPUs, one per core, so no two commands share a core. M's chain is kept as fitted: active = the "
                "occupancy term's a x busy + b x calls (in single-thread cores, capped at 48), occupancy = active / "
                "48 over the 48 single-thread cores, the clock ratio 1 at the pin, and the sharing term fitted on "
                "A' (g0, s, knee) unchanged: p95 = 1 + g0 + s x max(0, occupancy - knee). The host flag is "
                "smt_off=True, with smt=False, a pin and 48 cores")
SMT_OFF_HYPOTHESIS = ("This extension encodes the hypothesis X1 tests. It carries A''s sharing term to SMT off "
                      "unchanged, as a function of core occupancy alone, so it predicts the same tail with or without "
                      "a sibling thread: at a given N it equals M's SMT-on prediction at the pin. Under the "
                      "hyper-thread explanation (SPEC §6.3) the measured SMT-off tail at 448 falls below it, by more "
                      "than the SMT-on interval's half-width (X1a); if it does not, and LLC misses and DRAM reads are "
                      "within 10% between settings, the explanation is falsified")
X1OFF_CELL = {"point": "pin2700", "chain_point": "pin2700-smtoff",
              "host": dict(FULL, pin_mhz=2700, smt=False, smt_off=True), "arms": ["resident-inf"],
              "ladder": [384, 448, 512]}


def x1off_cell(params, cache):
    """M's X1off extension cell: per arm the predicted worst-group p95 at X1's SMT-off rungs, and N* between them."""
    c = X1OFF_CELL
    out = {}
    for arm in c["arms"]:
        p = predict(params, c["point"], arm, c["ladder"], c["host"], planned=cache)
        out[arm] = dict(_brief(p), rungs={str(s["n"]): {"p95": s["p95"], "occ": s["occ"], "active": s["active"],
                                                         "ratio": s["ratio"]} for s in p["curve"]})
    return out


def extensions(params, cache, base_path):
    """{"H": the H extension, "X1off": the X1off extension}: each names the base file and its sha256."""
    with open(base_path, "rb") as f:
        base = {"file": os.path.basename(base_path), "sha256": hashlib.sha256(f.read()).hexdigest()}
    common = {"experiment": "E26", "spec": "experiments/e26-clock-cells/SPEC.md §7", "model": "M", "base": base,
              "params": {k: params[k] for k in ("form", "cores", "occupancy", "clock", "sharing")}, "limit": LIMIT}
    h = run_cells(params, {"H": E26_CELLS["H"]}, cache)
    x1 = {"point": X1OFF_CELL["point"], "chain_point": X1OFF_CELL["chain_point"], "host": X1OFF_CELL["host"],
          "ladder": X1OFF_CELL["ladder"]}
    return {"H": dict(common, extension="H", form=H_FORM, cell={"point": E26_CELLS["H"]["point"],
                                                                "host": E26_CELLS["H"]["host"],
                                                                "ladder": E26_CELLS["H"]["ladder"]}, cells=h),
            "X1off": dict(common, extension="X1off", form=SMT_OFF_FORM, hypothesis=SMT_OFF_HYPOTHESIS, cell=x1,
                          cells={"X1off": x1off_cell(params, cache)})}


def _brief(p):
    return {k: p[k] for k in ("n_star", "censored", "n_mem", "n_max", "range", "below_ladder", "label")} | {
        "planned_how": p["planned"]["how"]}


def run_cells(params, cells, cache):
    out = {}
    for name, c in cells.items():
        out[name] = {}
        for arm in c["arms"]:
            try:
                out[name][arm] = _brief(predict(params, c["point"], arm, c["ladder"], c["host"], planned=cache))
            except PL.MissingPlannedInputs as e:
                out[name][arm] = {"pending": str(e)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--params", default=PARAMS)
    ap.add_argument("--cache", default=PL.CACHE)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--ext-dir", default=HERE, help="where the extension files go ('' for none)")
    a = ap.parse_args(argv)
    with open(a.params) as f:
        params = json.load(f)
    cache = PL.load(a.cache)
    out = {"experiment": "E26", "spec": "experiments/e26-clock-cells/SPEC.md §7", "model": "M",
           "sealed": False, "status": "unsealed: built in PLAN Task 7; the seal is a later, user-approved step",
           "params": {k: params[k] for k in ("form", "cores", "occupancy", "clock", "sharing")},
           "limit": LIMIT, "cells": run_cells(params, E26_CELLS, cache), "pending": PENDING,
           "in_sample_e24": run_cells(params, E24_CELLS, cache)}
    for x in out["cells"]["H"].values():
        x["role"] = H_ROLE
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    if a.ext_dir:
        for name, x in extensions(params, cache, a.out).items():
            with open(os.path.join(a.ext_dir, os.path.basename(EXT_FILES[name])), "w") as f:
                json.dump(x, f, indent=1, ensure_ascii=False)
                f.write("\n")
            for arm, p in next(iter(x["cells"].values())).items():
                ns = f"{p['n_star']:.0f}" if p["n_star"] is not None else p["censored"]
                rg = " ".join(f"{k}:{v['p95']:.3f}" for k, v in p.get("rungs", {}).items())
                print(f"extension {name} {arm}: N* {ns} -> {p['range']} {p['label']} {rg}".rstrip(), file=sys.stderr)
    for group in ("cells", "in_sample_e24"):
        for cell, arms in out[group].items():
            for arm, p in arms.items():
                if "pending" in p:
                    print(f"{group} {cell} {arm}: pending", file=sys.stderr)
                    continue
                ns = f"{p['n_star']:.0f}" if p["n_star"] is not None else p["censored"]
                nm = f"{p['n_mem']:.0f}" if p["n_mem"] is not None else "-"
                print(f"{group} {cell} {arm}: N* {ns} N_mem {nm} -> {p['range']} {p['label']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
