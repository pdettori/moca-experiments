# E28 scoping — a second CPU platform

Version: 0.2, 2026-12-29 (revised after review 1; §8). Recommendations accepted by the user 2026-12-29 (§9); the SPEC
is written after E26's model M is sealed. **A scoping note, not a spec.** It picks an instance, lists the bring-up steps and estimates
the cost, so the user can decide whether E28 goes ahead. A SPEC in E24's format follows only after that decision.
Parents: E24, E26 (its clock-aware model M is scored on E28).

## 1. Why

E24's limit is the m7i's turbo clock and, at a fixed clock, its hyper-threads (inferences that E26 tests on the same
host). One CPU vendor and one SMT configuration cannot tell a property of agent sandboxes from a property of one
Sapphire Rapids SKU under AWS's turbo policy (the review's weakness 3). E28 reruns E24's cells A and C, and A′ if the
clock can be pinned, on a host whose clock and core layout differ.

## 2. Instance

Prices: AWS on-demand, Linux, us-east-1, from third-party trackers on 2026-12-29 (verify in the AWS console before
creating anything).

| instance | CPU | cores / vCPU | memory | SMT | boost | $/h | fit |
|---|---|---|---|---|---|---|---|
| m7i.metal-24xl (E24's) | Xeon (Sapphire Rapids) | 48 / 96 | 384 GiB | on | 3.8 GHz | ~4.8 | the reference |
| **m8a.metal-24xl** | AMD EPYC 9R45 (Turin) | 96 / 96 | 384 GiB | off (verify) | up to 4.5 GHz | **5.84** | **recommended** |
| m7a.metal-48xl | AMD EPYC 9R14 (Genoa) | 192 / 192 | 768 GiB | off | 3.7 GHz | 11.13 | two sockets likely, twice the size; no 24xl metal size |
| m8g.metal-24xl | Graviton4 (Arm) | 96 / 96 | 384 GiB | none | none (fixed clock) | ~4.3 (verify) | the cleanest clock test, but needs an arm64 build (§5) |

**Recommendation: m8a.metal-24xl.**
- The same vCPU count and memory as the m7i. So E24's ladders, the `mem=192G` cap (2 GiB per vCPU) and the corpus
  points carry over unchanged.
- No SMT: each vCPU is a physical core, which removes the hyper-thread mechanism by construction. AWS documents SMT
  off for its 7th-generation AMD instances; bring-up confirms it for m8a with `lscpu` (`Thread(s) per core: 1`).
- A different boost policy (AMD's, through `amd-pstate`), and the same x86-64 binaries and guest kernel. Snapshots
  are rebuilt on the host (§4), because CPU features differ.
- **The confounds to name.**
  - Twice the physical cores (96 against 48) at the same vCPU count.
  - At `mem=192G`, 2 GiB per core against the m7i's 4.
  - An L3 split per CCD, not one shared L3.

  A host that holds more sessions may do so because of more cores, a different clock policy, or both. **The direct
  control is a 48-core cell:** cell A rerun with 48 of the 96 CPUs offline (CPU hotplug, one whole CCD set at a time,
  so the L3 layout stays regular). That matches the m7i's core count and leaves the clock policy as the
  difference.

## 3. Cells

| cell | as in E24 | note |
|---|---|---|
| A | full host, default point, shipped clocks, all three arms | ladder 128–1024 (likely higher than m7i: 96 cores) |
| C | capped `mem=192G`, lowduty, shipped clocks, all three arms | ladder 512–3072 |
| A′ (**required**) | full host, the clock pinned at a sustainable all-core value measured at bring-up | its own pinned library (as E24's `pin2700`). On a host without SMT this is the cross-platform test of the hyper-thread explanation: if that explanation is right, the tail breaks only at core occupancy ≥ 0.80. If the clock cannot be pinned, E28 says it cannot test the hyper-thread explanation |
| A48 | as A, 48 CPUs online | the core-count control (§2) |

**The library.** The replay library's planned durations were measured on the m7i at shipped clocks. On Zen 5 at
another clock, N = 1 would not run at 1.00 of planned, so the N = 1 correction, the timeout and the 250 ms limit
would all be off (E24's A′ lesson). So E28 re-measures the library on the m8a at shipped clocks
(`measure_library.sh`, with a control that re-runs a sample of classes twice), into new points `default-m8a` and
`lowduty-m8a`, and at the pin for A′. About 4 h per library.

**Rule:** E26 §4 (the session-cluster reading sealed as primary, and N*).

**Predictions:** hand-written; E26's M and M2 (E26 §7), with platform inputs measured at bring-up as a busy-loop
sweep of clock against active cores on the idle host and sealed before the first rung.

**Readings, sealed in the SPEC:**
- N* per core near the m7i's in A48 and A: the limit is per core, not the platform's clock policy.
- A48 like the m7i, A higher: the core count explains the difference.
- A48 higher than the m7i: the clock policy differs, and M2's clock term should say by how much.
- A′ on the m8a breaking at core occupancy ≥ 0.80: consistent with the hyper-thread explanation on the m7i.
  Breaking well below 0.80 without SMT: the explanation is wrong.

## 4. Bring-up (m8a)

1. **Create** the instance (the user does this): the m8a size, a 600 GiB gp3 data volume (E24's F2 size), and ssh
   access restricted to the operators' addresses.
2. **Check the host:**
   - `lscpu` (SMT, sockets) and `numactl -H`. The `mem=` cap needs one NUMA node; verify the NPS setting rather
     than assuming it.
   - `/dev/kvm` with `kvm_amd`, and whether Firecracker at `55236bf` supports this CPU. Remove any Intel CPU template
     in the worker's VM config.
   - Whether the instance exposes cpufreq or CPPC at all. If it exposes no driver, there is no pin and no boost
     control, and A′ cannot run.
   - The cpufreq driver's mode (`amd-pstate` passive, guided or active/EPP, or `acpi-cpufreq`), and whether
     min = max pins the clock. Verify on the host; do not assume it.
   - The cpuidle states.
3. **Kernel:** the same Ubuntu AWS kernel line as the m7i (7.0.0-10xx-aws), held, apt timers off, both in the
   manifest.
4. **The rig scripts' Intel assumptions,** to port before any rung:
   - `turbo.sh`: Intel's `intel_pstate/no_turbo` becomes AMD's `/sys/devices/system/cpu/cpufreq/boost`. Pinning
     through `scaling_min_freq = scaling_max_freq` is expected to need a non-EPP `amd-pstate` mode, set through
     `/sys/devices/system/cpu/amd_pstate/status`. Verify at bring-up.
   - The busy clock: aperf/mperf exist on AMD, but the reference frequency is not `base_frequency` (Intel sysfs);
     use `amd-pstate`'s `amd_pstate_nominal_freq` or turbostat's TSC_MHz.
   - perf events: E24's IPC and LLC events need AMD names (`perf list`); DRAM read via the AMD data-fabric PMU or
     dropped.
   - turbostat on AMD: Bzy_MHz and C-state residency are supported, with fewer states (C1, C2); package power via
     RAPL on AMD (`amd_energy` or MSR). E26's per-core columns are mapped at bring-up.
   - Core occupancy: with no SMT, the lower and upper bounds coincide; the code must handle single-thread
     `thread_siblings_list`.
5. **Stack:** E15's `setup.sh` with the fresh-metal profile, E24's binaries at `55236bf` (x86-64, unchanged),
   golden snapshot rebuilt on the host (snapshots are not portable across CPU vendors: CPU features differ), template
   store, E24's points.
6. **Smoke** each arm at N = 8; calibrations per arm and point.

Estimated bring-up: 12–16 h of rig time, about half of it porting and checking item 4.

## 5. Graviton instead (scoped, not recommended first)

No turbo and no SMT: the busy clock is flat by design, so "the clock limits density" either disappears there or is
shown to be something else. The cleanest test of the clock explanation, but it needs:
- arm64 builds of `microvm-worker`, `guest-agent`, `moca-egress` and the driver (Go cross-builds: cheap);
- an arm64 guest kernel and rootfs, and the golden snapshot and templates built on the host (moca's
  `deploy/microvm/build-rootfs.sh` and `build-snapshot.sh` have to be checked for arm64 support; Firecracker and the
  jailer support aarch64);
- the command library's toolchain on arm64 (python wheels, rg, git) and its durations re-measured, because arm64
  runs each command at a different speed. So a new library, as E24's `pin2700`;
- the rig scripts' x86 assumptions (as §4 item 4, plus no aperf/mperf: use the PMU cycle counter).

Estimated: 3–5 days of build and porting before the first rung, plus E28's rig time. Worth it as E28b if the m8a run
leaves the clock explanation ambiguous.

## 6. Cost (m8a.metal-24xl, on-demand)

| item | hours |
|---|---|
| bring-up and porting (§4) | 12–16 |
| calibrations: A 3 arms, C 3 arms (capped), A′ 3 arms if pinned + pinned library, × 3.5 h | 21–35 |
| cell A: ~5 rungs × 3 arms + boundary seeds, 40 min | 15–20 |
| cell C: ~5 rungs × 3 arms + seeds, 79 min | 30–40 |
| cell A′ (required) and its pinned library | 19–24 |
| cell A48 (the core-count control) | 12–15 |
| library re-measures at shipped clocks (2 points) | 8 |
| cap/uncap reboots | 2 |
| **busy total** | **≈ 125–160 h** |

**Billing is wall clock, not busy hours.** E24's 110 h estimate took about 9 calendar days (about 215 h), with
controller waits, rulings and idle time. At that overrun, E28 is about **220–300 h of instance time**.

- **Compute:** 220–300 h × $5.84 ≈ **$1,300–1,750** on-demand. Stopping the instance during long rulings saves part
  of it.
- **Storage:** 600 GiB gp3 ≈ $48 per month while it exists, plus an EBS snapshot if kept.
- **Spot** is not recommended: one interruption loses a rung and the host's state.
- The 48xl (m7a/m8a) would cost about twice as much per hour and changes the shape.

## 7. Decisions for the user

- **E1. Go ahead with E28 at all,** and when. E28 needs only E26's rule and M's seal (E26 §8 step 2), so it can
  start on its own instance once E26 has sealed M, in parallel with E26's rig work. M2 is then not available for
  E28. Recommended: start after M's seal, and score M only.
- **E2. The instance:** m8a.metal-24xl (recommended), m7a.metal-48xl, or Graviton (§5).
- **E3. The spend:** about $1,300–1,750 of on-demand compute, plus storage, approved before the instance is
  created.
- **E4. The cells:** A, C, A′ and A48 (recommended), or A, C and A′ without the core-count control (about $150
  less).

## 8. Changes from v0.1 (review 1, 2026-12-29)

- **The library** is re-measured on the m8a (§3). Planned durations measured on the m7i would anchor every rule on
  another CPU's clock.
- **A48**, a 48-core control cell, is added, and the other differences are named: memory per core and the split L3
  (§2, §3).
- **A′ is required:** on a host without SMT it is the hyper-thread test. Sealed readings are listed (§3).
- **Cost** is now wall clock (about 220–300 h, $1,300–1,750), and the unverifiable spot figure is dropped (§6).
- **Feasibility traps added:** Firecracker on Turin, CPU templates, whether cpufreq exists, and the `amd-pstate`
  mode verified rather than assumed (§4).
- **Local tooling and environment details** are removed from the public text (§4).
- **E28 can start after M's seal**, in parallel with E26 (E1).

## 9. Decisions taken (user, 2026-12-29)

- E1: E28 goes ahead, starting after E26 seals M; M is scored, not M2.
- E2: m8a.metal-24xl.
- E3: the spend of about $1,300–1,750 on-demand. The user creates the instance; the SPEC and its predictions come
  first.
- E4: cells A, C, A′ and A48.
