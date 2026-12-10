# experiments/e20-pmem-dax-rootfs/rig: E20 on the metal rig

E20 runs on the E15 metal host (`/srv/e15`, profile `fresh-metal`) with E15's rig, under the `E20=1`
profile in `experiments/e15-session-density/rig/lib.sh`. `E20=1` is `E17C=1` with these differences:

- the pin is `E20_MOCA_PIN` (`e20-pins.sh`);
- the moca checkout is `$E15_ROOT/moca-e20`;
- the runs root is `$E15_ROOT/runs-e20`;
- the snapshot leaf is `e20-<pin8>-<fixture>-<dev>`, chosen by `E20_ROOTFS` and the point.

| `E20_ROOTFS` | leaf dev | pinned |
|---|---|---|
| `blk` (default) | `blk` | no |
| `pmem-nodax` | `pmem` | no |
| `pmem-dax` | `dax` | no |
| `pmem-dax-pin` | `dax` | yes: `rung.sh` runs `pin-file.sh start` before the worker and `stop` after |

The point picks the fixture: `pycache` uses `orig`, and `pycache-baked` (E20 only) uses `baked`.

## Files

| file | what |
|---|---|
| `e20-pins.sh` | `E20_MOCA_PIN` |
| `build-snapshot-pmem.patch` | applied to a copy of the pin's `deploy/microvm/build-snapshot.sh` for the `pmem` and `dax` leaves: a read-only pmem root on `/rootfs`, the rootfs drive kept as a read-only non-root `/dev/vda` so the workspace stays `/dev/vdb`, and `rootflags=dax` for `dax` |
| `snapshot-e20.sh --fixture F --dev D [--write-test]` | builds a leaf. It verifies the guest's root device and DAX mode in the restored VM, and writes `logs/e20-verify-<leaf>.txt`. With `--write-test`, it instead builds a scratch DAX snapshot whose verify VM writes to `/dev/pmem0`. It checks that the VM survives and the image hash is unchanged (Phase 0 step 4), then removes the scratch snapshot |
| `template-e20.sh` | `template-pycache-d256-baked/workspace.img`: E17's template with `venv/` replaced by a symlink to `/opt/venv` |
| `pin-file/`, `pin-file.sh` | the pin helper (`lock`, `resident`, `drop`), and `build`, `start`, `stop`, `status` and `drop` around it |
| `vm_sampler.py` | 1 Hz per-VM and host sampler (cgroup, `smaps_rollup`, the pmem VMA, `meminfo`, resident image bytes) |
| `phase0_corpus.py` | Phase 0's single-session corpora: class, class, 75 s idle, `py_short` |
| `phase0.sh` | Phase 0's cells, readings and gate |
| `sync.sh` | laptop: stage the committed E15, E17 and E20 trees on the rig |

## Bring-up order (PLAN Task 7)

Every change goes in the rig manifest, which the scripts append to. Every rig command below runs with
`E20=1 E15_MANIFEST=$HOME/e20-manifest.md` in its environment, so E20's changes have their own manifest.

1. **Laptop:** `RIG_IP=<RIG_IP> experiments/e20-pmem-dax-rootfs/rig/sync.sh`.
2. **Rig:** `E20=1 bash /srv/e15/src/e15/rig/setup.sh` clones `moca-e20` at the pin and builds the stock
   worker, guest agent, relay and driver.
3. **Rig:** `bash /srv/e15/src/e20/rig/pin-file.sh build`.
4. **Rig, each leaf**, with `E20=1 bash /srv/e15/src/e20/rig/snapshot-e20.sh --fixture F --dev D`:
   - `orig blk`, `orig dax`;
   - `baked blk`, `baked pmem`, `baked dax`.

   The first `orig` build makes the shared tree, and the first `baked` build adds `/opt/venv` to a
   copy of it.
5. **Rig:** `E20=1 bash /srv/e15/src/e20/rig/template-e20.sh`.
6. **Rig:** `E20=1 bash /srv/e15/src/e20/rig/snapshot-e20.sh --fixture baked --dev dax --write-test`.
7. E19's snapshot is not built here. E20 runs first with swap off, and E19 builds its own snapshot
   before it turns zram on (SPEC §9).
8. **Rig:** `E20=1 bash /srv/e15/src/e20/rig/phase0.sh`. It resumes if rerun.
