# E24 — a prospective test of the density model: does it predict N_max where it was never fitted?

Version: 0.1, 2026-12-16
Status: **Design. Decisions D1–D5 taken by the user 2026-12-16 (§12): `long` only, warm-up 3600 s, all four arms,
code option A, E16 deciding-rung seeds.**
Parent: E15 (`experiments/e15-session-density/SPEC.md`; metal procedure in its §13; results in
`experiments/e15-session-density/results/metal/RESULTS-METAL.md`). Lease arm: E17b (`experiments/e17-lease/`).
Model: `analysis/density-model/` (README, `out/fit.json`, `out/REPORT-FIT.md`).
E24 reuses E15's instrument, rig scripts and metal host unchanged, except where this document says so.
"E15 §n" refers to E15's spec.
Rig: the E15 metal host, an AWS m7i.metal-24xl (96 vCPU, 377 GiB, bare metal).

---

## 1. The question

**Does the density model, fitted to E15 metal and E17b, predict each arm's N_max, its binding resource, and the
ratios between arms at a configuration it was never fitted on?**

Every density result so far was measured first and explained afterwards. E24 seals the model's output before any
measured rung, then runs the rungs. A miss is reported as a miss. Nothing is tuned after the seal.

E24 also scores E15's sealed predictions 4 and 5, which were never run on metal (§10.2).

## 2. Goals, non-goals, anti-goals

**Goals**
- A sealed verdict on each model prediction (§10.1): N_max range per arm, binding resource per arm, ratios
  between arms.
- E15 predictions 4 and 5, scored as sealed in 2026-11 (§10.2).
- Per-rung p95 against the model's predicted band, reported for the paper's model section.

**Non-goals**
- No change to moca, and no change to the model after the seal. The model code and `fit.json` are committed at
  or before the seal commit.
- No new arm beyond E15's three and E17b's shipped lease.

**Anti-goals**
- Re-fitting after seeing a rung.
- A result that rests on a rig cap, such as workspaces, disk, the run cap or admission, rather than the host.

## 3. The model, as sealed

`N_max = min(N_mem, N_cpu, N_tail)` at ladder resolution. The full definition is in
`analysis/density-model/README.md`. In short:

- **Load.** u = planned busy cores / 96: the driver's plan CPU of the running calls, plus 0.031 core-s per Exec
  for per-command. On E15 metal it matches measured host CPU within ±6% up to N = 192.
- **Tail.** Per call, excess = (run − dur) + ζ + σ·ξ·cpu − m_class, with
  σ = u²(a + b·h + k_kind). `fit.json`: a = 1.5060, b = 0.3376, k_exec = 1.3662, k_lease = 0.1663.
  ζ's per-Exec overhead and the limit max(3B, 50 ms) come from **E24's own N = 1 calibration** (§9).
- **Populations.** A seeded rung's first N draws are the real run's exactly (`schedule/`). The later draws are
  spread over a 12-member ensemble with ±2 s jitter on call ends, calibrated in `predict.py`. The output is
  P(hold) per N and a distribution of N_max.
- **N_cpu and N_mem.** The CPU binding (u = 0.9) and the 1536 MiB MemAvailable floor at the measured marginal
  cost per session (`fit.json` `capacity`). At E15's default point N_cpu is 986–1,134 and N_mem is 4,445 or more,
  so the model expects the tail to bind in every arm.

**What is mechanistic and what is fitted.** The population, the plan, the load, the quantile, the limit and the
ladder walk are mechanistic. σ's form and its four numbers, and the ξ and ζ pools, are fitted.

**Known biases, stated before the seal** (`out/REPORT-FIT.md`, `out/predict-check/`):
- **Conservative by about one ladder step at E15's default point.** Corpus-only predictions there:
  - per-command: N_max 56 (P = 0.50) or 80 (P = 0.42); measured 80;
  - resident ∞: 96 (P = 0.69) or 128 (P = 0.06); measured 128;
  - resident 300 s: 96 (P = 0.76) or 128 (P = 0.15); measured 128.
- **p95 too high at mid N**: by 2–13% at the median, up to 1.41 at p90 (resident 300 s), in sample.
- **p95 about 25% too low at high call rates** (E16), because the growth of per-Exec overhead with call rate is
  not modelled (§11).

The user ruled on 2026-12-16 to seal the model as is, with no correction for the conservative bias.

## 4. Points

