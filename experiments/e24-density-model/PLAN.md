# E24 v0.2 — the host's real session limit — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the code E24 v0.2 needs: the new holds rule, the "what ran out" label, the E24 rig profile for
three arms on current moca main, the host cap and turbo switches, and the run chain. Then run cells A, B and C on
the metal host, each stage with the user's OK.

**Architecture:**
- **Instrument:** E15's driver, rig and analysis (`experiments/e15-session-density/`), extended under the existing
  switch `E24=1`. v0.1's E24 behaviour behind that switch, the `long` point, is replaced.
- **Rig arm names:** `e24-resident`, `e24-sbx` and `e24-lease`, reported as `resident-inf`, `sbx` and `lease`. They
  are new names, so no sealed E15/E16/E17 arm changes meaning.
- **Judging:** each counted rung is judged by a new `judge.py`, the way E17b's squeeze rule is (`ladder.sh`), and the
  climb stops on its verdict.
- **New code** goes under `experiments/e24-density-model/{analysis,rig}`.

**Tech Stack:** Go 1.26 (driver), bash (rig; shellcheck, `rig.test.sh`), Python 3 stdlib plus pytest (analysis),
matplotlib for the figures (Task 11). Moca at one pinned main commit.

**Spec:** `experiments/e24-density-model/SPEC.md` v0.2 (`0bf43dd`, amended `2167f62`). Read it first. Section
numbers below are the spec's.

## Global Constraints

- No change to moca. Every arm runs one moca main commit `E24_MOCA_PIN`, fixed at bring-up (Task 6). Binaries go
  to `-e24` names; the sealed E15/E16/E17 binaries and their hashes are never overwritten.
- No sealed E15/E16/E17 behaviour changes when `E24` is unset. Every rig and driver change is gated: `E24=1` for the
  rig, a default-off flag for the driver. The existing `rig.test.sh` and Go tests pass unchanged.
