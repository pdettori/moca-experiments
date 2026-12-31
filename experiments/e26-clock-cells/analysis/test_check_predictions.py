"""Tests for check_predictions.py (SPEC §6, §7, §10): the predictions file, the chain's reads of it, and the scoring of
sealed parts against the mini fixture (testdata/make_mini.py).

Run: python3 -m pytest experiments/e26-clock-cells/analysis/test_check_predictions.py -q
(E24's analysis has files of the same names: run the two suites in separate pytest invocations.)
"""
import copy
import json
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_predictions as C  # noqa: E402
import cluster  # noqa: E402
import make_thresholds as MT  # noqa: E402
import results as R  # noqa: E402
import verdict as V  # noqa: E402

E26 = os.path.normpath(os.path.join(HERE, ".."))
PRED = os.path.join(E26, "predictions.json")
MINI = os.path.join(HERE, "testdata", "e26-mini")
RUNS = os.path.join(MINI, "runs")
M_MINI = os.path.join(MINI, "predictions-M.json")
RIG = os.path.join(E26, "rig")
CHAINLIB = os.path.join(E26, "..", "e24-density-model", "rig", "chainlib.py")
CHAIN26 = os.path.join(RIG, "chain26.py")
FLAGS = ("m_sealed", "full_sealed", "capped_sealed", "cprime_sealed", "h_sealed", "d_sealed")


def load(p):
    with open(p) as f:
        return json.load(f)


def template():
    return load(PRED)


def filled(flags=FLAGS):
    """The template with every hand-written value filled in and the given flags true."""
    p = template()
    rng = lambda lo, hi, ns, lab: {"range": [lo, hi], "n_star": ns, "label": lab}  # noqa: E731
    p["cells"]["H"]["e26-host"] = rng(256, 288, 300.0, "none")
    p["cells"]["D"] = {"e24-resident": rng(384, 448, 420.0, "cpu"), "e24-sbx": rng(320, 384, 360.0, "cpu"),
                       "e24-lease": rng(384, 448, 430.0, "cpu")}
    p["cells"]["Cp"] = {"e24-resident": rng(1024, 1280, 1200.0, "memory_host"),
                        "e24-sbx": rng(2560, 3072, 2900.0, "none"), "e24-lease": rng(1536, 1792, 1700.0, "none")}
    p["Cp_q1"]["resident_first_fail_memory_host"] = True
    p["Cp_q1"]["order"] = ["e24-resident", "e24-lease", "e24-sbx"]
    p["H"]["readings"] = {"e24-resident": "H1", "e24-sbx": "H2", "e24-lease": "H1"}
    p["M"]["file"] = os.path.relpath(M_MINI, E26)
    p["M"]["sha256"] = C.sha256(M_MINI)
    for c in C.M_EXTENSIONS:  # the mini M holds the extensions' cells too
        p["M"]["extensions"][c].update(file=os.path.relpath(M_MINI, E26), sha256=C.sha256(M_MINI))
    classes = ("build", "read")
    p["n1_thresholds"] = {pt: {a: {c: 10.0 for c in classes} for a in C.ARMS3}
                          for pt in ("default", "lowduty", "pin2700")}
    for k in FLAGS:
        p[k] = k in flags
    return p


@pytest.fixture(scope="module")
def meas():
    return R.measure(RUNS, base_khz=2400000)


@pytest.fixture(scope="module")
def m_pred():
    return load(M_MINI)


# --- the file and the chain's reads of it ----------------------------------------------------------------------------

def test_template_is_unsealed_and_valid():
    p = template()
    assert all(p[k] is False for k in FLAGS)
    assert C.check_predictions(p, base=E26) == []
    for part in ("H", "D", "Cp"):
        for arm, x in p["cells"][part].items():
            assert x == {"range": None, "n_star": None, "label": None}, (part, arm)


def run(*argv):
    return subprocess.run([sys.executable] + [str(a) for a in argv], capture_output=True, text=True)


def chain_arrays():
    """chain.sh's ladders and fixed rungs, as written there."""
    src = open(os.path.join(RIG, "chain.sh")).read()
    out = {}
    for name in ("LADDER_TA", "LADDER_TC", "LADDER_H", "LADDER_D", "LADDER_CP", "X1_OFF", "X1_ON", "X2_RUNS"):
        m = re.search(r"^%s=\(([^)]*)\)" % name, src, re.M)
        out[name] = m.group(1).split()
    return out


