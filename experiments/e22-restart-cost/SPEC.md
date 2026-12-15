# E22: the cost of killing an idle lease

Version: 0.2.1, 2026-12-15. **Approved** by the experimenter on 2026-12-15, with `PLAN.md`, the §7 criteria, the
§7 class weighting and the §9 fallback as proposed. No measured cell until `predictions.json` is sealed with the
experimenter.
- 0.2.1, 2026-12-15, before any rig time: §4.3's short pause is about 240 s, not 270 s. E19's cycle primes with
  `py_analyze` (about 16 s), so with a 270 s pause F would come after the `ship-300` lease's 300 s idle timeout and
  meet a new lease. The long pause stays about 1500 s under `ship-1800`. Part 2's three concurrent sessions are all
  samples: the analysis's warm-up exclusion does not apply to them.
Version: 0.1, 2026-12-15 (draft).

## 1. Question

When an idle lease VM is killed at its idle timeout, what does the next command pay? And is pausing the VM into zram
instead worth it on real sessions?

The idle-policy model on the TraceLab sessions (`analysis/tracelab/IDLE-POLICY.md`, rossoctl/moca-experiments#55)
answers the second question as a function of the first:
- **When a restart costs little more than a resume, killing wins.** A shorter timeout buys the same latency for
  less memory.
- **When a restart costs far more than a resume, pausing wins.** At the memory of today's 300 s timeout, the best
  pause policy cuts the added latency by 39% when a restart pays a cold 1.9 s.

The model reads the restart cost from E19's per-Exec cells, a fresh VM per command, not from a real lease killed and
restarted. For `py_grep` that reading ranges from 43 ms to 1.9 s. The commands that follow long gaps in the traces
are mostly `shell_read`, `read` and `write` (69% after a 300 s gap), and no experiment ran them on a restarted lease.
E22 measures that, and the two other inputs the model assumed.

## 2. What E22 measures

1. **The restart cost.** The next command's time after the lease was killed at its idle timeout, against the same
   command on a lease kept running, at the same idle age. On E17's pycache classes and on the trace classes.
2. **Long pauses.** Whether a paused lease resumes correctly, and how fast its next command runs, after a pause of
   minutes, up to the lease idle ceiling.
3. **zram at order 4.** A paused lease's net memory at reporting order 4, the default rossoctl/moca#1322 proposes.
   The model assumed order 0's ratio.

Then it re-runs the model with these inputs (§7).

## 3. What the code says (moca `b17233c8`, the rig's pin)

- **A lease ends at its idle timeout.** The lease sweep ends a lease whose idle exceeds its timeout and destroys its
  VM (`lease.go`, `sweepLeasesLocked`). The next `Exec` for that workspace key starts a new lease: a standby VM, the
  lease start (agent hardening, the cache-drop timer), and the workspace mount on resume (`launcher_firecracker.go`).
  That is the restart E22 times.
- **The idle timeout is the owner's, capped by the worker.** Each `Exec` carries the owner's idle timeout, and the
  worker caps it at `SH_LEASE_IDLE_CEILING_S`; the banner prints the default and the ceiling, `lease_idle=5m0s/30m0s`.
  The harness's `ship-30`, `ship-120` and `ship-300` arms differ only in the timeout the driver sends
  (`rung.sh`, `--idle-timeout-s`; E17b). A `ship-1800` arm sends 1800 s, at the ceiling. A paused lease is still a
  lease: the sweep ends it at its idle timeout, paused or not.
- **The pauser and the swap guard are E19's** (`experiments/e19-pause-reclaim/rig/`), with v0.3.3's anonymous-only
  reclaim.

## 4. Design

### 4.1 Hosts and fixtures

- **Host.** The AWS metal rig, as in E19 to E21. E19's host setup (zram, the swap guard, the slices) for part 3 only.
- **Order 4 everywhere.** It is the default rossoctl/moca#1322 proposes. The pycache cells run leaf
  `e20-b17233c8-baked-blk-o4` (E21's). The trace-class cells need a new leaf `e20-b17233c8-orig-blk-o4`, built
  from E20's orig tree with `snapshot-e20.sh --fixture orig --dev blk --fpr-order 4`.
- **Points.** `pycache-baked` for `py_short`, `py_import` and `py_grep`. E15's `default` point for `shell_read`,
  `read` and `write`, which replays E15's library on its `more_itertools` workspace.

### 4.2 Part 1: restart cost

A cycle is one session:

| call | class | sent at | role |
|---|---|---|---|
| 0 | `c` | – | prime |
| 1 | `c` | right after call 0 | prime: the class's files are warm |
| 2 | `c` | 45 s of idle after call 1 | **F**, after the idle |
| 3 | `c` | right after F | **S** |

`c` is one of the six classes. Each cell is one N = 1 rung of eleven sessions; the first sent is the warm-up.

| arm | lease idle timeout | what F meets |
|---|---|---|
| `ship-300` | 300 s | the lease kept running, after its 30 s drop |
| `ship-30` | 30 s | a new lease: the old one ended at 30 s of idle |

**Restart cost** = median F of `ship-30` less median F of `ship-300`, per class. A `ship-30` cycle counts only if
the worker log shows F on a new lease (a second `lease start` for the session), and a `ship-300` cycle only if F ran
on the session's first VM.

### 4.3 Part 2: long pauses

E19's cycle (prime `c`, then `py_analyze`, then F after the idle, then S), on `py_import`, with the pauser pausing
the VM 35 s after call 1 and resuming it 3 s before F. Two pause lengths:

| pause | lease idle timeout | rung |
|---|---|---|
| about 240 s | 300 s (`ship-300`) | N = 3: three sessions at once |
| 1500 s | 1800 s (a new `ship-1800` arm) | N = 3 |

Each rung is one sample set of three. The check is that F, S and the closing call succeed, and F's time with the
resume, against E19's 35 s figure.

### 4.4 Part 3: zram at order 4

E19 Stage A's `lease` and `lease-zram` cells at T = 35 s, on `py_short`, `py_import` and `py_grep`, on leaf
`baked-blk-o4`: six cells of eleven sessions. The net ratio is `lease-zram` net over `lease` own, before F.

## 5. Measurements

E19's: the driver's calls, the worker log, `vm_sampler.py` at 1 Hz (with swap and zram fields), the pauser's log.
Part 1 adds, per cycle, the lease starts seen in the worker log and the `exec` line's `vm=` for F.

## 6. Phases

1. **Bring-up**, about 45 minutes: build `orig-blk-o4`; add the `ship-1800` arm; check the `default` point runs
   under E20's profile with `E20_FPR_ORDER=4`; one smoke session per part.
2. **Part 1**, 12 cells, about 2 hours. No host changes.
3. **Host setup** (E19's `host-setup.sh up`), then **Part 3**, 6 cells, about 80 minutes, then **Part 2**, about
   40 minutes. Then `host-setup.sh down`.
4. **Model re-run** (§7) and report.

About 5 hours of rig time.

## 7. Criteria (to confirm before the seal)

**Validity.** Every counted cycle meets §4.2's lease check. No failed call. No contamination flag in parts 2 and 3.
A cell with more than 10% of its cycles excluded is reported and not used.

**The decision,** from the model re-run with E22's inputs:
- **Restart cost** per trace class from part 1, and the order-4 paused figure from part 3.
- **Class weights** are the trace mix after a long gap (`idle_policy_next_class.md`, gaps of 300 s or more):
  `shell_read`, `read` and `write` at their shares, the rest at the mean of the three pycache classes.
- **Lease timeout** at most 1800 s, the ceiling that ships.

| outcome | meaning |
|---|---|
| a pause policy beats the best kill policy by at least 20% on added latency at equal idle memory, or by 10% on memory at equal latency | step 3: replay the traces under load with that policy |
| otherwise | kill, with a timeout from the model's frontier; E19 stays closed |

Part 2 gates the pause side. If a 1500 s pause fails or its F is more than 100 ms slower than E19's 35 s figure,
pause policies longer than 240 s are dropped from the model.

## 8. Draft predictions (sealed as `predictions.json` only with the experimenter)

| id | prediction | basis |
|---|---|---|
| P1 | `py_import`'s restart cost is 60–200 ms | E19's per-Exec F less lease F was 85 ms; a lease start adds a little |
| P2 | `shell_read`'s and `read`'s restart costs are each 20–120 ms | small files on a small workspace; the host cache is warm |
| P3 | `py_grep`'s restart cost is at least 300 ms | `grep -rc` over the venv reads it into a cold guest cache |
| P4 | a 1500 s pause resumes, and its F is within 30 ms of the 240 s pause's | a paused VM's state does not age; only its clock jumps |
| P5 | at order 4, `py_import`'s net ratio is 0.35–0.50 | the extra memory order 4 leaves unreported is freed pages, which compress well |
| P6 | the decision is "kill" | the trace classes restart cheaply, so the model's warm-restart rows apply |

## 9. Risks

- **The `default` point under E20's profile** has not been run (E20 and E21 ran pycache points). The bring-up checks
  it; if it cannot run, part 1 measures the pycache classes only and the trace classes stay a proxy.
- **The warm-up and the drop.** At 45 s of idle the kept lease has dropped its cache, as in E19's 35 s cells. A
  restart's new VM starts with an empty guest cache. Both are the real cases.
- **A long pause and the guest clock.** The guest's clock jumps on resume. Its 30 s drop timer may fire at once; the
  agent's time-sensitive paths are not tested beyond F and S succeeding.