- Rule constants (§4.1), verbatim: tail slowdown p95 ≤ **1.25** for calls planned ≥ **1000 ms**, per class with
  ≥ **20** such calls, smaller classes pooled; sub-second p95 added (over the class's N = 1 median) ≤ **250 ms**;
  median class pace ≤ 10% (E15 condition 3, unchanged).
- Label constants (§4.2): memory (host) when MemAvailable ≤ floor + **2048 MiB** at any window sample; CPU when the
  mean physical-core occupancy lower bound is ≥ **0.80** or the p95 of `psi_cpu_some_avg10` is ≥ **1.0**.
- Worker settings (§3, §5): `SH_MAX_RUNS=4096`, `WORKER_MAX_CONCURRENT=1024`, `SH_MAX_COMMITTED_MB=4194304`
  except `e24-lease` (MemTotal MiB − 8192), `SH_HOST_MEM_FLOOR_MB=1536`, standby depth 2 in every arm.
- `e24-resident` lease knobs (§5): `SH_LEASE_IDLE_DEFAULT_S=86400`, `SH_LEASE_IDLE_CEILING_S=86400`,
  `SH_LEASE_CACHE_DROP_S=0`, `SH_LEASE_FPR_ORDER=kernel`, `SH_LEASE_RECLAIM_FREE_MB=1`; driver
  `--idle-timeout-s 86400`.
- `e24-lease`: the worker's lease defaults (no `SH_LEASE_*` set), driver `--idle-timeout-s 300`.
- Driver per-call timeout (§3): `max(ceil(dur/1000) + 120, ceil(1.5 × dur/1000))` seconds under `--timeout-factor 1.5`.
- Ladders (§7). A and B: `128 192 256 320 384 448 512 576 640 768 896 1024`, warm-up 1200 s. C:
  `512 768 1024 1280 1536 1792 2048 2560 3072`, warm-up 3600 s, drift repeat 7200 s with K doubled.
- Seeds (D4 b): the last hold and the first failure also run seed 2; a third seed runs on disagreement; the majority
  decides.
- Every host change (cap, turbo, packages) goes in the rig manifest with its undo.
- The repo is public. No internal deployment names in any file; "SBX" as an arm name is fine.
- Commits: `git commit -s`, trailer `Assisted-By: Claude (Anthropic AI) <noreply@anthropic.com>`.
- Tests wait on events, not the clock (moca CLAUDE.md "Tests and time"). The driver fakes already work this way.
- **Rig stages** (Task 12 onward) each need the user's explicit OK before they start.

## Review Focus

1. **A cell whose first failure has no resource behind it.** The ladder must stop with `stopped_by: none` and the
   chain must halt before the next cell (§2 anti-goal). Neither may carry on climbing or print a headline. Test:
   Task 8 `none-label halts chain`.
2. **A resident rung where a lease ended other than by reset** (idle, max_duration, memory_reclaim, or a budget
   eviction). This silently makes resident a partial lease. It must be a rig error, never a verdict. Test: Task 5
   `test_guard_flags_non_reset_end`.
3. **A rung with zero long calls in some class, or no sub-second calls.** The rule must not crash or pass vacuously:
   an empty population means that rule is not judged, and the record says so. Test: Task 3
   `test_empty_populations_are_reported_not_passed`.
4. **Running a cell on the wrong host shape** (capped stage on the full host, or the reverse, for example after a
   reboot that lost the cap). The chain must refuse. Test: Task 10 `host-shape guard`.
5. **A worker that boots with a lease knob silently ignored or clamped** (for example the reclaim-free value
   normalised away). The banner check must refuse to start the driver. Test: Task 7
   `banner mismatch refuses e24-resident`.

---

### Task 1: Driver — relative per-call timeout

**Files:**
- Modify: `experiments/e15-session-density/driver/replay.go:514` (in `runCallIn`), `driver/main.go` (flag), `Config`
  in `replay.go`
- Test: `experiments/e15-session-density/driver/timeout_test.go` (new)

**Interfaces:**
- Produces: `func callTimeoutS(durMs int64, factor float64) uint32`; `Config.TimeoutFactor float64`; flag
  `--timeout-factor` (default 0 = E15's `ceil(dur/1000) + 120`, unchanged).

- [ ] **Step 1: Write the failing test** `TestCallTimeoutS`, table-driven:
  `(0, 0) → 120`, `(1, 0) → 121`, `(240000, 0) → 360`, `(1064000, 0) → 1185`, `(240000, 1.5) → 360`,
  `(1064000, 1.5) → 1596`, `(1416000, 1.5) → 2124`, `(999, 1.5) → 121`.
  Plus `TestDefaultTimeoutUnchanged`: a replay through the existing `fake` with `TimeoutFactor` 0 sends the same
  `TimeoutS` as before for a 90 s call (210).
- [ ] **Step 2: Run** `cd experiments/e15-session-density/driver && go test -run 'TestCallTimeoutS|TestDefaultTimeoutUnchanged' ./...`.
  Expected: FAIL (undefined `callTimeoutS`).
- [ ] **Step 3: Implement** `callTimeoutS` (both terms rounded up to whole seconds; factor ≤ 0 means E15's rule),
  use it at `replay.go:514`, and add the flag with help text "E24: per-call timeout max(planned+120 s, F × planned);
  0 = E15".
- [ ] **Step 4: Run** `go test ./...`. Expected: PASS, every existing test included.
- [ ] **Step 5: Commit** `feat(e24): driver --timeout-factor, relative per-call timeout (SPEC §3)`.

### Task 2: Driver — end a resident lease with reset at session end

**Files:**
- Modify: `driver/lease.go`, `driver/replay.go` (session end path, deferred end flush), `driver/main.go`
- Test: `driver/leasereset_test.go` (new; reuse the fakes in `lease_test.go`/`replay_test.go`)

**Interfaces:**
- Consumes: `(*leaseSession).reset(ctx, client) (*pb.LeaseStatus, error)` (`lease.go:285`), the
  `EndSessionDefer`/`EndSessionRate` machinery (`replay.go`).
- Produces: flag `--lease-end-reset` (valid only with `--lease-mode`; refused otherwise); `Config.Lease.EndReset bool`.
  Each reset appends one line to `OUT/resets.jsonl`: `{"session","t_ms","deferred":bool,"ok":bool,"msg"}`.

- [ ] **Step 1: Write the failing tests**
  - `TestLeaseEndResetOnNaturalEnd`: a session whose trace ends before the run's end sends exactly one
    `LEASE_OP_RESET` on its key before the slot's next session's `set_mode`, and `resets.jsonl` has one line with
    `ok: true` and `deferred: false`.
  - `TestLeaseEndResetDeferredAtRunEnd`: with `EndSessionDefer`, sessions live at the run's end are reset after
    end + grace, in slot order, paced by `EndSessionRate`. The fake's reset channel is the wait; no sleeps.
  - `TestLeaseEndResetFailureRecorded`: a fake reset error gives `ok: false` and the error text in `msg`.
  - `TestLeaseEndResetRequiresLeaseMode`: parsing `--lease-end-reset` without `--lease-mode` returns an error.
  - `TestNoEndSessionInLeaseMode` (existing) still passes: no end-session Exec in lease mode.
- [ ] **Step 2: Run** `go test -run 'LeaseEndReset' ./...`. Expected: FAIL.
- [ ] **Step 3: Implement.** At the point where the E15 path sends `EndSessionCommand`, the lease path with
  `EndReset` calls `reset` instead, through the same immediate/deferred split.
- [ ] **Step 4: Run** `go test ./...`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e24): driver --lease-end-reset, resident lease ends by reset (SPEC §5)`.

### Task 3: The holds rule

**Files:**
- Create: `experiments/e24-density-model/analysis/rule.py`
- Test: `experiments/e24-density-model/analysis/test_rule.py`

**Interfaces:**
- Consumes: `holds.percentile`, `holds.added_ms` and `holds.window_ok_calls` from
  `experiments/e15-session-density/analysis/holds.py` (import by path, as `make_predictions.py` already does).
- Produces:
  `judge_rule(record: dict, calls: list[dict], baseline: dict) -> dict` returning
  `{"holds": bool, "rules": {"no_failures", "no_refusals", "pace", "tail_slowdown", "short_added"}: bool|None,
  "tail": {class_or_"pooled": {"n", "p95"}}, "short": {"n", "p95_ms"}, "worst_tail_p95": float|None,
  "unjudged": [rule names], "e15_condition4": {"p95_excess_ms", "limit_ms", "pass"}}`.
  Constants `TAIL_MAX = 1.25`, `LONG_MS = 1000`, `MIN_CLASS_LONG = 20`, `SHORT_ADDED_MAX_MS = 250`.

- [ ] **Step 1: Write the failing tests** (synthetic calls; baseline `class_medians {"test": 100, "read": 20}`,
  `global_median_ms 50`):
  - `test_slowdown_uses_class_median`: a `test` call, planned 10000, observed 12600 → slowdown 12600/10100.
  - `test_tail_limit_inclusive`: 20 `test` calls at slowdown exactly 1.25 hold; one at 1.2501 among 20 that sets the
    p95 fails `tail_slowdown`.
  - `test_small_classes_pooled`: 19 `vcs` and 19 `build` long calls are judged as one `pooled` group of 38; a class
    with 20 is judged alone.
  - `test_short_added_limit`: sub-second `read` calls with added minus 20 ms at p95 = 250 → pass; 251 → fail.
  - `test_conditions_1_to_3_come_from_record`: `record["conditions"]` with `no_failures` false makes `holds` false,
    whatever the calls.
  - `test_empty_populations_are_reported_not_passed`: no long calls → `rules.tail_slowdown` is None,
    `"tail_slowdown" in unjudged`, and `holds` still follows the other rules. A record with `reason`
    `empty_window` or `corpus_join_miss` → `holds` False with that reason copied.
  - `test_e15_condition4_echoed`: `record["p95_excess_ms"]` and `record["excess_limit_ms"]` are copied, not
    re-derived.
- [ ] **Step 2: Run** `python3 -m pytest experiments/e24-density-model/analysis/test_rule.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `judge_rule`. Slowdown = `observed_ms / (planned_dur_ms − tail_ms + m_class)`, with
  `m_class` the class median or else `global_median_ms`. Long or short is decided on `planned_dur_ms`. Only
  in-window ok calls count. Percentile is `holds.percentile` (nearest rank).
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e24): holds rule, 25% tail and 250 ms short limits (SPEC §4.1)`.

### Task 4: What ran out — the label

**Files:**
- Create: `experiments/e24-density-model/analysis/label.py`
- Test: `experiments/e24-density-model/analysis/test_label.py`

**Interfaces:**
- Consumes: `record.json` fields `refusals_by_reason`, `memory_abort`, `memory_events_window`; `params.json`
  `warmup_s`, `window_s`, `floor_mb`; samples with `t`, `mem_available_kb`, `psi_cpu_some_avg10`, `core_occ_lo`,
  `core_occ_hi` (Task 6).
- Produces: `label(record: dict, params: dict, samples: list[dict]) -> dict` returning
  `{"label": "memory_host"|"memory_budget"|"cpu"|"none", "evidence": {"min_mem_available_mib", "core_occ_lo_mean",
  "core_occ_hi_mean", "psi_cpu_p95", "host_cpu_mean", "refusals_by_reason"}}`. Only window samples
  (`warmup_s ≤ t ≤ warmup_s + window_s`) count.

- [ ] **Step 1: Write the failing tests**:
  - `test_host_floor_refusal_is_memory_host`: `refusals_by_reason {"host-memory": 1}` gives `memory_host`.
  - `test_oom_or_abort_or_events_is_memory_host`: each of `oom_kill`, `memory_abort` true, and
    `memory_events_window.max > 0` gives `memory_host`.
  - `test_near_floor_is_memory_host`: a sample at `(1536 + 2048) × 1024` kB is memory; at +1 kB above that, not.
  - `test_budget_refusal_is_memory_budget`: `{"memory-budget": 3}` with MemAvailable far from the floor gives
    `memory_budget`; with a host-floor refusal as well it gives `memory_host` (host wins).
  - `test_cpu_by_occupancy_or_psi`: a mean `core_occ_lo` of 0.80 gives `cpu`, 0.7999 does not. A PSI p95 of 1.0
    gives `cpu`.
  - `test_none`: none of the above gives `none`, and the evidence is still filled.
  - `test_samples_outside_window_ignored`: a near-floor sample at `t < warmup_s` does not count.
- [ ] **Step 2: Run** `python3 -m pytest experiments/e24-density-model/analysis/test_label.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `label`. Order: memory_host, then memory_budget, then cpu, then none.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e24): what-ran-out label (SPEC §4.2)`.

### Task 5: The rung judge, with the resident guard

**Files:**
- Create: `experiments/e24-density-model/analysis/judge.py` (CLI: `judge.py RUNG_DIR ARM`)
- Test: `experiments/e24-density-model/analysis/test_judge.py`, fixture `analysis/testdata/rung-min/` (a trimmed
  real rung: record.json, params.json, calls.jsonl, samples.jsonl, baseline.json path, resets.jsonl)

**Interfaces:**
- Consumes: `judge_rule` (Task 3), `label` (Task 4); the rung dir's `record.json`, `params.json`, `calls.jsonl`,
  `samples.jsonl` (or `.gz`), `resets.jsonl`; the baseline path in `params.json` (as `record.py` reads it).
- Produces: `RUNG_DIR/e24-verdict.json` =
  `{"holds", "rule": <judge_rule>, "label": <label> | null (only when holds is false), "guard": {"ok",
  "lease_ends": {reason: delta}, "budget_evictions_delta", "resets_failed"}, "rig_error": str|null}`.
  Exit 0 when a verdict was written (hold or fail); exit 3 on a rig error (guard tripped, unreadable inputs).
  `def resident_guard(samples: list[dict], resets: list[dict]) -> dict`.

- [ ] **Step 1: Write the failing tests**:
  - `test_guard_flags_non_reset_end`: for `e24-resident`, a `worker.leaseEnds` delta (first to last sample) of
    `{"idle": 1}`, `{"memory_reclaim": 1}` or `{"max_duration": 1}`, or a `budgetEvictions` delta of 1 → `guard.ok`
    false, `rig_error` set, exit 3. `{"reset": 40}` is fine.
  - `test_guard_flags_failed_reset`: a `resets.jsonl` line with `ok: false` → rig error.
  - `test_guard_not_applied_to_lease_and_sbx`: the same deltas for `e24-lease` are recorded, not judged.
  - `test_fixture_verdict`: on `rung-min`, `e24-verdict.json` has `holds` equal to the hand-computed value and a
    `label` only when it fails.
- [ ] **Step 2: Run** `python3 -m pytest experiments/e24-density-model/analysis/test_judge.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `judge.py`.
- [ ] **Step 4: Run** all analysis tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e24): rung judge with the resident lease guard (SPEC §5)`.

### Task 6: Sampler — physical-core occupancy; perf on every rung

**Files:**
- Modify: `experiments/e15-session-density/rig/sample.sh` (new fields under `E24=1`; schema comment), `rig/rung.sh`
  (start `experiments/e16-low-duty/rig/perfsample.sh` over the window when `E24=1`, as `rung-perf.sh` does)
- Test: `experiments/e15-session-density/rig/tests/rig.test.sh` (new cases, with a fake `/proc/stat` and a fake
  `$E15_SYS/devices/system/cpu/cpu*/topology/thread_siblings_list`)

**Interfaces:**
- Produces: sample fields `core_occ_lo` and `core_occ_hi` (0..1, absent on the first sample). From per-CPU
  `/proc/stat` busy deltas b_i: per core, lo = max(b_a, b_b) and hi = min(1, b_a + b_b); averaged over cores. Env
  `E15_SYS` (default `/sys`) for the topology root. `perf.jsonl` in every E24 rung dir.

- [ ] **Step 1: Write the failing rig tests**:
  - `sample core occupancy`: 4 CPUs as 2 cores (siblings 0,2 and 1,3) with busy deltas 1.0, 0.0, 0.0, 0.0 →
    `core_occ_lo` 0.5, `core_occ_hi` 0.5. With 0.5, 0.5, 0.5, 0.5 → lo 0.5, hi 1.0.
  - `sample unchanged without E24`: with `E24` unset, the golden sample line is byte-identical to the existing
    golden.
  - `rung starts perfsample under E24`: rung.sh in test mode launches `perfsample.sh` with START_DELAY_S = warm-up
    and WINDOW_S = window.
- [ ] **Step 2: Run** `bash experiments/e15-session-density/rig/tests/rig.test.sh`. Expected: the new cases FAIL.
- [ ] **Step 3: Implement** (an awk pass over `/proc/stat` cpuN lines, keeping the previous sample's counters as
  sample.sh does for the host total).
- [ ] **Step 4: Run** `rig.test.sh` and `shellcheck` on the changed scripts. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(e24): physical-core occupancy in samples, perf on every rung (SPEC §3, §4.2)`.

