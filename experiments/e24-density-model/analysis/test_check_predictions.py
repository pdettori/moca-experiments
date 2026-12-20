"""Tests for check_predictions.py (SPEC §10): the predictions file's shape, both sets."""
import copy
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_predictions as C  # noqa: E402

PRED = os.path.join(HERE, "testdata", "predictions-template.json")  # the null template as first committed (R13)


def valid():
    """A filled predictions file that passes."""
    cells = {
        "A": {"e24-resident": {"range": [448, 512], "label": "cpu"},
              "e24-sbx": {"range": [320, 384], "label": "cpu"},
              "e24-lease": {"range": [384, 448], "label": "cpu"}},
        "B": {"e24-resident": {"range": [448, 576], "label": "cpu"}},
        "C": {"e24-resident": {"range": [1024, 1280], "label": "memory_host"},
              "e24-sbx": {"range": [2048, 3072], "label": "cpu"},
              "e24-lease": {"range": [1536, 1792], "label": "memory_budget"}},
    }
    model = {"cells": {"A": {a: {"range": [448, 512], "label": "cpu"} for a in C.CELL_ARMS["A"]},
                       "C": {a: {"range": [1024, 1280], "label": "memory_host"} for a in C.CELL_ARMS["C"]}},
             "crossover_duty": 0.0369}
    return {"sealed": False, "capped_sealed": False, "cells": cells,
            "freq": {"n160_max": 1.01, "n256_max": 1.03},
            "claims": {"c_resident_memory": True, "c_others_plus2": True, "b_within_one_of_a": True,
                       "a_resident_lease_cpu": True},
            "model": model}


def test_valid_file_passes():
    assert C.check_predictions(valid(), C.LADDERS) == []


def test_range_must_be_contiguous():
    for bad in ([512, 448], [448, 500], [448], [448, 512, 576], None, ["448", "512"]):
        p = valid()
        p["cells"]["A"]["e24-sbx"]["range"] = bad
        errs = C.check_predictions(p, C.LADDERS)
        assert any("cells.A.e24-sbx.range" in e for e in errs), (bad, errs)
    p = valid()
    p["cells"]["C"]["e24-sbx"]["range"] = [3072, 3072]  # a single rung, the ladder's top
    assert C.check_predictions(p, C.LADDERS) == []
    p["cells"]["C"]["e24-sbx"]["range"] = [448, 512]  # A's rungs are not on C's ladder
    assert any("cells.C.e24-sbx.range" in e for e in C.check_predictions(p, C.LADDERS))


def test_label_must_be_known():
    p = valid()
    p["cells"]["A"]["e24-resident"]["label"] = "disk"
    errs = C.check_predictions(p, C.LADDERS)
    assert any("cells.A.e24-resident.label" in e for e in errs)
    p = valid()
    p["cells"]["C"]["e24-resident"]["label"] = "memory_budget"  # SPEC §4.2: only the lease arm
    assert any("cells.C.e24-resident.label" in e for e in C.check_predictions(p, C.LADDERS))
    p = valid()
    p["cells"]["A"]["e24-sbx"]["label"] = "none"
    assert C.check_predictions(p, C.LADDERS) == []


def test_every_cell_and_arm_is_required():
    p = valid()
    del p["cells"]["A"]["e24-lease"]
    assert any("cells.A.e24-lease" in e for e in C.check_predictions(p, C.LADDERS))
    p = valid()
    del p["cells"]["C"]["e24-lease"]
    assert any("cells.C.e24-lease" in e for e in C.check_predictions(p, C.LADDERS, capped=True))
    p = valid()
    p["cells"]["B"]["e24-sbx"] = {"range": [448, 512], "label": "cpu"}  # cell B runs resident only
    assert any("cells.B.e24-sbx" in e for e in C.check_predictions(p, C.LADDERS))


