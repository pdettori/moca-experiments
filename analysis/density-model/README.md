# Density model: sessions per host from the corpus, the plan and an N = 1 calibration

`N_max = min(N_mem, N_cpu, N_tail)` for an arm (per-command, resident, lease) at a corpus point, at ladder
resolution, with the E15 "holds N" test (`experiments/e15-session-density/SPEC.md` §8) as the definition. Fitted to
E15 metal (`experiments/e15-session-density/results/metal/`), its lease term to E17b; E16 and E17b's per-command arm
are retrospective checks. Written for E24 (a prospective, sealed test of this model).

## The terms

- **Load.** `u` = planned busy cores / 96. For a rung's population (its sends), each call burns the driver's plan
  CPU (`schedule -plan`: the library invocations `driver/corpus.go` `Plan` picks, summed) over its work, plus
  0.031 core-s per call for per-command (`results/metal/lifecycle/summary.json`). Never a measured host figure. On
  E15 metal it matches measured host CPU within ±6% up to N = 192 (`population.py`).
- **`N_cpu`**: the N at which `u` reaches 0.9 (SPEC §9.3's CPU binding).
- **`N_mem`**: the N at which MemAvailable reaches the worker's 1536 MiB floor, at the arm's measured marginal
  MemAvailable per session (`fit.json` `capacity`).
- **`N_tail`** (condition 4, the one that bound every E15 metal arm). Per judged call,
  `excess = (run - dur) + zeta + sigma * xi * cpu - m_class` (`tail.py`):
  - `run`, `cpu` come from the plan. `run - dur` is the fill's shortfall.
  - `zeta` is the zero-load deviation. Its per-Exec overhead comes from the arm's own N = 1 calibration; the
    run-to-run spread of long invocations comes from E15 metal rungs with N <= 24.
  - `sigma = u^2 (a + b h + k_kind)` (`model.py`). `h` is live VMs / 96, `k_exec` applies to per-command and
    `k_lease` to the lease.
  - `xi` is the per-call share of `sigma`, pooled by call size.
  - `m_class` is the N = 1 class median of added latency, as the sealed test subtracts it.

  The rung's p95 of `excess` is Monte Carlo over `zeta` and `xi`, and the ladder is walked against the arm's own
  limit, `max(3 B, 50 ms)`.

**Mechanistic:**
- the population rules (the driver's sampler, send rule, window and grace cut);
- the plan, the load and the quantile;
- the limit and the ladder walk.

**Empirical:**
- `sigma`'s form and its four parameters;
- the `xi` and `zeta` pools.

The `sigma` form beat N-based and per-arm alternatives on E15 by AIC (`out/REPORT-FIT.md`).

## Populations for a prediction

A seeded rung's first N draws are the real run's exactly (`schedule/`, a verbatim copy of the driver's
`Sampler`; `test_schedule.py` checks it against the driver's source). The draws that replace them depend on when
sessions end on the host, and the replica cannot reproduce that: the cost of a cached invocation differs per
invocation. `predict.py` therefore spreads the prediction over an ensemble. Each member's call ends carry ±2 s of
jitter, and at that setting two members share as much of their window as the replica shares with the real run. The
output is P(hold) per N and the distribution of `N_max`.

## Run

```bash
analysis/density-model/fetch_inputs.sh /tmp/dmodel-data          # archives into separate dirs, sha-checked
(cd analysis/density-model/schedule && go build -o schedule .)    # Go 1.26+, stdlib only
cd analysis/density-model
DMODEL_DATA=/tmp/dmodel-data python3 -I fit.py                    # out/fit.json, rungs.json, xi.json
python3 -I report.py                                              # out/REPORT-FIT.md
DMODEL_DATA=/tmp/dmodel-data python3 -I predict.py --corpus <corpus.jsonl[.gz]> --arm sbx \
    --zeta-from e15-metal/default/sbx --out out/predict-<point>-sbx.json
python3 -m pytest -q . && (cd schedule && go test ./...)
```

`fit.py` caches plans under `out/plan-cache/` (about 300 MB, not committed).

## The resource model (E24 v0.2)

`resource.py` is E24's resource-level model (`experiments/e24-density-model/SPEC.md` §10.2), separate from the
tail model above, which it leaves unchanged. Per cell (A: full host, default point; C: capped host, lowduty point)
and arm (`e24-resident`, `e24-lease`, `e24-sbx`), `N = min(N_cpu, N_mem)`:

- **`N_cpu = c_cpu / c_session`.** `c_session` is a session's replayed work share plus lifecycle CPU per call ×
  calls per second. The work share is `population.evaluate`'s planned CPU after the cell's warm-up, from the driver
  plan (`schedule -plan` through `plans.Plans`), as v0.1's load term computes it. The
  per-command arm pays it on every call, the lease on its cold restarts (a call sent more than 300 s after the
  session's previous call ended), resident never. `c_cpu` is 48, the host's physical cores.
- **`N_mem = (MemTotal - reserve - floor - standby_depth × standby_mib) / (m_vm × h_arm)`.** `h_arm`, the held
  fraction, is 1 for resident by definition, alive inside a call or within 300 s after one for the lease (`held_vms`), inside a
  call for per-command (`running`).

One probe schedule at N = 256, seed 1, serves every cell: per cell, its corpus at its warm-up, shared by the three
arms. The prediction is the largest ladder rung at or below `N` and
the next one (the top rung alone at the top; the first two rungs, flagged `below_ladder`, under the first). The label
is `memory_host` when `N_mem < N_cpu`, else `cpu`. The crossover is the duty at which resident's two terms meet on
the capped host, from the default point's work share scaled by `d / 0.0954`, as a fraction.

The sealed parameters are in `resource-params.json`. The per-arm VM footprint `m_vm_mib` and `standby_mib` stay
`null` until the calibration, and the CLI refuses a null. It also refuses a corpus whose sha256 is not its point's
(SPEC §6). Its output is the `"model"` block of E24's `predictions.json`, in the shape
`experiments/e24-density-model/analysis/check_predictions.py` checks, with `n_cpu`, `n_mem` and each arm's demand
terms kept beside it:

```bash
cd analysis/density-model
python3 -I resource.py --params resource-params.json --corpus-default <default corpus.jsonl.gz> \
    --corpus-lowduty <lowduty corpus.jsonl> --mem-full <MemTotal MiB> --mem-capped <MemTotal MiB> --out model.json
```

## What it does not model

- **The per-Exec overhead grows with the host's call rate.** Short-call p90 rises +36–62 ms at 11–17 calls/s in
  E16, against +2–14 ms at 2 calls/s in E15 at similar load. E15 cannot separate call rate from load, so the term
  is left out, and the model under-predicts E16's p95 by about 25%.
- **Why per-command is slower at equal load and VM count** (`k_exec`). Per-VM cold caches fit the data but are not
  shown.
- **`sigma` beyond u = 0.2** is not fitted. The E15 climbs show it flattening.
- **Memory growth past three hours.** E16's long rung levels off at about 148 MiB per resident VM by 60–180 min.
- **Session reuse in the resource model's cell C.** The lowduty corpus has 456 sessions, and cell C's rungs run to
  3072, so above 456 sessions replay more than once (SPEC §6). The model's demand comes from the N = 256 probe, which
  has no replays, and is applied at every rung. That is right in so far as the per-session averages (cores, held
  fraction) do not change with reuse. Shared caches across replayed traces are not modelled.
