# E21 Phase 0 report

Run on 2026-12-11 on the AWS metal rig (`<RIG_IP>`): moca `b17233c8`, Firecracker v1.17.0, guest kernel
6.18.44, E20's baked rootfs tree, the blk device, lease mode (`ship-300`). Every number traces to a file under
`phase0/`.

**The gate passes.** At `py_import`'s +45 s reading, order 0 leaves the VM 72.1 MiB of its own memory, against
168.8 MiB at the default order: 96.7 MiB less (57%). The rule was at least 32 MiB and 10% (`phase0/gate.json`).

## Setup

- **The leaves.** `e20-b17233c8-baked-blk-o4` and `-o0` were built with `snapshot-e20.sh --fpr-order`. Their verify
  VMs read 4 and 0 from `/sys/module/page_reporting/parameters/page_reporting_order`.
- **The default order is 9**, which reports 2 MiB blocks. It comes from a scratch build of E20's leaf
  (`phase0/e20-verify-*-scratch.txt`), so draft prediction P1 holds.
- **The cells:** one session per cell, run as in E20's Phase 0. Each session is the class twice, 75 s of idle,
  then `py_short`. The rootfs file's cache is dropped first, and E20's sampler runs at 1 Hz.

## Results

Own memory in MiB: Firecracker's private pages, less the pmem mapping's, of which E21 has none. CPU is the
session VM's Firecracker `utime` plus `stime`, in clock ticks, over the samples.

| class | order | first ms | second ms | peak | +15 s | +45 s | VMM CPU ticks |
|---|---|---|---|---|---|---|---|
| `py_import` | default | 2131 | 452 | 175 | 177 | 169 | 128 |
| `py_import` | 4 | 797 | 459 | 107 | 173 | 89 | 87 |
| `py_import` | 0 | 794 | 458 | 92 | 161 | 72 | 99 |
| `py_grep` | default | 2397 | 116 | 74 | 97 | 79 | 41 |
| `py_grep` | 4 | 2315 | 116 | 77 | 97 | 51 | 39 |
| `py_grep` | 0 | 2318 | 116 | 96 | 97 | 49 | 49 |
| `py_analyze` | default | 17768 | 14649 | 802 | 643 | 394 | 2993 |
| `py_analyze` | 4 | 17921 | 14865 | 791 | 487 | 110 | 3033 |
| `py_analyze` | 0 | 17948 | 14739 | 805 | 448 | 82 | 3015 |

- **Lower orders return what the idle drop frees.** At +45 s, after the 30 s drop, order 0 holds 57% less than
  the default on `py_import`, 38% less on `py_grep`, and 79% less on `py_analyze`. That last one is 394 against
  82 MiB, mostly the workspace dataset's cache.
- **Order 4 gets most of it:** 82–93% of order 0's saving at +45 s, depending on the class. Dropped cache
  evidently leaves many runs of at least 64 KiB.
- **Some memory comes back during the command.** `py_import`'s peak falls from 175 MiB to 92 at order 0,
  because pages freed during the command are reported too.
- **No cost appears in Phase 0:**
  - **Latency:** second calls are level, at most 1.5% apart.
  - **CPU:** `py_analyze`'s VMM CPU is within 1.3% across the orders. On the short sessions the counts are small
    and scatter both ways.
  - **Huge pages:** no host THP splits in any cell.

## Caveats

- **Single samples.** One session per cell; Phase 1 gives ten.
- **Warm first calls.** The first cell on each new leaf starts with its rootfs file fully cached, because the
  worker hashes a leaf at its first start (an E20 caveat). That is why order 4's and order 0's first
  `py_import` took about 795 ms against the default's 2,131 ms. Those first calls are not a latency result.
  Phase 1's warm-up session puts every arm on a warm host cache.
- **The harness change.** Every cell ran through E20's harness with the `E20_FPR_ORDER` switch, which these
  runs exercised for the first time.
