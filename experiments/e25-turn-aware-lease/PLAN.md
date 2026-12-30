# E25 plan: turn-aware lease timeouts on the TraceLab sessions

For `SPEC.md` 1.1. Everything runs on a laptop; no rig.

## Build

1. **Extractor.** `extract/extract.py` runs E15's stages unchanged and adds each call's tool, each session's turn
   events, lease group, parent and background window. Tests against a fixture DuckDB.
2. **Simulator.** `analysis/sim.py`: fixed timeouts, and hint timing as the worker applies it, with the §4 variants.
3. **Scoring.** `analysis/score.py`: the per-user cap, picks at a wake budget, the bootstrap, fragility, transfer, per
   provider. `analysis/db_checks.py`: the checks against the DuckDB.
4. **Exploration.** Reproduce E15's corpus and its 300 s figures; explore the instrument on the full corpus (SPEC §7).

## Scored run

1. **Decisions.** The experimenter fixes SPEC §8's decisions and decision rule, and approves the spec.
2. **Corrections.** SPEC §10's corrections, each with a test and a mutation check, before the scored run.
3. **Run.** `run.sh`: tests, the E15 hash check, every policy and variant, scores and a manifest under `results/`.
   Run twice; the results must be identical.
4. **Report.** `RESULTS.md`: the rule's verdict, decision 3, the post hoc comparisons, and what is left for shadow mode.
