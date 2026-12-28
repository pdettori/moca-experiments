# E24 report — how many sessions does the metal host hold, and what runs out?

Dates: 2026-12-19 to 2026-12-28. Spec: `e24-density-model/SPEC.md` v0.2 (revisions to 2026-12-27). Predictions:
`e24-density-model/predictions.json`, sealed in three steps: cell A and §9 on 2026-12-19, cell A′ on 2026-12-23
(`ap_sealed`), cells B and C on 2026-12-25 (`capped_sealed`). Rig: the E15/E16 metal host (AWS m7i.metal-24xl, 48
cores / 96 threads, 377 GiB), profile `fresh-metal`, 1024 MiB guests, moca main `55236bf`, kernel 7.0.0-1017-aws held
for the whole run. Generated tables and figures: `RESULTS.md` beside this file.

**Verdict: the host's limit is the CPU clock, not memory and not admission.** In every cell the first rung to fail
does so on the per-class tail rule alone (p95 slowdown > 1.25), with no failed calls, no refusals and memory to spare.
At shipped clocks the three arms hold the same number of sessions: 192 at E15's default duty (9.5%), and 768 at low
duty (1.5%), where the robustness reading shows no arm ahead of another. With the clock pinned at 2.7 GHz every arm
holds 448. E15 metal's 128 was its own stricter rule ("no slower than idle"), not the host's capacity.

## 1. What ran

| Cell | Host | Point (duty) | Arms | Ladder | Warm-up | Rungs run (incl. seeds, repeats) |
|---|---|---|---|---|---|---|
| A | full (377 GiB) | default (9.5%) | resident, sbx, lease | 128–512 | 1200 s | 3 arms to their first failure, seeds 2–3 at the boundary; 5 information rungs (resident, 256–512) |
| A′ | full, clock pinned at 2.7 GHz | pin2700 (default, library re-measured at the pin) | all three | 192–576 | 1200 s | to the first failure, seeds at the boundary |
| §9 | full, turbo off | default | resident | 160, 256 | 1200 s | its own N = 1 calibration and two rungs |
| B | capped (`mem=192G`, 186.5 GiB) | default (9.5%) | resident (by design: SPEC §6) | 128–320 | 1200 s | to the first failure, seeds 2–3 |
| C | capped | lowduty (1.5%, E16's band) | all three | 512–1024 | 3600 s | to the first failure, seeds 2–3 |
| power test | capped | lowduty, default | sbx N = 1024, resident N = 256 | — | as C, as B | one rung each, turbostat every 5 s (information) |

Each cell has its own N = 1 calibration on its host; every rung is judged against its cell's (SPEC §4). Raw rung
directories (calls, samples, worker logs) are kept for the next `data-v*` release; only small files are in git.

## 2. Headline

| arm | A (full) | A′ (2.7 GHz pin) | B (capped) | C (capped, low duty) |
|---|---|---|---|---|
| resident | 192 · robust 192–256 | 448 · 384–448 | 256 · 192–256 | 768 · ≤ 768 |
| sbx | 192 · 192 | 448 · 448 | not in B | 768 · ≤ 768 |
| lease | 192 · 192–256 | 448 · 448–512 | not in B | 512 · 512–768 |

First number: the sealed N_max. Second: the robustness reading (SPEC §11; not sealed): the rung's seeds pooled,
classes under 100 long calls pooled, a bootstrap 95% interval on the worst p95; a range where a rung is within noise.
Every failure is labelled `none` (no host resource ran out) except A′ lease at N = 576 (`cpu`, core occupancy 0.83).

## 3. Why the clock is the limit

**At shipped clocks, a rung fails once its busy clock drops below about 3450 MHz.** The N = 1 calibrations run at
3763 MHz (aperf/mperf 1.57 × 2400). The busy clock in each rung's measured window, at the first failing rung:

| cell | holding rungs | failing rungs | host CPU at the failure | calls in flight | calls/s |
|---|---|---|---|---|---|
| A | 3480–3630 MHz | 3317–3490 MHz | 19–26% | 22–30 | 5–7 |
| B | 3473–3739 MHz | 3300–3327 MHz | 24–28% | 28–31 | 5.5–7.5 |
| C | 3443–3605 MHz | 3307–3443 MHz | 10–15% | 10–18 | 12–18 |

A CPU-bound call at 3.3 GHz runs about 13% slower than at N = 1 before it waits for anything, and the tail crosses
1.25. Host PSI for CPU stays at 0 throughout: the slowdown is the clock and shared cores, not run-queue waiting.

**With the clock fixed (A′), every arm reaches 448**, and the tail then breaks at physical-core occupancy 0.74–0.79,
just below the 0.80 the `cpu` label needs: two hyper-threads sharing a core slow each other before the cores are busy.
Throughput stays linear in N up to the failure (0.022 calls/s per session at default duty).

**Why cell C loses the clock at half A's load** (power test, 2026-12-27, information): at the same busy clock (3430 vs
3410 MHz) the C-like rung drew 277 W with no package-power throttling, the A-like rung 356 W with 1.7% throttling,
against a 385 W limit. So package power is not what limits C. What differs is idle behaviour: C's frequent short calls
(16/s, 89% under 1 s) wake cores about 45,000 times a second, and the cores spend 49% of their time in shallow C1
against 31% in A. Intel counts a core in C1 as active when it sets the turbo bin, so C runs the lower bin of a busier
host at 14% CPU. (Inference from the counters and the documented turbo behaviour; not measured core by core.)

