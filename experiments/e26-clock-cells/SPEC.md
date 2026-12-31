# E26 — is the clock the limit? A fixed-clock memory cell, a mid-duty cell, a no-sandbox control, two ablations and a sealed tie

Version: 0.2, 2026-12-29 (v0.1 the same day, revised after review 1; §15 lists what changed)
Status: **Approved by the user 2026-12-29 with the recommended decisions (§16). Not sealed; no measured rung run.**
Parents: E24 (`experiments/e24-density-model/`, merged `cfc9378`; "E24 §n" refers to its SPEC v0.2), E16
(`experiments/e16-low-duty/`), E15 (`experiments/e15-session-density/`). The E24 gap analysis
(`experiments/e26-clock-cells/analysis/e24-gap/NOTE.md`) supplies the pre-seal numbers quoted here.
Rig: E24's host, an AWS m7i.metal-24xl (96 vCPU = 48 cores × 2 threads, 377 GiB, bare metal), at `<RIG_IP>`.
ID note: E25 is taken (the turn-aware lease experiment, rossoctl/moca-experiments#65). This is E26.

---

## 1. The question

E24 found that no host resource ran out in any cell. Every first failure was the 25% tail rule, at a busy clock of
3300–3490 MHz against 3763 MHz at N = 1. Its account of why rests on two inferences and one unsealed reading.
E26 tests each of them, and runs the cell E24 was built for with the clock confound removed:

| | question | what E24 left open | E26 part |
|---|---|---|---|
| Q1 | At a fixed clock, on a 2 GiB/vCPU host at low duty, does resident run out of memory before per-command and lease reach their tail limit? | Cell C was built to answer this; at shipped clocks the tail rule failed first, at 10–15% host CPU | **C′** (§6.1) |
| Q2 | Is cell A's 192 a property of the workload and the clock, or of virtualization? | E24's `control` arm is a null responder: it measures the driver, not the commands | **H**, the no-sandbox arm (§6.2) |
| Q3 | Does the tail at a fixed clock break on hyper-threads sharing a core? | Inference: A′ breaks at core occupancy 0.74–0.79 | **X1**, SMT off (§6.3) |
| Q4 | Do shallow C-states lower the turbo bin at low duty? | Inference: in the power test, cores spent 49% of their time neither busy nor in C6 (turbostat's `CPU%c1`, a leftover share), at 277 W with no throttling | **X2**, C-state settings (§6.4) |
| Q5 | Are the three arms equivalent at A's and C's boundaries, under a rule sealed before the data? | The tie in C rests on SPEC §11's robustness reading, chosen after C's data | **T**, the confirmatory ties (§6.5) |
| Q6 | Can a model predict N_max at shipped clocks from the workload alone? | The resource model (C_cpu = 48 cores) was 5 rungs high in A, 2–7 high in C | **M** (§7), sealed before any E26 rung, tested out of sample on **D**, a new mid-duty cell (§6.6) |

**Not covered here.** The review's weakness 1 (realistic footprints) is E27. Weakness 3's second half (a second
platform) is E28. Weakness 6 (what persists through the workspace) has no part in E26; it is an optional case study
for the user to scope. Weakness 3's "anchored to an idle host at maximum turbo" is addressed by the pin (C′, X1) and
by one information-only reading (§11): cell A's rungs re-judged against an N = 1 anchor taken with every core busy.

## 2. Goals, non-goals, anti-goals

**Goals**
- C′: per arm, N_max and whether resident's first failure is labelled `memory_host`, on the capped host at low duty,
  clock pinned.
- D: N_max at shipped clocks at a duty E24 did not run (about 4%), as M's out-of-sample test and as an empirical
  bracket for E27's crossover.
- H: the no-sandbox arm's N_max and its crossing point N* beside the VM arms', with the smallest capacity difference
  H can detect stated before the run.
- X1, X2: the tail, busy clock and per-core C-state residency at fixed rungs under each setting, against same-week
  baselines, scored against sealed predictions with margins and manipulation checks.
- T: a sealed equivalence test of the arms at A's and C's boundaries, on fresh seeds.
- M: a clock-aware model sealed before the first measured E26 rung, predicting from planned inputs only.

**Non-goals**
- No change to moca. Every VM arm runs E24's moca commit `55236bf` and binaries (§5). The `host` arm adds a rig
  wrapper, not a moca change. Moving to a newer main is decision D2.
- No realistic footprints (E27). E26's resident arm is E24's `resident-inf` (lease level 1, 24 h timeout). It kills
  every process after each command, and the report says so beside every resident figure.
- No new platform (E28).

**Anti-goals**
- **Scoring M on its training data, or on rungs that repeat it.** M is fitted on E24's rungs. T, X2-base and X1's
  SMT-on baselines repeat E24 conditions, so they are in-sample and M is not scored on them (§7).
- **Feeding M the outcome.** M predicts from N, the point and the library. The active cores and C-state shares a
  rung measures are outputs, not inputs (§7).
- **Reading an ablation as a capacity.** X1 and X2 are fixed rungs. A setting that adds headroom is a candidate
  mitigation, not a new N_max, unless a ladder is run for it under its own seal.
- **Reading a failure to separate as equivalence.** T uses an equivalence margin sealed in advance (§4.2).
- **Quoting a number without its rule and clock.** Every N_max carries the rule, the clock (shipped, pinned, SMT off)
  and the host shape beside it.

## 3. Instrument

E24's instrument applies unchanged (driver, command library, labels, judge, chain, per-rung clock check, perf and
occupancy sampling, VM memory against age), except:

| setting | E24 | E26 | why |
|---|---|---|---|
| primary rule | E24 §4.1, per-seed verdicts, majority of seeds | **the session-cluster reading, sealed** (§4) | Q5; review 1 |
| seeds | 1–3 (calibrations 1–5) | **7–9** for T; 1–3 elsewhere | T must not reuse E24's samplings |
| per-core power counters | the power test only | **every measured rung**: `turbostat` every 5 s, per core: Bzy_MHz, Busy%, POLL%, C1%, C1E%, C6%, CoreTmp, PkgWatt; and every cpuidle state's `usage`/`time` from sysfs at window start and end | Q3, Q4: E24 could not separate C1 from C1E or POLL |
| C1E auto-promotion | not recorded | **MSR `0x1FC` bit 1 recorded** at bring-up and before each X2 rung | firmware promotion can override cpuidle's `disable` |
| no-sandbox arm | none (`control` is a null responder) | **`host`** (§5) | Q2 |

## 4. The rule

### 4.1 Holds

**Holds** is E24 §4.1's conditions 1–3 and 5 per seed, unchanged, with condition 4 replaced by a **session-cluster
reading**, sealed as the primary rule:

- **The calls.** Pool the long calls (planned ≥ 1 s) of the rung's seeds. Classes with fewer than 100 pooled long
  calls are pooled into one group. Per group, the p95 slowdown (E24 §4.1's definition).
- **The interval.** A bootstrap 95% interval on the worst group's p95, resampling **whole sessions** (in the
  lowduty and mid-duty points, where traces repeat within a rung, whole distinct traces with all their replays)
  within each seed, then pooling. 1,000 draws, RNG seed 1. Calls in a session share a VM, a phase and a command mix,
  so resampling calls (E24 §11) gives intervals that are too narrow. E24's call bootstrap is still computed and
  reported as information.
- **The reading.** **hold** when the interval's top is ≤ 1.25, **fail** when its bottom is > 1.25, else **within
  noise**. A rung where most counted seeds fail any condition other than 4 reads **fail**. A reading has an
  interval only when at least one seed has at least 2 session clusters in the worst group; otherwise it reads
  **within noise** (ruling R8).
- **Seeds.** A rung that reads `hold` on one seed and would set the bottom of an N_max range is run on two more
  seeds before it counts. Other rungs run one seed, and more if they read `within noise`.
- **N_max** is a range, from the highest `hold` rung to the highest rung that is not `fail`, with every lower rung
  run reading `hold` or `within noise`. **N\*** is the N where the pooled worst p95 crosses 1.25, linear in N between
  the two rungs that bracket it, with a session-cluster bootstrap interval (the gap analysis's method, with
  sessions resampled instead of calls).
- **The labelled rung** is the first rung that reads `fail`. It gets E24 §4.2's label, unchanged.

E24's sealed per-seed verdict is computed on every rung and reported beside the primary, as information.

### 4.2 Equivalence (T only)

Two arms are **equivalent** at a rung when the session-cluster bootstrap 90% interval of the difference of their
pooled worst-group p95 lies inside **±δ, δ = 0.05** (two one-sided tests at 5%). δ is sealed: 0.05 is a fifth of the
rule's 25-point margin, and about the spread between E24's seeds at A's boundary (1.22–1.29 at 256). **An arm is
ahead** when the interval lies entirely beyond ±δ. Otherwise the reading is **inconclusive**, which is reported as
such and is not a tie. The bootstrap resamples the two arms independently (unpaired), the conservative choice since
nothing pairs their sessions (ruling R6).

## 5. Arms

| arm | what runs | as in |
|---|---|---|
| `resident-inf` | E24's: main's lease mode, every lease-only memory step off, 24 h idle timeout | E24 §5 |
| `sbx` | E24's: a fresh microVM per recorded call | E24 §5 |
| `lease` | E24's: shipped lease mode, 300 s idle, the real budget | E24 §5 |
| **`host`** | **no VM.** moca's reference worker (`remote-worker/cmd/worker`, built from `55236bf`) on the host, attached to the same relay and driven by the same driver, with a rig wrapper around each Exec | new |

**The `host` arm, in detail** (decision D3; this is the recommendation).

The reference worker at `55236bf` runs each Exec as a plain `bash -c` in `SH_WORKSPACE_ROOT/<session>`. It has no
chroot, no lease mode and no per-Exec scope, and its banner shows only the workspace root. So the arm puts the rest
in a **rig wrapper**, a root-owned script that the worker runs as its `bash`. For each Exec, the wrapper:

1. **Creates a cgroup.** `systemd-run --scope --slice=e15-host.slice -p CPUQuota=100%`. The 1-core quota is the
   default, because a VM's command can use only its 1 vCPU and `rg`, `git` and compilers are multi-threaded per call.
   A no-quota variant is optional (D3).
2. **Creates namespaces.** A new mount namespace (`unshare -m`) and a network namespace with loopback only (the named
   netns `e26-host`, entered with `nsenter`). The VM arms' guests have no network device on this rig (E24's VMs run
   without egress), so loopback only is the guest's network.
