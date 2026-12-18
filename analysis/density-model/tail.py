"""The tail term: the p95 of a rung's excess (SPEC §8 condition 4) from its judged calls and its load.

Per judged call i of a rung (excess as experiments/e15-session-density/analysis/holds.py defines it):

    excess_i = (run_i - dur_i) + zeta_i + sigma * xi_i * cpu_i - m_class(i)

  run_i, cpu_i  the driver's plan for the call (schedule -plan): the library invocations it replays, summed.
                run_i - dur_i is the fill's shortfall (the plan stops within 50 ms of the work, or short of it).
  zeta_i        the call's zero-load deviation from its plan: drawn from the arm's own low-load rungs, by class,
                relative to run for a call planned at >= 1 s, absolute below that. It holds the per-Exec overhead
                (a restore and a destroy for per-command) and the run-to-run spread of the invocations.
  sigma         the rung's slowdown: excess CPU time per planned CPU ms. sigma_fn gives it from the rung's load.
  xi_i          the call's share of it: drawn from the pooled distribution of per-call slowdown / rung sigma,
                by call size. Empirical.
  m_class       the arm's N = 1 class median of added latency (baseline.json), as the sealed test subtracts it.

The p95 over the judged calls is taken per Monte Carlo replicate; the median and the 5-95% band over replicates
are the prediction. Nothing here is fitted to a rung's p95: sigma is fitted to its long calls' slowdown, and the
p95 is a consequence.
"""
import bisect
import random
import statistics

SHORT_MS = 1000.0
LONG_CPU_MS = 30000.0
# Classes whose replayed run time follows the plan at low load (within ~1%, E15 metal N <= 64). shell_read and
# file_ops repeat cached invocations and run at ~40% of the library time; they never reach the tail.
FAITHFUL = ("interpreter", "opaque", "build", "host_infra", "test", "lint_check", "network", "unparsed", "other")
# run_ms lower edges of the zero-load pools. Below SHORT_MS a deviation is kept in ms, from it on relative to run.
RUN_BINS = (0.0, 100.0, 300.0, 1000.0, 3000.0, 10000.0, 30000.0)


def run_bin(run_ms):
    k = 0
    for i, edge in enumerate(RUN_BINS):
        if run_ms >= edge:
            k = i
    return k


SIZE_BINS = ((0.0, 10000.0), (10000.0, 30000.0), (30000.0, float("inf")))  # cpu_ms; xi is pooled from calls >= 1 s


def size_bin(cpu_ms):
    for k, (a, b) in enumerate(SIZE_BINS):
        if a <= cpu_ms < b:
            return k
    return None