**§9, turbo off.** The sealed check scores out (median slowdown of 10–60 s CPU calls 1.532 at N = 160, 1.539 at
N = 256, against ≤ 1.01 and ≤ 1.03). The method replays the shipped-clock library, so at turbo off (busy clock
2.40 GHz) the N = 1 offset is not additive, the same anchoring A′'s first attempt hit (SPEC §6, revision b). Against
the turbo-off N = 1 median (1.496), the load adds 1.024 at N = 160 and 1.029 at N = 256, against 1.023 and 1.078 with
turbo on (E15): turning turbo off removes most of the slowdown at 256 and none at 160. Information, not a score.

## 4. Memory never binds

Memory per session (summed VM memory ÷ N, window median): resident 88–91 MiB, lease 60–63 MiB, sbx about 20 MiB
(sbx: no standby split, SPEC §11). The capped host (`mem=192G`, 2 GiB per vCPU) keeps at least 155 GiB free in cell B
and at least 89 GiB in cell C, where resident is at its highest count. Cell B holds one rung more than A (256 against
192): the cap does not cost capacity at default duty. Cell C was built to make resident run out of memory; at shipped
clocks the tail limit comes first, at 768.

## 5. Lease in cell C

The sealed N_max puts lease one rung below the others (512 against 768). Pooled across seeds, lease's worst p95 at
N = 768 is the lowest of the three (1.230, against resident 1.237 and sbx 1.243), and all three intervals contain 1.25.
Two causes made two of lease's three seeds land just over the line:

- **Cold starts.** At 1.5% duty a session often idles past lease's 5-minute limit, so its next call restores a VM:
  240–410 lease starts per window, about 2% of the long calls, with slowdown median 1.06–1.13 and p95 1.25–1.36. They
  sit in the tail the rule judges, and the N = 1 correction (a class median) cannot absorb them. Without them, seed
  3's worst class drops from 1.255 to 1.244.
- **Small samples.** Seed 2 fails on `network`, with 21 calls in the window: the rule judges a class with ≥ 20 long
  calls on its own, so its p95 is the second-slowest call.

So lease pays a small, real tail cost at low duty (about +0.01 to +0.02 on the p95), and seed noise at the threshold
turns it into a whole rung. The robustness reading is the one to compare arms by.

## 6. Predictions

| set | cell | resident | sbx | lease |
|---|---|---|---|---|
| hand-written | A | 384–448: out, −3 | 256–320: out, −1 | 320–384: out, −2 |
| hand-written | A′ | 384–448: in | 320–448: in | 384–448: in |
| hand-written | B | 192–256: in | — | — |
| hand-written | C | 1280–1536: out, −2 (label out) | 1280–1536: out, −2 | 1280–1536: out, −3 |
| resource model | A | 512–576: out, −5 | out, −5 | out, −5 |
| resource model | C | 1280–1536: out, −2 | 2560–3072: out | 2560–3072: out |

Claims: "B within one rung of A" holds; "A's resident and lease fail on CPU", "C's resident runs out of memory" and "C's
sbx and lease hold two rungs more than resident" fail. The resource model's crossover duty (4.0%) is not tested: no
cell B or C failure is labelled `cpu` or memory.

## 7. What went wrong in the assumptions

- **C_cpu = 48 cores at a fixed clock** (the resource model). At shipped clocks the turbo bin falls long before the
  cores fill; the model was 5 rungs high in A. At a fixed clock it is 1 rung high (448 against 512–576).
- **"Memory decides at low duty."** It would, on a host whose clock does not fall; on this one the tail limit arrives
  first, at about 15 concurrently active sessions.
- **The planned durations anchor every rule on the shipped clock.** A′ needed its library re-measured at the pin;
  §9 was not given one and reads as out for that reason.
- **Per-seed verdicts at a sharp threshold** turned a 0.02 difference into a rung. The robustness reading
  (pooled seeds, a minimum class size of 100, a bootstrap interval) is the fix, added after cell C and labelled so.

## 8. Incidents and deviations

- 2026-12-24: unattended-upgrades restarted the relay mid-rung (libc6), a rig error on lease's N = 320 in A′; the
  rung was rerun and the apt timers disabled for the rest of E24 (manifest, with the undo).
- A′'s first pinned attempt was stopped and its clock-sensitive library re-measured at the pin (revision b); the
  default point's state it had touched was restored from cal-full's records.
- Cell C's resident and sbx ladders started at 768 (two rungs below their sealed range), so their robustness range has
  no measured `hold` below 768.
- Rig idle time from controller errors (no data affected): 6 h 21 min between B and C, about 10 h after the power test.
