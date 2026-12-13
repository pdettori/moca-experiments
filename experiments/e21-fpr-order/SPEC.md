# E21: free-page reporting order for idle lease VMs

2026-12-12: **E21 is run and reported** (`RESULTS.md`). Criterion 1 holds (71.5% at +45 s), 3 and 4 hold, criterion 2
fails on two small commands (`py_shmem` refaults after a large free); 6 of 8 predictions hold.
Version: 0.2, 2026-12-11. **`predictions.json` sealed** after Phase 0 (gate passed), before Phases 1 and 2.
**Approved** by the experimenter on 2026-12-11, with `PLAN.md` and the §7 criteria
as proposed. No measured run until `predictions.json` is sealed with the experimenter.
Version: 0.1, 2026-12-11 (draft).

## 1. Question

An idle lease drops its guest page cache after 30 s, and free-page reporting hands the freed memory back to
the host. E20 found that this returns almost nothing when the freed cache came from rootfs reads:
`py_import`'s VM held 177 MiB at +15 s and 181 MiB at +45 s (E20 Phase 0 and Phase 1, blk). Reporting only
returns free blocks of at least the reporting order, which is 2 MiB by default. Dropped page cache leaves
4 KiB fragments.

Does a lower reporting order return that memory? What does it cost in CPU and command latency?

E21 compares three settings of the guest kernel's `page_reporting.page_reporting_order` in shipped lease
mode:
- the default;
- order 4, which reports 64 KiB blocks;
- order 0, which reports single 4 KiB pages.

If it works, it is a one-line change for moca. A memory strategy that needs no image change, pin or worker
change would stand against E20's DAX, which needed all three.

## 2. Hypothesis

**H.** With order 0, an idle lease's host memory at +45 s falls by at least 15% against the default, at
N = 128. Most of the fall comes from page cache the drop freed, which the default order leaves unreported.
No command class gets slower beyond noise, and the VMM's CPU rises by under 10%.

A null result is plausible. The drop may free less than E20's numbers suggest. Guest allocations may reuse
the freed fragments before they are reported. Or the extra reports may cost more CPU than they save.

## 3. What the code says

Checked against the guest kernel E20 ran (Linux 6.18.44, the E17c guest kernel), Linux v6.18's source, and
moca `b17233c8`, E20's pin.

1. **The parameter exists, and it is live.** `mm/page_reporting.c` defines `page_reporting_order` with
   `module_param_cb(..., 0644)`. It is settable at boot (`page_reporting.page_reporting_order=N`) and at
   runtime (`/sys/module/page_reporting/parameters/page_reporting_order`). The reporting loop reads it on
   every pass. The guest kernel image contains the symbols `page_reporting.page_reporting_order` and
   `page_reporting_process`.
2. **The default on x86 is the pageblock order.** `page_reporting_register` uses the driver's order if it set
   one, else `pageblock_order`. `virtio_balloon` sets its own order, 5, only on ARM64 with 64 KiB pages. On
   this x86 guest the default is 9 (2 MiB) with `CONFIG_HUGETLB_PAGE`, else 10 (4 MiB). Phase 0 reads the
   value from sysfs rather than assuming it.
3. **The driver's own comment names a cost.** Reporting below the host's huge-page size can split the
   host's transparent huge pages. moca's guest memory is the memfile mapped `MAP_PRIVATE`, with no huge
   pages configured (E20 SPEC §3.1). The rig's host THP mode is `madvise`, so splitting should not apply.
   Phase 0 checks the host's `thp_split_*` counters.
4. **moca already reports.** The lease snapshot has a reporting balloon (`build-snapshot.sh`,
   `free_page_reporting: true`, feature `balloon-fpr-v1`). Firecracker discards each reported range from the
   guest memory mapping. moca sets no reporting order anywhere.
5. **How moca would ship it.** Either one boot argument in `build-snapshot.sh`, which needs a snapshot
   rebuild, or a sysfs write by the guest agent at lease start. The second needs no rebuild and can be per
   mode. E21 uses the boot argument, so each arm is a snapshot leaf like E20's.

## 4. Design

### 4.1 Arms

All arms use E20's pin (`b17233c8`), its baked rootfs tree (`results/raw/rig/tree-baked.json` in
`data-v9`) and its blk rootfs device. Only the boot arguments differ.

| arm | boot argument | leaf |
|---|---|---|
| `o-def` | none: the kernel's default (Phase 0 records it) | `e20-b17233c8-baked-blk`, E20's leaf as built |
| `o4` | `page_reporting.page_reporting_order=4` | `e20-b17233c8-baked-blk-o4` |
| `o0` | `page_reporting.page_reporting_order=0` | `e20-b17233c8-baked-blk-o0` |

Modes: `ship-300` (lease, the drop at 30 s) and `sbx` (per-`Exec`, for latency).

### 4.2 Instrument

E20's instrument is reused unchanged except for the switch and the CPU fields below:
- `rig/vm_sampler.py`;
- the Phase 0 and Phase 1 cell shape;
- `analysis/phase0_readings.py`, `phase1_summary.py` and `phase2.py`, with D5's shared cost;
- the per-session VM mapping;
- the `E20=1` harness profile.

The deviations:

