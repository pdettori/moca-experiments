# E24 Density-Model Prospective Test — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Seal the density model's predictions for each arm at the `long` point, then measure the ladders on the E15 metal host and score them.

**Architecture:**
- The model: `analysis/density-model/`, frozen at the seal.
- E15's instrument, unchanged (`experiments/e15-session-density/{driver,rig,analysis}`), plus one rig switch and
  one setting:
  - `E24=1` in `points.sh`: `long` with its own baselines and, under `E17B=1`, `ship-300`;
  - the 3600 s warm-up passed as `E15_WARMUP_S` by the E24 chain.
- New code under `experiments/e24-density-model/`: `rig/chain.sh`, `analysis/make_predictions.py`,
  `analysis/score.py`.

**Tech stack:**
- Python 3 (pytest), bash (shellcheck, `rig.test.sh`), Go (`analysis/density-model/schedule`, the E15 driver);
- metal host `ubuntu@<RIG_IP>`.

**Spec:** `experiments/e24-density-model/SPEC.md`. Decisions D1–D5 were taken on 2026-12-16: point `long` only
(warm-up 3600 s), arms `sbx`, `resident-inf`, `resident-300`, `ship-300`, code option A, E16 deciding-rung seeds,
about 69 h of rig time.

## Global constraints

- **The model is frozen.**
  - No change to `analysis/density-model/*.py`, `schedule/` or `out/fit.json` after the seal commit.
  - A bug found after the seal is a numbered deviation (`E24-D1`, …). It is reported and never silently fixed.
- **Code per arm (option A):**

  | arm | worker | driver |
  |---|---|---|
  | `sbx` | `904f7322…` | `4971f732…` |
  | resident arms | `47a3a7f0…` | `4971f732…` |
  | `ship-300` | `83b00169…` (moca `c3adf490`, rebuilt and verified) | `af058bb0…` |

  A hash mismatch stops the task.
- **Procedure.** E15 metal §13 applies unchanged, except:
  - the warm-up at `long` is 3600 s, with drift repeats at 7200 s and K × 2;
  - seeds follow D4.
- **No measured rung before the seal.** Calibration rungs (N = 1, probes, smoke N = 8) are not measured rungs.
- **Commits:** `git commit -s`, trailer `Assisted-By: Claude (Anthropic AI) <noreply@anthropic.com>`, no
  co-author trailers.
- **Pushes, PRs and releases** wait for the user's OK.
- **The instance:** never start, stop or resize it without the user's OK.
- **Paths and secrets:**
  - repo text uses `<RIG_IP>`, never the address;
  - no home-directory paths in committed files;
  - before committing results, scan them for tokens.

## Tasks

### Task 1: Commit the model (before anything rig-side)

- [ ] `analysis/density-model/`: tests green (`python3 -m pytest -q`, `go test ./...` in `schedule/`), and
  `out/{fit.json,rungs.json,xi.json,REPORT-FIT.md,predict-check/,planning/}` regenerated from a clean
  `fetch_inputs.sh` data directory.
- [ ] Make `predict.py` accept an E24 calibration as `--zeta-from` (a rung-directory root, not only the dataset
  keys). Add a test that loads a synthetic N = 1 directory.
- [ ] Drop absolute local paths from `out/**/*.json` (store corpus sha256s, not paths).
- [ ] Commit `feat(analysis): density model (E24)`.

### Task 2: Rig switches

What already exists and is reused:
- `E15_WARMUP_S` overrides the warm-up, and `ladder.sh` repeats at twice the warm-up, so a 3600 s warm-up gives
  7200 s drift repeats.
- `E17B=1` builds and runs the shipped lease from `E17B_MOCA_PIN=c3adf490…` (`experiments/e17-lease/rig/e17b-pins.sh`).
- The `long` corpus is one of setup.sh's staged points.

**Files:**
- Modify `experiments/e15-session-density/rig/points.sh`: under `E24=1` on fresh-metal, `long` sets
  `E15_P_FALLBACK=0` (its own baselines), and with `E17B=1` adds `ship-300`. `point_sig` is unchanged.
- Modify `experiments/e15-session-density/rig/tests/rig.test.sh`: `test_e24_long_point`.

**Review focus:**
- Without `E24`, or on aws-prelim, `long` is E15's point.
- `default` is unchanged under `E24=1 E17B=1`.

**Steps:**
- [x] Write the test and watch it fail, implement, then run the suite with shellcheck: all checks pass
  (2026-12-16).
- [ ] Commit.

### Task 3: Bring-up (needs the user's OK: the rig runs)

- [ ] Check read-only: instance state, ssh, `/srv/e15` free space, and that no stack is running.
- [ ] Verify the E15 binaries' sha256.
- [ ] Rebuild the E17b worker and driver from a full tree of moca `c3adf490` (`git archive`; build flags from
  `kvm-rig-access`) and compare them with `83b00169…` and `af058bb0…`. On a mismatch: STOP and report.
- [ ] Stage the corpora, check their sha256 against SPEC §4, and run setup.
- [ ] Smoke N = 8 per arm at `default`, compared with E15's N = 8 records (SPEC §11).
- [ ] Record the manifest with undo lines.

### Task 4: Calibration

- [ ] Per arm and point: N = 1 seeds 1–5 and per-class probes (E15 `baseline.sh`, `classprobe.sh`).
- [ ] Pull the calibration and commit it under `experiments/e24-density-model/results/calibration/`.

### Task 5: Predictions, then the seal (the user approves)

- [ ] `analysis/make_predictions.py`: runs `predict.py` per arm and point with the E24 calibration and writes
  `predictions.json` in E17b's format (`claim`, `metric`, `falsifiedBy`, `note`). It implements SPEC §10.1's
  rules: the 80% range plus the mode, the binding resource, the ratio ranges, the movement signs. It also
  restates E15 predictions 4 and 5 verbatim (§10.2).
- [ ] Add tests for the range and ratio rules on synthetic distributions.
- [ ] Commit unsealed, then STOP and bring it to the user.
- [ ] On approval: add `sealedAt` and `codeCommit` and commit `docs(e24): sealed predictions`.

### Task 6: Ladders (needs the user's OK: a long rig run)

- [ ] `rig/chain.sh STAGE` (stages `ladder-<arm>`, `seeds`, `control`): idempotent, with E15 metal's repeat and
  grace rules, printing one line per rung.
- [ ] Order: `sbx`, `resident-inf`, `resident-300`, `ship-300` at each point, then the seeds (D4), then control.
- [ ] Deviations are numbered `E24-D1`, … in `results/deviations.md` with their reason, as they happen.
- [ ] Pull per stage, scan for tokens, and commit.

### Task 7: Report and data

- [ ] `analysis/score.py`: scores each sealed prediction from the `ladder.json` files. Tests.
- [ ] `RESULTS.md`:
  - the verdict per sealed prediction;
  - the model against the measured values (per-rung p95 against the band);
  - E15 predictions 4 and 5 rescored;
  - the deviations and caveats.
- [ ] Publish the raw rung traces as the next `data-v*` release (data-v14 at the time of writing; re-check
  `data/MANIFEST.md`), with checksums and a MANIFEST entry. Both the push and the release need the user's OK.
- [ ] Open the spec, results and data PRs the way E17 to E23 did, after the user confirms each push.