def test_ladders_and_tags_match_the_chain():
    a = chain_arrays()
    assert [int(x) for x in a["LADDER_TA"]] == C.PARTS["TA"]["ladder"] == template()["T"]["cells"]["A"]["ladder"]
    assert [int(x) for x in a["LADDER_TC"]] == C.PARTS["TC"]["ladder"] == template()["T"]["cells"]["C"]["ladder"]
    assert [int(x) for x in a["LADDER_H"]] == C.PARTS["H"]["ladder"]
    assert [int(x) for x in a["LADDER_D"]] == C.PARTS["D"]["ladder"]
    assert [int(x) for x in a["LADDER_CP"]] == C.PARTS["Cp"]["ladder"]
    assert sorted({int(r.split(":")[0]) for r in a["X1_OFF"]}) == C.FIXED["X1off"]["rungs"]
    assert sorted({int(r.split(":")[0]) for r in a["X1_ON"]}) == C.FIXED["X1on"]["rungs"]
    assert sorted({int(r.split(":")[0]) for r in a["X2_RUNS"]}) == C.FIXED["X2base"]["rungs"] == [1024]
    src = open(os.path.join(RIG, "chain.sh")).read()
    for key in list(C.PARTS) + list(C.FIXED):
        tag = (C.PARTS.get(key) or C.FIXED.get(key))["tag"]
        if key.startswith("X2"):  # chain.sh: tag "x2$MANIP" over X2_SETTINGS
            assert '"x2$MANIP"' in src and re.search(r"^X2_SETTINGS=\([^)]*\b%s\b" % tag[2:], src, re.M), tag
        else:
            assert re.search(r"\b%s\b" % tag, src), tag


def test_manipulation_thresholds_match_chain26():
    sys.path.insert(0, RIG)
    import chain26  # noqa: E402
    man = template()["X2"]["manipulation"]
    assert tuple(man["deep"]["states"]) == chain26.DEEP_OFF
    assert tuple(man["shallow"]["states"]) == chain26.SHALLOW_OFF
    assert man["deep"]["max_share"] == man["shallow"]["max_share"] == chain26.MANIP_MAX


def test_chain_readers_against_the_template(tmp_path):
    """chain.sh's own readers (E24's chainlib.py sealed and start, chain26.py n1check) on the committed template."""
    for k in FLAGS:
        assert run(CHAINLIB, "sealed", PRED, k).returncode == 1, k  # false: not sealed
    for part, arm, ladder in (("H", "e26-host", C.PARTS["H"]["ladder"]), ("D", "e24-sbx", C.PARTS["D"]["ladder"]),
                              ("Cp", "e24-resident", C.PARTS["Cp"]["ladder"])):
        r = run(CHAINLIB, "start", PRED, part, arm, *ladder)
        assert r.returncode != 0 and "range" in (r.stdout + r.stderr), (part, arm)  # null: no start rung
    # filled: the same key paths give the start rung (two rungs below range[0]) and the seals
    p = filled()
    fp = tmp_path / "pred.json"
    fp.write_text(json.dumps(p))
    for k in FLAGS:
        assert run(CHAINLIB, "sealed", fp, k).returncode == 0, k
    r = run(CHAINLIB, "start", fp, "H", "e26-host", *C.PARTS["H"]["ladder"])
    assert (r.returncode, r.stdout.strip()) == (0, "192")  # range [256, 288]: two rungs below 256
    r = run(CHAINLIB, "start", fp, "Cp", "e24-resident", *C.PARTS["Cp"]["ladder"])
    assert (r.returncode, r.stdout.strip()) == (0, "768")  # 1024 is the ladder's second rung: clamped to the first
    # n1check: a probe with 20 build calls, against the template's table (no build threshold) and the filled one
    probe = tmp_path / "N1-ta-check-build"
    probe.mkdir()
    probe.joinpath("calls.jsonl").write_text("".join(json.dumps(
        {"class": "build", "planned_dur_ms": 2000, "tail_ms": 0, "observed_ms": 2005.0, "status": "ok",
         "in_window": True}) + "\n" for _ in range(20)))
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"class_medians": {"build": 0.0}, "global_median_ms": 0.0}))
    argv = [CHAIN26, "n1check", "--baseline", base, "--point", "default", "--arm", "e24-resident"]
    r = run(*argv, "--pred", PRED, "--out", tmp_path / "t.json", probe)
    assert r.returncode == 0, r.stdout + r.stderr  # the committed table (the seal package): 5 ms off, within
    assert load(tmp_path / "t.json")["classes"]["build"]["threshold_ms"] == \
        template()["n1_thresholds"]["default"]["e24-resident"]["build"]
    nt = template()
    del nt["n1_thresholds"]["default"]["e24-resident"]["build"]
    np_ = tmp_path / "no-build.json"
    np_.write_text(json.dumps(nt))
    r = run(*argv, "--pred", np_, "--out", tmp_path / "n.json", probe)
    assert r.returncode == 3, r.stdout + r.stderr  # a class without a threshold: a rig error
    r = run(*argv, "--pred", fp, "--out", tmp_path / "f.json", probe)
    assert r.returncode == 0, r.stdout + r.stderr  # 5 ms off, threshold 10 ms
    assert load(tmp_path / "f.json")["classes"]["build"]["threshold_ms"] == 10.0


