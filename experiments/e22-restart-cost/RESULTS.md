# E22 results: the cost of killing an idle lease

Run 2026-12-15 17:11 to 20:51 UTC on the AWS metal rig (`<RIG_HOST>`), with:
- moca `b17233c8`, Firecracker v1.17.0, host kernel 7.0.0-1017-aws, guest kernel 6.18.44;
- free-page reporting order 4 (boot argument), leaves `e20-b17233c8-baked-blk-o4` and `e20-b17233c8-orig-blk-o4`.

SPEC v0.2.1. Predictions sealed at `2026-12-15T17:11:03Z` (commit `6412602`), after the bring-up smoke and before
the first measured cell. Every number traces to `results/`: `part1/summary.json`, `part3/summary.json`, the part 2
cells' `cycles.json`, and `model-inputs.json`. The model re-run is on rossoctl/moca-experiments#55:
`analysis/tracelab/out/tables/idle_policy_e22*`.

**Verdict.**

| item | result |
|---|---|
| validity | holds: 24 cells, every counted cycle passed the lease check, no failed call, no contamination flag |
| part 2 gate | **trips**: after a 1500 s pause the first command is 155 ms slower than E19's 35 s figure of 715.3 ms (the sealed reference), against a 100 ms bar, so pause policies that hold a VM paused longer than 240 s are dropped |
| decision | **step 3, by a hair**: on the trace-weighted profile at order 4, pausing saves 11.0% of idle memory at equal latency, against a 10% bar |
| predictions | 4 of 6 hold |

The decision is fragile. It passes the memory bar by one point, and it turns to "kill" if a real resume costs 10 ms
more than part 3 measured after a 15 s pause. Part 2 found that a resume after minutes of idle costs about 160 ms
more, on `py_import`, in a cell without a matching control. See Recommendation.

## Part 1: what a restart costs

The first command after 45 s of idle, median of ten cycles. Every `ship-30` cycle's F ran on a new lease (the old
one ended at 31–33 s of idle, `reason=idle`), and every `ship-300` cycle's F on the session's first VM.

| class | kept lease (`ship-300`) | restarted (`ship-30`) | restart cost | second command, difference |
|---|---|---|---|---|
| `py_short` | 14.8 ms | 88.5 ms | 73.7 ms | −0.8 ms |
| `py_import` | 655.8 ms | 782.7 ms | 126.9 ms | +3.9 ms |
| `py_grep` | 315.5 ms | 406.0 ms | 90.4 ms | −1.3 ms |
| `shell_read` | 22.0 ms | 94.4 ms | 72.5 ms | −0.6 ms |
| `read` | 26.2 ms | 93.9 ms | 67.8 ms | −0.8 ms |
| `write` | 56.0 ms | 138.3 ms | 82.2 ms | +0.2 ms |

- **A restart costs a roughly fixed 68–127 ms** on the first command, mostly the new VM's start and lease setup.
  The second command is unaffected.
- **There is no cold restart.** The 1.9 s figure the model's "cold" row used was E19's per-Exec `py_grep` first
  call, an artifact of that cell, not of a restart: a restarted lease's `py_grep` costs 90 ms more, not 1.9 s.

## Part 3: zram at order 4

E19's cycle at 35 s of idle (the pause lasts about 15 s), ten cycles a cell.

| class | lease own memory | zram net | ratio | lease F | zram F with resume | resume cost |
|---|---|---|---|---|---|---|
| `py_short` | 101.5 MiB | 54.0 MiB | 0.53 | 13.9 ms | 22.8 ms | 8.9 ms |
| `py_import` | 106.2 MiB | 42.6 MiB | 0.40 | 652.1 ms | 709.8 ms | 57.7 ms |
| `py_grep` | 100.8 MiB | 46.2 MiB | 0.46 | 311.9 ms | 372.2 ms | 60.3 ms |

Order 4 leaves 16–25 MiB more in a lease than order 0 did in E19, and zram takes most of it: `py_import` nets
42.6 MiB, against 36.7 at order 0.

## Part 2: long pauses

`py_import`, three sessions at once, the VM paused 35 s after its last command and resumed 3 s before the next.

| pause | lease timeout | idle at the next command | first command with resume | second command | swapped |
|---|---|---|---|---|---|
| about 240 s | 300 s | 277.5 s | 870.9–876.3 ms | 474–478 ms | 102–122 MiB |
| about 1500 s | 1800 s | 1537.5 s | 866.8–872.2 ms | 476–481 ms | 99–104 MiB |

- **Long pauses work.** Every call succeeded, and no lease ended while paused.
- **They cost more than a short one.** The first command is about 160 ms slower than after part 3's 15 s pause
  (709.8 ms), and the second about 20 ms slower than usual (456 ms).
- **The cost does not grow with the pause.** 240 s and 1500 s are within 5 ms.
- **What causes it is not known.** The swapped memory is close to part 3's (93 MiB), so it is not more swap. This
  part had no kept lease at the same idle age, and it ran three sessions at once where part 3 ran one. Either the
  long idle or the concurrency could explain it.