1. The E20 harness profile gains `E20_FPR_ORDER` (unset, `4` or `0`), which appends `-o<N>` to the leaf name
   and to the runs root. `snapshot-e20.sh` gains `--fpr-order N`, and E20's build patch gains an
   `E20_EXTRA_BOOT_ARGS` hook. With the switch unset, every path is E20's.
2. `vm_sampler.py` also records each Firecracker process's CPU time (`utime` and `stime` from
   `/proc/<pid>/stat`), and the host's `thp_split_*` counters from `/proc/vmstat`.
3. The verify VM of each new leaf prints the guest's reporting order from sysfs, and the build fails if it
   is not the arm's.

## 5. Measurements

E20 §5's measurements, with these as the headline:

- **Host memory per VM** at +15 s and +45 s: own memory plus the shared rootfs cost over N, as in E20 after
  D5.
- **The VMM's CPU:**
  - per lease VM, the Firecracker process's CPU seconds over the window, per session hour;
  - per `sbx` command, the same per call;
  - the host's busy CPU share.
- **Latency:** per class, first and later calls, median and p95; restore time.
- **Host THP splits:** the change in `thp_split_page` and `thp_split_pmd` over each rung.

## 6. Phases

- **Phase 0, one VM, about 1 hour.** These are E20's Phase 0 cells, lease mode only: `py_import`,
  `py_grep` and `py_analyze` × three arms.
  - **Gate:** at `py_import`'s +45 s reading, `o0` holds at least 32 MiB and 10% less own memory than
    `o-def`. If not, stop and report.
  - **Also recorded:** each arm's actual order (sysfs), and whether the drop's freed pages are reported by
    +45 s.
- **Phase 1, N = 1, about 4 hours.** E20's Phase 1 shape: eleven sessions per cell, the first a warm-up.
  - Lease: the five classes × three arms.
  - Per-`Exec`: `py_short`, `py_import` and `py_grep` × `o-def` and `o0`, for latency.
- **Phase 2, N = 128, about 3.5 hours.** Five rungs of E17's pycache corpus on point `pycache-baked`, in a
  seeded order:

  | rung | mode | arm |
  |---|---|---|
  | 1 | `ship-300` | `o-def` |
  | 2 | `ship-300` | `o4` |
  | 3 | `ship-300` | `o0` |
  | 4 | `sbx` | `o-def` |
  | 5 | `sbx` | `o0` |

  Rung 1 repeats E20's rung 3 as this run's own control.

## 7. Criteria (approved 2026-12-11)

1. **Memory.** At N = 128 in lease mode, host memory per VM at **+45 s** with `o0` is at least 15% below
   `o-def`. +45 s is the judged reading because the drop runs at 30 s, and reporting acts on what it frees.
   +15 s is reported.
2. **Latency.** No class's p95 is more than 5% slower with `o0` than `o-def`, for first or later calls, in
   either mode, at N = 1 or N = 128. A class within 2 ms of `o-def` passes regardless. E20 showed a 16 ms
   class can miss a pure 5% bar by 1 ms. Restore p95 is no more than max(5%, 5 ms) slower.
3. **CPU.** The VMM's CPU per lease session hour with `o0` is at most 10% above `o-def`. The host's busy
   share rises by at most 2 percentage points.
4. **Correctness.** No failed call that the arm causes.

**Controls:**
- **Cross-check:** the population cross-check of E20 D3/D5 lies within 0.90–1.10 on every lease rung.
- **Repeatability:** rung 1 (`o-def`) agrees with E20's rung 3 within 10% on host memory per VM at +45 s.
  The two are the same configuration a day apart.

**Decision:**

| outcome | meaning |
|---|---|
| 1, 2, 3 and 4 hold | propose the order to moca: a boot argument or a guest-agent write, chosen in the design |
| 1 holds and 3 fails | try `o4` as the compromise, if its own numbers meet 2 and 3 |
| 1 fails | record the null result; the order is not the lever |

## 8. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | Phase 0 reads order 9 as the default (or 10 without hugetlb) | §3.2 |
| P2 | `o0` at +45 s, N = 128, lease: 15–35% below `o-def` | E20: blk `py_import` +45 s 181 MiB, with DAX 107; the drop frees the rootfs cache that DAX never copies; order 0 should return most of it |
| P3 | `o4` lands between `o-def` and `o0`, nearer `o0` | dropped cache leaves runs of pages, many at least 64 KiB long |
| P4 | criterion 2 holds | reporting runs on a 2 s delayed worker, outside the commands |
| P5 | the VMM's CPU rises 1–8% with `o0`; criterion 3 holds | each report is a VM exit and a discard; refaults add minor faults on the next command |
| P6 | no host THP splits in any arm | the guest memory is not THP-backed (§3.3) |
| P7 | `o-def` rung 1 agrees with E20's rung 3 within 10% | same configuration |
| P8 | no correctness failure | |

## 9. Risks

- **Refault cost.** A reported page that the guest reuses is faulted in again from the memfile. With
  order 0 that can be many 4 KiB faults on the next command. Criterion 2 and the fault counts measure it.
- **Free memory too low.** Reporting is skipped when free memory is below the low watermark plus the
  reporting capacity. A busy guest near its limit (`py_analyze`) may report little in any arm.
- **The baseline is E20's leaf, rebuilt leaves are new.** The `o4` and `o0` leaves are new builds of the
  same tree, so their image bytes differ from `o-def`'s. Every arm boots the same files.
