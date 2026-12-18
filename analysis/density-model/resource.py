"""E24's resource-level density model (experiments/e24-density-model/SPEC.md §10.2): N = min(N_cpu, N_mem).

    python3 resource.py --params resource-params.json --corpus-default C1 --corpus-lowduty C2 \
        --mem-full MIB --mem-capped MIB --out model.json

writes the "model" block of E24's predictions.json (cells A and C, and the crossover duty), the shape
experiments/e24-density-model/analysis/check_predictions.py checks. Stdlib only; the CLI needs schedule/'s binary.

Per cell and arm, from one probe schedule at N = n_probe (population.run_schedule, seed 1, the cell's warm-up and
E15's 900 s window), a session's demand:
  - cores: the replayed work share (population.evaluate's planned CPU, class ratios of the library) plus lifecycle
    CPU per call x calls per second. The per-command arm (e24-sbx) pays it on every call, the lease (e24-lease) on
    its cold restarts only (a call sent more than 300 s after the session's previous call ended), resident (e24-
    resident) never after the first call;
  - held VMs: the share of its time a session holds a VM, h_arm: 1 for resident (idle_t_s = infinity), alive inside
    a call or within 300 s after one for the lease (held_vms), inside a call for sbx (running).
Then N_cpu = c_cpu / cores and N_mem = (MemTotal - reserve - floor - standby_depth x standby_mib) / (m_vm x h_arm).
The prediction is the largest ladder rung at or below min(N_cpu, N_mem) and the next; the label is memory_host when
N_mem < N_cpu, else cpu. The crossover is the duty d* at which resident's N_cpu meets its N_mem on the capped host,
the default point's work share scaled by d / 0.0954 (calls per second scale with duty; resident has no lifecycle
term). A fraction, not a percentage.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import inputs  # noqa: E402
import population as P  # noqa: E402

REPO = inputs.REPO
PARAMS = os.path.join(HERE, "resource-params.json")
ARMS = ("e24-resident", "e24-lease", "e24-sbx")
LEASE_IDLE_T_S = 300.0
WINDOW_S = 900.0  # E15's measured window, every E24 cell
LADDER_AB = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]
LADDERS = {"A": LADDER_AB, "B": LADDER_AB, "C": [512, 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072]}
# SPEC §6: the points' corpora and replayed duty; the cells the model predicts, with their host and warm-up (§7)
POINT_SHA256 = {"default": "24050ae8ac96b4cd25e211ebaa961333009bdc6fa083b667909f1ae3ce8a3132",
                "lowduty": "0790d748aff79df6fc0f60897b41bbaabb238131d6b1cafb84b6cffce36a0588"}
POINT_DUTY = {"default": 0.0954, "lowduty": 0.0149}
MODEL_CELLS = {"A": {"point": "default", "host": "full", "warmup_s": 1200.0},
               "C": {"point": "lowduty", "host": "capped", "warmup_s": 3600.0}}


def cold_restarts(sends, index, warmup_s, window_s, idle_t_s):
    """Calls sent in the window more than idle_t_s after their session's previous call ended (a session's first
    call is not a restart)."""
    w0, w1 = warmup_s * 1000.0, (warmup_s + window_s) * 1000.0
    by_session = {}
    for s in sends:
        by_session.setdefault((s["slot"], s["seq"]), []).append(s)
    n = 0
    for ss in by_session.values():
        prev_end = None
        for s in sorted(ss, key=lambda x: x["send_ms"]):
            t = s["send_ms"]
            if prev_end is not None and t - prev_end > idle_t_s * 1000.0 and w0 <= t < w1:
                n += 1
            prev_end = max(prev_end or 0.0, t + float(index[s["trace"]][s["i"]]["dur_ms"]))
    return n


def demand(corpus_path, arm, warmup_s, window_s, n_probe=256, seed=1, params=None):
    """A session's demand at a point under the arm's lifetime policy, from one probe schedule at N = n_probe:
    cores_per_session, held_per_session (h_arm), calls_per_s_per_session, and life_calls_per_s_per_session (the
    calls that pay lifecycle CPU)."""
    if arm not in ARMS:
        raise ValueError(f"arm {arm!r} is not one of {', '.join(ARMS)}")
    params = params or load_params(PARAMS)
    life = float(params["life_core_s"][arm])
    index = inputs.index_corpus(inputs.load_corpus(corpus_path))
    cpu = inputs.cpu_fn(inputs.class_ratios())
    sends = P.run_schedule(corpus_path, n_probe, seed, warmup_s, window_s)
    idle_t = LEASE_IDLE_T_S if arm == "e24-lease" else None
    ev = P.evaluate(sends, index, cpu, warmup_s, window_s, idle_t_s=idle_t)
    if arm == "e24-sbx":
        life_per_s, held = ev["execs_per_s"], ev["running"]
    elif arm == "e24-lease":
        life_per_s, held = cold_restarts(sends, index, warmup_s, window_s, LEASE_IDLE_T_S) / window_s, ev["held_vms"]
    else:
        life_per_s, held = 0.0, ev["held_vms"]
    return {"cores_per_session": (ev["cmd_cores"] + life * life_per_s) / n_probe,
            "held_per_session": held / n_probe,
            "calls_per_s_per_session": ev["execs_per_s"] / n_probe,
            "life_calls_per_s_per_session": life_per_s / n_probe}


def n_cpu(cores_per_session, c_cpu):
    return c_cpu / cores_per_session


def n_mem(mem_total_mib, reserve_mib, floor_mib, standby_mib, m_vm_mib, held_per_session):
    """standby_mib: the host's standby memory (standby depth x footprint), not per session."""
    return (mem_total_mib - reserve_mib - floor_mib - standby_mib) / (m_vm_mib * held_per_session)