### Task 7: Rig profile — E24 arms, points, worker env, banner checks

**Files:**
- Modify: `experiments/e15-session-density/rig/lib.sh` (`worker_env`, `stock_worker_bin`, `null_bin`,
  `stock_stamp`, `E15_ARMS`), `rig/points.sh` (the `E24=1` block), `rig/rung.sh` (driver flags, banner checks),
  `rig/setup.sh` (build the `-e24` binaries at `E24_MOCA_PIN`)
- Test: `rig/tests/rig.test.sh` (new cases)

**Interfaces:**
- Produces:
  - Under `E24=1`, `e15_point_arms default` and `e15_point_arms lowduty` both return
    `e24-resident e24-sbx e24-lease control`. The `long` handling of v0.1 is removed.
  - `worker_env e24-*` writes §3's settings and §5's per-arm knobs (Global Constraints).
  - Binaries: `microvm-worker-e24`, `null-responder-e24`, `e15-driver-e24`, plus the relay at the same pin, stamp
    `go-stock-e24`.
  - Driver flags: `--timeout-factor 1.5` and `--end-session-defer` for every e24 arm.
    - `e24-resident`: `--lease-mode --lease-end-reset --idle-timeout-s 86400`.
    - `e24-lease`: `--lease-mode --idle-timeout-s 300`.
    - `e24-sbx`: no lease flags.
  - `E15_LADDER_EXTRA="1280 1536 1792 2048 2560 3072"` under `E24=1`, so cell C's rungs are on the ladder.