def test_sealed_flags_require_their_values():
    p = template()
    p["H"]["readings"] = {a: None for a in C.ARMS3}  # the seal package fills these: emptied to test the checks
    del p["n1_thresholds"]
    p["full_sealed"] = True
    errs = C.check_predictions(p, base=E26)
    for want in ("m_sealed", "H.readings.e24-sbx", "n1_thresholds.default", "n1_thresholds.pin2700"):
        assert any(want in e for e in errs), (want, errs)
    # capped and C′ parts wait for their seals; cells.H waits for h_sealed (ruling R28)
    assert not any("cells.D" in e or "cells.Cp" in e or "cells.H" in e for e in errs)
    p["h_sealed"] = True
    errs = C.check_predictions(p, base=E26)
    for want in ("cells.H.e26-host.range", "cells.H.e26-host.label"):
        assert any(want in e for e in errs), (want, errs)
    p = filled(("m_sealed", "full_sealed"))
    assert C.check_predictions(p, base=E26) == []
    p["cells"]["H"]["e26-host"]["range"] = [256, 300]  # 300 is not on H's ladder
    assert any("cells.H.e26-host.range" in e for e in C.check_predictions(p, base=E26))
    p = filled()
    p["cells"]["D"]["e24-sbx"]["label"] = "memory_budget"  # only e24-lease can get it (E24 §4.2)
    assert any("cells.D.e24-sbx.label" in e for e in C.check_predictions(p, base=E26))
    p = filled()
    p["M"]["sha256"] = "0" * 64  # M changed after its seal
    assert any("M.sha256" in e for e in C.check_predictions(p, base=E26))
    p = filled()
    p["Cp_q1"]["order"] = ["e24-resident", "e24-sbx"]
    assert any("Cp_q1.order" in e for e in C.check_predictions(p, base=E26))
    assert C.check_predictions(filled(), base=E26) == []


def test_sealed_constants_equal_the_codes():
    """At a seal the rule block and T's, X1's and X2's constants must be what cluster.py, verdict.py, chain.sh and
    chain26.py apply."""
    assert C.constant_errors(template()) == []
    t = template()
    t["rule"]["equivalence_delta"] = 0.03
    assert C.check_predictions(t, base=E26) == []  # unsealed: not checked
    for path, bad, want in ((("rule", "equivalence_delta"), 0.03, "rule.equivalence_delta"),
                            (("rule", "bootstrap_draws"), 500, "rule.bootstrap_draws"),
                            (("rule", "tail_limit"), 1.2, "rule.tail_limit"),
                            (("T", "cells", "A", "ladder"), [160, 192, 256], "T.cells.A.ladder"),
                            (("T", "cells", "C", "seeds"), [1, 2, 3], "T.cells.C.seeds"),
                            (("X1", "off", "rungs"), {"448": [1]}, "X1.off.rungs"),
                            (("X2", "seeds"), [1], "X2.n"),
                            (("X2", "manipulation", "deep", "max_share"), 0.1, "X2.manipulation.deep")):
        p = filled(("m_sealed",))
        x = p
        for k in path[:-1]:
            x = x[k]
        x[path[-1]] = bad
        errs = C.check_predictions(p, base=E26)
        assert any(e.startswith(want) for e in errs), (path, errs)


def test_m_base_pinned_extensions_sealed_with_their_part(tmp_path):
    """Ruling R26: M's base file (D, Cp) is fixed at m_sealed; H and X1off come later as their own files."""
    m = load(M_MINI)
    base = {"experiment": "E26", "model": "M", "cells": {c: m["cells"][c] for c in ("D", "Cp")}}
    bp = tmp_path / "predictions-M.json"
    bp.write_text(json.dumps(base))
    p = filled(("m_sealed",))
    p["M"].update(file=str(bp), sha256=C.sha256(str(bp)))
    for c in C.M_EXTENSIONS:
        p["M"]["extensions"][c] = {"file": None, "sha256": None}
    assert C.check_predictions(p, base=E26) == []  # m_sealed alone: no extension needed yet
    # the extensions are added later, in their own files: the base sha does not move
    sealed_base = p["M"]["sha256"]
    for c in C.M_EXTENSIONS:
        ep = tmp_path / ("predictions-M-%s.json" % c)
        ep.write_text(json.dumps({"experiment": "E26", "model": "M", "extension": c, "cells": {c: m["cells"][c]}}))
        p["M"]["extensions"][c] = {"file": str(ep), "sha256": C.sha256(str(ep))}
    p["full_sealed"] = True
    assert C.check_predictions(p, base=E26) == [] and p["M"]["sha256"] == sealed_base
    src = C.m_sources(p, base=E26)
    assert set(src) == {"D", "Cp", "H", "X1off"} and "H" not in src["D"]["cells"]
    # an extension missing at full_sealed
    q = copy.deepcopy(p)
    q["M"]["extensions"]["X1off"] = {"file": None, "sha256": None}
    assert any(e.startswith("M.extensions.X1off.file") for e in C.check_predictions(q, base=E26))
    # an extension that is pending in its file
    ep = tmp_path / "predictions-M-H.json"
    ep.write_text(json.dumps({"cells": {"H": {"host": {"pending": "no planned inputs"}}}}))
    q = copy.deepcopy(p)
    q["M"]["extensions"]["H"] = {"file": str(ep), "sha256": C.sha256(str(ep))}
    assert any("M.extensions.H" in e and "pending" in e for e in C.check_predictions(q, base=E26))
    # the base tampered with after m_sealed (an extension written into it, say): an error
    base["cells"]["H"] = m["cells"]["H"]
    bp.write_text(json.dumps(base))
    errs = C.check_predictions(p, base=E26)
    assert any(e.startswith("M.sha256") and "changed since its seal" in e for e in errs), errs


