# E24 — how many coding-agent sessions does the host really hold, and what runs out first?

Version: 0.2, 2026-12-17
Status: **Approved by the user 2026-12-17; code for PLAN Tasks 1–11a built, rig stages pending.** Replaces v0.1
(2026-12-16, `dd818a3`: a prospective test of the density model at the `long` point). v0.1's purpose, points and code
choice are withdrawn (§14); its rig scripts are reused, and its records are under `results/v0.1/`. `PLAN.md` is the
v0.2 plan.
Parents: E15 (`experiments/e15-session-density/`; metal procedure in its SPEC §13), E16 (`experiments/e16-low-duty/`),
E17b (`experiments/e17-lease/`), E21 (lease free-page-reporting order). "E15 §n" refers to E15's spec.
Rig: the E15 metal host, an AWS m7i.metal-24xl (96 vCPU = 48 cores × 2 threads, 377 GiB, bare metal, 1-vCPU guests).

---

## 1. The question

**On a 96-vCPU host, how many concurrent coding-agent sessions does each sandbox arm hold before a host resource,
CPU or memory, runs out, and which one runs out first?** Asked on the host as it is (4 GiB per vCPU) and on the same
host capped to 2 GiB per vCPU, at the corpus's own duty cycle and at a low one.

### 1.1 Why: E15's 128 is not the host's capacity

E15 metal's sealed result, resident ∞ N_max = 128, is read as the host's capacity, and it is not one. At the first
failed rung (N = 160) host CPU was 12% mean, CPU PSI ~0, MemAvailable ≥ 357 GiB, with 0 failed calls and 0
refusals. The rung failed E15 §8 condition 4: p95 excess 453 ms against a limit of 379 ms, where the limit is 3× the
N = 1 jitter (B = 126 ms). In elapsed time that is 10–60 s calls running a median 2.3% slow. The re-analysis
(2026-12-17, E15 metal raw `data-v1`, resident ∞ N = 16 to 448) shows what the slowdown is, and what it is not:

| reading | what it shows |
|---|---|
| sub-100 ms calls: p95 added latency 31–79 ms at every N from 16 to 448 | no queue or gate in the Exec path (driver, relay, worker, guest agent): those calls make the same trip and do not slow |
| in-flight Execs at N = 160: mean 19, max 32 | far below `WORKER_MAX_CONCURRENT` = 256 and the 256 + 64 per relay connection |
| `wait` calls (≥ 10 s sleeps, no CPU): ratio 0.998 at every N | the slowdown lives only in work that executes on a CPU |
| CPU-executing classes (interpreter, build, test, opaque, vcs, write): 1.03–1.05 at N = 160, 1.10 at 256, 1.19–1.25 at 448, all together | a per-core speed loss, not disk (I/O-heavy classes slow no more; disk read ≤ 11 MB/s) |
| turbo ratio (aperf/mperf) 1.58 idle → 1.42 at N = 256 → 1.34 at 448 | predicts 1.11× and 1.18×, against the 1.10× and 1.19× measured |
| p95 slowdown of calls ≥ 1 s: 1.05 (N 160, CPU 12%) → 1.24 (448, 43%) → 1.75 (512, 54%) | a smooth rise from turbo loss, then a break near 50% host CPU, where 48 physical cores are busy and commands start sharing a core with a sibling thread |

So E15's 128 answers "no slower than idle", and the host's CPU was nowhere near full. E16's 1024 at 1.49% duty was
not a capacity either: its resident failure was the run-end burst (moca#705, fixed 2026-11-16), and with
staggered end-sessions both arms held 1536, the ladder's top.

## 2. Goals, non-goals, anti-goals

**Goals**
- Per arm and cell (§6): N_max under the rule of §4, and **the resource that ran out** at the first failed rung.
- The curve behind each N_max: slowdown, host CPU, physical-core occupancy, memory, against N.
- The memory case (§6, cell C): on a 2 GiB/vCPU host at low duty, resident ∞ runs out of memory while SBX and the
  lease run further, and by how much.
- A check of the frequency explanation of §1.1 (§9).
- A sealed test of a resource-level density model (§10.2) beside the hand-written predictions (§10.1), each scored
  on its own.

**Non-goals**
- No change to moca. Every arm runs current moca main (§5), configured by worker and driver settings only.
- No test of v0.1's tail model (`N_tail`, fitted to E15's absolute-ms rule). Its code stays in
  `analysis/density-model/` and may be run against E24's data afterwards, as information.
- No `long`, `no-infra` or mem512 point. E15 predictions 4 and 5 stay untested.

