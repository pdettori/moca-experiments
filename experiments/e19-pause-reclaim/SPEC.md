# E19: pause and reclaim for idle lease VMs

Version: 0.3.2, 2026-12-13. **Approved** by the experimenter on 2026-12-13 (review of #50), with the
experimenter's revisions to §7, §8 and §9 below. No measured cycle until `predictions.json` is sealed with the
experimenter.

- 0.3.2, 2026-12-13, before any rig time: the contamination audit (§5.3) is restated. A reclaimed VM keeps its
  swapped pages after its resume until they fault back in, so the audit looks for swap that rises, not swap that is
  there. The swap guard also covers recreated pool cgroups and every unit under `e15.slice`, and swap is closed on
  `system.slice` and `user.slice` for the run. The closing probe is `py_short`: the point's library is checked by
  hash per rung, so a new class would change it (§5.3's fallback).
- 0.3.1, 2026-12-13: criteria 1 and 2 tightened, a latency stop added to the gate, predictions P3 and P5 revised
  and P8 added; review of #50.

v0.3 re-bases E19 on E20's and E21's results. The v0.2.2 text, as merged in #45, is in git history.

- **The lease baseline** is a lease at free-page reporting order 0, not the shipped order 9. E21 cut an idle
  lease's host memory from 343 to 98 MiB at N = 128, so E19's question is now whether pause and reclaim win
  anything on top of that.
- **A DAX variant is added**, to answer "with or without DAX". It uses E20's pinned DAX rootfs.
- **The fixture** is E20's baked rootfs on the AWS metal rig, the same as E20 and E21.
- **No driver change.** E19 runs on E20's harness (with E21's order switch) and E17's corpus shape. A host-side
  helper follows the worker's log and pauses, reclaims and resumes the VM between calls.
- **Stage A** (N = 1, this SPEC) runs first. **Stage B**, under concurrent load, is decided after it, as Phase 2
  was in E20 and E21.

Earlier versions:
- 0.3, 2026-12-13 (draft): re-based on E20 and E21.
- 0.2.2, 2026-12-11: the guard-interference audit.
- 0.2.1, 2026-12-11: review of #45.
- 0.2, 2026-12-10: the metal rig, and Stage B added.
- 0.1, 2026-12-10.

## 1. Question

When a lease VM is idle, does pausing it and compressing its memory into zram save a useful amount of
host RAM, against the best lease we have, while the next command stays faster than per-`Exec`? Does it
help more, or less, with the rootfs on DAX?

E19 compares these strategies for an idle lease VM's memory:

- leave it running, at reporting order 0 (`lease`, E21's best);
- pause it;
- pause it and reclaim without swap;
- pause it and reclaim into zram;
- the same last two with E20's pinned DAX rootfs.

Per-`Exec`, which keeps no VM between commands, is the latency bar.

## 2. Hypothesis

**H.** At T = 35 s after a session's last call, pause plus `memory.reclaim` into zram leaves the VM's net host
memory at no more than half of the order 0 lease's at the same idle age. Net memory counts zram's compressed
pages. The first command after resume, counting the resume itself, is still faster than per-`Exec` at the
median for `py_short` and `py_import`, and no worse at p95.

A small or null result is plausible. At order 0 an idle lease at +45 s holds 72 MiB (`py_import`) to 81 MiB
(`py_analyze`) of its own memory (E21 Phase 1). zram can only compress that remainder, and pages the next
command needs must be decompressed first.

## 3. What changed since v0.2, and what still holds

**From E20 and E21** (moca-experiments `experiments/e20-pmem-dax-rootfs`, `experiments/e21-fpr-order`):

- **The idle footprint.** At N = 128, host memory per idle lease VM at +45 s is:

  | configuration | host memory per idle lease VM |
  |---|---|
  | order 9, shipped | 343.1 MiB |
  | pinned DAX | 269.1 MiB |
  | order 4 | 140.7 MiB |
  | order 0 | 97.7 MiB |

  Lease, order 0, own memory per class at N = 1, +45 s: `py_import` 72, `py_grep` 49, `py_analyze` 81,
  `py_test` 74 and `py_short` 34 MiB.
- **Latency bars on the baked fixture** (E21 Phase 1, N = 1, warm host cache):

  | class | per-`Exec` second call, median | lease second call, median |
  |---|---|---|
  | `py_short` | about 90 ms | 7 ms |
  | `py_import` | about 775 ms | 460 ms |

  These are much wider bars than v0.2 assumed, which used E17c's 55 ms `py_short`.
- **Why order 0 is still the baseline.** E21's criterion 2 failed on two small commands at order 0: lease
  `py_shmem` (p95 22.5 to 31.2 ms at N = 128) and a single-sample per-`Exec` `py_short` miss at N = 1. E19's
  baseline is a memory baseline, and order 0 is the strictest one: a saving against it also holds against order 4,
  which moca#1314 proposes as the default. E19 measures its own lease and `sbx` latency in the same run, so E21's
  miss does not carry into E19's bars.
- **The measures carry over:** E20's "own memory" figure (private pages less the pmem mapping's) and its
  deviation D5 shared cost, `max(rootfs resident, pin)`.

**Still holds from v0.2 §3** (checked at moca `f65d7098`; re-checked where noted at `4902a5e5`):

- **Swap is off per cgroup.** On the rig, `e15.slice` and `e15-vms.slice` have `memory.swap.max` = 0, as are
  `microvm-vms.slice` and the SBX slices in moca. E19 raises both rig slices to `max` at runtime, after the
  snapshots are built, with a swap guard (§5.3) holding every VM's own limit at 0 except a probe's during its
  reclaim write.
- **The worker would see a reclaimed VM as free.** `LeaseBytes` falls when pages move to swap, and zram's pool
  is not charged to the VM. This does not affect E19's N = 1 stage. A patch would need it.
- **Reclaim evicts clean host page cache first.** That cache is already outside the charge, which is why
  `lease-reclaim-noswap` exists.
- **The guest's drop timer is `time.AfterFunc`** on the guest's monotonic clock. It may fire on resume: at
  T = 0 s and 5 s the drop's 30 s can fall inside the pause.
- **Busy VMs must not swap.** Swap is allowed only during the reclaim write (§5.3).
- **New at `4902a5e5`:** a VM's API socket is `<jail root>/run/firecracker.socket`
  (`launcher_firecracker.go`, `apiSockRelPath`). The worker logs `vmpool: lease start workspace_key=... vm=...`
  (`lease.go`) and every finished `Exec` as `vmpool: exec req=... workspace_key=... vm=... start_ms=...
  dur_ms=...` (`runner.go`). §5.3's helper relies on all three.
- **Only the snapshot memfile is locked.** The worker mlocks the shared memfile (`RaiseMemlockLimit`). A VM's own
  copy-on-write pages are anonymous and not locked, so reclaim can move them. Bring-up checks `VmLck` (PLAN).
- **Snapshot builds refuse swap.** So every leaf is built before zram is turned on.

## 4. Arms

All arms are lease mode (`ship-300`, the 30 s drop on) on the baked fixture, except `sbx`.

| arm | leaf | after the lease has been idle T s | T |
|---|---|---|---|
| `sbx` | blk, order 0 | per-`Exec`: the latency bar | – |
| `lease` | blk, order 0 | nothing: the memory and latency baseline | 0, 5, 35 |
| `lease-pause` | blk, order 0 | pause; resume before the next call. Control: expect no memory returned | 35 |
| `lease-reclaim-noswap` | blk, order 0 | pause, then `memory.reclaim` with swap still off. Control: the cost of evicting host cache | 35 |
| `lease-zram` | blk, order 0 | pause, then `memory.reclaim` with zram swap allowed: **the hypothesis** | 0, 5, 35 |
| `lease-dax` | pinned DAX, order 0 | nothing: the DAX baseline | 35 |
| `lease-zram-dax` | pinned DAX, order 0 | pause, then reclaim into zram: **the DAX variant** | 35 |

T = 35 s is after the guest's 30 s drop; T = 0 s and 5 s are before it.

Two arms of v0.2 are cut:
- **`lease-disk`** (swap on a disk) needs a scratch disk and a no-secrets check, and it cannot beat zram's
  latency.
- **`lease-snapshot`** needs the experimenter's approval, as in v0.2.

## 5. Procedure

### 5.1 Host

The AWS metal rig of E15 to E21, the experimenter's choice. It keeps E20's and E21's snapshots and harness.
Every change goes in a new rig manifest (`e19-manifest.md`) with its undo.

Preflight, recorded in `params.json`:
- the kernel;
- `memory.reclaim` present;
- zram `backing_dev` = `none`;
- zswap off;
- `vm.swappiness` and `vm.page-cluster`;
- the zram algorithm and size.

### 5.2 Fixture

- **Leaves:**
  - `e20-b17233c8-baked-blk-o0`, E21's;
  - a new `e20-b17233c8-baked-dax-o0`, built with `snapshot-e20.sh --fixture baked --dev dax --fpr-order 0`
    before zram is on;
  - the DAX arms run pinned (`E20_ROOTFS=pmem-dax-pin`, E20's pin helper).
- **zram,** after the builds:
  - one device, lz4, 8 GiB;
  - `vm.page-cluster` 0;
  - `swapon` at top priority, no other swap.
- **The slices:** `e15.slice` and `e15-vms.slice` get `MemorySwapMax=infinity` at runtime
  (`systemctl set-property --runtime`). The undo goes in the manifest.

### 5.3 One cycle

A **cycle** is one session of a phase corpus (E20's `phase0_corpus.py`, extended):

| call | class | sent at | role |
|---|---|---|---|
| 0 | `c` | – | prime: warms the class's files |
| 1 | `py_analyze` | right after call 0 | prime: leaves the heaviest state |
| 2 | `c` | offset `cap(py_analyze) + T + 15 s` from call 1's send | **F**, the first command after the idle |
| 3 | `c` | right after F | **S**, the second command |
| 4 | `py_short` | right after S | the closing probe |

`c` is `py_short`, `py_import` or `py_grep`. The analyze cap is lowered to 20 s, so the idle age at F is T + 15 s
plus up to 5 s. The age is recorded per cycle and matched between arms.

A **cell** is one N = 1 rung with eleven such sessions (E20's Phase 1 shape: session 00 is the warm-up). It
runs one arm, T and class.

**The pauser** (`rig/pauser.py`) runs beside the rung. It follows `worker.log`. When it sees call 1's `exec`
line for a session, it does the following:
1. **Wait.** Wait until that call's end plus T: `start_ms + dur_ms + T`.
2. **Act** on the session's VM (the `vm=` in the lease's `lease start` line), by arm:
   - `lease`, `lease-dax`: nothing.
   - `lease-pause`: `PATCH /vm Paused` on `<jail>/run/firecracker.socket`.
   - `lease-reclaim-noswap`: pause, then write `memory.current` to the VM cgroup's `memory.reclaim`, with its
     `memory.swap.max` at 0.
   - `lease-zram`, `lease-zram-dax`: pause, set the VM cgroup's `memory.swap.max` to `max`, write
     `memory.current` to `memory.reclaim`, then set it back to 0. Reclaim returns `EAGAIN` when it frees less
     than asked, which is expected here; the bytes freed are recorded.
3. **Resume** with `PATCH /vm Resumed` at call 1's `start_ms` + the F offset − 3 s, then check `GET /` reports
   `Running`. The resume time is recorded as `resume_ms`.
4. **Fault check.** If F's `exec` line shows F was sent before the resume completed, the cycle is an instrument
   fault and is excluded.

**The swap guard** (`rig/swapguard.py`) polls `e15.slice` at 10 Hz and writes `memory.swap.max` = 0 once to every
cgroup under it but `e15.slice` and `e15-vms.slice` themselves: every VM cgroup, and the worker's and relay's units.
It keys each write by the cgroup's path and inode, so a pool cgroup the worker removes and creates again is written
again. It never rewrites a cgroup it has written, so the pauser is the only later writer of a probe's limit. For the
run, `system.slice` and `user.slice` also get `MemorySwapMax=0`, so nothing outside `e15.slice` can swap.

**The contamination audit** works on the samples (1 Hz) and the pauser's rows:
- a VM's `memory.swap.current` may rise only inside its own act window, from the pauser's act to its resume. A
  reclaimed VM keeps swapped pages after the resume until they fault back in, so swap that stays is not a flag;
  swap that rises outside the window is;
- the host's swap in use (`SwapTotal` − `SwapFree`) must equal the VMs' summed `memory.swap.current` within 8 MiB;
- the pauser reads `memory.swap.max` back as 0 after every reclaim write.

A flag marks every cycle whose span holds it. Flagged cycles are reported and excluded.

**Correctness** is checked after each cycle:
- F, S and the closing probe succeed, which covers vsock and the guest agent after a resume;
- whether the guest's idle drop ran before F is read from the sampled fall in own memory, as in E20 and E21. The
  closing probe is `py_short`: a `py_vmstat` class would change the point's library, which `rung.sh` checks by hash.

### 5.4 Schedule

| cells | arms | T | classes | samples per cell |
|---|---|---|---|---|
| main | `lease`, `lease-zram` | 0, 5, 35 | `py_short`, `py_import`, `py_grep` | 10 |
| DAX | `lease-dax`, `lease-zram-dax` | 35 | same | 10 |
| controls | `lease-pause`, `lease-reclaim-noswap` | 35 | same | 4 |
| bar | `sbx` | – | same | 10 |

The cells run in a seeded order. There are about 300 cycles of about 45 s, plus rung overhead: about 4.5 hours.

## 6. Measurements

- **The pauser,** per cycle:
  - the pause, reclaim and resume times;
  - the reclaim writer's system CPU;
  - the bytes requested and reclaimed;
  - F's idle age.
- **`vm_sampler.py`** at 1 Hz, extended (PLAN). Per VM: `memory.swap.current`, `memory.stat` `anon` and
  `file`, and `smaps_rollup`. Per host: zram `mm_stat` (`orig_data_size`, `compr_data_size`,
  `mem_used_total`), `MemAvailable` and PSI.
- **Net memory of a reclaimed VM:** `own + swap.current × (mem_used_total / orig_data_size)`. That is the VM's
  pages left in RAM, plus its share of zram's real cost, at the zram-wide compression ratio. With one paused VM
  at a time, the zram pool's growth during its cycle is a cross-check.
- **The net ratio:** at the reading just before F, the zram arm's net memory over the `lease` arm's own memory,
  at the same T and class (medians).
- **First-command time:** `F_total = resume_ms + F.observed_ms`, against the `sbx` cell's per-`Exec` calls.

## 7. Criteria (to confirm before the seal)

1. **Memory.** At T = 35 s, for `py_import` and for `py_grep`, the median net ratio of `lease-zram` against
   `lease` is at most 0.50. For `py_import` the median saving, `lease` own memory less `lease-zram` net memory,
   is also at least 30 MiB per VM. `py_short` holds only about 34 MiB and is reported, not judged. T = 0 s and
   5 s are reported but not judged.
2. **Latency.** For `py_short` and `py_import`, at each T, `lease-zram` keeps at least half of the lease's lead
   over per-`Exec`:
   - its median `F_total` is at most the midpoint of the `lease` arm's median F and the `sbx` arm's median F, at
     the same class (and, for `lease`, the same T);
   - its p95 `F_total` is no higher than `sbx`'s p95, or within 2 ms of it (E21's floor).

   S, the second command after the resume, is reported against the `lease` arm's S, median and p95, as a check on
   swap-in costs that last past F. It is not judged.
3. **Correctness.** No failure, no contamination, and no instrument-fault cycle above 10% of a cell's cycles.

**The DAX variant is reported, not judged:**
- `lease-zram-dax` net ratio against `lease-dax`;
- `lease-zram-dax` net memory against `lease-zram`'s;
- their `F_total` against each other.

**Controls:**
- `lease-pause` returns less than 5 MiB.
- `lease-reclaim-noswap` changes own memory by less than 10%.

**Decision:**

| outcome | meaning |
|---|---|
| 1, 2 and 3 hold | Stage B under load, then a worker patch design |
| 1 holds and 2 fails only at T = 0 or 5 s | Stage B, limited to long idle |
| 1 holds and 2 fails at T = 35 s | report the trade; Stage B only if the experimenter chooses it |
| 1 fails | stop: E21's order 0 already took what reclaim would win |

## 8. Gate (the first cells)

The first cells run `lease`, `lease-zram` and `sbx` for `py_import`, the lease arms at T = 35 s. Stop and report
if either holds:
- **memory:** `lease-zram`'s median net memory is not at least 15 MiB and 25% below the `lease` arm's median own
  memory, at the same reading (just before F) and class: the denominator §6's net ratio uses;
- **latency:** `lease-zram`'s median `F_total` is above the `sbx` arm's median F.

## 9. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | `lease-pause` returns under 5 MiB | pausing frees nothing |
| P2 | `lease-reclaim-noswap` changes own memory by under 10% | it drops clean host cache, which own memory excludes |
| P3 | `lease-zram` net ratio at T = 35 s, `py_import`: 0.30–0.55, and criterion 1 holds | once paused, the host can swap every guest page, kernel and agent included; lz4 compresses such memory about 3×, and zero-filled pages cost almost nothing in zram. About 72 MiB nets to roughly 25–35 MiB |
| P4 | at T = 0 s and 5 s, before the drop, the net ratio is 0.25–0.45 | the guest page cache is still there, and compresses well |
| P5 | at T = 35 s, criterion 2 holds for `py_import`; `py_short`'s median `F_total` is 30–80 ms, so its bar (about 48 ms) is uncertain | every page F touches faults back from zram one 4 KiB page at a time, and reclaim may evict the rootfs's host page cache, so F re-reads it from disk. The `py_import` bar is about 618 ms |
| P6 | `lease-zram-dax` nets 10–40 MiB less than `lease-zram` | pinned rootfs pages are shared and locked, so neither copy is in the VM's own memory, but the guest's anonymous memory is the same |
| P7 | no correctness failure | |
| P8 | `lease-zram-dax`'s median `F_total` for `py_import` is below `lease-zram`'s | the pinned DAX rootfs cannot be evicted by reclaim, so F reads no rootfs from disk |

## 10. After Stage A

- **Stage B**, under concurrent load, is v0.2 §5.5's design, re-based on order 0. It runs only if criterion 1
  holds, and only with approval.
- **A worker patch** (pause in the lease tick, resume on the `Exec` path) comes after Stage B, and only if
  Stage B holds.

## 11. Reuse and deviations

**Reused:**
- E20's harness profile with E21's order switch;
- `vm_sampler.py`;
- `phase0_corpus.py`;
- `phase0_readings.py`'s session-to-VM mapping;
- the per-cell layout;
- E17's pycache workload on the baked fixture.

**New:**
- `rig/pauser.py` and `rig/swapguard.py`;
- the sampler's zram and swap fields;
- the corpus's prime-and-F shape;
- the cell runner;
- the analysis.

**Changed from v0.2:**
- no driver step mode: the pauser follows the worker log instead;
- the baseline lease is order 0;
- the DAX arms are added;
- `lease-disk` is cut.

## 12. Risks

- **The pauser can be late.** It acts on log lines. If the worker's log lags, the pause comes late or the
  resume does not finish before F. Both are measured, and step 4 of §5.3 excludes such cycles.
- **Other idle leases.** Each cell's earlier sessions leave idle leases alive for up to 300 s. Their memory is in
  the host total but not in the probe's per-VM figures, which follow the session's own VM. They never swap: the
  guard holds them at 0.
- **The drop may fire on resume.** At T = 0 s and 5 s the guest's drop timer may fire at resume (§3). The
  recorded drop counter shows when it did.