| point | H | corpus (data-v2, sha256 of `corpus.jsonl`) | sessions | duty | calls/s/session | held at T300 |
|---|---|---|---|---|---|---|
| default (E15 metal, measured) | 1800 s | `24050ae8…` | 4,147 | 9.54% | 0.01744 | 56.1% |
| **long** | 7200 s | `a4d8b419…` | 4,147 | 6.31% | 0.0115 | 37.0% |
| **no-infra** | 1800 s | `20dcb491…` | 3,254 | 8.31% | 0.02136 | 54.5% |

The figures come from `analysis/tracelab/out/tables/sessions_summary.md`.

### 4.1 `long` needs a longer warm-up

The driver starts each session at a uniform call index (E15 §5.7). A gap capped at H outlasts a 35-minute rung
both at H = 1800 s and at H = 7200 s, so with E15's 1200 s warm-up a `long` rung replays almost the default
population (`analysis/density-model/out/planning/warmup.json`, N = 128, seeds 1–3):

| point | warm-up | planned cores / session | held share at T = 300 s |
|---|---|---|---|
| default | 1200 s | 0.0807 | 0.593 |
| long | 1200 s | 0.0799 | 0.583 |
| long | 3600 s | 0.0574 | 0.438 |
| long | 7200 s | 0.0575 | 0.384 |

So `long` runs with a **3600 s warm-up**: the load has converged by then, and the held share is close to the
corpus's 37%. A drift repeat runs at 7200 s with K doubled. This is a change to E15's procedure, so it is
decision D1b. `no-infra` needs no change: at 1200 s its load per session is 0.0753, close to its 3600 s value of
0.0751.

**Decision D1 (user, 2026-12-16):** E24 runs `long` only. `no-infra` is deferred; E15 prediction 5 stays untested.

## 5. Arms

| arm | sandbox | code (D3, option A) |
|---|---|---|
| `sbx` | a fresh microVM per recorded call (E15) | E15 worker `904f7322…`, driver `4971f732…` |
| `resident-inf` | one VM per session for its life (E15 resident patch) | E15 resident worker `47a3a7f0…`, driver `4971f732…` |
| `resident-300` | the same, destroyed after 300 s idle (E15 §7.3) | as `resident-inf` |
| `ship-300` | shipped lease mode, idle 300 s, standby depth 2 (E17B-R44) | E17b worker `83b00169…` (moca `c3adf490`), E17b driver `af058bb0…` |
| control | no sandbox, once per point at its top rung (A2) | E15 driver |

The binary hashes are from the rung records: E15 `default/sbx/N80`, `default/resident-inf/N128-repeat`, and
E17b `default/ship-300/N128`. Guest RAM is 1024 MiB in every arm. Standby depth is 2 for `sbx` and `ship-300` and
0 for resident (E15 §7.1).

**Decision D2 (user, 2026-12-16):** all four arms.

## 6. Code (decision D3)

The model's per-command term (k_exec), the long-call spread in ζ, and σ were fitted on E15's code (moca
`c13d5564` with the E15 resident patch). k_lease was fitted on E17b's code (moca `c3adf490`). Current moca main
differs in its guest agent, free-page-reporting order, lease cache handling and level-2 path.

| option | what runs | for | against |
|---|---|---|---|
| **A: the fit's code** (recommended) | each arm on the code its parameters were fitted on (§5) | a miss is the model's, not code drift; the binaries the E15 arms need are on the rig and hash-identical (read-only check 2026-12-16) | not what ships; the E17b lease worker on the rig was rebuilt on 2026-12-14 (hash `94fab348…`, not `83b00169…`), so it must be rebuilt from `c3adf490` and match the record hash, otherwise E24 stops (§11) |
| B: current moca | `sbx` and `ship-300` on main; the resident arms need the E15 patch ported to main (new, unreviewed code) | the density of what ships | the parameters were fitted on other code; a miss cannot be told apart from drift; E24's calibration captures per-Exec overhead but not σ |
| C: A, then a transfer run | A as sealed; afterwards `sbx` and `ship-300` on main at the same point, with their own calibration and a separate seal | both answers; the transfer is labelled as such | about +30–40% rig time |

Mixing A and B within the sealed run invalidates the fit, so it is not offered.

## 7. Configuration

E15's metal procedure (E15 §13) is unchanged, except as follows:

| setting | E15 metal | E24 | why |
|---|---|---|---|
| warm-up at `long` | 1200 s | **3600 s**; drift repeat 7200 s, K × 2 | §4.1 (D1b) |
| ladder start | each other point starts two steps below the arm's default N_max (E15 §10.3) | the same: `sbx` 56; `resident-inf`, `resident-300`, `ship-300` 80 | E15 rule; the lease starts as E17b did (R50) |
| ladder | E15 metal ladder (§13) | the same, run to each arm's first failure | |
| lease settings | — | E17b `ship-300` as run (idle 300 s, standby depth 2) | |
| seeds | one run per cell (E15 §10.3) | D4 | |

Every change to the host goes in the rig manifest with its undo, as in E15.

## 8. The verdict on a rung

E15 §8 applies unchanged: no failed call, no refusal, median class pace ≤ 10%, and p95 excess ≤ max(3B, 50 ms),
with B and the class medians taken from the arm's own N = 1 calibration at that point. The absolute verdict
(B + 250 ms) and E15 metal's supplementary readings (the 1 s limit, conditions 1–3 only) are reported beside it,
not voted. The E15 metal repeat rules apply: drift on summed VM memory, and the re-run of grace-end artefacts
with a 900 s grace.

**Decision D4, seeds.** E15 ran one rung per cell. The model's own uncertainty is mostly the population: which
sessions replace the first N (§3). One seed per rung measures one draw.
- **Option (a), E15 rule:** one seed per rung.
- **Option (b), E16 §8 rule (taken by the user 2026-12-16):** each arm's two deciding rungs (the last hold and
  the first failure) also run seed 2, a third seed runs on disagreement, and the majority decides.

## 9. Calibration, then the seal

1. Bring-up, by option D3. For A: verify the E15 binaries' hashes; rebuild the E17b worker and driver from
   `c3adf490` and check them against `83b00169…` and `af058bb0…`; run setup per E15 §13 with the E24 corpora.
2. For each arm at each point: N = 1 baselines (seeds 1–5, warm-up 600 s, window 900 s, as E15 metal) and the
   per-class probe. These give B, the limit, the class medians and ζ's per-Exec overhead pool.
3. `predict.py` with `--zeta-from` pointing at each E24 calibration: seed 1, 12 members, jitter 2000 ms, the
   point's warm-up, N on the ladder from the arm's start rung to 512.
4. Write `predictions.json` from that output (§10). Commit it unsealed. **The user approves it, then it is sealed
   at a commit**, with the model code and `fit.json` at or before that commit, and before any measured rung.

## 10. Predictions (written after calibration, sealed before the first measured rung)

### 10.1 The model's

For each arm at each point that is run:

- **N_max.** The sealed range is the smallest contiguous set of ladder rungs that holds at least 80% of the
  model's N_max distribution, plus its mode.
  - *Falsified by* a measured N_max outside the range.
  - *Scored* as in range or out of range. If out, the signed number of ladder steps is reported.
- **Binding resource.** Each arm's first failed rung fails condition 4, with no CPU, memory or disk binding,
  because N_cpu and N_mem are an order of magnitude higher (§3).
  - *Falsified by* any other binding or failing condition at the first failed rung.
- **Ratios between arms.** N_max(sbx) / N_max(resident-inf), N_max(ship-300) / N_max(sbx), and
  N_max(resident-300) / N_max(resident-inf). Each range is the central 80% of the ratio over independent draws
  from the two arms' N_max distributions.
  - *Falsified by* a measured ratio outside its range.
- **Movement from the default point.** For each arm, the sign of N_max(point) − N_max(default measured). Default
  measured is 80 for `sbx`, 128 for the resident arms (E15 metal) and 128 for `ship-300` (E17b).
  - *Falsified by* the opposite sign.
  - If the model gives both signs a probability of at least 20%, no claim is made.
- **Per-rung p95** (reported, not voted): the share of measured rungs whose p95 falls inside the model's 5–95%
  member band.

Planning figures (`out/planning/*.json`) use E15's calibrations as a stand-in, so they are **not** the
predictions. They put `long` at 128 for `sbx` (P = 0.92) and at 128–160 for the other three arms, and `no-infra`
at 96–128.

### 10.2 E15's, restated for scoring (verbatim from `experiments/e15-session-density/predictions-metal.json`)