def test_requires_section10_claims():
    for key in C.CLAIMS:
        p = valid()
        del p["claims"][key]
        assert any("claims.%s" % key in e for e in C.check_predictions(p, C.LADDERS)), key
    p = valid()
    p["claims"]["a_resident_lease_cpu"] = "yes"
    assert any("claims.a_resident_lease_cpu" in e for e in C.check_predictions(p, C.LADDERS))
    for key in ("n160_max", "n256_max"):
        p = valid()
        del p["freq"][key]
        assert any("freq.%s" % key in e for e in C.check_predictions(p, C.LADDERS)), key
    p = valid()
    del p["freq"]
    assert any("freq" in e for e in C.check_predictions(p, C.LADDERS))
    p = valid()
    p["sealed"] = "false"
    assert any("sealed" in e for e in C.check_predictions(p, C.LADDERS))


def test_model_set_validated():
    p = valid()
    p["model"]["cells"]["A"]["e24-sbx"]["range"] = [448, 576]  # SPEC §10.2: a rung and the next, 512 skipped
    errs = C.check_predictions(p, C.LADDERS)
    assert any("model.cells.A.e24-sbx.range" in e for e in errs), errs
    p = valid()
    p["model"]["cells"]["C"]["e24-sbx"]["label"] = "none"  # the model names cpu or memory_host only
    assert any("model.cells.C.e24-sbx.label" in e for e in C.check_predictions(p, C.LADDERS))
    p = valid()
    p["model"]["cells"]["B"] = copy.deepcopy(p["model"]["cells"]["A"])  # the model predicts A and C only
    assert any("model.cells.B" in e for e in C.check_predictions(p, C.LADDERS))
    for bad in (0, 1.5, "0.04"):
        p = valid()
        p["model"]["crossover_duty"] = bad
        assert any("model.crossover_duty" in e for e in C.check_predictions(p, C.LADDERS)), bad
    p = valid()
    p["model"]["crossover_duty"] = None  # the capped host's: required with capped_sealed
    assert any("model.crossover_duty" in e for e in C.check_predictions(p, C.LADDERS, capped=True))
    p = valid()
    del p["model"]
    assert any("model" in e for e in C.check_predictions(p, C.LADDERS))


def test_template_is_rejected_and_keeps_the_chain_keys():
    with open(PRED) as f:
        p = json.load(f)
    assert p["sealed"] is False and p["capped_sealed"] is False
    errs = C.check_predictions(p, C.LADDERS)
    assert any("cells.A.e24-resident.range" in e and "null" in e for e in errs)
    assert any("model.cells.A.e24-sbx.range" in e for e in errs)
    assert not any(".B." in e or ".C." in e or "crossover" in e for e in errs)  # the capped seal's, not yet
    errs = C.check_predictions(p, C.LADDERS, capped=True)
    assert any("cells.C.e24-sbx.range" in e for e in errs) and any("model.crossover_duty" in e for e in errs)
    assert set(p["cells"]) == {"A", "B", "C"} and set(p["model"]["cells"]) == {"A", "C"}
    for cell in ("A", "B", "C"):  # the template predates cell A′ (SPEC §6, added 2026-12-20)
        arms = C.CELL_ARMS[cell]
        assert set(p["cells"][cell]) == set(arms)
        for arm in arms:
            assert p["cells"][cell][arm] == {"range": None, "label": None}
    # filling the nulls makes it valid: the template has the right shape
    v = valid()
    for k in ("cells", "model"):
        p[k] = v[k]
    assert C.check_predictions(p, C.LADDERS) == []


def first_seal():
    """valid() as at the first seal: cells A, freq and claims filled, the capped host's B, C and crossover null."""
    p = valid()
    for c in ("B", "C"):
        p["cells"][c] = {a: {"range": None, "label": None} for a in C.CELL_ARMS[c]}
    p["model"]["cells"]["C"] = {a: {"range": None, "label": None} for a in C.CELL_ARMS["C"]}
    p["model"]["crossover_duty"] = None
    p["sealed"] = True
    return p


def test_cells_b_and_c_may_stay_null_until_capped_sealed():
    p = first_seal()
    assert C.check_predictions(p, C.LADDERS) == []
    del p["cells"]["B"]  # absent is as null
    del p["model"]["cells"]["C"]
    assert C.check_predictions(p, C.LADDERS) == []


