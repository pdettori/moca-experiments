# E24 gap analysis: readings on E24's data, no new runs (2026-12-29)

Information only, not sealed. Every reading below was chosen after E24's data was seen. Source: E24's raw rung directories
(`runs/<point>/<arm>/N<n>[-tag]/`, the tree pulled from the rig `<RIG_IP>`), every record counted by the sealed verdicts
(`chain/<CELL>-<ARM>-seeds.json`), plus the information rungs (resident `N256-512-info`, the power test's `N256-pwr`
and `N1024-pwr`). Cell names: A, A′ (pinned 2.7 GHz), B (capped), C (capped, low duty).

Reproduce: `python3 extract.py RAW rungs.json && python3 analyze.py rungs.json .`. It takes about 25 s on a laptop and
reuses E24's `rule.py`, `results_tables.py` and `holds` unchanged. Full tables: `tables.md`; per class: `class_tails.csv`;
clock-model inputs: `clock_points.csv`. The extraction reproduces each record's sealed `worst_tail_p95` and the report's
cell C lease robustness reading (1.230, interval 1.220–1.256).

## 1. Per-command CPU tax

**Same sessions?** Yes, as far as the seed goes. For a given seed, the first trace on each session slot is the same
across arms (89–98% of slots: A N192 s1, A N192 s2, C N768 s2). Later replacements drift with timing. The window's trace
sets overlap with Jaccard 0.66–0.96. The pairs that read 0.25–0.29 have a drift-repeat window on one side
(`*-repeat`, a doubled warm-up), so the windows cover different hours.

**Measure.** The tax is the worker slice's CPU (`slice_cpu_usec`, e15-vms.slice: worker, jailers, VMMs, vCPUs) over the
window, divided by the window's *planned work CPU*. Planned work CPU is Σ planned_dur_ms × the class's CPU share, where
the share is Σcpu_ms ÷ Σrun_ms over the library's invocations, unweighted. That share is an approximation. The ratio
corrects for the session mix, which differs by seed and window; raw host-CPU points do not.

| pair (same cell, N, seed) | pairs | Δ (slice ÷ planned work), median | sign | Δ host CPU points, range |
|---|---|---|---|---|
| sbx − resident | 17 | **+0.08** | 13 positive, 4 negative | −2.3 to +7.1 |
| lease − resident | 16 | ≈ 0.00 | 7 positive, 7 negative, 2 zero | −7.7 to +5.5 |

Per arm, the ratio is resident 0.97–1.21, sbx 1.07–1.43 and lease 0.99–1.13, as rung means. The seed spread within one
arm reaches 0.3 (A N192 resident 1.05–1.36). In raw host CPU the sbx delta is lost in seed noise: resident's seed spread
is 6.5 points at A N256 and 8.0 at A′ N512, against sbx deltas of −2.3 to +3.9 there. At C, sbx even reads −1.1 points
at N768, because its windows held less planned work. **Reading:** per-command VMs cost about 8% more CPU per unit of
replayed work. The sign holds in 13 of 17 seed pairs (two-sided sign test p ≈ 0.05). That is a few host-CPU points at
the boundaries, smaller than seed-to-seed variation, and invisible to the tail rule.

## 2. Continuous capacity (pooled seeds, crossing of 1.25)

Per rung, every seed's long calls are pooled and grouped as in SPEC §11 (classes of 100 or more long calls alone, the
rest pooled), and the worst group's p95 is taken. N* is where that value crosses 1.25, interpolated linearly in N between
the last rung at or below 1.25 and the next rung above it. The interval comes from a bootstrap: calls resampled within
each group at every rung, 1000 draws, `Random(1)`, then the 2.5–97.5% range of N*. A draw with no crossing inside the
rungs that were run is censored (shown as `<` or `>` the ladder end).

| cell | resident | sbx | lease |
|---|---|---|---|
| A | 242 (201 – >256, 7% cens.) | 230 (193–242) | 244 (220 – >256, 15%) |
| A′ | 483 (406–494) | 470 (463–483) | 499 (480–512) |
| B | 274 (222–289) | – | – |
| C | 863 (<768 – 919, 10%) | 837 (<768 – 937, 4%) | 879 (744–921) |

