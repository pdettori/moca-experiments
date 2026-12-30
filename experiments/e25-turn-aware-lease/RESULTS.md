# E25 results: turn-aware lease timeouts on the TraceLab sessions

Run 2026-12-29 under [SPEC.md](SPEC.md) 1.1 with `run.sh` on a laptop, about 15 minutes; two runs into fresh scratch
directories gave identical `results/`. Every number here is in `results/`: `score-main.json`, `verdict*.json`,
`repro.json`, `corpus-report-h7200.json` and `db-checks.txt` are committed; the per-variant `score-<variant>.json`/
`.txt` files regenerate with `run.sh`, and `results/SHA256SUMS` checks them (`shasum -a 256 -c SHA256SUMS`).
`manifest.json` holds the input hashes and the script hashes, which identify the code that ran (its `git_head` is
the commit E25 branched from). Unless a row says otherwise: the full corpus (4,147 sessions, 50 users: 43 on Claude Code,
26 on Codex), rule B, H = 7200 s, E22's restart costs, the per-user cap by weights, one lease per MCP session (a
session and its subagents). *Post hoc* rows are not part of §8's rule. Corrections made after two internal reviews
are listed in SPEC §10, each with its kind and reason.

## Summary

- **The default stays 300 s under §8's rule,** with the loop sessions in or left out. The rule keeps the status quo
  rather than confirming it: with the loops in, 300 s sits on a cliff made by timers set just under 300 s; without
  them, the budget picks 180 s, which the bootstrap, rule A and H do not agree on.
- **Hints save about 5 to 11% of idle memory at the same number of cold starts** (*post hoc*). On the model closest
  to the worker, `after_turn` 30 s and 60 s at idle 300 s change it by −5.7% [95%: −15.0, −1.3] and −10.5%
  [−16.0, −2.8]: both intervals exclude zero, and both reach down to savings far below E22's 10% bar.
- **Decision 3, as pre-registered:** the best hint setting within the budget saves 10.9% (6.7 MiB per session), but
  its bootstrap lower bound is 0.6% under rules B and A: fragile, by about a point.
- **Hints move cold starts** out of turns and onto the user's replies.

## The default (SPEC §8's rule)

| Criterion | Scheduled prompts in their own class (`verdict.json`) | Loop sessions left out (`verdict-noloop.json`) |
|---|---|---|
| 1. Least memory within 2 wakes/h and 100 ms per user gap | fixed 270 s: 59.1 MiB, 1.90 wakes/h, 42 ms | fixed 180 s: 53.2 MiB, 1.87 wakes/h, 51 ms |
| 2. At least 2 min | yes | yes |
| 3. At least 10% less than 300 s | **no: 3.6%** | yes: 14.9% |
| 4. Bootstrap picks it in 80% | **no: 12%** (300 s 37%, 210 s 16%) | **no: 40%** (150 s 33%, 210 s 18%) |
| 4. Rule A and H = 1800 s pick it or a neighbour | **no:** 240 s; **600 s** | **no:** 150 s; **600 s** |
| Default | 300 s | 300 s |

- **With the loops in,** 84 sessions (mostly two users) re-prompt on a `ScheduleWakeup` or `CronCreate` timer, most
  just under 300 s, so 300 s catches each prompt warm and 270 s misses it: of the 0.42 wakes per session-hour that
  270 s adds, 0.33 are in scheduled gaps.
- **With the loops out,** there is no cliff (270 s: 1.53 wakes/h, 300 s: 1.42) and the budget picks 180 s, but the
  pick is unstable: the bootstrap splits 40/33/18% between 180, 150 and 210 s, rule A picks 150 s, and at
  H = 1800 s every timeout wakes more (300 s: 2.20 wakes/h, over the budget), so the pick moves to 600 s. The budget
  is anchored to today's rate at H = 7200 s, which is why H moves it.
- **Users disagree:** their own best fixed timeouts within the budget range from 30 s to 10 min, with no single value
  best for most (`per_user`: 120 s and 180 s for 8 users each, 150 s for 7, 600 s for 6, 300 s for 2). The five
  heaviest users hold 53% of the sessions.
- **Transfer** (decision 8): Claude's pick costs Codex's users 30.9% more memory than their own (120 s), interval
  [−4.0, 39.7] (4% of resamples pick the same timeout for both; a negative cost is a Claude pick over Codex's
  budget). It includes 10%, so no agent layer is proposed.

**Fixed timeouts** (`score-main.json`; 90, 150, 210 s and 20 min are in the file):

