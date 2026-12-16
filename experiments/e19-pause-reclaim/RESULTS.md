# E19 results: pause and reclaim for idle lease VMs (Stage A)

Run 2026-12-13 23:00 to 2026-12-14 04:43 UTC on the AWS metal rig (`<RIG_IP>`), with:
- moca `b17233c8`, Firecracker v1.17.0, host kernel 7.0.0-1017-aws, guest kernel 6.18.44;
- E20's baked fixture, free-page reporting order 0 (E21's best lease), `ship-300` lease mode with the 30 s drop;
- zram: one lz4 device of 8 GiB, `vm.page-cluster` 0, swap allowed only for the probe VM during its reclaim write.

SPEC v0.3.3. Predictions sealed at `2026-12-13T23:00:13Z` (commit `b7d6245` on the working branch, `4863505` after its rebase onto
main; `predictions.json` is byte-identical in both and unchanged since), after the gate (`results/GATE.md`) and
before the first Stage A cell. No deviation from the sealed text. Every number here traces to `results/stage-a/`:
`summary.json`, `verdict.json`, and each cell's `cycles.json`. All 36 cells ran ten good cycles each (four for the
controls), with no failed call, no instrument fault and no contamination flag.

**Verdict.**

| criterion | result |
|---|---|
| 1: memory, at 35 s idle | **fails by 0.0015**: `py_import` holds (0.454, 44.2 MiB saved), `py_grep` misses (0.5015 against 0.50) |
| 2: latency | **fails** on `py_import` at every idle age, by 10–21 ms at the median; holds on `py_short` |
| 3: correctness | holds |
| controls | both hold |
| predictions | 8 of 11 hold; P3, P4 and P5b fail |

The sealed decision row is **"1 fails: stop"**. The row's text says "order 0 already took what reclaim would win".
That is not what the data show: reclaim halves what an order-0 lease still holds. Criterion 1 fails on one class by
a fifth of a point. See Recommendation.

## What pause and reclaim do (35 s idle, after the guest's 30 s drop)

Memory just before the next command (F), median MiB. `lease` is own memory; the zram arms are net, which counts
zram's compressed pages.

| class | `lease` | `lease-zram` | ratio | `lease-zram-full` | `lease-dax` | `lease-zram-dax` | ratio to `lease-dax` |
|---|---|---|---|---|---|---|---|
| `py_short` | 79.9 | 45.6 | 0.57 | 45.7 | 87.7 | 42.8 | 0.49 |
| `py_import` | 80.8 | 36.7 | 0.45 | 34.6 | 86.6 | 38.4 | 0.44 |
| `py_grep` | 84.3 | 42.3 | 0.50 | 40.3 | 91.0 | 45.5 | 0.50 |

The first command after the idle, median ms (the zram arms count their resume):

| class | per-Exec | `lease` | `lease-zram` | `lease-zram-full` | `lease-dax` | `lease-zram-dax` |
|---|---|---|---|---|---|---|
| `py_short` | 63.3 | 13.8 | 21.2 | 44.0 | 12.9 | 18.9 |
| `py_import` | 746.3 | 661.7 | 715.3 | 739.8 | 526.9 | 584.1 |
| `py_grep` | 2232.9 | 319.5 | 360.3 | 388.8 | 128.6 | 153.7 |

- **zram halves what an idle lease holds.** The VM keeps about 6–7 MiB resident; the rest goes to zram at a
  compression ratio of 0.40–0.52, so about 35–45 MiB net, against 80–91 MiB.
- **The cost is on the first command only.** It adds 7–54 ms on the block rootfs and 6–57 ms on DAX. The second
  command after the resume matches the lease's in every class and idle age, within 3 ms at the median.
- **DAX is the latency lever.** After the drop a block-rootfs guest re-reads its files into its page cache; a DAX
  guest maps them from the host's pinned copy. The DAX lease's first command is 20% faster than the block lease's on
  `py_import` and 60% faster on `py_grep`. DAX does not change the memory picture: the DAX zram lease nets within
  3.3 MiB of the block one.
- **Together**, the DAX zram lease holds less than half a block lease's memory and still runs the first command
  faster: 584 against 662 ms on `py_import`, 154 against 320 ms on `py_grep`.
- **Full reclaim costs latency for nothing.** Reclaiming the whole cgroup also evicts the rootfs host cache, which
  every VM shares and which own memory does not count. It nets 0–2 MiB less than anonymous-only reclaim but is
  23–29 ms slower at F, and twice as slow on `py_short`. Its resume takes 23 ms instead of 1 ms.

