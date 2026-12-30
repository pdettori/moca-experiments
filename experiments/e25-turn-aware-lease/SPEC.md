# E25: turn-aware lease timeouts on the TraceLab sessions

Version: 1.1, 2026-12-29, with the corrections in §10. 1.0, with §8's decisions and decision rule, was
**approved** by the experimenter on 2026-12-28; §8 is unchanged. The instrument was built and run on the full corpus
before approval (§7).

## 1. Questions

1. **Is 300 s the right lease idle timeout for interactive coding sessions,** and how far apart are the best single
   timeouts of different agents and users?
2. **Does turn-aware lease timing hold less memory at the same number of cold starts** than the best single timeout,
   at the default question 1 recommends?

Signals a proxy or the serving stack could add (prompt-cache state, streamed tool calls, prefix-cache residency) are
out of scope.

## 2. What it produces

- A recommended idle timeout for `lease` (level 1), and how much it varies by agent and user.
- For question 2, the memory hint timing saves at that default, and candidate values for moca's lease hint timing
  (`SH_LEASE_TIMING`: `in_turn`, `after_turn`, `waiting`), which ship unset and only shorten a lease. Turning hints
  on is decided later, on shadow-mode data.
- The simulator, so a later lifecycle change can be scored on the same sessions.

## 3. Data and instrument

### 3.1 Corpus

E15's (`experiments/e15-session-density/SPEC.md` §5): TraceLab v0.0.2's DuckDB (sha256 `a7bab286…`), the sandbox
tools, sessions of at least 20 calls (4,147 sessions, 50 users), gaps capped at H. `extract/extract.py` runs E15's
extractor unchanged, loaded by path: with E25's fields removed, the H = 1800 s corpus hashes to E15's `24050ae8…`.
It adds:

- **Per call:** `tool`, for Exec rule A (§3.3).
- **Per session:** `events`, each `[at_ms, kind]` on the replay timeline:
  - `turn_end`: a round's last model output has no tool call, and a user message follows or the session ends.
  - `question` and `answer`: a question tool's emit and result (`AskUserQuestion`, `ExitPlanMode`,
    `request_user_input`).
  - `interrupt`: at an error tool result that a user message follows within 1 s (`--interrupt-window-ms`), after a
    round ending in another tool call. Messages in the window (Claude Code's interrupt marker) are dropped.
  - `scheduled`: a prompt a loop sent: a user message after the session's first `ScheduleWakeup` or `CronCreate`
    call whose length repeats another such message's. 17,591 of 81,519 user messages, in 84 sessions (`loop`).
  - `user`: every other user message (a turn-start).
  - `steer`: a user message after another tool call that is not an interrupt: typed during the turn.
- `group`, `group_offset_ms`: Claude sessions of one user and `project` whose real spans overlap (transitively), or a
  subagent and its parent, share a group (1,936 of 2,539 Claude sessions, in 277 groups; Codex has no `project`).
  `real`: a grouped session's calls, events and background work on real time.
- `parent`: for a Claude subagent (1,362 sessions), the session of its user and project whose `Agent` or `Task`
  call came within 5 s before its first user message.
- `background`: from the first background-tool call (`Monitor`, `TaskOutput`, `TaskStop`, `BashOutput`, `KillBash`,
  `KillShell`) to the last one's result, and from each `Agent` or `Task` call whose subagent outlives it to that
  subagent's last event (370 sessions). Bash's `run_in_background` is not recorded.

A time in the gap after call k maps to k's replay end plus its distance from k's real end, clamped to [0, k's gap]
(to H after the last call); an event during a call maps to the call's end; on real time the same, unclamped except
after the last call. A turn end later than its user message is dropped and counted.

### 3.2 Leases and gaps

A lease serves one MCP session (a session and its subagents), or in the merged variant one group: busy periods are
the union of its calls, and each session keeps its own hint state. A lease of one session uses its replay timeline,
of several their real one (the same result for a lone session: every gap the cap shortens is longer than the longest
timeout). Session time runs from the first emit to the last call's end, as in E15. The idle after the last call is
priced (the lease lives until the policy ends it, with no cold start), except in the E15 reproduction and the
client-exit variant. A gap is a **user gap** if a `user` or `answer` event falls in it, a
**scheduled gap** if only a `scheduled` one does, otherwise within a turn.

H = 7200 s, as E22/E23's `long` corpus; H = 1800 s for the E15 reproduction and as a variant.

### 3.3 Exec rules

B, every replayed tool (E15's), is the main rule. A, `Bash` and `exec_command` only (with their chains), is the
second.

## 4. Policies

- **Fixed timeout:** the lease ends T after its last Exec end, T in 30 s (the worker's floor), 60, 90, 120, 150, 180,
  210, 240, 270 and 300 s (today's default), 10, 20 and 30 min.
- **Hint timing**, at each of those idle timeouts: `in_turn` unset, `after_turn` 30 s, 60 s, 2, 3, 5 min or off,
  `waiting` unset, 60 s or 5 min; each value clamped to [30 s, idle], with duplicates dropped, and so is a policy
  whose values all equal the idle timeout or are unset (the fixed timeout): 147 hint policies, 160 in all. The
  simulator applies hints as the worker does (`remote-worker/internal/vmpool/lease_hints.go`):
  - An Exec start puts its session in turn; an Exec end restarts the in-turn deadline (none when `in_turn` is
    unset), and a session after its turn or waiting whose deadline has passed takes that state's value from the end.
  - `turn_end` and `interrupt` move a session after its turn, `question` to waiting, `user`, `scheduled` and `steer`
    to in turn. Entering in turn sets the deadline; any other state only brings it earlier; a repeat moves nothing;
    `after_turn` off takes `in_turn`'s value.
  - A subagent sends no hints (`SubagentStop` is not installed; its prompts fire no `UserPromptSubmit`): its events
    are dropped and its calls are its parent's session's, since its commands go through the parent's MCP server.
  - The lease ends at its idle timeout, or once every session on it is past its deadline, on the worker's 5 s sweep
    tick. A session joining a lease restarts as unknown (no deadline) until its next event; the lease's open sessions
    join each new lease so. A session is open until its last event, but no later than 120 s (the keepalive loss)
    after its last event other than a turn end. A session's first call is not a wake.
  - TraceLab does not record client exits, so both bounds are run: by default clients stay open (an ended session
    keeps its last state); in the client-exit variant a client exits when its session closes, is leaving (no
    deadline, holding the lease) until gone 120 s later, and the lease ends `keepalive_lost` 120 s after the last
    client on it exits, under every policy.
  - Every session is assumed to have hinted from its first prompt. Claude Code reports no `background_tasks`, so
    background work is ignored; the hold variant (it holds a session after its turn or waiting) is a hypothetical
    sender.

`lease+processes` (level 2) is out of scope: TraceLab has no process state, and ending a lease with a live tracked
process costs far more than a restart (E17d: a query against a killed server took 8.0–9.0 s against 0.39–0.43 s).

**Variants:** Exec rule A; H = 1800 s; the merged lease; hint delay +1, +5 and +10 s; steers as turn ends; interrupt
window 0.1 s and 5 s; no sweep tick; no tail; subagents dropped; the five heaviest users dropped; the per-user cap by
draws; background work held, or its sessions dropped (also merged); clients exit (also merged); loop sessions
dropped (the 84 sessions with a loop call, under rules A and B and at H = 1800 s, for §8's rule).

## 5. Costs and metrics

- **Restart cost:** E22's measured restart per command class after the page-cache drop
  (`experiments/e22-restart-cost/results/model-inputs.json`): `shell_read` 72 ms, `read` 68 ms, `write` 82 ms, any
  other class 97 ms (the mean of E22's Python profiles), by the class of the command the wake serves. Flat 0.3 s and
  2 s as sensitivities.
- **Memory:** an idle lease VM at order 4 holds 318 MiB until the guest's 30 s page-cache drop and 141 MiB after
  (E21 phase 2, as `analysis/tracelab/analysis/idle_policy.py`); a flat 150 MiB as a sensitivity. Busy time costs
  the same under every policy and is not counted.
- **Metrics:** mean idle MiB held per session; wakes per session-hour, all and split into within-turn, user-gap and
  scheduled-gap (all count against the wake budget; no person waits on a scheduled one); replies meeting a cold
  start (wakes per user gap); added wait per user gap and per session-hour.

## 6. Scoring

As the E22/E23 precedent (`analysis/tracelab/IDLE-POLICY.md`): the whole corpus, no held-out split.
`analysis/score.py` makes the tables; it decides nothing.

- **Per-user cap:** E15's (no user above 15% of the sessions), as weights; by seeded draws as a variant.
- **Pick:** the policy with least memory within a wake budget, optionally with a cap on added wait per user gap; at
  1, 2, 3, 4 and 6 wakes per session-hour.
- **Bootstrap:** users resampled with replacement 1,000 times, the pick re-made in each. The cap's weights are
  re-made per resample, a user drawn twice counting as two; with `--provider`, only that provider's users are drawn.
- **Fragility:** per fixed timeout, the restart cost at which it breaks each added-wait cap, and the memory saved per
  extra wake against 300 s.
- **Transfer:** the pick made on Claude's users, scored on Codex's; every table also per provider.
- **Decision 3 (§8):** the hint policy with least memory at the default's idle timeout within the budget and cap,
  against the fixed default: the change in % and MiB per session, both wake rates, the restart cost at which it
  breaks the cap, and its bootstrap range re-picked per resample, whose upper end is the saving's lower bound; under
  rules A and B.
- **Post hoc (§8's rule does not use them):** each hint policy against the fixed frontier interpolated at its own
  wake rate, with the replies meeting a cold start there; the best hint policy within a budget against the best
  fixed one, re-picked per resample and out of bag (bootstrap ranges, since the pick is made over the grid); each
  user's own best fixed timeout; a transfer interval. With `--provider`, the cap and the heaviest users' share are
  over that provider's users.

## 7. Exploration before the rule

Spec 1.0's instrument was run on the full corpus on a laptop (2026-12-28) before §8 was fixed; its outputs were not
kept. §8 was fixed knowing that E15's corpus and figures reproduced; that at E22's costs a wait cap binds only if a
restart costs more, so without a wake budget the floor wins; that at 2 wakes per session-hour the fixed pick was
300 s and hints within the budget came near E22's 10% bar, varying widely across variants; that Claude and Codex
picked different timeouts; and that hint delay, steers and the interrupt window moved little.

The checks, as they stand on the scored run (`repro.json`, `corpus-report-h7200.json`, `db-checks.txt`, each
score's `checks`):

| Check | Result |
|---|---|
| E15's corpus regenerated (H = 1800 s) | byte-identical (`24050ae8…`) |
| Fixed 300 s at H = 1800 s, no tail, no tick, one lease per session | 56.1% held, 2.34 wakes per session-hour: E15's |
| Out-of-order turn ends | 7 of 81,519 user messages |
| User gaps with a turn end | 99.9% (rules A and B) |
| TraceLab's human input wait, every session | 87 s (Claude 120 s, Codex 60 s): its README's |
| Within-turn stretches past 300 s | 0.7% (rule B), 1.0% (rule A) |
| Codex steers starting a new `turn_id` | 43% (1,567 of 3,627) |
| Top user's share of sessions (top 5) | 22.2% (53.2%): the cap weights the top user at 0.62 |

## 8. Decisions

1. **Wake budget: 2 per session-hour, with a 100 ms cap on added wait per user gap.** No earlier experiment measured
   how many cold starts users accept, so the budget is anchored to today: 300 s gives 2.3 wakes per session-hour at
   H = 1800 s (E15 §5.4) and 1.5 at H = 7200 s. The cap follows E15's convention of capping added wait, not counts.
   Budgets 1, 3, 4 and 6 are reported.
2. **The floor.** Start capacity does not bound it (E16's per-Exec arm sustained about 28 VM starts/s). No restart
   p99, and no restart under concurrency, has been measured, and at 30 s a 100 ms cap leaves about 23 ms of slack;
   a default under 2 min is not recommended until a restart p99 under load is. The result applies to `lease` only
   (§4).
3. **Hint timing is reported, not decided.** Its gain at the chosen default is reported against E22's bar (at least
   10% memory at equal latency, here an equal wake budget) with the absolute MiB per session, the restart cost
   that flips it, and whether the bootstrap's lower bound clears 10% under both Exec rules. A pass by about one
   point is reported as fragile, as E22 and E23 did. Turning hints on is decided on shadow-mode data.
4. **H: 7200 s**, as E22/E23: H must exceed the longest timeout tested (the 1800 s ceiling). 1800 s is a variant.
5. **Codex steers stay steers.** Counting them as turn ends moves no result by more than 1 point.
6. **Prewarm** (start a VM at a turn-start) is out of scope: it starts leases rather than ending them, so it gets
   its own experiment.
7. **The per-user cap is by weights** (deterministic); draws agree within 0.2 MiB.
8. **One default.** Per-agent values are reported; an agent layer is proposed only if the transfer cost clears 10%
   with a bootstrap interval excluding it.
9. **Policies are named, not numbered.**

**The decision rule for the default.** Fixed before the scored run, but after the corpus was explored (§7), so no
outcome is predicted. That is why E25 has no sealed `predictions.json` (docs/CONVENTIONS.md): there is no prediction to
seal, and this rule was approved on 2026-12-28 (the version line), before the scored run of 2026-12-29. On the scored run (rule B, H = 7200 s, E22's restart costs, the per-user cap by weights),
recommend changing `lease`'s default idle timeout from 300 s to T only if all hold:

1. T is the fixed timeout with least memory within 2 wakes per session-hour and 100 ms added wait per user gap;
2. T is at least 2 min (decision 2);
3. T saves at least 10% of idle memory against 300 s (E22's bar);
4. the bootstrap picks T in at least 80% of resamples, and rule A and H = 1800 s pick T or a neighbour in the
   sweep.

Otherwise the default stays 300 s. Hint timing is reported as decision 3 says. The comparisons added after review
(§6) are reported in RESULTS.md as post hoc.

**Not covered here:** whether many leases ending on one sweep tick strains a worker (a load question, for shadow
mode or a rig), and where memory matters: the saving is density only on a memory-bound host (at E15's default
point a 300 s timeout and a lease kept forever held the same sessions).

## 9. Reproduce

```sh
python3 -m venv .venv && .venv/bin/pip install duckdb==2.0.0 numpy==2.5.4 pytest==9.2.0
# the TraceLab v0.0.2 DuckDB: analysis/tracelab/data/SOURCES.md
PY=.venv/bin/python DB=<DB> WORK=<scratch dir> ./run.sh   # tests, E15's corpus hash, every replay and score
```

## 10. Corrections in 1.1

Made after two internal reviews, none chosen by its effect on a result; §8's budget, cap, rule and costs are
unchanged. *Fidelity* makes the replay match the worker or the trace; *coverage* adds points or variants; *reporting*
changes what is reported, not what is simulated.

| # | Correction | Kind | Reason |
|---|---|---|---|
| C1 | Loop prompts are their own event class and gap type; §8's rule also run without the loop sessions | fidelity | 84 sessions re-prompt on a timer, most just under 300 s, which were counted as people replying |
| C2 | 90, 150, 210, 240 and 270 s added to the sweep | coverage | No point lay between 180 s and 300 s, where the pick sat |
| C3 | Background work ignored for Claude by default; the hold variant labelled hypothetical | fidelity | Claude Code reports no `background_tasks` |
| C4 | Decision 3 reported in full | reporting | Pre-registered in §8 |
| C5 | Subagents send no hints and share their parent's lease | fidelity | `SubagentStop` is not installed; subagent commands go through the parent's MCP server |
| C6 | A lease of several sessions uses their shared real timeline | fidelity | Each session's own timeline caps its gaps at H |
| C7 | Client-exit variant | fidelity (bound) | TraceLab does not record client exits |
| C8 | Background windows from an `Agent` or `Task` call whose subagent outlives it; such subagents linked | fidelity | Windows started late and background subagents were unlinked |
| C9 | Turn-end waits on like populations; Codex's usage-report lag; hint delay +10 s | reporting, coverage | Unlike medians were compared |
| C10 | Cap re-made per resample; `--provider` draws only its users; re-picked intervals called bootstrap ranges | reporting | Bootstrap and its wording |
| C11 | Replies meeting a cold start compared at the same wake rate | reporting | They were compared only against 300 s |
| C12 | Manifest hashes every script and records a git failure; Python runs with `-B` | reporting | Reproducibility record |
| C12n | A later session's first call on a merged lease is no wake; idle charged to the session that opened it | fidelity | As on its own lease |