- [ ] **Step 1: Write the failing rig tests**:
  - `worker_env e24-resident`: the file contains every Global Constraints line for it, including
    `SH_LEASE_RECLAIM_FREE_MB=1`, `SH_MAX_COMMITTED_MB=4194304` and `SH_STANDBY_DEPTH=2`.
  - `worker_env e24-lease`: `SH_MAX_COMMITTED_MB` = fake MemTotal MiB − 8192, and no `SH_LEASE_` line.
  - `worker_env e24-sbx`: 4194304, no `SH_LEASE_` line.
  - `banner mismatch refuses e24-resident`: a fake worker banner with `lease_reclaim_free=5120MiB` (or
    `lease_cache_drop=30s/…`, `lease_fpr_order=4`, `lease_idle=30m0s/30m0s`) makes rung.sh die before the driver
    starts. The exact expected banner is
    `lease_idle=24h0m0s/24h0m0s … lease_reclaim_free=1MiB lease_cache_drop=off/… lease_fpr_order=kernel`.
  - `e24-lease banner`: lease defaults are accepted, with `lease_fpr_order=4` and `lease_cache_drop=30s/…`.
  - `driver flags per e24 arm`: the dry-run command line matches the Interfaces list.
  - `E24 unset unchanged`: the existing golden worker.env files and driver command lines are byte-identical.
