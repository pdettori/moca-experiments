# shellcheck shell=bash disable=SC2034  # E20_MOCA_PIN is read by the E15 rig's lib.sh (E20=1)
# experiments/e20-pmem-dax-rootfs/rig/e20-pins.sh -- E20's moca pin (PLAN Task 7). Sourced by
# experiments/e15-session-density/rig/lib.sh under E20=1 (repo layout, or /srv/e15/src/e20/rig on the rig), never run.
# E15_MOCA_PIN follows it, so the checkout ($E15_ROOT/moca-e20), the stock worker, guest agent and relay builds,
# and the snapshot leaves e20-<pin8>-<fixture>-<dev> all come from this commit. moca upstream/main on 2026-12-10.
E20_MOCA_PIN=b17233c8c7f8e1968078a0a84329616f2b64b637