**Anti-goals**
- **A headline N_max with no resource behind it.** If a cell's first failure has neither a CPU nor a memory label
  (§4.2), that is a finding like E15's 128: the cell's ladder stops, the cause is investigated and reported before
  the next cell runs, and the headline says "no host resource ran out".
  - Once the cause is investigated, and with the user's OK, the controller acknowledges it for that (cell, arm). The
    acknowledgement is a file `none-ack-CELL-ARM` holding the reason, recorded in the rig manifest.
  - Later `none` failures of that cell and arm then count as ordinary failures, for the step-down and the seeds,
    without halting. The label stays `none` in every record.
  - Any other cell or arm still halts (user decision 2026-12-20).
- A result set by a rig cap (workspaces, disk, the run cap, admission, the driver's timeout) instead of the host.
  The lease's admission budget is not a rig cap: it is how the lease ships (§5).
- More than one N_max per cell. E15 reported four (sealed, abs, 1 s, CPU), and that is part of what confused readers.

## 3. Instrument

E15's instrument (driver, command library, corpus extraction, rig scripts) and metal procedure (E15 §13) apply,
with v0.1's E24 rig scripts (sync, run chain, pull), except where this document says otherwise. Changes:

| setting | E15 metal | E24 | why |
|---|---|---|---|
| holds rule | E15 §8, condition 4 in absolute ms | §4 | §1.1 |
| per-call timeout | planned + 120 s | **max(planned + 120 s, 1.5 × planned)** | E15's CPU-only climbs stopped on one ~1,000 s call at +11% (resident ∞ N = 448), a driver limit |
| end-session Execs | sent together at run end | staggered (`--end-session-defer`, E16) | the run-end burst is a driver artefact (E16 §5) |
| `SH_MAX_RUNS` | 2048 | **4096** | resident holds one run per session; cell C reaches 3072 |
| `SH_MAX_COMMITTED_MB` | 1 TiB | **4 TiB for `resident-inf` and `sbx`; the real budget for `lease`** (§5) | the budget charges a full 1 GiB per VM, so for resident and SBX it would bind before the host (E15 §7.2, E16); the shipped lease saves memory through it (§5) |
| `WORKER_MAX_CONCURRENT` | 256 | **1024** | must never bind; checked at bring-up that resident sessions above it are not refused |
| host-floor `SH_HOST_MEM_FLOOR_MB` | 1536 | 1536 | the memory limit for every arm (E15 §7.2) |
| perf counters | climb rungs only | **every measured rung** (`perf stat -a`, 60 s every 300 s: IPC, LLC miss, aperf/mperf, DRAM read) | §9 and the CPU label |
| physical-core occupancy | not measured | **every sample** (§4.2) | host CPU % counts threads, not cores |
| CPU frequency | turbo on | turbo on, except §9 | turbo is how the host really runs |

## 4. The rule

### 4.1 Holds

The host **holds** N sessions in an arm when, over the rung's window, all of these are true:

1. **No call fails** (E15 §8.1). A call cut by the per-call timeout of §3 is a failed call.
2. **No call is refused** (E15 §8.2): no host-floor, budget, `busy`, `queue full` or `RESOURCE_EXHAUSTED` refusal,
   no OOM kill.
3. **Sessions keep their pace** (E15 §8.3 unchanged): median class pace ≤ 10%.
4. **Long commands, at most 25% slow in the tail.** Per call planned at ≥ 1 s, slowdown = observed ÷ (planned +
   m_class), where m_class is the class's median added latency in the arm's N = 1 probe (E15 §8.4). "Planned" is the
   call's planned duration less its idle tail, `planned_dur_ms − tail_ms`, as E15's `added_ms` computes it.
   `tail_ms` is 0 in every record since one recorded call became one Exec (E15's Task 8a), so this is the planned
   duration. For each class
   with at least 20 such calls in the window, the **p95 of slowdown is at most 1.25**. Classes with fewer than 20
   are pooled into one group, judged the same way.
5. **Short commands, at most 250 ms added in the tail.** Over all calls planned under 1 s, the p95 of (observed −
   planned − m_class) is at most 250 ms.

Why these numbers (user decision 2026-12-17): at 9.5% duty about 90% of a session is the model thinking, so a 25%
slower command costs the session about 2–3% of its time. And on E15's data the 1.25 tail falls where the curve breaks,
at physical-core saturation (§1.1), so the limit lands on the host's CPU, not on noise. Sub-second commands are felt
in milliseconds, so they keep an absolute limit.

N_max for a cell is the largest N on its ladder that holds with every smaller rung run holding too. Seeds:
v0.1's D4 (b) stands (the last hold and the first failure each also run seed 2, a third seed on disagreement,
majority decides). E15's footprint-drift repeat (sum of VM memory, > 10% over the window → repeat at the doubled
warm-up with K doubled) and its grace-end re-run rule apply.

