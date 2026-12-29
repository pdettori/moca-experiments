# Raw experiment data

The per-run raw traces behind E15 and E16 (call logs, worker logs, CPU samples, per-session
logs) are about 1.4 GB uncompressed and are **not stored in git**. Everything needed to read
the results is in git: the `record.json`, `params.json`, `summary.json` and `RESULTS` files,
the sealed `predictions*.json`, and the analysis code. The raw traces are only needed to
re-derive those summaries from scratch.

They are published as release assets of this repository, one archive per experiment arm.
E17's raw rung traces are published as `data-v3` (E17a), `data-v5` (E17b) and `data-v6` (E17c), below; E20's as `data-v9` (superseding `data-v8`); E21's as `data-v10`; E19's as `data-v11`; E22's as `data-v12`; E23's as `data-v13`; E24's as `data-v14`. E17's derived results are in git under
`experiments/e17-lease/results/`.
The `data-v1` and `data-v2` archives were built before the 2026-11 experiments/ reorganization,
so their members still use the old paths (`e15/results/...`, `e16/results/...`). The fetch
scripts map them to the current layout, shown in the **Extracts under** column.

| Archive                                        | Files | Size   | Extracts under                                   | sha256                                                             |
| ---------------------------------------------- | ----- | ------ | ------------------------------------------------ | ------------------------------------------------------------------ |
| `moca-experiments-e15-metal-raw.tar.gz`        | 569   | 119 MB | `experiments/e15-session-density/results/metal/` | `99cfe2d0692600d264ea52d8c5e24c7bfdd4147b01dc02207bd50bb7f7b7dacb` |
| `moca-experiments-e16-resident-inf-raw.tar.gz` | 150   | 212 MB | `experiments/e16-low-duty/results/resident-inf/` | `01719466c3716608e9db65a2dff068dc7c9f6965ebbd336ab825283eae7eb311` |
| `moca-experiments-e16-sbx-raw.tar.gz`          | 65    | 170 MB | `experiments/e16-low-duty/results/sbx/`          | `3fc449e171882cf1eabd43c0006226387b4c91ad3938c812f410c5dc2a35df81` |

Release: `data-v1`. The file lists inside each archive are in `data/*.files`.

### E17 rung traces (`data-v3`)

The E17a pycache rungs, pulled from the rig's `/srv/e15/runs/pycache` tree (2026-11-13). One
archive; `calls.jsonl`, `samples.jsonl` and `worker.log` are gzipped as in the E16 archives. The
rung directories keep the rig's layout (`<arm>/<rung>/`), and the committed `params.json` files
under `results/e17a/` and `results/calibration/` reference these runs by their rig paths.
`worker.raw.log` (the same log pre-normalization), `driver.log` and `relay.before-restart.log`
(empty stubs) are not included. Superseded rungs (`_v03-*`, `_cap30k-*`, `_untuned-*`,
`.prev-*`) are included: the committed calibration notes keep their records.

