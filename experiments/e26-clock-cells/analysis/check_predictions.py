"""E26's predictions file (SPEC §10): its checks before each seal, and the scoring of sealed parts. Stdlib only.

    python3 check_predictions.py [PREDICTIONS_JSON]          exit 0 valid, 1 not (default ../predictions.json)
    python3 check_predictions.py score RUNS [--predictions P] [--base-khz KHZ]
                                                             the scorecard as JSON (results.measure on RUNS)

E24's check_predictions.py is the model. The file (rig/chain.sh reads the six flags, cells.{H,D,Cp}.ARM.range and
n1_thresholds[POINT][ARM][CLASS] through E24's chainlib.py and chain26.py):

    {"m_sealed", "full_sealed", "capped_sealed", "cprime_sealed", "h_sealed", "d_sealed": bool,
     "M": {"file", "sha256", "extensions": {"H"|"X1off": {"file", "sha256"}}, "scored_on", "not_scored_on"},
                                                                              model M (SPEC §7), by reference (R26)
     "cells": {"H"|"D"|"Cp": {ARM: {"range": [lo, hi], "n_star": N, "label"}}},   the hand-written set (§10)
     "Cp_q1": {"resident_first_fail_memory_host": bool, "order": [ARM x 3]},     C′'s Q1 (§6.1)
     "T": {...T1, T2, T3...}, "H": {"readings": {VM ARM: H1|H2|H3}, "mde"}, "X1": {...}, "X2": {...},
     "n1_thresholds": {POINT: {ARM: {CLASS: ms}}}}

Seals (SPEC §8): m_sealed first (every other flag needs it). It pins M's base file (cells D and Cp) by M.sha256, and
that file may not change afterwards; M's H and X1off extensions are their own files under M.extensions, each checked
at full_sealed (ruling R26). full_sealed: T's A rungs (T1, T3 in A), H's readings and X1; capped_sealed: T's C rungs
(T2, T3 in C) and X2; cprime_sealed: C′; h_sealed (needs full_sealed) and d_sealed (needs capped_sealed): the
hand-written cells.H and cells.D, each sealed after its part's calibration (ruling R28). M's files are relative to
this experiment's dir (experiments/e26-clock-cells). A flag that is true requires its part's values (a null is an
error), and the rule block and T's, X1's and X2's constants must equal the code's (constant_errors); a value filled in
before its seal is checked as usual. T's, X1's and X2's predictions are SPEC §6's own claims, written in the template
with their thresholds; their flag seals them.

Scoring (score_part, scorecard): a unit whose flag is false is refused (Unsealed; the scorecard says "unsealed"), and
nothing is scored while the file is not valid. M is scored only on D, C′, H and X1's SMT-off rungs (M_SCORED), never
on T, X2-base or X1's SMT-on baselines (M_NOT_SCORED, SPEC §2, §7), and on a cell only once that cell's part is sealed.
X2's predictions are scored only for settings whose manipulation check passed (SPEC §6.4).

N* differences are measured − predicted throughout. Ranges score as in E24, extended to E26's measured range
[lo, hi] (verdict.ladder_range): in when the two ranges share a rung; out with the signed number of ladder steps from
the predicted range's nearer end to the measured one's (a missing lo, no hold rung, or M's below_ladder counts as one
step below the ladder; a measured range with no labelled rung is censored, its steps "at least"). A labelled rung
with no label (ruling R27: none from E24's verdicts or label.py) scores its label tests "not tested".
"""
import hashlib
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
E26_DIR = os.path.normpath(os.path.join(HERE, ".."))
DEFAULT = os.path.join(E26_DIR, "predictions.json")
CHAIN_SH = os.path.join(E26_DIR, "rig", "chain.sh")

