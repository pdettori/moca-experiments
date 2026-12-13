# E19 plan: pause and reclaim, Stage A

Version: 0.3.3, 2026-12-13, for `SPEC.md` v0.3.3. **Approved** by the experimenter on 2026-12-13 (review of #50).
No measured cycle until `predictions.json` is sealed. The gate cells (SPEC §8) run before the seal, as Phase 0
did in E20 and E21, and are not samples for the criteria.
Version: 0.3, 2026-12-13 (draft).

The pin is E20's `b17233c8`, so E19's lease and per-`Exec` numbers line up with E20's and E21's. The rig is the AWS
metal rig, which still holds E20's checkout, baked tree, leaves, pin helper and E21's `-o0` leaf.

## Build, with no rig time

1. **Cell runner.** `rig/stage-a.sh`, from E20's `phase1.sh`:
   - one cell per arm, T and class (SPEC §5.4), each one `rung.sh` run at N = 1 with eleven sessions (five for
     the controls);
   - leaf and runs root from E20's profile with `E20_FPR_ORDER=0`; the DAX arms with `E20_ROOTFS=pmem-dax-pin`;
   - a seeded cell order, written to `order.json` before the first cell;
   - a cell whose `readings.json` exists is skipped, so a rerun resumes;
   - preflight refuses unless zram is the only swap, both rig slices allow swap, the swap guard is running, and
     `swapon --show` lists one zram device.
2. **Corpus.** `rig/stage_a_corpus.py`, from E20's `phase0_corpus.py`:
   - SPEC §5.3's five calls a session: `c`, `py_analyze`, F at `cap(py_analyze) + T + 15 s`, S, and the closing
     probe;
   - `py_analyze`'s cap lowered to 20 s, after a check of E21's Phase 1 maximum (expected about 18 s);
   - the span in the corpus report counts the back-to-back calls' caps, as `rung.sh` sizes its window from it;
   - the closing probe is `py_short` (SPEC v0.3.2 §5.3): `rung.sh` checks the point's library by hash, so a
     `py_vmstat` class cannot be added without changing it. The corpus report records the fallback.
   - Tests: offsets per T, the span, and the fallback.
3. **Pauser.** `rig/pauser.py`, Python 3 standard library only, run as root beside the rung:
   - follows `worker.log` from the rung's start, maps `lease start` lines to VMs and `exec` lines to calls;
   - schedules SPEC §5.3's steps per session from call 1's `start_ms` and `dur_ms`;
   - talks HTTP over the Unix socket for `PATCH /vm` and `GET /`;
   - writes the VM cgroup's `memory.swap.max` and `memory.reclaim`, and restores `memory.swap.max` = 0 in a
     `finally`;
   - on exit, resumes any VM it paused, so a crash never leaves one paused;
   - writes `pauser.jsonl`: one row per action with its time, the bytes before and after, the writer's system
     CPU, and the result.
   - Tests: a fake log, a fake socket server and a fake cgroup tree. They cover the schedule per arm, a late
     log line (the fault flag), the restore on error, and resume on exit.
4. **Swap guard.** `rig/swapguard.py`, SPEC §5.3: a 10 Hz poll of `e15.slice`, one write per cgroup by path
   and inode, and a log of each write. Tests with a fake cgroup tree, including a cgroup the pauser is acting on
   and a recreated one. `rig/host-setup.sh up|down|status` makes and undoes the host changes below.
5. **Sampler fields.** `vm_sampler.py` gains, per VM, `memory.swap.current`, `memory.swap.max`, and `anon` and
   `file` from `memory.stat`; and per host, zram's `mm_stat` and memory PSI. Tests use fake trees. E20's and
   E21's runners ignore the new fields.
6. **Analysis.** `analysis/stage_a.py` and `analysis/verdict.py`:
   - per cycle, net memory at the reading before F (SPEC §6), `F_total`, S, the drop count, and the audit flags;
   - per cell, medians and p95;
   - the gate (SPEC §8), the criteria and controls (SPEC §7), and the predictions once sealed;
   - session-to-VM mapping reused from E20's `phase0_readings.py`.
   - Tests use synthetic cells.
7. **Rig manifest template** for `e19-manifest.md`: each change with its undo (below).

## Rig

1. **Bring-up, about 45 minutes.**
   - Sync, and confirm the rig's state against `e21-manifest.md`.
   - Build `e20-b17233c8-baked-dax-o0` with swap still off, and check its verify VM reads order 0.
   - Preflight, recorded in `params.json`: the host kernel, `memory.reclaim` and whether it takes
     `swappiness=`, zswap off, `vm.swappiness`, and a lease VM's Firecracker `VmLck`.
   - Then the host changes, each in the manifest with its undo:

     | change | undo |
     |---|---|
     | stop the apt timers (E20 deviation D4) | start them |
     | `modprobe zram`, one lz4 device of 8 GiB, `mkswap`, `swapon -p 100` | `swapoff`, reset the device, `rmmod zram` |
     | `vm.page-cluster` = 0 | restore the recorded value |
     | `MemorySwapMax=infinity` on `e15.slice` and `e15-vms.slice`, `--runtime` | `MemorySwapMax=0`, `--runtime` |
     | start the swap guard | stop it |
     | `MemorySwapMax=0` on `system.slice` and `user.slice`, `--runtime` | remove the drop-in, restore the value |

   - A smoke cycle: one `lease-zram` session at T = 35 s, to check the pauser end to end. It is not a sample.
2. **Gate, about 45 minutes.** SPEC §8's cells: `lease`, `lease-zram` and `sbx` for `py_import`. Stop and report the gate to the experimenter.
3. **Predictions.** Draft `predictions.json` from SPEC §9 with the gate's numbers. The experimenter seals it.
4. **Stage A, about 6 hours.** SPEC §5.4's 36 cells, after `host-setup.sh up`.
5. **Tear-down.** Undo every host change in reverse order. Check `swapon --show` is empty and both slices read
   `memory.swap.max` = 0 again. The rig stays up.
6. **Report.**
   - Write `RESULTS.md`, with the Stage B decision for the experimenter.
   - Publish a raw-only data release with the MANIFEST rebuild steps, as the next `data-v<N>`.
   - Pushing, PRs and the release each need the experimenter's approval.

## Totals

| part | estimate |
|---|---|
| build, steps 1–7 | about a day, no rig |
| rig | about 6 hours, with a stop after the gate |
