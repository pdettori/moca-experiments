"""The density model's pieces that need fitted parameters: sigma(L, h), the arm-level p95 prediction for one rung,
and the ladder walk. Fitting lives in fit.py; this module only evaluates.

  sigma = u^2 * (a + b * h + k_kind),  u = planned busy cores / host vCPUs,  h = live VMs / host vCPUs

u comes from population.evaluate (the plan's CPU and the per-Exec lifecycle, never a measured host figure). h is
the arm's live VM count: the session VMs it holds (resident, lease) or its running calls plus its standby pool
(per-command). k_kind is 0 for resident, k_exec for per-command, k_lease for the lease. All four numbers are fitted:
the form is empirical (it beat N-based and per-arm forms on E15 metal by AIC; fit.py reports the comparison).
"""
import tail as T

HOST_VCPU = 96  # m7i.metal-24xl
STANDBY_DEPTH = 2  # SH_STANDBY_DEPTH of the per-command arm (E15 SPEC §7.1)


def live_vms(kind, ev):
    return ev["running"] + STANDBY_DEPTH if kind == "per-exec" else ev["held_vms"]


def sigma(params, kind, busy_cores, vms, vcpu=HOST_VCPU):
    u, h = busy_cores / vcpu, vms / vcpu
    k = {"resident": 0.0, "per-exec": params["k_exec"], "lease": params.get("k_lease", 0.0)}[kind]
    return u * u * (params["a"] + params["b"] * h + k)


def predict_rung(params, kind, ev, zeta, xi, baseline, reps=200, seed=1):
    """Predicted p95 excess (median, p05, p95 over replicates) for one population (population.evaluate output with
    plan run_ms/cpu_ms on its calls)."""
    s = sigma(params, kind, ev["busy_cores"], live_vms(kind, ev))
    return s, T.predict_p95(ev["calls"], s, zeta, xi, baseline["class_medians"], baseline["global_median_ms"],
                            reps=reps, seed=seed)


def walk_ladder(ladder, p95_by_n, limit):
    """N_max as SPEC §8 defines it: the largest ladder N whose p95 is within the limit with every smaller rung
    within it too. p95_by_n maps N to a p95 (a rung absent from it is not judged and ends the walk)."""
    n_max = None
    for n in ladder:
        p = p95_by_n.get(n)
        if p is None or p > limit:
            break
        n_max = n
    return n_max


CPU_BUSY_FRAC = 0.9  # SPEC §9.3's CPU binding: host CPU >= 90% busy
MEM_FLOOR_MIB = 1536  # SH_HOST_MEM_FLOOR_MB: the worker refuses a VM below it (E15 SPEC §7.2)


def n_cpu(cores_per_session, vcpu=HOST_VCPU, frac=CPU_BUSY_FRAC):
    """Sessions at which the plan's load reaches the CPU binding."""
    return frac * vcpu / cores_per_session


def n_mem(mem_available_idle_mib, mib_per_session, floor_mib=MEM_FLOOR_MIB):
    """Sessions at which MemAvailable reaches the worker's floor, at a fixed marginal cost per session."""
    return (mem_available_idle_mib - floor_mib) / mib_per_session


def n_max(n_tail, n_cpu_, n_mem_, ladder):
    """N_max = min(N_mem, N_cpu, N_tail) at ladder resolution: the largest ladder N not above the smallest, and
    which term binds."""
    terms = {"tail": n_tail if n_tail is not None else 0, "cpu": n_cpu_, "memory": n_mem_}
    bind = min(terms, key=terms.get)
    lim = terms[bind]
    on = [n for n in ladder if n <= lim]
    return (on[-1] if on else None), bind, terms
