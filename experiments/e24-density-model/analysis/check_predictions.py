"""Checks E24's predictions.json (SPEC §10) before the seal. Replaces v0.1's make_predictions.py. Stdlib only.

    python3 check_predictions.py [--capped] [--ap] [PREDICTIONS_JSON]   (default ../predictions.json; exit 0 valid, 1 not)

The file (controller ruling R1; rig/chainlib.py reads cells[CELL][ARM].range[0], "sealed", "capped_sealed" and
"ap_sealed"):

    {"sealed": bool, "capped_sealed": bool, "ap_sealed": bool,
     "cells": {"A"|"B"|"C"|"Ap": {ARM: {"range": [lo, hi], "label": LABEL}}},   the hand-written set (SPEC §10.1)
     "freq": {"n160_max": float, "n256_max": float},                         the §9 prediction
     "claims": {"c_resident_memory": true, "c_others_plus2": true,           §10.1's three claims (the first in two)
                "b_within_one_of_a": true, "a_resident_lease_cpu": true},
     "model": {"cells": {"A"|"C": {...the same shape...}}, "crossover_duty": float}}   the resource model (§10.2)

A range is two rungs of the cell's ladder, lo <= hi: every rung from lo to hi (contiguous by construction). The model's
range is a rung and the next one (the top rung alone at the ladder's top), SPEC §10.2. Labels are §4.2's; memory_budget
only for e24-lease; the model names cpu or memory_host only. crossover_duty is a fraction, 0 < d < 1. Other keys are
allowed. A null anywhere required is an error, so the committed template (every range and label null) never passes.

Two seals (SPEC §10: "cells B and C may be sealed after the capped calibration"). The first seal needs cell A in both
sets, freq and claims. Cells B and C (the hand-written B and C, the model's C) and the model's crossover_duty, all of
the capped host, are required only when capped_sealed is true or with --capped; before that a cell or arm left null
(range and label both null, or absent) passes, and one filled in is checked as usual.

Cell A′ (cells.Ap, SPEC §6 and §10.1, added 2026-12-20): cell A's ladder and three arms, hand-written only, sealed with
its own flag ap_sealed (absent reads as false, so files from before A′ pass). Required only when ap_sealed is true or
with --ap; before that it is deferred as B and C are. The model has no A′ set: a model.cells.Ap key, null or not, is an
error (the model's cell A set is scored against A′ instead, results.py). The rules for A, B, C, the model, freq and the
claims are unchanged.
"""
import json
import os
import sys

LADDER_AB = [128, 192, 256, 320, 384, 448, 512, 576, 640, 768, 896, 1024]
LADDER_C = [512, 768, 1024, 1280, 1536, 1792, 2048, 2560, 3072]
LADDERS = {"A": LADDER_AB, "B": LADDER_AB, "C": LADDER_C, "Ap": LADDER_AB}
ARMS3 = ("e24-resident", "e24-sbx", "e24-lease")
CELL_ARMS = {"A": ARMS3, "B": ("e24-resident",), "C": ARMS3, "Ap": ARMS3}
MODEL_CELLS = ("A", "C")
LABELS = ("memory_host", "memory_budget", "cpu", "none")
MODEL_LABELS = ("cpu", "memory_host")
BUDGET_ARM = "e24-lease"
CLAIMS = ("c_resident_memory", "c_others_plus2", "b_within_one_of_a", "a_resident_lease_cpu")
CAPPED_CELLS = ("B", "C")  # the capped host's cells: sealed with capped_sealed (SPEC §10)
AP_CELL = "Ap"  # cell A′, the clock pinned at 2.7 GHz: sealed with ap_sealed (SPEC §10.1), hand-written only
FREQ = ("n160_max", "n256_max")
DEFAULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "predictions.json")


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _range_errors(where, rng, ladder, model):
    if rng is None:
        return ["%s.range is null" % where]
    if not (isinstance(rng, list) and len(rng) == 2 and all(isinstance(x, int) and not isinstance(x, bool)
                                                            for x in rng)):
        return ["%s.range %r is not [lo, hi], two ladder rungs" % (where, rng)]
    lo, hi = rng
    off = [x for x in rng if x not in ladder]
    if off:
        return ["%s.range %r: %s not on the ladder %s, so not a range of contiguous ladder rungs"
                % (where, rng, off, ladder)]
    i, j = ladder.index(lo), ladder.index(hi)
    if i > j:
        return ["%s.range %r: lo above hi" % (where, rng)]
    if model and not (j == i + 1 or (i == j == len(ladder) - 1)):
        return ["%s.range %r: the model's range is a rung and the next one (SPEC §10.2)" % (where, rng)]
    return []


