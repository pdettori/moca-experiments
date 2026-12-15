# E22 plan: the cost of killing an idle lease

Version: 0.2.1, 2026-12-15, for `SPEC.md` v0.2.1. **Approved** by the experimenter on 2026-12-15. No measured cell until
`predictions.json` is sealed; the bring-up's smoke sessions run before the seal and are not samples.
Version: 0.1, 2026-12-15 (draft).

The pin is E20's `b17233c8`. The rig is the AWS metal rig, which holds E20's trees, E21's `baked-blk-o4` leaf and
E19's tooling.

## Build, with no rig time

1. **`ship-1800` arm.** `rung.sh` and `lib.sh` gain `ship-1800`: `ship-300` with an idle timeout of 1800 s, the
   worker's ceiling. `rig.test.sh` cases: the arm's idle timeout in `params.json`, and refusal above the ceiling.
2. **Part 1 corpus.** `rig/restart_corpus.py`, from E19's `stage_a_corpus.py`: SPEC §4.2's four calls, F at
   `cap(c) + 45 s` after call 1's send, for the six classes. Each class's row is copied from its point's corpus
   (pycache, or E15's `default`). Tests per class and offset.
3. **Part 1 analysis.** `analysis/restart.py`: per cycle, F and S, and the lease check from the worker log (a
   second `lease start` for the session under `ship-30`; F on the first VM under `ship-300`). Per class, the
   restart cost and its spread. Tests on synthetic worker logs.
4. **Parts 2 and 3** reuse E19's `stage-a.sh` cells, pauser, swap guard and analysis, with two switches:
   - `E20_FPR_ORDER` from the environment (E19 fixed it at 0);
   - per stage, a cell list and an arm (`ship-300` or `ship-1800`) for the lease cells.

   Tests for the new cell lists.
5. **Model re-run** (built at report time: it needs no rig, and its code is on #55's branch). `analysis/tracelab/analysis/idle_policy.py` gains:
   - `--inputs FILE`, which replaces its restart costs and order-4 paused figure with E22's;
   - a weighted profile from the trace mix (SPEC §7);
   - the decision table.

   Tests.
6. **Runner.** `rig/e22.sh --part 1|2|3`, from E21's runners and E19's `stage-a.sh`.

## Rig

1. **Bring-up, about 45 minutes.**
   - Sync, and confirm the rig's state against `e19-manifest.md`.
   - Build `e20-b17233c8-orig-blk-o4`, and check its verify VM reads order 4.
   - Run one `default`-point session under `E20=1 E20_FPR_ORDER=4`. If the point cannot run under E20's profile, stop
     and report: SPEC §9's fallback needs the experimenter's call.
   - One smoke session per part.
   - Each change goes in a new rig manifest, `e22-manifest.md`, with its undo.
2. **Predictions.** Draft `predictions.json` from SPEC §8. The experimenter seals it.
3. **Part 1**, about 2 hours, with the apt timers stopped (E20's deviation D4).
4. **`host-setup.sh up`, Part 3** (about 80 minutes), **Part 2** (about 40 minutes), **`host-setup.sh down`.**
5. **Report.** `RESULTS.md`, the model re-run, and a raw-only data release. Pushing, PRs and the release each need
   the experimenter's approval.

## Totals

| part | estimate |
|---|---|
| build, steps 1–6 | about a day, no rig |
| rig | about 5 hours |
