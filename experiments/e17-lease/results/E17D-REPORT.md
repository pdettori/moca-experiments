# E17d report — what does `lease+processes` cost, and what does it save?

Date: 2026-12-02. Spec: `experiments/e17-lease/SPEC.md` v0.10 §14. Plan: `PLAN-E17D.md`. Predictions:
`predictions-e17d.json`, sealed 2026-11-30 (`6b9d655`, code `a9a11a22`), with deviations E17D-D1 to D4. Rig:
the deployment's metal host (72 cores, 754 GiB; E17D-D1), profile `fresh-metal`, 1024 MiB guests. Code under
test: moca `a9a11a22` (level 2: `lease+processes`, `process_start` and the process kinds; #1026, #1027). Arms:
`sbx` (per-`Exec`), `ship-300` (lease, idle 300 s) and `ship-300-l2` (lease+processes, the same worker env).
Level 2's policy flip is planned for moca v0.13.0: v0.12.0 allows level 1 only, so this report is level 2's
input to its security review, not a claim that it ships.

E17d sizes level 2's latency case on what moca implements (SPEC §14): a persistent interpreter started with
`process_start` and queried over a workspace unix socket, against level 1 and per-`Exec`, at N = 1 and
N = 128 on `pycache-l2`. It also measures what the server costs in memory and restarts, and checks the
level-2 lease ends. moca ADR-0048 decision 19 asks for exactly this before level 2's security review.

**Verdict: pass.** L2a, L2b, L2c and L2d all hold, at N = 1 and N = 128, on the mode moca implements at
`a9a11a22` (`lease+processes`), whose policy flip is planned for v0.13.0. The chain ended 2026-12-02
00:59 UTC; its `verdict.json` judges the sealed predictions as written, and every threshold it reads is
the file's.
written, and every threshold it reads is the file's.

## 1. What ran

| Step                   | Rungs                                                                                                                                                                                                                                                                                                              | Notes                                                 |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------- |
| Bring-up (Task 9)      | snapshot `e17d-a9a11a22-1024` (1024 MiB, `lease-v1`, `lease-processes-v1`, `balloon-fpr-v1`); `TestGateLease` at the pin, **15 of 16** (`TestGateLeaseIdleCacheDrop/off` fails on a writeback race in its control, and passes isolated: moca#1048); smoke (3 arms); socket check; E17 templates (D=64/192/256/768) | On the **SBX0 metal host**, not the AWS rig (E17D-D1) |
| Calibration (pre-seal) | N = 1 probes and baselines, three arms; the N = 128 memory check                                                                                                                                                                                                                                                   | Found and fixed two build gaps (E17D-D2, D3)          |
| Seal (2026-11-30)      | `predictions-e17d.json`, user-approved as drafted; corpus accepted as generated (E17D-D4)                                                                                                                                                                                                                          | L2a–L2d fixed before any measured rung                |
| Latency (L2a, L2b)     | N = 1 seal seeds (4 per arm) and N = 128, three arms, `pycache-l2`                                                                                                                                                                                                                                                 | complete                                              |
| Squeeze (reported)     | baselines; `ship-300` climb to N = 56 and `ship-300-l2` to N = 48 under `MemoryMax` 24576 MiB                                                                                                                                                                                                                      | level 1 stops at 56, level 2 at 48 (`reclaim_rate`)   |
| Verdict                | `verdict_e17d.py` over the rung tree, 2026-12-02 00:59 UTC                                                                                                                                                                                                                                                         | pass                                                  |

The rig ran from 2026-11-25 to 2026-12-02, about 7 days of wall clock: bring-up and calibration
across the SBX0 upgrade's week, then 30 hours of measured rungs and the two squeeze climbs.

## 2. Criteria (SPEC §14.4, as sealed)

|     | Criterion                                                                       | Result                                                          |
| --- | ------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| L2a | warm `py_requery` gain ≥ 0.80 vs `sbx`, ≥ 0.70 vs `ship-300`, N = 1 and N = 128 | **pass**: 0.952 / 0.945 at N = 1, 0.952 / 0.946 at N = 128      |
| L2b | warm `py_refit` gain ≥ 0.20 vs `sbx`, same rungs                                | **pass**: 0.310 at N = 1, 0.339 at N = 128                      |
| L2c | N = 128: no `l2srv` OOM kill, ≤ 1% server-lost restarts                         | **pass**: 0 OOM kills, 0 server-lost of 441 live re-queries     |
| L2d | every judged end: one notice naming `l2srv`, no lease-end-sync line             | **pass**: 338 judged ends over 5 rungs, 0 failing, 0 sync lines |

Every threshold and minimum is the sealed `predictions-e17d.json`'s; the verdict reads nothing from
code. Both N = 1 and N = 128 were gated, and both held.

## 3. Latency (L2a, L2b)

Medians of in-window successful calls that were not restarts; `sbx` gives its all-call median.

| Class        | N   | `sbx`          | `ship-300`     | `ship-300-l2`  | Gain vs `sbx` | Gain vs level 1 |
| ------------ | --- | -------------- | -------------- | -------------- | ------------- | --------------- |
| `py_requery` | 1   | 8000 ms (24)   | 6975 ms (24)   | 386 ms (20)    | 0.952         | 0.945           |
| `py_requery` | 128 | 8961 ms (524)  | 8022 ms (529)  | 429 ms (415)   | 0.952         | 0.946           |
| `py_refit`   | 1   | 24885 ms (8)   | 23735 ms (8)   | 17161 ms (7)   | 0.310         | 0.277           |
| `py_refit`   | 128 | 31262 ms (232) | 29845 ms (230) | 20657 ms (183) | 0.339         | 0.308           |

The E17a spike predicted 96% and 36% with a hand-started server in a resident patch; the shipped mode
gives 95% and 31–34% with a `process_start` server in a real `lease+processes` lease. A re-query of
loaded state is about 20× faster than per-`Exec` and about 19× faster than level 1. A plain short
command is unaffected: `py_short` at level 2 is within 2% of level 1 at N = 1 and about 6% (6.4%) at N = 128.

## 4. What the server costs

- **Memory.** The N = 128 rung peaks at 138 GiB committed against a 746 GiB budget; the p90 lease
  footprint is 800 MiB (max 978 of a 1024 MiB guest). At +45 s a level-2 lease holds about 752 MiB,
  against 436 MiB for the paired level-1 lease of the same session: the server's working set, which
  neither free-page reporting nor the idle cache drop returns.
- **Restarts.** 436 of 2868 calls restarted a server; every one was lease-cold (a new lease, no
  server yet). The driver's own labelling called 139 of them server-lost until E17D-D3: the recorded
  process tables were empty, so no server had ever been started in those leases. No OOM kill.
- **The ends.** 338 judged ends over 5 rungs, each with one notice naming `l2srv` and no sync timeout.

## 5. The squeeze (reported, not gated)

Under a 24 GiB slice at 1024 MiB guests, level 1 (no servers) stops at **N = 56**: from there a
`memory_reclaim` falls in every minute of every window. Level 2 stops earlier, at **N = 48**, and its
first reclaim of a lease with a _running_ server comes at **N = 16** — the working set is charged, so
the reclaim path meets servers long before the slice is full. Level 1's first `memory-budget` refusal
is at N = 40; level 2 had none in its ladder. A `memory_reclaim` ends the lease and its server, so
under memory pressure a level-2 session pays a restart it would not pay at level 1.

## 6. Deviations

- **E17D-D1 — the host.** The AWS rig could not start, so E17d ran on the SBX0 metal host (72 cores,
  754 GiB, Firecracker 1.17.0), with the rig root on a 300 GiB XFS reflink image loop-mounted on the
  host's ext4 disk, and the SBX0 worker sharing the host until the seal (stopped for the measured
  rungs by the user's decision, restarted after). All arms ran on this one host, so the criteria's
  ratios are within-run; the absolute numbers do not compare with E17b/E17c's m7i.
- **E17D-D2 — the class probe.** `pycache-l2`'s library lists five classes and its corpus runs three, so
  the calibration's first baseline planned calls the corpus never has and recorded 0 in-window calls.
  The point now names its probe classes (`probe_classes` in the point signature) and the probe obeys.
- **E17D-D3 — the restart kind.** A session's lease usually starts on a call that is not the client's
  (`py_short`), so the first client call carries no lease-start event; the driver called it server-lost.
  The kind now follows the session's current lease, and the analysis reclassifies a "lost" restart whose
  recorded process table is empty as cold. The calibration's first memcheck had 139 such mislabelled
  restarts; the measured rungs have none.
- **E17D-D4 — the corpus's durations.** `pycache-l2` keeps the generator's placeholder l2 durations
  (duty 0.0749 against 0.095). The user sealed on it: regenerating with the measured medians would have
  staled every N = 1 baseline for about 8 h, and every arm runs on the same corpus, so the gains are
  unaffected. The corpus's durations are each call's _send offset_, so the cadence is pycache's planned
  work rather than level 2's actual 0.4 s; the ratios still compare like with like, but a future E17d
  should regenerate before the seal. `chain-e17d.sh` now refuses a placeholder corpus unless the seal
  accepts it.

## 7. What it means for level 2

Level 2 is the latency case ADR-0048 called it, and it is the only mode that closes the gap for state
held across calls. A re-query of loaded state is 19–20× faster than level 1 or per-`Exec` at both
N = 1 and N = 128, and a recompute that keeps the imported frame saves a third. A plain short command
is untouched.

The price is a working set of about 750 MiB per lease that neither free-page reporting nor the idle
cache drop returns. It bounds density far below the budget (128 of 1 GiB guests use 138 of 746 GiB)
and it moves the reclaim frontier: level 2 squeezes at N = 48 where level 1 reaches 56, and it starts
reclaiming leases with running servers at N = 16. That is the trade to hand to the security review's
level-2 section: a server's memory is live, so a reclaim costs its state, and a host sized for level 2
must plan for restarts under pressure, not only for capacity.

## 8. Raw data

The run tree is published as **`data-v7`** (`data/MANIFEST.md`, `moca-experiments-e17d-raw.tar.gz`, 29 MB,
sha256 `e671b381…`): the rungs, their `params.json`, `calls.jsonl`, `samples.jsonl`, worker logs and the
verdict. Extracting it and running `verdict_e17d.py` over it reproduces the verdict (pass, 0 missing).
