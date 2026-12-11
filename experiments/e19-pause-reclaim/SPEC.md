# E19: pause and reclaim for idle lease VMs

Version: 0.2.2, 2026-12-11 (draft): §5.5 defines the guard-interference audit §3.2 cites.
Version: 0.2.1, 2026-12-11 (draft): review of PR #45. The swap guard is one-shot at cgroup creation
(§3.2 item 1); the free-page check gates only T = 35 s (§6.3); the T = 0/5 s baseline wording (§7).
Version: 0.2, 2026-12-10 (draft). Not approved: no measured cycle until `predictions.json` is sealed
with the experimenter.
2026-12-10 (v0.2): the experimenter chose the AWS metal rig as the host (§5.1). Stage B is added: the
same cycle under concurrent load, at E17's N = 128 point (§5.5), because latency under load matters.
Swap is now gated per VM instead of per slice, so background VMs never swap (§3.2 item 1).
Version: 0.1, 2026-12-10 (draft).

This version specifies **E19-Q**, the quick experiment. It needs no moca change. It has two stages:

- **Stage A:** one VM on a quiet host, covering the prompt's Phase 0 and a small N = 1 latency check.
- **Stage B:** probe VMs under a concurrent background load, a cut-down Phase 2.

Phases 1 to 3 are outlined in §10. They get their own sections once E19-Q has answered whether they
are worth running.

## 1. Question

When a lease VM is idle, does pausing it and reclaiming its memory on the host return a useful
amount of RAM, while the next command stays faster than per-`Exec` SBX?

E19 compares strategies for an idle lease VM's memory, all on moca's own runtime:

- leave the VM running, as shipped;
- pause it;
- pause it and reclaim without swap;
- pause it and reclaim into zram.

Per-`Exec`, which keeps no VM between commands, is the bar for latency.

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
   rig). E19-Q sets the ancestors to `max` for the whole run. A **swap guard** then sets
   `memory.swap.max` to 0 on every cgroup under them as it appears: the worker's and every VM's. The
   cycle script raises one probe VM's limit only for the duration of its reclaim write (§5.3). No
   VM swaps while it runs, and Stage B's background VMs never swap (§5.5).

   **The guard is one-shot, never a sweep.** It watches the VM slice for new cgroup directories (inotify
   `IN_CREATE`) and writes 0 once, at each cgroup's creation. It never revisits a cgroup. So a probe's
   raised limit cannot be reset during its reclaim write, even while per-`Exec` cgroups keep appearing
   beside it. Three details make that hold:
   - **Startup:** if the guard starts after cgroups already exist, it sets each existing one once.
   - **Probe write ownership:** the cycle script writes each probe's limit after the guard's
     creation-time write, and is the only writer afterwards.
   - **Audit:** the contamination check (§5.5) is a separate reader. It flags any probe whose
     `memory.swap.max` reads 0 during its act window as guard interference, and that cycle is
     excluded. Such a cycle is not recorded as an ordinary partial `EAGAIN` reclaim.