def test_m_arm_names_are_fixed_in_code(meas):
    """Review 5106278072: the measured arm -> M arm map is the code's (planned.ARM_ALIASES inverted, plus the host
    arm), not predictions.json's; a file that carries a different map is invalid at a seal."""
    sys.path.insert(0, os.path.join(HERE, "clock-model"))
    import planned  # noqa: E402
    assert C.M_ARM_NAMES == dict({v: k for k, v in planned.ARM_ALIASES.items()}, **{"e26-host": "host"})
    assert "arm_names" not in template()["M"]
    p = filled()
    assert C.check_predictions(p, base=E26) == []
    for bad in ({"e24-resident": "resident-inf", "e24-sbx": "lease", "e24-lease": "sbx", "e26-host": "host"}, {}):
        q = copy.deepcopy(p)
        q["M"]["arm_names"] = bad  # swapped, or dropped to an empty map
        assert any(e.startswith("M.arm_names") for e in C.check_predictions(q, base=E26)), bad
    q = copy.deepcopy(p)
    q["M"]["arm_names"] = dict(C.M_ARM_NAMES)
    assert C.check_predictions(q, base=E26) == []
    # a swapped map in the file does not move the scoring: sbx is still scored against M's sbx
    q["M"]["arm_names"] = {"e24-sbx": "lease", "e24-lease": "sbx"}
    rows = {(r["cell"], r["arm"]): r for r in C.score_part(q, meas, "M", base=E26)["rows"]}
    m = load(M_MINI)
    assert rows[("Cp", "e24-sbx")]["predicted"] == m["cells"]["Cp"]["sbx"]


def test_sealed_m_cell_without_the_arm_is_an_error(tmp_path, meas):
    """Review 5106278072: a sealed cell whose arm has no M entry is an error (check_predictions, and score_part
    raises), never a "pending" row."""
    m = load(M_MINI)
    del m["cells"]["D"]["sbx"]
    mp = tmp_path / "predictions-M.json"
    mp.write_text(json.dumps(m))
    p = filled()
    p["M"].update(file=str(mp), sha256=C.sha256(str(mp)))
    errs = C.check_predictions(p, base=E26)
    assert any("cells.D has no sbx" in e and "e24-sbx" in e for e in errs), errs
    assert "invalid" in C.scorecard(p, meas, base=E26)["M"]
    with pytest.raises(ValueError, match="sealed cell D, arm e24-sbx"):
        C.score_part(p, meas, "M", base=E26)
    # unsealed D: not scored, no error from the scorer
    p["capped_sealed"] = p["d_sealed"] = False
    rows = {(r["cell"], r["arm"]): r for r in C.score_part(p, meas, "M", base=E26)["rows"]}
    assert rows[("D", "e24-sbx")]["score"] == "not scored: part unsealed"


def test_h_and_d_hand_cells_have_their_own_seals(meas):
    """Ruling R28: cells.H and cells.D are written from their parts' calibrations (SPEC §10), so they are sealed by
    h_sealed and d_sealed, after full_sealed and capped_sealed; the template has both false."""
    t = template()
    assert t["h_sealed"] is False and t["d_sealed"] is False
    assert C.PARTS["H"]["seal"] == "h_sealed" and C.PARTS["D"]["seal"] == "d_sealed"
    # a flag before its stage's flag is an error
    p = filled(("m_sealed", "h_sealed", "d_sealed"))
    errs = C.check_predictions(p, base=E26)
    assert any(e.startswith("h_sealed needs full_sealed") for e in errs), errs
    assert any(e.startswith("d_sealed needs capped_sealed") for e in errs), errs
    # full_sealed without h_sealed: cells.H may stay null; capped_sealed without d_sealed: cells.D may stay null
    p = filled(("m_sealed", "full_sealed", "capped_sealed"))
    p["cells"]["H"]["e26-host"] = {"range": None, "n_star": None, "label": None}
    p["cells"]["D"] = {a: {"range": None, "n_star": None, "label": None} for a in C.ARMS3}
    assert C.check_predictions(p, base=E26) == []
    # ... and is scored as unsealed: H's readings are, its hand cell is not; D is refused
    card = C.scorecard(p, meas, base=E26)
    assert card["H"]["cell"] == {"unsealed": "h_sealed"} and "pairs" in card["H"]
    assert card["D"] == {"unsealed": "d_sealed"}
    with pytest.raises(C.Unsealed):
        C.score_part(p, meas, "D")
    # with its flag: the null cells are errors, and once filled they are scored
    for k, want in (("h_sealed", "cells.H.e26-host"), ("d_sealed", "cells.D.e24-resident")):
        q = copy.deepcopy(p)
        q[k] = True
        assert any(e.startswith(want) for e in C.check_predictions(q, base=E26)), k
    card = C.scorecard(filled(), meas, base=E26)
    assert isinstance(card["H"]["cell"], list) and "arms" in card["D"]