## The model re-run

`analysis/tracelab/analysis/idle_policy.py --point long --inputs results/model-inputs.json --max-pause-s 240`:

- **Restart costs** from part 1.
- **Resume costs** from part 3 for the pycache classes. The trace classes take `py_short`'s 8.9 ms (SPEC §7 gives
  no trace-class pause cell; they are single small commands).
- **The paused VM at order 4** holds the rootfs share and 0.464 of its own memory, part 3's mean ratio: 73.8 MiB.
- **Weights:** after a gap of 300 s or more, `shell_read` 51.1%, `read` 10.4%, `write` 8.0%, the rest 30.5% at the
  pycache mean. The weighted resume is 19.2 ms and the weighted restart 80.3 ms.
- **Timeouts** at most 1800 s; pause policies at most 240 s paused (part 2's gate).

Best pause policy against the best kill timeout (every 5 s up to 1800 s; see deviation D1):

| order | profile | latency gain at equal memory | memory gain at equal latency | outcome |
|---|---|---|---|---|
| 4 | trace-weighted | 16.4% | **11.0%** (pause at 120 s, kill at 300 s) | step 3 |
| 4 | `py_short`, `shell_read` | 23% | 17% | step 3 |
| 4 | `py_import` | 4.5% | 4.5% | kill |
| 4 | `py_grep` | −3.3% | 0% | kill |
| 0 | trace-weighted | 15.6% | 8.5% | kill |

**How fragile it is.** Adding to every resume cost, order 4, trace-weighted:

| extra resume cost | latency gain | memory gain | outcome |
|---|---|---|---|
| 0 | 16.4% | 11.0% | step 3 |
| +10 ms | 9.5% | 7.9% | kill |
| +20 ms | 2.6% | 2.2% | kill |
| +30 ms | −2.5% | 0% | kill |

At the winning policy the saving is small in absolute terms: about 7 MiB of idle memory per active session, against
a kill timeout with the same latency.

## Predictions

| id | claim, short | measured | verdict |
|---|---|---|---|
| P1 | `py_import` restart 60–200 ms | 126.9 ms | holds |
| P2 | `shell_read` and `read` restarts 20–120 ms each | 72.5 and 67.8 ms | holds |
| P3 | `py_grep` restart at least 300 ms | 90.4 ms | falsified: there is no cold restart |
| P4 | a 1500 s pause resumes, F within 30 ms of the 240 s pause's | resumes; 869.9 against 874.1 ms | holds |
| P5 | order-4 `py_import` net ratio 0.35–0.50 | 0.401 | holds |
| P6 | the decision is kill | step 3, by one point | falsified |

## Deviations

- **D1: the decision's kill grid.** SPEC §7 compares each pause policy with "the best kill policy". The model's table
  grid of timeouts (30, 45, 60, 90, 120, 180, 300 s and up) has gaps, and a gap reads as a gain the pause policy does
  not have against a timeout in between. On that grid the result read 23.3% and 18.4%. The decision uses every
  timeout from 30 to 1800 s in 5 s steps. That is the rule as sealed, implemented faithfully; the criteria and
  thresholds are unchanged. Found after the run, before this report.
- **D2: resume cost for the trace classes.** No cell paused a trace-class lease. They take `py_short`'s measured
  resume, as stated before the run.

## Caveats

- **The resume cost after a long idle** is the input the decision turns on, and it is measured only on `py_import`,
  without a kept-lease control at the same idle age, in a three-session cell.
- **N = 1** for parts 1 and 3. Density under load is step 3's question.
- **One rig, one corpus,** as in E19 to E21. The trace classes run on E15's `more_itertools` workspace.
- **No lease+processes.** Killing such a lease ends its processes; pausing keeps them.

## Recommendation

**The sealed answer stands: step 3.** The protocol's decision rule returns step 3, and this report does not
overturn it. But do not build step 3's trace replay on it yet: it passes by one point on one criterion, the gain is
about 7 MiB per active session, and part 2 points the other way. E23 (rossoctl/moca-experiments#59) is the cheap
measurement that decides whether to act on the sealed row:

- **The resume cost against idle age, with controls.** At 60, 120 and 277 s of idle, a paused lease and a kept lease
  at the same age, on `shell_read` and `py_import`, one session at a time. That separates the long idle from the
  concurrency in part 2, and gives the model the resume cost at the ages its winning policy pauses for. About
  2 hours of rig time.
- **If the resume cost after a few minutes of idle stays near part 3's 9 ms for small commands,** step 3 is worth
  its cost, with pause at 120 s and kill at 300 s as the policy to replay.
- **If it is 10 ms or more above it,** the answer is kill. A timeout from the frontier is then all there is to tune,
  and reporting order 4 is the bigger lever: it halves idle memory against today's order 9.
