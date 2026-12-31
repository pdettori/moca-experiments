# M: the clock-aware density model (E26 SPEC §7)

**Status: the seal package (PLAN Task 11, 2026-12-31), for the user's approval.** M is sealed as it is, its form and
fit unchanged, with its in-sample bias written into the seal (the user's ruling of 2026-12-31; [The seal
package](#the-seal-package-2026-12-31)). It is sealed when predictions.json's `m_sealed` is true, before E26's first
measured rung; its H and X1off extensions with `full_sealed`. Until then every flag is false.

M predicts **N\***, the N at which the predicted worst-group p95 slowdown crosses 1.25 (SPEC §4.1). It predicts it
per cell and arm at shipped clocks, from planned inputs only. It is fitted on E24's rungs and scored prospectively on
E26 (§7, and the anti-goals in §2).

## Form

```
active(N) = min(48, a · busy(N) + b · calls(N))              occupancy, cells A, B, C
f(N)      = f1 − c · active(N) − d · calls(N)                 clock, cells A, B, C (shipped clocks)
p95(N)    = f(1)/f(N) · (1 + g0 + s · max(0, active(N)/48 − knee))   sharing, cell A′ (clock ratio 1)
```

- `busy(N)` and `calls(N)` are the planned busy cores and calls per second (below).
- On a pinned host, f(1)/f(N) = 1.
- **N\*** is found by bisection between the ladder's ends. If nothing crosses inside the ladder, N\* is censored
  (`>=top`, or `<bottom`) and not extrapolated.
- **The range** is the rung at or below min(N\*, N_mem) and the next rung up. At the top it is the top rung alone.
  Below the first rung it is the first two rungs, with `below_ladder` set.
- **The label:**
  - `memory_host` if N_mem comes before N\* on the ladder;
  - else `cpu` if the predicted core occupancy at the first failing rung is at least 0.80 (E24's `cpu` label);
  - else `none`;
  - `None` when no rung on the ladder is predicted to fail.

This is the brief's minimum form. The prerequisites and the questions for the user's ruling at the seal are under
[Before the seal](#before-the-seal).

## Inputs: planned only

`predict(params, point, arm, ladder, host, *, planned=None, mem_per_session=None)` takes:

- the fitted coefficients;
- the point, the arm and the ladder;
- the host: cores, MemTotal, pin, SMT, and optionally a warm-up and seeds;
- the planned-input cache;
- E24's sealed constants (`analysis/density-model/resource-params.json`: lifecycle CPU, reserve, floor, standby).

It never takes or opens a rung's measured counters. `test_predict_uses_planned_inputs_only` checks this in two ways:
it asserts the signature, and it watches every file `predict` opens (`clock_points.csv` and E24's `runs/` must not
appear). The test was mutation-checked: when `predict` was made to read `clock_points.csv`, it failed.

**Planned busy cores and calls/s** (`planned.py`, cache `planned_inputs.json`):

- Per-session figures from the driver's plan are multiplied by N. This is the same per-session assumption E24's
  resource model makes (`analysis/density-model/README.md`, "The resource model").
- Busy cores = the work share + the arm's lifecycle CPU (0.031 core-s) × the calls that pay it:
  - every call for sbx;
  - cold restarts for lease;
  - none for resident and the `host` arm.
- The figures come from the repo-root replica `analysis/density-model/schedule/` (`population.evaluate` over
  `schedule`, and `schedule -plan`), through what E24 already ran and committed:

| point | source | coverage |
|---|---|---|
| `default` | `analysis/density-model/out/planning/warmup.json` | N = 128 probe, seeds 1–3, warm-ups 1200, 3600, 7200 s |
| `lowduty` | E24 `predictions.json` model block, cell C. `48 / N_cpu` gives cores per session: resident's is the work share; sbx's minus resident's, ÷ 0.031, gives calls/s; lease's the same way gives cold restarts | N = 256, seed 1, 3600 s |
| `default`, lease cold restarts | the same, cell A | N = 256, seed 1, 1200 s |
| `pin2700`, `lowduty-pin2700` | `same_as` their base point. The pinned library's per-class CPU share is within 1.7% of the shipped library's, and the plan fills a call's work time | approximation |
| `midduty` (D) | none yet | bring-up step |

A lookup falls back in this order:

1. a missing seed takes the mean of that warm-up's seeds;
2. a warm-up between two recorded ones is interpolated linearly (E24's `-repeat` rungs ran at 2400 s);
3. a warm-up past the recorded range takes the nearest one.

Every prediction lists how its planned figures were found (`planned_how`).

**Bring-up step (real inputs, not run here: the corpora are not local).** These must be run before the seal, on a
host that has the corpora and the built `schedule` binary:

- `midduty`, which D needs;
- `pin2700` and `lowduty-pin2700`, with `library-pin2700.json`, to replace `same_as`;
- `lowduty` at seeds 1–3 and 7200 s.

```bash
(cd analysis/density-model/schedule && go build -o schedule .)
cd experiments/e26-clock-cells/analysis/clock-model
python3 -I planned.py replica --point midduty --corpus <midduty corpus.jsonl> --warmups 3600,7200 --seeds 1,2,3
python3 -I planned.py replica --point lowduty-pin2700 --corpus <lowduty corpus.jsonl> \
    --library ../../../e24-density-model/library/library-pin2700.json --warmups 3600,7200 --seeds 1,2,3
python3 -I fit.py && python3 -I predict.py
```

## Fit data

The fit data is `experiments/e26-clock-cells/analysis/e24-gap/clock_points.csv`, one row per E24 rung. Each rung's
warm-up comes from its committed `params.json`.

- **Held out of every part:** the 7 rungs with turbostat C-state residency (the `ts_*` columns). These are resident
  N256–512-info in cell A, N256-pwr in cell B and sbx N1024-pwr in cell C. SPEC §7 has them check the calls/s proxy,
  not fit it. `test_fit_holds_out_the_residency_rows` checks the row set. It was mutation-checked: when the rows were
  put back in the fit, it and `test_in_sample_report_on_e24` failed.
- **Occupancy:** cells A, B and C, 38 rows. Active cores = (core_occ_lo + core_occ_hi) / 2 × 48, against the planned
  busy cores and calls/s.
- **Clock:** the same 38 rows, fitted on the inputs `predict` feeds the clock term (ruling R20):
  - the occupancy submodel's *predicted* active cores;
  - the *planned* calls/s (the wake-up proxy).

  It never uses a rung's measured calls/s or occupancy. `test_fit_clock_uses_the_planned_inputs` checks this. It was
  mutation-checked: with the measured calls/s swapped in, it failed.
- **Sharing:** cell A′, 26 rows. The target is the worst-group p95 − 1 against the measured occupancy. The p95 is
  `worst_p95_s41`, SPEC §4.1's reading, the one M's N\* is scored on: each rung's seeds pooled, and classes with
  fewer than 100 pooled long calls pooled (`cluster.worst_p95`, written by `../e24-gap/analyze.py`). Every seed row of
  a rung carries its rung's value. E24's per-seed rule-4 tail (`worst_p95_rule4`, classes of 20 or more) reads up to
  0.12 higher on these rows (resident N320: 1.192 against 1.072) and is kept as information only.
  `test_fit_sharing_target_is_the_s41_reading` and `test_s41_column_pools_seeds_and_classes_under_100` check this.
  Both were mutation-checked: with the fit back on rule 4, or the column grouped at 20, they failed. The knee comes
  from a grid over the measured occupancies, refined by golden section. With fewer than 2 distinct occupancies the
  fit raises an error.

**Fitted on E24** (`fit-params.json`, after bring-up's replica runs; the sealed fit):

| part | parameters | rows | residual |
|---|---|---|---|
| occupancy | a = 0.9931, b = −0.1006 | 38 | rmse 1.99 cores |
| clock | f1 = 3785 MHz, c = 13.13 MHz/core, d = 16.00 MHz per planned call/s | 38 | rmse 63 MHz |
| sharing | g0 = 0.1240, s = 1.325, knee = 0.6140 | 26 | rmse 0.060 |

f1 = 3785 MHz is against E24's measured N = 1 busy clock of 3763 MHz. The model uses its own f(1), which is about
3784 MHz.

The C-state check and the in-sample table that follow were computed before the replica runs, with the pinned points
borrowing the shipped plans (a = 1.0473, b = −0.2829, f1 = 3860 MHz). They are kept as the record of that fit; the
current ones are under [Before the seal](#before-the-seal).

**The C-state check (held out).** For the 7 residency rungs, the table gives the model's clock and p95, predicted
from planned inputs exactly as `predict` computes them, beside the measured values:

| rung | occ (meas) | calls/s meas / planned | C1 % | C1E % | C6 % | MHz meas | MHz M | residual | p95 meas | p95 M |
|---|---|---|---|---|---|---|---|---|---|---|
| A resident N256-info | 0.44 | 5.61 / 6.12 | 0.01 | 4.89 | 72.3 | 3419 | 3380 | +39 | 1.226 | 1.283 |
| A resident N320-info | 0.64 | 6.63 / 7.65 | 0.01 | 6.00 | 60.7 | 3268 | 3260 | +8 | 1.328 | 1.330 |
| A resident N384-info | 0.70 | 8.67 / 9.18 | 0.01 | 6.63 | 56.8 | 3221 | 3140 | +81 | 1.391 | 1.516 |
| A resident N448-info | 0.82 | 10.59 / 10.71 | 0.01 | 7.57 | 46.9 | 3192 | 3020 | +172 | 1.973 | 1.773 |
| A resident N512-info | 0.95 | 11.52 / 12.24 | 0.01 | 6.23 | 28.9 | 3132 | 2900 | +232 | 2.647 | 2.051 |
| B resident N256-pwr | 0.47 | 5.31 / 6.12 | 31.1 | – | 20.4 | 3400 | 3380 | +20 | 1.243 | 1.283 |
| C sbx N1024-pwr | 0.25 | 16.18 / 18.19 | 49.2 | – | 23.5 | 3427 | 3334 | +93 | 1.268 | 1.301 |

**Reading: the clock term fails out of sample above an occupancy of about 0.7.**

- Every held-out residual is positive (+8 to +232 MHz): M under-predicts the clock.
- At occupancies of 0.70 and below, the residuals are +8 to +93 MHz.
- At 0.82 and 0.95 they are +172 and +232 MHz. The measured clock flattens (3192, 3132 MHz) where the linear term
  keeps falling.
- At C's high call rate (16 calls/s) the residual is +93 MHz, with 49% of the time in C1. That is a shallow-state
  share calls/s cannot see.
- On p95 (measured on SPEC §4.1's reading) the held-out rows read 0.00–0.13 high at occupancies of 0.70 and below,
  and 0.20 and 0.60 low at 0.82 and 0.95.

So M's clock term is pessimistic at the boundaries E24 measured. It errs most where the cores fill. SPEC §12 says
M's clock term rests on this proxy, and that E26's own residency captures allow an M2 refit.

## The memory term

N_mem = (MemTotal − reserve − floor − standby depth × standby MiB) ÷ memory per session. This is E24 SPEC §10.2's
formula, with reserve 8192, floor 1536 and standby 2 × 20 MiB (`resource-params.json`).

**sbx: no standby term.** sbx's measured figure is the summed VM memory with the standbys in it, so the 40 MiB is not
subtracted again (`test_sbx_n_mem_does_not_subtract_standbys_twice`).

Memory per session is E24's *measured* VM memory per session. The source is
`experiments/e24-density-model/results/RESULTS.md`, column "VM MiB per session" (summed session-VM memory ÷ N, the
window median). Every row with a valid VM mapping is used, and the median is taken per base point (`MEM_ROWS` in
`predict.py`):

| base point (E24 cells) | resident | sbx (summed, standbys included) | lease |
|---|---|---|---|
| lowduty (C) | 106 MiB (N768 s1, s2) | 20.15 MiB (4 rows) | 39.9 MiB (N512 s2, N768 s3) |
| default (A, B, A′) | 93.75 MiB (20 rows) | 21.0 MiB (15 rows) | 61.7 MiB (10 rows) |

- The `host` arm has no VM, so it has no N_mem.
- D's point has no measured figure, so it gets none. SPEC §7 asks for N_mem only for C′.

## In-sample predictions on E24 (information, not a score)

M is fitted on these cells, so they say only how well it fits. Measured values are from the gap analysis
(`../e24-gap/NOTE.md` §2 and §3): N_max at 1.25 on the per-seed reading, and the pooled crossing N\* with its call
bootstrap.

| cell | arm | M's N\* | M's range | M's label | E24 N_max | in range | E24 pooled N\* (interval) |
|---|---|---|---|---|---|---|---|
| A | resident | 231 | [192, 256] | none | 192 | yes | 242 (201 – >256) |
| A | sbx | 230 | [192, 256] | none | 192 | yes | 230 (193–242) |
| A | lease | 231 | [192, 256] | none | 192 | yes | 244 (220 – >256) |
| B | resident | 231 | [192, 256] | none | 256 | yes | 274 (222–289) |
| C | resident | 774 | [768, 1024] | none | 768 | yes | 863 (<768 – 919) |
| C | sbx | 759 | [512, 768] | none | 768 | yes | 837 (<768 – 937) |
| C | lease | 773 | [768, 1024] | none | 512 (pooled 768) | **no on 512, M one rung high; yes on the pooled 768** | 879 (744–921) |
| A′ | resident | 434 | [384, 448] | none | 448 | yes | 483 (406–494) |
| A′ | sbx | 430 | [384, 448] | none | 448 | yes | 470 (463–483) |
| A′ | lease | 434 | [384, 448] | none | 448 | yes | 499 (480–512) |

Against the pooled N\*, M is low in every cell:

- 0–5% low in A;
- 16% low in B;
- 9–12% low in C;
- 9–13% low in A′ (pinned, no clock term).

At shipped clocks the low bias is mostly the clock term's: its slope is fitted without the high-occupancy rungs, and
the check above shows it under-predicts the clock. In A′, where there is no clock term, the bias comes from the
occupancy term (it over-predicts A′'s active cores, see the seal questions) together with the sharing term's lower
knee (0.61). M labels every in-sample cell `none`, as E24 labelled A′'s fails.

## Current predictions for E26 (unsealed, `predictions-M.json`)

| cell | arm | N\* | N_mem | range | label |
|---|---|---|---|---|---|
| C′ | resident-inf | 2896 | 1710 | [1536, 1792] | memory_host |
| C′ | sbx | 2761 | 8995 | [2560, 3072] | none |
| C′ | lease | 2890 | 4542 | [2560, 3072] | none |
| D | all three | pending | | | needs `midduty`'s planned inputs (bring-up) |
| H | host | 231 | – | [224, 256] | none |

## Before the seal

**2026-12-31: the four prerequisites below are met.** Bring-up's replica runs (`planned.py replica`, corpora copied
from the rig) planned `midduty`, `lowduty-pin2700`, `lowduty` (seeds 1–3) and `pin2700` with `library-pin2700.json`, at
warm-ups 1200 (pin2700 only), 3600 and 7200 s. Every E26 cell's lookup is now `exact`. `fit.py` and `predict.py` were
rerun. A finding for the seal: the equal planned cores of `lowduty` and `lowduty-pin2700` are expected. The driver fills
each recorded call's planned duration with library invocations, so a slower pinned library runs fewer of them, and the
busy share per session barely moves; the clock term carries the difference.

**In sample after the replica runs** (M's N* against E24's pooled N*, the gap analysis's continuous estimate). This
supersedes the in-sample table above, which was computed with the pinned points borrowing the shipped plans:

| cell | arm | M N* | E24 pooled N* | M vs E24 |
|---|---|---|---|---|
| A | resident / sbx / lease | 280 / 278 / 280 | 242 / 230 / 244 | +15 to +21% |
| B | resident | 280 | 274 | +2% |
| C | resident / sbx / lease | 1190 / 956 / 971 | 863 / 837 / 879 | +38 / +14 / +10% |
| A′ | resident / sbx / lease | 432 / 428 / 432 | 483 / 470 / 499 | −9 to −13% |

M is now high at shipped clocks (A, C) and low at the pin (A′). Its E26 predictions:
- D: [512, 640] for all three arms.
- C′: resident [1536, 1792], `memory_host`, N_mem 1710; sbx and lease at the ladder's top (3072).
- H: [256, 288].

Held-out C-state rungs (residual = measured − predicted busy MHz; p95 measured and predicted):

| cell | N | residual MHz | p95 measured | p95 predicted |
|---|---|---|---|---|
| A | 256 | +23 | 1.226 | 1.252 |
| A | 320 | -31 | 1.328 | 1.289 |
| A | 384 | +19 | 1.391 | 1.452 |
| A | 448 | +87 | 1.973 | 1.684 |
| A | 512 | +124 | 2.647 | 1.93 |
| B | 256 | +4 | 1.243 | 1.252 |
| C | 1024 | +130 | 1.268 | 1.29 |

The prerequisites as they were written before bring-up:

**M was not sealable yet.** These prerequisites had to be met first, and every one needs the bring-up replica runs
(`planned.py replica`, commands above), because the corpora are on the rig:

1. **D has no planned inputs.** The `midduty` point has never been planned, so D, M's main score, has no prediction
   at all.
2. **C′'s pinned plan equals the shipped plan.** `lowduty-pin2700` and `pin2700` are `same_as` their base points.
   They need a replica run with `library-pin2700.json`.
3. **lowduty has one seed.** Cell C's and C′'s planned figures come from seed 1 alone (the N = 256 probe of E24's
   sealed model). Seeds 2 and 3 take seed 1's value.
4. **Resident's 7200 s warm-up uses the 3600 s figure.** C′'s and D's resident rungs run at 7200 s, but lowduty is
   planned only at 3600 s, so the lookup takes the nearest.

After those runs, refit (`fit.py`), regenerate (`predict.py`), and re-check the in-sample table before the user rules.

**Seal questions (documented, the form unchanged).**

1. **b < 0.** The occupancy fit gives calls/s a negative weight (−0.28). The cause is cell C, where measured active
   cores run below the planned work share (C N768: about 9.1 measured against 12.3 planned). Because C has the high
   calls-to-work ratio, b absorbs the difference. This may not transfer to D's duty. Candidates:
   - b fixed at 0;
   - a per-point scale on the work share.
2. **The occupancy term does not transfer to the pin, and biases A′ low.**
   - On A′, M over-predicts active cores by up to 10 at N ≥ 320, mostly on seed 1 (5–10 cores high; seeds 2 and 3
     are within −4 to +3). Part of this is the `same_as` planned figures; part is that loaded shipped-clock windows
     run hotter than the pin.
   - This makes A′'s predicted occupancy pass the knee early, and biases A′'s N\* (9–13% low) and C′'s sbx and
     lease N\* low.
   - Candidate: fit the occupancy term on A′ too, with a pin term, once `pin2700`'s real planned inputs exist.
3. **The clock term above an occupancy of 0.7** (the C-state check). A saturating clock term, or M2's refit on E26's
   residency captures, are the candidates.
4. **The sharing intercept g0 = 0.124 is the level of A′'s rows below the knee (occupancy 0.61), on SPEC §4.1's
   pooled reading.** It is about cell C's base (about 0.13). The brief's consumer "E24's per-class N = 1 spread
   from the calibrations" is not a separate input here: g0 carries the base tail. Candidate: a per-arm base from
   each arm's N = 1 long-call p95 (A′: resident 1.010, sbx 1.070, lease 1.056).
5. **Unmodelled:**
   - the lease's real admission budget (`memory_budget`);
   - resident memory growth past the 3600 s at which E24's 106 MiB was measured. C′ runs resident at 7200 s, and
     SPEC §6.1 plans for 106–150 MiB, so resident's N_mem of 1710 may be high.

## The seal package (2026-12-31)

**M, as sealed (`m_sealed`).** `predictions-M.json`, sha256 `8a76e649c4ca6cc9de6264143cf4989716a7f1cbbbf47967c3756133bb539f77`
(predictions.json `M.sha256`), cells D and C′. Its form, fit and inputs are this file's, unchanged by the seal
questions above (the user's ruling: sealed as it is). The bias written into the seal (`M.in_sample_bias`), M's N*
against E24's pooled N*: cell A +15 to +21% and cell C +10 to +38% (M high), cell B +2%, cell A′ −9 to −13% (M low).
`test_shipped_predictions_unchanged_and_extensions_are_the_scripts_output` pins the base file's sha256: predict.py
must regenerate it byte for byte.

**The extensions (`full_sealed`, SPEC §7; ruling R26: each its own file and sha256).** `predict.py` writes both beside
the base file; each names the base file's sha256.

- **H** (`extension-H.json`): the `host` arm, no lifecycle CPU (planned busy cores are the work share alone) and
  guest overhead zero (M has no term that adds one), on cell A's conditions. It is the base file's H cell, the H
  extension's starting point, as it is: N\* 280, range [256, 288], label `none`. That is resident's N\* in A: M
  sees no difference between the host and a VM arm with no lifecycle CPU.
- **X1off** (`extension-X1off.json`): SMT off at the pin, the sharing term at 48 logical CPUs. With SMT off, 48
  logical CPUs are 48 single-thread cores and no two commands share a core. M's chain is kept as fitted: active =
  a × busy + b × calls (single-thread cores, capped at 48), occupancy = active / 48, clock ratio 1 at the pin, and
  A′'s sharing term (g0, s, knee) unchanged. `predict()` takes it only with the host flag `smt_off=True` (with
  `smt=False`, a pin and 48 cores); SMT off without the flag still raises `NotSealed`.

  | X1off, e24-resident, pin2700 | 384 | 448 | 512 | N\* |
  |---|---|---|---|---|
  | predicted worst-group p95 | 1.145 | 1.284 | 1.423 | 432, range [384, 448] |
  | core occupancy | 0.63 | 0.73 | 0.84 | |

  **This extension encodes the hypothesis X1 tests.** It carries A′'s sharing term to SMT off as a function of core
  occupancy alone, so it predicts the same tail with or without a sibling thread: at each N it equals M's SMT-on
  prediction at the pin (`test_smt_off_extension_form`). Under the hyper-thread explanation (SPEC §6.3) the measured
  SMT-off tail at 448 falls below the SMT-on one by more than the SMT-on interval's half-width (X1a); if it does not,
  and LLC misses and DRAM reads are within 10% between settings, the explanation is falsified. M's score on X1off is
  therefore the score of "occupancy alone" against the measured SMT-off rungs.

  **The user's ruling (2026-12-31): the no-effect form is kept as built.** M's X1off and the hand-written X1a make
  opposite predictions for SMT off: M says the tail is unchanged, X1a says it falls below the SMT-on tail at 448.
  X1 decides between them.

## Run

```bash
cd experiments/e26-clock-cells/analysis/clock-model
python3 -I planned.py recorded           # planned_inputs.json from E24's committed planning
python3 -I fit.py --report /tmp/in-sample.json   # fit-params.json; in-sample rows and the C-state check
python3 -I predict.py                    # predictions-M.json (E26 cells, pending items, E24 in-sample), extension-H.json, extension-X1off.json
python3 -m pytest -q .
```