3. **Builds the root.** An overlay over a read-only extraction of the guest image's root filesystem (the image E24's
   golden snapshot was built from), with a per-session upper layer for `$HOME` and caches, and a tmpfs `/tmp`. The
   overlay is one per session, mounted once when the rung seeds the workspaces and unmounted at its end; each Exec
   binds it in its own mount namespace, so a session's overlapping Execs share one mount, as a VM's share one
   filesystem.
4. **Mounts the workspace.** The session's workspace is extracted from the same template as the VM arms' (the VM
   arms use reflinked images; `host` uses a directory copy on the same volume) and bind-mounted where the guest has
   it.
5. **Enters the root** with `chroot`, then `exec bash -c` the command.

`chroot` holds the toolchain constant; it is not offered as isolation. The wrapper logs one start line per process
with its root, slice, quota and namespaces, and the rung's banner check reads that line. Building and testing the
wrapper is development work (§13).

**What `host` measures:** the commands' own CPU work and the host's clock behaviour, without the VMM, the guest
kernel, the virtio paths, restore or teardown. Its N = 1 calibration is its own.

E24's null-responder `control` arm (A2, driver cost) runs once per stage at its top rung, as in E24.

## 6. Parts

Hosts, points and arms are E24 §6's unless stated. Warm-ups follow E24 §7. N = 1 calibrations follow E24 §8.
E24's footprint-drift repeat applies to rungs with a 1200 s warm-up. For 3600 s and 7200 s warm-ups it is replaced by
§6.1's age check.

