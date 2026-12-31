# E26 — is the clock the limit? — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build what E26 needs on top of E24's instrument:
- the session-cluster rule, N* and the equivalence test;
- the `host` arm;
- the C-state, SMT and per-thread CPU captures and switches;
- two new points;
- the clock-aware model M;
- E26's chain and report.

Then run the parts on the m7i rig, each stage with the user's OK.

**Architecture:**
- **Instrument:** E24's (`experiments/e24-density-model/`) and E15's rig (`experiments/e15-session-density/rig/`),
  extended under a new switch `E26=1`. `E26=1` implies `E24=1`, so every E24 arm, setting and banner check holds.
- **Rig arm names:** E24's `e24-resident`, `e24-sbx`, `e24-lease`, and the new `e26-host`.
- **Judging:** each (part, arm, N) gathers its seeds, and `analysis/verdict.py` reads them together with the
  session-cluster rule. The chain asks it for the next action: another seed, the next rung, or stop. E24's
  per-seed judge still runs on every rung, and its verdict file is kept as information.
- **New code** goes under `experiments/e26-clock-cells/{analysis,rig}`. E15 and E24 files change only behind
  `E26=1`.

**Tech Stack:** Python 3 stdlib plus pytest (analysis; matplotlib for the figures only), bash (rig; shellcheck, the
`*.test.sh` harness style of `experiments/e24-density-model/rig/tests/`), and Go only through the existing driver
(no driver change is planned). Moca is fixed at `55236bf`.

**Spec:** `experiments/e26-clock-cells/SPEC.md` v0.2 (approved 2026-12-29, §16). Read it first. Section numbers
below are the spec's. E24's SPEC and PLAN are the background.

## Global Constraints

- **No change to moca.** Every VM arm runs E24's binaries at moca `55236bf`, with hashes checked against E24's
  bring-up record (D2). `e26-host` runs `remote-worker/cmd/worker` built from `55236bf` to `/srv/e15/bin/e26-worker`.
  No existing binary is overwritten.
- **No sealed E15/E16/E17/E24 behaviour changes when `E26` is unset.** The existing `rig.test.sh`, E24's
  `rig/tests/*.test.sh` and E24's pytest suite pass unchanged.
- **Rule constants** (§4.1), verbatim:
  - tail limit 1.25;
  - long = planned ≥ 1000 ms;
  - classes with fewer than **100** pooled long calls are pooled;
  - bootstrap **1,000** draws, RNG seed **1**, 95% interval (percentiles 2.5 and 97.5, nearest rank as
    `holds.percentile`);
  - the resampling unit is the call's **`trace`** field, resampled within each seed;
  - E24's conditions 1–3 and 5 unchanged.
- **Equivalence** (§4.2): 90% interval (percentiles 5 and 95) of the difference of pooled worst-group p95, inside
  **±0.05**.
- **Seeds:** T uses **7, 8, 9**. Other parts use 1, then 2 and 3 when §4.1 asks for them. A `hold` that would set a
  range's bottom needs 3 seeds.
- **Ladders** (§6):
  - C′: `768 1024 1280 1536 1792 2048 2560 3072`;
  - H: `128 160 192 224 256 288 320 384 448 512`;
  - X1: SMT off 384, 448, 512; SMT on 448, 512;
  - X2: 1024;
  - T, A: `160 192 256 320`;
  - T, C: `512 768 1024 1280` (320 and 1280 only for an arm whose 256 or 1024 does not read `fail`);
  - D: `256 320 384 448 512 640 768 1024`.
- **Warm-ups:**
  - 1200 s: H, X1, T's A rungs.
  - 3600 s: T's C rungs, X2, and `e24-sbx`/`e24-lease` in C′ and D.
  - **7200 s:** every `e24-resident` rung in C′ and D.
- **Clock:** the pin is `turbo.sh pin 2700000`; the clock check is E24's (busy clock ≥ 98% of the pin).
- **The `host` arm** (§5): `CPUQuota=100%`, its own slice `e15-host.slice`, a mount and network namespace, an
  overlay root and a tmpfs `/tmp`, then `chroot`.
- **Every host change** (cap, pin, SMT, cpuidle `disable`, MSR reads are not changes) goes in the rig manifest
  (`~/e15-manifest.md` line format) with its undo, before the change.
- **The repo is public.** Use `<RIG_IP>`, never the address. No internal deployment names, no mention of Google's
  ACE, nothing implying moca is a hosted service.