def test_x1_check_rung_threshold_needed_at_full_sealed():
    """Final review Important 4: X1's SMT-on check rung is gated by n1_thresholds.pin2700, so full_sealed needs it."""
    p = filled(("m_sealed", "full_sealed"))
    del p["n1_thresholds"]["pin2700"]
    assert any(e.startswith("n1_thresholds.pin2700.e24-resident is missing") for e in C.check_predictions(p, base=E26))


# --- scoring ---------------------------------------------------------------------------------------------------------

def test_checker_refuses_unsealed_part_scoring(meas, m_pred):
    p = template()
    for unit in C.UNITS:
        with pytest.raises(C.Unsealed):
            C.score_part(p, meas, unit)
    card = C.scorecard(p, meas, base=E26)
    assert all(card[u] == {"unsealed": C.SEAL_OF[u]} for u in C.UNITS), card
    p = filled(("m_sealed", "full_sealed"))
    card = C.scorecard(p, meas, base=E26)
    for u in C.UNITS:
        if C.SEAL_OF[u] in ("m_sealed", "full_sealed"):
            assert "unsealed" not in card[u], u
        else:
            assert card[u] == {"unsealed": C.SEAL_OF[u]}, u
    # M's rows on a cell whose part is not sealed are not scored either (D, Cp here)
    cells = {r["cell"] for r in card["M"]["rows"] if r["score"] != "not scored: part unsealed"}
    assert cells <= {"H", "X1off"}, card["M"]["rows"]
    # an invalid file scores nothing
    p["cells"]["H"]["e26-host"]["label"] = "disk"
    card = C.scorecard(p, meas, base=E26)
    assert all("invalid" in card[u] for u in C.UNITS)


def _dirs(point, arm, tag, n, seeds):
    return [os.path.join(RUNS, point, arm, "N%d-%s%s" % (n, tag, "" if s == 1 else "-s%d" % s)) for s in seeds]


def test_t1_equivalence_scored_per_pair(meas, m_pred):
    t1 = C.score_part(filled(), meas, "T1")
    pairs = [(r["n"], r["a"], r["b"]) for r in t1["pairs"]]
    assert pairs == [(n, a, b) for n in (192, 256) for a, b in C.PAIRS]
    for r in t1["pairs"]:
        a = V.rung_inputs(_dirs("default", r["a"], "ta", r["n"], (7, 8, 9)))[:2]
        b = V.rung_inputs(_dirs("default", r["b"], "ta", r["n"], (7, 8, 9)))[:2]
        assert r["reading"] == cluster.equivalence(a, b)["reading"], r
    got = {(r["n"], r["a"], r["b"]): r["reading"] for r in t1["pairs"]}
    assert all(got[(192, a, b)] == cluster.EQUIVALENT for a, b in C.PAIRS)
    assert got[(256, "e24-resident", "e24-sbx")] == cluster.A_AHEAD  # sbx 0.10 behind at 256
    assert got[(256, "e24-sbx", "e24-lease")] == cluster.B_AHEAD
    assert got[(256, "e24-resident", "e24-lease")] == cluster.EQUIVALENT
    assert t1["outcome"] == "fails"
    t2 = C.score_part(filled(), meas, "T2")
    assert len(t2["pairs"]) == 6 and t2["outcome"] == "holds"
    # an inconclusive pair with none ahead: inconclusive, not a tie and not a failure
    m2 = copy.deepcopy(meas)
    for r in m2["T_eq"]["C"][1024]:
        r["reading"] = cluster.INCONCLUSIVE
    assert C.score_part(filled(), m2, "T2")["outcome"] == "inconclusive"
    del m2["T_eq"]["C"][768]
    assert C.score_part(filled(), m2, "T2")["outcome"] == "not tested"


def test_t3_widened_by_one_ladder_step(meas, m_pred):
    lad = C.PARTS["TA"]["ladder"]
    assert C.widen([193, 242], lad) == [129, 306]  # both bounds in the 192-256 segment (64)
    assert C.widen([201, None], lad) == [137, None]  # an open bound stays open
    assert C.widen([100, 330], lad) == [68, 394]  # beyond the ladder: the end segments' widths (32, 64)
    assert C.widen([192, 256], lad) == [160, 320]  # at a rung: lo moves by the segment below, hi by the one above
    t3 = C.score_part(filled(), meas, "T3A")
    by = {r["arm"]: r for r in t3["arms"]}
    assert by["e24-sbx"]["window"] == [129, 306] and by["e24-sbx"]["inside"] is True
    assert t3["outcome"] == "holds"
    m2 = copy.deepcopy(meas)
    m2["ladders"]["TA"]["e24-sbx"]["n_star"] = {"n": 310.0, "lo": 300, "hi": 320, "censored": None}
    assert C.score_part(filled(), m2, "T3A")["outcome"] == "fails"
    m2["ladders"]["TA"]["e24-sbx"]["n_star"] = {"n": None, "lo": None, "hi": None, "censored": ">="}
    r = {x["arm"]: x for x in C.score_part(filled(), m2, "T3A")["arms"]}["e24-sbx"]
    assert r["inside"] is None  # >= 256 (its highest rung run): inside [129, 306] or above it, undecided
    assert C.score_part(filled(), m2, "T3A")["outcome"] == "not decided"
    m2["ladders"]["TA"]["e24-sbx"]["n_star"] = {"n": None, "lo": None, "hi": None, "censored": "<"}
    r = {x["arm"]: x for x in C.score_part(filled(), m2, "T3A")["arms"]}["e24-sbx"]
    assert r["inside"] is None  # < 160: inside [129, 306] or below it
    m2["ladders"]["TA"]["e24-resident"]["n_star"] = {"n": None, "lo": None, "hi": None, "censored": ">="}
    r = {x["arm"]: x for x in C.score_part(filled(), m2, "T3A")["arms"]}["e24-resident"]
    assert r["inside"] is True  # >= 320 inside [137, open)