| T | idle MiB | wakes/h | within | user gap | scheduled | replies meeting a cold start | added ms per user gap |
|---|---|---|---|---|---|---|---|
| 30 s | 32.2 | 5.18 | 2.41 | 1.91 | 0.86 | 94% | 75 |
| 60 s | 37.4 | 3.59 | 1.10 | 1.76 | 0.72 | 86% | 69 |
| 120 s | 45.0 | 2.59 | 0.41 | 1.49 | 0.68 | 73% | 58 |
| 180 s | 51.1 | 2.24 | 0.27 | 1.30 | 0.67 | 64% | 50 |
| 240 s | 56.6 | 2.00 | 0.21 | 1.15 | 0.64 | 56% | 45 |
| 270 s | 59.1 | 1.90 | 0.19 | 1.09 | 0.62 | 53% | 42 |
| 300 s | 61.3 | 1.48 | 0.16 | 1.02 | 0.29 | 50% | 39 |
| 10 min | 77.9 | 0.84 | 0.07 | 0.65 | 0.12 | 32% | 25 |
| 30 min | 113.9 | 0.40 | 0.03 | 0.30 | 0.07 | 15% | 12 |

Picks at other budgets: 1 wake/h 10 min, 3 wakes/h 90 s, 4 wakes/h 60 s, 6 wakes/h 30 s.

## Decision 3 (pre-registered)

The hint setting with least memory at idle 300 s within 2 wakes/h and 100 ms per user gap, against fixed 300 s. The
bootstrap re-picks the setting in each resample; the saving's lower bound is its range's upper end.

| | Rule B (`score-main.json`) | Rule A (`score-rule-a.json`) |
|---|---|---|
| Setting | `after_turn` 180 s | `after_turn` 180 s, `waiting` 60 s |
| Memory | −10.9%, −6.7 MiB per session | −12.0%, −6.5 MiB |
| Cold starts per session-hour | 1.97 against 1.48 | 1.91 against 1.42 |
| Restart cost that breaks the 100 ms cap | 178 ms | 166 ms |
| Bootstrap range; share at 10% or more | [−26.3, −0.6]; 52% | [−31.6, −0.6]; 64% |
| Against E22's 10% bar | point passes by 0.9 points, lower bound fails: **fragile** | point passes, lower bound fails: **fragile** |

The comparison is at an equal wake budget, not an equal wake rate: the setting uses a third more cold starts. The
range is wide because the re-pick switches between `after_turn` 180 s (about −11%) and 300 s with `waiting` 60 s
(about −1%) at the budget's edge; for Claude alone it is the latter, −1.2% (bound 0.8%). On merged leases (not the
pre-registered configuration): pooled −20.9% [−27.1, −12.4], Claude −18.3% [−25.9, −11.4], with `after_turn` 60 s and
`waiting` 60 s, at 1.94 cold starts per session-hour against 1.34, breaking the cap at a 172 ms restart.

## Hint timing (*post hoc*)

Each hint setting against the fixed frontier interpolated at its own wake rate, with a 95% user bootstrap
interval. Codex has no hint sender, so its rows and the pooled ones are hypothetical.

| | `after_turn` 30 s | `after_turn` 60 s | Replies meeting a cold start, 30 s: hints, fixed |
|---|---|---|---|
| **Claude, merged, background ignored** (closest to the worker; `score-claude-merge.json`) | −5.7% [−15.0, −1.3] | −10.5% [−16.0, −2.8] | 61%, 53% |
| Same, clients exit at their last event | −5.1% [−14.0, −1.0] | −9.8% [−15.1, −2.4] | 61%, 53% |
| Same, background sessions dropped | −8.6% [−16.1, −0.9] | −8.8% [−15.7, −1.0] | 68%, 57% |
| Same, background held (hypothetical sender) | −5.6% [−14.7, +0.2] | −10.4% [−14.5, −1.8] | 57%, 50% |
| Claude, one lease per MCP session | −7.3% [−15.4, −1.8] | −11.3% [−16.8, −3.6] | 76%, 72% |
| Claude, five heaviest users dropped | −2.9% [−6.5, +1.1] | −9.1% [−16.0, −3.3] | 81%, 77% |
| Pooled, hypothetical (`score-main.json`) | −7.1% [−12.7, −2.8] | −8.9% [−13.3, −4.3] | 81%, 74% |
| Codex, hypothetical | −6.8% [−9.0, −4.1] | −5.6% [−7.5, −3.2] | 89%, 79% |

- **Mostly a shorter effective timeout:** `after_turn` 30 s at idle 300 s runs at 2.15 cold starts per session-hour
  on merged Claude leases, between fixed 150 s and 180 s (pooled 2.65, between 120 s and 150 s). Against today's
  300 s it holds 21–34% less, for 60–92% more cold starts.
- **Where cold starts fall:** at the same rate, hints put 0.16 within a turn per session-hour on merged Claude leases
  against the fixed timeout's 0.28 (pooled 0.17 against 0.45), and more on replies (last column).
