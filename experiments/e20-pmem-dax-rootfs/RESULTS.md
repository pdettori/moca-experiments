# E20 results: the read-only rootfs on virtio-pmem with DAX

Run 2026-12-10 to 2026-12-11 on the AWS metal rig (`<RIG_IP>`), moca `b17233c8`, Firecracker v1.17.0, host
kernel 7.0.0-1017-aws, guest kernel 6.18.44. Predictions sealed at `2026-12-11T03:12:23Z` (commit `8de040c`),
before any Phase 1 or 2 run. Deviations D1 to D4 are in `predictions.json`. Every number here traces to a file
under `results/`: `phase1/summary.md` and `summary.json`, `phase2/metrics-<rung>.json`, `phase2/verdict.json`.

**Verdict: criterion 1 fails, so by the sealed decision rule DAX is not needed as a memory measure.**

The figures below include a correction of 2026-12-11 (deviation D5); the original figures are under
[Corrections](#corrections).

| criterion | sealed bar | result |
|---|---|---|
| 1, +15 s | 25% | 20.9%, fails |
| 1b, +45 s | 15% | 21.9%, holds |
| 2, latency | no class more than 5% slower at p95 | fails on one class |
| 3, correctness | no failure | holds |

- **Criterion 1:** pinned DAX cuts host memory per lease VM at +15 s by 20.9%, against a sealed bar of 25%.
- **Criterion 1b:** it holds the cut at +45 s, 21.9% against 15%.
- **Criterion 2:** it fails on one class, `py_shmem`, a 16 ms command whose p95 rose from 27 to 28 ms. Every
  other class is the same or faster at N = 128: at the median, `py_grep` is 38–42% faster and `py_import` 9–16%
  faster.
- **Five of the ten predictions hold.**

## Criteria

| check | measured | bar | verdict |
|---|---|---|---|
| cross-check, rungs 3 and 4 | 1.024 and 1.026 | 0.90–1.10 | holds |
| 1: host memory per VM at +15 s, N = 128, lease | blk 441.8, pmem-dax-pin 349.6 MiB, saving 20.9%, **against blk** | ≥ 25% | **fails** |
| 1b: the same at +45 s | blk 344.4, pmem-dax-pin 269.1 MiB, saving 21.9%, against blk | ≥ 15% | holds |
| 2: per-class p95, N = 1 | worst pmem-dax-pin / blk 1.016 | ≤ 1.05 | holds |
| 2: per-class p95, N = 128 | worst: lease `py_shmem` 1.053 (27 to 28 ms) | ≤ 1.05 | **fails** |
| 2: restore p95, N = 128 | per-`Exec` 67.8 to 67.3 ms; lease 76.1 to 76.8 ms | ≤ max(5%, 5 ms) | holds |
| 3: failures | 0 in the counted cells and rungs (one host-caused failure, D4) | 0 | holds |
| control_nodax | 7 of 25 readings outside 0.90–1.10 | all within | **fails**: the sealed fallback applies (below); it cannot be computed at N = 128 |
| control_pin | host totals 24,497 and 23,974 MiB (2.2%) | ≤ 5% | holds |

Host memory per VM is the mean of 441 to 443 readings per rung at +15 s, and 292 to 294 at +45 s. Each
reading is a VM's own memory plus the shared rootfs cost divided by 128. The shared cost is the rootfs file's
resident bytes, or the pin's charge when that is larger: the pin's charge is those same pages (deviation D5).

**How the table reads the protocol.** SPEC §8 says the controls must hold for criteria 1 and 2 to count, and
that a `control_nodax` miss means DAX's saving is quoted against `pmem-nodax` in place of `blk`.
- **No N = 128 fallback figure exists.** Phase 2 had no `pmem-nodax` rung, so the fallback cannot be computed
  there. The criterion 1 and 1b figures above are therefore against `blk`.
- **The DAX-only evidence is from N = 1.** It is Phase 1's table below, where the saving against `pmem-nodax`
  is the same at +15 s as against `blk`, and a little smaller at +45 s.
- **Criteria 1 and 2 are judged anyway.** With a failed control they do not formally count, but both fail on
  their own numbers, so the decision is the same either way.

**Criterion 2 in detail (N = 128).** pmem-dax-pin against blk, in the two modes:

| class | per-`Exec` median | per-`Exec` p95 | lease median | lease p95 |
|---|---|---|---|---|
| `py_grep` | 386 to 238 ms (−38%) | 450 to 299 ms | 289 to 168 ms (−42%) | 435 to 294 ms |
| `py_import` | 860 to 725 ms (−16%) | 961 to 823 ms | 608 to 554 ms (−9%) | 897 to 785 ms |
| `py_analyze` | 18,049 to 17,719 ms | 20,355 to 19,772 ms | 16,817 to 16,634 ms | 19,408 to 18,793 ms |
| `py_test` | 67,866 to 67,209 ms | 71,391 to 70,684 ms | 66,297 to 65,398 ms | 68,753 to 67,857 ms |
| `py_short` | 61 to 63 ms | 119 to 117 ms | 14 to 15 ms | 100 to 103 ms (+2.5%) |
| `py_shmem` | 62 to 63 ms | 114 to 118 ms (+3.4%) | 16 to 17 ms | 27 to 28 ms (**+5.3%**) |

`py_shmem` reads one line of `/proc/meminfo`. Its p95 miss is about 1 ms, inside the timing noise of a 16 ms
call, but the sealed bar is per class with no floor, so criterion 2 fails as sealed.

Few sessions make their first call inside the N = 128 window, because sessions start during the warm-up. So
only two first calls of `py_analyze` reach each rung's window, and the N = 128 figures are effectively later
calls. Phase 1 measured first calls at N = 1 with ten samples a class, and none was slower (worst 1.016).

**control_nodax and its fallback.** Seven Phase 1 readings put pmem without DAX more than 10% from blk:
- Six are peak readings of commands shorter than about 1 s, or near-zero values. These are the per-`Exec`
  `py_grep`, `py_import` and `py_short` peaks, and the lease `py_grep` and `py_short` peaks; `py_short`'s lease
  peak is 0.07, near-zero own memory on both sides. A 1 Hz sampler sees such a VM at a random point of its
  call, or not at all.
- One is a real difference: lease `py_grep` at +45 s and at the tail, 58 against 69 MiB (0.84). pmem without
  DAX left less after the drop.

As sealed, the control fails, and DAX's saving is also quoted against pmem without DAX. Phase 1, lease, median
own memory:

| class | +15 s vs blk | +15 s vs pmem-nodax | +45 s vs blk | +45 s vs pmem-nodax |
|---|---|---|---|---|
| `py_import` | 50% | 50% | 41% | 38% |
| `py_grep` | 76% | 76% | 49% | 39% |
| `py_analyze` | 21% | 21% | 9% | 15% |
| `py_test` | 43% | 43% | 22% | 21% |
| `py_short` | 1% | 1% | 1% | 1% |

Against pmem without DAX, the saving is the same at +15 s and a little smaller at +45 s. The DAX-only figure
is therefore close to the figure against blk. Phase 2 had no pmem-without-DAX rung, so the criterion 1 figures
are against blk only.

## Predictions

| id | claim, short | measured | verdict |
|---|---|---|---|
| 1 | +15 s saving 25–45% | 20.9% | falsified |
| 2 | +45 s saving 15–40% | 21.9% | holds |
| 3 | criterion 2 holds | fails on `py_shmem`, +5.3% at p95 | falsified |
| 4 | per-`Exec` `py_import` 10–30% and `py_grep` 25–45% faster at the median | 15.7% and 38.3% | holds |
| 5 | restore p95 within max(5%, 5 ms) | +0.6 ms lease, −0.5 ms per-`Exec` | holds |
| 6 | `orig` fixture `py_import` +15 s saving 5–12% | 7.1% | holds |
| 7 | with DAX the drop no longer matters: drop off within 10% at +45 s, post-idle call no slower | drop off holds 401.2 against 269.1 MiB (+49%); its post-idle first call is 3% faster (589 against 606 ms) | falsified |
| 8 | unpinned DAX skews the charge (some VM over 100 MiB) with host memory within 5% of pinned | the largest skew is 7 MiB; host memory 348.2 against 349.6 MiB (0.4%) | falsified |
| 9 | no correctness failure | 0 counted | holds |
| 10 | control_nodax holds on Phase 1 medians | 7 misses | falsified |

Three of these deserve more detail:
- **Prediction 7 (the drop still matters).** The guest's idle drop frees the workspace's page cache, such as
  `py_analyze`'s dataset and the project files. DAX covers only the rootfs. At N = 128, turning the drop off
  costs 49% more memory at +45 s, even with DAX.
- **Prediction 8 (no charge skew at N = 128).** In Phase 0's pair cell the first VM was charged 103 MiB of
  shared rootfs pages while both VMs lived. Over a 35-minute rung, the first readers are early VMs that end.
  Their charge then moves to the parent cgroup, so no live VM carries it.
- **Prediction 1 against 1b.** The +15 s saving (92 MiB per VM) is larger in MiB than the +45 s saving
  (75 MiB per VM). The percentages are close because the drop shrinks both arms.

## Relation to E19

E19's target is what an idle lease still holds after the drop. With pinned DAX that is 269.1 MiB per VM at
+45 s, against 344.4 MiB on blk: 22% less for E19 to win. With the drop off it would be 401.2 MiB, so the drop
stays the larger lever.

## Caveats

- **The fixture.** These are the `baked` fixture's numbers, with the venv in the rootfs image. With the venv
  on the workspace drive (`orig`), DAX saved only 7% (prediction 6).
- **One rig, one corpus.** All runs used one rig, one corpus (E17's pycache, seed 1) and N = 128, in one
  seeded rung order. The per-`Exec` rungs' cross-checks are outside 0.90–1.10: rung 1 (blk) 1.212 and rung 2
  (pmem-dax-pin) 1.253. Neither is a criterion, because the verdict applies the band only to the lease rungs 3
  and 4. Per-`Exec` VMs that live under 5 s are missed by the 5 s sampler, so the VM sum undercounts. The lease
  rungs 3 to 6 read 1.019 to 1.026.
- **Sub-second peaks** are poorly measured at 1 Hz, which is most of control_nodax's misses.
- **The D4 failure.** A Phase 1 session failed when the host's unattended upgrade stopped the relay at
  06:10:24Z. The cell was rerun with the apt timers stopped. The original is kept as
  `phase1/cells/baked/pmem-dax-pin/sbx/py_test.superseded-d4`.
- **Raw data** (samples, calls, worker logs: about 230 MB) is on the rig and not yet published. A data release
  needs the experimenter's approval.

## Recommendation

**Stop, as a memory strategy.** The sealed rule gives that outcome, and it fits the numbers:
- **The saving:** about 75–92 MiB per lease VM, a fifth of its footprint.
- **The costs:**
  - a pin of 842 MiB per host;
  - a security-review entry for rootfs pages shared across VMs;
  - a worker change, because today it mounts the workspace by device name;
  - an image format that only helps when the toolchain is in the image.

**Latency is the open question.** DAX made file-heavy commands faster, and no class slowed by more than about
1 ms:
- `py_grep`: 38–42% faster at the median, 33–34% at p95;
- `py_import`: 9–16% faster;
- the first `py_import` after a restore at N = 1: 681 against 792 ms.

The sealed criteria do not judge latency gains, so whether that justifies the work is a new question for the
experimenter, not a result of E20.

## Corrections

**2026-12-11, deviation D5 (review of PR #44).** `analysis/phase2.py`'s `shared()` added the rootfs file's
resident bytes and the pin cgroup's charge. Those are the same pages, because the pin faults the file in from
its own cgroup. Phase 0's record shows it: pin 889,872,384 B against 882,900,992 B resident. So the pinned arms
were charged for the file twice, about 6.6 MiB per VM at N = 128. `shared()` now takes the larger of the two.
No verdict changes. The original figures, as first published (`27490c8`):

| figure | original | corrected |
|---|---|---|
| criterion 1 saving, +15 s | 19.4% (pmem-dax-pin 356.1 MiB) | 20.9% (349.6 MiB) |
| criterion 1b saving, +45 s | 19.9% (275.7 MiB) | 21.9% (269.1 MiB) |
| rung 4 cross-check | 0.991 | 1.026 |
| rung 5, +45 s (prediction 7) | 407.8 MiB, +48% | 401.2 MiB, +49% |
| prediction 8, host memory rung 6 against rung 4 | 348.2 against 356.1 MiB (2.2%) | 348.2 against 349.6 MiB (0.4%) |
| saving per VM | 70–86 MiB | 75–92 MiB |