| Archive                                   | Files | Size   | Extracts under                               | sha256                                                             |
| ----------------------------------------- | ----- | ------ | -------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e17-pycache-raw.tar.gz` | 879   | 5.5 MB | `experiments/e17-lease/results/raw/pycache/` | `773b8391594b3c6bd63d7cd887422a7988c9aeea5b6c47da13face7b8da36329` |

Example: `python3 experiments/e17-lease/analysis/latency_report.py experiments/e17-lease/results/raw/pycache/*/N128 --out /tmp/latency`
regenerates the committed `results/e17a/n128/latency.json` inputs from the raw rungs.

The E17 pycache corpora (`corpus.jsonl` for `pycache` and `pycache-low`, the bytes the sealed
predictions ran against, sha256 in `results/bringup/artifacts`) are in the `baseline` archive
under `experiments/e17-lease/results/raw/corpora/`.

### Baseline and auxiliary rungs (`data-v4`)

The raw halves of the rungs whose small files were committed but whose raw files were not: the
E15 metal and E16 lowduty calibration seeds and probes, the N8 calibration and control rungs,
E15's initial smoke rungs, the superseded `_aborted-*` rungs named in the committed ladder
records, the per-class `probe-corpora` inputs, the E16 ladder-assembly working dirs, and the
E15 rig manifest. Baseline-slot rungs extract beside their committed `record.json` under
`results/metal/baseline/` and `results/calibration/`; everything with no git slot extracts under
the git-ignored `results/raw/` roots. 103 MB uncompressed.

| Archive                                | Files | Size   | Extracts under                       | sha256                                                             |
| -------------------------------------- | ----- | ------ | ------------------------------------ | ------------------------------------------------------------------ |
| `moca-experiments-baseline-raw.tar.gz` | 1101  | 6.6 MB | repo root (members carry full paths) | `cb878d9d4eca74189b2efc44413b586bb69813980b16f7ceb32f3923db6c223e` |

`data-v4` supersedes a `baseline` asset briefly published on `data-v3` (2026-11-13, under an
hour) whose raw-root member paths were wrong: every file under a `results/raw/` root was wrapped
in an extra directory named after the file itself. The slot paths (baseline/, calibration/) were
correct on both.

### E17b rung traces (`data-v5`)

Every E17b rung, pulled from the rig on 2026-11-20 (moca `c3adf490`). The rig's
`/srv/e15/runs/<point>/<arm>/<rung>/` tree extracts under `raw/e17b/runs/`, so the
`/srv/e15/runs/...` paths in the committed `results/e17b/` summaries map one to one. Beside it:

- `climb-20261118/`: the squeeze memory.high climb check rungs;
- `smoke256-20261117/`: the 256 MiB guest smoke rungs (ruling E17B-R45);
- `stages/` and `chain-logs/`: the chain's per-stage `.start`/`.log`/`.done`/`.latency` files and
  its `verdict.json`, and the chain and sequencer logs;
- `rig/`: the sequencer scripts and the rig change manifest (`e17-manifest.md`).

`calls.jsonl`, `samples.jsonl` and `worker.log` are gzipped as in `data-v3`. `worker.raw.log` (the
same log pre-normalization) is not included; `driver.log` and `relay.before-restart.log` are, as they
are not empty stubs here. Superseded rungs (`.prev-*`) are included. 90 MB uncompressed.

| Archive                            | Files | Size  | Extracts under                                                       | sha256                                                             |
| ---------------------------------- | ----- | ----- | -------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e17b-raw.tar.gz` | 3424  | 26 MB | `experiments/e17-lease/results/raw/e17b/` (members carry full paths) | `c594c171edc54cf6382ac1c222eddac35566eac551c7654651d1eb797bcf7cba` |

The file list is `data/e17b.files`. Example: `python3 experiments/e17-lease/analysis/verdict.py
experiments/e17-lease/results/raw/e17b/runs --moca-commit c3adf4909df48aa9d167d366ee95278b3aff87ff
--out /tmp/verdict.json` regenerates the committed `results/e17b/verdict.json` criteria (all five
identical, paths aside).

### E17c rung traces (`data-v6`)

Every E17c rung, pulled from the rig on 2026-11-23 (moca `e5ae5151`, spec §13): the rig's `/srv/e15/runs/` tree
(E17c's only; E17b's were moved aside before the run) extracts under `raw/e17c/runs/`. Beside it:

- `stages/` and `chain-logs/`: `chain-e17c.sh`'s per-stage files and its `verdict.json`, and its logs;
- `rig/`: the rig change manifest (`e17-manifest.md`).

The squeeze climb's rig-error rung `squeeze/ship-300/N56` (deviation E17C-D1) is included and is not a counted rung.
The gate rungs (`N1-g<k>` for pycache-low, `N1-g256-s<scale>` for 256 MiB) are included with their gate files.
`calls.jsonl`, `samples.jsonl` and `worker.log` are gzipped and `worker.raw.log` is not included, as in `data-v5`.
57 MB uncompressed.

| Archive                            | Files | Size  | Extracts under                                                       | sha256                                                             |
| ---------------------------------- | ----- | ----- | -------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e17c-raw.tar.gz` | 2159  | 17 MB | `experiments/e17-lease/results/raw/e17c/` (members carry full paths) | `ac540c22f1064adc3d133dd98bd69f36ac9fcc348f35820486101f94ec9dda3c` |

The file list is `data/e17c.files`. Example: `python3 experiments/e17-lease/analysis/verdict_e17c.py
experiments/e17-lease/results/raw/e17c/runs --moca-commit e5ae5151bbedf47764c0c8e804146c6b1e830fff --out
/tmp/verdict.json` regenerates the criteria of `results/e17c/verdict.json` (all four identical, paths aside).

### E17d rung traces (`data-v7`)

Every E17d rung, pulled from the host on 2026-12-02 (moca `a9a11a22`, spec §14, deviation E17D-D1:
the run is on the deployment's metal host, not the AWS rig): the runs/`<point>`/`<arm>`/`<rung>` tree for
`pycache-l2` (the calibration, the four seal seeds per arm at N = 1 — `N1-l11` to `N1-l14` — the three
N = 128 rungs, and the N = 128 memory check) and `squeeze-l2` (baselines; `ship-300` to N = 56 and
`ship-300-l2` to N = 48, both `reclaim_rate`). Beside it:

- `e17d/`: `chain-e17d.sh`'s per-stage files (`<stage>.done`, `<stage>.latency/`) and its
  `verdict.json`, and its stage logs.

The files are plain: `calls.jsonl`, `samples.jsonl` and `worker.log` are not gzipped (unlike `data-v5`
and `data-v6`), so the analysis runs on the extracted tree as-is. 443 MB uncompressed.

| Archive                            | Files | Size  | Extracts under                                                       | sha256                                                             |
| ---------------------------------- | ----- | ----- | -------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e17d-raw.tar.gz` | 2713  | 29 MB | `experiments/e17-lease/results/raw/e17d/` (members carry full paths) | `e671b38144663bc32336ae4ef36f63ad40c2d56065c55d8c7baea6a9ed8c4c82` |

The file list is `data/e17d.files`. Example: `python3 experiments/e17-lease/analysis/verdict_e17d.py
experiments/e17-lease/results/raw/e17d/runs --moca-commit a9a11a228b6f5ba0200ca3ecdf66feb771adba47
--predictions experiments/e17-lease/predictions-e17d.json --out /tmp/verdict.json` reproduces
`e17d/verdict.json` (all four criteria identical, 0 missing).

### E20 rung traces (`data-v9`)

Every E20 run, pulled from the AWS metal rig on 2026-12-11 (moca `b17233c8`,
`experiments/e20-pmem-dax-rootfs`). It holds Phase 0's 46 cells, Phase 1's 44 cells and the deviation D4 rerun,
and Phase 2's six N = 128 rungs. **Raw files only**: no `readings.json`, `pair.json`, `gate.json` or `summary.md`.
The derived records are in git under `experiments/e20-pmem-dax-rootfs/results/`, and the steps below rebuild
them. Under `experiments/e20-pmem-dax-rootfs/results/raw/`:

- `runs/<rootfs>/<point>/<arm>/<rung>/`: every rung directory, as `rung.sh` wrote it under the rig's
  `runs-e20/`. Superseded attempts are kept: `.prev-*` rung directories, and the D4 cell as
  `phase1/.../py_test.superseded-d4`. `worker.raw.log` is not included, as in `data-v3` to `data-v6`.
- `phase0/`, `phase1/`, `phase2/`: the per-cell and per-rung directories the phase scripts wrote. Each has:
  - `vm_sampler.py`'s `samples.jsonl` (per VM and host, 1 s in Phases 0 and 1, 5 s in Phase 2);
  - the copied `calls.jsonl`, `params.json` and `worker.log`;
  - the rootfs drop record.

  The phase corpora are beside them.
- `logs/run/`: the phase, chain and setup logs. `logs/build/`: the snapshot and rootfs build logs, the
  verify VMs' device checks (`e20-verify-*.txt`), the write test and the snapshot manifests.
- `rig/`: the E20 rig change manifest (`e20-manifest.md`) and the two rootfs trees' content hashes.

The files are plain, as in `data-v7`. Uncompressed, the members total 417.6 MB (417,631,858 bytes).

| Archive                           | Files | Size  | Extracts under                                                                 | sha256                                                             |
| --------------------------------- | ----- | ----- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| `moca-experiments-e20-raw.tar.gz` | 1826  | 31 MB | `experiments/e20-pmem-dax-rootfs/results/raw/` (members carry full paths)      | `c1bd309fd540a155ddd99fa504848ae1c86c9dd89aae7e30ad4702e123cb21eb` |

The file list is `data/e20.files`. To rebuild the derived records, run the analysis in
`experiments/e20-pmem-dax-rootfs/analysis/` from `results/raw/`:

1. **Phase 1.** In `phase1/`, run `phase0_readings.py readings --calls C --samples S --arm A` on each cell
   except `*.superseded-d4`. Add `--exec-log worker.log` for `sbx` cells and `--worker-log worker.log` for
   lease cells, as `rig/phase1.sh` does. Then run `phase1_summary.py . --json p1.json`. The result equals the
   committed `results/phase1/summary.json`.
2. **Phase 2.** Run `phase2.py` on each `phase2/<rung>`, writing `metrics-<k>.json`. The results equal the
   committed `results/phase2/metrics-*.json`.
3. **Verdict.** Run `verdict.py --p1 p1.json --p2 <metrics dir>`. The result equals the committed
   `results/phase2/verdict.json`.
4. **Phase 0.** Run `phase0_readings.py readings` with no log flag, then `phase0_readings.py gate`. The gate
   equals the committed `results/phase0/gate.json`. Every session's own-memory readings and latencies equal
   the committed cells, which were written by an earlier version (`89c9190`) and lack only the fields later
   versions add.

This was verified on 2026-12-11 with the analysis at PR #44's `4bb06b7`.

**`data-v8` is superseded** (published 2026-12-11, about 45 minutes before `data-v9`). It also shipped derived
`readings.json` files, and its 23 per-Exec Phase 1 copies had been made without `--exec-log`, so they disagree
with the report. For example, `phase1/baked/blk/sbx/py_import`'s peak own memory read 2.7 MiB, a standby VM,
where the committed cell has 92.1 MiB. Its asset is kept unchanged, with sha256
`f99e0ef5b204a217498dc4b9029fe383c4ecd1884b7537373c08d8cc60a69f2d`. Use `data-v9`.

### E21 rung traces (`data-v10`)

Every E21 run, pulled from the AWS metal rig on 2026-12-12 (moca `b17233c8`, `experiments/e21-fpr-order`). It
holds Phase 0's 9 cells, Phase 1's 21 cells and Phase 2's five N = 128 rungs. **Raw files only**, as `data-v9`.
Under `experiments/e21-fpr-order/results/raw/`:

- `runs/<rootfs>[-o<N>]/<point>/<arm>/<rung>/`: every E21 rung directory, as `rung.sh` wrote it under the rig's
  `runs-e20/`. The default-order rungs are under `blk/`, selected by their E21 tags (`e21p0`, `e21p1`,
  `e21p2`). The order 4 and order 0 rungs are under `blk-o4/` and `blk-o0/`. `worker.raw.log` is not included.
- `phase0/`, `phase1/`, `phase2/`: the per-cell and per-rung directories the phase scripts wrote. Each has:
  - `vm_sampler.py`'s `samples.jsonl` (per VM and host, with Firecracker `cpu_ticks` and the host's THP split
    counters; 1 s in Phases 0 and 1, 5 s in Phase 2);
  - the copied `calls.jsonl`, `params.json` and `worker.log`;
  - the rootfs drop record;
  - in Phase 2, `host-samples.jsonl`, the rung's E15 sampler, which carries `host_cpu_busy_pct`.

  The phase corpora are beside them.
- `logs/run/`: the phase and chain logs. `logs/build/`: the two new leaves' build logs and manifests, and the
  verify VMs' reporting-order checks for order 4, order 0, and the default from a scratch build.
- `rig/`: the E21 rig change manifest (`e21-manifest.md`).

The files are plain. Uncompressed, the members total 358.4 MB (358,352,473 bytes).

| Archive                           | Files | Size  | Extracts under                                                          | sha256                                                             |
| --------------------------------- | ----- | ----- | ----------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e21-raw.tar.gz` | 700   | 27 MB | `experiments/e21-fpr-order/results/raw/` (members carry full paths)     | `17ec0b521c1bb09601521bf6ef256e5c35daa3a8e7e6224cdcef2f621efc4d43` |

The file list is `data/e21.files`. To rebuild the derived records, run from `results/raw/`. E20's analysis is
`experiments/e20-pmem-dax-rootfs/analysis/`; E21's is `experiments/e21-fpr-order/analysis/`.

1. **Phase 1.** In `phase1/`, run E20's `phase0_readings.py readings --calls C --samples S --arm A` on each cell.
   Add `--exec-log worker.log` for `sbx` cells and `--worker-log worker.log` for lease cells. Then
   `phase1_summary.load('.')` gives the committed `results/phase1/summary.json`, keyed `fixture/order/mode/class`.
2. **Phase 2.** Run E21's `metrics.py` on each `phase2/<rung>`, writing `metrics-<k>.json`. The results equal the
   committed `results/phase2/metrics-*.json`.
3. **Verdict.** Run E21's `verdict.py --p1 phase1 --p2 <metrics dir> --e20-rung3
   experiments/e20-pmem-dax-rootfs/results/phase2/metrics-3.json`. The result equals the committed
   `results/phase2/verdict.json`.
4. **Phase 0.** In `phase0/`, run `phase0_readings.py readings ... --worker-log worker.log` on each cell, then
   `phase0_readings.py gate --blk o-def/py_import/readings.json --dax o-0/py_import/readings.json --reading
   plus45`. The results equal the committed cells and `results/phase0/gate.json`.

This was verified on 2026-12-12 with the analysis on main (#47). The committed records are in #48.

### E19 rung traces (`data-v11`)

Every E19 run, pulled from the AWS metal rig on 2026-12-14 (moca `b17233c8`, `experiments/e19-pause-reclaim`). It
holds Stage A's 36 cells, the gate's 4 cells and the 3 smoke cells. **Raw files only**, as `data-v9` and `data-v10`.
Under `experiments/e19-pause-reclaim/results/raw/`:

- `runs/<rootfs>-o0/pycache-baked/<mode>/N1-e19-*/`: every E19 rung directory, as `rung.sh` wrote it under the
  rig's `runs-e20/`. The block-rootfs rungs are under `blk-o0/` and the pinned DAX rungs under `pmem-dax-pin-o0/`.
  `worker.raw.log` is not included.
- `stage-a/`, `gate/`, `smoke-1/`, `smoke/`: the per-cell directories `stage-a.sh` wrote, as `<arm>/t<T>/<class>/`.
  Each has:
  - `vm_sampler.py`'s `samples.jsonl` (1 s, per VM and host, with each VM's swap counters, zram's `mm_stat` and
    memory pressure);
  - the pauser's `pauser.jsonl`: every pause, reclaim and resume, with its timings;
  - the copied `calls.jsonl`, `params.json` and `worker.log`, the rung's `rung.log`, and the rootfs drop record.

  `stage-a/` and `gate/` also hold the seeded `order.json`. The smoke cells were the pauser's shakedown before the
  gate (`results/GATE.md`); `smoke-1/` ran the first pauser, before the fixes the gate report lists.
- `corpora/`: the stage corpora, `s<sessions>/t<T>/<class>/`.
- `logs/run/`: the stage and smoke logs, and the swap guard's log. `logs/build/`: the new leaf
  `e20-b17233c8-baked-dax-o0`'s build log, with its verify VM's DAX and reporting-order checks, and its manifest.
- `rig/`: the E19 rig change manifest (`e19-manifest.md`), with the rig's hostname replaced by `<RIG_HOST>`.

The files are plain. Uncompressed, the members total 126.3 MB (126,266,514 bytes).

| Archive                           | Files | Size   | Extracts under                                                          | sha256                                                             |
| --------------------------------- | ----- | ------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e19-raw.tar.gz` | 890   | 5.6 MB | `experiments/e19-pause-reclaim/results/raw/` (members carry full paths) | `9e2961a3242bdc11cd17613ea3ff7b21526f8cdd87eb703bcdd155a33e18424b` |

