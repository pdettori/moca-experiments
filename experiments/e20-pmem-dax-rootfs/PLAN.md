# E20 plan: the read-only rootfs on virtio-pmem with DAX

Version: 0.2, 2026-12-10, for `SPEC.md` v0.2. **Approved** by the experimenter on 2026-12-10. No
measured run starts until `predictions.json` is sealed.

Order: Tasks 1, 2, 3 and 5, and the readings half of Task 4, come before the rig, because Phase 0
needs them. The sampler half of Task 4 and Task 6 come after Phase 0 and before Task 10. That way a
Phase 0 stop does not waste them.
Version: 0.1, 2026-12-10 (draft).

Pins:

- `E20_MOCA_PIN`: moca `upstream/main` at the start of Task 7, recorded in `rig/e20-pins.sh`.
- The experiments repo at the commit that holds this plan.

## Build, with no rig time

Each task comes with tests and passes the repo's pre-commit hooks.

**Task 1. Patched snapshot build copy.**

- Add `rig/build-snapshot-pmem.patch` and `rig/build-pmem-snapshot.sh`.
- The wrapper runs `git archive` on `E20_MOCA_PIN`'s `deploy/microvm` into a scratch directory,
  applies the patch, and runs the copy with E17c's snapshot arguments.
- `--rootfs-dev pmem|blk` and `--dax on|off` select the arm. `blk` runs the pinned script unpatched.
- The patch replaces `PUT /drives/rootfs` with `PUT /pmem/rootfs`, setting `path_on_host` to
  `/rootfs`, `root_device` to true and `read_only` to true. With `--dax on`, it appends `rootflags=dax`
  to `boot_args`.
- Tests (`rig/tests/build-pmem.test.sh`, a fake `firecracker` API, as in E17's
  `snapshot-e17b.test.sh`):
  - the patch applies cleanly to the pin;
  - each arm sends exactly the expected `PUT` bodies and boot arguments;
  - `blk` matches the unpatched script byte for byte.

**Task 2. The `baked` fixture.**

- `rig/bake-rootfs.sh` copies the E17c rootfs tree and installs the pycache venv under `/opt/venv`.
  It uses `build_pycache_workspace.sh`'s venv step: the same wheels and lock, and the guest's
  python3.9 in a chroot.
- It rebuilds the ext4 image with `mkfs.ext4 -b 4096 -d` and pads the image to a multiple of 2 MiB.
- It writes a workspace image without `venv/`, with `venv` as a symlink to `/opt/venv`.
- The `BUILD` file records the sha256 of the rootfs, the workspace and the wheels lock.
- Tests:
  - the venv's file list and hashes match the `orig` workspace's venv;
  - the image size is a multiple of 2 MiB;
  - `library.json` paths resolve in a chroot of the result.

**Task 3. Pin helper.**

- `rig/pin-file/` is a small Go program. It opens a file read-only, maps it `MAP_SHARED`, mlocks it,
  touches every page, prints the resident size, and waits until it gets a signal.
- `rig/pin-file.sh` starts it in its own cgroup `e20-pin.scope` before the worker starts, and stops
  it after the worker exits.
- Tests: argument and error handling, and on Linux a pinned temp file reports `Locked` equal to its
  size.

**Task 4. Sampler and readings.**

- Extend E15's `sample.sh` behind `E20=1`. The new fields are `fincore` resident bytes for the
  rootfs, memfile and workspace images, host `Mlocked`, and the pin scope's `memory.current`.
- `rig/vm_sampler.py` samples every VM at 1 Hz:
  - cgroup `memory.current` and `memory.stat`;
  - Firecracker `smaps_rollup` and the pmem VMA's `smaps` fields;
  - host `meminfo`, the pin cgroup, and the image files' resident bytes.

  `analysis/phase0_readings.py` derives the peak, +15 s, +45 s and idle-tail readings afterwards
  from the calls' end times, and the gate from them. The guest-side checks (root device, DAX, mount
  options) run as the snapshot build's verify command instead of a probe command (SPEC v0.3).
- Tests use fake `/proc` and cgroup trees (`rig/tests/test_vm_sampler.py`,
  `analysis/test_phase0_readings.py`).

**Task 5. Phase 0 script.**

- `rig/phase0.sh` runs SPEC §6 steps 1 to 5 in order, and stops at the first failure.
- It appends one line per change to the rig manifest, with its undo.
- Step 1 boots the kernel by hand under the jailer, using the patched build copy's boot path.
- It writes `results/phase0/<step>/` records and a `gate.json` with the per-VM saving.
- Tests: a dry run against fakes covers the stop-on-failure paths and the gate arithmetic.

**Task 6. Analysis.**

- `analysis/footprint.py` computes per-VM host memory and the PSS fair share at each reading. It
  also computes the charge skew, `LeaseBytes − PSS` per VM.
- `analysis/verdict.py` judges SPEC §8 criteria 1 to 3 and the controls against `predictions.json`.
- Latency reuses `e17-lease/analysis/latency_report.py` unchanged.
- Tests use small fixture trees, including one where the charge and PSS disagree.

## Rig

The host is `<RIG_IP>`, the AWS metal rig. Every change goes in the manifest with its undo. Swap stays
off throughout.

**Task 7. Bring-up, about 2 hours.**

1. Set `E20_MOCA_PIN`, and build the worker and agent at the pin.
2. Run E15's `setup.sh` and E17's bring-up order for the shipped lease worker.
3. Record the host and guest kernel, the Firecracker and jailer versions, the transparent huge pages
   mode, and the filesystem and mount options of `/srv/e15`.
4. Build every snapshot E20 needs: `blk`, `pmem-nodax` and `pmem-dax` for `baked`, and `blk` and
   `pmem-dax` for `orig`.
5. E19's snapshot is left to E19, which builds it before it turns zram on (SPEC §9).

**Task 8. Phase 0, about 3 hours.**

- Run `rig/phase0.sh`.
- If the worker refuses pmem snapshots, record the error and finish Phase 0 by hand. Then bring the
  worker change to the experimenter.
- Copy the results to the laptop. Then **stop**: the experimenter reads the gate and sets X.

**Task 9. Predictions.**

- Draft `predictions.json` from SPEC §10, with the Phase 0 numbers, X, and the cells Phase 0 kept.
- The experimenter seals it. Nothing in Tasks 10 and 11 starts before that commit.

**Task 10. Phase 1, N = 1, about 3 hours.**

- E17's `classprobe.sh` runs 10 samples per class, for each kept cell:
  - `baked`: 4 rootfs arms × 2 modes, plus `nodrop`;
  - `orig`: `blk` and `pmem-dax-pin` × 2 modes.
- The pin helper runs only in the `-pin` cells. It is checked stopped in all the others.

**Task 11. Phase 2, N = 128, about 8 hours.**

- Run the six rungs of SPEC §7 with E17's corpus, warm-up and window, in a seeded order.
- The sampler runs for the whole of every rung.
- A watcher reports each rung's end status and any failure line as it happens.

**Task 12. Report.**

- Write `RESULTS.md`: each prediction's verdict, the caveats, the relation to E19, and a
  recommendation (adopt, adopt with the drop off, or not needed).
- Before any push, search the diff, the commit messages and the PR body for names of other vendors'
  products. E20 is framed only as a comparison of memory strategies.
- Pushing the branch, opening a PR, and publishing a raw-data release each need the experimenter's
  approval.

## Totals

| part | estimate |
|---|---|
| build, Tasks 1–6 | about 1.5 days, no rig |
| rig, Tasks 7, 8, 10 and 11 | about 16 hours, plus the stop after Phase 0 |