E15's condition 4 is computed on every rung and shown in the per-rung table, for continuity. It is not a verdict
and not a headline.

### 4.2 What ran out

The first failed rung of each cell gets exactly one label:

- **memory (host)**: a host-floor refusal, an OOM kill, a `memory.events` max or oom on the worker slice, or
  MemAvailable within 2 GiB of the floor at any sample in the window.
- **memory (moca budget)**: not memory (host), and a `memory-budget` refusal. Only the `lease` arm can get it (§3).
  It means moca's admission budget was full with nothing idle left to evict.
- **CPU**: not memory, and over the window either the mean physical-core occupancy is ≥ 80% or the p95 of CPU PSI
  `some avg10` is ≥ 1.0.
- **none**: neither. See the anti-goal in §2.

**Physical-core occupancy** is the share of the 48 cores with at least one thread busy, from the per-CPU counters
and `thread_siblings_list`. Sampled per-thread busy fractions bound it: the larger sibling's fraction is a lower
bound, the sum capped at 1 an upper bound. Report both. The label uses the lower bound. (The exact method is left to
the builder; the bounds are the minimum.)

## 5. Arms, all on current moca main

| arm | what runs | settings |
|---|---|---|
| `resident-inf` | one VM per session for its whole life | **main's lease mode with every lease-only memory step off** (user decision 2026-12-17, replacing a port of E15's 753-line resident patch): idle timeout 24 h (`SH_LEASE_IDLE_CEILING_S` = `SH_LEASE_IDLE_DEFAULT_S` = 86400, driver `--idle-timeout-s 86400`), `SH_LEASE_CACHE_DROP_S=0`, `SH_LEASE_FPR_ORDER=kernel`, `SH_LEASE_RECLAIM_FREE_MB=1` (so the host floor refuses before lease reclaim evicts), never-binding budget; standby depth 2 (the stock worker refuses 0) |
| `sbx` | a fresh microVM per recorded call | main as shipped; standby depth 2 |
| `lease` | shipped lease mode, with E21's lower free-page-reporting order (#1322) | main's shipped lease defaults, the idle timeout as E17b `ship-300` (300 s); standby depth 2; **the real admission budget**, host RAM less the reserve, as E17b ran its lease arms (E17b SPEC §7) |
| control | no sandbox, once per point at its top rung (A2) | driver only |

Guest RAM 1024 MiB, 1 vCPU, in every arm. One moca commit for all arms, fixed at bring-up and recorded with each
binary's hash. zram (E19) is not on main and is not in the lease arm. `resident-300` and E17b's `ship-300` on its
old code are not run.

**Memory handling per arm** (user decision 2026-12-17).
- **The guest.** Every arm boots main's golden snapshot, which carries the reporting-only balloon (`ab0c0358`,
  balloon-fpr-v1). So every guest reports freed memory to the host at the kernel's order.
- **`resident-inf`** gets that and nothing more: no page-cache drop and no lower reporting order. It is the plain
  "VM kept for the session". E15 §7.2's "no guest-side reclaim" no longer holds on main, because of the balloon.
- **`lease`** adds what ships with it: the 30 s page-cache drop, the lower reporting order (`e2e0088c`), and, through
  the real budget, eviction of idle leases, idle-longest first, before any refusal (`remote-worker/internal/vmpool/
  budget.go`, `admitOrEvictAtLocked`). An evicted lease restarts cold on its next call, and that cost shows in rule 4.
- So the gap between `resident-inf` and `lease` is the lease's memory saving as shipped, and that gap is what cell C
  measures.

**A resident VM ends with its session.** In lease mode there is no end-session Exec, so when a session ends the
driver sends LeaseControl `reset` on its workspace (new flag `--lease-end-reset`), the lease-mode equivalent of E15's
end-session Exec. Sessions still live at the run's end are reset after the grace, staggered as in E16. The `lease` arm
does not reset: its leases end by their 300 s idle timeout, as shipped.

**Resident as a lease, guarded.** Every `resident-inf` rung checks the worker's start banner for the settings above
and refuses to start the driver on any mismatch. After the rung, any lease eviction, reclaim, idle expiry or cache
drop in the worker's counters makes the rung a rig error, not a verdict. What still differs from E15's resident
arm: two warm standbys instead of none, and the per-session token handshake that `lease` pays too. The bring-up
smoke rung (§8) compares `resident-inf` with E15's N = 8 resident record on **latency** (window calls and p95 within
E15's rung-to-rung spread). Memory per VM is expected to differ from E15's because of the balloon. It is reported,
not judged.