- [ ] **Step 2: Run** `rig.test.sh`. Expected: the new cases FAIL.
- [ ] **Step 3: Implement** in the four scripts, following the `E17B=1` pattern for binaries and stamps.
- [ ] **Step 4: Run** `rig.test.sh` and shellcheck. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(e24): rig profile for the e24 arms on moca main (SPEC §3, §5)`.

### Task 8: Ladder — climb and stop on the E24 verdict

**Files:**
- Modify: `experiments/e15-session-density/rig/ladder.sh` (an `E24=1` hook beside the squeeze hook)
- Test: `rig/tests/rig.test.sh`

**Interfaces:**
- Consumes: `judge.py RUNG_DIR ARM` (Task 5), staged at `$E15_ROOT/src/e24/analysis/judge.py`.
- Produces: `ladder.json` gains `"e24": {"n_max", "stopped_at", "stopped_by": "fail"|"none"|"top_of_ladder",
  "label", "rungs": [{"n", "holds", "label", "worst_tail_p95", "dir"}]}`. Stopping at a first failure labelled
  `none` sets `stopped_by: none`, and ladder.sh exits 4 so the chain halts. A judge exit 3 is a rig error: the ladder
  dies, as for E15's rig errors. E15's own holds/n_max are still recorded beside it.

- [ ] **Step 1: Write the failing rig tests** (with `E15_RUNG` and a stub judge):
  - `e24 climb stops at first fail`: verdicts hold, hold, fail(cpu) → `n_max` = the second N,
    `stopped_by: fail`, label cpu, exit 0.
  - `none-label halts chain`: hold, fail(none) → `stopped_by: none`, exit 4.
  - `top of ladder censored`: every rung holds → `stopped_by: top_of_ladder`, `n_max` = top.
  - `judge rig error kills ladder`: stub judge exit 3 → ladder dies non-zero and writes no `e24.n_max`.
  - `repeat rule still applies`: `repeat_required` true re-runs the rung, and only the repeat is judged.
- [ ] **Step 2: Run** `rig.test.sh`. Expected: FAIL.
- [ ] **Step 3: Implement** the hook.
- [ ] **Step 4: Run** `rig.test.sh` and shellcheck. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(e24): ladder climbs and stops on the E24 verdict (SPEC §4, §7)`.

### Task 9: Host switches — memory cap and turbo

**Files:**
- Create: `experiments/e24-density-model/rig/cap.sh` (`check | apply | verify | undo`),
  `experiments/e24-density-model/rig/turbo.sh` (`status | off | on`)
- Test: `experiments/e24-density-model/rig/tests/host.test.sh` (fake roots: `E24_SYS`, `E24_PROC`, `E24_ETC`; a
  fake `numactl` and `update-grub` on PATH)

**Interfaces:**
- Produces:
  - **cap.sh check** fails unless `numactl -H` reports `available: 1 nodes`.
  - **cap.sh apply** writes `$E24_ETC/default/grub.d/99-e24-mem-cap.cfg` with
    `GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT mem=192G"`, runs `update-grub`, and appends to the
    manifest: the file, its undo, and "reboot required". It does not reboot. The controller reboots after the user's
    OK.
  - **cap.sh verify** passes when `/proc/cmdline` has `mem=192G` and MemTotal is between 180 and 192 GiB. It prints
    MemTotal.
  - **cap.sh undo** removes the file and runs `update-grub`.
  - **turbo.sh off** needs `scaling_driver` = `intel_pstate`, writes 1 to `intel_pstate/no_turbo`, and records the
    old value in the manifest. Otherwise it exits 5 with "pin the frequency with cpupower (SPEC §9)".
  - **turbo.sh on** restores the recorded value.
  - **status** prints the driver, `no_turbo` and MemTotal.

- [ ] **Step 1: Write the failing tests**: `check refuses two nodes`; `apply writes cfg and manifest, no reboot`;
  `verify accepts 188 GiB with mem=192G, refuses 377 GiB`; `undo removes cfg`; `turbo off/on round-trip restores
  prior value`; `turbo off refuses acpi-cpufreq with exit 5`.