## Before the drop (0 s and 5 s idle)

| class, idle | `lease` own | `lease-zram` net | ratio | `lease` F | `lease-zram` F | reclaim time |
|---|---|---|---|---|---|---|
| `py_short`, 0 s | 442.0 | 369.5 | 0.84 | 12.4 | 17.3 | 2.1 s |
| `py_short`, 5 s | 440.3 | 349.2 | 0.79 | 11.6 | 18.1 | 1.7 s |
| `py_import`, 0 s | 443.7 | 360.5 | 0.81 | 541.6 | 664.5 | 2.1 s |
| `py_import`, 5 s | 440.1 | 343.4 | 0.78 | 542.8 | 654.7 | 1.6 s |
| `py_grep`, 0 s | 524.1 | 414.1 | 0.79 | 122.4 | 238.5 | 2.4 s |
| `py_grep`, 5 s | 520.0 | 392.1 | 0.75 | 122.3 | 241.1 | 1.9 s |

Before the 30 s drop the guest still holds 440–520 MiB of page cache. zram compresses it to only about 0.75 of its
size, so pause and reclaim save a fifth, and the reclaim write takes about 2 seconds. Waiting for the drop is far
better: it frees that cache outright at order 0.

## Criteria

| check | measured | bar | verdict |
|---|---|---|---|
| 1: `py_import`, 35 s | ratio 0.454, saving 44.2 MiB | ≤ 0.50 and ≥ 30 MiB | holds |
| 1: `py_grep`, 35 s | ratio 0.5015 (42.3 / 84.3 MiB) | ≤ 0.50 | **fails** |
| 2: `py_short`, 0 / 5 / 35 s | 17.3 / 18.1 / 21.2 ms; bars 37.8 / 37.4 / 38.5; p95 44–52 against 156.7 | median and p95 | holds |
| 2: `py_import`, 0 / 5 / 35 s | 664.5 / 654.7 / 715.3 ms; bars 643.9 / 644.6 / 704.0; p95 670–731 against 768.5 | median and p95 | **fails** on the median, every idle age |
| 3: correctness | 0 failed calls, 0 faults, 0 contamination flags, 36 cells | none | holds |
| control: pause only | returns −1.6, 0.5 and 3.0 MiB | < 5 MiB | holds |
| control: reclaim, no swap | own memory +4.7%, −4.4%, +1.5% | < 10% | holds |

Criterion 2's median bar is the midpoint of the lease's and per-Exec's medians at the same class and idle age:
the zram lease must keep half the lease's lead. On `py_import` it keeps 37% of it at 35 s (31 of 85 ms), and 40% and 45% at 0 s and 5 s
(82 of 205 ms, 92 of 204 ms). Every p95 check passes.

## Predictions

| id | claim, short | measured | verdict |
|---|---|---|---|
| P1 | pausing returns under 5 MiB | −1.6 to 3.0 MiB | holds |
| P2 | no-swap reclaim changes own memory under 10% | −4.4% to +4.7% | holds |
| P3 | criterion 1 holds; ratios 0.40–0.55; `py_import` saves 30–50 MiB | ratios 0.454 and 0.5015, saving 44.2 MiB; criterion 1 fails | falsified (by 0.0015) |
| P4 | ratio before the drop 0.30–0.50 | 0.75–0.84 | falsified: page cache compresses poorly |
| P5a | `py_import` F at 35 s: 690–730 ms | 715.3 ms | holds |
| P5b | before the drop, `py_import` misses its bar by > 50 ms | 20.5 and 10.1 ms | falsified: the misses are smaller |
| P5c | `py_short` F at 35 s: 20–80 ms | 21.2 ms | holds |
| P6 | DAX zram nets within 10 MiB of block zram | −2.8 to +3.2 MiB | holds |
| P7 | no correctness failure | none | holds |
| P8 | DAX zram's `py_import` F below block zram's | 584.1 against 715.3 ms | holds |
| P9 | full reclaim 15–50 ms slower, net within 5 MiB | +24.5 ms, −2.1 MiB | holds |

## Against the other strategies