def test_first_seal_still_needs_cell_a_freq_and_claims():
    for edit, word in ((lambda p: p["cells"]["A"]["e24-sbx"].update(range=None), "cells.A.e24-sbx.range"),
                       (lambda p: p["model"]["cells"]["A"]["e24-lease"].update(label=None), "model.cells.A.e24-lease"),
                       (lambda p: p["freq"].pop("n160_max"), "freq.n160_max"),
                       (lambda p: p["claims"].pop("a_resident_lease_cpu"), "claims.a_resident_lease_cpu")):
        p = first_seal()
        edit(p)
        assert any(word in e for e in C.check_predictions(p, C.LADDERS)), word


def test_cells_b_and_c_required_when_capped_sealed_or_capped():
    p = first_seal()
    p["capped_sealed"] = True
    errs = C.check_predictions(p, C.LADDERS)
    for w in ("cells.B.e24-resident.range", "cells.C.e24-lease.label", "model.cells.C.e24-sbx.range",
              "model.crossover_duty"):
        assert any(w in e for e in errs), w
    p["capped_sealed"] = False
    assert any("cells.B.e24-resident" in e for e in C.check_predictions(p, C.LADDERS, capped=True))
    v = valid()
    v["capped_sealed"] = True
    assert C.check_predictions(v, C.LADDERS) == [] and C.check_predictions(valid(), C.LADDERS, capped=True) == []


def test_a_filled_capped_cell_is_checked_before_the_capped_seal():
    p = first_seal()
    p["cells"]["B"]["e24-resident"] = {"range": [448, 500], "label": "cpu"}
    assert any("cells.B.e24-resident.range" in e for e in C.check_predictions(p, C.LADDERS))
    p = first_seal()
    p["cells"]["C"]["e24-sbx"] = {"range": [2048, 3072], "label": None}  # half filled
    assert any("cells.C.e24-sbx.label" in e for e in C.check_predictions(p, C.LADDERS))
    p = first_seal()
    p["model"]["crossover_duty"] = 2.0
    assert any("model.crossover_duty" in e for e in C.check_predictions(p, C.LADDERS))