- [ ] **Step 2: Run** `bash experiments/e24-density-model/rig/tests/host.test.sh`. Expected: FAIL.
- [ ] **Step 3: Implement** both scripts (`set -euo pipefail`, `sudo -n` only on real roots).
- [ ] **Step 4: Run** the tests and shellcheck. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(e24): host memory cap and turbo switches with manifest undo (SPEC §6, §9)`.

### Task 10: The run chain

**Files:**
- Rewrite: `experiments/e24-density-model/rig/chain.sh`
- Rewrite: `experiments/e24-density-model/rig/tests/chain.test.sh`
- Keep: `rig/sync.sh` and `rig/pull.sh` (adjust only the staged paths if needed)

**Interfaces:**
- Consumes: `ladder.sh`, `baseline.sh`, `rung.sh` (E15 rig, `E24=1`), `cap.sh verify`, `turbo.sh`,
  `$OUT/binaries.sha256` (written at bring-up by `chain.sh bringup`), `predictions.json`.
- Produces: `chain.sh STAGE [ARM...]` with these stages:

  | stage | host | does |
  |---|---|---|
  | `bringup` | full | builds `-e24` at `E24_MOCA_PIN`; writes `binaries.sha256` |
  | `smoke` | full | `rung.sh ARM 8 default`, tag `e24smoke`, per arm |
  | `cal-full` | full | `baseline.sh default ARM`, per arm |
  | `A` | full | default ladders, 3 arms, with seeds |
  | `freq` | full | turbo off; `baseline.sh default e24-resident` (tag `noturbo`); rungs 160 and 256; turbo on |
  | `Ap` | full | cell A′ (SPEC §6, revised 2026-12-22 and 2026-12-22b) at its own point `pin2700` (default's corpus and template, `library/library-pin2700.json`; rung.sh runs it only while pinned): `turbo.sh pin 2700000`; `baseline.sh pin2700 ARM`, 3 arms (live `pinned`); the `ap_sealed` check; ladders at `pin2700`, 3 arms, tag prefix `p`, with seeds, a clock check after every rung (HALT below 98% of the pin); `turbo.sh unpin`. Writes nothing of the default point (R31); shares no step with `freq`. Before its first run after the stopped 2026-12-22 run: `rig/ap-restore-default.sh` (`--dry-run` first) |
  | `cal-capped` | capped | `baseline.sh default e24-resident`; `baseline.sh lowduty ARM`, 3 arms |
  | `B` | capped | default ladder, `e24-resident` only, with seeds |
  | `C` | capped | lowduty ladders, 3 arms, warm-up 3600, with seeds |

  - Guards, each a refusal with exit 2:
    - `binaries.sha256` mismatch before every stage after `bringup`;
    - `predictions.json` `"sealed": true` before `A`, `freq`, `B` and `C` (for `B` and `C`, the capped predictions'
      block);
    - **host shape**: `A`, `freq` and `cal-full` need MemTotal > 300 GiB; `cal-capped`, `B` and `C` need
      `cap.sh verify` to pass.
  - **Seeds:** after a ladder, re-run the last hold and the first fail with `E15_SEED=2 E15_LADDER_TAG=s2` (via
    `E15_LADDER_RUNGS`), and seed 3 on disagreement; the majority sets `n_max`. Written to
    `$OUT/STAGE-ARM-seeds.json`.
  - **Start rung:** for each cell × arm, two rungs below the low end of its sealed range (§7), read from
    `predictions.json`. `E15_LADDER_RUNGS` is the cell's ladder (Global Constraints) from that rung up.
  - **Control (A2):** stages `A` and `C` end with `rung.sh control TOP POINT`, with TOP the cell's highest rung run.
  - A ladder exit 4 (`none`) halts the chain with `E24 STAGE ARM HALT none` and runs nothing after it.
  - Output: one `E24 <stage> <arm> …` line per step, and a `.done` file per (stage, arm) so a rerun skips finished
    steps.

- [ ] **Step 1: Write the failing tests** (stub commands through `E24_RUNG`, `E24_LADDER`, `E24_BASELINE`,
  `E24_CAP`; a fake meminfo): `host-shape guard` (A on 188 GiB refused; C on 377 GiB refused); `seal guard`;
  `sha guard`; `seed majority` (s1 hold, s2 fail, s3 hold → hold); `none halts chain`; `rerun skips done`;
  `start two rungs below the sealed range` (range 448–512 in cell A → the first rung run is 320); `control at the top`.
- [ ] **Step 2: Run** `bash experiments/e24-density-model/rig/tests/chain.test.sh`. Expected: FAIL.
- [ ] **Step 3: Implement** `chain.sh`.
- [ ] **Step 4: Run** the tests and shellcheck. Expected: PASS, clean.
- [ ] **Step 5: Commit** `feat(e24): run chain for cells A, B, C, the frequency check and seeds (SPEC §8)`.

### Task 11: Predictions file and results report

**Files:**
- Replace: `experiments/e24-density-model/analysis/make_predictions.py` and its test with `check_predictions.py` /
  `test_check_predictions.py`. v0.1's `predictions.json` is moved to `results/v0.1/predictions.json` (history).
- Create: `experiments/e24-density-model/analysis/results.py`, `test_results.py`
- Create: `experiments/e24-density-model/predictions.json` (hand-written from the calibration, `"sealed": false`)

**Interfaces:**
- Produces:
  - `check_predictions(pred: dict, ladders: dict) -> list[str]` (empty means valid). Each cell × arm needs a range
    of contiguous ladder rungs and a label from §4.2's set. It also requires the §9 prediction and §10.1's three
    claims. The file has two sets with the same `cells` shape: the hand-written one at the top level and the
    resource model's under `"model"` (cells A and C, plus `"crossover_duty"`), SPEC §10.2. Both are validated.
  - `results.py RUNS_DIR OUT_DIR` writes:
    - `RESULTS.md`, opening with the headline table: cell, arm, N_max (≥ when censored), what ran out, host CPU,
      `core_occ_lo`/`hi`, MemAvailable at the first failure;
    - a per-rung table with:
      - the E15 condition-4 column;
      - distinct-trace share and replayed duty (median), computed as E16's `analysis/results.py` does;
      - the guard block's `lease_ends` and `budget_evictions_delta` for every arm (§12: lease evictions);
      - **memory per session**: summed live-VM memory ÷ N, and standby VM memory as a separate column. Standby and
        session VMs are told apart by cgroup through the worker log's restore events, as E16's `vm_age.py` does
        (SPEC §11);
    - for cell A, the slowdown of calls ≥ 30 s, `e24-sbx` against `e24-resident` at equal host CPU, as E15 metal's
      `results/metal/compare_slowdown.py` tabulates (SPEC §11);
    - VM memory against age for every cell C rung, through E16's `analysis/vm_age.py`;
    - one figure per cell, `fig-cell-{A,B,C}.png`: p95 tail slowdown with the 1.25 line, host CPU, occupancy and
      MemAvailable against N.
  - It scores each prediction as in or out, giving the signed ladder steps when out, **for each set separately**
    (hand-written, then model), in two tables. The model's crossover duty is scored against the B and C labels
    (SPEC §10.2).

- [ ] **Step 1: Write the failing tests**: `test_range_must_be_contiguous`; `test_label_must_be_known`;
  `test_requires_section10_claims`; `test_headline_marks_censored` (a top-of-ladder cell renders `≥ 1024`);
  `test_score_out_of_range_steps`; `test_rung_table_has_guard_and_duty_columns`;
  `test_memory_per_session_separates_standbys` (two session VMs of 100 MiB and one standby of 50 MiB at N = 2 →
  100 MiB per session, 50 MiB standby); `test_two_prediction_sets_scored_separately`;
  `test_model_set_validated` (a model range that is not contiguous is an error).
- [ ] **Step 2: Run** `python3 -m pytest experiments/e24-density-model/analysis -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Before writing the figure code, load the `dataviz` skill.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(e24): predictions check and results report (SPEC §10, §11)`.

### Task 11a: The resource-level density model

**Files:**
- Create: `analysis/density-model/resource.py`, `analysis/density-model/test_resource.py`,
  `analysis/density-model/resource-params.json`
- Modify: `analysis/density-model/README.md` (a section on the resource model; v0.1's tail model is unchanged)

**Interfaces:**
- Consumes: `population.run_schedule(corpus_path, n, seed, warmup_s, window_s)` and
  `population.evaluate(sends, index, cpu_ms, warmup_s, window_s, life_core_s=…, idle_t_s=…)` (its `busy_cores`,
  `held_vms` and `running`), and `inputs.load_corpus`, `inputs.index_corpus`, `inputs.class_ratios`, `inputs.cpu_fn`.
- Produces:
  - `demand(corpus_path, arm, warmup_s, window_s, n_probe=256, seed=1, params=…) -> {"cores_per_session",
    "held_per_session", "calls_per_s_per_session"}`, from one probe schedule at N = `n_probe`.
    - `e24-resident`: `idle_t_s` = ∞, `life_core_s` 0.
    - `e24-lease`: `idle_t_s` 300 and lifecycle CPU on cold restarts.
    - `e24-sbx`: held = `running` ÷ N, `life_core_s` = `params["life_core_s"]["e24-sbx"]`.
  - `n_cpu(cores_per_session, c_cpu) -> float`, which is c_cpu ÷ cores_per_session.
  - `n_mem(mem_total_mib, reserve_mib, floor_mib, standby_mib, m_vm_mib, held_per_session) -> float`.
  - `predict(cell, arm, demand_, params, mem_total_mib, ladder) -> {"n_cpu", "n_mem", "range": [lo, hi],
    "label": "cpu"|"memory_host"}`. lo is the largest ladder rung ≤ min(n_cpu, n_mem); hi is the next rung.
  - `crossover_duty(demand_resident, point_duty, params, mem_total_mib) -> float`: the duty d* at which
    n_cpu = n_mem for `e24-resident`, with the work share scaled by d / point_duty.
  - CLI: `resource.py --params resource-params.json --corpus-default C1 --corpus-lowduty C2 --mem-full MIB
    --mem-capped MIB --out model.json` writes the `"model"` block of `predictions.json` (Task 11's schema).
  - `resource-params.json` holds the sealed parameters:
    - `"c_cpu": 48`, `"floor_mib": 1536`, `"reserve_mib": 8192`, `"standby_depth": 2`;
    - `"life_core_s": {"e24-sbx": 0.031, "e24-lease": 0.031, "e24-resident": 0}`;
    - `"m_vm_mib"` per arm and `"standby_mib"`, as `null` until Task 13 fills them from the calibration.
    The CLI refuses any `null`.

- [ ] **Step 1: Write the failing tests**:
  - `test_n_cpu`: (0.1 cores, 48) → 480.
  - `test_n_mem`: (192 × 1024, 8192, 1536, 2 × 150, 150, 1.0) → (196608 − 8192 − 1536 − 300) ÷ 150 = 1242.4.
  - `test_predict_label_and_range`: n_cpu 480, n_mem 1242 on the A/B ladder → range [448, 512], label cpu. n_cpu
    3000, n_mem 1242 on the C ladder → [1024, 1280], label memory_host.
  - `test_crossover_duty`: cores 0.1 at duty 9.54% and n_mem 1242 → d* = 9.54 × 480 ÷ 1242 ≈ 3.69%.
  - `test_held_fraction_by_arm`, on a synthetic two-call session (call 10 s, gap 600 s, call 10 s, through a fake
    `run_schedule`): resident held = 1 per session, lease < 1 and > sbx, sbx ≈ running share.
  - `test_cli_refuses_null_params`.
- [ ] **Step 2: Run** `python3 -m pytest analysis/density-model/test_resource.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `resource.py`. The existing `model.py`, `fit.json` and v0.1 tests stay unchanged.
- [ ] **Step 4: Run** `python3 -m pytest analysis/density-model -q`. Expected: PASS, v0.1's tests included.
- [ ] **Step 5: Commit** `feat(e24): resource-level density model, N = min(N_cpu, N_mem) (SPEC §10.2)`.