Host memory per idle VM and the first command after idle, `py_import`, 35 s idle (N = 1; E21's figures at N = 128
include the shared rootfs cost, E19's are per VM). E19 measured only order-0 leases. rossoctl/moca#1322 (merged
2026-12-14, after this report was first written; not yet in a release) makes the worker set the reporting order,
with a default of 4 and order 0 as an opt-in. The E21
confirmation run (rossoctl/moca-experiments#53) measured 346, 145 and 105 MiB at orders 9, 4 and 0, against
E21's 343, 141 and 98.

| strategy | idle memory per VM | first command | later commands |
|---|---|---|---|
| per-Exec | 0 (no VM between commands) | 746 ms | 740 ms |
| lease, order 9, the kernel's default, shipped up to v0.12.1 (E21) | 343 MiB at N = 128 | – | – |
| lease, order 4, the default since rossoctl/moca#1322 (E21) | 141 MiB at N = 128; 91 MiB own at N = 1 in E21's harness | not measured | – |
| lease, order 0, opt-in (`SH_LEASE_FPR_ORDER=0` under #1322) (E21) | 98 MiB at N = 128; 81 MiB own here | 662 ms | 457 ms |
| lease, order 0, DAX | 87 MiB own | 527 ms | 465 ms |
| lease, order 0, paused into zram | 37 MiB net | 715 ms | 458 ms |
| lease, order 0, DAX, paused into zram | 38 MiB net | 584 ms | 463 ms |

## Caveats

- **One session at a time.** Stage A is N = 1. Density, and the pauser's cost with many VMs paused at once, are
  Stage B's questions, which the sealed row does not open.
- **The resume is early.** The pauser resumes 3 s before the next command and `F_total` adds the resume's own time
  (1 ms, 23 ms with full reclaim). A worker would resume on the `Exec` path, so its first command would also wait for
  the resume; that is what `F_total` models. It does not model a resume racing other work.
- **Net memory uses the zram-wide compression ratio**, which with one paused VM at a time is that VM's own.
- **Per-Exec `py_grep`'s first call is cold** (2.2 s against 0.36 s for its second). `py_grep` is not in criterion
  2, so this does not change a verdict; S is the fairer per-Exec figure for that class.
- **One rig, one corpus** (E17's pycache, baked fixture), as in E20 and E21.
- **Order 0 only.** Every lease arm ran at order 0, E21's best and the opt-in under rossoctl/moca#1322. None ran at
  order 4, the default since that change (see Recommendation; E22 measured it).

## Recommendation

**As sealed, E19 stops: no worker patch for pause and reclaim now.** The case for revisiting it rests on density, not
on this verdict:

- **What it buys.** Pausing an idle lease into zram after the drop saves about 35–45 MiB per idle VM on top of
  order 0 (`SH_LEASE_FPR_ORDER=0`; the default since rossoctl/moca#1322 is 4), about half of what remains. That
  matters only where idle leases are what limits a host. It costs a pause, a 200–300 ms reclaim off the request
  path, and 7–57 ms on the next command.
- **Never before the drop.** Before the 30 s drop it saves a fifth, costs 2 s of reclaim, and doubles some first
  commands. Order 0 plus the drop already does that job better, for an operator who opts in to order 0.
- **Reclaim anonymous memory only.** If pause and reclaim are ever built, they should leave the shared rootfs cache
  alone: full reclaim is slower and saves nothing.
- **DAX is the better lever for latency.** It makes the lease's first command after idle 20–60% faster, with or
  without zram, at no memory cost. E20 set out what DAX needs: a pinned rootfs, a worker change and a security
  review entry. E19 adds a reason to do it.
- **Per-Exec stays.** It holds no memory between commands and gives every command a clean VM. A lease wins on
  latency, most of all on the commands after the first (457 against 740 ms on `py_import`).

**The baseline at the default was unmeasured here; E22 measured it.** E22's part 3
(`experiments/e22-restart-cost/RESULTS.md`) paused order-4 leases into zram: net 42.6–54.0 MiB against 100.8–106.2 MiB
of own memory, a ratio of 0.40–0.53. What follows is this report's text as first written. At order 4 an idle lease also holds memory its guest has freed but
not reported, and zram would take that too. So the saving on top of order 4 may differ from the 40–45 MiB measured on
top of order 0, in either direction. A revisit, or Stage B, should use order 4 as its baseline, since that is what
ships, with order 0 as the comparison that shows what opting in buys.

Stage B would be worth running only if lease density becomes the binding constraint. It needs a SPEC revision, load
tooling and a new seal.