def percentile(values, q):
    """Nearest rank, as holds.percentile."""
    if not values:
        return None
    s = sorted(values)
    k = max(1, int(-(-q * len(s) // 100)))
    return s[k - 1]


class Zeta:
    """Zero-load deviation of one arm from its plan, pooled by class and run-size bin (RUN_BINS), in two parts with
    two sources:
      short  (observed - run) in ms of calls planned under 1 s: the per-Exec path (a restore and a destroy for
             per-command). From the arm's own N = 1 calibration: it is a property of the code and the arm.
      long   (observed - run - overhead) / run of calls planned at >= 1 s: the invocations' run-to-run spread, less
             the source's own median overhead. From low-load rungs of the same sandbox kind: N = 1 has almost no
             long calls (1 call over 30 s per E15 arm), and the spread is a property of the guest and library.
    A call planned under 1 s draws a short deviation; a longer one draws this arm's median overhead plus a long
    spread * run. The bins keep a cached 500 ms shell_read (it finishes ~300 ms early) apart from a 20 ms one, and
    a 1 s call's leftover noise from being scaled up to a long call. A (class, bin) pool with fewer than min_n
    samples falls back to the all-class pool of its bin, then of the nearest bin below that has enough."""

    def __init__(self, short_rows, long_rows=None, min_n=10):
        self.min_n = min_n
        self.pools = {}
        long_rows = short_rows if long_rows is None else long_rows
        self.overhead_median = statistics.median(
            [r["observed_ms"] - r["run_ms"] for r in short_rows if r["run_ms"] < SHORT_MS])
        src_ovh = statistics.median([r["observed_ms"] - r["run_ms"] for r in long_rows if r["run_ms"] < SHORT_MS])
        self.long_source_overhead_median = src_ovh
        for r in short_rows:
            if r["run_ms"] < SHORT_MS:
                self._add(r["class"], run_bin(r["run_ms"]), r["observed_ms"] - r["run_ms"])
        for r in long_rows:
            if r["run_ms"] >= SHORT_MS:
                self._add(r["class"], run_bin(r["run_ms"]), (r["observed_ms"] - r["run_ms"] - src_ovh) / r["run_ms"])

    def _add(self, cls, k, v):
        self.pools.setdefault((cls, k), []).append(v)
        self.pools.setdefault(("*", k), []).append(v)

    def _pool(self, cls, k):
        pool = self.pools.get((cls, k))
        if pool is not None and len(pool) >= self.min_n:
            return pool
        short = RUN_BINS[k] < SHORT_MS
        for j in range(k, -1, -1):
            if (RUN_BINS[j] < SHORT_MS) != short:
                break  # never mix ms and relative pools
            pool = self.pools.get(("*", j))
            if pool is not None and len(pool) >= self.min_n:
                return pool
        raise ValueError(f"no zero-load pool for run bin {RUN_BINS[k]}")

    def draw(self, cls, run_ms, rng):
        v = rng.choice(self._pool(cls, run_bin(run_ms)))
        return v if run_ms < SHORT_MS else self.overhead_median + v * run_ms

    def rel_median(self, classes, run_ms):
        """Median relative deviation of the given classes in run_ms's bin (0 for a short bin or no samples)."""
        k = run_bin(run_ms)
        if RUN_BINS[k] < SHORT_MS:
            return 0.0
        v = [x for c in classes for x in self.pools.get((c, k), [])]
        return statistics.median(v) if v else 0.0

    def summary(self):
        return {"overhead_median_ms": self.overhead_median,
                "long_source_overhead_median_ms": self.long_source_overhead_median,
                "pools": {f"{c}@{RUN_BINS[k]:.0f}": len(v) for (c, k), v in sorted(self.pools.items())}}


def rung_sigma(rows, zeta):
    """A measured rung's slowdown: the median over its long faithful calls of (observed - run - overhead) / cpu,
    less the zero-load spread of such calls. (None, 0) without long calls."""
    v = [(r["observed_ms"] - r["run_ms"] - zeta.overhead_median - zeta.rel_median(FAITHFUL, r["run_ms"]) * r["run_ms"])
         / r["cpu_ms"]
         for r in rows if r["cpu_ms"] >= LONG_CPU_MS and r["class"] in FAITHFUL and r["run_ms"] > 0]
    return (statistics.median(v), len(v)) if v else (None, 0)


XI_MIN_SHIFT_MS = 300.0


def xi_pools(rungs, zeta, sigma_min=0.01, min_shift_ms=XI_MIN_SHIFT_MS):
    """Per size bin, the pooled per-call share xi = (observed - run - overhead - spread * run) / (sigma * cpu) of
    faithful calls planned at >= 1 s, over rungs whose sigma is at least sigma_min. Only calls whose expected
    slowdown sigma * cpu is at least min_shift_ms count: below that the zero-load noise (already in zeta, whose
    per-Exec part reaches ~140 ms at p95) would be counted twice. rungs: [(rows, sigma)]."""
    pools = [[] for _ in SIZE_BINS]
    for rows, sigma in rungs:
        if sigma is None or sigma < sigma_min:
            continue
        for r in rows:
            k = size_bin(r["cpu_ms"])
            if r["cpu_ms"] < SHORT_MS or r["class"] not in FAITHFUL or sigma * r["cpu_ms"] < min_shift_ms:
                continue
            zrel = zeta.rel_median(FAITHFUL, r["run_ms"])
            pools[k].append((r["observed_ms"] - r["run_ms"] - zeta.overhead_median - zrel * r["run_ms"])
                            / (sigma * r["cpu_ms"]))
    for p in pools:
        p.sort()
    return pools


def predict_p95(calls, sigma, zeta, xi, medians, global_median, reps=200, seed=1):
    """calls: the rung's judged calls (class, dur_ms, run_ms, cpu_ms). Returns (median p95, p05, p95 of the
    replicate p95s). Every call takes sigma * xi * cpu; a call under 10 s CPU draws xi from the 1-10 s pool."""
    rng = random.Random(seed)
    out = []
    for _ in range(reps):
        ex = []
        for c in calls:
            e = c["run_ms"] - c["dur_ms"] + zeta.draw(c["class"], c["run_ms"], rng)
            if sigma > 0 and c["cpu_ms"] > 0:
                e += sigma * rng.choice(xi[size_bin(c["cpu_ms"])]) * c["cpu_ms"]
            m = medians.get(c["class"])
            ex.append(e - (global_median if m is None else m))
        out.append(percentile(ex, 95))
    out.sort()
    return out[len(out) // 2], out[int(0.05 * (len(out) - 1))], out[int(0.95 * (len(out) - 1))]
