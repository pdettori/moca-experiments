# E26 bring-up (PLAN Task 10), 2026-12-31

`chain.sh bringup` on the m7i.metal-24xl (`<RIG_IP>`): every step OK, finished 17:05:08Z. Afterwards
`hostcheck.sh shipped` reported the host shipped: unpinned, SMT on, no cpuidle state disabled, no switch record, no
e26 overlay left. The raw step logs are in this directory; `bringup.out` is the chain's own log, including the four
halted attempts.

| step | result |
|---|---|
| E24's binaries | match E24's bring-up record |
| kernel hold | GRUB's default boots the running kernel 7.0.0-1017-aws (E24's `98-e24-kernel-hold.cfg`). 1018 and 1021 are installed by unattended-upgrades but never booted |
| volume | 529 GiB free on `/srv/e15` |
| midduty extraction | 514 sessions, 42 users, duty 3.90% in (3%, 5%], not widened; corpus `81c693cc…` (`midduty-band.json`) |
| setup.sh (E26=1) | `e26-worker` built at moca `55236bf`; e26-host rootfs from `e17b-55236bf1-1024` (read-only bind); netns `e26-host` with only `lo` |
| overlay index | recorded (`bringup-ovlindex.log`) |
| host wrapper live tests | all pass as root: a killed process group leaves no child; only `lo` is up inside an Exec; the Execs add no netns mount; two overlapping Execs of one key share its overlay |
| `unshare -m` cost | 1.21 ms with 0 overlays, 2.66 ms with 500 mounted (median of 5) |
| X1 dry run | SMT off, then pin 2.7 GHz, rung.sh's pin check with 48 CPUs online, then unpin, SMT on, every policy back at the snapshot |
| C1E | MSR `0x1FC` = `0x1200a40058`: auto-promotion off (so R23 does not block X2) |
| cpuidle | X2-deep leaves POLL+C1+C1E at 0.0000 of idle time; X2-shallow leaves C6 at 0.0055 (limit 0.05) |
| anchor burner | `taskset` (stress-ng is not installed) |
| binaries.sha256 | written |

## Fixed on the way (this PR)

- **The kernel-hold check** looked for an apt hold. E24 holds the kernel through GRUB's default. The check now
  verifies the default entry names the running kernel.
- **host.test.sh's live checks:**
  - iproute2 lists the named netns twice in mountinfo, so the check now asserts that the Execs add no mount;
  - the overlap check now counts only its own `exit=125` lines;
  - E15's rig is found in the rig's layout;
  - a missing shellcheck is a skip in the live run;
  - the probes clear `E26_LIVE_ROOTFS`.
- **sync.sh** is new (PLAN Task 10 had no script). It also stages E15's `results/metal/compare_slowdown.py`, which
  E24's analysis loader needs on the rig.

## Host changes, each in `~/e15-manifest.md` with its undo

- **E24's full-host N = 1 calibration** for `default/e24-resident` (`8fb158c…`, the one cell A's counted rungs used)
  restored as live (ruling R21). E24's cell B had overwritten it with the capped one (`210296e…`, kept as
  `cal-capped-…`).
- **msr-tools** installed (`rdmsr`, for `c1e.sh status`); apt installed it alone.
- **setup.sh's E26 steps:** the netns, the read-only rootfs bind, the shim.
