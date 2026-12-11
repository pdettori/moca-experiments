# E20: the read-only rootfs on virtio-pmem with DAX

2026-12-11: **E20 is run and reported** (`RESULTS.md`). Criterion 1 fails (20.9% against 25%, after the D5 correction), 1b holds (21.9%),
criterion 2 fails on one class (`py_shmem` p95 +5.3%), criterion 3 holds; 5 of 10 predictions hold. The sealed
decision: DAX is not needed as a memory measure.
Version: 0.5, 2026-12-10. **`predictions.json` sealed** by the experimenter on 2026-12-10, before any Phase 1 or
Phase 2 run. The experimenter agreed four changes to §8 after Phase 0, before the seal:

- the `pmem-nodax` control is judged on per-class medians, with a fallback;
- the restore bar is 5% or 5 ms, whichever is larger;
- the per-VM figure is confirmed as own memory, with a host cross-check;
- the +45 s reading is judged as criterion 1b, at 15%.

Version: 0.4, 2026-12-10. Phase 0 ran, and its gate passed (`results/PHASE0.md`).

- **Per-VM figure.** The figure is now the VM's **own** memory: Firecracker's private pages less
  the pmem mapping's (§5). `smaps` calls a page private when one process maps it, so a lone
  unpinned DAX VM's rootfs pages read as private although they are shared once a second VM maps
  them. The gate's result is the same under either figure.
- **Prediction P5.** Phase 0 contradicts it; `predictions.json` (draft) revises it.

Version: 0.3, 2026-12-10. Clarifications from building the Phase 0 tooling, before any rig run and before
the seal. Nothing approved is weakened:

- §3.2 item 10: the worker mounts the workspace as `/dev/vdb` by name.
- §4.3 deviation 1: the pmem leaves keep the rootfs drive as an unused `/dev/vda`.
- §5: the Phase 0 gate figure is the VM's private memory, and why.
- §6: the guest checks run as the snapshot build's verify command.
- §11: the guest needs page structures for the DAX range.

Version: 0.2, 2026-12-10. **Approved** by the experimenter on 2026-12-10, with `PLAN.md`, the
§8 bars (X = 25%, p95 within 5%) and the run order of §9 (E20 before E19). No measured run until
`predictions.json` is sealed with the experimenter.
Version: 0.1, 2026-12-10 (draft).

## 1. Question

A microVM reads its read-only root filesystem through a device, and the guest keeps what it reads in
its own page cache. E20 compares two strategies for that memory:

- **virtio-blk** (shipped): the host page cache holds the image once, shared by every VM. Each guest
  also keeps a private copy of what it reads.
- **virtio-pmem with DAX**: the guest maps the host's page-cache pages of the image directly, so
  there is no private copy.

How much host memory per VM does DAX save, at what moments in a VM's life, and does it change command
latency or restore time? Does it make the lease's idle cache drop unnecessary?

E20 is separate from E19 (pause and reclaim), so that E19's arms stay clean. The two interact: with
DAX, an idle lease holds less private memory, so E19 has less to win. §9 says how the results connect.

## 2. Hypothesis

**H.** With the rootfs on virtio-pmem and mounted with DAX, host memory per VM falls by the guest
page cache that the VM's rootfs reads would have filled. Savings are largest while a VM is busy or
recently busy, and in per-`Exec` VMs. They are small for an idle lease after its 30 s cache drop.
Commands that read many rootfs files get no slower, and may be faster. No class gets slower at p95.

A small or null result is plausible:

- Since moca #974, an idle lease drops its guest page cache after 30 s, and free-page reporting
  returns the pages.
- In E15 and E16, memory was not the first limit. CPU-bound tail latency failed first.

## 3. What moca does today, checked against the code

Checked at moca `upstream/main` `b17233c8` (2026-12-10), with the experiments repo at `7370895`.

### 3.1 Confirmed

- **Guest RAM is already shared copy-on-write.** VMs restore with Firecracker's `File` memory backend
  (`remote-worker/internal/vmpool/fcapi.go`). The worker maps the snapshot memfile `MAP_SHARED` and
  mlocks it (`vmpool/pin_linux.go`). Clean guest pages are one host copy, and written pages become
  private to the VM.
