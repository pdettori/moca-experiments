# E21 plan: free-page reporting order

Version: 0.2, 2026-12-11, for `SPEC.md` v0.2. **Approved** by the experimenter on 2026-12-11. No measured run
starts until `predictions.json` is sealed. As in E20, the analysis half of step 4 may follow Phase 0; Phase 0
needs steps 1, 2, 3 and 5.
Version: 0.1, 2026-12-11 (draft).

The pin is E20's `b17233c8`. The rig is the AWS metal rig, which still holds E20's checkout, tree, leaves and
pin helper.

## Build, with no rig time

1. **Boot-argument hook.**
   - E20's `rig/build-snapshot-pmem.patch` gains `E20_EXTRA_BOOT_ARGS`, appended to the boot arguments for
     every device, blk included. With the variable unset, the boot arguments are E20's.
   - `snapshot-e20.sh` gains `--fpr-order N`, which sets the variable, adds `-o<N>` to the leaf name, and
     makes the verify command print and check `/sys/module/page_reporting/parameters/page_reporting_order`.
   - Tests extend `rig/tests/build-pmem.test.sh`:
     - the blk device with the hook set sends the extra argument;
     - unset leaves every `PUT` unchanged;
     - the sysfs check passes and fails as it should.
2. **Harness switch.**
   - `experiments/e15-session-density/rig/lib.sh`'s E20 profile gains `E20_FPR_ORDER` (unset, `4` or `0`).
     It selects the leaf `e20-<pin8>-<fixture>-<dev>-o<N>` and the runs root `runs-e20/<rootfs>-o<N>`.
   - `params.json` records `e20_fpr_order`.
   - `rig.test.sh` cases: the leaf and runs root per value, refusal of other values, unchanged paths when
     unset.
3. **Sampler fields.** `vm_sampler.py` gains each Firecracker process's `utime` and `stime` (clock ticks)
   and the host's `thp_split_page` and `thp_split_pmd`. Tests use fake `/proc` trees.
4. **Analysis.**
   - `phase2.py` gains the VMM CPU per session hour, the host busy share, and the THP split delta.
   - `verdict.py` gets an E21 variant for SPEC §7, with the 2 ms latency floor and the repeatability
     control against E20's committed `metrics-3.json`.
   - Tests use synthetic data.
5. **Runners.** `experiments/e21-fpr-order/rig/phase{0,1,2}.sh`, E20's runners with E21's cells and rungs
   (SPEC §6). They are separate files, so E20's stay as they ran.

## Rig

1. **Bring-up, about 30 minutes.**
   - Sync, and confirm the rig's state against `e20-manifest.md`.
   - Build leaves `baked-blk-o4` and `baked-blk-o0` from E20's baked tree.
   - Record the default order from a verify run of `o-def`.
2. **Phase 0, about 1 hour.** Run the gate. Then stop and report the gate to the experimenter.
3. **Predictions.** Draft `predictions.json` from SPEC §8 with the Phase 0 numbers. The experimenter
   seals it.
4. **Phase 1, about 4 hours.**
5. **Phase 2, about 3.5 hours.** Keep the host's apt timers stopped for Phases 1 and 2, as E20 learned
   (deviation D4), and restart them after.
6. **Report.**
   - Write `RESULTS.md`.
   - Publish a raw-only data release with the MANIFEST rebuild steps, as `data-v9`.
   - Pushing, PRs and the release each need the experimenter's approval.

## Totals

| part | estimate |
|---|---|
| build, steps 1–5 | about half a day, no rig |
| rig | about 9 hours, with a stop after Phase 0 |