### 6.1 C′: capped host, low duty, clock pinned

- **Host:** capped (`mem=192G`), clock pinned at 2.7 GHz (`turbo.sh pin 2700000`), E24's per-rung clock check (busy
  clock ≥ 98% of the pin, else halt).
- **Point:** new, `lowduty-pin2700`: E16's (1%, 2%] band (`0790d748…`, 456 sessions, 1.49% duty) with A′'s
  `library-pin2700.json`. The lowduty point already replays the default library (`rig/points.sh`), so A′'s pinned
  library applies as it is.
- **Arms:** `resident-inf`, `sbx`, `lease`.
- **Ladder:** 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072, from two rungs below each arm's sealed range.
  **Warm-up 7200 s for every resident rung**, 3600 s for `sbx` and `lease`. A warm-up step inside resident's own
  curve, at its expected boundary, would put a memory step there.
- **The age check, instead of drift repeats.** A VM's age is bounded by its session's length, not by the warm-up.
  So each resident rung reports the distribution of live-VM ages over the window, and the rung is valid when the
  median age changes by less than 10% from the window's first to last third (stationary). An invalid rung is
  re-run at double the warm-up, once.
- **What Q1 is answered by (sealed):**
  - resident's first `fail` is labelled `memory_host`, or it is not;
  - the order of the three arms' ranges.
  At a fixed clock, `sbx`'s and `lease`'s failures are likely to be labelled `none`, as A′'s were (tails at core
  occupancy 0.74–0.79, below the 0.80 `cpu` label). So their label is reported but is not part of Q1. E27's
  crossover reads `none` as "the tail limit came first".
- **Planning estimate, not the prediction.** Resident: 186 GiB, less the floor and reserves, at 106–150 MiB per
  session, runs out of memory near 1,200–1,700. `sbx` and `lease`: A′'s 448, scaled by duty (about 6×) less sbx's
  lifecycle CPU, gives 2,000–3,000, or the ladder's top. `lease` may first hit its real admission budget
  (`memory_budget`).