**The C tie holds on this reading.** All three N* fall between 837 and 879, and every interval contains every other
arm's point estimate. The lease's sealed one-rung deficit (512 against 768) does not appear. A′ hints at lease > sbx
(499 against 470, intervals touching at 480–483), but that rests on one interpolation between 448 and 512. A and C have
only two or three rungs per arm, so N* is a straight line between two points.

## 3. Rule sensitivity

N_max on the per-seed majority reading (rule 4's classes of 20 or more, non-tail rules held fixed) and on the pooled
reading. `≥` means censored: every rung that was run holds, so only a lower bound is known.

| cell | arm | 1.10 | 1.15 | 1.20 | **1.25** | 1.30 | 1.40 | 1.50 | 2.00 |
|---|---|---|---|---|---|---|---|---|---|
| A | resident | <192 | <192 | 192 | 192 | ≥256 | ≥256 | ≥256 | ≥256 |
| A | sbx | <128 | <128 | 128 | 192 | ≥256 | ≥256 | ≥256 | ≥256 |
| A | lease | <192 | <192 | <192 | 192 | ≥256 | ≥256 | ≥256 | ≥256 |
| A (info, seed 1, to 512) | resident | <192 | <192 | 192 | 192 | 256 | 320 | 320 | 320 |
| A′ | resident | 256 | 256 | 448 | 448 | 448 | ≥512 | ≥512 | ≥512 |
| A′ | sbx | <192 | 192 | 448 | 448 | 448 | 448 | 448 | ≥512 |
| A′ | lease | <256 | 384 | 448 | 448 | 448 | 512 | 512 | ≥576 |
| B | resident | <128 | 128 | 192 | 256 | ≥320 | ≥320 | ≥320 | ≥320 |
| C | resident / sbx | <768 | <768 | <768 | 768 | ≥1024 | ≥1024 | ≥1024 | ≥1024 |
| C | lease | <512 | <512 | <512 | 512 (pooled 768) | ≥1024 | ≥1024 | ≥1024 | ≥1024 |

The arms separate only at the extremes. sbx is one rung lower at 1.20 in A (128 against 192) and at 1.10–1.15 in A′.
Lease is one rung higher at 1.40–1.50 in A′, the only threshold where an arm leads. The ladders stopped at the first
failure, so every threshold above 1.25 is censored except in A′ and in A's information rungs. Those rungs show that
cell A at shipped clocks gains little from a looser rule: resident reaches 256 at 1.30 and 320 at 1.40–2.00 (seed 1).

## 4. Tails in absolute ms

For each CPU class, p95 excess over N = 1 (observed − planned − m_class) and p95 slowdown, seeds pooled. Shown at each
cell's last holding rung and first failing rung. Every rung is in `tables.md`; every class is in `class_tails.csv`.

| cell, arm, N | build | test | interpreter | vcs | write | short p95 ms |
|---|---|---|---|---|---|---|
| A resident 192 / 256 | 2.0 s / 5.0 s | 9.3 s / 8.6 s | 2.4 s / 4.7 s | 1.7 s (1.18) / 1.8 s (1.27) | 2.6 s / 4.1 s | 110 / 140 |
| A sbx 192 / 256 | 3.5 s / 5.0 s | 12.7 s / 17.1 s | 3.0 s / 6.2 s | 2.5 s (1.20) / 4.1 s (1.28) | 2.3 s / 3.7 s | 126 / 154 |
| A′ resident 448 / 512 | 0.2 s / 2.0 s | 0.9 s / 2.1 s | 0.3 s / 2.2 s | 0.6 s / 1.2 s | 1.2 s / 4.0 s (1.34) | 109 / 154 |
| C resident 768 / 1024 | 4.8 s / 4.7 s | 0.8 s / 2.0 s | 3.0 s / 4.5 s | 1.3 s (1.24) / 1.7 s (1.27) | 1.2 s / 3.2 s | 97 / 116 |
| C lease 512 / 768 | 1.4 s / 6.2 s | 0.6 s / 1.7 s | 1.5 s / 2.9 s | 0.8 s (1.20) / 1.0 s (1.23) | 1.2 s / 1.5 s | 110 / 125 |

Among the CPU classes, `vcs` has the highest p95 slowdown at the boundary in A, B and C, on a p95 excess of only 1.3–4.1 s. Short calls never come near the
250 ms limit: the worst seed's p95 at any counted rung is 196 ms (A′ lease, N576). At the boundary, a slow `test` call
in A takes 9–17 s longer than at N = 1. A reader who prefers an absolute-latency rule would draw the lines elsewhere.

## 5. Capacity in calls/s and work

Seed means at the sealed N_max, and interpolated at N* (§2). Planned work cores = planned work CPU (§1) ÷ window
seconds. Slice cores = the worker slice's measured CPU.

| cell | arm | N_max | calls/s | planned work, cores | slice, cores | N* | calls/s at N* | slice cores at N* |
|---|---|---|---|---|---|---|---|---|
| A | resident | 192 | 4.2 | 11.8 | 14.1 | 242 | 5.3 | 19.1 |
| A | sbx | 192 | 4.1 | 10.6 | 15.0 | 230 | 5.1 | 19.2 |
| A | lease | 192 | 4.2 | 12.7 | 13.6 | 244 | 5.2 | 19.2 |
| A′ | resident | 448 | 10.3 | 29.7 | 28.8 | 483 | 11.4 | 35.2 |
| A′ | sbx | 448 | 9.8 | 30.2 | 33.6 | 470 | 10.4 | 36.1 |
| A′ | lease | 448 | 10.2 | 30.3 | 31.8 | 499 | 12.0 | 37.8 |
| B | resident | 256 | 5.5 | 17.4 | 19.3 | 274 | 6.0 | 20.9 |
| C | resident | 768 | 13.2 | 8.5 | 9.0 | 863 | 14.6 | 10.3 |
| C | sbx | 768 | 12.1 | 7.2 | 8.2 | 837 | 13.3 | 9.6 |
| C | lease | 512 | 7.2 | 5.4 | 5.4 | 879 | 14.8 | 10.1 |

Expressed this way, the host tops out at about 5 calls/s and 19 slice cores in A, and about 14 calls/s but only about
10 cores in C. So low duty is not "more sessions for the same CPU". It is about 2.8× the calls (88% of them sub-second)
at about half the cores. A′'s cores are not comparable with A's cycle for cycle: at the pin every core runs about 1.3–1.4× slower.

## Also exported

- **Distinct-trace share, cell C:** 0.44–0.54 at N 512–768 and 0.37–0.41 at N1024, for every arm (`tables.md`).
- **`clock_points.csv`:** one row per rung record (counted and information) with the busy clock (aperf/mperf ×
  2400 MHz), host CPU, core occupancy lo/hi, PSI, slice cores, calls/s, short-call share, the rule-4 worst p95 (per
  seed, classes of 20 or more) and `worst_p95_s41`, E26 SPEC §4.1's reading (the rung's seeds pooled, classes under
  100 pooled, `cluster.worst_p95`), the same for every seed row of a rung and the target of M's sharing term.
  turbostat columns are filled for the seven rungs that have them. The five information rungs give per-CPU snapshot
  averages over the whole file, including C1%, C1E% and C6% *state residency*. The two power-test rungs give
  window-filtered summaries whose `CPU%c1` is turbostat's *leftover* share, a different quantity. The two are not
  comparable column for column. C1E and POLL residency were captured at shipped clocks only for the information rungs
  (C1E 4.9–7.6%, C1 about 0%). No counted rung has C-state data.

## Caveats

- Everything here is unsealed and post hoc. None of it changes a sealed N_max.
- The CPU-share weights come from the library's invocations unweighted. The driver's real invocation mix per planned
  duration is not reconstructed, so the absolute ratio, which falls below 1 in places, is approximate. The cross-arm
  delta at equal seed is the robust part.
- N* is linear interpolation over 2–6 rungs per arm and carries no information about curvature between rungs.
- A′'s first-rung seed sets differ from the other cells' (single seeds below 448), so its §1 pairs are single
  comparisons.
