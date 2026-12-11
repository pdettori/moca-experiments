# E20 Phase 0 report

Run on 2026-12-10 on the AWS metal rig (`<RIG_IP>`). Setup: moca `b17233c8`, Firecracker v1.17.0, host
kernel 7.0.0-1017-aws, guest kernel 6.18.44. Every number below traces to a file under `phase0/`.

**The gate passes.** At the `baked` fixture's +15 s reading after `py_import`, pinned DAX holds
88 MiB less of the VM's own memory than blk (50%). The rule was at least 32 MiB and at least 10% of
blk. Phase 1 may start once `predictions.json` is sealed.

## What ran

Each cell ran one session at N = 1, on an idle worker, through the full E15 harness:

1. the class;
2. the class again;
3. 75 s of idle;
4. a closing `py_short`.

The rootfs file's page cache was dropped before each cell. The grid:

- `baked`: 4 rootfs arms × 2 modes × 5 classes;
- `orig`: 2 arms × 2 modes × `py_import`;
- two two-session pair cells.

All 46 cells completed, and every call returned ok. The cell summaries are in `phase0/summary.md`, and
`phase0/cells/` holds each cell's `readings.json` and `params.json`.

### The per-VM figure

The figure is the VM's **own** memory: Firecracker's private pages, less those of the pmem mapping
(`analysis/phase0_readings.py`, `own()`). `smaps` calls a page private when only one process maps it.
With a single unpinned DAX VM, the rootfs file's pages therefore read as private, although the next
VM shares them (see the pair cells). Those pages are the once-per-host file cost, reported separately
as the rootfs file's resident bytes.

SPEC v0.3 used Firecracker's private memory without this correction. The gate is unchanged by it,
because with the pin the file's pages are already shared.

## Memory

### Lease mode, `baked` fixture

Own memory in MiB, 15 s and 45 s after the session's second call. The drop runs at 30 s.

| class | blk +15 | pmem-nodax +15 | pmem-dax +15 | pmem-dax-pin +15 | blk +45 | pmem-dax-pin +45 |
|---|---|---|---|---|---|---|
| `py_short` | 12 | 12 | 11 | 11 | 34 | 33 |
| `py_import` | 177 | 176 | 88 | 89 | 181 | 107 |
| `py_grep` | 97 | 97 | 23 | 23 | 79 | 35 |
| `py_analyze` | 645 | 622 | 480 | 496 | 376 | 298 |
| `py_test` | 280 | 300 | 160 | 170 | 231 | 187 |

- **DAX removes most of the guest's copy of rootfs reads.** At +15 s it saves 50% on `py_import`,
  76% on `py_grep`, 23% on `py_analyze` and 39% on `py_test`. `py_analyze`'s 256 MiB dataset is on
  the workspace drive, which DAX does not cover.
- **The saving outlasts the idle drop.** At +45 s DAX still saves 74 MiB on `py_import` and 44 MiB
  on `py_grep`. On blk, the guest's 30 s drop returned almost nothing to the host: `py_import` went
  from 177 to 181 MiB. Free-page reporting returns only large free blocks, and the dropped cache
  leaves small fragments. This falsifies the direction of draft prediction P5.
- **The controls hold.**
  - `pmem-nodax` is within 8% of blk at every +15 s reading. It is 11% below blk at
    `py_analyze`'s +45 s reading (334 against 376) and 9% below at `py_import`'s (165 against
    181).
  - `pmem-dax` and `pmem-dax-pin` agree within 7% at every reading: 160 against 170 MiB is the
    widest. Pinning changes who is charged, not the amount.
- **`orig` fixture, `py_import` +15 s.** blk reads 205 MiB and `pmem-dax-pin` 191 MiB, a 14 MiB (7%)
  saving. With the venv on the workspace drive, DAX covers only the interpreter and the standard
  library.

### Per-`Exec` mode

Peak own memory in MiB during the command, `baked` fixture.

| class | blk | pmem-nodax | pmem-dax | pmem-dax-pin |
|---|---|---|---|---|
| `py_import` | 126 | 173 | 61 | 34 |
| `py_grep` | 76 | 61 | 11 | 20 |
| `py_analyze` | 761 | 779 | 677 | 670 |
| `py_test` | 297 | 302 | 181 | 187 |

`py_short` ends before the 1 Hz sampler sees its VM.

### The shared file cost

The rootfs file's resident bytes are paid once per host, not per VM.

| arm | resident | why |
|---|---|---|
| blk | 87–139 MiB | what the commands read |
| pmem-dax | 129–167 MiB | what the commands read |
| pmem-dax-pin | 842 MiB | the pin holds the whole baked image, about 7 MiB per VM at N = 128 |

### Two VMs on one file (step 5)

These are the pair cells' `pair.json`, read at the second session's +15 s, with the first session's
lease still alive.

| | unpinned DAX | pinned DAX |
|---|---|---|
| host copies of the rootfs | one: 131 MiB resident against 201 MiB of summed pmem Rss | one: held by the pin |
| pmem Pss per VM | 50 and 51 MiB, half their Rss | 43 MiB each, shared three ways with the pin |
| mapped file pages charged | first VM 103 MiB, second 2 MiB | 2 MiB each; the pin is charged |
| second VM's first `py_import` | 680 ms, against the first VM's 1,605 ms | not compared |