## 6. Hosts, points and cells

**Hosts.**
- **full**: the m7i.metal-24xl as it is, 377 GiB, 3.9 GiB per vCPU.
- **capped**: the same host booted with `mem=192G` on the kernel command line, 2 GiB per vCPU. This is the shape of
  AWS's compute-optimized `c7i.metal-24xl` (96 vCPU, 192 GiB, the same Sapphire Rapids generation). The cap is at
  boot, so the kernel, the host's page cache and the stack live inside it as on a real c7i. A cgroup cap would leave
  them outside.
  - Before the cap, `numactl -H` must show one NUMA node. If there are two, `mem=` would leave one socket without
    local memory, and the cap moves to a per-node method (left to the builder) or stops for a user ruling.
  - The cap and its undo go in the rig manifest. After the reboot, MemTotal is recorded and the floor of §3
    re-checked.

**Points.**
- **default**: E15's corpus, `24050ae8…`, 4,147 sessions, 9.54% duty.
- **lowduty**: E16's band (1%, 2%], `0790d748…`, 456 sessions, 1.49% duty. At N above 456 sessions replay more than
  once (E16 §3.1). Every rung reports its distinct-trace share and replayed duty.

**Cells.**

| cell | host | point | arms | expected to run out first |
|---|---|---|---|---|
| **A** | full | default | `resident-inf`, `sbx`, `lease` | CPU, every arm. Resident's N_max is the replacement for E15's 128 |
| **B** | capped | default | `resident-inf` | CPU. Shows the cap does not matter at 9.5% duty |
| **C** | capped | lowduty | `resident-inf`, `sbx`, `lease` | memory for `resident-inf` (~1,200 sessions at ~150 MiB/VM); CPU or ladder top for `sbx` and `lease` |
| **A′** | full, **clock pinned at 2.7 GHz** | `pin2700` (default's corpus, the library re-measured at the pin) | `resident-inf`, `sbx`, `lease` | CPU, at physical-core saturation. Added 2026-12-20, clock revised 2026-12-22, library and point 2026-12-22b (below) |

Planning estimates, not predictions: on the capped host memory and CPU cross near 4% duty. Above it CPU runs out
first, below it memory does.

**Cell A′, added 2026-12-20 (user decision).**
- **What happened.** Cell A's first rung, `resident-inf` at N = 256, failed rule 4 alone, labelled `none`:
  - `vcs` p95 slowdown 1.286, `write` 1.236;
  - host CPU 26%, core occupancy 0.50, PSI 0;
  - no failed calls or refusals, disk latency flat.
- **The cause is the clock.** aperf/mperf was 1.36–1.42 against 1.58 idle, 11–15% fewer cycles per second. Every
  CPU-executing class's median moved together (1.10–1.16), while `wait` stayed at 1.001 and IPC at 4.4–4.6.
- **What it falsified.** §4.1's reasoning that the 1.25 limit lands at physical-core saturation came from E15's
  pooled tail. The per-class p95 is stricter and binds on the turbo clock first, at about a quarter of CPU.
- **What A′ is for.** Cell A, as sealed, measures the host at shipped clocks. Cell A′ runs the same corpus, arms and
  ladder (in its own point since revision b, below) at a fixed clock (first written as turbo off; pinned at 2.7 GHz since 2026-12-22, below). Its N = 1
  calibrations are its own, at the same clock, so slowdown is measured against an idle host at the same clock. The
  limit should then fall where the cores are shared: the "saturate CPU" reading.
- **If A′'s first failure is also labelled `none`,** something other than the clock binds below core saturation.
  That is investigated under the §2 anti-goal.

**A′'s clock, revised 2026-12-22 (user decision, before A′'s seal and its first step).** A′ runs with the clock
pinned at **2.7 GHz** (`turbo.sh pin 2700000`: every cpufreq policy's `scaling_min_freq` = `scaling_max_freq`), not
turbo off. Turbo stays enabled. The pin is set before A′'s calibrations and released (`turbo.sh unpin`) after its
last step, also on a failed step.
- **Why not turbo off.** Base clock (2.4 GHz) is guaranteed but runs every call about 1.4× slower than shipped
  clocks, so A′'s latencies would say little about a real host.
- **Why 2.7 GHz.** Measured on the idle rig after cell A (busy loops, turbostat): all 96 threads busy at 2833 MHz,
  48 one per core at 2996 MHz, both at the 385 W package power limit; maximum 3800, base 2400. Real code can draw
  more power per cycle than a busy loop, so the pin sits about 5% under the all-thread value.
- **What the information rungs showed** (resident, shipped clocks, seed 1, after cell A; information only, no N_max):
  completed calls per session flat at 0.021–0.024/s from N = 256 to 512; worst p95 1.23 → 1.33 → 1.39 → 1.97 →
  2.65 at 256, 320, 384, 448, 512; busy clock 3428 → 3148 MHz; core occupancy (hi) 0.45 → 0.99, labelled `cpu` only
  at 512; host CPU PSI 0 at every rung. The tail beyond the clock ratio grows with core sharing, sharply past 384.
- **The clock check.** After each A′ ladder rung, the window's mean aperf/mperf × the base frequency (cpu0's
  `base_frequency`) is the rung's busy clock. Below 98% of the pin (2646 MHz), the rung is still recorded, and A′
  halts: the clock was not fixed, so the result is not the fixed-clock reading. It is investigated and reported, and
  the user rules before A′ goes on. Each A′ calibration and rung also checks `turbo.sh status` shows the pin.