def _unfilled(p):
    """An arm left for a later seal: absent, null, or range and label both null."""
    return p is None or (isinstance(p, dict) and p.get("range") is None and p.get("label") is None)


def _cells_errors(where, cells, cell_names, ladders, model, deferred=()):
    """deferred: cells that may stay unfilled (_unfilled) at this seal."""
    if not isinstance(cells, dict):
        return ["%s is missing or not an object" % where]
    errs = ["%s.%s: %s" % (where, c, "the resource model has no cell A′ set (SPEC §10.1)" if c == AP_CELL else
                           "is not a cell of this set (%s)" % "/".join(cell_names))
            for c in sorted(set(cells) - set(cell_names))]
    for c in cell_names:
        arms = cells.get(c)
        if c in deferred and arms is None:
            continue
        if not isinstance(arms, dict):
            errs.append("%s.%s is missing" % (where, c))
            continue
        errs += ["%s.%s.%s: cell %s runs %s only" % (where, c, a, c, ", ".join(CELL_ARMS[c]))
                 for a in sorted(set(arms) - set(CELL_ARMS[c]))]
        for a in CELL_ARMS[c]:
            w = "%s.%s.%s" % (where, c, a)
            p = arms.get(a)
            if c in deferred and _unfilled(p):
                continue
            if not isinstance(p, dict):
                errs.append("%s is missing" % w)
                continue
            errs += _range_errors(w, p.get("range"), ladders[c], model)
            lab = p.get("label")
            allowed = MODEL_LABELS if model else LABELS
            if lab is None:
                errs.append("%s.label is null" % w)
            elif lab not in allowed:
                errs.append("%s.label %r is not one of %s" % (w, lab, ", ".join(allowed)))
            elif lab == "memory_budget" and a != BUDGET_ARM:
                errs.append("%s.label memory_budget: only %s can get it (SPEC §4.2)" % (w, BUDGET_ARM))
    return errs


def check_predictions(pred, ladders=LADDERS, capped=False, ap=False):
    """[error, ...] for pred (the parsed predictions.json); empty means valid. Cells B and C and the crossover are
    required when capped is true or pred's capped_sealed is true, cell A′ (Ap) when ap is true or pred's ap_sealed is
    true (see the module docstring)."""
    if not isinstance(pred, dict):
        return ["predictions is not a JSON object"]
    errs = ["%s must be true or false" % k for k in ("sealed", "capped_sealed") if not isinstance(pred.get(k), bool)]
    if "ap_sealed" in pred and not isinstance(pred["ap_sealed"], bool):
        errs.append("ap_sealed must be true or false")
    capped = capped or pred.get("capped_sealed") is True
    ap = ap or pred.get("ap_sealed") is True
    deferred = (() if capped else CAPPED_CELLS) + (() if ap else (AP_CELL,))
    errs += _cells_errors("cells", pred.get("cells"), sorted(CELL_ARMS), ladders, False, deferred)
    freq = pred.get("freq")
    if not isinstance(freq, dict):
        errs.append("freq (the SPEC §9 prediction) is missing")
    else:
        errs += ["freq.%s must be a positive number" % k for k in FREQ if not (_is_num(freq.get(k)) and freq[k] > 0)]
    claims = pred.get("claims")
    if not isinstance(claims, dict):
        errs.append("claims (SPEC §10.1's three claims) are missing")
    else:
        errs += ["claims.%s must be true (SPEC §10.1)" % k for k in CLAIMS if claims.get(k) is not True]
    model = pred.get("model")
    if not isinstance(model, dict):
        errs.append("model (the SPEC §10.2 set) is missing")
    else:
        errs += _cells_errors("model.cells", model.get("cells"), MODEL_CELLS, ladders, True, deferred)
        d = model.get("crossover_duty")
        if d is None and not capped:
            pass  # the capped host's crossover, sealed with capped_sealed
        elif not (_is_num(d) and 0 < d < 1):
            errs.append("model.crossover_duty %r must be a duty fraction, 0 < d < 1 (SPEC §10.2)" % (d,))
    return errs


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    capped, ap = "--capped" in argv, "--ap" in argv
    argv = [a for a in argv if a not in ("--capped", "--ap")]
    path = argv[0] if argv else DEFAULT
    with open(path) as f:
        errs = check_predictions(json.load(f), capped=capped, ap=ap)
    for e in errs:
        print(e)
    print("%s: %s" % (path, "valid" if not errs else "%d error(s)" % len(errs)), file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