ARMS3 = ("e24-resident", "e24-sbx", "e24-lease")
HOST_ARM = "e26-host"
PAIRS = (("e24-resident", "e24-sbx"), ("e24-resident", "e24-lease"), ("e24-sbx", "e24-lease"))
FLAGS = ("m_sealed", "full_sealed", "capped_sealed", "cprime_sealed", "h_sealed", "d_sealed")
# ruling R28: H's and D's hand-written predictions (cells.H, cells.D) are written from their parts' calibrations
# (SPEC §10), so each is sealed after its calibration and before its first measured rung, as C′'s; each flag needs
# its stage's flag first
FLAG_NEEDS = {"h_sealed": "full_sealed", "d_sealed": "capped_sealed"}
# the ladder parts: chain.sh's points, tags and ladders (test_ladders_and_tags_match_the_chain)
PARTS = {
    "TA": {"point": "default", "tag": "ta", "ladder": [160, 192, 256, 320], "arms": ARMS3, "part": "T",
           "seal": "full_sealed", "clock": "shipped", "host": "full", "title": "T, cell A"},
    "TC": {"point": "lowduty", "tag": "tc", "ladder": [512, 768, 1024, 1280], "arms": ARMS3, "part": "T",
           "seal": "capped_sealed", "clock": "shipped", "host": "capped", "title": "T, cell C"},
    "H": {"point": "default", "tag": "h", "ladder": [128, 160, 192, 224, 256, 288, 320, 384, 448, 512],
          "arms": (HOST_ARM,), "part": "H", "seal": "h_sealed", "clock": "shipped", "host": "full",
          "title": "H, no sandbox"},
    "D": {"point": "midduty", "tag": "d", "ladder": [256, 320, 384, 448, 512, 640, 768, 1024], "arms": ARMS3,
          "part": "D", "seal": "d_sealed", "clock": "shipped", "host": "capped", "title": "D, mid duty"},
    "Cp": {"point": "lowduty-pin2700", "tag": "cp", "ladder": [768, 1024, 1280, 1536, 1792, 2048, 2560, 3072],
           "arms": ARMS3, "part": "Cp", "seal": "cprime_sealed", "clock": "pinned", "host": "capped",
           "title": "C′, pinned low duty"},
}
# the fixed-rung parts (ablations: a reading per rung, never an N_max; SPEC §2)
FIXED = {
    "X1off": {"point": "pin2700-smtoff", "tag": "x1off", "rungs": [384, 448, 512], "arms": ("e24-resident",),
              "part": "X1", "seal": "full_sealed", "clock": "pinned_smtoff", "host": "full", "title": "X1, SMT off"},
    "X1on": {"point": "pin2700", "tag": "x1on", "rungs": [448, 512], "arms": ("e24-resident",), "part": "X1",
             "seal": "full_sealed", "clock": "pinned", "host": "full", "title": "X1, SMT on (baseline)"},
}
for _s in ("base", "deep", "shallow"):
    FIXED["X2" + _s] = {"point": "lowduty", "tag": "x2" + _s, "rungs": [1024], "arms": ("e24-sbx", "e24-resident"),
                        "part": "X2", "seal": "capped_sealed", "clock": "shipped", "host": "capped",
                        "title": "X2, %s C-states" % _s}
CLOCK_TEXT = {"shipped": "clock shipped (turbo on)", "pinned": "clock pinned 2.7 GHz",
              "pinned_smtoff": "clock pinned 2.7 GHz, SMT off"}
HOST_TEXT = {"full": "full host (377 GiB)", "capped": "capped host (mem=192G)"}
HAND_CELLS = ("H", "D", "Cp")
LABELS = ("memory_host", "memory_budget", "cpu", "none")
BUDGET_ARM = "e24-lease"
H_READINGS = ("H1", "H2", "H3")
M_SCORED = ("D", "Cp", "H", "X1off")
M_NOT_SCORED = ("T", "X2base", "X1on")
M_BASE_CELLS = ("D", "Cp")  # ruling R26: pinned by M.sha256 at m_sealed
M_EXTENSIONS = {"H": "full_sealed", "X1off": "full_sealed"}  # each its own file and sha256, sealed with its part
M_CELL_SEAL = {"D": "capped_sealed", "Cp": "cprime_sealed", "H": "full_sealed", "X1off": "full_sealed"}
UNITS = ("M", "T1", "T3A", "H", "X1", "T2", "T3C", "X2", "D", "Cp")
SEAL_OF = {"M": "m_sealed", "T1": "full_sealed", "T3A": "full_sealed", "H": "full_sealed", "X1": "full_sealed",
           "T2": "capped_sealed", "T3C": "capped_sealed", "X2": "capped_sealed", "D": "d_sealed",
           "Cp": "cprime_sealed"}
# the check rungs' points per flag (chain.sh: TA's at default, X1's SMT-on one at pin2700; TC's and X2's at lowduty)
N1_POINT = {"full_sealed": ("default", "pin2700"), "capped_sealed": ("lowduty",)}
EQUIVALENT, A_AHEAD, B_AHEAD, INCONCLUSIVE = "equivalent", "a_ahead", "b_ahead", "inconclusive"  # cluster.py's
HOLDS, FAILS, NOT_TESTED = "holds", "fails", "not tested"
X2_FALSIFIED = "the C-state explanation is falsified"  # SPEC §6.4: X2a fails with the manipulation check passed