- **The Firecracker path has no pmem, DAX or virtio-fs.** `build-snapshot.sh` attaches two
  virtio-blk drives: `rootfs`, read-only and the root device, and `workspace`, read-write. The boot
  arguments are `console=ttyS0 ro reboot=k panic=1 pci=off`. virtio-fs appears only in the Cloud
  Hypervisor launcher.
- **The rootfs is ext4**, built with `mkfs.ext4 -d`. ext4 supports DAX with 4 KiB blocks.
- **Firecracker is v1.17.0** on the rig and in `build-snapshot.sh`. virtio-pmem arrived in v1.14.0
  (#5463). Its flush rate limiter arrived in v1.16.0 (#5789).
- **The idle drop.** `SH_LEASE_CACHE_DROP_S` defaults to 30 s and accepts 0, which turns it off. The
  guest arms the drop (`guestagent/lease_linux.go`, `dropIdleCache`), and free-page reporting returns
  the pages (`balloon-fpr-v1`).
- **The E17c figures the handoff cites hold.** E17C-REPORT's footprint table has 0 of 309 readings
  pinned at 90% of guest RAM with the drop on, and 0 of 307 with it off. At N = 128, the
  `py_import` medians are 929 ms per-`Exec` and 565 ms warm lease
  (`e17-lease/results/e17c/latency/lat-pycache-{sbx,ship-300}-n128.md`).

### 3.2 Contradicted, or missing from the handoff

1. **The pycache Python stack is not on the rootfs.** E17's workspace builder puts the venv (numpy,
   pandas, scipy, sklearn) on the **writable `/workspace` drive**
   (`e17-lease/workload/build_pycache_workspace.sh`). `py_import`, `py_grep`, `py_analyze` and
   `py_test` all run `../venv/bin/python` or read `../venv`. Only the interpreter, the standard
   library, libc and the tools come from the rootfs. A DAX rootfs therefore covers a small part of
   what E17's classes read. E20 adds a second fixture with the same venv baked into the rootfs
   (§4.1): the case of a template image with a preinstalled toolchain.
2. **The guest kernel needs no rebuild, probably.** The handoff says to build a pmem-capable kernel.
   The rig's E17c guest kernel (6.18.44, an unstripped ELF image) contains the symbols of virtio-pmem,
   the pmem block driver, the nvdimm bus, ext4 DAX, `dax_iomap_rw` and `devm_memremap_pages`
   (ZONE_DEVICE). These look built in. Phase 0 confirms they work before anything else (§6).
3. **The rootfs path gap is closed.** The comment at the top of `launcher_firecracker.go` still
   describes a build script that records a staging path for the rootfs and never attaches a
   workspace drive. The current script records the jail-relative paths `/rootfs` and
   `/workspace.img` (`build-snapshot.sh`, the drive `PUT`s). The comment is stale.
