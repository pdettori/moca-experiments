# Idle lease policy on the TraceLab sessions: keep, pause into zram, or kill

**Follow-up, 2026-12-16.** E22 (`experiments/e22-restart-cost`) measured the inputs this model guessed: a restart costs
a roughly fixed 68–127 ms, with no cold restart, and order-4 zram nets 0.40–0.53. E23 (`experiments/e23-resume-age`)
measured the resume cost against idle age: 6–8 ms for `shell_read` at every age. With those inputs the decision
(`out/tables/idle_policy_e23_decision.md`) is pause at 120 s and kill at 300 s, saving 11.0% of idle memory at equal
latency at order 4, one point above the 10% bar. The text below is this model's first, pre-measurement reading.

A model, not a measurement: it prices the idle gaps of the traced sessions with costs E19, E20, E21 and E22 measured.
The script is `analysis/idle_policy.py`; its tables are `out/tables/idle_policy*.md`. Run it with the corpora from
release `data-v2` in `data/corpora/` (see README).

**Question.** When a lease VM goes idle, is it better to pause it and reclaim its memory into zram, or to kill it
when its idle timeout expires and start a new VM for the next command?

**Answer, from the model.** On these traces pausing gains little. It helps only where a restart costs far more than
a resume. On proxy restart costs the wins are modest (below). E22 measured the restart cost: on measured inputs at
order 4 the trace-weighted decision is step 3 by one point — 16.4% latency or 11.0% memory — and a resume that costs
10 ms more turns it back to kill (see E22). E23 then measured the resume cost against idle age: with it the decision
is still step 3 by one point, 14.4% latency or 11.0% memory (see E23).

- **Against today's timeout (kill at 300 s), at the same memory,** the best pause policy cuts the added latency
  by 14% for short commands and 39% for a command that would pay a cold 1.9 s restart. For `py_import`, and for
  `py_grep` with a warm restart, no pause policy does as well as kill at 300 s.
- **At the same latency,** pausing saves 4% of idle memory for short commands and 13% for the cold-restart case.
- **The bigger levers are elsewhere.** Lowering the reporting order from 9 to 4 halves the idle memory per session
  (126 to 67 MiB) at no latency cost. The kill timeout itself moves memory by tens of percent.

## Inputs

- **Sessions.** The `long` replay corpus: 4,147 TraceLab sessions (Claude Code and Codex), 534,133 commands, gaps
  capped at H = 7200 s. Every gap after a command is priced; the trailing idle after the last command lasts until
  the policy destroys the VM.