def test_cli_capped_flag(tmp_path):
    f = tmp_path / "p.json"
    f.write_text(json.dumps(first_seal()))
    script = os.path.join(HERE, "check_predictions.py")
    r = subprocess.run([sys.executable, script, str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, script, "--capped", str(f)], capture_output=True, text=True)
    assert r.returncode == 1 and "cells.B.e24-resident.range" in r.stdout


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "p.json"
    good.write_text(json.dumps(valid()))
    py = sys.executable
    r = subprocess.run([py, os.path.join(HERE, "check_predictions.py"), str(good)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([py, os.path.join(HERE, "check_predictions.py"), PRED], capture_output=True, text=True)
    assert r.returncode == 1 and "cells.A.e24-resident.range" in r.stdout


COMMITTED = os.path.join(HERE, "..", "predictions.json")


def ap_cells():
    return {"e24-resident": {"range": [512, 576], "label": "cpu"}, "e24-sbx": {"range": [320, 384], "label": "none"},
            "e24-lease": {"range": [448, 512], "label": "cpu"}}


def test_committed_predictions_are_valid_and_carry_the_ap_template():
    """The sealed file stays valid; cell A′'s set is there as a template (null), its flag false."""
    with open(COMMITTED) as f:
        p = json.load(f)
    assert p["sealed"] is True and p["ap_sealed"] is False
    assert C.check_predictions(p) == []
    assert p["cells"]["Ap"] == {a: {"range": None, "label": None} for a in C.ARMS3}
    assert "Ap" not in p["model"]["cells"]
    errs = C.check_predictions(p, ap=True)  # the --ap check names every null of A′'s set
    assert sorted(e for e in errs) == sorted("cells.Ap.%s.%s is null" % (a, k) for a in C.ARMS3
                                             for k in ("range", "label"))


def test_cell_ap_is_deferred_until_ap_sealed_or_ap():
    p = first_seal()
    assert "Ap" not in p["cells"] and C.check_predictions(p) == []  # absent: as before A′
    p["cells"]["Ap"] = {a: {"range": None, "label": None} for a in C.ARMS3}
    p["ap_sealed"] = False
    assert C.check_predictions(p) == []
    assert any("cells.Ap.e24-sbx.range" in e for e in C.check_predictions(p, ap=True))
    p["ap_sealed"] = True
    errs = C.check_predictions(p)
    assert any("cells.Ap.e24-resident.range" in e for e in errs) and any("cells.Ap.e24-lease.label" in e for e in errs)
    del p["cells"]["Ap"]
    assert any("cells.Ap is missing" in e for e in C.check_predictions(p))
    p["cells"]["Ap"] = ap_cells()
    assert C.check_predictions(p) == []
    p["ap_sealed"] = "yes"
    assert any("ap_sealed must be true or false" in e for e in C.check_predictions(p))


def test_cell_ap_validated_as_a_hand_written_cell():
    """Cell A′ runs cell A's ladder and arms; its labels are §4.2's (memory_budget for e24-lease only)."""
    for edit, word in ((lambda a: a["e24-sbx"].update(range=[320, 352]), "cells.Ap.e24-sbx.range"),
                       (lambda a: a["e24-resident"].update(range=[1280, 1536]), "cells.Ap.e24-resident.range"),
                       (lambda a: a["e24-lease"].update(label="disk"), "cells.Ap.e24-lease.label"),
                       (lambda a: a["e24-sbx"].update(label="memory_budget"), "cells.Ap.e24-sbx.label"),
                       (lambda a: a["e24-sbx"].update(label=None), "cells.Ap.e24-sbx.label"),
                       (lambda a: a.update({"control": {"range": [128, 192], "label": "cpu"}}), "cells.Ap.control")):
        p = first_seal()
        p["ap_sealed"] = True
        p["cells"]["Ap"] = ap_cells()
        edit(p["cells"]["Ap"])
        assert any(word in e for e in C.check_predictions(p)), word
    p = first_seal()
    p["cells"]["Ap"] = ap_cells()
    p["cells"]["Ap"]["e24-lease"]["range"] = [448, 400]  # filled in before ap_sealed: checked as usual
    assert any("cells.Ap.e24-lease.range" in e for e in C.check_predictions(p))


def test_model_has_no_cell_ap():
    """SPEC §10.1: no resource-model set is generated for A′; the model's cell A is scored against it instead."""
    for ap_sealed in (False, True):
        p = first_seal()
        p["ap_sealed"] = ap_sealed
        p["cells"]["Ap"] = ap_cells()
        p["model"]["cells"]["Ap"] = copy.deepcopy(p["model"]["cells"]["A"])
        errs = C.check_predictions(p)
        assert any(e.startswith("model.cells.Ap: ") for e in errs), errs
        p["model"]["cells"]["Ap"] = None  # a null key is an error too: the model has no A′ set
        assert any(e.startswith("model.cells.Ap: ") for e in C.check_predictions(p, ap=True))


def test_ap_leaves_the_other_seals_unchanged():
    p = first_seal()
    p["ap_sealed"] = True
    p["cells"]["Ap"] = ap_cells()
    assert C.check_predictions(p) == []  # B, C and the crossover still deferred to capped_sealed
    assert any("cells.B.e24-resident" in e for e in C.check_predictions(p, capped=True))
    p["cells"]["A"]["e24-sbx"]["range"] = None
    assert any("cells.A.e24-sbx.range" in e for e in C.check_predictions(p))


def test_cli_ap_flag(tmp_path):
    f = tmp_path / "p.json"
    p = first_seal()
    p["cells"]["Ap"] = {a: {"range": None, "label": None} for a in C.ARMS3}
    f.write_text(json.dumps(p))
    script = os.path.join(HERE, "check_predictions.py")
    r = subprocess.run([sys.executable, script, str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([sys.executable, script, "--ap", str(f)], capture_output=True, text=True)
    assert r.returncode == 1 and "cells.Ap.e24-resident.range" in r.stdout
    r = subprocess.run([sys.executable, script], capture_output=True, text=True)  # the committed file
    assert r.returncode == 0, r.stdout + r.stderr
