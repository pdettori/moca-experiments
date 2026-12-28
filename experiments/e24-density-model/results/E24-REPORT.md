# E24 report — how many sessions does the metal host hold, and what runs out?

Dates: 2026-12-19 to 2026-12-28. Spec: `e24-density-model/SPEC.md` v0.2 (revisions to 2026-12-27). Predictions:
`e24-density-model/predictions.json`, sealed in three steps: cell A and §9 on 2026-12-19, cell A′ on 2026-12-23
(`ap_sealed`), cells B and C on 2026-12-25 (`capped_sealed`). Rig: the E15/E16 metal host (AWS m7i.metal-24xl, 48
cores / 96 threads, 377 GiB), profile `fresh-metal`, 1024 MiB guests, moca main `55236bf`, kernel 7.0.0-1017-aws held
for the whole run. Generated tables and figures: `RESULTS.md` beside this file (its figures' tail panel plots the
robustness reading of §2, not the sealed per-seed p95, which is in its per-rung table).

## Terms

- **Arms.** Three ways moca keeps a session's VM: `resident` (one VM per session, alive for the whole session), `sbx`
  (a fresh VM per command, restored from a snapshot and destroyed after it), `lease` (a VM held while the session is
  active and released after 5 minutes idle; the next call restores one).
- **N, rung, ladder, seed.** N is the number of concurrent sessions replayed from recorded coding-agent traces. A rung
  is one 15-minute measured window at one N, after a warm-up; a ladder is the sequence of N a cell climbs; a seed is a
  different sampling of sessions from the corpus. At the first failing rung the ladder reruns seed 2 at the last
  holding rung and at the failing one, and seed 3 only where those two seeds disagree.
- **Duty.** The share of a session's time spent inside a tool call. E15's default point replays 9.5% (time-weighted
  over the corpus); the low-duty point replays E16's (1%, 2%] band, 1.5%. RESULTS.md's "replayed duty (median)" is
  the median over sessions, which is lower than the time-weighted figure.
- **Slowdown, long calls, the rule.** A call's slowdown is its observed duration ÷ (its planned duration + the
  class's N = 1 overhead). A rung holds when, for every class with at least 20 calls of ≥ 1 s ("long calls"), the p95
  slowdown is ≤ 1.25, sub-second calls gain ≤ 250 ms, no call fails or is refused, and the replay keeps its pace
  (SPEC §4). **N_max** is the largest N that holds (on a majority of its seeds) with every smaller rung run holding
  too.
- **Sealed.** Predictions and the rule were committed before the data they score. Anything marked *unsealed* or
  *information* was chosen after seeing data and is not a score.
- **Labels.** A failing rung is labelled `cpu` if mean physical-core occupancy (lower bound) is ≥ 0.80 or CPU
  pressure (PSI) p95 ≥ 1.0, `memory_host` / `memory_budget` on memory signals, else `none` (no host resource ran out).
- **Core occupancy, busy clock.** Core occupancy is the share of physical cores with at least one busy hyper-thread,
  given as a lower and an upper bound. The busy clock is the mean frequency while busy (aperf/mperf × 2400 MHz) over
  the measured window.
- **Cells.** A: full host, default duty, shipped clocks (turbo on). A′: as A with the clock pinned at 2.7 GHz. §9: the
  spec's turbo-off check. B: the host capped at `mem=192G` (2 GiB per vCPU), default duty. C: capped, low duty. Each
  cell has its own N = 1 calibration on its own host and clock, and is judged against it.