- **Commits:** `git commit -s`, trailer `Assisted-By: Claude (Anthropic AI) <noreply@anthropic.com>`. Never
  `Co-Authored-By`.
- **Tests and time** (moca CLAUDE.md): tests wait on events and use fake `/sys` and `/proc` roots (E24's
  `E24_SYS`/`E24_PROC` pattern). No sleeps or polls in tests. Mutation-check each fix.
- **Go builds** in the worktree: `GOPATH`, `GOMODCACHE` and `GOCACHE` under `/tmp/kagenti/tdd/moca/e26-go`.
- **Long output** goes to `$LOG_DIR=/tmp/kagenti/tdd/moca/e26`. In remote wait loops, use `bash -c` or arrays,
  never `until $R` in zsh. End remote checks with `; true`. Use `[c]har` patterns with `pgrep` over ssh.
- **Rig tasks (Task 12 onward) each need the user's explicit OK** before they start, as do the seals and every
  reboot.

## Review Focus

1. **A `host` command that outlives its Exec.** The driver's per-call timeout and Abort kill the worker's process
   group. The wrapper's `unshare --fork`, `systemd-run --scope` and `chroot` must keep the command inside that group,
   or be killed with it. Otherwise a timed-out `build` keeps burning a core and corrupts the next rung. Test: Task 4
   `host wrapper: a killed process group leaves no child`.
2. **A stage that fails half-way and leaves the host changed** (pinned, SMT off, a cpuidle state disabled). The next
   stage would then run on a host it did not ask for. Every switch restores in a trap, and every stage's first step
   checks the host is as shipped. Test: Task 6 `stage refuses a host left pinned or with SMT off or a disabled
   state`.
3. **A rung whose calls carry no `trace`** (old records), or a group whose clusters number fewer than 2. The
   session-cluster bootstrap must not crash or read `hold` vacuously. Test: Task 1
   `test_cluster_reading_without_trace_is_unread` and `test_single_cluster_group_reads_within_noise`.
4. **Offline sibling CPUs while SMT is off.** `turbo.sh` writes every `cpufreq/policy*`; an offline CPU's policy write
   fails. Occupancy code reading `thread_siblings_list` sees single CPUs. Neither may abort or mis-count. Test: Task 6
   `pin with 48 online CPUs pins every online policy and records only those`, and Task 5
   `test_occupancy_with_unpaired_siblings`.
5. **N* with no crossing** (every rung below 1.25, or the first above). It must be reported censored (`>= top` or
   `< bottom`), not extrapolated. Test: Task 1 `test_n_star_censored_both_sides`.

---

### Task 1: The session-cluster rule, N* and equivalence

**Files:**
- Create: `experiments/e26-clock-cells/analysis/_e24.py` (loads E24's `rule`, `holds`, `results_tables` by path, as
  E24's `_reuse.py` loads E15's)
- Create: `experiments/e26-clock-cells/analysis/cluster.py`
- Test: `experiments/e26-clock-cells/analysis/test_cluster.py`

**Interfaces:**
- Consumes: E24 `rule.group_slowdowns(pairs, min_class)`, `rule.slowdown(call, baseline)`,
  `rule.long_calls_of(calls)`, `holds.percentile(values, q)`, `results_tables.robust_verdict(lo, hi)`.
