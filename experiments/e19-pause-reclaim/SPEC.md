# E19: pause and reclaim for idle lease VMs

Version: 0.1, 2026-12-10 (draft). Not approved: no rig time, and no measured cycle until
`predictions.json` is sealed with the experimenter.

This version specifies **E19-Q**, the quick experiment (Phase 0 extended to a small N = 1 latency
check). It needs no moca change. Phases 1 to 3 are outlined in §9 and get their own sections once
E19-Q has answered whether they are worth running.

## 1. Question

When a lease VM is idle, does pausing it and reclaiming its memory on the host return a useful
amount of RAM, while the next command stays faster than per-`Exec` SBX?

## 2. Hypothesis

**H.** After a lease goes idle for T seconds, `PATCH /vm {"state":"Paused"}` followed by a write to
the VM cgroup's `memory.reclaim`, with swap on zram only, cuts the VM's **net** host RAM by at least
half against shipped lease mode at the same idle age. The first command after resume, counting the
resume itself, is still faster than per-`Exec` SBX at the median for `py_short` and `py_import`,
and no worse at p95.

A small or null result is plausible. E15 and E16 measured idle resident VMs at about 100 to 150
MiB, memory was not the first limit at the loads tested, and since moca #974 an idle lease already
drops its guest page cache after 30 s.

## 3. Assumptions checked against the code

Checked at moca `upstream/main` `f65d7098` (2026-12-10).

### 3.1 Confirmed

- **Lease suspend is out of scope.** The lease mode design lists "memory snapshot, suspend or
  resume of a lease" among its non-goals (`docs/specs/2026-11-08-sbx-lease-mode-design.md`, line
  1171).
- **Idle cache drop.** `DefaultLeaseCacheDrop` is 30 s (`internal/vmpool/config.go`). The
  operator's `SH_LEASE_CACHE_DROP_S` accepts 0 (off) up to 24 h; an owner's own value is raised to
  at least 30 s.
- **Free-page reporting.** The lease snapshot is built with a balloon of 0 MiB,
  `free_page_reporting: true` and `deflate_on_oom: false` (`build-snapshot.sh`, feature
  `balloon-fpr-v1`). The balloon reports no completion, so E19 infers it from `memory.current`
  (§6.3).
- **File backend, pinned shared pages.** Restore uses `backend_type: "File"`
  (`internal/vmpool/fcapi.go`). `PinMemoryFile` maps the memfile `MAP_SHARED` and mlocks it in
  the **worker's** process. Firecracker maps the same file `MAP_PRIVATE` and does not lock its
  own mapping. A VM's copy-on-write pages are therefore ordinary anonymous memory, which the kernel
  can swap. The shared pages are charged to the worker's cgroup, which faulted them first
  (`cgroup.go`, `readMemoryCurrent`), so a VM's cgroup counts only its own pages. No huge pages are
  configured.
- **Snapshot builds refuse swap.** `build-snapshot.sh` stops if `swapon --show` lists a device
  (line 614). E19 builds the snapshot first, then turns zram on.
- **Pause and resume exist in Firecracker, and moca already resumes.** Standbys are restored
  paused and resumed on claim (`launcher.go`, `fcapi.go`). The resume phase is timed already
  (`VMResume` in `pool.go`). The worker never sends `Paused`.

### 3.2 Contradicted, or missing from the background

1. **Swap is off per cgroup, not only per host.** Every slice that holds VMs sets
   `MemorySwapMax=0`:
   - `deploy/microvm/microvm-vms.slice`;
   - the template-worker slice written by `deploy/microvm/setup-microvm.sh`;
   - `deploy/sbx/sbx.slice` and the per-worker slices written by `deploy/sbx/install-host.sh`;
   - E15's `rig/setup.sh`, on both the experiment slice and its VM slice.

   With zram on and these limits in place, `memory.reclaim` can only drop the VM's file pages. The
   zram arm needs `memory.swap.max` raised on every ancestor of the VM's cgroup (two slices on E15's
   rig). E19-Q raises them only for the duration of the reclaim write (§5.3). A VM never swaps while it runs.
