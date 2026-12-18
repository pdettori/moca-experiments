"""Tests for check_predictions.py (SPEC §10): the predictions file's shape, both sets."""
import copy
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_predictions as C  # noqa: E402

PRED = os.path.join(HERE, "..", "predictions.json")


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
                       "a_all_cpu": True},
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
    del p["cells"]["C"]["e24-lease"]
    assert any("cells.C.e24-lease" in e for e in C.check_predictions(p, C.LADDERS))
    p = valid()
    p["cells"]["B"]["e24-sbx"] = {"range": [448, 512], "label": "cpu"}  # cell B runs resident only
    assert any("cells.B.e24-sbx" in e for e in C.check_predictions(p, C.LADDERS))


def test_requires_section10_claims():
    for key in C.CLAIMS:
        p = valid()
        del p["claims"][key]
        assert any("claims.%s" % key in e for e in C.check_predictions(p, C.LADDERS)), key
    p = valid()
    p["claims"]["a_all_cpu"] = "yes"
    assert any("claims.a_all_cpu" in e for e in C.check_predictions(p, C.LADDERS))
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
    for bad in (None, 0, 1.5, "0.04"):
        p = valid()
        p["model"]["crossover_duty"] = bad
        assert any("model.crossover_duty" in e for e in C.check_predictions(p, C.LADDERS)), bad
    p = valid()
    del p["model"]
    assert any("model" in e for e in C.check_predictions(p, C.LADDERS))


def test_committed_template_is_rejected_and_keeps_the_chain_keys():
    with open(PRED) as f:
        p = json.load(f)
    assert p["sealed"] is False and p["capped_sealed"] is False
    errs = C.check_predictions(p, C.LADDERS)
    assert any("cells.A.e24-resident.range" in e and "null" in e for e in errs)
    assert any("model.crossover_duty" in e for e in errs)
    assert set(p["cells"]) == {"A", "B", "C"} and set(p["model"]["cells"]) == {"A", "C"}
    for cell, arms in C.CELL_ARMS.items():
        assert set(p["cells"][cell]) == set(arms)
        for arm in arms:
            assert p["cells"][cell][arm] == {"range": None, "label": None}
    # filling the nulls makes it valid: the template has the right shape
    v = valid()
    for k in ("cells", "model"):
        p[k] = v[k]
    assert C.check_predictions(p, C.LADDERS) == []


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "p.json"
    good.write_text(json.dumps(valid()))
    py = sys.executable
    r = subprocess.run([py, os.path.join(HERE, "check_predictions.py"), str(good)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run([py, os.path.join(HERE, "check_predictions.py"), PRED], capture_output=True, text=True)
    assert r.returncode == 1 and "cells.A.e24-resident.range" in r.stdout