4. **The worker might restore a pmem snapshot unchanged.** Restore hardlinks the snapshot's `vmstate`,
   `memfile`, `kernel`, `rootfs` and `agent` into the jail, under the same basenames. Firecracker
   v1.17.0 reopens a pmem backing file by the path recorded in the snapshot. `pmem_overrides` is
   unreleased (#6402). A pmem snapshot whose backing file is recorded as `/rootfs`, with no rootfs
   drive, would therefore restore with no worker change. Every VM would map the same inode, which is
   one host copy. Phase 0 checks this, and checks that the worker's manifest check accepts it.
5. **Charging changes with DAX.** pmem pages are file pages mapped `MAP_SHARED` into Firecracker. The
   kernel charges each one to the cgroup that faults it in first. The worker's lease charge
   (`LeaseBytes`) is `memory.current` less **unmapped** clean cache, so mapped pmem pages stay in the
   charge. The first VM to read a rootfs file is charged for pages every other VM shares, and the
   others are charged nothing for them. The same pages also count against that first VM's
   `memory.max`, so its own limit can evict pages its neighbours use. Pinning the backing file first,
   as the worker does for the memfile, charges them to the pinning process instead. E20 runs an
   unpinned and a pinned arm (§4.2).
6. **The host can evict pmem pages.** A `MAP_SHARED` file mapping is reclaimable unless locked. The
   memfile is locked and the rootfs is not. Under host memory pressure, an unpinned DAX rootfs faults
   back in from disk. The pinned arm removes this.
7. **Security.** Firecracker's pmem guide advises against sharing one backing file across VMs, as
   shared physical pages can be used as a side channel. moca already shares the memfile's clean
   pages across VMs, which is the same class of risk. With `read_only`, Firecracker maps the file
   read-only, so no guest can change the shared pages. A guest write to the device is discarded on
   x86 with a warning, and would stop the VM on aarch64. E20 measures; adopting DAX would need moca's
   security review to accept the shared-page posture explicitly.
8. **An unverified figure.** The handoff gives about 98 GiB for 1,024 resident sessions. E16's notes
   record about 106 GiB. E20 does not depend on either.
9. **A Firecracker fix is pending.** An unreleased fix (#6388) registers pmem memory slots before
   vCPUs and devices are created. Phase 0 checks that snapshot restore with pmem works on v1.17.0.
10. **The worker finds the workspace by device name.** `launcher_firecracker.go` resumes a VM with
    `mount -o rw,noatime /dev/vdb /workspace`. With the rootfs moved off virtio-blk, the workspace
    drive would become `/dev/vda` and that mount would fail. The pmem leaves therefore keep the
    rootfs file attached as a read-only virtio-blk drive that is not the root device. The guest names
    it `/dev/vda` and never mounts it, so the workspace stays `/dev/vdb`. This needs no worker change.
    A shipped design would mount the workspace by label or serial instead.

## 4. Design

### 4.1 Fixtures

Both fixtures use the same image content on every transport. Only the device and the mount change.

| fixture | rootfs | `/workspace` |
|---|---|---|
| `orig` | E17c's rootfs | E17's pycache workspace, with the venv |
| `baked` | E17c's rootfs plus the same venv under `/opt/venv`, read-only | the pycache workspace without its venv; `venv` is a symlink to `/opt/venv`, so `library.json` runs unchanged |

The `baked` rootfs is padded to a multiple of 2 MiB. That way Firecracker adds no anonymous padding
pages, and both transports read the same bytes.

### 4.2 Arms

Each transport has its own snapshot, because the device and boot arguments are fixed at snapshot
time. All snapshots are built at the same moca pin, from the same kernel and agent, with free-page
reporting on.

| arm | rootfs device | guest mount | backing file pinned | role |
|---|---|---|---|---|
| `blk` | virtio-blk, read-only (shipped) | ext4 `ro` | no | baseline |
| `pmem-nodax` | virtio-pmem, read-only | ext4 `ro` without DAX | no | control: the pmem transport without DAX. Its memory should match `blk` |
| `pmem-dax` | virtio-pmem, read-only | ext4 `ro`, `rootflags=dax` | no | DAX as Firecracker ships it |
| `pmem-dax-pin` | as `pmem-dax` | as `pmem-dax` | yes, mlocked by a helper before the worker starts | DAX as moca would ship it, matching the memfile pin |

Each arm runs in two modes, `sbx` (per-`Exec`) and `lease` (shipped lease mode). There is one more
arm, **`lease-pmem-dax-pin-nodrop`**, with `SH_LEASE_CACHE_DROP_S=0`. It asks whether DAX makes the
idle drop unnecessary, and what the drop costs in latency once its memory reason is gone.

`pmem-nodax` against `blk` isolates the transport. `pmem-dax` against `pmem-nodax` isolates DAX.
`pmem-dax-pin` against `pmem-dax` isolates the charge and the eviction effects (§3.2 items 5 and
6).

### 4.3 Host and instrument

The host is the AWS metal rig of E15 to E17 (`<RIG_IP>`), the experimenter's choice on 2026-12-10.
Every change is recorded in the rig manifest with its undo. Swap stays off for all of E20.

E20 reuses E15 to E17's instrument:

- the pycache workload and `library.json`;
- the E17 corpus at N = 128;
- E17's `classprobe.sh` N = 1 class probes;
- relay, worker and token bring-up;
- `sample.sh`;
- E17c's footprint readings at +15 s, +45 s and the idle tail.

The deviations:

1. A patched **copy** of `build-snapshot.sh` in `rig/` builds the pmem snapshots, so moca is not
   changed. The copy's diff against the pinned script is committed (`rig/build-snapshot-pmem.patch`).
   It attaches `PUT /pmem/rootfs` with `path_on_host` `/rootfs`, `root_device` and `read_only`. It
   keeps the rootfs drive, read-only and not root (§3.2 item 10). It appends `root=/dev/pmem0` to the
   boot arguments, and `rootflags=dax` for the DAX snapshots. With the variable unset, or set to
   `blk`, the patched function sends exactly the unpatched calls (`rig/tests/build-pmem.test.sh`).
2. A pin helper (`rig/pin-file`) maps and mlocks a file, the same calls as `PinMemoryFile`. It runs
   in its own cgroup, so the pages are charged to it.
3. The sampler adds resident pages per image file (`fincore` on the rootfs, memfile and workspace
   images) and per-VMA readings for the pmem mapping (`smaps`).
4. The `baked` fixture (§4.1).

## 5. Measurements

- **Per VM.** These come from the VM cgroup and from Firecracker's process:
  - `memory.current`, plus `anon`, `file`, `file_mapped`, `shmem` and `pgmajfault` from
    `memory.stat`;
  - `smaps_rollup` `Rss`, `Pss`, `Private_*` and `Shared_*`;
  - the same fields for the pmem VMA alone;
  - the worker's own charge (`LeaseBytes`), read from its log.
- **Inside the guest**, by a probe command at each reading: `Cached` and `MemFree` from
  `/proc/meminfo`, `pgmajfault`, and the mount options of `/`.
- **Per host**, sampled at 1 Hz during the load:
  - `MemAvailable`, `Cached` and `Mlocked`;
  - `fincore` of each image file;
  - PSI for memory, CPU and I/O;
  - CPU busy time.
- **Phase 0 gate figure (v0.4).** The VM's **own** memory: Firecracker's `Private_Clean` plus
  `Private_Dirty` from `smaps_rollup`, less the same fields of the pmem mapping. It is the memory
  one more VM adds. `smaps` counts a file page as private when only one process maps it, which a
  lone unpinned DAX VM does (§3.2 item 5).
  - In `blk` mode, the guest page cache filled after restore is copy-on-write private memory there.
  - With DAX, the same reads map the rootfs file's shared pages instead.
  - The shared pages are a once-per-host cost. They are the rootfs file's resident bytes, which
    Phase 0 reports beside the gate.

  At N = 1, charging that cost to one VM would overstate DAX's cost. Shared PSS splits it with the
  pin process, so neither is a per-VM figure.
- **Headline memory.** Host memory per VM is `(MemTotal − MemAvailable − baseline) / N` at a
  reading. The baseline is taken with the worker up and no sessions. The fair-share check is the
  sum of Firecracker PSS plus the pinned file's resident size, divided by N. Both are reported,
  together with the worker's charge. Where the charge and PSS disagree, that is §3.2 item 5,
  measured.
- **Readings.** Each is taken at a moment in a VM's life:
  - **peak**: during the command;
  - **+15 s**: idle, before the drop;
  - **+45 s**: idle, after the drop and free-page reporting;
  - **idle tail**: just before the lease ends.

  `sbx` VMs have only the peak reading.
- **Latency.** For each class (`py_short`, `py_import`, `py_grep`, `py_analyze`, `py_test`):
  - first and second command `observed_ms`, p50 and p95;
  - the worker's restore phase (`restore_us`);
  - major faults per command.
- **Correctness.** Each of these is recorded with its cause:
  - a failed or refused call;
  - a Firecracker warning about a discarded pmem write;
  - vsock, clock, filesystem or process checks failing, as in E19 §6.4.

## 6. Phase 0: feasibility, one VM, no moca change

1. **Kernel.** Each snapshot build's verify VM checks its root device: its device number against
   `/sys/block/{vda,pmem0}/dev`, and DAX in `/`'s mount options. It also checks that `/workspace` is
   mounted from `/dev/vdb`. A failed check fails the build. If a pmem leaf cannot be built, report
   which config is missing and stop. A kernel rebuild needs the experimenter's approval.
2. **Snapshot under the worker.** Build `blk`, `pmem-nodax` and `pmem-dax` snapshots of the `baked`
   fixture with the patched build copy. Restore each under the unmodified worker at N = 1. If the
   worker refuses a pmem snapshot (manifest, features or restore), record the error. Then fall back
   to by-hand restores with the jailer for the rest of Phase 0, and list the worker change for the
   experimenter.
3. **One VM per arm.** Run each class twice on a fresh lease. Take the four readings and the guest
   probe.
4. **Write test.** As root in a `pmem-dax` guest, write one block to `/dev/pmem0`. The guest is a
   scratch snapshot's verify VM. The VM must keep running, and the image's sha256 must still match
   its manifest afterwards. Firecracker's console log is in the build's stage directory, which the
   build removes, so the discard warning is not captured.
5. **Two VMs, one file.** Start two `pmem-dax` leases and run `py_import` in each. `fincore` of the
   rootfs must show one copy, and the second VM's PSS share of the pmem VMA must be about half.
   Repeat with `pmem-dax-pin` and show that neither VM's cgroup is charged for the file.

**Gate.** At the `baked` fixture's **+15 s** reading after `py_import`, the saving is
`blk − pmem-dax-pin`, per VM by the PSS-based figure. Stop and report if the saving is under 32 MiB
or under 10% of `blk`. The experimenter sets the final threshold from these numbers before Phase 1.
The `orig` fixture is read once per arm for context. It is not gated.

## 7. Phases 1 and 2

- **Phase 1 (N = 1).** E17's `classprobe.sh` probes of every class, for each arm × mode × fixture
  cell that Phase 0 keeps. The `orig` fixture runs `blk` and `pmem-dax-pin` only. There are 10
  samples per class.
- **Phase 2 (N = 128).** The E17 pycache corpus at N = 128, `baked` fixture. There are six rungs:

  | rung | mode | rootfs arm |
  |---|---|---|
  | 1 | `sbx` | `blk` |
  | 2 | `sbx` | `pmem-dax-pin` |
  | 3 | `lease` | `blk` |
  | 4 | `lease` | `pmem-dax-pin` |
  | 5 | `lease` | `pmem-dax-pin-nodrop` |
  | 6 | `lease` | `pmem-dax`, unpinned |

  The unpinned rung measures the charge skew and eviction at scale. There are no capacity ladders.
  Memory was not the binding limit in E15 and E16, and ladders need the experimenter's approval.

## 8. Criteria (approved 2026-12-10, revised on Phase 0 on 2026-12-10)

The experimenter agreed four changes after Phase 0, before the seal and before any measured run.
They are marked (v0.5).

1. **Memory.** At N = 128, in `lease` mode, at the +15 s reading, host memory per VM with
   `pmem-dax-pin` is at least 25% below `blk`.
   - **Host memory per VM** is the mean of the VMs' own memory at the reading, plus the rootfs
     file's resident bytes and the pin's charge, divided by N (v0.5).
     Deviation D5 (2026-12-11, after the run) counts the shared cost as the larger of the two: the pin's
     charge is the same file pages, so the sum counted the pinned file twice.
   - **Cross-check (v0.5).** At N = 128, the host's measured memory change divided by N must agree
     with that figure within 10%. If it does not, the instrument is suspect, and the report says so
     instead of giving a verdict.

   **1b. Idle memory (v0.5).** The same, at the +45 s reading, after the idle drop: at least 15%
   below `blk`. The idle-tail readings and `sbx`'s peak are reported but not judged.
2. **Latency.** No class's p95, first or second command, is more than 5% slower with `pmem-dax-pin`
   than with `blk`, in either mode, at N = 1 or N = 128. Medians are reported. Restore p95 is no
   more than 5% or 5 ms slower, whichever is larger (v0.5): a restore takes about 55 ms, and 5% of
   it is below any command's noise.
3. **Correctness.** No failure under §5, and the Phase 0 write test passes.

**Controls**, which must hold for 1 and 2 to count:

- `pmem-nodax` memory is within 10% of `blk`, judged on each class's median at each reading in
  Phase 1 (v0.5; Phase 0 had one sample per cell). This shows a saving belongs to DAX and not to
  the transport. If it misses, the report quotes DAX's saving against `pmem-nodax`, the DAX-only
  figure, in place of the saving against `blk`.
- `pmem-dax-pin` and `pmem-dax` give the same host total within 5% when the host has no memory
  pressure, so pinning changes the attribution and not the amount.

**Decision.**

| outcome | meaning |
|---|---|
| 1, 2 and 3 hold | DAX is worth a moca design: a worker pin, a build-script option and a security-review entry |
| 1b also holds and the drop-off rung is as fast or faster | DAX could replace the idle drop, and that goes to the design |
| 1 fails | record the null result; DAX is not needed |

## 9. Relation to E19

- E19 runs on `blk`, and its `params.json` records the rootfs path.
- E20's `lease` readings at +45 s and at the idle tail are E19's reclaim target under DAX. If DAX
  shrinks them, E19's prize shrinks by the same amount. E20's report states this beside E19's
  numbers.
- Both run on the same rig. E19 turns zram on, and `build-snapshot.sh` refuses to build with swap
  on. So E20 builds its snapshots and runs with swap off first. E19 then builds its own snapshot
  before it turns zram on.

## 10. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | Phase 0's kernel check passes with the E17c kernel | the DAX and pmem symbols are present (§3.2 item 2) |
| P2 | the unmodified worker restores a pmem snapshot whose backing file is recorded as `/rootfs` | Restore hardlinks `rootfs` into the jail (§3.2 item 4) |
| P3 | `pmem-nodax` memory is within 10% of `blk` | both keep a guest page cache |
| P4 | `baked`, +15 s after `py_import`: `pmem-dax-pin` saves 100–250 MiB per lease against `blk` | the imported stack's files would otherwise sit in the guest's cache |
| P5 | `baked`, +45 s: the saving is under 20 MiB, so near null | the drop and free-page reporting have already returned the guest cache |
| P6 | `orig`, +15 s: the saving is under 30 MiB | only the interpreter and the standard library come from the rootfs |
| P7 | `sbx` `py_import` first command, `baked`: `pmem-dax-pin` is 5–25% faster at the median, at N = 1 and N = 128 | no virtio-blk requests and no guest copy; the host pages are already resident |
| P8 | `py_short` latency and restore time change by under 5% | small reads; pmem adds one memory slot at restore |
| P9 | `lease-pmem-dax-pin-nodrop` matches `lease-pmem-dax-pin` memory within 10% at +45 s, and is as fast or faster | with DAX, the rootfs part of the drop frees nothing. The workspace's cache still differs |
| P10 | unpinned `pmem-dax` at N = 128 shows a skewed charge: a few VMs' `LeaseBytes` exceed their PSS by over 100 MiB | first-touch charging of shared mapped pages (§3.2 item 5) |
| P11 | no correctness failure; the write test discards the write and the VM keeps running | Firecracker's x86 behaviour |

## 11. Risks

- The first access to each DAX page is a KVM fault. With 4 KiB mappings, a cold `py_import` takes
  thousands of them. P7 could fail on fault cost. The fault count per command is measured.
- The `baked` fixture changes the rootfs hash, and so the snapshot identity. Every arm of a fixture
  uses the same image bytes, and the per-arm hashes are recorded.
- If the worker refuses pmem snapshots, Phases 1 and 2 need a worker change behind an environment
  variable, off by default, on a branch. That goes to the experimenter first.
- The guest kernel needs page structures for the DAX range: about 64 bytes per 4 KiB page, so
  about 1.6% of the rootfs size. They come from guest RAM, as private memory, and the gate figure
  includes them.
