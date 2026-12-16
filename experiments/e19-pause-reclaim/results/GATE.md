# E19 gate report (SPEC v0.3.2 §8)

The gate ran under SPEC v0.3.2. v0.3.3, written after it, changed the judged zram arms' reclaim (see
"The anonymous-only diagnostic" below) and left §8 as it was.

Run 2026-12-13 on the AWS metal rig (`<RIG_IP>`): moca `b17233c8`, Firecracker v1.17.0, host kernel 7.0.0-1017-aws,
guest kernel 6.18.44, E20's baked fixture, free-page reporting order 0. Each cell is one N = 1 rung of eleven
sessions; the first session sent is the warm-up and is excluded, so every figure is over ten cycles. Every number
traces to `gate/gate.json`, `gate/summary.json` and each cell's `cycles.json`. These cells calibrate the
predictions and are not Stage A samples.

**The gate passes.**

| check | measured | bar | verdict |
|---|---|---|---|
| memory: `lease` own less `lease-zram` net, before F | 78.9 − 36.0 = 42.8 MiB (54.3%) | ≥ 15 MiB and ≥ 25% | holds |
| latency: `lease-zram` median `F_total` against `sbx` median F | 734.9 against 749.3 ms | not above | holds |

## Cells (`py_import`, lease arms at T = 35 s)

| arm | own before F | net before F | first command (F_total) median / p95 | second command median | resume |
|---|---|---|---|---|---|
| `lease` | 78.9 MiB | 78.9 MiB | 662.6 / 675.1 ms | 455.6 ms | – |
| `lease-zram` | 6.0 MiB | 36.0 MiB | 734.9 / 749.7 ms | 455.8 ms | 23 ms |
| `lease-zram-anon` (diagnostic) | 6.9 MiB | 38.8 MiB | 705.3 / 725.2 ms | 456.6 ms | 1 ms |
| `sbx` | – | – | 749.3 / 756.9 ms | 737.0 ms | – |

- **zram compresses the guest's memory about 2.5×:** `mem_used_total / orig_data_size` was 0.40 at the reading
  before F. About 76 MiB of swapped pages cost about 30 MiB of host memory.
- **The cost is on the first command only.** The second command after a resume matches the lease's (455.8 against
  455.6 ms), so swap-in does not last past F.
- **The lease's own first command after 54 s of idle is 663 ms, not E21's 460 ms.** The guest's 30 s drop has
  emptied its page cache, so F re-reads the venv's files. Criterion 2's midpoint bar for `py_import` at T = 35 s is
  therefore (662.6 + 749.3) / 2 = 706 ms. `lease-zram`, at 735 ms, would miss it. `lease-zram-anon`, at 705 ms,
  would meet it by 0.7 ms.

## The anonymous-only diagnostic

`lease-zram` writes the cgroup's whole `memory.current` to `memory.reclaim`. Before reclaim that is 350–500 MiB,
mostly the rootfs file's host page cache, which the run charges to the VM's cgroup. Reclaim evicts it. Own memory
does not count that cache, so evicting it saves nothing in the criteria's figure. But it costs time: Firecracker's own
file pages go too, so its resume took 23 ms instead of 1 ms, and F re-reads what it needs.

`lease-zram-anon` writes the cgroup's anonymous bytes with `swappiness=max`, so only the guest's memory goes to zram
and the rootfs cache stays. It nets 2.7 MiB more than `lease-zram` and is 30 ms faster at F. A worker patch would do
the same: the rootfs cache is shared by every VM on the host.

## What the gate changed in the tooling

The smoke runs and the gate found four instrument problems, all fixed before these figures and none affecting a
VM:
- **A reclaim write can spin.** Writing to an empty cgroup's `memory.reclaim` never returned. The pauser now writes
  from a child process and kills it one second before the resume is due.
- **Read skew.** While reclaim moves pages, or a VM faults them back, `/proc/meminfo` and the cgroup's swap counter
  are read a moment apart. The host-swap audit now flags only swap beyond the VMs' sum, outside every act window.
- **The warm-up** is the first session in send order, as in E20. The driver does not replay the corpus in file
  order.
- **The worker log is rewritten** by `rung.sh` at the end of a rung, and the pauser now skips lines it has seen.

## Rig

The host changes were undone after the gate (`host-setup.sh down`): no swap, both E15 slices at
`memory.swap.max` = 0, zram unloaded, the apt timers on. Stage A brings them up again.
