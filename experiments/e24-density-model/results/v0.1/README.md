# E24 v0.1 history (not used by v0.2)

E24 v0.1 (spec `dd818a3`) was a prospective test of the density model at the `long` point. It was withdrawn on
2026-12-17 before any measured rung (SPEC §14). These are its records, kept as history:

- `runs/`: the bring-up smoke rungs at `default` N = 8 and the `long`-point N = 1 calibration (`1a00d31`), on
  v0.1's code (E15 and E17b binaries, option A).
- `predict-input/`: the v0.1 model's inputs per arm at `long`.
- `predictions.json`: v0.1's unsealed draft (`0c706e4`), never sealed.

v0.2's records go to `../runs/` (written by `rig/pull.sh`). The first entries of `../e24-manifest.md` are v0.1's
bring-up on the rig. The file is the rig's running log, and v0.2's entries follow them.
