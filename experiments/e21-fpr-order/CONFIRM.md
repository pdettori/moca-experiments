# E21 confirmation: the order set by the worker (moca#1314)

E21 set the guest's free-page reporting order with a boot argument on snapshot leaves built for it. moca#1314
(PR rossoctl/moca#1322) moves the setting to the worker: `SH_LEASE_FPR_ORDER` (default 4; 0-10, or `kernel`), sent
on a lease's first request, which the guest agent writes to `page_reporting_order`. The issue's acceptance asks for
a re-run of Phase 2's lease rungs with the worker setting instead of the boot argument, reproducing the saving within
10%, with VMM CPU within +10%. This is that run.

## 1. What differs from Phase 2

- **moca:** `E21_CONFIRM_PIN` (`rig/e21-pins.sh`) is E21's pin, b17233c8, with the #1314 commit cherry-picked on
  top (`bd4d8224`, fork branch `e21/confirm-1314`): the run differs from Phase 2 by the change under test only.
- **Leaf:** `e20-bd4d8224-baked-blk`, built by `snapshot-e20.sh --fixture baked --dev blk` at that pin, from the
  same baked rootfs tree as Phase 2's leaves, with no boot argument. Its guest agent is the #1314 agent.
- **The order:** set by the worker, `E21_WORKER_FPR_ORDER` -> `SH_LEASE_FPR_ORDER` (lib.sh's `E21_CONFIRM=1`
  profile). Rungs: 1 `kernel` (the control: no order sent), 2 unset (the worker's default, 4), 3 `0`.
- **Everything else** is Phase 2's: N = 128, point pycache-baked, ship-300, rung.sh's defaults, E15_WS_DELTA_MB=8,
  the rootfs page-cache drop before each rung, vm_sampler.py every 5 s. Seeded order, `E21_CONFIRM_SEED` 1314. No
  per-Exec rung: per-Exec VMs never get the order (the KVM gate below checks that).

## 2. Procedure (metal rig, after E19 has finished and torn down)

1. `rig/confirm-sync.sh --dry-run`: the e15 tree's only changes are this branch's (lib.sh, rung.sh, the tests).
   Then `rig/confirm-sync.sh`. The e17 and e20 trees are left as the rig has them.
2. `E21_CONFIRM=1 bash /srv/e15/src/e15/rig/setup.sh`: clones the pin into `$E15_ROOT/moca-e21c` and rebuilds the
   shared stock binaries (`microvm-worker-e17b`, `null-responder-e17b`) at it.
3. `E20=1 E21_CONFIRM=1 bash /srv/e15/src/e20/rig/snapshot-e20.sh --fixture baked --dev blk` (it checks E20=1
   before it sources lib.sh).
4. KVM gate, as root in `$E15_ROOT/moca-e21c/remote-worker`, with the worker stopped: `SH_KVM=1
   SH_SNAPSHOT_IMAGE_DIR=<leaf> SH_JAILER_BIN=<jailer> SH_FIRECRACKER_BIN=<firecracker> go test -run
   'TestGateLeaseFPROrder|TestGateLeaseFreePageReporting' ./internal/vmpool/` (the binaries the rig's worker uses).
5. `E21_CONFIRM=1 bash /srv/e15/src/e21/rig/confirm.sh`, then `analysis/metrics.py` per rung and
   `analysis/confirm_verdict.py` against `results/phase2`.
6. Restore: `E20=1 bash /srv/e15/src/e15/rig/setup.sh` rebuilds the shared stock binaries at E20's pin, so the next
   E19 or E20 rung runs the binary it was built for. The leaf, the checkout and the runs root stay (named by their
   pin); every change and its undo goes in the rig manifest.

## 3. Criteria (stated before the run; `analysis/confirm_verdict.py`)

A saving is 1 - (host memory per idle lease VM at +45 s, mean) / (the same run's kernel-order rung's).

| id | holds when | E21 Phase 2 |
|---|---|---|
| control | the wkernel rung's +45 s figure is within 10% of E21's o-def (else the runs are not comparable) | 343.1 MiB |
| c1 | the worker's default (4) saves within 10% (relative) of E21's o4 saving | 59.0% (140.7 MiB) |
| c2 | order 0 saves within 10% (relative) of E21's o0 saving | 71.5% (97.7 MiB) |
| c3 | VMM CPU per lease VM-hour at wdef and at w0 is at most 1.10 x wkernel's | x1.006, x1.001 |
| calls | every in-window call in every rung is ok | all ok |

The confirmation holds when all five hold, and the KVM gate passes. Every rung's worker banner must print the
rung's `lease_fpr_order=` (confirm.sh stops otherwise).
