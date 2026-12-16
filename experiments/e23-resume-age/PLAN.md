# E23 plan: what a resume costs against idle age

Version: 0.1, 2026-12-16, for `SPEC.md` v0.1 (draft). Not approved. No rig time until the experimenter approves this
PLAN and the SPEC, and no measured cell until `predictions.json` is sealed.

The pin, rig and leaves are E22's. E22's tooling is on rossoctl/moca-experiments#57.

## Build, with no rig time

1. **Corpus.** E22's `restart_corpus.py` gains `--idle` per cell (it has it), and the runner builds one corpus per
   class and age, six sessions each.
2. **Runner.** `rig/e23.sh`, from E22's `e22.sh`: the cells of SPEC §2.3 in a seeded order, each one `rung.sh ship-300`
   at N = 1 with E19's pauser beside it (`--arm lease` for `kept`, `lease-zram` for `paused`, `--t 35`, the corpus's F
   offset), and E22's preflight for zram.
3. **Analysis.** `analysis/resume.py`: per cell, E19's `stage_a.py cycles` plus E22's lease check (F on the first VM);
   per class and age, the resume cost. Tests on synthetic cells.
4. **Model.** `idle_policy.py` gains a resume cost that depends on the gap (`--resume-by-age FILE`), as SPEC §4
   defines it. Tests.

## Rig

1. **Bring-up, about 15 minutes.** Sync; `host-setup.sh up` (manifest `e23-manifest.md`); one smoke session per
   arm at 60 s.
2. **Predictions.** The experimenter seals `predictions.json`.
3. **Cells, about 3 hours**, then `host-setup.sh down`, in one chain with a teardown trap, as E22's.
4. **Report.** `RESULTS.md`, the model re-run, a raw-only data release. Pushing, PRs and the release each need the
   experimenter's approval.

## Totals

| part | estimate |
|---|---|
| build, steps 1–4 | about half a day, no rig |
| rig | about 3.5 hours |