def _n_mem(arm, demand_, params, mem_total_mib):
    return n_mem(mem_total_mib, params["reserve_mib"], params["floor_mib"],
                 params["standby_depth"] * params["standby_mib"], params["m_vm_mib"][arm], demand_["held_per_session"])


def rung_range(n, ladder):
    """([lo, hi], below): lo the largest rung <= n, hi the next (the top rung alone at the top). Below the first
    rung, the first two rungs and below = True: check_predictions takes a single rung at the top only."""
    if n < ladder[0]:
        return [ladder[0], ladder[1]], True
    i = max(j for j, r in enumerate(ladder) if r <= n)
    return [ladder[i], ladder[min(i + 1, len(ladder) - 1)]], False


def predict(cell, arm, demand_, params, mem_total_mib, ladder=None):
    nc = n_cpu(demand_["cores_per_session"], params["c_cpu"])
    nm = _n_mem(arm, demand_, params, mem_total_mib)
    rng, below = rung_range(min(nc, nm), ladder or LADDERS[cell])
    return {"n_cpu": nc, "n_mem": nm, "range": rng, "label": "memory_host" if nm < nc else "cpu",
            "below_ladder": below}


def crossover_duty(demand_resident, point_duty, params, mem_total_mib):
    """d* with c_cpu / (cores x d / point_duty) = N_mem: point_duty x N_cpu(point) / N_mem."""
    nm = _n_mem("e24-resident", demand_resident, params, mem_total_mib)
    return point_duty * n_cpu(demand_resident["cores_per_session"], params["c_cpu"]) / nm


def nulls(x, where=""):
    """Dotted paths of every null in x."""
    if x is None:
        return [where]
    if isinstance(x, dict):
        return [p for k, v in x.items() for p in nulls(v, f"{where}.{k}" if where else k)]
    return []


def load_params(path):
    with open(path) as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--params", default=PARAMS)
    ap.add_argument("--corpus-default", required=True, help="E15's corpus (SPEC §6 default point)")
    ap.add_argument("--corpus-lowduty", required=True, help="E16's (1%%, 2%%] band (SPEC §6 lowduty point)")
    ap.add_argument("--mem-full", type=float, required=True, help="MemTotal of the full host, MiB")
    ap.add_argument("--mem-capped", type=float, required=True, help="MemTotal of the capped host, MiB")
    ap.add_argument("--n-probe", type=int, default=256)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    params = load_params(a.params)
    missing = nulls(params)
    if missing:
        raise SystemExit(f"{a.params}: null parameters {', '.join(missing)}: the model is not sealed with a null")
    corpora = {"default": a.corpus_default, "lowduty": a.corpus_lowduty}
    shas = {}
    for point, path in corpora.items():
        shas[point] = inputs.sha256_plain(path)
        if shas[point] != POINT_SHA256[point]:
            raise SystemExit(f"--corpus-{point} {path}: sha256 {shas[point][:12]} is not the {point} point's "
                             f"({POINT_SHA256[point][:12]}, SPEC §6)")
    mem = {"full": a.mem_full, "capped": a.mem_capped}
    cells, terms, dem = {}, {}, {}
    for cell, c in MODEL_CELLS.items():
        cells[cell], terms[cell] = {}, {}
        for arm in ARMS:
            d = demand(corpora[c["point"]], arm, c["warmup_s"], WINDOW_S, a.n_probe, a.seed, params)
            dem[(cell, arm)] = terms[cell][arm] = d
            cells[cell][arm] = predict(cell, arm, d, params, mem[c["host"]])
            p = cells[cell][arm]
            print(f"{cell} {arm}: N_cpu {p['n_cpu']:.0f} N_mem {p['n_mem']:.0f} -> {p['range']} {p['label']}",
                  file=sys.stderr)
    # the capped host at the default point (cell B's), the same demand as cell A's (same corpus and warm-up)
    xd = crossover_duty(dem[("A", "e24-resident")], POINT_DUTY["default"], params, mem["capped"])
    print(f"crossover duty (capped, e24-resident): {xd:.4f}", file=sys.stderr)
    out = {"code": "analysis/density-model/resource.py", "cells": cells, "crossover_duty": xd,
           "inputs": {"corpus_sha256": shas, "mem_total_mib": mem, "n_probe": a.n_probe, "seed": a.seed,
                      "window_s": WINDOW_S, "point_duty": POINT_DUTY, "cells": MODEL_CELLS, "params": params},
           "terms": terms}
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