- **The §9 check is no longer part of A′.** It runs as sealed, turbo off, in its own stage after A′, with its own
  N = 1 baseline (§8, §9).

**A′'s library, revision 2026-12-22b (user decision, before A′'s seal).** A′ replays a command library re-measured
at the pin, in its own point `pin2700`.
- **What was found.** The first pinned calibration (resident, then stopped) showed every rule anchored on planned
  durations, and the planned durations come from the library's `run_ms`, measured at shipped clocks. At the pin,
  CPU-bound classes ran 1.31–1.41× planned at N = 1 (wait 1.00). The rule's N = 1 correction m_class is additive,
  so long CPU-bound calls read slowed with no load: at N = 1, a 176 s `build` call 1.23 and a `lint_check` call 1.29.
  A per-class ratio over-corrects (0.71–0.88), because calls in a class differ in CPU share. The per-call timeout
  (1.5 × planned above 240 s) and the 250 ms sub-second limit sat on the same anchor. Cell A is not affected: at
  shipped clocks N = 1 runs at 1.00 of planned.
- **The fix.** E15's `measure_library.sh` re-run at the pin (`rig/measure-pin.sh`, with a shipped-clock control that
  reproduced E15's metal library within 1.5% per class); `library/library-pin2700.json` is E15's metal library with
  the pinned `run_ms`/`cpu_ms` (`results/library-pin/`). The driver then fills each call's planned duration with
  invocations measured at the clock they run at, so N = 1 is again about 1.00 of planned and §4's rule, the
  timeout and pace apply unchanged.
- **What it changes.** A′'s calls keep cell A's corpus, schedule and durations, and so about cell A's CPU-seconds per
  call, with fewer cycles each. A′ reads "the same work in CPU time, at a fixed clock".
- **The point.** `pin2700`: the default corpus and template, `library-pin2700.json`, E24's three arms and control. Its
  library is in its settings, so its point signature, baselines and run directories are its own; cell A's are not
  touched. A′'s calibrations and ladders run at `pin2700`, only while pinned.

## 7. Ladders and warm-ups

| cell | ladder | start | warm-up | why |
|---|---|---|---|---|
| A, B, A′ | 128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024 | two rungs below the sealed range's low end | 1200 s (E15 metal) | CPU decides; E15's warm-up keeps windows comparable |
| C | 512, 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072 | two rungs below the sealed range's low end | **3600 s**; drift repeat at 7200 s with K doubled | resident VMs grow for 1–3 h (E16 long rung: plateau ~150 MiB). A 1200 s warm-up sees VMs ≤ 55 min old, undercounts resident memory, and flatters resident ∞ |

A cell's ladder runs to its first failure or its top. An N_max at the top is reported censored (≥).

## 8. Procedure

1. **Bring-up.** Fix the moca commit; build all arms from it; apply §3's and §5's settings, with the banner checks;
   smoke each arm at N = 8 on the full host.
2. **Calibration, full host.** N = 1 per arm at default (seeds 1–5 and the per-class probe, as E15 metal): the class
   medians m_class.
3. **Predictions** (§10), then the seal.
4. **Cell A**, then **cell A′** (§6), with the clock pinned at 2.7 GHz for the whole cell (its own N = 1
   calibrations, then the seal of `cells.Ap`, then its ladders) and unpinned afterwards. Then the **§9 check**, in
   its own stage: turbo off, its own resident N = 1 calibration, rungs 160 and 256, turbo restored.