- **Idle memory per VM** at N = 128, own memory plus its share of the rootfs file (E21 phase 2): the +15 s reading
  before the guest's 30 s page-cache drop, the +45 s reading after it.

  | order | before the drop | after the drop | paused into zram |
  |---|---|---|---|
  | 9, the kernel's default | 440 MiB | 343 MiB | – |
  | 4, the default since rossoctl/moca#1322 | 318 MiB | 141 MiB | 76 MiB |
  | 0, the opt-in | 290 MiB | 98 MiB | 55 MiB |

  A paused VM keeps the rootfs share (16 MiB) and nets 0.48 of the rest (E19's median ratio at 35 s). At order 4
  that ratio was an assumption here; E22's part 3 then measured it (0.40–0.53).
- **Penalties on the next command,** against a lease kept running at the same idle age (E19 medians, order 0):

  | profile | resume after a pause | restart after a kill |
  |---|---|---|
  | `py_short` | 7 ms | 50 ms |
  | `py_import` | 54 ms | 85 ms |
  | `py_grep`, warm restart | 41 ms | 43 ms |
  | `py_grep`, cold restart | 41 ms | 1913 ms |

  The resume is measured. The restart is read from E19's per-Exec cells, a fresh VM per command. For `py_grep` it
  is a range: per-Exec's first call after an idle took 2.2 s and its second 0.36 s.

## Results

What follows a gap: 85% of gaps are under 30 s, 3.9% reach today's 300 s timeout, 1.0% exceed 30 minutes. The
command after a long gap is most often a `shell_read` (`find`, `grep`, `cat`): 38% after 30 s, 51% after 300 s.

Policies at order 4, per active session (`out/tables/idle_policy.md` has all of them, at orders 9, 4 and 0):

| policy | idle MiB per session | resumes per 1k commands | restarts per 1k commands | added ms per command, `py_short` / `py_import` / `py_grep` cold |
|---|---|---|---|---|
| kill at 300 s, order 9: today | 126.3 | 0 | 38.4 | 1.9 / 3.3 / 73.4 |
| kill at 300 s | 67.0 | 0 | 38.4 | 1.9 / 3.3 / 73.4 |
| kill at 120 s | 49.3 | 0 | 68.3 | 3.4 / 5.8 / 130.8 |
| kill at 1800 s | 125.4 | 0 | 9.8 | 0.5 / 0.8 / 18.8 |
| pause at 35 s, kill at 600 s | 62.5 | 112.2 | 21.7 | 1.9 / 7.9 / 46.1 |
| pause at 300 s, kill at 7200 s | 159.4 | 38.4 | 0 | 0.3 / 2.1 / 1.6 |
| per-Exec | 0 | – | 992.2 | 50.3 / 185.5 / 2065.2 |

Against kill at 300 s, order 4 (`out/tables/idle_policy_vs_kill300.md`; the frontier over the whole grid of
timeouts is `idle_policy_frontier.md`):

| profile | best pause at ≤ 67.0 MiB | best pause at ≤ kill 300 s's latency |
|---|---|---|
| `py_short` | 1.64 against 1.90 ms (pause at 60 s, kill at 600 s) | 64.1 MiB (pause at 120 s, kill at 450 s) |
| `py_import` | 4.59 against 3.25 ms: worse | 72.2 MiB: more |
| `py_grep`, warm restart | 2.85 against 1.64 ms: worse | 72.2 MiB: more |
| `py_grep`, cold restart | 44.6 against 73.4 ms (pause at 60 s, kill at 600 s) | 58.0 MiB (pause at 35 s, kill at 450 s) |

Order 0 gives the same ranking at lower memory. So does the `default` corpus (gaps capped at 1800 s); its absolute
memory per session is higher because the cap shortens the sessions.

## E22: the model on measured inputs

E22 (`experiments/e22-restart-cost`) measured the costs the tables above proxy, and the model re-runs on them:
`python3 analysis/idle_policy.py --inputs <path>/model-inputs.json --max-pause-s 240` writes the
`idle_policy_*_e22` tables.

- **Inputs** (E22's `results/model-inputs.json`, on rossoctl/moca-experiments#57). Resume 9.0 / 57.7 / 60.3 ms and
  restart 73.7 / 126.9 / 90.4 ms for `py_short` / `py_import` / `py_grep`; the trace classes take `py_short`'s
  resume (no trace-class pause cell); the order-4 paused VM is 73.8 MiB. The weights after gaps of 300 s or more are
  `shell_read` 51.1%, `read` 10.4%, `write` 8.0%, the other 30.5% at the pycache mean: a weighted resume of 19.2 ms
  and restart of 80.3 ms.
- **Part 2's gate.** A resume after a 1500 s pause was 155 ms slower than E19's 35 s figure, over the 100 ms bar, so
  pause policies that hold a VM paused longer than 240 s are dropped from the comparison (`--max-pause-s 240`).
- **Decision.** Order 4, trace-weighted: pausing at 120 s and killing at 300 s gains 16.4% latency at equal memory
  and 11.0% memory at equal latency; 11.0% clears the 10% memory bar, so the rule returns step 3
  (`out/tables/idle_policy_e22_decision.md`). At order 0 the trace-weighted row is 15.6% / 8.5%, kill.
- **It is fragile.** Adding to every resume cost, order 4 trace-weighted:

  | extra resume cost | latency gain | memory gain | outcome |
  |---|---|---|---|
  | 0 | 16.4% | 11.0% | step 3 |
  | +10 ms | 9.5% | 7.9% | kill |
  | +20 ms | 2.6% | 2.2% | kill |
  | +30 ms | −2.5% | 0% | kill |

  The absolute saving is about 7 MiB per active session, and the long-idle resume was measured on `py_import` in a
  cell without a kept-lease control at the same age. E23 measured it with that control (next section).

## E23: the resume cost against idle age

E23 (`experiments/e23-resume-age`, rossoctl/moca-experiments#59 and #61) measured the resume cost at the idle ages the
winning policy pauses for, against a kept lease at the same age, one session at a time:

| class | idle age | resume cost |
|---|---|---|
| `shell_read` | 60 s | 6.9 ms |
| `shell_read` | 120 s | 7.6 ms |
| `shell_read` | 277 s | 6.4 ms |
| `py_import` | 277 s | 77.4 ms (19.7 ms above E22 part 3's 57.7 ms after a 15 s pause) |

`python3 analysis/idle_policy.py --inputs <E22>/model-inputs.json --resume-by-age <E23>/resume-by-age.json
--max-pause-s 240` prices each resumed gap at its age: the trace classes at `shell_read`'s cost, linear between ages
and flat outside; the pycache classes at E22 part 3's cost plus the 19.7 ms, scaled linearly from 35 s to 277 s. It
writes the `idle_policy_*_e23` tables; `idle_policy_e23_decision.json` records both inputs and the curve.

- **Decision.** Order 4, trace-weighted: pause at 120 s and kill at 300 s gains 14.4% latency at equal memory and
  11.0% memory at equal latency: step 3, by one point, as with E22's inputs. At order 0: 13.5% / 8.5%, kill.
- **Why it did not move.** The trace classes resume for less than E22 assumed (6–8 against 9 ms) and the pycache
  classes for more after a long idle; the two cancel on the memory criterion.
- **What E22's part 2 saw** (about 160 ms more after minutes of idle) was mostly its three concurrent sessions: one
  session at a time, the 277 s `py_import` resume costs 20 ms more than after 15 s, not 160.
- **E23's prediction P5, "kill", failed;** 4 of its 5 predictions hold (`experiments/e23-resume-age/RESULTS.md`).

## Why

A pause trades a restart for a resume on every gap between the pause and the kill, and holds a paused VM for that
time. It pays when a restart costs much more than a resume. For `py_import` the two are close (85 against 54 ms),
so killing earlier buys the same latency for less memory. For a command that would read cold files on a fresh VM,
the restart is about 50 times dearer than a resume, and a paused VM is worth holding.

## Limits

- **The Results tables use proxy restart costs.** A new lease after a kill pays a restore, the lease start and the
  workspace mount; E19's per-Exec cells skip the lease start. E22's part 1 measured the restart on a real lease
  (68–127 ms, the trace classes included), and the E22 section re-prices on those inputs.
- **Penalties are N = 1 medians on E17's pycache workload**, mapped onto three profiles. The traced commands are
  not those commands; the profiles bracket them.
- **Long pauses are tested up to minutes.** E22's part 2 resumed cells after 240 and 1500 s, and E23 measured the
  resume against a kept lease up to 277 s of idle, one session at a time. Not measured: pauses of hours, the guest's
  timers and clock jumps beyond the 1500 s cell, and resumes of the trace classes other than `shell_read`.
- **No load.** zram's CPU (a reclaim of 0.2–0.3 s per pause, 2–6 pauses per session-hour here), many paused VMs,
  and admission are not modelled.
- **Means only.** The added latency is a mean per command. It falls on the commands after long gaps, the first a
  returning user runs.
- **lease+processes is out of scope.** Killing its VM ends its processes; pausing keeps them. That is a
  functional difference the model does not price.
- **Memory per active session** is idle memory averaged over each session's span; busy time is the same under
  every lease policy and is left out.
- **DAX is not modelled.** It shortens the first command after idle for a kept or resumed lease (E19); its effect
  on a restart is not measured.