4. **"Longer gaps help SBX and resident 300 s, not resident ∞. At H = 7200 s, SBX's and resident 300 s's N_max
   rise; resident ∞ stays within one ladder step of its default."**
   - *Falsified by* "SBX or resident 300 s n_max at H = 7200 not above its default n_max, or resident ∞ moving
     more than one ladder step".
   - The defaults are E15 metal's measured 80, 128 and 128.
   - *E24 note, recorded before measurement:* scored under the 3600 s warm-up of §4.1. At E15's 1200 s the `long`
     point does not differ from `default` (§4.1).
5. **"Removing host-infrastructure sessions and chains moves both arms the same way. Neither point reverses the
   default result."**
   - *Metric:* the sign of n_max(SBX) − n_max(resident ∞) at `no-infra` and `no-chains` against the default.
     Default: 80 − 128 < 0.
   - *E24 note:* not run. E24 runs `long` only (D1), so prediction 5 stays untested and is reported as such.

The model's own reading of predictions 4 and 5 is part of §10.1, sealed with it.

## 11. Risks and open items

- **The lease code may not rebuild byte for byte.** The rig's moca rebuild reproduces the installed binary only
  from a full tree of the commit. If the `c3adf490` worker does not hash to `83b00169…`, E24 stops for a user
  ruling before any calibration of `ship-300`.
- **The E15 resident patch is old code on a host that has since run E17–E23.** Before calibration, a smoke rung
  at N = 8 per arm is compared with E15's N = 8 records: window calls and p95 within E15's rung-to-rung spread.
- **Model biases** (§3) are stated, not corrected. A one-step-low miss is a likely outcome and is scored as a
  miss.
- *(Deferred point.)* **`no-infra` has 41% more calls per unit of duty than default** (0.02136 / 8.31 = 0.00257 against
  0.01744 / 9.54 = 0.00183 calls/s per session per percentage point of duty, §4; `long`: 0.0115 / 6.31 = 0.00182). The unmodelled overhead growth with call rate (§3) leans its p95 low there.
- **Memory at `long`.** A 3600 s warm-up means older resident VMs. E16 measured a plateau of about 148 MiB per VM
  by 60–180 minutes, so N_mem stays above 2,400 at any N run.
- **The run-end burst** (E16: 320 Execs per relay connection) cannot bind below N = 320, and the model expects
  every first failure at or below 192.

## 12. Decisions (taken by the user 2026-12-16)

| # | decision | options | taken |
|---|---|---|---|
| D1 | points | `long`, `no-infra`, both | **`long`** (`no-infra` deferred) |
| D1b | `long` warm-up | 1200 s (E15) / 3600 s / 7200 s | **3600 s**, drift repeat 7200 s (§4.1) |
| D2 | arms | `sbx`, `resident-inf`, `resident-300`, `ship-300` | **all four** |
| D3 | code | A / B / C (§6) | **A** (the fit's code) |
| D4 | seeds | (a) one per rung / (b) E16's deciding-rung seeds | **(b)** |
| D5 | rig budget | below | **≈ 69 h** (the `long` column) |

**Rig time** (estimated). The rung durations are measured: E15 metal rung starts are 35–41 min apart at a 1200 s
warm-up, and drift repeats at 2400 s are 57–60 min apart (E15 and E17b `record.json` `rung_start_ts`). A rung at
3600 s is estimated at 79 min, a 7200 s repeat at 139 min, and one arm's N = 1 calibration at 3.5 h (five seeds of
35 min plus probes of 34 min, E17b). The rung counts come from the planning figures (§10.1).

| item | `long` (4 arms) | `no-infra` (4 arms) |
|---|---|---|
| bring-up and smoke (A) | 3 h | (shared) |
| N = 1 calibration, 4 × 3.5 h | 14 h | 14 h |
| ladders | ~20 rungs × 79 min ≈ 26 h | ~16 rungs × 39 min ≈ 10.5 h |
| drift repeats (E15 metal: 12 repeats over 26 resident first runs, none for `sbx`) | ~5 × 139 min ≈ 11.5 h | ~5 × 60 min ≈ 5 h |
| seeds, D4 (b) | ~10 × 79 min ≈ 13 h | ~10 × 39 min ≈ 6.5 h |
| control | 1.3 h | 0.7 h |
| **total** | **≈ 69 h (56 h without D4 b)** | **≈ 37 h (30 h without D4 b), +3 h bring-up if run alone** |

Both points: ≈ 106 h. Option C adds about 25–35 h, for two arms' calibration and ladders on main.