### Task 12: Bring-up, smoke and full-host calibration (rig; needs the user's OK)

- [ ] **Step 1:** Pick `E24_MOCA_PIN` = current `upstream/main` of rossoctl/moca. Record it in SPEC §5's table and in
  `results/e24-manifest.md`.
- [ ] **Step 2:** `rig/sync.sh`, then on the rig `chain.sh bringup`. Expected: `binaries.sha256` written; the worker
  banner for `e24-resident` matches Task 7's expected string. If the worker refuses `SH_LEASE_RECLAIM_FREE_MB=1`,
  stop for a user ruling.
- [ ] **Step 3:** `chain.sh cal-full`. Expected: three `baseline.json` files at default, no class undercovered, and
  every calibration rung's guard ok (`judge.py --guard-only`).
- [ ] **Step 4:** `chain.sh smoke` (after the calibration: rung.sh needs a baseline, ruling R8). Expected: each arm
  completes N = 8. `e24-resident` window calls and p95 are within E15's N = 8 spread (§5). The `e24-resident` judge
  guard is ok: leaseEnds only `reset`. Check one real worker.log's `lease start`/exec lines against results.py's
  VM-identity parser (ruling R14), and that the first `pull.sh` passes its leak scan.
- [ ] **Step 5:** `rig/pull.sh`; commit the small files under `results/`:
  `data(e24): v0.2 bring-up, smoke and full-host calibration`.