- **Within the budget** (best hint setting against best fixed at 2 wakes/h, re-picked over the grid: a bootstrap
  range, its point optimistic): −7.7% [−17.2, −3.8] on the closest row (idle 300 s, after 60, waiting 60 s, against
  fixed 210 s), where the gain reaches 10% in 44% of resamples. Picked on a resample and scored on the users it left
  out, the pooled hint pick stays within the budget in 53% of resamples.
- **Variants** (pooled, 30 s; main −7.1% [−12.7, −2.8]): rule A −9.1% [−15.9, −3.7]; hint delay +5 s −6.0%
  [−11.5, −1.7], +10 s −5.1% [−10.7, −0.6]; five heaviest users dropped −4.0% [−6.7, −0.6]. Merged −6.3%, clients exit
  −6.5%, loop sessions dropped −6.1%, background sessions dropped −8.1%, held −5.7%; steers as turn ends, the
  interrupt window (0.1 s, 5 s), no sweep tick, no tail, the cap by draws, subagents dropped and hint delay +1 s each
  move it by under 1 point. H = 1800 s gives −7.1% on the same sessions, so it is no independent check.

## Turn ends and costs

Turn ends are inferred (TraceLab has no stop reasons). For user messages after model output with no tool call, in
real time (`db-checks.txt`), the wait from that output is 209 s at the median (p90 1,401 s), and from the previous
event of any type, TraceLab's measure, 202 s (1,350 s); for Claude Code both are 224 s. So the inferred turn end
falls at the turn's last recorded event. Whether Claude Code's `Stop` hook fires there or after the text stream ends
is not tested; a later hint costs about a point per 5 s. Codex's last usage report comes 34 ms after its final output
at the median (p90 86 ms, p99 1,032 s).

Restarts cost E22's measured 68 ms (read), 72 ms (shell read), 82 ms (write) and 97 ms otherwise
(`experiments/e22-restart-cost/results/model-inputs.json`). Fixed 300 s meets the 100 ms cap up to a 200 ms restart,
270 s up to 187 ms, 30 s up to 107 ms (`fragility`). Memory follows E21's idle VM at order 4 (318 MiB before the
30 s drop, 141 MiB after).

## Caveats

- **Not a test of the rule.** The rule was fixed after the corpus had been explored (SPEC §7), and the corrections
  were made after earlier results were seen, though none was chosen by its effect: the verdict describes the data.
- **Who the sessions are:** 50 users from one lab, on hosted models; the five heaviest hold 53% of the sessions (the
  cap weights the heaviest at 0.62). Sessions of 20 or more calls only. Laptop tool durations, Claude's capped at
  30 s.
- **Loops are inferred:** a scheduled prompt is a user message after a loop call whose length repeats another such
  message's (17,591 of 81,519 messages); a one-off wakeup is missed, and a person repeating a length is counted as a
  loop.
- **The worker's lease model is approximated:** client exits are not recorded (both bounds are run), nor is Bash's
  `run_in_background` (background windows start at the first background-tool call); tracked processes are unseen; a
  subagent whose parent has fewer than 20 calls is replayed on its own lease.
- **Memory is modelled,** and matters only on a memory-bound host. `lease` only; `lease+processes` is out of scope.

## What step 2 settles, and what's left for shadow mode

**The default timeout: keep 300 s.** No shorter timeout clears the pre-registered bar under either treatment of the
loop sessions. The replay does not show that 300 s is the best default, and no default under 2 min is recommended
until a restart p99 under load is measured (decision 2).

**The turn-ended hint: not shown to pay.** At equal cold starts its saving on the model closest to the worker is
below E22's 10% bar, and without the five heaviest users the 30 s figure's interval includes zero. Decision 3
is fragile on the pre-registered configuration and clears 10% only on merged leases, by spending 45% more cold
starts. What the hint reliably does is move cold starts out of turns and onto replies.

**What only shadow mode can answer:**

- When `Stop` (and `Interrupt`, `StopFailure`) hints arrive relative to the end of the text stream.
- Real users on moca: their gaps, their spread (here users' best timeouts range from 30 s to 10 min), and whether the
  heaviest users dominate as they do here.
- Real wake-up loops: how many sessions run `ScheduleWakeup` or cron loops, at what periods, and whether a scheduled
  prompt sends a turn-start; a loop tuned under 300 s makes any shorter default cost a cold start per prompt.
- Client exits and background work as the worker sees them (keepalive loss, `session-end`; Claude Code reports no
  `background_tasks`), and windows sharing a repository.
- Cold-start p99 under load, before any default under 2 min.

**Neither supported nor ruled out:** a change of the default in either direction (the pick follows the budget's
anchor and H, and users disagree), and a hint saving of 10% or more at equal cold starts on moca's traffic (the
intervals reach 15–17% and fall to 1–4%).