5. **Cap**: NUMA check, `mem=192G`, reboot, MemTotal and floor check.
6. **Calibration, capped host**: N = 1 for `resident-inf` at default, and for all three arms at lowduty.
7. **Cell B**, then **cell C**.
8. **Uncap**: remove `mem=`, reboot, record the host as returned. The rig is left as the manifest says.

## 9. Frequency check

On the full host, `resident-inf` at default, with turbo off (`intel_pstate/no_turbo` = 1; the builder first checks
that the driver is `intel_pstate`, and otherwise pins the frequency with `cpupower`). An N = 1 calibration with turbo
off, then N = 160 and N = 256, seed 1 each. Prediction, sealed with §10: the median slowdown of CPU-executing calls
of 10–60 s is ≤ 1.01 at 160 and ≤ 1.03 at 256 (turbo on, E15: 1.023 and 1.078). If it is not, the §1.1 explanation is
wrong, and the report says so. Hyper-threading and cache sharing are then the named suspects, not tested here.
This check is information: it changes no N_max. Cell A′ (§6) reads a fixed clock across every arm and up its ladder,
pinned at 2.7 GHz rather than turbo off (revised 2026-12-22), so it shares no step with this check.

## 10. Predictions

Two sets, sealed together in one commit before any measured rung, and scored separately in `RESULTS.md`. Both are
committed unsealed first; **the user approves, then they are sealed** (cells B and C may be sealed after the capped
calibration, still before their first measured rung).

### 10.1 Hand-written

Written after the full-host calibration, from E15/E16 data and that calibration. Per cell and arm: an N_max range of
contiguous ladder rungs, and the label of §4.2. Plus the §9 prediction, and these three:
- in cell C, `resident-inf` runs out of memory and `sbx` and `lease` each hold at least two ladder rungs more;
- cell B's `resident-inf` N_max is within one rung of cell A's;
- in cell A, `resident-inf`'s and `lease`'s first failures are labelled CPU. `sbx`'s is predicted `none`: its tail
  comes from each command starting in a cold VM, not from host contention (E15 metal reading 2), so it is expected to
  fail near 30% host CPU, below the CPU label's threshold (user decision 2026-12-19, before the seal).

**Cell A′** (§6, added 2026-12-20). Hand-written predictions per arm (an N_max range and a label), written from A′'s
pinned-clock calibration, cell A's measured rungs and the information rungs (§6). They are sealed as `cells.Ap` with their own flag `ap_sealed`,
before A′'s first measured rung. No resource-model set is generated for A′. The model's sealed cell A prediction
assumes the 48 physical cores bind, which is the fixed-clock host A′ runs. So it is also scored against A′, as
information, beside its sealed score against cell A.

### 10.2 The resource model (user decision 2026-12-17)

A resource-level density model in `analysis/density-model/`, committed before the seal, generates cells A and C's
predictions. Per cell and arm, `N_model = min(N_cpu, N_mem)`, and the smaller term names the predicted label:

- **N_cpu = C_cpu ÷ c_session.**
  - c_session is a session's CPU demand in cores: its replayed work share (the driver plan's busy cores per session
    at the point, after the warm-up, as v0.1's load term computes) plus lifecycle CPU per call × calls per second.
    Lifecycle CPU is the restore and teardown cost of a per-command VM (`sbx`), and of a lease's cold restarts
    (`lease`); for `resident-inf` it is zero after the first call.
  - **C_cpu is a sealed parameter: 48 cores**, the host's physical cores. §1.1 shows the 25% rule breaking where the
    physical cores are full (about 50% host CPU), so the 96 hyper-threads are not the capacity. v0.1 used 0.9 × 96,
    which would put cell A near 1,000 sessions. A miss on N_cpu therefore shows whether this assumption was wrong.
- **N_mem = (MemTotal − reserve − floor − standby memory) ÷ (m_vm × h_arm).**
  - m_vm is a VM's steady footprint per arm, taken from the calibration and E16/E21 data and sealed as an input.
  - h_arm is the held fraction, the share of a session's time its VM is alive under the arm's lifetime policy,
    computed from the replayed schedule:
    - `resident-inf`: 1;
    - `lease`: inside a call or within 300 s after one ends;
    - `sbx`: inside a call.
  - Standby memory is the standby depth × the standby footprint, per host, not per session.
- **The prediction** is the largest ladder rung at or below N_model, with a range of that rung and the next. The label
  is `memory_host` when N_mem < N_cpu, else `cpu`.
