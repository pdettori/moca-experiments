# E21 results: free-page reporting order for idle lease VMs

Run 2026-12-11 to 2026-12-12 on the AWS metal rig (`<RIG_IP>`), with:
- moca `b17233c8`, Firecracker v1.17.0, host kernel 7.0.0-1017-aws, guest kernel 6.18.44;
- E20's baked rootfs tree on the blk device.

Predictions were sealed at `2026-12-11T21:34:48Z` (commit `3dec8d4`), after Phase 0 and before Phases 1 and 2.
No deviation was needed. Every number here traces to a file under `results/`: `phase1/summary.md` and
`summary.json`, `phase2/metrics-<rung>.json`, and `phase2/verdict.json` with `verdict.md`.

**Verdict.**

| criterion | result |
|---|---|
| 1: memory | holds by a wide margin: 71.5% less at +45 s, against a 15% bar |
| 2: latency | fails, on two small commands |
| 3: CPU | holds: unchanged |
| 4: correctness | holds |
| controls | both hold |
| predictions | 6 of 8 hold |

- **Memory.** With `page_reporting.page_reporting_order=0`, an idle lease VM at N = 128 costs the host 97.7 MiB at
  +45 s, against 343.1 MiB at the default order 9.
- **Latency.** `py_shmem` is a 16 ms command that typically follows a heavy one. Its median rose by 4 ms and its
  p95 by 9 ms at N = 128. Freed memory has already gone back to the host, so the next process refaults it.

The sealed decision table has no row for "1 and 3 hold, 2 fails". The decision is the experimenter's (see
Recommendation).

## Criteria

| check | measured | bar | verdict |
|---|---|---|---|
| cross-check, lease rungs 1–3 | 1.033, 1.038, 0.993 | 0.90–1.10 | holds |
| 1: host memory per VM at +45 s, N = 128, lease | o-def 343.1, o0 97.7 MiB: **71.5% less** | ≥ 15% | holds |
| (reported) the same at +15 s | o-def 439.8, o0 290.4 MiB: 34.0% less | – | – |
| 2: per-class p95, N = 1 | 15 of 16 checks pass; per-`Exec` `py_short` later call 127.0 to 134.7 ms | ≤ 5% or ≤ 2 ms | **fails** |
| 2: per-class p95, N = 128 | 13 of 14 checks pass; lease `py_shmem` later calls 22.5 to 31.2 ms | ≤ 5% or ≤ 2 ms | **fails** |
| 2: restore p95 | lease 73.6 to 65.3 ms; per-`Exec` 66.1 to 65.9 ms | ≤ max(5%, 5 ms) | holds |
| 3: VMM CPU per lease VM-hour | 484.5 to 485.1 CPU-s (ratio 1.001) | ≤ 1.10 | holds |
| 3: host busy share | 10.44% to 10.68% (+0.24 points) | ≤ +2 points | holds |
| 4: failures | 0 (all 21 Phase 1 cells, 10 of 10 sessions; all Phase 2 in-window calls ok) | 0 | holds |
| control: repeatability | rung 1 343.1 against E20's rung 3 344.4 MiB (0.4%) | ≤ 10% | holds |

Host memory per VM is E20's measure after its deviation D5. It is the VM's own memory plus the rootfs file's
resident bytes divided by 128, pooled over 292–294 readings per rung at +45 s.

The per-`Exec` rungs' cross-checks are 1.297 and 1.237, outside the band. As in E20, they are not a criterion:
short-lived per-`Exec` VMs are missed by the 5 s sampler.

### The two latency misses

- **Per-`Exec` `py_short`, N = 1.** The p95 of ten samples is the slowest one, here 134.7 against 127.0 ms. The
  medians are level, 89.4 against 90.8 ms, and at N = 128 the same class passes (p95 118 against 116 ms). This miss
  looks like single-sample noise. It is still a miss as sealed.