def test_h_readings_mixed_case(meas, m_pred):
    m2 = copy.deepcopy(meas)
    ns = lambda n, lo, hi: {"n": n, "lo": lo, "hi": hi, "censored": None}  # noqa: E731
    m2["ladders"]["H"]["e26-host"]["n_star"] = ns(304.0, 290.0, 315.0)
    m2["ladders"]["TA"]["e24-resident"]["n_star"] = ns(283.0, 270.0, 295.0)  # overlaps: H1
    m2["ladders"]["TA"]["e24-sbx"]["n_star"] = ns(237.0, 230.0, 245.0)  # below, disjoint: H2
    m2["ladders"]["TA"]["e24-lease"]["n_star"] = ns(274.0, 250.0, 300.0)  # overlaps: H1
    h = C.score_part(filled(), m2, "H")
    by = {r["arm"]: r for r in h["pairs"]}
    assert [by[a]["reading"] for a in C.ARMS3] == ["H1", "H2", "H1"]
    assert h["outcome"] == "mixed"
    assert by["e24-sbx"]["tax"] == pytest.approx((304.0 - 237.0) / 304.0)
    assert by["e24-resident"]["tax"] is None
    assert [by[a]["score"] for a in C.ARMS3] == ["in", "in", "in"]  # predicted H1, H2, H1
    assert "mde" not in h or h["mde"] is None  # the bound is the result only when H1 holds for every arm
    m2["ladders"]["TA"]["e24-sbx"]["n_star"] = ns(320.0, 316.0, 330.0)  # host below: H3
    h = C.score_part(filled(), m2, "H")
    assert {r["arm"]: r["reading"] for r in h["pairs"]}["e24-sbx"] == "H3"
    assert {r["arm"]: r["score"] for r in h["pairs"]}["e24-sbx"] == "out"
    for a in C.ARMS3:
        m2["ladders"]["TA"][a]["n_star"] = ns(300.0, 280.0, 320.0)
    h = C.score_part(filled(), m2, "H")
    assert h["outcome"] == "H1" and "15–20%" in h["mde"]
    m2["ladders"]["TA"]["e24-lease"]["n_star"] = ns(300.0, None, None)  # no interval
    h = C.score_part(filled(), m2, "H")
    assert {r["arm"]: r["reading"] for r in h["pairs"]}["e24-lease"] == "not read"
    # the fixture end to end: every pair read from the measured intervals
    h = C.score_part(filled(), meas, "H")
    assert all(r["reading"] in ("H1", "H2", "H3") for r in h["pairs"]), h


def test_x1_predictions(meas, m_pred):
    x = C.score_part(filled(), meas, "X1")
    assert x["X1a"]["outcome"] == "holds"  # 1.08 vs 1.16
    assert x["X1b"]["outcome"] == "holds" and x["X1b"]["psi_p95"] == pytest.approx(1.5)
    assert x["falsify"]["outcome"] == "not falsified"
    m2 = copy.deepcopy(meas)
    m2["fixed"]["X1off"]["e24-resident"][448]["p95"] = 1.17  # above SMT on's 1.16
    x = C.score_part(filled(), m2, "X1")
    assert x["X1a"]["outcome"] == "fails"
    assert x["falsify"]["outcome"] == "falsified"  # LLC 2.0e6 vs 2.1e6, DRAM 1100 vs 1150: within 10%
    m2["fixed"]["X1off"]["e24-resident"][448]["llc_misses_per_s"] = 3.0e6
    assert C.score_part(filled(), m2, "X1")["falsify"]["outcome"] == "cache sharing named"


def test_x2_unscored_when_manipulation_fails(meas, m_pred):
    x = C.score_part(filled(), meas, "X2")
    assert x["manipulation"]["deep"]["pass"] is True
    assert x["manipulation"]["shallow"]["pass"] is False  # the fixture's shallow keeps C6 at 30%
    for k in ("X2a", "X2b"):
        assert x[k]["outcome"] == "not scored" and "shallow" in x[k]["why"], x[k]
    assert x["X2c"]["outcome"] == "holds"  # deep +0.2 ms against 2 x 182 us
    assert x["X2c"]["bound_ms"] == pytest.approx(0.364)
    assert x["falsify"] is None  # no X2a reading: nothing falsified
    m2 = copy.deepcopy(meas)
    m2["x2"]["manip"]["deep"]["pass"] = False
    x = C.score_part(filled(), m2, "X2")
    assert all(x[k]["outcome"] == "not scored" for k in ("X2a", "X2b", "X2c"))
    m2 = copy.deepcopy(meas)
    m2["x2"]["manip"]["shallow"]["pass"] = True
    x = C.score_part(filled(), m2, "X2")
    assert x["X2a"]["outcome"] == "holds" and x["X2b"]["outcome"] == "holds"  # 3400 > 3300 > 3250; 1.20 < 1.27 < 1.33
    for arm in ("e24-sbx", "e24-resident"):
        m2["fixed"]["X2shallow"][arm][1024]["busy_mhz"] = 3290.0  # 10 MHz below base: not more than 30
    x = C.score_part(filled(), m2, "X2")
    assert x["X2a"]["outcome"] == "fails" and x["falsify"] == "the C-state explanation is falsified"