2. **The worker would see a reclaimed VM as free.** The lease charge (`LeaseBytes`, from moca #974)
   is `memory.current` less the clean page cache. Swapped pages leave `memory.current` and appear in
   `memory.swap.current`. zram's own pool is not charged to the VM's cgroup. The worker's per-VM
   budget would therefore count a reclaimed VM at almost nothing while the host still holds its
   compressed pages. Only host `MemAvailable` sees them. This does not affect E19-Q, which runs a
   fixed number of sessions well inside the host's memory. The Phase 1 patch and Phase 3 admission
   must handle it.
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
6. **Host.** The prompt forbade metal without approval, and asked for E17's host profile in Phase 2.
   The experimenter approved the AWS metal rig on 2026-12-10, so both stages run on E17's host
   (§5.1).
7. **zswap is built into the rig's kernel.** It is off by default. If it were on, it would compress
   pages in front of zram. The preflight requires it off.

## 4. Arms

All arms run the same shipped lease mode at the same moca pin. Stage A runs one lease VM at a time;
Stage B runs a subset of the arms under load (§5.5).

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

The host is the AWS metal rig that ran E15 to E17 (`<RIG_IP>` in scripts, from the environment). The
experimenter approved it on 2026-12-10. It is a dedicated experiment host, not shared, so swap may
be enabled there. Every change goes in the rig manifest with its undo line, as for E17.

A read-only check on 2026-12-10 found the following:

| item | value |
|---|---|
| kernel | 7.0.0-1017-aws, Ubuntu 24.04.5 |
| CPU and memory | 96 vCPUs, 377 GiB |
| swap | none |
| `vm.swappiness`, `vm.page-cluster` | 60, 3 |
| zram | module present, not loaded |
| zswap | built in, off |
| transparent huge pages | `madvise` |
| `memory.reclaim` | present |
| Firecracker | v1.17.0 under `/srv/e15/bin` |
| moca services | none running, and no VMs |
| E15 slices | not present: `rig/setup.sh` recreates them |

The newest snapshot there is E17c's, at moca `e5ae5151`. E19 builds its own at the pin (§5.2).

Because the host is metal, E19-Q's latencies are comparable with E17's metal figures. The bias from
nested virtualisation that v0.1 discussed does not apply.

Preflight, recorded in the run's `params.json`:

- kernel version;
- `memory.reclaim` present in the VM cgroup;
- whether `memory.reclaim` takes `swappiness=`;
- `modinfo zram`, and zram `backing_dev` = `none`, so no zram writeback reaches disk;
- zswap `enabled` = `N`;
- `vm.swappiness` and `vm.page-cluster`, and the transparent huge pages mode;
- Firecracker and jailer versions;
- moca pin and snapshot id;
- the guest kernel;
- the rootfs device and mount (virtio-blk, read-only, as shipped). E20 measures the same leases
  with the rootfs on virtio-pmem with DAX, which shrinks what E19 can reclaim
  (`experiments/e20-pmem-dax-rootfs/SPEC.md` §9).

### 5.2 Fixture

Reuse E17's instrument as far as it goes:

- the `pycache` workspace (`experiments/e17-lease/workload/build_pycache_workspace.sh`);
- the `library.json` command classes;
- a 1024 MiB lease snapshot `e19-<pin8>-1024`, built at the pinned moca commit the way E17c built
  `e17c-<pin>-1024` (lease features and `balloon-fpr-v1`), before zram is turned on;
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
   - `lease-reclaim-noswap`: pause, then write `memory.current` to `memory.reclaim`, with the VM
     cgroup's `memory.swap.max` left at 0.
   - `lease-zram`: pause, set the VM cgroup's `memory.swap.max` to `max`, write `memory.current` to
     `memory.reclaim`, then set it back to 0. Swap entries already written stay in zram; the limit
     only stops new ones.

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

Stage A has 252 lease cycles of about 50 s each, plus 60 short `sbx` calls. That is about 3.5 hours
of host time. Stage B (§5.5) adds about 2 hours. Setup takes about 2 hours, and includes the
snapshot build.

### 5.5 Stage B: under concurrent load

Stage A measures one VM on a quiet host. Pause and reclaim could cost more under load, in three
ways:

- many VMs resuming at once contend for swap-in and CPU;
- reclaim and compression take CPU from busy VMs;
- reclaim evicts shared host page cache that other VMs read (§3.2 item 3).

Stage B measures these at E17's N = 128 point.

**Load.**

- **Background: 96 sessions** replay E17's `pycache` corpus in shipped lease mode, using the
  unmodified driver with `--lease-mode` and the corpus seed E17c used at N = 128. Their idle leases
  are never paused. The swap guard keeps their `memory.swap.max` at 0.
- **Probes: 32 sessions** in the driver's step mode on the **same worker**, which brings the total
  to E17's 128. A probe session that never sends `set_mode` runs per-`Exec`, so the `sbx` probes
  share the worker, the load and the host page cache with the lease probes.

**Cycle.** All 32 probes run the §5.3 cycle in lockstep, with one arm and class per cycle, at
T = 35 s:

1. Prime all 32 together.
2. Idle 35 s.
3. Act on all 32 at once. In `lease-zram`, that is 32 reclaim writes in parallel.
4. Hold to an idle age of 50 s.
5. Resume all 32 in the same instant.
6. Send all 32 first commands together.

Step 5 is the prompt's "many VMs resuming at once" case. The `py_analyze` priming of 32 VMs is a load
spike, but every arm has it. The `lease` cycles, with no pause or reclaim, are the control for
everything that is not the pause.

**Command during a reclaim.** In 3 extra `lease-zram` cycles, the script sends F 0.5 s after the
reclaim writes start. It kills the writers first; `memory.reclaim` is interruptible by a signal.
Then it resumes the VMs and sends F. This is the prompt's "commands that arrive while a reclaim is
in progress" case.

**Schedule.**

| cells | arms | classes | cycles |
|---|---|---|---|
| main | `sbx`, `lease`, `lease-zram` | `py_short`, `py_import` | 8 each |
| control | `lease-pause` | same | 4 each |
| during reclaim | `lease-zram`, F sent 0.5 s into the reclaim | `py_import` | 3 |

Every cycle gives 32 samples, so the main cells give 256 samples per arm and class. That gives a p95
worth judging, unlike Stage A's 10 reps. The background warms up for E17's warm-up period before the
first cycle. The cycles run in a seeded random order. There are 59 cycles of about 75 s, so about
1.25 hours, plus the warm-up.

**Measured in Stage B as well as §6:**

- **Background latency.** Each background call's `observed_ms` over its class's median in the
  `lease` cycles, for calls that overlap a probe act or resume window. This is compared between
  `lease-zram` and `lease` cycles, and is the harm the probes do to their neighbours.
- **Host CPU** during the act and resume windows: the reclaim writers' total system CPU, and
  `/proc/stat` busy time.
- **PSI.** `total=` deltas for memory, CPU and I/O, per window.
- **Contamination.** Two rules, and a cycle that breaks either is reported and left out of the verdict:
  - **Background swap:** any background cgroup with `memory.swap.current` above 0 at any sample flags
    the cycles it overlaps.
  - **Guard interference:** a probe whose `memory.swap.max` reads 0 at any sample of its act window,
    from the moment the cycle script raised it until the reclaim write returns, flags its cycle (the
    audit of §3.2 item 1). Such a cycle is not counted as an ordinary partial `EAGAIN` reclaim. The
    same rule applies to Stage A's single probe.
- **Memory.** Net per probe VM, which is the zram growth over the cycle divided over the 32 probes.
  It counts only if the contamination check is clean.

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
  over the last 2 s before step 3. It is a check only at T = 35 s, where reporting has had time to
  finish. At T = 0 s and 5 s, step 3 comes 0–5 s after the prime, while the balloon may still be
  returning the pages the prime freed. A larger fall there is expected: it is recorded per cycle,
  not counted as an instrument fault.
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

These follow the prompt's proposed criteria. Criteria 1 to 3 are Stage A's, at N = 1. Criteria 2L
and 4L are Stage B's, under load.

1. **Memory.** At T = 35 s, the median net ratio of `lease-zram` is at most 0.50. T = 0 s and 5 s
   are reported against their own `lease` baselines but not judged. They are measured before the
   guest's 30 s drop (F arrives at idle 15 s and 20 s), so their `lease` baseline is the pre-drop
   footprint, while T = 35 s is measured after the drop.
2. **Latency, quiet host.** For `py_short` and `py_import`, at each T, the median `F_total` of
   `lease-zram` is below the `sbx` median. Its p95 is no higher than the `sbx` p95. With 10 reps,
   p95 is close to the maximum, so one slow cycle fails it. That is stated, not corrected after the
   fact.
3. **Correctness.** No failure under §6.4, in either stage.

   **2L. Latency under load.** In Stage B, for `py_short` and `py_import`, the `lease-zram` probes'
   median `F_total` is below the `sbx` probes' median, and their p95 is no higher than the `sbx` p95.
   Both are taken over 256 samples.

   **4L. No harm to neighbours.** In Stage B, background calls that overlap an act or resume window
   of `lease-zram` cycles have a p95 no more than 10% above the same windows in `lease` cycles.

**Controls**, which must hold for the other criteria to count:

- `lease-pause` returns no more than 5 MiB of net RAM.
- `lease-pause` `F_total` is within 10 ms of `lease` F, in Stage A. In Stage B, its median is within
  10% of `lease`'s.
- `lease-reclaim-noswap` changes the charge by less than 10%.
- Stage B's contamination check leaves at least 6 of every 8 main cycles in the verdict.

If a control fails, the instrument is wrong, and E19-Q reports that instead of a verdict. E11
published conclusions from a defective instrument; these controls are the guard.

**Decision:**

- 1, 2, 2L, 3 and 4L hold: go to Phase 1.
- 1 holds, and 2 or 2L fail only for `py_short`, or only at T = 0 s and 5 s: go to Phase 1, limited
  to long idle and import-bound work.
- 1 fails, 2L fails for `py_import`, or 4L fails: stop.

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
| P9 | Stage B: `lease-zram` `py_import` median `F_total` is under 1.3× its Stage A value, and below the `sbx` probes' median, so 2L passes for `py_import` | 32 VMs swap in about 1–3 GiB in total, which 96 cores decompress in well under a second |
| P10 | Stage B: `py_short` fails 2L, as in P6 | same cause, with more contention on the host page cache |
| P11 | Stage B: 4L passes. Background p95 in `lease-zram` windows is within 5% of `lease` windows | 32 reclaims of under 110 MiB each cost a few core-seconds on a 96-core host |
| P12 | Stage B: a command during a reclaim adds under 50 ms over a normal `lease-zram` F | killing the writer and resuming is fast; the extra cost is the pages already swapped |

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
- **Phase 2 (N = 128, the patch).** Stage B measures probe VMs reclaimed by a script under a load
  that is never reclaimed. Phase 2 runs the patch, so that every idle lease in the corpus is paused
  and reclaimed on the worker's own schedule. The trace's own gaps then decide which commands meet a
  paused VM, and the worker's admission sees the reclaimed VMs. It reuses E17's corpus on the same
  metal host.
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
2. Stage A uses one fresh lease per cycle instead of a replayed session corpus. It measures a
   controlled idle gap, not a trace's gap distribution. Stage B's background replays the corpus
   unchanged, and only its probes run in step mode.
3. Swap is on at the host level and on the slices. A swap guard holds every cgroup's limit at 0,
   except one probe VM's during its reclaim write.
4. The sampler adds zram and swap fields.

## 12. Risks

- Proactive reclaim on a paused VM may stall in the kernel on pages KVM has mapped. The feasibility
  block measures reclaim time, and the cycle script runs the write under a one-hour watchdog. A
  hang is the failure.
- The swap guard races a new VM. A background VM could swap in the milliseconds between its cgroup
  appearing and the guard's write. The contamination check (§5.5) catches it.
- Stage B's probes are reclaimed in lockstep, which is harsher than a real worker would be. A pass is
  robust to that. A fail at mass resume should be checked with staggered resumes before it means
  "stop".
- E19-Q answers whether the mechanism is worth building. It does not answer what the mechanism
  does to density; that is Phase 3.