- **The crossover.** For `resident-inf` on the capped host, the model also gives the duty at which N_cpu = N_mem.
  This is computed by scaling the point's work share, and sealed as a number. It is scored against cells B and C's
  measured labels: a crossover above 1.49% and below 9.54% is consistent with B labelled CPU and C labelled memory.

## 11. Measurements and report

Each rung keeps E15's record (calls, sessions, samples, worker log), plus §3's perf and occupancy samples, VM memory
against age (E16 method), distinct-trace share and replayed duty.

`RESULTS.md` leads with one table: per cell and arm, N_max and what ran out, with the host's CPU, physical-core
occupancy and memory at that rung. One figure per cell: p95 slowdown (rule 4), host CPU, physical-core occupancy and
MemAvailable against N, with the 1.25 line, so a reader can apply a stricter or looser limit. One paragraph explains
E15's 128 (§1.1).

Also in `RESULTS.md` (user decision 2026-12-17):
- **Memory per session**, per arm at every rung: summed VM memory ÷ N, with standby VMs reported separately (told
  apart through the worker log's restore events, as E16's VM-age analysis does).
  - **`sbx`: no standby split** (user decision 2026-12-24, finding F3). sbx's per-Exec VMs recycle a few hundred
    cgroup names (cell A, N = 192: 15,520 restores on 485 names), and the worker log's whole-second timestamps put
    thousands of restores in the same second, so neither E16's nor E17's replay can tell which VM a memory sample
    belongs to (half the samples unattributed). For `sbx` the report gives summed VM memory ÷ N with the mean live
    and in-Exec VM counts beside it, and no standby figure. Most of sbx's VM memory is standbys: VMs restored for a
    workspace ahead of its next Exec. `resident-inf` and `lease` keep the split.
- **Cell A, long calls:** the slowdown of calls ≥ 30 s for `sbx` (per-command) against `resident-inf` at equal host
  CPU, as E15 metal's `compare_slowdown.py` tabulates.
- **Robustness reading** (user decision 2026-12-27, after cell C; not sealed, chosen after seeing the data). Beside the
  sealed verdicts, never replacing them, every cell gets a noise-aware reading of each rung: the long calls of all its
  seeds pooled, classes with fewer than 100 long calls pooled (instead of rule 4's 20), and a bootstrap 95% interval
  of the worst group's p95 (calls resampled within each group, 1,000 draws, seed 1). A rung reads `hold` when the
  interval's top is ≤ 1.25, `fail` when its bottom is > 1.25, else `within noise`, and a rung whose counted seeds
  mostly failed a non-tail rule reads `fail`; N_max is then a range, from the highest `hold` rung to the highest rung
  that is not `fail`. Why: in cell C every arm's tail at N = 768 sat within
  about 0.03 of 1.25, and the sealed per-seed verdicts turned that into a one-rung gap (lease below resident and sbx)
  that the pooled data does not show. Comparisons between arms in the report's text use this reading, with the sealed
  figure beside it. Since 2026-12-28 the figures' tail panel plots this reading (the pooled p95 with its interval as
  error bars) instead of rule 4's per-seed p95, which stays in the per-rung table; the figures say so.
- **Prediction scores:** §10.1 and §10.2 scored separately, in or out of range, with signed ladder steps when out. When the results are in, `experiments/e15-session-density/results/metal/RESULTS-METAL.md` gets a
short note at the top pointing to E24 for the host's capacity.

## 12. Risks

- **Resident runs on the lease path.** A lease knob that does not do what §5 assumes would make `resident-inf` a
  partial lease. The banner check and the zero-counter check (§5) catch it; the bring-up smoke compares latency
  with E15. A mismatch stops E24 for a ruling.
- **The cell C ladder outruns the corpus.** At 1536 only ~30% of replayed sessions are distinct traces (E16), and
  less above. `sbx` and `lease` may only be bounded by the ladder top (3072). Reported as censored, with the share.
- **Low-duty resident memory may keep growing past 3 h.** E16 saw a plateau by 60–180 min on one rung. The drift
  repeat guards a single rung, not the whole ladder. VM memory against age is reported for every cell C rung.
- **The CPU label's 80% threshold is a judgement.** The occupancy bounds and PSI are reported, so a reader can
  re-label.
- **The memory crossover estimate rests on ~150 MiB per resident VM**, measured on E15's guest without the balloon
  and at ages ≤ 55 min at default duty. Main's balloon may lower it, and busier sessions may raise it. If cell B runs
  out of memory before CPU, that is a result, not a failure.
