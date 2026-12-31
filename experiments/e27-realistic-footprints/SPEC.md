# E27 — how much memory does a resident sandbox really hold, and where does memory start to bind?

Version: 0.2, 2026-12-29 (v0.1 the same day, revised after review 1; §15 lists what changed)
Status: **Approved by the user 2026-12-29 with the recommended decisions (§16). Not sealed; no model tokens spent.**
Parents: E24 (`experiments/e24-density-model/`), E26 (`experiments/e26-clock-cells/`: its rule, its model M and its
mid-duty cell D), E17d (`experiments/e17-lease/results/E17D-REPORT.md`), E14 (`experiments/e14-sbx/`: the SWE-bench
Verified harness).
Rig: E24's m7i.metal-24xl at `<RIG_IP>` for the replay. The live-agent phase may run on another KVM host (D5).

---

## 1. The question

**What does a resident coding-agent sandbox hold in memory when its processes survive between commands, and at what
footprint and duty does memory, not the CPU clock, limit sessions per host?**

### 1.1 Why

E24's "memory never binds" is partly true by construction:
- E24's resident arm is lease mode with a 24 h idle timeout (lease level 1), which **kills every process after each
  command**. Guests are capped at 1 GiB, and the commands are a replay library run in a template workspace, not an
  agent working on a real repository.
- Resident sandboxes as they are used keep processes: test watchers, dev servers, language servers, build daemons,
  REPLs with imports loaded.
- **E17d's figure, in context.** E17d measured about 750 MiB per lease with a server kept (lease level 2). The paired
  level-1 lease of the same session held about 436 MiB (a 256 MiB dataset plus a venv), so the kept server added
  about 316 MiB. That comes from E17d's synthetic `pycache` server, in 1 GiB guests (maximum 978 MiB), on another
  host. It is the server case, not a measured agent footprint.
- If footprints reach that level, memory may bind where the related work says it does. At 750 MiB the capped host's
  186 GiB holds about 230 sessions, below cell B's clock limit of 256. E27 replaces that arithmetic with a
  measurement.

### 1.2 What "processes kept" means in moca

moca's level 2 (`lease+processes`, ADR-0048, shipped since v0.13.0 and in `55236bf`) keeps only processes started
through `Exec.kind=process_start`. A session can run at most `SH_LEASE_MAX_PROCESSES` (default 4) of them at once,
each for at most its `max_duration`. Anything an ordinary bash Exec starts in the background (`&`, `nohup`, a
daemon) is still killed when the Exec ends. So phase M measures what agents keep when they are **given the process
tools**. It also measures a scripted upper envelope (§6.1), and the agent's own processes (its language server, for
example) only if the agent runs inside the VM (D9).

## 2. Goals, non-goals, anti-goals

**Goals**
- **The footprint distribution.** Host-side VM memory over the life of live agent sessions on real repositories, in a
  resident VM with the process tools available, per repository and agent, with what holds it (kept processes, page
  cache, anonymous memory), and a scripted upper envelope.
- **N_max with measured footprints:** E24's capped host at default duty (B″) and low duty (C″), at shipped clocks,
  with a resident arm whose sessions hold the measured footprint, against `sbx` and E24's resident.