- Produces:
  - `MIN_CLASS = 100; DRAWS = 1000; SEED = 1; CI = (2.5, 97.5); EQ_CI = (5, 95); DELTA = 0.05`
  - `cluster_groups(seed_calls: dict[int, list[dict]], baseline: dict) -> dict[str, dict[tuple[int, str], list[float]]]`:
    group → {(seed, trace): [slowdowns]}
  - `worst_p95(groups) -> tuple[str, float]`
  - `cluster_reading(seed_calls, baseline) -> dict | None`: keys `group, p95, lo, hi, reading, clusters, calls`, and
    `call_lo, call_hi` (E24's call bootstrap, information)
  - `n_star(points: list[tuple[int, float]], limit=1.25) -> dict`: `{"n": float | None, "censored": None | ">=" | "<"}`
  - `n_star_interval(rungs: dict[int, tuple[dict, dict]]) -> dict`: rungs maps N → (seed_calls, baseline);
    `{"n", "lo", "hi", "censored"}`
  - `equivalence(a: tuple[dict, dict], b: tuple[dict, dict]) -> dict`: `{"diff", "lo", "hi", "reading"}` with reading
    in `equivalent | a_ahead | b_ahead | inconclusive`

- [ ] **Step 1: Write the failing tests**
  - `test_constants`: the six constants equal the values above.
  - `test_clusters_resample_whole_traces`: with two traces, one all 1.0 and one all 2.0 (50 calls each, one class), every draw's group values are 50 or 100 calls from whole traces. Check that `cluster_reading`'s interval contains both 1.0 and 2.0 at p95, while E24's call interval (`call_lo`, `call_hi`) is narrower than the cluster one.
  - `test_cluster_within_seed`: the same trace id in seeds 7 and 8 forms two clusters, `(7, t)` and `(8, t)`.
  - `test_cluster_reading_without_trace_is_unread`: calls without `trace` return `None`.
  - `test_single_cluster_group_reads_within_noise`: one cluster at p95 1.30 reads `within noise`, not `fail` (an interval can't be formed from one cluster; the reading is defined as `within noise`).
  - `test_reading_is_deterministic`: two calls give identical output.
  - `test_n_star_linear`: points `[(192, 1.20), (256, 1.30)]` give `n == 224.0`.
  - `test_n_star_censored_both_sides`: all below gives `{"n": None, "censored": ">="}`; the first point already above gives `"<"`.
  - `test_equivalence_readings`: identical inputs read `equivalent`; a +0.20 shift on every call of b reads `a_ahead` (a lower p95 = ahead); a +0.05 shift with wide clusters reads `inconclusive`.
- [ ] **Step 2: Run** `cd experiments/e26-clock-cells/analysis && python3 -m pytest test_cluster.py -q`. Expected:
  FAIL (no module `cluster`).
- [ ] **Step 3: Implement** `cluster.py`.
  - Within each draw, for each seed, resample clusters with replacement to that seed's cluster count, then pool.
  - `n_star_interval`: for each draw index d, compute each rung's worst p95 from its own RNG stream (`random.Random(SEED + N)`), then interpolate. The interval is over the draws' N*. Censored draws count at the ladder end and set `censored` if more than 2.5% of draws are censored.
  - `equivalence`: per draw, the difference of the two resampled worst p95s.
- [ ] **Step 4: Run the tests.** Expected: PASS. Mutation check: switch the cluster key to the call index, and
  `test_clusters_resample_whole_traces` fails.
- [ ] **Step 5: Commit** `feat(e26): session-cluster rule, N* and equivalence`.

### Task 2: Verdicts across seeds and the next action

**Files:**
- Create: `experiments/e26-clock-cells/analysis/verdict.py`
- Test: `experiments/e26-clock-cells/analysis/test_verdict.py`

**Interfaces:**
- Consumes: Task 1 `cluster_reading`; E24 `rule.judge_rule(record, calls, baseline)` (conditions 1–3, 5 per seed);
  E24 `judge.judge(rung_dir, arm, verdict)` output files (`e24-verdict.json`) for the resident guard.
- Produces:
  - `rung_reading(rung_dirs: list[str]) -> dict`: `{"reading": hold|within noise|fail|unread, "seeds": [...], "cluster": {...}, "nontail_fail_seeds": [...]}`. A rung where most seeds fail a non-tail rule reads `fail`. A resident guard error raises `RigError` (E24's).
  - `ladder_range(readings: dict[int, str]) -> dict`: `{"lo": int|None, "hi": int|None, "labelled": int|None}`, per §4.1.
  - `next_action(readings: dict[int, dict], ladder: list[int], start: int) -> dict`: `{"do": "seed"|"rung"|"stop", "n": int, "seed": int}`
  - `age_check(rung_dir) -> dict`: `{"valid": bool, "median_age_s": [first, middle, last third]}`. Valid when the median
    live-VM age changes by less than 10% from the window's first third to its last (§6.1), from E24's VM-age replay
    of the worker log.
  - CLI `python3 verdict.py next PART ARM OUT_DIR LADDER...` prints the action as one JSON line, and `python3 verdict.py range ...` prints the range. Exit code 3 on a rig error.

- [ ] **Step 1: Write the failing tests**
  - `test_hold_on_one_seed_that_sets_bottom_asks_for_two_more`: readings `{768: hold(1 seed)}`, with the next rung failing, give `next_action == {"do": "seed", "n": 768, "seed": 2}`, then seed 3.
  - `test_within_noise_asks_for_more_seeds_up_to_three`.
  - `test_fail_stops_and_labels_first_fail`: `ladder_range({768: "hold", 1024: "within noise", 1280: "fail"})` gives `{"lo": 768, "hi": 1024, "labelled": 1280}`.
  - `test_majority_nontail_fail_reads_fail`.
  - `test_guard_error_is_rig_error`: a seed dir whose `e24-verdict.json` carries a guard error raises `RigError`.
  - `test_t_seeds_are_7_8_9`: for part `T`, `next_action` starts at seed 7 and asks for 8 and 9 at every rung.
  - `test_age_check_stationary_and_growing`: fixture VM ages flat → valid; ages rising 30% across the window →
    invalid, and `next_action` asks for one re-run at double the warm-up, then halts on a second failure.
- [ ] **Step 2: Run** `python3 -m pytest test_verdict.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `verdict.py`. The part decides the seed list: `T` → `[7, 8, 9]` at every rung, else
  `[1, 2, 3]` on demand.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(e26): verdicts across seeds and the chain's next action`.

### Task 3: Points `lowduty-pin2700` and `midduty`

**Files:**
- Modify: `experiments/e15-session-density/rig/points.sh` (new cases behind `E26=1`, after `pin2700`)
- Create: `experiments/e26-clock-cells/extract/midduty.sh` (runs E16's `extract/duty_band.py` for (3%, 5%], widening
  to (2.5%, 6%] below 300 sessions, and writes `corpus-midduty.json`, its sha256 and a `band.json` with session count
  and duty)
- Test: `experiments/e15-session-density/rig/tests/rig.test.sh` (new cases), `experiments/e26-clock-cells/extract/test_midduty.sh`

**Interfaces:**
- Produces:
  - Point `lowduty-pin2700`: lowduty's corpus and template, `E15_P_LIBRARY=$E15_ROOT/src/e24/library/library-pin2700.json`, `E15_P_PIN_KHZ=2700000`, arms `e24-resident e24-sbx e24-lease control`.
  - Point `midduty`: corpus `$E15_ROOT/src/e26/corpus-midduty.json`, the default library and template, the same arms.
  - Both return 1 unless `E26=1` and the fresh-metal profile.

- [ ] **Step 1: Write the failing tests**
  - `points: lowduty-pin2700 under E26=1 sets the pin and the pinned library`
  - `points: midduty under E26=1 names its corpus`
  - `points: both refused without E26`
  - `points: pin2700 and lowduty unchanged with E26=1`: their point_sig is unchanged.
  - `midduty: widens below 300 sessions` (fixture corpus).
- [ ] **Step 2: Run** `bash experiments/e15-session-density/rig/tests/rig.test.sh`. Expected: the new cases FAIL,
  and the old ones PASS.
- [ ] **Step 3: Implement** the two cases and `midduty.sh`.
- [ ] **Step 4: Run** `rig.test.sh` and `test_midduty.sh`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat(e26): points lowduty-pin2700 and midduty`.

### Task 4: The `host` arm

**Files:**
- Create: `experiments/e26-clock-cells/rig/host-exec.sh`: the wrapper, installed as `/srv/e15/e26/shim/bash`.
- Create: `experiments/e26-clock-cells/rig/host-netns.sh`: `up|down|status`; creates the named netns `e26-host`.
- Modify: `experiments/e15-session-density/rig/lib.sh`: the arm `e26-host` behind `E26=1`, with its unit env, binary,
  workspace seeding and banner check.
- Modify: `experiments/e15-session-density/rig/setup.sh`: under `E26=1`, build `e26-worker` from `55236bf`, extract
  the guest rootfs to `/srv/e15/e26/rootfs` (read-only), install the shim.
- Test: `experiments/e26-clock-cells/rig/tests/host.test.sh`

**Interfaces:**
- **The wrapper** is called by the worker as `bash -c CMD`, with cwd `SH_WORKSPACE_ROOT/<session>`. It runs:
  `systemd-run --scope --quiet --slice=e15-host.slice -p CPUQuota=100% -- nsenter --net=/run/netns/e26-host -- unshare -m --fork -- <setup> chroot ROOT /bin/bash -c CMD`.
  `<setup>` binds the session's overlay (lower = rootfs, upper and work = `/srv/e15/e26/upper/<session>`, mounted once per session at `/srv/e15/e26/merged/<session>` when the rung seeds the workspaces, unmounted at its end), mounts a tmpfs `/tmp`, and binds the cwd to `$E26_GUEST_WS`, all in the Exec's own mount namespace. A setup step that fails exits 125 and logs one `e26-host exit=125` line, counted per rung into `host-leftover.json`.
- **The start line.** Before the exec, the wrapper writes one line to `$E26_HOST_LOG`: `e26-host start root=… slice=e15-host.slice quota=100% netns=e26-host ws=… pid=…`.
- `E26_DRYRUN=1` prints the assembled command instead of running it (tests).
- **The unit.** `e26-host` runs `/srv/e15/bin/e26-worker` as root with `PATH=/srv/e15/e26/shim:$PATH`, `SH_WORKSPACE_ROOT=/srv/e15/workspaces/e26-host` and E24's relay settings.
- **Workspace seeding** is a directory copy of the template's workspace per key, before t0 (`cp -a --reflink=auto`).
- **The banner check** passes when the worker's banner shows the workspace root and the first start line shows the
  fields above. On a mismatch, the rung refuses to start (exit 4, E24's code).
- **`E26_GUEST_WS`** is the guest's workspace path. The builder reads it from the guest agent's config in the
  template at Step 1 and pins it in `lib.sh`.
- **The netns:** `host-netns.sh up` creates `e26-host` with loopback only (lo up, no other device), recorded in the
  manifest with `down` as the undo. The VM arms' guests have no network device on this rig, so loopback only is the
  guest's network (SPEC §5 item 2; ruling R16).

- [ ] **Step 1: Read on the rig (read-only)** the guest's workspace path and the egress rule set (none: the guests have
  no network device). Write both into the
  task's commit message and `lib.sh`'s comment.
- [ ] **Step 2: Write the failing tests** (`host.test.sh`, all with `E26_DRYRUN=1` or fakes):
  - `host wrapper: assembles scope, quota, namespaces, overlay, chroot in order`
  - `host wrapper: logs one start line with every field`
  - `host wrapper: refuses without -c` (exit 2)
  - `host wrapper: a killed process group leaves no child`. This one is live, needs root, and is skipped without it. Its unprivileged variant runs the wrapper with fake `systemd-run`, `unshare` and `chroot` that exec through, starts `sleep 3600` via `bash -c`, kills `-pgid`, and waits on the child's exit with `wait`/`tail --pid`, not a poll.
  - `lib.sh: e26-host unit env has the shim first on PATH and the workspace root`
  - `lib.sh: banner check refuses a start line without quota`
- [ ] **Step 3: Run** `bash experiments/e26-clock-cells/rig/tests/host.test.sh`. Expected: FAIL.
- [ ] **Step 4: Implement** the wrapper, the netns script, and the `lib.sh` and `setup.sh` changes.
- [ ] **Step 5: Run** `host.test.sh` and `rig.test.sh`. Expected: PASS. Mutation check: start the command under `setsid`
  (out of the worker's process group), and the kill test fails.
- [ ] **Step 6: Commit** `feat(e26): the no-sandbox host arm`.

### Task 5: Per-core C-states, C1E, per-thread CPU, and occupancy without SMT

**Files:**
- Create: `experiments/e26-clock-cells/rig/cstate.sh`: `start OUT WINDOW_S` and `stop OUT`. Runs
  `turbostat --interval 5 --show Core,CPU,Bzy_MHz,Busy%,POLL%,C1%,C1E%,C6%,CoreTmp,PkgWatt` to `OUT/turbostat.txt`,
  and snapshots every `cpuidle/state*/{name,usage,time,disable}` to `OUT/cpuidle-start.json` and `-end.json`.
- Create: `experiments/e26-clock-cells/rig/c1e.sh`: `status` prints MSR `0x1FC` bit 1 per package (`rdmsr -p`).
  Read-only.
- Create: `experiments/e26-clock-cells/rig/threadcpu.sh`: `start OUT` samples 32 random VM PIDs' `/proc/<pid>/task/*/stat`
  every 60 s to `OUT/threadcpu.jsonl`, logging its own CPU time.
- Create: `experiments/e26-clock-cells/analysis/cstates.py`: `residency(cpuidle_start, cpuidle_end) -> dict[str, float]`
  (each state's share of idle time); `turbostat_cores(path) -> list[dict]`; `thread_split(path) -> dict`
  (`{"guest_s", "vmm_s", "sampler_s"}`; the vCPU threads are named `fc_vcpu*`).
- Modify: `experiments/e15-session-density/rig/rung.sh`: under `E26=1`, start and stop `cstate.sh` and
  `threadcpu.sh` with E24's perf sampler, over the same window.
- Modify: `experiments/e24-density-model/rig/infolib.py` or E15's occupancy code (`rig/sample.sh`): occupancy with
  unpaired `thread_siblings_list`. With no sibling, the lower and upper bounds are the CPU's own busy fraction.
- Test: `experiments/e26-clock-cells/rig/tests/cstate.test.sh`, `experiments/e26-clock-cells/analysis/test_cstates.py`,
  and a new case in `rig.test.sh`.

- [ ] **Step 1: Write the failing tests**
  - `test_residency_shares`: from fixture `usage`/`time` deltas.
  - `test_residency_disabled_state_reads_zero`
  - `test_turbostat_cores_parses_per_core_rows`: uses a fixture captured in E24's power test, `/srv/e15/e24/pwr`, copied into testdata.
  - `test_thread_split_names_vcpu_threads`
  - `test_occupancy_with_unpaired_siblings`: 48 online CPUs, each its own sibling list.
  - `cstate.sh: start then stop writes both snapshots` (fake `E24_SYS`, fake turbostat on PATH)
  - `rung.sh: E26 starts and stops the captures; unset E26 does not`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests, `rig.test.sh` and E24's tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e26): per-core C-state, C1E and per-thread CPU capture`.

### Task 6: Host switches: SMT, cpuidle states, and the pin with offline CPUs

**Files:**
- Create: `experiments/e26-clock-cells/rig/smt.sh`: `status|off|on`. Records the old `smt/control` in
  `$E24_STATE_DIR/e26-smt.prev` and the manifest. `off` is refused while pinned (exit 3: SMT goes off first, §6.3).
  `on` is refused while pinned (exit 3: unpin first).
- Create: `experiments/e26-clock-cells/rig/cstates.sh`: `status|base|deep|shallow`.
  - `deep` disables the states named `POLL`, `C1` and `C1E` on every online CPU; `shallow` disables `C6`; `base`
    restores exactly the recorded values.
  - State names are matched from each `stateK/name`, and an unknown layout exits 5.
  - Each change is recorded in `$E24_STATE_DIR/e26-cstates.prev` and the manifest.
- Modify: `experiments/e24-density-model/rig/turbo.sh`: `pin` and `unpin` skip the policies of offline CPUs
  (`policyN/affected_cpus` all offline), and record only what they wrote. Behaviour with every CPU online is
  unchanged.
- Create: `experiments/e26-clock-cells/rig/hostcheck.sh`: `shipped` exits 0 only when the host is unpinned, SMT is
  on, no cpuidle state is disabled and no `.prev` record is left. Every stage's first step calls it.
- Test: `experiments/e26-clock-cells/rig/tests/switch.test.sh`, and E24's `host.test.sh` must still pass.

- [ ] **Step 1: Write the failing tests** (fake `E24_SYS` trees with 96 CPUs, 48 of them offline in the SMT-off
  cases):
  - `smt: off records and writes; on restores`
  - `smt: off refused while pinned; on refused while pinned`
  - `pin with 48 online CPUs pins every online policy and records only those`
  - `unpin after SMT on restores all 96`: the order is unpin, then SMT on; the 48 policies that were offline were never written.
  - `cstates: deep disables POLL C1 C1E, shallow disables C6, base restores`
  - `cstates: unknown state names exit 5 and change nothing`
  - `stage refuses a host left pinned or with SMT off or a disabled state` (`hostcheck.sh shipped` exits 1, naming what is left)
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the switch tests and E24's `host.test.sh`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e26): SMT and cpuidle switches; pin with offline CPUs`.

### Task 7: The clock-aware model M

**Files:**
- Create: `experiments/e26-clock-cells/analysis/clock-model/fit.py`, `predict.py`, `test_model.py`, and `README.md` (the
  model's form, for the seal)

**Interfaces:**
- Consumes:
  - `experiments/e26-clock-cells/analysis/e24-gap/clock_points.csv` (one row per E24 rung);
  - E24's driver-plan replica (`experiments/e24-density-model/analysis/density-model/schedule/`, Go; called as a
    binary that prints planned busy cores and calls/s for (point, N, seed));
  - E24's per-class N = 1 spread from the calibrations.
- Produces:
  - `fit(points: list[dict]) -> dict`: parameters of three parts:
    - occupancy: active cores = a·planned_busy + b·calls_s, least squares;
    - clock: busy MHz = f1 − c·active_cores − d·calls_s, on A, B and C rows;
    - sharing: tail excess over the clock ratio = g(core_occ), a piecewise-linear fit with a knee, on A′ rows.
  - `predict(params, point: str, arm: str, ladder: list[int], host: dict) -> dict`: `{"n_star", "range": [lo, hi], "label", "n_mem"}`.
  - The CLI writes `predictions-M.json`.
  - The form above is the minimum (SPEC §7). The builder may propose another, written in `README.md`, before the seal.

- [ ] **Step 1: Write the failing tests**
  - `test_fit_recovers_synthetic_parameters`: rows generated from known a, b, c, d and knee; recovered within 1%.
  - `test_predict_uses_planned_inputs_only`: `predict` takes no measured column. Assert its signature and that it never reads `clock_points.csv`.
  - `test_predict_censored_at_ladder_top`
  - `test_in_sample_report_on_e24`: on the real `clock_points.csv`, `predict` for E24 cell A resident returns a range. The values are written to the README as in-sample information; the test asserts only the shape.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(e26): clock-aware model M (unsealed)`.

### Task 8: E26's chain

**Files:**
- Create: `experiments/e26-clock-cells/rig/chain.sh STAGE [ARM...]`
- Test: `experiments/e26-clock-cells/rig/tests/chain.test.sh` (E24's style: fake `rung.sh`, fake switches, fake
  `verdict.py` answers)

**Interfaces:**
- Consumes: E15's `rung.sh ARM N POINT` with seed and warm-up env as E24's chain passes them; Task 2's
  `verdict.py next|range`; Task 6's switches and `hostcheck.sh`; E24's `turbo.sh`, `cap.sh` and `infolib.py clock`;
  E24's `chainlib.py sealed` for seal flags.
- **Stages:**

| stage | host and switches | parts |
|---|---|---|
| `bringup` | full; read-only checks | hashes against E24's bring-up record, kernel hold, volume, the wrapper's live tests, the X1 dry run, `c1e.sh status`, the cpuidle `disable` effect on an idle host, the `midduty` extraction |
| `TA` | full | T's A rungs, seeds 7–9, after one N = 1 check rung per arm |
| `H` | full | `e26-host` calibration, then H's ladder |
| `X1` | full; SMT off, then pin; trap: unpin, then SMT on | SMT-off calibration, its rungs, then the SMT-on baselines (pinned, SMT on) |
| `anchor` | full | the all-core anchor: an N = 1 resident calibration while `stress-ng --cpu 95 --taskset` holds the other CPUs busy (information) |
| `TC` | capped | T's C rungs |
| `X2` | capped; `cstates.sh` per setting; trap: `base` | N = 1 check rung per setting, then 1024 × 2 arms × 2 seeds per setting, with the manipulation check after each rung |
| `D` | capped | `midduty` calibrations, then D's ladders |
| `Cp-smoke` | capped, pinned | the 3072 smoke, resident and sbx, 7200 s, unmeasured |
| `Cp` | capped, pinned; trap: unpin | C′ calibrations, then C′'s ladders after `cprime_sealed` |

- **Halts.** Every stage starts with `hostcheck.sh shipped` (or the stage's own switches already applied by itself)
  and refuses to start an unsealed part's measured rungs (exit 6). On a halt, it writes `$OUT/HALT` and stops.
- **Halt signatures:** a rig error; a clock below 98% of the pin; a failed manipulation check; a resident age check
  failed twice; the N = 1 check rung beyond its threshold; any `none` label not covered by an ack file. Acks follow
  E24's `none-ack-STAGE-ARM` convention.

- [ ] **Step 1: Write the failing tests:**
  - `TA runs seeds 7 8 9 at 160 192 256 and 320 only when 256 did not fail`
  - `X1 trap unpins then turns SMT on after a failed rung`
  - `X2 halts on a failed manipulation check`
  - `Cp refuses measured rungs before cprime_sealed`
  - `every stage refuses a host not shipped`
  - `resident rungs in Cp and D get 7200 s`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the chain tests, then every E24 and E15 rig test. Expected: PASS. Run shellcheck on every new
  script (`/tmp/kagenti/scpkg/shellcheck-v0.11.0/shellcheck`, or the pinned version).
- [ ] **Step 5: Commit** `feat(e26): run chain`.

### Task 9: Predictions file, checker, and the report

**Files:**
- Create: `experiments/e26-clock-cells/predictions.json`. Unsealed template: parts `M`, `T` (T1–T3), `H` (ranges,
  N*, H1–H3), `X1` (X1a, X1b), `X2` (X2a–X2c and the manipulation thresholds), `D`, `Cp`. Seal flags `m_sealed`,
  `full_sealed`, `capped_sealed`, `cprime_sealed`. The N = 1 drift threshold table.
- Create: `experiments/e26-clock-cells/analysis/check_predictions.py` (E24's checker extended to these parts) and
  `results.py`, which writes `results/RESULTS.md` and the figures.
- Test: `test_check_predictions.py`, `test_results.py` with a mini fixture tree under `analysis/testdata/` (built by
  a `make_mini.py` from E24's results-mini plus synthetic E26 rungs).

- [ ] **Step 1: Write the failing tests:**
  - `test_checker_refuses_unsealed_part_scoring`
  - `test_t1_equivalence_scored_per_pair`
  - `test_h_readings_mixed_case`
  - `test_x2_unscored_when_manipulation_fails`
  - `test_m_not_scored_on_T_X2base_X1baseline`
  - `test_report_leads_with_sealed_table_and_labels_unsealed`
  - `test_report_states_resident_is_level_1` (the sentence beside every resident figure)
  - `test_capacity_in_calls_and_cores`: calls/s and work-core-seconds/s at each N_max and N* (§9)
  - `test_p95_ms_per_class_table`
  - `test_anchor_rejudge_is_information`: cell A's and D's rungs re-judged against the `anchor` calibration appear
    in an information section, never in the sealed table
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the whole E26 pytest suite and E24's. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e26): predictions, checker and report`. Push and open the plan-and-code draft PR:
  fork head `pdettori:e26/build`, base `main`, with "Stacked on #67; review only the commits after <spec head>" in
  the body.

### Task 10: Bring-up (rig; needs the user's OK)

- [ ] `sync.sh` stages E26's code. Run `chain.sh bringup`. Record everything in `results/bringup/`.
- [ ] Report to the user: the hash check, the wrapper's live tests, the X1 dry run, the cpuidle and MSR checks, and
  the `midduty` band (session count, duty). Any mismatch stops for a ruling.

### Task 11: Seal M and the full-host predictions (user approval)

- [ ] Run `fit.py` on E24's data and `predict.py` for every part. Write the hand-written predictions for TA, H and X1.
- [ ] Commit unsealed. Ask the user to approve. Then set `m_sealed` and `full_sealed` in a commit of its own
  (`seal(e26): M and the full-host parts`) and push it before any measured rung.

### Task 12: Full host: TA, H, X1, anchor (rig; needs the user's OK)

- [ ] Run `chain.sh TA`, `H`, `X1` and `anchor`, in that order, under a watcher that acknowledges only the halt
  signatures the user pre-approves. Report at each stage boundary.

### Task 13: Cap; capped predictions; TC, X2, D (rig; needs the user's OK, and the reboot's)

- [ ] `cap.sh apply`, reboot, E24's MemTotal and floor checks. Seal `capped_sealed` (TC, X2, D) after the user's
  approval. Run `chain.sh TC`, `X2` and `D`.

### Task 14: C′ (rig; needs the user's OK)

- [ ] Run `chain.sh Cp-smoke` and report the §6.1 checks. Run the C′ calibrations. Write C′'s predictions, get the
  user's approval, seal `cprime_sealed`, then run the C′ ladders. If E27's replay is ready, it runs in this cap
  window (E27 §7).

### Task 15: Uncap and report

- [ ] `cap.sh undo`, reboot, record the host. Restore the apt timers and kernel hold only if E27's replay is done
  (D1).
- [ ] Run `results.py`. Write `results/E26-REPORT.md` (deviations numbered E26-D1, …; the scorecard; "what this
  means for E24"). Pull raw data to `/tmp/kagenti/e26/raw`; the data release needs the user's OK.
