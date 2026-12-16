# E23: what a resume costs against idle age

Version: 0.2, 2026-12-16. **Approved** by the experimenter on 2026-12-16 (review of #59), with `PLAN.md`, the §2.3
cells, the §4 criteria and the model change as proposed. No measured cell until `predictions.json` is sealed with the
experimenter.
Version: 0.1, 2026-12-16 (draft).

## 1. Question

After a lease has been idle for a few minutes, how much slower is its next command if the VM was paused into zram,
against the same lease kept running, at the same idle age?

E22 (`experiments/e22-restart-cost/RESULTS.md`) leaves its decision on this one input:
- **The decision passed by one point.** On the traces' command mix at reporting order 4, the best pause policy
  (pause at 120 s, kill at 300 s) saves 11.0% of idle memory at equal latency, against a 10% bar.
- **It turns to "kill" if a resume costs 10 ms more** than E22's part 3 measured after a 15 s pause.
- **Part 2 found about 160 ms more** after a 240 s or a 1500 s pause, on `py_import`. That cell had no kept lease at
  the same idle age, and ran three sessions at once where part 3 ran one. Either could explain it.

E23 measures the resume cost at the idle ages the winning policy pauses for, with a kept-lease control at each age,
one session at a time. Then it re-runs E22's decision with that cost.

## 2. Design

### 2.1 Host and fixtures

As E22: the AWS metal rig, order 4, leaves `e20-b17233c8-baked-blk-o4` and `e20-b17233c8-orig-blk-o4`, E19's host
setup (zram, the swap guard, the slices) for every cell, E22's harness (`E20=1 E22=1`).

### 2.2 The cycle

E22 part 1's four calls (`c` twice, F after the idle, then S), one session at a time (N = 1). The pauser pauses the
VM 35 s after call 1 ends and resumes it 3 s before F, reclaiming anonymous memory only (E19 v0.3.3).

| arm | what F meets |
|---|---|
| `kept` | the lease kept running at that idle age (the pauser runs and does nothing) |
| `paused` | the lease paused into zram from 35 s until 3 s before F |

**Resume cost at an age** = median F of `paused` (with the resume) less median F of `kept`, at the same class and
idle age.

### 2.3 Cells

| class | point | idle ages at F | arms | sessions |
|---|---|---|---|---|
| `shell_read` | `default` | 60, 120, 277 s | kept, paused | 6 |
| `py_import` | `pycache-baked` | 277 s | kept, paused | 6 |

Each cell is one rung under `ship-300`; the first session sent is the warm-up, so a cell gives five samples. The
277 s age is E22 part 2's, inside the 300 s lease timeout. `shell_read` is the most common command after a long gap
(51% after 300 s); `py_import` repeats part 2's cell without its concurrency.

About 3 hours of rig time, in a seeded cell order.

## 3. Measurements

E22's: the driver's calls, the worker log, `vm_sampler.py` at 1 Hz with its swap and zram fields, the pauser's log.

## 4. Criteria (to confirm before the seal)

**Validity.** Every counted cycle's F ran on the session's first VM (one `lease start`), the pauser's resume came
before F, no failed call, no contamination flag. A cell with more than one of its five samples excluded is reported
and not used.

**The decision.** E22's model and rule (SPEC §7 of E22, its deviation D1's 5 s kill grid, pauses of at most 240 s),
with one change: a resume's cost depends on the gap.
- For `shell_read` it is E23's resume cost at the measured age, linear between ages, and flat outside them. It
  stands in for every trace class.
- For the pycache classes it is E22 part 3's cost plus the difference between E23's `py_import` cost at 277 s and
  part 3's, scaled linearly from 35 s to 277 s.

| outcome | meaning |
|---|---|
| the trace-weighted profile at order 4 still passes E22's rule | step 3: replay the traces under load with that policy |
| otherwise | kill, with a timeout from the model's frontier; E19 and pausing stay closed |

## 5. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | `shell_read`'s resume cost at 60 s is under 20 ms | E22 part 3: `py_short` resumed at 9 ms after a 15 s pause |
| P2 | `shell_read`'s resume cost at 277 s is under 30 ms | a paused guest does not age; only its clock jumps |
| P3 | `py_import`'s resume cost at 277 s, one session at a time, is under 100 ms | part 2's 160 ms came partly from its three concurrent sessions |
| P4 | the kept lease's F at 277 s is within 10% of its F at 60 s, for `shell_read` | the guest's 30 s drop has run by 60 s; nothing else frees its cache |
| P5 | the decision is kill | the measured resume cost will be at least 10 ms above part 3's somewhere in the pause window |

## 6. Risks

- **Five samples a cell.** E22's spreads were narrow (p95 within 5% of the median in most cells). If a cell's spread
  is wide, its result is reported with that caveat.
- **Order effects.** A kept and a paused cell run on different VMs at different times; the seeded order mixes them.