- **The crossover,** measured as a bracket (E26's cell D, B″ and C″), with E26's model M beside it, not alone.

**Non-goals**
- No agent-quality study. Pass rates are recorded and graded as information (D7).
- No change to moca.
- No zram, pause or reclaim strategies (E19–E23's ground).

**Anti-goals**
- **A footprint from a session too short to grow.** A SWE-bench issue takes a few minutes. The session shape (§6.1:
  a sequence of issues, then a hold) and the replay's start at the plateau (§6.2) avoid measuring only the start.
- **A replay whose memory is real but whose CPU is not.** Kept processes also wake while idle, and wake-ups are
  E24's suspect for the low-duty clock loss. The ballast reproduces the measured idle wake rate (§6.2).
- **A crossover from a model alone.** E24's model-only crossover went untested. E27's is bracketed by measured cells
  (§6.3).

## 3. Instrument

- **Phase M (measure):** E14's SWE-bench Verified harness, with the agent on the controller and every command going
  to a moca sandbox through `mocactl sbx`'s MCP server in `lease+processes` mode. In that mode the server lists the
  process tools and tells the agent that a process started with `process_start` survives calls. E14's prompts, which
  told agents every call is a fresh VM, are replaced.
- **Phase R (replay):** E24's instrument with E26's changes (per-core turbostat, the sealed session-cluster rule,
  §4), the arms of §5, and one driver change: the driver can send `Exec.kind=process_start` to start the ballast.
  That is experiment code, not a moca change.

## 4. The rule

E26 §4 (E24's conditions, with the session-cluster reading sealed as primary, and N*) and E24 §4.2's labels,
unchanged.

## 5. Arms

All resident arms use the same memory policy: every lease-only memory step off, as E24's `resident-inf` (no 30 s
cache drop, the kernel's free-page reporting order, `SH_LEASE_RECLAIM_FREE_MB=1`, a never-binding budget). Each
rung's banner check enforces it. So phase M measures footprints under the policy phase R replays them under.

| arm | what runs | phase |
|---|---|---|
| `live-resident` | a live agent session; `lease+processes`, 24 h idle timeout, `max_duration` raised to cover the session (D8), guest RAM 4 GiB | M |
| `envelope` | a scripted session through the same path: `process_start` of a language server on the repository (pyright for Python), the project's dev server where it has one, and a test watcher, then the same command sequence as an agent session | M |
| `resident-inf` | E24's (level 1, 24 h, processes killed), 1 GiB guests | R |
| `sbx` | E24's, 1 GiB guests | R |
| **`resident-proc`** | level 2 (`lease+processes`), 24 h idle timeout, `max_duration` above the rung's length, guest RAM sized to the draw (§6.2), each session holding a footprint drawn from phase M | R |
| `lease-proc` | optional (D6): shipped level 2, 300 s idle timeout, the real budget. An evicted lease loses its processes; the driver restarts the ballast at the next call | R |

## 6. Phases

### 6.1 Phase M: the footprint

- **Repositories and environments.** SWE-bench Verified issues (Python), grouped so that each sequence shares one
  environment. Each group is 5 issues of one repository with the same SWE-bench `version`, so one environment
  (Python version, dependencies) serves all 5. Each group's environment is built into its own guest image from
  SWE-bench's per-version specs, and the build is budgeted (§12). The guest has network access through moca's egress
  allowlist for the package index only, recorded per session. D3 offers a multilingual set (JS/TS, Java) for heavier
  toolchains.
- **Agents.** Claude Code and OpenCode, as E14, with prompts rewritten for a kept VM and the process tools. Whether
  and how agents use `process_start` is itself a result, logged per call.
- **Session shape (D4).** One VM per group. The agent works the 5 issues in sequence in one workspace
  (`git checkout` between them; about 10–20 min of work in total, from E14's medians), then the VM is held for 1 h
  idle with whatever it kept. The first issue of each sequence also gives the one-issue reading.
- **Measured, host side only**, every 5 s: the VM's cgroup `memory.current` and `memory.stat` (anon, file, shmem),
  the VMM's RSS, the balloon's reported free pages, and the vCPU threads' CPU time. These are host-side reads, so they
  do not perturb the guest.
- **Guest side**, only at each agent command's end (an Exec the session makes anyway, plus one appended read):
  the process table (RSS, PSS, command line) and `/proc/meminfo`. No guest reads during the hold. These explain the
  host-side numbers and are not judged.
- **Idle cost.** During the hold: vCPU CPU time and the VM's interrupt rate, with an idle `resident-inf` VM's rate
  measured the same way and subtracted. That difference is the kept processes' wake rate.
- **Output.** Per session: the footprint curve against age, its plateau or end-of-hold value, the kept-process mix
  and the idle cost. Per repository and agent, the distribution, with bootstrap intervals on its quantiles (n is
  small). Published as `results/footprints.json`, the input to §6.2.
- **Sample (D2).** Recommended: 10 groups × 2 agents = 20 agent sessions (100 issue runs), plus 10 `envelope`
  sessions (no tokens). E14's round 3 cost about $0.08–0.16 per Claude Code issue run. So about $15–40 in tokens,
  more if the kept-VM prompts make agents run longer. A pilot (one group, one agent) is reported to the user, with
  its cost, before the rest.

### 6.2 Phase R: the replay with measured footprints

- **The footprint mechanism (D1).** The recommendation is a **ballast**. The driver starts it with
  `process_start` at each `resident-proc` session's first call, so level 2 keeps it.
  - **Memory.** The ballast allocates the session's drawn footprint at once (its plateau from §6.1, not a ramp),
    fills it with non-zero pseudo-random data so that no page is a shared zero page, and re-touches a measured share
    of it.
  - **CPU.** It wakes at the session's measured idle wake rate.
  - **Why a ballast, not the real processes.** The real mix (a language server, a dev server, a REPL on a real
    repository) needs the real repository and environment in every replayed workspace. Its memory then depends on
    what the replayed commands do to it, which the replay library does not reproduce. A ballast reproduces the two
    things density depends on, resident memory and idle wake-ups, per session, and it is the same across arms and
    seeds.
  - **What it misses.** The CPU a kept process spends when the agent uses it. And the split between page cache and
    anonymous memory: both are host-resident, but under pressure inside the guest, page cache could be dropped and
    the ballast cannot. The ballast is pessimistic only under guest pressure. §6.1's `memory.stat` split bounds it.
  - **The alternative**, real processes: `envelope`'s process set started on the replay's template workspace. More
    realistic, less controlled. D1.
- **Why start at the plateau.** Replayed VMs are at most about 35 min old in B″ and 75 min in C″, and a footprint
  that follows the measured curve against age would not reach a 1–3 h plateau. Starting at the plateau
  gives the steady footprint, at the cost of the first hour's lower curve. That cost is reported.
- **Footprint assignment.** Each replayed session gets a footprint drawn from §6.1's per-session plateaus. The draw
  is seeded, so a seed gives the same draws in every arm. Two distributions are replayed: the agents' (primary), and
  the `envelope`'s (information, the upper case).
- **Guest RAM** for `resident-proc`: the draw plus 1 GiB for the commands, rounded up to 256 MiB. It is a ceiling:
  balloon reporting returns what is unused.
- **Cells** (shipped clocks, E24's hosts and points):

| cell | host | point | arms | ladder | warm-up |
|---|---|---|---|---|---|
| **B″** | capped | default (9.5%) | `resident-proc`, `sbx` | 64, 96, 128, 160, 192, 224, 256, 320 | 1200 s |
| **C″** | capped | lowduty (1.5%) | `resident-proc`, `sbx` | 128, 192, 256, 384, 512, 768, 1024 | 3600 s |

  - **`sbx` on the capped host at default duty is new.** E24's cell B ran resident only, so B″ includes an sbx
    calibration at capped default (+3.5 h).
  - **The anchor.** E24's `resident-inf` is rerun at one rung per cell (B 256, C 768), to show drift.
  - `lease-proc` (D6) adds a third arm to C″.
- **Planning estimate, not the prediction.** If the agents' plateau is near the server case (about 750 MiB),
  `resident-proc` runs out of memory near 230 in both cells, between B's rungs 224 and 256, and far below C's 768.
  If agents keep little (a footprint near E24's 100 MiB plus page cache), nothing changes. Which of the two holds is
  the result.

### 6.3 The crossover

- **Measured bracket.** Three duties on the capped host: 9.5% (B″), about 4% (E26 D, VM arms with E24's footprint)
  and 1.5% (C″). For `resident-proc`, at each duty: N_mem, measured as the N where memory first binds (the first
  `memory_host` failure, or MemAvailable within 2 GiB of the floor), and N_cpu, from the tail. E26's D gives N_cpu at
  4%. N_mem at 4% follows from E26 D's measured memory per session, scaled to the footprint (N_mem depends on
  footprint and host, not on duty, to first order).
- **The crossover** is the duty where N_mem = N_cpu, interpolated between the bracketing measured duties. The
  interpolation is sealed with the predictions. It is reported per footprint quantile (p25, p50, p75, p90, each with
  its interval) and host shape (full, capped).
- **Beside it, M's crossover** (E26 §7), as a prediction scored against the bracket.
- **Scoring.** The sealed hand-written prediction gives the label per cell (memory first or the tail first; E26
  §6.1's reading of `none` as the tail). B″'s and C″'s labels score it.

## 7. Order

1. **Phase M** (D5 decides where): harness bring-up (environment images, `mocactl sbx` MCP in `lease+processes`
   mode, host-side sampling), the pilot reported to the user, then the sample and the `envelope` sessions.
2. **The footprint report** (§6.1's output) to the user. The ballast's parameters are fitted from it.
3. **Build** the ballast, the driver's `process_start` path, and the `resident-proc` arm. Bring-up smoke at N = 8:
   the ballast reaches its footprint and survives across commands, and the worker's counters show no eviction,
   reclaim or process-limit refusal.
4. **Predictions**, including the crossover (§6.3), then the seal.
5. **The capped host**, in E26's cap window if possible (one reboot fewer): calibrations for `resident-proc` at both
   points and for `sbx` at capped default, then B″ and C″.

## 8. Measurements

E24's record and E26's additions per rung. For `resident-proc` also: the ballast's size per session, memory per
session against age, MemAvailable, and any eviction, reclaim, process-limit refusal or OOM.

## 9. Predictions

Hand-written N_max ranges, N* and labels per cell and arm; M's predictions for the same; and the crossover (§6.3).
Committed unsealed, approved, then sealed before B″'s first measured rung. Deviations are numbered E27-D1, D2, ….

## 10. Report

`results/E27-REPORT.md` and `RESULTS.md`, in this order:
1. The footprint: per repository and agent, curves against age, the kept-process mix, how agents used the process
   tools, the idle cost, and the `envelope` beside the agents.
2. The replay: N_max, N* and labels.
3. The crossover bracket, with M beside it.

Each figure says which footprint distribution and mechanism it rests on.

## 11. Risks

- **Agents may not use `process_start`.** Then the agent footprint is level 1's plus page cache, and the `envelope`
  carries the server case. That is a finding too: it would locate E17d's figure as the server case, not the common
  one.
- **The agent's own processes are not in the VM** (it runs on the controller). D9 offers an in-VM agent.
- **SWE-bench's Python repositories may underestimate** JS/TS or JVM footprints. D3.
- **Environment builds may fail** for some groups. Groups are drawn with spares.
- **A 4 GiB guest lets footprints grow that a 1 GiB guest would cap.** They are recorded as measured, and the
  replay's guest RAM follows the draw.
- **The process limit** (4 running per session) caps what an agent can keep. Its refusals are counted.
- **Model tokens.** Phase M spends them. The pilot's cost comes first.
- **Public text.** Only public SWE-bench repositories are used. No internal repositories.

## 12. Cost

| item | rig hours | model tokens |
|---|---|---|
| phase M bring-up: 10–12 environment images, MCP path, sampling | 10–14 | — |
| pilot + 20 agent sessions + 10 envelope sessions, ~1.5 h each, 4–8 at once | 8–12 | $15–40 (D2) |
| grading the 100 issue runs (D7) | 3 | — |
| ballast, driver path, `resident-proc` build and smoke | 4 | — |
| calibrations: `resident-proc` × 2 points, `sbx` at capped default, × 3.5 h | 10.5 | — |
| B″: ~6 rungs × 2 arms × 40 min + boundary seeds | 14 | — |
| C″: ~5 rungs × 2 arms × 79 min + boundary seeds | 24 | — |
| anchor rungs, waits (15%) | 12 | — |
| **total** | **≈ 85–95 h** (+20 h with `lease-proc`) | **$15–40** |

Development (the ballast, the driver path, the harness changes, the analysis) is about 2–3 days, apart from rig
time.

## 13. Dependencies

- E26's rule (§4), its cell D (the bracket's middle point) and its model M (the crossover's prediction).
- E26's cap window, to save a reboot.
- `lease+processes` at `55236bf`: present in `packages/control-plane/src/sandbox-config.ts` and in `mocactl sbx`'s
  MCP server (process tools listed at that mode). The builder checks that E24's golden snapshot carries the guest
  agent's process tracking. If it does not, the snapshot is rebuilt at the same commit (D8).

## 14. Decisions for the user

- **D1. Footprint mechanism:** a ballast started by `process_start` (recommended, §6.2), or the `envelope`'s real
  processes.
- **D2. Live-agent sample:** 20 agent sessions (10 groups × 2 agents, about $15–40) plus 10 `envelope` sessions
  (recommended), or smaller (10 sessions, one agent) or larger (40).
- **D3. Repositories:** SWE-bench Verified only (recommended to start), or also a multilingual set (JS/TS, Java).
- **D4. Session shape:** 5 issues in sequence plus a 1 h hold (recommended), or single issues.
- **D5. Where phase M runs:** on the rig before or after E26, or on another KVM host now, which leaves the rig to
  E26.
- **D6. Add `lease-proc`** to C″: +20 h.
- **D7. Grade phase M's 100 issue runs** as a larger quality sample than E14's 10 (rig time only; recommended,
  reported as information).
- **D8. `max_duration` and the snapshot:** raise `max_duration` for phase M and `resident-proc` (worker settings
  only), and rebuild the snapshot at `55236bf` if it lacks process tracking.
- **D9. An in-VM agent arm** (the agent itself runs in the sandbox, as OpenHands-style setups do), so that its
  language server and tool processes count. More realistic, and a larger build. Recommended: not in v1, named as a
  limit.

## 15. Changes from v0.1 (review 1, 2026-12-29)

- **Level 2's real semantics (§1.2, §3, §5).** Only `process_start` processes survive, at most 4 running, each for at
  most its `max_duration`. Phase M now gives the agents the process tools through `mocactl sbx`'s MCP server, adds
  a scripted `envelope`, and the ballast is started with `process_start`. v0.1 would have measured level 1.
- **E17d's 750 MiB in context (§1.1):** the level-1 pair was 436 MiB, a synthetic server, 1 GiB guests.
- **One memory policy** across phase M and phase R (§5).
- **The ballast starts at the plateau, with non-zero data**, and "slightly pessimistic" is corrected (§6.2).
- **Environments:** each group shares a SWE-bench version, with images built per group and budgeted; the prompts are
  rewritten; the session length is corrected to 10–20 min of work (§6.1).
- **Host-side sampling during the hold;** idle cost net of an idle `resident-inf` VM; quantile intervals (§6.1).
- **B″** gets rung 224 and a new `sbx` calibration at capped default (§6.2).
- **The crossover** is a measured bracket with E26's D, and M is scored against it (§6.3).
- **Cost** re-estimated with environment builds, grading, calibrations and waits (§12).

## 16. Decisions taken (user, 2026-12-29)

"For all other questions go with your recommendations."
- D1: a ballast started by `process_start`.
- D2: 20 agent sessions (10 groups × 2 agents) plus 10 `envelope` sessions; a one-group pilot, with its cost,
  reported to the user before the rest.
- D3: SWE-bench Verified only.
- D4: 5 issues in sequence plus a 1 h hold.
- D5: phase M on another KVM host, so the rig stays with E26 (the host is chosen at E27's plan).
- D6: no `lease-proc`.
- D7: grade the 100 issue runs, as information.
- D8: raise `max_duration` through worker settings; rebuild the snapshot at `55236bf` only if it lacks process
  tracking.
- D9: no in-VM agent arm in v1; named as a limit.
