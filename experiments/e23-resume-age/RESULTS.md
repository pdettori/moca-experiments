# E23 results: what a resume costs against idle age

Run 2026-12-16 03:29 to 05:58 UTC on the AWS metal rig (`<RIG_HOST>`), with moca `b17233c8`, Firecracker v1.17.0,
guest kernel 6.18.44, reporting order 4, E19's host setup (zram, the swap guard), one session at a time.

SPEC v0.2. Predictions sealed at `2026-12-16T03:29:00Z` (commit `fe3bca1` on the working branch, in main through #59's squash
`df98902`; `predictions.json` is byte-identical and unchanged since), after the bring-up smoke and before the
first measured cell. Every number traces to `results/cells/summary.json`, the cells' `cycles.json`, and
`results/resume-by-age.json`. The model re-run is on rossoctl/moca-experiments#55:
`analysis/tracelab/out/tables/idle_policy_e23*`.

**Verdict.**

| item | result |
|---|---|
| validity | holds: 8 cells, 5 of 5 samples each, no failed call, no fault, no contamination flag |
| decision | **step 3**: on the trace-weighted profile at order 4, pause at 120 s and kill at 300 s saves 11.0% of idle memory at equal latency, against a 10% bar |
| predictions | 4 of 5 hold; P5 ("kill") fails |

The margin is still one point, as in E22. What E23 settled is the doubt E22 left: a resume does not get dearer with
idle for the commands that dominate the traces.

## The resume cost against idle age

Median of five samples a cell, the first command after the idle; the paused figure includes the resume.

| class | idle age | kept lease | paused lease | resume cost |
|---|---|---|---|---|
| `shell_read` | 60 s | 21.2 ms | 28.1 ms | 6.9 ms |
| `shell_read` | 120 s | 21.2 ms | 28.8 ms | 7.6 ms |
| `shell_read` | 277 s | 21.6 ms | 28.0 ms | 6.4 ms |
| `py_import` | 277 s | 658.7 ms | 736.0 ms | 77.4 ms |

- **`shell_read` resumes for 6–8 ms at every age.** E22 assumed 8.9 ms for the trace classes, from `py_short` after a
  15 s pause.
- **`py_import` costs 20 ms more after 277 s** than E22's part 3 measured after a 15 s pause (57.7 ms).
- **E22 part 2's slowdown was mostly its concurrency.** One session at a time, a paused `py_import` lease at 277 s
  runs its first command in 736 ms; part 2's three-at-once cells took about 870 ms.
- **A kept lease does not slow with idle.** `shell_read` is 21.2 ms at 60 s and 21.6 ms at 277 s; `py_import` 658.7 ms
  at 277 s against 652.1 ms at 35 s in E22.
- **The second command is unaffected:** within 1 ms for `shell_read`, 5.5 ms faster for `py_import`.

## The model re-run

E22's inputs (`experiments/e22-restart-cost/results/model-inputs.json`), its rule (5 s kill grid, pauses of at most
240 s), and the resume cost by gap (SPEC §4): `shell_read`'s cost at the measured ages, linear between and flat
outside, for every trace class; the pycache classes at E22 part 3's cost plus 19.7 ms (E23's `py_import` at 277 s
less part 3's) scaled linearly from 35 s to 277 s.

| order | profile | latency gain at equal memory | memory gain at equal latency | outcome |
|---|---|---|---|---|
| 4 | trace-weighted | 14.4% | **11.0%** (pause at 120 s, kill at 300 s) | step 3 |
| 4 | `shell_read`, `read`, `write` | 25–27% | 17–17.5% | step 3 |
| 4 | `py_short` | 13.2% | 9.8% | kill |
| 4 | `py_import` | 0.8% | 1.3% | kill |
| 4 | `py_grep` | −3.3% | 0% | kill |
| 0 | trace-weighted | 13.5% | 8.5% | kill |

Against E22's figures (16.4% and 11.0% at order 4), the trace classes' cheaper resume and the pycache classes' dearer
one cancel on the memory criterion and lower the latency gain.

## Predictions

| id | claim, short | measured | verdict |
|---|---|---|---|
| P1 | `shell_read` resume at 60 s under 20 ms | 6.9 ms | holds |
| P2 | `shell_read` resume at 277 s under 30 ms | 6.4 ms | holds |
| P3 | `py_import` resume at 277 s, one session, under 100 ms | 77.4 ms | holds |
| P4 | kept `shell_read` F at 277 s within 10% of at 60 s | 21.6 against 21.2 ms (2%) | holds |
| P5 | the decision is kill | step 3, by one point | falsified |

No deviation from the sealed text.

## Caveats

- **Five samples a cell.** Spreads were narrow; every cell's samples agreed within a few ms for `shell_read`.
- **The trace classes' resume is measured on `shell_read` only,** and stands in for `read` and `write`, as SPEC §4
  says.
- **N = 1.** Part 2 of E22 showed that concurrency raises the cost of a resume; step 3 measures under load.
- **The gain is small in absolute terms:** about 7 MiB of idle memory per active session at order 4, against a kill
  timeout with the same latency.

## Recommendation

As sealed, the next step is step 3: replay the TraceLab sessions under load with pause at 120 s and kill at 300 s,
against kill at the frontier timeout of equal latency, at order 4.

Whether that is worth building is the experimenter's call. The case for it is now sound: the input E22 doubted holds
up, and the trace classes resume for about a tenth of what a restart costs. The case against is the size of the
prize: 11% of idle memory, about 7 MiB per active session, one point above the bar, with E22 showing that concurrency
makes resumes dearer. Step 3 needs a SPEC, the pauser working on many VMs at once, and a seal: about two days of
build and a day of rig time.