- **The lease's budget eviction turns memory pressure into cold restarts.** In cell C the lease may then fail rule 4
  on restart latency before any refusal. That is labelled CPU or none by §4.2, and is reported with the eviction count.
- **Lease and SBX at high N have untested paths on main** (lease churn and per-Exec rates at thousands of sessions).
  Any refusal is labelled by §4.1 condition 2 and investigated under the anti-goal.

## 13. Rig time (estimated)

Rung times are E15/v0.1's: 40 min at a 1200 s warm-up, 79 min at 3600 s, 139 min for a 7200 s drift repeat, 3.5 h
per N = 1 calibration.

| item | hours |
|---|---|
| bring-up, banner and counter checks, smoke | 4 |
| calibrations: 3 full + 1 capped default + 3 capped lowduty, × 3.5 h | 24.5 |
| cell A: ~15 rungs, ~6 drift repeats at 60 min, ~6 seed rungs | 20 |
| frequency check: calibration + 2 rungs | 5 |
| cap and uncap, with checks | 1.5 |
| cell B: ~4 rungs, ~2 repeats, ~2 seed rungs | 6 |
| cell C: ~17 rungs × 79 min, ~8 repeats × 139 min, ~6 seed rungs × 79 min | 49 |
| **total** | **≈ 110 h** (≈ 95 h without D4 b's seeds; ≈ 104 h without cell B) |

## 14. Decisions

**Taken by the user, 2026-12-17**
- E24 changes purpose: from testing the density model to measuring the real limit (§1). v0.1's D1 (`long`) and D3
  (the fit's code) are withdrawn.
- Rule: a 25% tail slowdown for commands ≥ 1 s, 250 ms for sub-second ones (§4.1).
- A second host shape by capping memory at boot, at 2 GiB per vCPU (§6).
- Arms: SBX and the lease against resident ∞ (§5).
- Code: current moca main for every arm (§5).
- The lease runs on the real admission budget; resident and SBX on the never-binding one. A budget refusal is
  labelled "memory (moca budget)" (§3, §4.2, §5).
- Resident VMs get main's golden snapshot with its reporting-only balloon and none of the lease-only reclaim (§5).
- Resident runs as main's lease mode with every lease-only memory step off, not as a port of E15's patch (§5).
- v0.1's D4 (b) seeds stand. v0.1's D5 budget (69 h) is superseded by §13, pending approval.

**Calls made in writing this spec (for the user to check)**
- Cells A/B/C as in §6, with B run for `resident-inf` only.
- The lowduty point is E16's (1%, 2%] band, for comparability with E16, not the larger ≤ 2% set (1,151 sessions).
- The §4.1 details: slowdown against the N = 1 class median, per class with ≥ 20 calls, small classes pooled.
- The §4.2 labels and their thresholds (2 GiB above the floor; 80% physical-core occupancy or CPU PSI 1.0).
- The per-call timeout max(planned + 120 s, 1.5 × planned); staggered end-sessions; `SH_MAX_RUNS` 4096,
  `WORKER_MAX_CONCURRENT` 1024.
- Ladders and warm-ups of §7, including the 3072 top for cell C.
- Lease arm on main's shipped defaults with a 300 s idle timeout.
- Hand-written predictions from E15/E16 and calibration (§10.1).
- The resource model's C_cpu = 48 physical cores, sealed as an explicit parameter (§10.2).

**Taken by the user, 2026-12-20**
- Cell A stays as sealed. An investigated `none` may be acknowledged per (cell, arm) so the cell finishes (§2).
- Cell A′, turbo off, is added after cell A (§6, §8, §10.1), to find the limit at a fixed clock.

**Taken by the user, 2026-12-22**
- Cell A′ runs pinned at 2.7 GHz, not turbo off, with a per-rung clock check; the §9 check runs on its own (§6, §8,
  §9).
- Cell A′ replays the command library re-measured at the pin, in its own point `pin2700` (§6, revision b).

**Taken by the user, 2026-12-17 (paper side)**
- A resource-level density model generates cells A and C's predictions, sealed with the hand-written ones and scored
  separately (§10.2).
- `RESULTS.md` reports memory per session per arm at every rung, with standbys separate, and cell A's ≥ 30 s
  per-command vs resident slowdown at equal host CPU (§11).
- The directory keeps its name `e24-density-model` until the plan, where a rename (e.g. `e24-host-limit`) is
  proposed.
- v0.1's `long` calibration and smoke rungs (`1a00d31`) and its unsealed `predictions.json` (`0c706e4`) are kept in
  history and not used.