### Task 13: Predictions and the seal (user approval)

- [ ] **Step 1:** Write `predictions.json` from the calibration, E15 and E16 (§10.1): cell A ranges and labels for 3
  arms, the §9 prediction, cell B within one rung of A, cell C (resident memory, sbx and lease ≥ 2 rungs more).
- [ ] **Step 1b:** Fill `resource-params.json`'s `m_vm_mib` and `standby_mib` from the smoke and calibration rungs
  and E16/E21 data, with each source named in the file. Run `resource.py` (Task 11a) for cell A, and merge its output as the
  `"model"` block (§10.2). The model's cell C and crossover duty follow in Task 15 step 2 from the measured capped
  MemTotal (rulings R24, R25). Commit the model code state and the parameters
  in the same commit as, or before, the unsealed predictions. Run `check_predictions.py`. Expected: no errors.
- [ ] **Step 2:** Commit unsealed: `docs(e24): v0.2 predictions, UNSEALED draft for the user's approval`.
- [ ] **Step 3:** After the user approves, set `"sealed": true` (both sets seal together), commit
  `docs(e24): seal v0.2 predictions`, and stage it to the rig.

### Task 14: Cell A and the frequency check (rig; needs the user's OK)

- [ ] **Step 1:** `chain.sh A`. Expected: three ladders with `e24.stopped_by` of `fail` or `top_of_ladder`, plus seeds
  files. On `HALT none`, stop and investigate (§2) before anything else.
- [ ] **Step 2:** `chain.sh freq`. Expected: turbo restored afterwards (`turbo.sh status` matches the manifest).
- [ ] **Step 3:** Pull and commit: `data(e24): cell A and the frequency check`.

### Task 15: Capped host, cells B and C (rig; needs the user's OK at each reboot)

- [ ] **Step 1:** `cap.sh check`, then `cap.sh apply`; reboot with the user's OK; `cap.sh verify`. Expected: MemTotal
  about 188 GiB, `mem=192G` in the cmdline.
- [ ] **Step 2:** `chain.sh cal-capped`. Then write the capped predictions block (if not sealed in Task 13), get the
  user's approval and seal, as in Task 13.
- [ ] **Step 3:** `chain.sh B`, then `chain.sh C`.
- [ ] **Step 4:** `cap.sh undo`; reboot with the user's OK; `cap.sh status` shows the full MemTotal. Record the host
  as returned in the manifest.
- [ ] **Step 5:** Pull and commit: `data(e24): cells B and C on the capped host`.

### Task 16: Report

- [ ] **Step 1:** `results.py` over the pulled runs. Expected: `RESULTS.md` and three figures.
- [ ] **Step 2:** Add the note at the top of `experiments/e15-session-density/results/metal/RESULTS-METAL.md`: E15's
  128 answers "no slower than idle"; the host's capacity is in E24 `RESULTS.md`.
- [ ] **Step 3:** Commit `docs(e24): v0.2 results`. Push and open a PR only with the user's OK.