def _planned_aliases():
    """clock-model/planned.py's ARM_ALIASES (M's arm name -> the measured arm), loaded by path."""
    spec = importlib.util.spec_from_file_location("e26_clock_model_planned",
                                                  os.path.join(HERE, "clock-model", "planned.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ARM_ALIASES


# Review 5106278072: which of M's predictions each measured arm is scored against. Fixed here, in code, as the inverse
# of planned.ARM_ALIASES plus the host arm, never read from predictions.json (whose sha256 does not cover it): a
# predictions.json that carries M.arm_names must carry exactly this map (constant_errors)
M_ARM_NAMES = dict({v: k for k, v in _planned_aliases().items()}, **{HOST_ARM: "host"})


def _cell_arms(c):
    return (FIXED[c] if c in FIXED else PARTS[c])["arms"]


class Unsealed(Exception):
    """A unit whose seal flag is false: its predictions are not scored."""


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _load(p):
    with open(p) as f:
        return json.load(f)


# --- the file --------------------------------------------------------------------------------------------------------

def _range_errors(where, rng, ladder):
    if rng is None:
        return ["%s.range is null" % where]
    if not (isinstance(rng, list) and len(rng) == 2 and all(isinstance(x, int) and not isinstance(x, bool)
                                                            for x in rng)):
        return ["%s.range %r is not [lo, hi], two ladder rungs" % (where, rng)]
    off = [x for x in rng if x not in ladder]
    if off:
        return ["%s.range %r: %s not on the ladder %s" % (where, rng, off, ladder)]
    if ladder.index(rng[0]) > ladder.index(rng[1]):
        return ["%s.range %r: lo above hi" % (where, rng)]
    return []


def _cell_errors(where, arm, x, ladder):
    if not isinstance(x, dict):
        return ["%s is missing" % where]
    errs = _range_errors(where, x.get("range"), ladder)
    ns = x.get("n_star")
    if not (_num(ns) and ns > 0):
        errs.append("%s.n_star %r must be a positive number" % (where, ns))
    lab = x.get("label")
    if lab is None:
        errs.append("%s.label is null" % where)
    elif lab not in LABELS:
        errs.append("%s.label %r is not one of %s" % (where, lab, ", ".join(LABELS)))
    elif lab == "memory_budget" and arm != BUDGET_ARM:
        errs.append("%s.label memory_budget: only %s can get it (E24 §4.2)" % (where, BUDGET_ARM))
    return errs


def _unfilled(x):
    return x is None or (isinstance(x, dict) and all(x.get(k) is None for k in ("range", "n_star", "label")))


def _sealed_file_errors(where, entry, base, cells):
    """Errors for one sealed M file: entry {"file", "sha256"} (relative to base, or absolute) whose sha256 must match
    and whose cells (each present, not pending) must be there."""
    entry = entry or {}
    f, want = entry.get("file"), entry.get("sha256")
    if not f:
        return ["%s.file is missing" % where]
    path = os.path.join(base, f)
    if not os.path.isfile(path):
        return ["%s.file %s does not exist" % (where, path)]
    if not (isinstance(want, str) and re.fullmatch(r"[0-9a-f]{64}", want)):
        return ["%s.sha256 %r must be the sealed file's sha256" % (where, want)]
    if sha256(path) != want:
        return ["%s.sha256: %s has changed since its seal (now %s, sealed %s)" % (where, f, sha256(path), want)]
    got_cells = _load(path).get("cells") or {}
    errs = []
    for c in cells:
        got = got_cells.get(c)
        if not isinstance(got, dict) or not got:
            errs.append("%s (%s): no cell %s: M predicts it before its seal (SPEC §7)" % (where, f, c))
            continue
        errs += ["%s (%s): cells.%s.%s is pending: %s" % (where, f, c, a, x["pending"]) for a, x in sorted(got.items())
                 if isinstance(x, dict) and x.get("pending")]
        errs += ["%s (%s): cells.%s has no %s, M's name for arm %s (M_ARM_NAMES): a sealed cell's arm needs M's "
                 "prediction" % (where, f, c, M_ARM_NAMES[a], a) for a in _cell_arms(c)
                 if not isinstance(got.get(M_ARM_NAMES[a]), dict)]
    return errs


def _m_errors(pred, base, flag):
    """Ruling R26: M's base file (cells D and Cp, the shipped-clock form) is pinned by M.sha256 at m_sealed and may
    never change after it; each extension (M_EXTENSIONS: H, X1off) is its own file and sha256 under M.extensions,
    checked at its part's flag (SPEC §7: "extensions, each sealed before its part")."""
    m = pred.get("M") or {}
    errs = _sealed_file_errors("M", m, base, M_BASE_CELLS)
    for c, seal in M_EXTENSIONS.items():
        if flag[seal]:
            errs += _sealed_file_errors("M.extensions.%s" % c, (m.get("extensions") or {}).get(c), base, (c,))
    return errs


def _n1_errors(pred, point):
    t = ((pred.get("n1_thresholds") or {}).get(point)) or {}
    errs = []
    for a in ARMS3:
        cls = t.get(a)
        if not isinstance(cls, dict) or not cls:
            errs.append("n1_thresholds.%s.%s is missing (the N = 1 check rung's table, SPEC §6.5)" % (point, a))
            continue
        errs += ["n1_thresholds.%s.%s.%s %r must be a number of ms >= 0" % (point, a, c, v)
                 for c, v in sorted(cls.items(), key=lambda kv: str(kv[0])) if not (_num(v) and v >= 0)]
    return errs


def _chain_arrays(path=CHAIN_SH):
    """chain.sh's NAME=(...) arrays, as written there."""
    with open(path) as fh:
        src = fh.read()
    return {m.group(1): m.group(2).split() for m in re.finditer(r"^([A-Z0-9_]+)=\(([^)]*)\)", src, re.M)}


def _rung_seeds(words):
    out = {}
    for w in words:
        n, seed = w.split(":")
        out.setdefault(n, []).append(int(seed))
    return out


def constant_errors(pred):
    """At a seal: predictions.json's rule block and T's, X1's and X2's constants must equal what the code applies
    (cluster.py's rule, verdict.py's T seeds, chain.sh's ladders and rungs, chain26.py's manipulation check), so a
    sealed number is the one the readings use."""
    import cluster  # noqa: E402  (E24's code by path: loaded only here)
    import verdict
    sys.path.insert(0, os.path.join(E26_DIR, "rig"))
    import chain26
    r = pred.get("rule") or {}
    want = {"tail_limit": cluster.LIMIT, "long_ms": cluster.rule.LONG_MS, "min_class_long_calls": cluster.MIN_CLASS,
            "bootstrap_draws": cluster.DRAWS, "rng_seed": cluster.SEED, "interval_percentiles": list(cluster.CI),
            "equivalence_percentiles": list(cluster.EQ_CI), "equivalence_delta": cluster.DELTA}
    errs = ["rule.%s %r is not the code's %r (cluster.py)" % (k, r.get(k), v) for k, v in want.items()
            if r.get(k) != v]
    m = pred.get("M") or {}
    if "arm_names" in m and m["arm_names"] != M_ARM_NAMES:
        errs.append("M.arm_names %r is not the code's %r (check_predictions.M_ARM_NAMES); the map is fixed in code"
                    % (m["arm_names"], M_ARM_NAMES))
    ch = _chain_arrays()
    t = (pred.get("T") or {}).get("cells") or {}
    for cell, arr in (("A", "LADDER_TA"), ("C", "LADDER_TC")):
        x = t.get(cell) or {}
        if x.get("ladder") != [int(v) for v in ch[arr]]:
            errs.append("T.cells.%s.ladder %r is not chain.sh's %s" % (cell, x.get("ladder"), arr))
        if x.get("seeds") != verdict.SEEDS["T"]:
            errs.append("T.cells.%s.seeds %r is not verdict.py's %r" % (cell, x.get("seeds"), verdict.SEEDS["T"]))
    x1 = pred.get("X1") or {}
    for side, arr in (("off", "X1_OFF"), ("on", "X1_ON")):
        if (x1.get(side) or {}).get("rungs") != _rung_seeds(ch[arr]):
            errs.append("X1.%s.rungs %r is not chain.sh's %s" % (side, (x1.get(side) or {}).get("rungs"), arr))
    x2 = pred.get("X2") or {}
    rs = _rung_seeds(ch["X2_RUNS"])
    if [str(x2.get("n"))] != list(rs) or x2.get("seeds") != rs.get(str(x2.get("n"))):
        errs.append("X2.n %r / X2.seeds %r are not chain.sh's X2_RUNS %s" % (x2.get("n"), x2.get("seeds"),
                                                                             ch["X2_RUNS"]))
    if sorted((x2.get("settings") or {})) != sorted(ch["X2_SETTINGS"]):
        errs.append("X2.settings %r are not chain.sh's X2_SETTINGS" % sorted(x2.get("settings") or {}))
    man = x2.get("manipulation") or {}
    for k, states in (("deep", chain26.DEEP_OFF), ("shallow", chain26.SHALLOW_OFF)):
        got = man.get(k) or {}
        if tuple(got.get("states") or ()) != states or got.get("max_share") != chain26.MANIP_MAX:
            errs.append("X2.manipulation.%s %r is not chain26.py's (%s under %s)" % (k, got, "+".join(states),
                                                                                    chain26.MANIP_MAX))
    return errs


def check_predictions(pred, base=E26_DIR):
    """[error, ...] for pred (the parsed predictions.json); empty means valid. base: the dir M.file is relative to."""
    if not isinstance(pred, dict):
        return ["predictions is not a JSON object"]
    errs = ["%s must be true or false" % k for k in FLAGS if not isinstance(pred.get(k), bool)]
    if errs:
        return errs
    flag = {k: pred[k] for k in FLAGS}
    errs += ["%s needs m_sealed: M is sealed before anything else (SPEC §8, §10)" % k
             for k in FLAGS[1:] if flag[k] and not flag["m_sealed"]]
    errs += ["%s needs %s: its hand-written predictions are sealed after that stage's calibration (ruling R28)"
             % (k, need) for k, need in FLAG_NEEDS.items() if flag[k] and not flag[need]]
    if any(flag.values()):
        errs += constant_errors(pred)
    if flag["m_sealed"]:
        errs += _m_errors(pred, base, flag)
    cells = pred.get("cells") or {}
    for c in HAND_CELLS:
        sealed = flag[PARTS[c]["seal"]]
        for a in PARTS[c]["arms"]:
            x = (cells.get(c) or {}).get(a)
            if not sealed and _unfilled(x):
                continue
            errs += _cell_errors("cells.%s.%s" % (c, a), a, x, PARTS[c]["ladder"])
    readings = (pred.get("H") or {}).get("readings") or {}
    for a in ARMS3:
        v = readings.get(a)
        if (flag["full_sealed"] or v is not None) and v not in H_READINGS:
            errs.append("H.readings.%s %r must be one of %s (SPEC §6.2)" % (a, v, ", ".join(H_READINGS)))
    q1 = pred.get("Cp_q1") or {}
    mh, order = q1.get("resident_first_fail_memory_host"), q1.get("order")
    if (flag["cprime_sealed"] or mh is not None) and not isinstance(mh, bool):
        errs.append("Cp_q1.resident_first_fail_memory_host %r must be true or false" % (mh,))
    if (flag["cprime_sealed"] or order is not None) and not (isinstance(order, list) and
                                                             sorted(order) == sorted(ARMS3)):
        errs.append("Cp_q1.order %r must list the three arms, lowest range first" % (order,))
    for k, points in N1_POINT.items():
        if flag[k]:
            for point in points:
                errs += _n1_errors(pred, point)
    return errs


# --- scoring helpers --------------------------------------------------------------------------------------------------

def _idx(ladder, n):
    return ladder.index(n) if n is not None else -1


def score_range(rng, meas_range, ladder, below=False):
    """{"in", "steps"}: predicted [lo, hi] against the measured {"lo", "hi", "labelled"} (see the module docstring).
    below: the prediction is below the ladder (M's below_ladder; rng is then not read): one step below its first
    rung, as a measured range with no hold."""
    i, j = (-1, -1) if below else (ladder.index(rng[0]), ladder.index(rng[1]))
    hi, lo = _idx(ladder, meas_range.get("hi")), _idx(ladder, meas_range.get("lo"))
    if lo <= j and hi >= i:
        return {"in": True, "steps": 0}
    return {"in": False, "steps": hi - i if hi < i else lo - j}


def fmt_score(s, censored=False):
    if s["in"]:
        return "in"
    return "out, %+d%s" % (s["steps"], " (at least)" if censored and s["steps"] > 0 else "")


def widen(interval, ladder):
    """[lo, hi] widened by one ladder step either side (predictions.json T.T3.widen): each bound moves out by the width
    of the ladder segment that contains it, the outward one at a rung, the end segment's beyond the ladder; None (open)
    stays None."""
    segs = list(zip(ladder, ladder[1:]))

    def width(b, upper):
        """The width of the segment containing b; at a rung, the segment above it when upper (the hi bound moves
        up), else the one below (the lo bound moves down)."""
        for a, c in (segs if upper else reversed(segs)):
            if (a <= b < c) if upper else (a < b <= c):
                return c - a
        return (segs[0][1] - segs[0][0]) if b <= ladder[0] else (segs[-1][1] - segs[-1][0])
    lo, hi = interval
    return [None if lo is None else lo - width(lo, upper=False), None if hi is None else hi + width(hi, upper=True)]


def _measured_cell(meas, key, arm):
    return ((meas.get("ladders") or {}).get(key) or {}).get(arm)


def _censored(m):
    return m is not None and m["range"].get("labelled") is None


def _hand_rows(pred_cells, meas, key, arms):
    rows, lad = [], PARTS[key]["ladder"]
    for a in arms:
        p, m = (pred_cells or {}).get(a) or {}, _measured_cell(meas, key, a)
        row = {"arm": a, "predicted": p, "measured": None, "range_score": None, "label_score": None,
               "n_star_diff": None}
        if m is None:
            row["status"] = "not run"
            rows.append(row)
            continue
        row["measured"] = {"range": m["range"], "n_star": m["n_star"], "label": m["label"], "censored": _censored(m)}
        row["range_score"] = score_range(p["range"], m["range"], lad)
        row["label_score"] = ("not tested (censored: no failure to label)" if _censored(m) else
                              "not tested (the labelled rung has no label)" if m["label"] is None else
                              "in" if m["label"] == p.get("label") else "out")
        if m["n_star"].get("n") is not None:
            row["n_star_diff"] = m["n_star"]["n"] - p["n_star"]
        rows.append(row)
    return rows


def _eq_outcome(rows):
    if any(r.get("reading") is None for r in rows):
        return NOT_TESTED
    rs = {r["reading"] for r in rows}
    if rs & {A_AHEAD, B_AHEAD}:
        return FAILS
    return HOLDS if rs == {EQUIVALENT} else INCONCLUSIVE


def _score_t_eq(pred, meas, name):
    t = pred["T"][name]
    by = ((meas.get("T_eq") or {}).get(t["cell"])) or {}
    rows, missing = [], []
    for n in t["rungs"]:
        got = {(r["a"], r["b"]): r for r in by.get(n) or ()}
        for a, b in PAIRS:
            r = got.get((a, b))
            if r is None:
                missing.append("%d %s-%s" % (n, a, b))
                rows.append({"n": n, "a": a, "b": b, "reading": None, "diff": None, "lo": None, "hi": None})
            else:
                rows.append(dict(r, n=n))
    return {"claim": t["claim"], "pairs": rows, "outcome": _eq_outcome(rows),
            "missing": missing}


def _inside(ns, window, run_ns):
    """True/False/None (undecided): N* against window [lo, hi] (None: open); a censored N* is a bound at the rungs
    run."""
    lo, hi = window
    if ns.get("n") is not None:
        x = ns["n"]
        return (lo is None or x >= lo) and (hi is None or x <= hi)
    if not run_ns or ns.get("censored") not in (">=", "<"):
        return None
    if ns["censored"] == ">=":  # N* >= the highest rung run
        top = max(run_ns)
        if hi is None:
            return True if lo is None or top >= lo else None
        return False if top > hi else None
    bottom = min(run_ns)  # N* < the lowest rung run
    if lo is None:
        return True if hi is None or bottom <= hi else None
    return False if bottom <= lo else None


def _score_t3(pred, meas, cell):
    key = "TA" if cell == "A" else "TC"
    t3 = pred["T"]["T3"]
    rows = []
    for a in ARMS3:
        cb = t3["call_bootstrap"][cell][a]
        win = widen(cb["interval"], PARTS[key]["ladder"])
        m = _measured_cell(meas, key, a)
        if m is None:
            rows.append({"arm": a, "n_star": None, "gap": cb, "window": win, "inside": None, "status": "not run"})
            continue
        rows.append({"arm": a, "n_star": m["n_star"], "gap": cb, "window": win,
                     "inside": _inside(m["n_star"], win, [n for n, r in m["readings"].items() if r.get("seeds")])})
    ins = [r["inside"] for r in rows]
    outcome = FAILS if False in ins else HOLDS if all(x is True for x in ins) else "not decided"
    return {"claim": t3["claim"], "arms": rows, "outcome": outcome}


def _h_pair(host, arm):
    if None in (host.get("lo"), host.get("hi"), arm.get("lo"), arm.get("hi")):
        return "not read"
    if host["lo"] > arm["hi"]:
        return "H2"
    if host["hi"] < arm["lo"]:
        return "H3"
    return "H1"


def _score_h(pred, meas):
    host = (_measured_cell(meas, "H", HOST_ARM) or {}).get("n_star") or {}
    pairs = []
    for a in ARMS3:
        arm = (_measured_cell(meas, "TA", a) or {}).get("n_star") or {}
        rd = _h_pair(host, arm)
        tax = None
        if rd == "H2" and host.get("n") and arm.get("n") is not None:
            tax = (host["n"] - arm["n"]) / host["n"]
        want = (pred["H"].get("readings") or {}).get(a)
        score = "not read" if rd == "not read" else "not predicted" if want is None else "in" if want == rd else "out"
        pairs.append({"arm": a, "host": host, "arm_n_star": arm, "reading": rd, "tax": tax, "predicted": want,
                      "score": score})
    rs = [p["reading"] for p in pairs]
    outcome = ("not read" if "not read" in rs else rs[0] if len(set(rs)) == 1 else "mixed")
    return {"pairs": pairs, "outcome": outcome,
            "mde": pred["H"]["mde"]["if_h1"] if outcome == "H1" else None,
            "cell": (_hand_rows(pred["cells"]["H"], meas, "H", (HOST_ARM,)) if pred.get("h_sealed") is True
                     else {"unsealed": "h_sealed"})}  # ruling R28: the hand cell has its own seal


def _fixed(meas, key, arm, n):
    return (((meas.get("fixed") or {}).get(key) or {}).get(arm) or {}).get(n)


def _score_x1(pred, meas):
    x1, arm = pred["X1"], pred["X1"]["arm"]
    n = x1["X1a"]["n"]
    off, on = _fixed(meas, "X1off", arm, n), _fixed(meas, "X1on", arm, n)
    a = {"claim": x1["X1a"]["claim"], "off": off and off.get("p95"), "on": on and on.get("p95")}
    if not off or not on or off.get("p95") is None or None in (on.get("p95"), on.get("lo"), on.get("hi")):
        a.update(outcome=NOT_TESTED, half_width=None)
    else:
        half = (on["hi"] - on["lo"]) / 2.0
        a.update(half_width=half, outcome=HOLDS if on["p95"] - off["p95"] > half else FAILS)
    b512 = _fixed(meas, "X1off", arm, x1["X1b"]["n"])
    psi = None if not b512 else b512.get("psi_p95")
    b = {"claim": x1["X1b"]["claim"], "psi_p95": psi,
         "outcome": NOT_TESTED if psi is None else HOLDS if psi >= x1["X1b"]["psi_cpu_some_p95_min"] else FAILS}
    fz = x1["falsify"]
    diffs = {}
    for k in fz["metrics"]:
        x, y = (off or {}).get(k), (on or {}).get(k)
        diffs[k] = None if x is None or not y else abs(x - y) / y
    if a["outcome"] == HOLDS:
        f = "not falsified"
    elif a["outcome"] != FAILS or None in diffs.values():
        f = NOT_TESTED
    else:
        f = "falsified" if all(v <= fz["within"] for v in diffs.values()) else "cache sharing named"
    return {"X1a": a, "X1b": b, "falsify": {"outcome": f, "diffs": diffs, "within": fz["within"]}}


def _score_x2(pred, meas):
    x2 = pred["X2"]
    n, arms = x2["n"], x2["arms"]
    manip = (meas.get("x2") or {}).get("manip") or {}
    gate = {s: (manip.get(s) or {}).get("pass") for s in ("deep", "shallow")}

    def blocked(settings):
        bad = [s for s in settings if gate[s] is not True]
        if not bad:
            return None
        return "manipulation check %s: %s" % ("failed" if all(gate[s] is False for s in bad) else "not passed",
                                              ", ".join(bad))

    def cell(setting, arm):
        return _fixed(meas, "X2" + setting, arm, n) or {}

    def overall(per):
        vs = list(per.values())
        return FAILS if FAILS in vs else HOLDS if vs and all(v == HOLDS for v in vs) else NOT_TESTED

    out = {"manipulation": {s: dict(manip.get(s) or {}, **{"pass": gate[s]}) for s in gate}}
    why = blocked(("deep", "shallow"))
    if why:
        out["X2a"] = {"outcome": "not scored", "why": why}
        out["X2b"] = {"outcome": "not scored", "why": why}
    else:
        step = x2["X2a"]["min_step_mhz"]
        per = {}
        for arm in arms:
            c = [cell(s, arm).get("busy_mhz") for s in ("deep", "base", "shallow")]
            per[arm] = NOT_TESTED if None in c else HOLDS if c[0] - c[1] > step and c[1] - c[2] > step else FAILS
        out["X2a"] = {"outcome": overall(per), "arms": per}
        per = {}
        for arm in arms:
            d, b, s = (cell(x, arm) for x in ("deep", "base", "shallow"))
            vals = [r.get(k) for r in (d, b, s) for k in ("p95", "lo", "hi")]
            if None in vals:
                per[arm] = NOT_TESTED
                continue

            def below(x, y):
                return x["p95"] < y["lo"] and y["p95"] > x["hi"]
            per[arm] = HOLDS if below(d, b) and below(b, s) else FAILS
        out["X2b"] = {"outcome": overall(per), "arms": per}
    why = blocked(("deep",))
    ex = (meas.get("x2") or {}).get("exit_latency_sum_us")
    if why:
        out["X2c"] = {"outcome": "not scored", "why": why}
    elif ex is None:
        out["X2c"] = {"outcome": NOT_TESTED, "why": "no cpuidle exit latencies"}
    else:
        bound = x2["X2c"]["factor"] * ex / 1000.0
        per, rise = {}, {}
        for arm in arms:
            d, b = cell("deep", arm).get("subsec_p95_ms"), cell("base", arm).get("subsec_p95_ms")
            rise[arm] = None if d is None or b is None else d - b
            per[arm] = NOT_TESTED if rise[arm] is None else HOLDS if rise[arm] <= bound else FAILS
        out["X2c"] = {"outcome": overall(per), "arms": per, "rise_ms": rise, "bound_ms": bound,
                      "exit_latency_sum_us": ex}
    out["falsify"] = X2_FALSIFIED if out["X2a"]["outcome"] == FAILS else None  # X2a is read only with the check passed
    return out


def _score_cp(pred, meas):
    rows = _hand_rows(pred["cells"]["Cp"], meas, "Cp", ARMS3)
    q1 = pred["Cp_q1"]
    res = _measured_cell(meas, "Cp", "e24-resident")
    want = q1["resident_first_fail_memory_host"]
    # no failed rung, or a labelled rung whose label cannot be computed (ruling R27): not tested, never False
    got = None if res is None or _censored(res) or res["label"] is None else res["label"] == "memory_host"
    mh = {"predicted": want, "measured": got, "outcome": NOT_TESTED if got is None else HOLDS if got == want else FAILS}
    lad = PARTS["Cp"]["ladder"]
    keys = {}
    for a in ARMS3:
        m = _measured_cell(meas, "Cp", a)
        if m is not None:
            keys[a] = (_idx(lad, m["range"].get("hi")), _idx(lad, m["range"].get("lo")))
    order = sorted(keys, key=lambda a: keys[a])
    ties = [a for a in order if list(keys.values()).count(keys[a]) > 1]
    if len(keys) < 3:
        oc = NOT_TESTED
    elif ties:
        oc = "tie: %s" % ", ".join(ties)
    else:
        oc = HOLDS if order == q1["order"] else FAILS
    return {"arms": rows, "q1": {"memory_host": mh, "order": {"predicted": q1["order"], "measured": order,
                                                              "outcome": oc}}}


def _m_arm(arm):
    return M_ARM_NAMES[arm]


def _score_m(pred, meas, src):
    """src: {cell: the M file (parsed) that predicts it} (m_sources)."""
    rows = []
    for c in M_SCORED:  # never M_NOT_SCORED: they repeat E24's conditions (SPEC §7)
        sealed = pred.get(M_CELL_SEAL[c]) is True
        arms = FIXED[c]["arms"] if c in FIXED else PARTS[c]["arms"]
        for a in arms:
            mp = (((src.get(c) or {}).get("cells") or {}).get(c) or {}).get(_m_arm(a))
            row = {"cell": c, "arm": a, "predicted": mp, "steps": None}
            if not sealed:
                row["score"] = "not scored: part unsealed"
            elif not isinstance(mp, dict) or mp.get("pending"):  # review 5106278072: an error, never "pending"
                raise ValueError("M: sealed cell %s, arm %s: M has %s for %s" % (
                    c, a, "only a pending entry" if isinstance(mp, dict) else "no prediction", _m_arm(a)))
            elif c in FIXED:
                row.update(_score_m_fixed(meas, c, a, mp))
            else:
                row.update(_score_m_ladder(meas, c, a, mp))
            rows.append(row)
    return {"rows": rows, "not_scored_on": list(M_NOT_SCORED)}


def _score_m_ladder(meas, c, a, mp):
    m = _measured_cell(meas, c, a)
    if m is None:
        return {"score": "not run"}
    s = score_range(mp["range"], m["range"], PARTS[c]["ladder"], below=mp.get("below_ladder") is True)
    ns = m["n_star"]
    mn = mp.get("n_star")
    inside = None
    if mn is not None and ns.get("lo") is not None and ns.get("hi") is not None:
        inside = ns["lo"] <= mn <= ns["hi"]
    return {"score": fmt_score(s, _censored(m)), "steps": s["steps"], "measured": m["range"], "n_star": ns,
            "n_star_m": mn, "n_star_m_censored": mp.get("censored"),
            "n_star_diff": None if mn is None or ns.get("n") is None else ns["n"] - mn, "n_star_inside": inside,
            "label_m": mp.get("label"), "label": m["label"]}


def _score_m_fixed(meas, c, a, mp):
    rungs = {}
    for k, v in sorted((mp.get("rungs") or {}).items(), key=lambda kv: int(kv[0])):
        n = int(k)
        got = _fixed(meas, c, a, n)
        if not got or got.get("p95") is None:
            rungs[n] = {"predicted": v.get("p95"), "measured": None}
            continue
        inside = None if got.get("lo") is None else got["lo"] <= v["p95"] <= got["hi"]
        rungs[n] = {"predicted": v.get("p95"), "measured": got["p95"], "lo": got.get("lo"), "hi": got.get("hi"),
                    "error": got["p95"] - v.get("p95"), "inside": inside}
    return {"score": "scored" if any(r["measured"] is not None for r in rungs.values()) else "not run",
            "rungs": rungs}


def m_sources(pred, base=E26_DIR):
    """{cell: the parsed M file that predicts it}: the base file for M_BASE_CELLS, each extension's file for its
    cell; a cell whose file is not given or missing is absent (scored as pending)."""
    m = pred.get("M") or {}
    entries = dict({c: m for c in M_BASE_CELLS}, **{c: (m.get("extensions") or {}).get(c) or {}
                                                     for c in M_EXTENSIONS})
    out, cache = {}, {}
    for c, e in entries.items():
        f = e.get("file")
        if not f or not os.path.isfile(os.path.join(base, f)):
            continue
        p = os.path.join(base, f)
        if p not in cache:
            cache[p] = _load(p)
        out[c] = cache[p]
    return out


def score_part(pred, meas, unit, base=E26_DIR):
    """The scored outcome of one unit (UNITS) of a sealed pred against meas (results.measure). Unsealed when the
    unit's flag is false (SEAL_OF). M is scored from its sealed files only (m_sources: M.file and M.extensions, whose
    sha256 check_predictions checks): there is no other model input, so nothing can bypass M's seal."""
    flag = SEAL_OF[unit]
    if pred.get(flag) is not True:
        raise Unsealed("%s: %s is false: its predictions are not scored (SPEC §10)" % (unit, flag))
    if unit == "M":
        return _score_m(pred, meas, m_sources(pred, base))
    if unit in ("T1", "T2"):
        return _score_t_eq(pred, meas, unit)
    if unit in ("T3A", "T3C"):
        return _score_t3(pred, meas, unit[-1])
    if unit == "H":
        return _score_h(pred, meas)
    if unit == "X1":
        return _score_x1(pred, meas)
    if unit == "X2":
        return _score_x2(pred, meas)
    if unit == "D":
        return {"arms": _hand_rows(pred["cells"]["D"], meas, "D", ARMS3)}
    if unit == "Cp":
        return _score_cp(pred, meas)
    raise KeyError(unit)


def scorecard(pred, meas, base=E26_DIR):
    """{unit: score_part's result, {"unsealed": flag} or {"invalid": [error, ...]}} for every unit."""
    errs = check_predictions(pred, base)
    if errs:
        return {u: {"invalid": errs} for u in UNITS}
    out = {}
    for u in UNITS:
        try:
            out[u] = score_part(pred, meas, u, base)
        except Unsealed:
            out[u] = {"unsealed": SEAL_OF[u]}
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["score"]:
        import argparse
        import results
        ap = argparse.ArgumentParser(prog="check_predictions.py score")
        ap.add_argument("runs")
        ap.add_argument("--predictions", default=DEFAULT)
        ap.add_argument("--base-khz", type=int, default=results.BASE_KHZ)
        a = ap.parse_args(argv[1:])
        pred = _load(a.predictions)
        card = scorecard(pred, results.measure(a.runs, base_khz=a.base_khz))
        print(json.dumps(card, indent=1, sort_keys=True, default=str))
        return 0
    path = argv[0] if argv else DEFAULT
    errs = check_predictions(_load(path))
    for e in errs:
        print(e)
    print("%s: %s" % (path, "valid" if not errs else "%d error(s)" % len(errs)), file=sys.stderr)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