- **E15, E16.** Earlier experiments on this host: E15 measured session density with a stricter rule ("no slower than
  idle", resident 128); E16 the low-duty band.

**Verdict.** No host resource runs out in any cell: every first failure is on the tail rule (one record also had two
calls cut by the run's end, §2), with memory to spare. *Sealed:* every arm holds 192 sessions at default duty with turbo on; at low duty resident and sbx hold 768 and
lease 512; with the clock pinned at 2.7 GHz every arm holds 448. *Robustness reading (not sealed, chosen after cell C's
data):* at low duty all three arms are within noise at 768 and fail at 1024, so no arm is ahead. What limits the host
at shipped clocks is the CPU clock: rungs fail once the busy clock falls into about 3300–3490 MHz. With the clock
fixed, the tail breaks just below the `cpu` label's core occupancy — our inference: hyper-threads sharing cores. E15 metal's 128 was its stricter rule, not the host's
capacity.

## 1. What ran

| Cell | Host | Point (duty) | Arms | Ladder | Warm-up | Rungs run |
|---|---|---|---|---|---|---|
| A | full (377 GiB) | default (9.5%) | resident, sbx, lease | 128–256 | 1200 s | each arm to its first failure, seeds 2–3 at the boundary; information rungs for resident at 256–512 (§3) |
| A′ | full, pinned 2.7 GHz | pin2700 (default corpus, library re-measured at the pin) | all three | 192–576 | 1200 s | to the first failure, seeds at the boundary |
| §9 | full, turbo off | default | resident | 160, 256 | 1200 s | its own N = 1 calibration and two rungs |
| B | capped (186.5 GiB) | default (9.5%) | resident (by design: SPEC §6) | 128–320 | 1200 s | to the first failure, seeds 2–3 |
| C | capped | low duty (1.5%) | all three | 512–1024 | 3600 s | to the first failure, seeds 2–3 (resident and sbx start at 768) |
| power test | capped | low duty, default | sbx N = 1024 (low duty), resident N = 256 (default) | — | as C, as B | one rung each, turbostat every 5 s (information) |

Raw rung directories (calls, samples, worker logs) are kept for the next `data-v*` release; only small files are in
git.

## 2. Headline

| arm | A (turbo on) | A′ (2.7 GHz pin) | B (capped) | C (capped, low duty) |
|---|---|---|---|---|
| resident | 192 · robust 192–256 | 448 · 384–448 | 256 · 192–256 | 768 · ≤ 768 |
| sbx | 192 · 192 | 448 · 448 | not in B | 768 · ≤ 768 |
| lease | 192 · 192–256 | 448 · 448–512 | not in B | 512 · 512–768 |

First number: the sealed N_max. Second: the robustness reading (SPEC §11; *not sealed, its parameters chosen after
cell C's data*): the rung's seeds pooled, classes under 100 long calls pooled, a bootstrap 95% interval on the worst
p95; a rung reads hold, fail or within noise, and N_max becomes a range. "≤ 768" means 768 is within noise and no
lower rung was run (cell C's resident and sbx ladders start at 768). Every first failure is labelled `none` except A′
lease at N = 576 (`cpu`, core occupancy 0.83), a rung that ran only because lease held 512 on seed 1; lease's sealed
first failure in A′ is at 512 (`none`).

Every counted record has no failed call except A′ sbx N = 512 seed 1, which had two calls cut by the run's end
deadline; its verdict fails on the tail rule regardless (§8).

## 3. Why the clock is the limit

**At shipped clocks, rungs fail once the busy clock falls into about 3300–3490 MHz.** The N = 1 calibrations run at
3763 MHz. The busy clock in the measured window, per counted rung:

| cell | holding rungs | failing rungs | host CPU at the failure | calls in flight | calls/s |
|---|---|---|---|---|---|
| A | 3382–3627 MHz | 3317–3490 MHz | 19–26% | 22–30 | 5–7 |
| B | 3473–3739 MHz | 3300–3327 MHz | 24–28% | 28–31 | 5.5–7.5 |
| C | 3443–3605 MHz | 3307–3443 MHz | 10–15% | 10–18 | 12–18 |

It is a band, not a sharp threshold: holds and failures overlap between about 3380 and 3490 MHz, where the seed decides.
At 3300–3400 MHz the clock alone stretches a CPU-bound call by 11–14% against N = 1 (the clock ratio; an expectation,
not a measured median), and the tail crosses 1.25. Host CPU pressure stays near 0 (PSI p95 ≤ 0.02): the slowdown is
the clock and shared cores, not run-queue waiting. In cell A's information rungs (resident, shipped clocks, past
N_max) throughput stays linear in N (0.022 calls/s per session) while the tail grows: 1.23 at N = 256, 1.33 at 320,
1.39 at 384, 1.97 at 448, 2.65 at 512, where it is first labelled `cpu` (core occupancy 0.91).

**With the clock fixed (A′), every arm reaches 448.** That is measured against an idle host at the same 2.7 GHz,
where calls already run about 1.3–1.4× slower than at shipped clocks: A′ shows where the tail breaks once frequency
stops falling, not a way to hold 2.3× the sessions at the same latency. The tail then breaks at physical-core
occupancy 0.74–0.79 (lower bound; 0.83–0.89 upper), just below the 0.80 the `cpu` label needs. *Inference, as sealed
with A′'s predictions:* two hyper-threads on one core slow each other before the cores count as busy.

**Why cell C reaches the band at half A's load** (power test, 2026-12-27; information, one rung per case). The two
rungs differ in arm and duty, so this is a comparison of conditions, not of arms: sbx at N = 1024, low duty, against
resident at N = 256, default duty, both on the capped host. At about the same busy clock (3430 vs 3410 MHz):

| | sbx N = 1024, low duty | resident N = 256, default duty |
|---|---|---|
| busy | 13.9% | 24.5% |
| package power | 277 W, no power throttling | 356 W, throttled 1.7% of the time |
| interrupts per second | 44,859 | 36,165 |
| CPU%c1 (time neither busy nor in a deeper state) | 49.3% | 31.1% |
| CPU%c6 | 23.5% | 20.4% |
| calls/s (sub-second share) | 16.2 (88%) | 5.3 |

*Measured:* package power is not what limits the low-duty rung (277 W against a 385 W limit, no throttling); its cores
spend more time neither busy nor in C6, and take more interrupts. *Inference, not tested core by core:* on Intel, a core in a
shallow C-state still counts as active when the turbo bin is chosen, so many briefly-idle cores lower the bin without
raising busy time. turbostat's C1 figure is a leftover share and C1E/POLL residency was not captured, so the counters
fit this explanation but do not prove it.

**§9, turbo off.** The sealed check scores out (median slowdown of 10–60 s CPU calls 1.532 at N = 160 and 1.539 at
N = 256, against ≤ 1.01 and ≤ 1.03). §9 says a miss means its explanation (turbo loss) is wrong. *Our reading, not
sealed (ruling 2026-12-25):* the check replays the library measured at shipped clocks, so at turbo off (busy clock
2.40 GHz) the N = 1 offset (1.496 on the same calls) is not additive — the same anchoring A′'s first attempt hit
(SPEC §6, revision b). Divided by that N = 1 median, the load adds 1.024 at N = 160 (still above ≤ 1.01) and 1.029 at
N = 256 (just within ≤ 1.03), against E15's turbo-on 1.023 and 1.078. On that reading turbo off removes most of the
slowdown at 256 and none at 160; either way the sealed prediction fails. Both §9 rungs also had failed calls.

## 4. Memory never binds

Memory per session (session-VM memory ÷ N, window median; MiB):

| arm | A | A′ | B | C |
|---|---|---|---|---|
| resident | 92–107 | 85–96 | 88–111 | 106 (N = 768; no valid VM mapping at 1024) |
| lease | 61–65 | 56–62 | — | 39–41 (two of six seed records with a valid mapping) |
| sbx (all VMs, standbys included) | 21–24 | 18–23 | — | 19–21 |

sbx's figure is summed VM memory ÷ N with standby VMs included (its VMs cannot be identified, SPEC §11); resident's
and lease's are session VMs only. At low duty lease holds about 40 MiB per session against resident's 106, because it
releases idle VMs. On the capped host (`mem=192G`) the least memory available in a window is about 155 GiB in cell B
and about 89 GiB in cell C, at resident's highest count. Cell B's resident holds 256 against A's 192, one rung more,
but both read 192–256 on the robustness reading: the cap does not cost capacity at default duty. Cell C was built to
make resident run out of memory; at shipped clocks the tail limit comes first.

## 5. Lease in cell C

*Sealed,* lease's N_max (512) is one rung below resident's and sbx's (768). *Robustness reading,* the three are within
noise at 768: lease's pooled worst p95 there is 1.230, against resident 1.237 and sbx 1.243, and all three intervals
contain 1.25. Two things made two of lease's three seeds land just over the line:

- **Cold starts.** At 1.5% duty a session often idles past lease's 5-minute limit, so its next call restores a VM:
  243–410 lease starts per window, about 2% of the long calls, with slowdown median 1.06–1.13 and p95 1.25–1.36. They
  sit in the tail the rule judges, and the N = 1 correction (a class median) cannot absorb them. Without them, seed
  3's worst class drops from 1.255 to 1.244 (−0.011, the one effect measured directly).
- **Small samples.** Seed 2 fails on `network`, with 21 calls in the window: the rule judges a class with ≥ 20 long
  calls on its own, so its p95 is the second-slowest call.

So lease's cold starts add a little to individual seeds' tails at low duty, but pooled over seeds lease is not worse,
and seed noise at the threshold turned the difference into a whole rung. Per SPEC §11 the report compares arms on the
robustness reading with the sealed figure beside it.

## 6. Predictions

| set | cell | resident | sbx | lease |
|---|---|---|---|---|
| hand-written | A | 384–448 `cpu`: out, −3; label out | 256–320 `none`: out, −1; label in | 320–384 `cpu`: out, −2; label out |
| hand-written | A′ | 384–448 `none`: in | 320–448 `none`: in | 384–448 `none`: in |
| hand-written | B | 192–256 `none`: in | — | — |
| hand-written | C | 1280–1536 `memory_host`: out, −2; label out | 1280–1536 `none`: out, −2 | 1280–1536 `none`: out, −3 |
| resource model | A | 512–576 `cpu`: out, −5 | out, −5 | out, −5 |
| resource model | C | 1280–1536 `memory_host`: out, −2 | 2560–3072 `cpu`: out, −6 | 2560–3072 `cpu`: out, −7 |
| model A vs A′ (information) | A′ | 512–576: out, −1 | out, −1 | out, −1 |

Claims: "B within one rung of A" holds; "A's resident and lease fail on CPU", "C's resident runs out of memory" and "C's
sbx and lease hold two rungs more than resident" fail. The resource model's crossover duty (4.0%) is not tested: no
cell B or C failure is labelled `cpu` or memory. §9: out (§3).

## 7. What went wrong in the assumptions

- **C_cpu = 48 cores at a fixed clock** (the resource model). At shipped clocks the turbo bin falls long before the
  cores fill; the model was 5 rungs high in A. Against A′'s fixed clock it is 1 rung high (information).
- **"Memory decides at low duty."** It might on a host whose clock does not fall; on this one the tail limit arrives
  first, at about 10–18 calls in flight.
- **The planned durations anchor every rule on the shipped clock.** A′ needed its library re-measured at the pin;
  §9 was not given one, which is our explanation (not sealed) of why its sealed check reads as it does.
- **Per-seed verdicts at a sharp threshold** turned a 0.02 difference into a rung. The robustness reading is a
  second view beside the sealed verdicts, added after cell C and labelled so; it does not replace them.

## 8. Incidents and deviations

- **Driver rebuilt twice during cell A** (sha 05fa38c4 → 526240f1 → 7b23a254): first the first-cut fix under
  `--lease-end-reset` (resident), then `--first-cut-unjudged` (lease: a session whose first call is cut by the run's
  end is not judged), with the affected calibrations rerun and an equivalence allowlist for the binary checks. Cell
  A's resident and sbx rungs ran on 526240f1 (resident N = 256 seed 1 on 05fa38c4), under that allowlist; cell A's
  lease and every later cell ran on 7b23a254.
- **`none` halts acknowledged.** The chain halts on every `none` label (SPEC §2). The user acknowledged cell A's; for
  A′, B and C the user pre-approved acknowledgements on a signature (the clock check passed for A′; core occupancy
  < 0.80; only the tail rules failed; disk flat; for B and C no memory pressure), applied by a watcher. On 2026-12-24
  the user widened it to allow calls cut by the run's end deadline (A′ sbx N = 512 seed 1). Anything else halted for
  the user.
- **A′'s first pinned attempt** was stopped and its library re-measured at the pin (revision b); the default point's
  state it had touched was restored from the full-host N = 1 calibration's records.
- **2026-12-24:** unattended-upgrades restarted the relay mid-rung (libc6), a rig error on lease's N = 320 in A′; the
  rung was rerun and the apt timers disabled for the rest of E24.
- **Host changes, each in the manifest with its undo:** the data volume grown from 300 to 600 GiB (F2, before cell
  C), the kernel held on 1017, the cap applied and removed (two reboots), and E15's `setup.sh` rerun after each reboot
  (the relay is a transient unit, and `e15.slice` is sized from the host's memory).
- **Rig idle time** from controller errors and waits (no data affected): about 14 h around the 2026-12-19 calibration,
  about 2.5 h in cell A, 6 h 21 min between B and C, and about 10 h after the power test.