2. **The worker would see a reclaimed VM as free.** The lease charge (`LeaseBytes`, from moca #974)
   is `memory.current` less the clean page cache. Swapped pages leave `memory.current` and appear in
   `memory.swap.current`. zram's own pool is not charged to the VM's cgroup. The worker's per-VM
   budget would therefore count a reclaimed VM at almost nothing while the host still holds its
   compressed pages. Only host `MemAvailable` sees them. This does not affect E19-Q (one VM), but
   the Phase 1 patch and Phase 3 admission must handle it.
3. **Reclaim also evicts host page cache that the charge already excludes.** A VM's cgroup holds the
   host page cache of the rootfs and workspace image reads that its Firecracker process made.
   `memory.reclaim` drops those clean pages first. `LeaseBytes` already leaves them out, and
   `MemAvailable` already counts them as available. Dropping them returns no net RAM, but it can
   make the next command read from disk. Per-`Exec` SBX relies on that host cache (E17a: about
   390 ms warm against 2.2 s on first touch). E19-Q adds a control for this, `lease-reclaim-noswap`
   (§4).
4. **The guest's drop timer may fire on resume.** The guest arms the drop with Go's
   `time.AfterFunc`, which runs on the guest's monotonic clock (`guestagent/lease_linux.go`).
   kvmclock follows the host TSC, so the guest's monotonic clock probably jumps by the pause
   length on resume. A drop that became due while paused would then run on resume, and the code
   allows it to run beside a request. For T = 0 s and 5 s, the first command could pay for a guest
   cache drop and disk sync. E19-Q records whether a drop ran in each cycle (§6.4).
5. **Swap on also changes busy VMs.** E17a saw a lease VM reach its 1024 MiB `memory.max` after one
   `py_analyze`. With swap available, a VM at its limit swaps instead of reclaiming file cache or
   being OOM-killed fast. That is the slow thrash `microvm-vms.slice` was written to prevent. It
   would change the busy phase of every arm, the baseline included. This is the reason swap is
   enabled only during the reclaim write.
6. **"Do not run on metal" conflicts with "same host profile as E17".** E17 ran on an AWS metal
   host. E19-Q does not need that profile (§7). Phases 2 and 3 do, and need the experimenter's
   approval.

## 4. Arms

All arms run the same shipped lease mode at the same moca pin, one lease VM at a time.

| arm | after the lease has been idle T s | role |
|---|---|---|
| `sbx` | per-`Exec` worker, no lease | latency bar |
| `lease` | nothing | memory and latency baseline |
| `lease-pause` | pause; resume before the next command | memory control: expect no RAM returned. Latency control: the cost of pausing and resuming alone |
| `lease-reclaim-noswap` | pause, then `memory.reclaim` with swap still off | separates the cost of evicting host page cache (§3.2 item 3) from the cost of swap |
| `lease-zram` | pause, then `memory.reclaim` with zram swap allowed | the hypothesis |

T takes the values 0 s, 5 s and 35 s. T = 35 s comes after the guest's 30 s cache drop and its
free-page reporting. T = 0 s and 5 s come before them.

**Cut from E19-Q, kept for Phase 1:** `lease-disk` needs a scratch disk and a check that no secret
reaches it. `lease-snapshot` needs the experimenter's approval. Neither changes E19-Q's go or no-go
decision.

## 5. Procedure

### 5.1 Host

Use a dedicated, non-shared KVM host. The default is a throwaway nested-virtualisation instance
created with `aws-rig`. Do not use the shared KVM rig, which forbids enabling swap, or a metal host
without approval.

Nested virtualisation makes host page faults and EPT violations more expensive. It biases E19-Q
**against** the zram arm's latency. A latency pass on nested hardware is robust. A latency fail
needs a metal check before it means "stop".

Preflight, recorded in the run's `params.json`:

- kernel version;
- `memory.reclaim` present in the VM cgroup;
- whether `memory.reclaim` takes `swappiness=`;
- `modinfo zram`, and zram `backing_dev` = `none`, so no zram writeback reaches disk;
- `vm.swappiness` and `vm.page-cluster`;
- Firecracker and jailer versions;
- moca pin and snapshot id;
- the guest kernel.

### 5.2 Fixture

Reuse E17's instrument as far as it goes:

- the `pycache` workspace (`experiments/e17-lease/workload/build_pycache_workspace.sh`);
- the `library.json` command classes;
- the 1024 MiB lease snapshot, built as E17c built its `e17c-<pin>-1024` (lease features and
  `balloon-fpr-v1`);
- E15's relay, worker and token setup, started the way `experiments/e17-lease/rig/bringup.sh`
  starts the `ship-300` arm (lease idle timeout 300 s, `SH_LEASE_CACHE_DROP_S` at its default).

zram setup, after the snapshot is built:

- one device;
- `comp_algorithm` lz4;
- `disksize` 8 GiB;
- no `mem_limit`;
- `vm.page-cluster` 0, the usual zram setting;
- `swapon` with the highest priority, and no other swap device.

### 5.3 One cycle

A cycle measures one (arm, T, class) cell on a **fresh** lease, so no cycle inherits swapped pages
from another. Steps, run by `rig/e19q-cycle.sh` against one session key per cycle:

1. **Prime.** The driver runs class `c` once, then `py_analyze` once. The class run warms that
   class's files. `py_analyze` leaves the VM in E17a's heaviest state.
2. **Idle T.** The cycle script samples the VM cgroup every 250 ms from the end of step 1.
3. **Act**, by arm:
   - `lease`: nothing.
   - `lease-pause`: `PATCH /vm Paused` on the VM's Firecracker API socket, found through the VM
     cgroup's `cgroup.procs`.
   - `lease-reclaim-noswap`: pause, then write `memory.current` to `memory.reclaim` with the ancestor
     slices' `memory.swap.max` still 0.
   - `lease-zram`: pause, set `memory.swap.max` to `max` on the VM cgroup's ancestor slices, write
     `memory.current` to `memory.reclaim`, then set them back to 0. Swap entries already written stay in
     zram; the limit only stops new ones.

   An `EAGAIN` from `memory.reclaim` is a partial reclaim. It is recorded with the bytes requested
   and the bytes freed, and is not a failure.
4. **Hold** until the lease has been idle T + 15 s, so every arm's next command arrives at the same
   idle age. For T = 35 s this is 50 s.
5. **Resume** with `PATCH /vm Resumed`, in every paused arm. Then `GET /` must report `Running`
   before any command is sent. No command ever runs against a paused VM.
6. **First command F:** class `c`, timed by the driver.
7. **Second command S:** class `c` again.
8. **Probe:** one command that prints the guest's wall clock, `/proc/uptime`, PID 1's start time,
   `drop_pagecache` from `/proc/vmstat`, and the sha256 of sentinel files. The sentinels are written
   in step 1 to tmpfs (`/var/tmp`) and to the workspace.
9. **End** the lease. Wait until the VM cgroup is gone and zram's `orig_data_size` is back at its
   value from before the cycle. A cycle that does not return to it is an instrument fault.

`sbx` cells run class `c` twice on the per-`Exec` worker. The first call warms the host page cache
and is not recorded. The second is recorded, along with the arm of the cycle before it (§3.2 item
3).

The E15 driver replays a corpus on its own clock, so it cannot wait for a host-side step. E19-Q adds
a **step mode** to it: one session, one lease, one `Exec` per line read from stdin, the usual
`calls.jsonl` row per call, and an `end` line that releases the lease. This change is in the
experiments repo only.

### 5.4 Schedule

| cells | arms | T | classes | reps |
|---|---|---|---|---|
| main | `lease`, `lease-zram` | 0, 5, 35 | `py_short`, `py_import`, `py_grep` | 10 |
| controls | `lease-pause`, `lease-reclaim-noswap` | 0, 5, 35 | same | 4 |
| bar | `sbx` | none | same | 10 |
| feasibility | `lease-zram` | 35 | all five, including `py_analyze` and `py_test` | 1 |

The feasibility block runs first and is not counted (§8). The measured cycles then run in blocks.
Each block holds every cell once (controls in 4 of the 10 blocks), in a seeded random order, so a
run stopped early is still balanced and slow drift spreads over all arms.

The run has 252 lease cycles of about 50 s each, plus 60 short `sbx` calls. That is about 3.5 hours
of host time, plus about 2 hours of setup.

## 6. Measurements

### 6.1 Per VM, bracketing every step

- From the VM cgroup:
  - `memory.current` and `memory.swap.current`;
  - from `memory.stat`: `anon`, `file`, `file_mapped`, `shmem`, `file_dirty`, `file_writeback`,
    `pgmajfault`, and `pswpin`/`pswpout` where the kernel has them;
  - `memory.pressure`, using `total=` deltas, since avg10 cannot see a 50 ms event.
- From Firecracker's `smaps_rollup`: `Rss`, `Pss`, `Private_Dirty`, `Swap` and `Locked`. `Locked`
  must be 0, or the private pages are pinned (§3.1).
- Firecracker's `majflt` and `minflt` from `/proc/<pid>/stat`, across F and S.

### 6.2 Per host

- A 1 Hz sampler runs for the whole run: E15's `rig/sample.sh`, extended with zram's `mm_stat` and
  the slice's `memory.swap.current`.
- Bracketing reads around steps 3 and 5 to 7:
  - `MemAvailable`;
  - zram `mm_stat` (`orig_data_size`, `compr_data_size`, `mem_used_total`);
  - `pswpin` and `pswpout` from `/proc/vmstat`;
  - `/proc/pressure/{memory,cpu,io}` `total=` deltas.

### 6.3 Derived

- **Charge**, as the worker computes it (`LeaseBytes`):
  `memory.current − (file − file_mapped − shmem − file_dirty − file_writeback)`.
- **Net footprint** of an idle VM: `charge + Δmem_used_total`. The zram term is the change in
  zram's `mem_used_total` since the cycle started. With one VM per cycle, all of it belongs to this
  VM. This is the headline: a drop in `memory.current` that zram still holds is not counted as
  returned.
- **Net ratio**: the zram arm's net footprint at step 5, over the median `lease` charge at the same
  T and the same idle age.
- **Cross-check**: `ΔMemAvailable` across step 3, on a host with nothing else running.
- **Free-page reporting finished before the pause**: `memory.current` fell by no more than 1 MiB
  over the last 2 s before step 3. Reported per cycle.
- **Reclaim cost**: the wall time of the write, and the writing process's system CPU time.
  Proactive reclaim and zram compression run in the writer's context.
- **First-command time**: `F_total = resume_ms + F.observed_ms`. A worker patch would resume on the
  `Exec` path, so the resume counts. Also reported: `S.observed_ms`, and the faults and swap-in
  bytes during F.

### 6.4 Correctness, every cycle

Each cycle must show all of the following:

- F, S and the probe succeed. This shows vsock still works.
- The guest wall clock is within 1 s of the host's at the probe.
- `/proc/uptime` either advanced by the pause or did not. The direction is recorded: it tells
  whether the guest's monotonic clock includes pauses.
- PID 1's start time is unchanged.
- The sentinel hashes match.
- `drop_pagecache` changed only in cycles where the drop timer was due. A drop that ran during F is
  flagged against that F.
- `swapon --show` lists zram only.

Any failure is counted with its cause.

## 7. Criteria for E19-Q (to confirm before the seal)

These follow the prompt's proposed criteria, scoped to one VM.

1. **Memory.** At T = 35 s, the median net ratio of `lease-zram` is at most 0.50. T = 0 s and 5 s
   are reported against their own `lease` baselines but not judged: the guest's drop makes them a
   different baseline.
2. **Latency.** For `py_short` and `py_import`, at each T, the median `F_total` of `lease-zram` is
   below the `sbx` median. Its p95 is no higher than the `sbx` p95. With 10 reps, p95 is close to
   the maximum, so one slow cycle fails it. That is stated, not corrected after the fact.
3. **Correctness.** No failure under §6.4.

**Controls**, which must hold for 1 and 2 to count:

- `lease-pause` returns no more than 5 MiB of net RAM.
- `lease-pause` `F_total` is within 10 ms of `lease` F.
- `lease-reclaim-noswap` changes the charge by less than 10%.

If a control fails, the instrument is wrong, and E19-Q reports that instead of a verdict. E11
published conclusions from a defective instrument; these controls are the guard.

**Decision:**

- Criteria 1 to 3 hold: go to Phase 1.
- 1 holds and 2 fails only at T = 0 s and 5 s: go to Phase 1, limited to long idle.
- 1 fails, or 2 fails at T = 35 s on `py_import`: stop. A latency fail on nested hardware is
  re-checked on metal first, if the experimenter approves.

## 8. Feasibility gate (the prompt's Phase 0 gate)

The feasibility block runs each of the five classes once under `lease-zram` at T = 35 s, with every
§6.4 check. It also confirms the instrument works:

- the API socket and cgroup are found from the session;
- `Locked` is 0;
- zram returns to its starting size at step 9;
- `GET /` reports `Paused` and then `Running`.

**Stop and report** if reclaim returns less than 30% of the VM's private memory. Private memory is
the charge just before step 3. Returned memory is the charge's fall less `Δmem_used_total`. The
measured cycles do not start in that case.

## 9. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | `lease-pause` returns under 5 MiB net at every T | pausing frees nothing |
| P2 | `lease-reclaim-noswap` changes the charge by under 10%, but F is slower than `lease` at T = 35 s | it drops only clean host cache, which the charge excludes and the next read needs |
| P3 | `lease-zram` net ratio at T = 35 s is between 0.35 and 0.60, so criterion 1 is a coin toss | after the drop the charge is small (E17c: about 27 MiB after writeback, up to 108 MiB before), and what is left is kernel and agent state that compresses about 2–3× |
| P4 | at T = 0 s and 5 s, `lease-zram` net ratio is 0.25–0.45 against a charge of 300–700 MiB | the guest page cache (text and `.pyc`) compresses well |
| P5 | `py_import` at T = 35 s: `lease-zram` median `F_total` is below the `sbx` median (E17c N = 1: 778 ms) | lease warm 453 ms, plus about 100–200 ms of swap-in and disk reads |
| P6 | `py_short` at T = 35 s: `lease-zram` median `F_total` is at or above the `sbx` median (E17c: 55 ms), so criterion 2 fails | thousands of swap-in faults plus a cold host cache cost tens of ms, and `sbx` is only 55 ms |
| P7 | the guest's monotonic clock advances across a pause; at T = 0 s and 5 s, a cache drop runs during F in most cycles | kvmclock follows the host TSC |
| P8 | no correctness failure | |

The E17c figures are the bar's order of magnitude only. Criterion 2 is judged against E19-Q's own
`sbx` cells on the same host.

## 10. Phases after E19-Q (outline)

- **Phase 1 (N = 1, all five classes, all arms including `lease-disk`).** This needs the worker
  patch, off by default behind an environment variable, on a branch, like E15's resident patch:
  - pause in the lease tick;
  - resume on the `Exec` path;
  - never pause a lease with an `Exec` or a tracked process;
  - per-VM `memory.swap.max` raised only during the reclaim write;
  - the charge counting `memory.swap.current` scaled by zram's compression ratio.
- **Phase 2 (N = 128).** This uses E17's corpus and host profile, and needs metal approval. It adds
  commands that arrive during a reclaim, mass resume, and cross-VM eviction of shared rootfs page
  cache (§3.2 item 3).
- **Phase 3 (capacity).** Run only with approval after Phase 2. These are ladders at a
  memory-bound squeeze point, where admission counts zram's own memory.

## 11. Reuse and deviations from E15–E17

**Reused:**

- the pycache workspace and library;
- the lease snapshot recipe;
- relay, worker and token bring-up;
- `sample.sh`;
- the `calls.jsonl` record;
- the driver.

**Deviations:**

1. The driver gains a step mode (§5.3).
2. One fresh lease per cycle instead of a replayed session corpus. E19-Q measures a controlled idle
   gap, not a trace's gap distribution.
3. Swap is on at the host level, and allowed for the VM slice only during a reclaim write.
4. The default host is nested, not metal (§5.1).
5. The sampler adds zram and swap fields.

## 12. Risks

- Proactive reclaim on a paused VM may stall in the kernel on pages KVM has mapped. The feasibility
  block measures reclaim time, and the cycle script runs the write under a one-hour watchdog. A
  hang is the failure.
- Some AWS kernels ship zram in an extras package. The preflight check catches this before any
  setup.
- One VM per host is not the N = 128 case. E19-Q answers whether the mechanism is worth building,
  not what it does to density.