- **Checks before C′'s seal** (bring-up items, recorded in `results/bringup/`):
  - **Exec admission at 3072.** Scaled from C's failing rungs (10–18 in flight at 1024), about 30–55 Execs are
    expected in flight at 3072. That is below moca#705's 256 + 64 per relay connection. `WORKER_MAX_CONCURRENT` =
    1024 was only checked to 1024 resident sessions, so the smoke rung checks resident at 3072 for refusals, and the
    limit is raised to 4096 if it binds.
  - **The lease budget.** Live leases at each rung, extrapolated from E24 C's lease records, against the real
    budget, before the seal.
  - **The smoke rung itself.** N = 3072, resident and sbx, unmeasured, 7200 s: 0 refusals, peak in-flight Execs,
    sbx standby memory and VM count, disk use (workspaces and VM state against the 600 GiB volume), and resident's
    VM memory against age to the plateau. If resident has not plateaued by 7200 s, the user rules before the seal.
  - **The distinct-trace share** at every rung, from the driver's plan. It is 0.37–0.41 at 1024 (gap analysis), so
    about 0.15 at 3072. D4 offers the larger ≤ 2% set (1,151 sessions).

### 6.2 H: the no-sandbox control

- **Host:** full, shipped clocks (cell A's conditions). **Point:** default. **Arm:** `host` (§5).
- **Ladder:** 128, 160, 192, 224, 256, 288, 320, 384, 448, 512. Steps of 32 near A's boundary, so that N* has two
  bracketing rungs there. Warm-up 1200 s.
- **Compared with T's same-week A rungs** (§6.5), not with E24's 192.
- **Readings (sealed).** With N*_host and each VM arm's N*_arm, both with intervals:
  - **H1 (workload and clock).** N*_host's interval overlaps every VM arm's. Virtualization costs no capacity that H
    can detect.
  - **H2 (virtualization tax).** N*_host is above an arm's N* with disjoint intervals. The difference, as a share,
    is that arm's capacity tax, and §9's CPU split says where it goes.
  - **H3 (host below).** N*_host is below an arm's N* with disjoint intervals. The wrapper's or the host kernel's
    cost exceeds the VM's. Reported, and investigated before the cell is used for H1 or H2.
  - **Mixed.** Above one arm and overlapping others. Each pair is read separately.
- **Minimum detectable effect.** The gap analysis's N* intervals in A were about ±10%: sbx's was 193–242 around 230.
  So H can detect a capacity difference of more than about 15–20%. It cannot see the measured sbx CPU tax (about 8% per
  unit of work), and the report states that bound as the result if H1 holds.
- **H′ at the pin** (`pin2700`, A′'s conditions, ladder 384–576 in steps of 32, against A′'s 448) is optional, D3.

### 6.3 X1: SMT off, clock pinned

- **Host:** full, pinned at 2.7 GHz, SMT off at runtime (`/sys/devices/system/cpu/smt/control` = `off`; 48 logical
  CPUs, no reboot).
  - **Order:** SMT off, then pin. Unpin, then SMT on, then verify that all 96 policies are back at their shipped
    min/max.
  - **Bring-up dry run on the idle rig:** `turbo.sh` and rung.sh's pin check with 48 CPUs online, against policies
    of offline siblings, and infolib's core occupancy with unpaired `thread_siblings_list`. All with tests.
- **Arm:** `resident-inf`, the arm with no lifecycle CPU, so the comparison is the commands alone. **Point:**
  `pin2700`. Its own N = 1 calibration with SMT off.
- **Rungs:** SMT off at 384, 448 and 512; SMT on (same week, pinned) at 448 and 512. Seeds 1–3 at 448 in both
  settings (paired), and seed 1 elsewhere. LLC misses and DRAM reads (E24's perf set) at every rung, for the
  cache-contention alternative.
- **The test.** If two busy threads on one core make A′'s tail, then with SMT off no two commands share a core. At
  448 (A′ tail 1.14–1.18, core utilisation about 0.6, little run-queue waiting with 48 CPUs) the tail should be
  lower. At 512 run-queue waiting should appear (CPU PSI) and the comparison is confounded, so 512 is information.
- **Sealed predictions:**
  - **X1a:** at 448, pooled over the paired seeds, the worst-group p95 with SMT off is below SMT on by more than the
    SMT-on interval's half-width.
  - **X1b:** with SMT off, CPU PSI `some` p95 at 512 is ≥ 1.0. (With SMT on it was ≤ 0.02 at every E24 rung.)
  - **Falsified:** the hyper-thread explanation is falsified if X1a fails while LLC misses and DRAM reads at 448 are
    within 10% between settings. If they differ by more, cache sharing is named as the alternative.

### 6.4 X2: C-state settings, low duty, shipped clocks

- **Host:** capped, shipped clocks (cell C's conditions). **Point:** lowduty. **Arms:** `sbx`, `resident-inf`.
  **N:** 1024, C's first failing rung. Warm-up 3600 s.
- **Settings** (runtime, through each CPU's `cpuidle/stateK/disable`; no reboot; the builder maps the state names
  the `intel_idle` driver exposes at bring-up):
  - **X2-base:** as shipped, in the same stage.
  - **X2-deep:** POLL, C1 and C1E disabled, so idle cores can only enter C6. POLL must go too: with it on, the
    governor sends idles shorter than C6's target residency to POLL, which counts as busy.
  - **X2-shallow:** C6 disabled, so idle cores stay in C1/C1E.
- **Manipulation check (sealed, gates the reading).** Per setting, the measured residency shares must move as
  intended against X2-base: deep has POLL + C1 + C1E under 5% of idle time; shallow has C6 under 5%. C1E
  auto-promotion (MSR `0x1FC` bit 1) is off during X2, or the check accounts for it. A setting that fails the check
  is reported, and its predictions are not scored.
- **The N = 1 anchor.** Each setting gets one short N = 1 check rung (seed 1, the per-class probe). Its class
  medians are reported beside E24's C calibration, so that C6 exit latency at N = 1 is not read as load.
- **Seeds:** 1 and 2 for every setting and arm.
- **Sealed predictions** (if the manipulation check passes):
  - **X2a:** busy clock deep > base > shallow, each step by more than 30 MHz, for both arms.
  - **X2b:** worst-group p95 deep < base < shallow, each step outside the other's session-cluster interval, for
    both arms.
  - **X2c (the cost):** deep raises the p95 of sub-second calls' added latency by at most the largest exit-latency
    sum that cpuidle declares, × 2.
  - **Falsified:** the C-state explanation is falsified if X2a fails with the manipulation check passed.
- **If X2-deep holds where base fails,** a follow-up ladder (C's, X2-deep, sbx, 1024–1536) may be proposed as a
  mitigation result under its own seal. It is not in this spec's rig time.

### 6.5 T: the confirmatory ties

- **Rungs:** A (full, default, shipped): 160, 192, 256 and 320. C (capped, lowduty, shipped): 512, 768, 1024 and
  1280. All three arms. Rungs 320 and 1280 are run only for an arm whose 256 or 1024 does not read `fail`.
- **Seeds 7, 8 and 9** at every rung. E24 used seeds 1–3 on ladders and 1–5 in calibrations. At N ≥ 456 in C every
  seed replays all 456 traces, so C's seeds are fresh phasings and session-to-slot assignments, not new samples of
  the corpus. T2 is read with that limit.
- **E24's calibrations are reused**, because host, binaries and points are unchanged. Each stage opens with one N = 1
  check rung per arm (seed 1). The stage halts for a ruling if any class median with at least 20 calls differs from
  the live E24 calibration's class median by more than that class's threshold,
  **min(1000 ms, max(50 ms, 3 × B_class))** (the user's rulings, 2026-12-31: the rule, then the 1000 ms cap).
  B_class is the class's N = 1 jitter: the p95 of |added latency − the class median| over the class's calls in the
  probe runs that produced the calibration's class median, pooled. The threshold table
  (`analysis/n1-thresholds.json`, by `analysis/make_thresholds.py`) is committed with the seal. It replaces the rule
  first written here, the largest difference between E24's calibration seeds 1–5, whose seeds have too few calls per
  class.
- **Sealed predictions:**
  - **T1:** in cell A, at 192 and at 256, every pair of arms is equivalent (§4.2).
  - **T2:** in cell C, at 768 and at 1024, every pair of arms is equivalent.
  - **T3:** each arm's N* in A and in C lies inside the gap analysis's call-bootstrap interval for it, widened by
    one ladder step either side (A: resident 242, sbx 230, lease 244; C: 863, 837, 879).

### 6.6 D: a mid-duty cell, shipped clocks

- **Why.** M needs an out-of-sample test at shipped clocks on VM arms, the condition the paper's claims are about.
  E27's crossover needs a measured bracket between E24's 1.5% and 9.5%.
- **Point:** new, `midduty`: the default corpus's sessions with duty in (3%, 5%], extracted with E16's
  `duty_band.py`, its own baselines. The builder reports the band's session count and replayed duty before the
  seal. If the band has fewer than 300 sessions, it widens to (2.5%, 6%] and says so.
- **Host:** capped (`mem=192G`), shipped clocks. **Arms:** all three. **Ladder:** 256, 320, 384, 448, 512, 640,
  768, 1024. Warm-up 3600 s (7200 s for resident, as in C′).
- **What it gives:** N_max, N* and labels per arm. These are M's main score, and the second bracket point for E27's
  measured crossover.

## 7. M: the clock-aware model

A model of N* at shipped clocks, in `analysis/clock-model/`, fitted on E24's rungs and **sealed before E26's first
measured rung**. Its form is the builder's to propose and the user's to approve at the seal. The minimum:

- **Inputs: planned only.** N, the point (its corpus and duty) and the library. The model computes the planned busy
  cores and calls per second from the driver's plan (`analysis/density-model/schedule/`, the Go replica of the
  driver's sampler). It never sees a rung's measured counters.
- **The occupancy submodel.** Active cores as a function of planned busy cores and calls/s, fitted on E24's rungs.
- **The clock term.** Busy clock as a function of active cores and calls/s (the wake-up proxy), fitted on E24's A, B
  and C windows (`experiments/e26-clock-cells/analysis/e24-gap/clock_points.csv`). E24 has per-core C-state residency on only 7 rungs, none
  counted (gap analysis), so those 7 rungs check the proxy and are not fitted. The clock ratio f(1) ÷ f(N) is what
  the clock alone does to a CPU-bound call.
- **The sharing term.** The tail's growth beyond the clock ratio as a function of core occupancy, fitted on A′, where
  the clock ratio is 1.
- **The prediction.** Per cell and arm, N* (the N where the predicted worst-group p95 crosses 1.25), and the ladder
  range of the rung at or below it and the next. For C′ also N_mem (E24 §10.2's formula, with E24's measured
  memory per session).
- **Extensions, each sealed before its part:** SMT off for X1 (the sharing term at 48 logical CPUs), the `host` arm
  for H (no lifecycle CPU, guest overhead zero), and E28's platform inputs. E28's are measured at E28's bring-up as
  a busy-loop sweep of clock against active cores on the idle host, and sealed before E28's first rung.
- **Scored on:** D (the main score), C′, H and X1's SMT-off rungs. In range or out, with signed ladder steps, and N*
  against M's N*. **Not scored on:** T, X2-base or X1's SMT-on baselines, which repeat E24's conditions.
- **M2.** After E26, M may be refitted on E24 and E26 together, as M2, sealed before E28's first rung. M and M2 are
  scored separately on E28.

## 8. Order

The full-host parts first, then one cap reboot, then the capped parts, then the uncap. Each stage ends by restoring
its own settings (unpin, SMT on, cpuidle states enabled) in a trap, also on a failed step.

1. **Bring-up** (only once the user says the rig is free, D1): confirm E24's binaries and hashes, the kernel hold
   and the volume; build and test the `host` wrapper; turbostat and cpuidle capture; the X1 dry run; the X2
   `disable` check on an idle host (writing `disable` changes the residency counters) and the C1E MSR reading; the
   `midduty` extraction.
2. **Seal M**, then the predictions for H's readings, X1 and T's A rungs (§10, `full_sealed`). H's hand-written
   predictions are written from H's calibration, so they are sealed after it (`h_sealed`), before H's first measured
   rung.
3. **Full host:** T's A rungs, then H (calibration, `h_sealed`, ladder), then X1 (the SMT-off calibration, its rungs,
   the SMT-on baselines).
4. **Cap** (`mem=192G`, reboot, E24's checks). Seal the predictions for T's C rungs and X2 (`capped_sealed`). D's
   hand-written predictions are written from D's calibrations, so they are sealed after them (`d_sealed`), before
   D's first measured rung.
5. **Capped, shipped clocks:** T's C rungs, then X2, then D (its calibrations, `d_sealed`, its ladder).
6. **Capped, pinned:** the C′ smoke and checks (§6.1), C′'s calibrations at the pin, C′'s seal (`cprime_sealed`),
   then C′'s ladders.
7. **Uncap,** reboot, record the host as returned. E27's replay may share this cap window (E27 §7).

## 9. Measurements

Every rung keeps E24's record (E24 §11) and §3's per-core turbostat and cpuidle counters. Also:
- **CPU time** per completed call and per session-second, from the arm's cgroups: the per-command CPU tax. It is
  split into guest (the VM's vCPU threads) and VMM plus worker, by reading per-thread `/proc/<pid>/task/*/stat` of a
  random sample of 32 VMs every 60 s. The sampler's own CPU is reported. For `host`, the commands' scopes.
- **Calls/s and work-core-seconds per second** at each N_max and N*. The work is the library's `cpu_ms` of
  completed calls.
- **p95 added latency** in ms per class at every rung.
- **For C′ and D:** memory per session per arm (E24 §11's method and its sbx caveat), the minimum MemAvailable, VM
  memory against age and live-VM age, and the distinct-trace share.

## 10. Predictions

Committed unsealed, approved by the user, then sealed per part before the part's first measured rung:
- **M** (§7), with its code and fitted parameters, before anything else.
- **Hand-written,** per part and arm: an N_max range and N* (C′, H, D), or the predictions of §6.3–6.4, and the
  label. Written from E24's data and the part's calibration.
- **T1–T3** (§6.5) and **H1–H3's** readings (§6.2).

Every deviation after a seal is numbered (E26-D1, D2, …) in `results/E26-REPORT.md`.

## 11. Report

`results/E26-REPORT.md` and a generated `RESULTS.md`, in E24's order, with the sealed figures first and the
unsealed readings labelled. The lead table gives, per part and arm, the N_max range, N*, or the ablation's reading,
with the label, busy clock, core occupancy, host CPU and MemAvailable at the boundary. Then the scorecard for M, the
hand-written set, T and H.

**Information only:** cell A's and D's rungs re-judged against an all-core anchor. This is an N = 1 calibration run
while a busy loop holds every other core busy, so the anchor's clock is the all-core clock, not maximum turbo. It
shows how much of each N_max is turbo headroom.

A short "what this means for E24" section is written only after every part has run.

## 12. Risks

- **The rig is not free.** Another session used it on 2026-12-28. Nothing here runs until the user says so (D1).
- **E24's binaries or kernel may have changed** while the other session used the rig. Bring-up checks hashes. A
  changed kernel or microcode makes T's reuse of E24's calibrations invalid (re-calibrate, about 10 h more).
- **C′'s corpus is thin at the top:** each distinct trace is replayed about 7 times at 3072. The share is reported,
  and D4 offers the larger set.
- **Resident's footprint at C′ may still grow past 7200 s.** The smoke rung's check and the age check bound this. If
  resident is still growing, its N_max is optimistic, and the report says so.
- **The `host` arm's kernel paths differ** (page cache, syscalls on the host kernel). That is part of what H
  measures.
- **The SMT-off host has 48 CPUs for the relay, worker and driver too.** Their CPU is counted (A2) and reported.
- **C-state settings may not take effect** (firmware promotion, the driver). The manipulation check gates X2's
  scoring.
- **M's clock term rests on a proxy** (calls/s for wake-ups). The seal says so, and E26's own residency captures
  allow an M2 refit.

## 13. Rig time and development (estimated)

Rung times are E24's: 40 min at a 1200 s warm-up, 79 min at 3600 s, 139 min at 7200 s; 3.5 h per N = 1 calibration.

**Development (not rig time):** new chain stages (T seeds, H, X1, X2, D, the pinned capped stage with its clock
check), `lowduty-pin2700` and `midduty` in `points.sh`, the `host` wrapper and its tests, the turbostat and cpuidle
capture, the session-cluster bootstrap, M's code, and the 48-CPU fixes. About 3–5 days with reviews, as E24's Tasks
1–11.

| item | rig hours |
|---|---|
| bring-up (hash checks, wrapper, captures, X1 dry run, X2 checks) | 8 |
| T, cell A: ~3 rungs × 3 arms × 3 seeds × 40 min, + 3 check rungs | 20 |
| H: calibration 3.5 + 10 rungs + ~6 boundary seed rungs × 40 min | 14 |
| X1: SMT-off calibration 3.5 + 7 rungs + 4 paired seed rungs × 40 min | 11 |
| cap and uncap, with checks | 1.5 |
| T, cell C: ~3 rungs × 3 arms × 3 seeds × 79 min, + 3 check rungs | 38 |
| X2: 3 settings × 2 arms × 2 seeds × 79 min, + 3 N = 1 check rungs | 18 |
| D: 3 calibrations + ~5 rungs per arm (resident's at 139 min) + boundary seeds | 40 |
| C′ smoke (3072, 7200 s) and checks | 6 |
| C′ calibrations at the pin: 3 × 3.5 h | 10.5 |
| C′ ladders: ~5 rungs per arm (resident's at 139 min) + boundary seeds + `within noise` re-runs | 55 |
| waits, rulings and controller idle (15%; E24 lost about 33 h) | 33 |
| **total** | **≈ 255 h (≈ 11 days on the rig)**, H′ adds about 10 h |

This is about twice v0.1's estimate. D7 orders the parts by value for cost if it is too much.

## 14. Decisions for the user

- **D1. Is the rig free?** And do E24's apt-timer disable and kernel hold (`98-e24-kernel-hold.cfg`) stay for E26?
  Recommended: keep both until E26 (and E27's replay) uncap, then restore.
- **D2. The moca commit.** Recommended: E24's `55236bf` and binaries, so T reuses E24's calibrations and every part
  compares with E24. The alternative, current main, redoes every calibration (+25 h) and breaks the comparison.
- **D3. The `host` arm** (§5): the wrapper with chroot, overlay, per-Exec scope, a 1-core quota by default and a
  network namespace with the guest's egress. Alternatives: no network namespace, with `network` excluded from H,
  sealed; or one container per session (which asks a different question: container versus microVM). Add H′ at the
  pin or not.
- **D4. C′'s corpus.** Recommended: E16's band (456 sessions), for comparability with cell C. The alternative, the
  ≤ 2% set (1,151 sessions), has more distinct traces at the top but a different duty.
- **D5. C′'s clock.** Recommended: the 2.7 GHz pin, as A′, with its library. The alternative is turbo off: 2.4 GHz
  base, which needs a new library (about +4 h) and runs every call about 1.4× slower than shipped clocks.
- **D6. The primary rule:** the session-cluster reading sealed as primary for every part (§4.1) and the equivalence
  margin δ = 0.05 for T (§4.2). Recommended as written. Alternatives: δ = 0.03 (stricter, likely more
  `inconclusive`), or the reading for T only.
- **D7. Scope.** All seven parts (≈ 255 h), or a cut. By value for cost: C′, D, T, H, X2, X1. A cut to C′, D and T is
  about 170 h.

## 15. Changes from v0.1 (review 1, 2026-12-29)

A subagent reviewed v0.1 against E24's spec, report, rig scripts and the gap analysis. Changes:
- **Rule (§4):** sessions (traces, where they repeat) are resampled instead of calls; a `hold` that sets a range's
  bottom needs 3 seeds; N* is added; T uses a sealed equivalence margin instead of "ranges overlap".
- **T (§6.5):** seeds 7–9 (E24's calibrations used 1–5); rungs added (A 160 and 320, C 512 and 1280); old T3, which
  could not fail, is replaced; C's seeds are stated to be re-phasings.
- **M (§7):** planned inputs only; X2-base and X1's baselines are not scored; the new cell D is the main
  out-of-sample test; extensions are sealed per part; M2 for E28.
- **H (§5, §6.2):** the wrapper is specified (the reference worker has no chroot or scope); the quota is the
  default; a network namespace is added; the ladder is finer; every outcome is read; the minimum detectable effect is
  stated; the comparison is with T's same-week rungs.
- **X1 (§6.3):** sealed at 448 with paired seeds and a margin; an SMT-on baseline at 512; LLC and DRAM for the
  cache alternative; the order of the SMT and pin steps, and a 48-CPU dry run.
- **X2 (§6.4):** POLL disabled in deep; a manipulation check gates scoring; the C1E MSR is recorded; N = 1 check
  rungs per setting; two seeds and margins.
- **C′ (§6.1):** 7200 s for every resident rung, an age check instead of drift repeats, `WORKER_MAX_CONCURRENT`
  checked at 3072, the lease budget extrapolated, Q1 restated so that `none` labels cannot void it, and the
  in-flight estimate corrected (30–55).
- **Rig time (§13):** re-estimated with seeds, re-runs, D and waits; development listed apart.
- **Q4's wording (§1):** the 49% is turbostat's `CPU%c1`, a leftover share, not C1 residency.

Changes from the build's final review (2026-12-30):
- **The `host` arm's network (§5):** the network namespace is loopback only, the named netns `e26-host` entered with
  `nsenter`, in place of "the guest's egress rules" and D3's alternative, since the VM arms' guests have no network
  device on this rig; PLAN Task 4's wrapper command is changed to match (`nsenter --net=/run/netns/e26-host --
  unshare -m --fork -- …`, ruling R17).
- **Seals (§8, ruling R28):** H's and D's hand-written predictions are sealed after their calibrations (`h_sealed`,
  `d_sealed`), as C′'s are, which resolves §8 against §10 ("written from … the part's calibration"); M is still
  sealed before everything.
- **The rule (§4, rulings R6 and R8):** the equivalence bootstrap is unpaired; a reading has an interval only when at
  least one seed has at least 2 session clusters in the worst group, else it reads `within noise`.

## 16. Decisions taken (user, 2026-12-29; 2026-12-31)

"Rig is free — for all other questions go with your recommendations."
- D1: the rig is free. E24's apt-timer disable and kernel hold stay until E26 and E27's replay uncap, then are
  restored.
- D2: E24's commit `55236bf` and binaries.
- D3: the `host` arm with the wrapper of §5 (chroot, overlay, per-Exec scope, `CPUQuota=100%`, a network namespace
  with the guest's egress). H′ at the pin: no (not recommended in v0.2; it stays optional for a later ruling).
- D4: E16's 456-session band for C′.
- D5: the 2.7 GHz pin for C′.
- D6: the session-cluster reading sealed as primary, δ = 0.05 for T.
- D7: all seven parts.
- **2026-12-31, the first seal package (PLAN Task 11), the user's rulings:**
  - **M is sealed as it is**, its form and fit unchanged (`analysis/clock-model/`), with its in-sample
    bias written into the seal (predictions.json `M.in_sample_bias`): against E24's pooled N*, cell A +15 to +21%,
    cell C +10 to +38% (M high), cell A′ −9 to −13% (M low).
  - **The N = 1 drift threshold** is min(1000 ms, max(50 ms, 3 × B_class)), B_class from the live calibration's
    probe runs (§6.5). The 1000 ms cap was added after the first package: 20-call p95s of bimodal classes
    (file_ops, shell_read) gave thresholds of 3.6–52 s, so a 4 s drift passed.
    The probe runs of each live calibration are identified read-only on the rig: the generation of `N1-probe-<class>`
    dirs (some renamed `.prev-<ts>` or `.ap-stopped-<ts>` by later calibrations) whose recomputed class medians
    reproduce the live `baseline.json`'s. `analysis/n1-thresholds.json` records the mapping.
  - **The anchor's scope (§11) is confirmed as built:** resident only, and D judged against the default-point anchor.
  - **H's readings:** H1 for each VM arm is the user's sealed prediction (sealed with `full_sealed`).
  - **X1off stays the no-effect form** (A′'s sharing term over 48 single-thread cores). M's X1off and X1a make
    opposite predictions for SMT off, and X1 decides between them.