The unpinned row shows the first-touch charge skew of SPEC §3.2 item 5.

## Latency

One session per cell, so these are single samples, and Phase 0 gives no p95. Each cell started
with the rootfs page cache dropped, so first calls read cold from disk, except under the pin, which
faults the whole file in before the worker starts. In lease mode the second call reuses a warm
guest. In per-`Exec` mode the second call is a fresh VM on a warm host cache, which is the fair
comparison for steady state.

First and second calls in ms, `baked` fixture.

| mode | class | blk | pmem-nodax | pmem-dax | pmem-dax-pin |
|---|---|---|---|---|---|
| lease | `py_import` | 2119 / 451 | 1719 / 452 | 1597 / 455 | 691 / 458 |
| lease | `py_grep` | 2386 / 116 | 1252 / 117 | 1224 / 113 | 287 / 114 |
| lease | `py_short` | 118 / 10 | 115 / 7 | 133 / 10 | 111 / 9 |
| lease | `py_analyze` | 17931 / 14590 | 17319 / 14559 | 17303 / 14740 | 16036 / 14465 |
| lease | `py_test` | 63247 / 60953 | 63119 / 61681 | 62604 / 61280 | 61408 / 61037 |
| per-`Exec` | `py_import` | 2137 / 791 | 1739 / 771 | 1608 / 668 | 710 / 679 |
| per-`Exec` | `py_grep` | 2403 / 405 | 1261 / 326 | 1209 / 260 | 290 / 266 |
| per-`Exec` | `py_short` | 115 / 106 | 119 / 101 | 127 / 91 | 119 / 93 |
| per-`Exec` | `py_analyze` | 17913 / 16664 | 17328 / 16251 | 17130 / 15381 | 16152 / 15189 |
| per-`Exec` | `py_test` | 63220 / 61637 | 62817 / 61302 | 62622 / 60934 | 61294 / 61360 |

- **Warm host cache, fresh VM (the per-`Exec` second calls).** Across the two DAX arms, DAX is
  14–16% faster on `py_import` (791 against 668 and 679 ms) and 34–36% faster on `py_grep`. It is
  8–9% faster on `py_analyze` and level within 1% on `py_test`. No class is slower.
- **Warm guest (the lease second calls).** All arms are level within noise.
- **Cold first calls.** DAX alone is 25–50% faster than blk. Most of the pinned arm's lead (691 ms
  against 2,119) comes from the pin having read the file in already.

**Restore**, from the worker's restore phases, all restores of each arm, standbys included:

| arm | median total | p95 total |
|---|---|---|
| blk | 55.0 ms | 60.9 ms |
| pmem-nodax | 54.6 ms | 65.0 ms |
| pmem-dax | 52.3 ms | 63.1 ms |
| pmem-dax-pin | 53.1 ms | 63.6 ms |

Each arm has 37 to 40 restores. The pinned arm's p95 is 4.4% above blk's.

## Correctness

- **Device check.** Every leaf's verify VM confirmed its root device: `/dev/vda` for blk, and
  `/dev/pmem0` without DAX or with `dax=always`. The workspace stayed on `/dev/vdb`.
  (`phase0/snapshots/e20-verify-*.txt`)
- **Restore.** Snapshot restore with a pmem root works on Firecracker v1.17.0, under the verify step
  and under the unmodified worker, in all cells.
- **Write test** (`phase0/snapshots/e20-write-test-*.json`):
  - As root, `dd` to the mounted `/dev/pmem0` fails with EBUSY: the guest kernel refuses to write to
    a mounted block device.
  - Remounting `/` read-write succeeds, and writing a file returns 0. After a cache drop the file
    reads back empty, because Firecracker discards the stores to the read-only mapping.
  - The VM keeps running, and the host image's sha256 is unchanged.
- **No failed calls in any cell.**

## Caveats

- **Single samples.** Phase 0 has one session per cell, so its latencies and memory are single
  samples. Phases 1 and 2 give the distributions.
- **A warm first call.** In the first `pmem-nodax` cell (`py_short`), the rootfs file was fully
  resident. This is probably the worker hashing the leaf at its first start. Only that cell's first
  call is affected, and `py_short` barely reads the rootfs.
- **Phase 0 bring-up fixes.** Before any measured cell:
  - the cache-drop banner check now reads the moca #1011 format;
  - `phase0_readings.py` takes call times from `ts`;
  - the runs root's ownership was fixed;
  - the snapshot wrapper's path and stale-copy bugs were fixed;
  - the rig's missing podman config was created.

  All are in the commit history and the rig manifest.

## Correction, 2026-12-11

"The saving outlasts the idle drop" stands, but the reason given was too broad. The guest's 30 s drop returned
almost nothing on blk for **rootfs** reads (`py_import` 177 to 181 MiB). It does return **workspace** data:
`py_analyze` fell from 645 to 376 MiB here, and from 630 to 320 MiB in Phase 1. At N = 128, turning the drop off
cost 49% more memory at +45 s, even with DAX (`RESULTS.md`, prediction 7, after its D5 correction). The original text above is kept.