- **Lease `py_shmem`, N = 128.** It is real:
  - **The size:** the median rose from 16 to 20 ms and the p95 from 22.5 to 31.2 ms, over 110 calls each.
  - **The command:** `py_shmem` reads one line of `/proc/meminfo`. E17's corpus puts it at the end of a turn, so it
    usually follows `py_analyze` or `py_test`, which free a lot of memory.
  - **The cause:** at order 0 that memory has gone back to the host within seconds. The next process faults fresh
    pages back in, the refault cost SPEC §9 listed as a risk.
  - **At order 4** the same check also fails, but less: median 16 to 19 ms, p95 22.5 to 27.4 ms.
  - **The other classes** show no such cost: every other check at N = 128 is within 2% at p95 or faster. Their own
    run time hides a few milliseconds of faults.

## Memory per class (Phase 1, N = 1, ten samples)

Lease mode, median own memory in MiB at +45 s, after the 30 s drop:

| class | o-def | o4 | o0 | o0 saving |
|---|---|---|---|---|
| `py_import` | 182 | 91 | 72 | 60% |
| `py_grep` | 69 | 56 | 49 | 29% |
| `py_analyze` | 324 | 113 | 81 | 75% |
| `py_test` | 235 | 105 | 74 | 69% |
| `py_short` | 34 | 34 | 34 | 0% |

`py_short` holds almost nothing to return. Order 4 gets 82.5% of order 0's saving at N = 128: 140.7 MiB per VM,
59% below the default.

## Predictions

| id | claim, short | measured | verdict |
|---|---|---|---|
| 1 | the default order is 9 | 9 (Phase 0 scratch verify) | holds |
| 2 | +45 s saving at N = 128 is 35–65% | 71.5% | falsified: the saving is larger |
| 3 | order 4 gets at least 75% of order 0's saving | 82.5% | holds |
| 4 | criterion 2 holds | two misses (above) | falsified |
| 5 | VMM CPU within +5% and host busy within +1 point | +0.1%, +0.24 points | holds |
| 6 | no host THP splits | 0 in all five rungs | holds |
| 7 | rung 1 within 10% of E20's rung 3 | 0.4% | holds |
| 8 | no correctness failure | none | holds |

## Against E20 and E19

| strategy | host memory per idle lease VM at +45 s, N = 128 |
|---|---|
| blk, order 9, shipped | 343 MiB |
| E20, pinned DAX | 269 MiB (22% less) |
| E21, blk, order 4 | 141 MiB (59% less) |
| E21, blk, order 0 | 98 MiB (71.5% less) |

- **E20, DAX.** E20 needed a pinned file, a security-review entry, a worker change and tools in the image. E21
  needs one guest boot argument.
- **E19, pause and reclaim.** E19's target is what an idle lease still holds after the drop. At order 0 that is
  about 98 MiB, of which E19 could win only a part. E19 should be re-sized against this number before it is built.

## Caveats

- **The fixture.** These are the baked fixture's numbers, as in E20. Order 0 acts on the guest's freed memory
  wherever it came from, so the `orig` fixture should behave alike, but it was not measured.
- **One rig, one corpus.** One rig, one corpus (E17's pycache, seed 1) and N = 128, in one seeded rung order.
- **lease+processes not measured.** The reporting order is a guest kernel setting, so it should apply to that mode
  too, untested.
- **What `py_shmem` stands for.** Its miss stands for any tiny command that follows a large free. Commands that
  allocate little after a big one will see a few milliseconds of refaults.

## Recommendation

**Propose a lower reporting order to moca, with the latency cost stated. This is for the experimenter, as the
sealed table does not cover the outcome.**

- **The memory gain is large and cheap.** Order 0 cuts an idle lease's memory by 71.5%, with no CPU, restore or
  huge-page cost. Order 4 cuts it by 59%.
- **The cost is small but real:** a few milliseconds on a tiny command that follows a heavy one, 4 ms at the median
  with order 0 and 3 ms with order 4.
- **The choice of order** is a trade between memory and that latency. Order 4 gives most of the memory back with
  less refault cost.
- **How to ship it:** one boot argument in `build-snapshot.sh`, or a write to
  `/sys/module/page_reporting/parameters/page_reporting_order` by the guest agent at lease start. The second needs
  no snapshot rebuild and can apply to lease modes only.