def test_m_not_scored_on_T_X2base_X1baseline(meas, m_pred):
    assert set(m_pred["cells"]) >= {"T", "X2base", "X1on"}  # the mini M predicts them; the checker must not score them
    card = C.scorecard(filled(), meas, base=E26)
    rows = card["M"]["rows"]
    assert {r["cell"] for r in rows} == {"D", "Cp", "H", "X1off"}
    assert not any(r["cell"] in ("T", "TA", "TC", "X2base", "X1on") for r in rows)
    assert tuple(template()["M"]["scored_on"]) == C.M_SCORED
    assert tuple(template()["M"]["not_scored_on"]) == C.M_NOT_SCORED
    by = {(r["cell"], r["arm"]): r for r in rows}
    d = by[("D", "e24-resident")]
    assert d["score"] == "in"  # M [384, 448], measured 384-384 (448 fails)
    assert by[("D", "e24-sbx")]["score"] == "in"  # M [256, 320], measured 320-320
    assert by[("Cp", "e24-lease")]["score"].startswith("out")  # M [3072, 3072], measured 1536-1536: 4 steps low
    assert by[("Cp", "e24-lease")]["steps"] == -4
    assert by[("X1off", "e24-resident")]["rungs"][448]["measured"] == pytest.approx(1.08, abs=0.02)
    x = by[("X1off", "e24-resident")]["rungs"][448]  # Minor 6: the error is measured - predicted, as N*'s
    assert x["error"] == pytest.approx(x["measured"] - x["predicted"]) and x["predicted"] == 1.1


def test_hand_written_cells_and_q1(meas, m_pred):
    d = C.score_part(filled(), meas, "D")
    by = {r["arm"]: r for r in d["arms"]}
    assert by["e24-resident"]["measured"]["range"] == {"lo": 384, "hi": 384, "labelled": 448}
    assert by["e24-resident"]["range_score"] == {"in": True, "steps": 0}
    assert by["e24-resident"]["label_score"] == "in"  # cpu
    assert by["e24-lease"]["label_score"].startswith("not tested")  # 448 is the top run: no failure to label
    assert C.score_range([384, 448], {"lo": 256, "hi": 256, "labelled": 320}, C.PARTS["D"]["ladder"]) == {
        "in": False, "steps": -2}
    assert C.score_range([256, 320], {"lo": None, "hi": None, "labelled": 256}, C.PARTS["D"]["ladder"]) == {
        "in": False, "steps": -1}  # the ladder's first rung failed
    lad = C.PARTS["D"]["ladder"]
    assert C.score_range([256, 256], {"lo": 320, "hi": 320, "labelled": 384}, lad, below=True) == {
        "in": False, "steps": 2}  # M's below_ladder: one step below 256
    assert C.score_range([256, 256], {"lo": None, "hi": None, "labelled": 256}, lad, below=True) == {
        "in": True, "steps": 0}
    assert by["e24-resident"]["n_star_diff"] == pytest.approx(
        by["e24-resident"]["measured"]["n_star"]["n"] - 420.0)  # measured − predicted
    cp = C.score_part(filled(), meas, "Cp")
    assert cp["q1"]["memory_host"] == {"predicted": True, "measured": True, "outcome": "holds"}
    assert cp["q1"]["order"]["measured"] == ["e24-resident", "e24-lease", "e24-sbx"]
    assert cp["q1"]["order"]["outcome"] == "holds"


def test_unlabelled_labelled_rung_is_not_tested(meas, m_pred):
    """Ruling R27: a labelled rung whose label cannot be computed scores not tested, never False or out."""
    m2 = copy.deepcopy(meas)
    m2["ladders"]["Cp"]["e24-resident"]["label"] = None
    cp = C.score_part(filled(), m2, "Cp")
    assert cp["q1"]["memory_host"] == {"predicted": True, "measured": None, "outcome": "not tested"}
    by = {r["arm"]: r for r in cp["arms"]}
    assert by["e24-resident"]["label_score"].startswith("not tested")
    m2["ladders"]["D"]["e24-sbx"]["label"] = None
    by = {r["arm"]: r for r in C.score_part(filled(), m2, "D")["arms"]}
    assert by["e24-sbx"]["label_score"].startswith("not tested")