The file list is `data/e19.files`. To rebuild the derived records, run from `results/raw/` with E19's analysis,
`experiments/e19-pause-reclaim/analysis/` (it imports E20's `phase0_readings.py`):

1. **Cells.** In each `stage-a/<arm>/t<T>/<class>/` and `gate/<arm>/t<T>/<class>/`, run
   `stage_a.py cycles --dir . --arm <arm> --t <T> > cycles.json`. The results equal the committed
   `results/stage-a/` and `results/gate/` cells.
2. **Summaries.** `stage_a.py summary stage-a` and `stage_a.py summary gate` equal the committed
   `results/stage-a/summary.json` and `results/gate/summary.json`.
3. **Verdicts.** `verdict.py criteria stage-a` equals `results/stage-a/verdict.json`, and `verdict.py gate gate`
   equals `results/gate/gate.json`.

This was verified on 2026-12-14 with the analysis in #51, which holds the committed records.

### E22 rung traces (`data-v12`)

Every E22 run, pulled from the AWS metal rig on 2026-12-16 (moca `b17233c8`, `experiments/e22-restart-cost`). It
holds part 1's 12 cells, part 3's 6, part 2's 2 and the 3 smoke cells. **Raw files only**, as `data-v9` to
`data-v11`. Under `experiments/e22-restart-cost/results/raw/`:

- `runs/blk-o4/<point>/<mode>/N<n>-e22-*/`: every E22 rung directory, as `rung.sh` wrote it under the rig's
  `runs-e20/`, at points `pycache-baked` and `default`, arms `ship-30`, `ship-300` and `ship-1800`.
  `worker.raw.log` is not included.
- `part1/<arm>/<class>/`, `part3/<arm>/t35/<class>/`, `part2/<arm>/`, `smoke/`: the per-cell directories `e22.sh`
  wrote. Each has `vm_sampler.py`'s `samples.jsonl`, the copied `calls.jsonl`, `params.json` and `worker.log`, the
  rung's `rung.log` and the rootfs drop record. Parts 2 and 3 and the zram smoke also have the pauser's
  `pauser.jsonl`.
- `corpora/`: the part corpora.
- `logs/run/`: the measured chain's script and log, the smoke logs, and the swap guard's log (its rows cover E19's
  and E22's runs). `logs/build/`: the new leaf `e20-b17233c8-orig-blk-o4`'s build log, with its verify VM's
  reporting-order check, and its manifest.
- `rig/`: the E22 rig change manifest (`e22-manifest.md`), with the rig's hostname replaced by `<RIG_HOST>`.

The files are plain. Uncompressed, the members total 60.7 MB (60,661,740 bytes).

| Archive                           | Files | Size   | Extracts under                                                          | sha256                                                             |
| --------------------------------- | ----- | ------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e22-raw.tar.gz` | 482   | 2.5 MB | `experiments/e22-restart-cost/results/raw/` (members carry full paths)  | `6b6d8aca6d1a50180b28634f5cdfcc2ae42fade8a4f5b6e8897636ac72b850f7` |

The file list is `data/e22.files`. To rebuild the derived records, run from `results/raw/` with E22's analysis
(`experiments/e22-restart-cost/analysis/`) and E19's (`experiments/e19-pause-reclaim/analysis/`, which imports
E20's `phase0_readings.py`):

1. **Part 1.** In each `part1/<arm>/<class>/`, run E22's `restart.py cycles --dir . --arm <arm> > cycles.json`. Then
   `restart.py summary part1` equals the committed `results/part1/summary.json`.
2. **Part 3.** In each `part3/<arm>/t35/<class>/`, run E19's `stage_a.py cycles --dir . --arm <arm> --t 35 >
   cycles.json`. Then `stage_a.py summary part3` equals `results/part3/summary.json`.
3. **Part 2.** In each `part2/<arm>/`, run `stage_a.py cycles --dir . --arm lease-zram --t 35`. The result equals
   that cell's committed `cycles.json`.
4. **Model inputs.** With the two summaries written to `part1/` and `part3/`, E22's `inputs.py .` equals
   `results/model-inputs.json`.

This was verified on 2026-12-16 with the analysis in #57, which holds the committed records.

### E23 rung traces (`data-v13`)

Every E23 run, pulled from the AWS metal rig on 2026-12-16 (moca `b17233c8`, `experiments/e23-resume-age`): its 8
cells and 2 smoke cells. **Raw files only**, as `data-v9` to `data-v12`. Under
`experiments/e23-resume-age/results/raw/`:

- `runs/blk-o4/<point>/ship-300/N1-e23-*/`: every E23 rung directory, as `rung.sh` wrote it under the rig's
  `runs-e20/`, at points `pycache-baked` and `default`. `worker.raw.log` is not included.
- `cells/<arm>/<class>/a<age>/`, `smoke/`: the per-cell directories `e23.sh` wrote. Each has `vm_sampler.py`'s
  `samples.jsonl`, the pauser's `pauser.jsonl`, the copied `calls.jsonl`, `params.json` and `worker.log`, the rung's
  `rung.log` and the rootfs drop record. `cells/` also holds the seeded `order.json`.
- `corpora/`: the cell corpora. `logs/run/`: the measured chain's script and log, and the smoke log.
- `rig/`: the E23 rig change manifest (`e23-manifest.md`), with the rig's hostname replaced by `<RIG_HOST>`.

The files are plain. Uncompressed, the members total 32.0 MB (31,974,349 bytes).

| Archive                           | Files | Size   | Extracts under                                                          | sha256                                                             |
| --------------------------------- | ----- | ------ | ----------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e23-raw.tar.gz` | 216   | 1.1 MB | `experiments/e23-resume-age/results/raw/` (members carry full paths)    | `293a579f488311748f1aee3d3b09c0f1a43591a40818857e3521498d9355fb46` |

The file list is `data/e23.files`. To rebuild the derived records, run from `results/raw/` with E23's analysis
(`experiments/e23-resume-age/analysis/`; it imports E22's `restart.py` and E19's `stage_a.py`):

1. **Cells.** In each `cells/<arm>/<class>/a<age>/`, run `resume.py cycles --dir . --arm <arm> > cycles.json`. The
   results equal the committed cells.
2. **Summary.** `resume.py summary cells` equals the committed `results/cells/summary.json`.
3. **Model input.** With the summary written to `cells/summary.json`, `inputs.py .` equals
   `results/resume-by-age.json`.

This was verified on 2026-12-16 with E23's analysis, which the results PR holds.

### E24 rung traces (`data-v14`)

Every E24 run, pulled from the AWS metal rig on 2026-12-28 (moca `55236bf1`, `experiments/e24-density-model`): cells
A, A′, B and C, their calibrations, the §9 turbo-off check and the information runs. **Raw files only**, as `data-v9`
to `data-v13`. Under `experiments/e24-density-model/results/raw/`:

- `runs/<point>/<arm>/<rung>/`: every E24 rung directory, 405 of them, as `rung.sh` wrote it under the rig's
  `/srv/e15/runs/`. The points are `default` (cells A and B), `lowduty` (cell C) and `pin2700` (cell A′). The arms are
  `e24-resident`, `e24-sbx`, `e24-lease` and `control`. The directories hold:
  - the N = 1 calibration seeds and class probes, with the probe corpora (`probe-corpora/`);
  - the smoke and banner rungs;
  - the ladders, their seeds and repeats;
  - the grace re-runs (`-g300`, `-g900`), and the 8 symlinks that name the counted re-run;
  - superseded attempts (`.prev-*`, and `.ap-stopped-*` from the stopped first A′ run);
  - the information rungs (`-info`), the §9 rungs (`-noturbo`), the power test's (`-pwr`) and the control rungs.

  Each rung has its `calls.jsonl`, `samples.jsonl`, `sessions.jsonl`, `driver-cpu.jsonl` and the driver's log. Nearly
  all have `worker.log`, `worker.env` (the worker's settings: paths, limits and loopback addresses, no key material),
  the relay's log, `params.json` and `record.json`. Where the chain judged the rung, it has the judge's
  `e24-verdict.json`. Most also have `perf.jsonl`. Lease and resident rungs have `lease-tail.jsonl`, and resident
  rungs `resets.jsonl`. `worker.raw.log` (the same log pre-normalization) is not included, as in `data-v3`.
- `chain/`: the rig's `/srv/e15/e24`. It holds the per-cell `seeds.json` files and the per-call ladder directories
  (`<cell>-<arm>/`), the stage `.done` files and logs, and the acknowledged-none files. It also holds the binaries'
  hashes, the §9 and information logs, and the library measurements (`library/shipped`, `library/pin2700`). The power
  test's turbostat samples and rung logs are in `pwr/`, and the stopped first A′ run's files in `ap-stopped-*`.
- `e24-manifest.md`: the E24 rig change manifest, with the data volume's id replaced by `<EBS-VOLUME>`.

The files are plain. Uncompressed, the members total 7.1 GB (7,110,919,718 bytes).

| Archive                           | Files | Size   | Extracts under                                                            | sha256                                                             |
| --------------------------------- | ----- | ------ | ------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-e24-raw.tar.gz` | 6832  | 667 MB | `experiments/e24-density-model/results/raw/` (members carry full paths)   | `a192ab16099fdb4a1fabc09b6d35602aaf5bbd571cc71f7690f40f7c8dd80da2` |

The file list is `data/e24.files`: 6,824 files and the 8 symlinks. To rebuild the derived records, run from
`results/raw/` with E24's analysis, `experiments/e24-density-model/analysis/`:

1. **Verdicts.** Run `judge.py runs/<point>/<arm>/<rung> <arm>` on a ladder rung (`--guard-only` on the N = 1 seeds
   and class probes). It rewrites the rung's `e24-verdict.json`, which then equals the committed
   `results/runs/<point>/<arm>/<rung>/e24-verdict.json`.
2. **Report.** `results.py runs /tmp/out` reads `chain/` beside `runs/` and writes `RESULTS.md`, `vm-age/` and the
   figures. It takes about 7 hours. Its parts can be run alone. `results_tables.robust_rung` on a cell's `seeds.json`
   rungs gives that cell's robustness rows. `results_tables.freq_slowdown` and `results.freq_info` give the §9 rows.
3. **Power test.** `experiments/e24-density-model/results/chain/pwr/pwr_an.py` prints the report's power-test table.
   First point its rig paths at `runs/` and `chain/pwr/`.

This was verified on 2026-12-29 with the analysis at `cfc9378` (#64), without running `results.py` in full. All 66
counted and §9 rungs re-judge to their committed verdicts: every seed of cells A, A′, B and C, and both `-noturbo`
rungs. Cell C's robustness rows and summary rows equal `RESULTS.md`, and so do the §9 rows and the turbo-off clock.
The power test's table equals the report's. Its two `-pwr` rungs have no committed verdict.

### Analysis inputs (`data-v2`)

The tracelab analysis (`analysis/tracelab/`) also needs the E15 AWS preliminary results and the
replay corpora. They are not in git either; they are release `data-v2`:

| Archive                                    | Size  | Extracts under                        | sha256                                                             |
| ------------------------------------------ | ----- | ------------------------------------- | ------------------------------------------------------------------ |
| `moca-experiments-tracelab-aws.tar.gz`     | 11 MB | `analysis/tracelab/data/results/aws/` | `d07f2dac5801b84c2e346f9562bdf922227da087bb39d4b5e7dde519ef29f821` |
| `moca-experiments-tracelab-corpora.tar.gz` | 42 MB | `analysis/tracelab/data/corpora/`     | `5a9ab88b51a2493f73680edaa8a05fad8bb941c34bb1ea805db8eee649a5e5a7` |

`analysis/tracelab/scripts/fetch_results.sh` downloads `data-v1` and `data-v2`, verifies every
checksum, and unpacks them into `analysis/tracelab/data/`. That is the supported way to reproduce
the analysis; `data/fetch-data.sh` covers the per-experiment archives only.

## Fetch

```bash
data/fetch-data.sh            # all archives
data/fetch-data.sh e16-sbx    # one archive (e15-metal, e16-resident-inf, e16-sbx, e17-pycache, baseline, e17b, e17c, e17d, e20, e21, e19, e22, e23, e24)
```

The script downloads from the release, verifies the sha256 against this table, and extracts
at the repo root. It refuses to extract an archive whose checksum does not match.

## What the raw files are

| File                                | Content                                                    |
| ----------------------------------- | ---------------------------------------------------------- |
| `calls.jsonl`, `calls.jsonl.gz`     | one row per replayed command: start, end, latency, outcome |
| `sessions.jsonl`                    | per-session summary written by the driver                  |
| `samples.jsonl`, `samples.jsonl.gz` | periodic host and VM resource samples                      |
| `driver-cpu.jsonl`                  | driver process CPU samples                                 |
| `worker.log`, `worker.log.gz`       | worker log for the run                                     |

Only `data-v7` to `data-v14` ship the files plain (`samples.jsonl`, `worker.log`, no `.gz`); every earlier archive gzips them.

Files with the same names under `experiments/e15-session-density/results/calibration/` and `experiments/e16-low-duty/results/calibration/`,
`experiments/e16-low-duty/results/control/` are small and stay in git.

## Changing an archive

Release assets can be replaced, so the checksum in this table is the source of truth. Never
replace an asset without publishing a new tag (`data-v3`) and updating this table.
