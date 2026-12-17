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

## What it does not model

- **The per-Exec overhead grows with the host's call rate.** Short-call p90 rises +36–62 ms at 11–17 calls/s in
  E16, against +2–14 ms at 2 calls/s in E15 at similar load. E15 cannot separate call rate from load, so the term
  is left out, and the model under-predicts E16's p95 by about 25%.
- **Why per-command is slower at equal load and VM count** (`k_exec`). Per-VM cold caches fit the data but are not
  shown.
- **`sigma` beyond u = 0.2** is not fitted. The E15 climbs show it flattening.
- **Memory growth past three hours.** E16's long rung levels off at about 148 MiB per resident VM by 60–180 min.