def test_make_thresholds_on_fixture(tmp_path):
    """The user's 2026-12-31 rule: threshold = max(50 ms, 3 x B), B the p95 of |added - class median| over the probe
    calls that produced the live baseline's class median; the generation is the dir that reproduces that median."""
    runs = os.path.join(MINI, "e24-cal", "runs")
    prov, table = MT.build(runs, points=("default",), arms=("e24-resident",))
    t = table["default"]["e24-resident"]
    cls = prov["points"]["default"]["e24-resident"]["classes"]
    assert t["build"] == 50.0 and cls["build"]["b_ms"] == 9.0  # 3 x 9 = 27: the 50 ms floor binds
    assert cls["build"]["matched"] == "N1-probe-build"  # its .prev dir's median is 40, not the baseline's 20
    assert t["test"] == 108.0 and cls["test"]["b_ms"] == 36.0  # 3 x 36
    assert cls["test"]["matched"] == "N1-probe-test.prev-20260102T000000Z"  # the renamed generation, not the newer
    assert cls["test"]["n"] == 20  # the out-of-window call is not counted
    assert t["read"] is None and "fewer than 20" in cls["read"]["why"]
    assert t["write"] is None and "reproduces" in cls["write"]["why"]
    p = tmp_path / "pred.json"
    p.write_text(json.dumps(template()))
    out = tmp_path / "thr.json"
    assert MT.main([runs, str(out), "--predictions", str(p), "--points", "default", "--arms", "e24-resident"]) == 0
    got = load(p)
    assert got["n1_thresholds"] == {"default": {"e24-resident": {"build": 50.0, "read": None, "test": 108.0,
                                                                 "write": None}}}
    src = got["n1_thresholds_source"]
    assert src["sha256"] == C.sha256(str(out)) and src["rule"] == MT.RULE
    assert (src["floor_ms"], src["cap_ms"], src["k_b"], src["min_calls"]) == (50.0, 1000.0, 3.0, 20)


def test_make_thresholds_rule():
    assert MT.threshold(0.0) == 50.0 and MT.threshold(16.0) == 50.0 and MT.threshold(17.0) == 51.0
    assert MT.threshold(333.0) == 999.0 and MT.threshold(334.0) == 1000.0 and MT.threshold(6551.0) == 1000.0  # cap
    calls = [{"observed_ms": 1000.0 + d, "planned_dur_ms": 1000, "tail_ms": 0} for d in range(-10, 10)]
    assert MT.jitter(calls, 0.0) == 9  # |d| sorted: 0, 1, 1, ..., 9, 9, 10; nearest-rank p95 is the 19th
    assert MT.MIN_CALLS == chain26_min_calls()


def chain26_min_calls():
    sys.path.insert(0, RIG)
    import chain26
    return chain26.MIN_CLASS_CALLS


def test_committed_thresholds_are_the_scripts_output():
    p = template()
    src = p["n1_thresholds_source"]
    path = os.path.join(E26, src["file"])
    assert C.sha256(path) == src["sha256"]
    assert src["rule"] == MT.RULE
    prov = load(path)
    assert prov["rule"] == MT.RULE
    for pt, arms in p["n1_thresholds"].items():
        for a, classes in arms.items():
            t = prov["points"][pt][a]
            want = {c: x["threshold_ms"] for c, x in t["classes"].items()}
            assert classes == want, (pt, a)
            assert t["check"]["reproduced"] is True, (pt, a)  # the matched probe dirs give baseline.json's B too
            for c, x in t["classes"].items():  # every class with >= 20 pooled probe calls has a threshold
                assert (x["threshold_ms"] is not None) == (x["n"] is not None and x["n"] >= MT.MIN_CALLS), (pt, a, c)
                if x["threshold_ms"] is not None:
                    assert abs(x["threshold_ms"] - min(1000.0, max(50.0, 3 * x["b_ms"]))) < 0.01, (pt, a, c)  # b_ms rounded
                    assert 50.0 <= x["threshold_ms"] <= 1000.0, (pt, a, c)
    assert set(p["n1_thresholds"]) == {"default", "lowduty", "pin2700"}


def test_no_model_override_bypasses_the_seal(tmp_path, meas):
    """Final review Important 1: M is scored only from the sealed files (M.file, M.extensions), by their sha256;
    neither CLI takes another model file, and the scoring API has no override."""
    other = tmp_path / "other-M.json"
    m = load(M_MINI)
    m["cells"]["D"]["resident-inf"] = {"range": [1024, 1024], "n_star": 1000.0, "label": "cpu"}
    other.write_text(json.dumps(m))
    pp = tmp_path / "pred.json"
    pp.write_text(json.dumps(filled()))
    r = run(os.path.join(HERE, "check_predictions.py"), "score", RUNS, "--predictions", pp, "--model", other)
    assert r.returncode == 2 and "--model" in r.stderr, r.stderr
    with pytest.raises(SystemExit) as e:
        R.main([RUNS, str(tmp_path / "out"), "--predictions", str(pp), "--model", str(other)], meas=meas)
    assert e.value.code == 2
    import inspect
    assert "m_pred" not in inspect.signature(C.scorecard).parameters
    assert "m_pred" not in inspect.signature(C.score_part).parameters
    # the sealed path still scores M from M.file
    rows = C.scorecard(filled(), meas, base=E26)["M"]["rows"]
    assert {r["cell"] for r in rows} == {"D", "Cp", "H", "X1off"}
