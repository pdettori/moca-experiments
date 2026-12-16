#!/usr/bin/env python3
"""E23's input to the idle-policy model (SPEC §4): the resume cost by idle age.

    python3 -I inputs.py RESULTS_DIR > RESULTS_DIR/resume-by-age.json

RESULTS_DIR holds cells/summary.json (analysis/resume.py summary). "trace" is shell_read's resume cost at each
measured age; "py_import_277" is py_import's at 277 s; "part3_py_import" is E22 part 3's py_import resume after a 15 s
pause (experiments/e22-restart-cost/results/model-inputs.json), from which the model scales the pycache classes.
"""
import json
import os
import sys

PART3_PY_IMPORT = 57.69


def build(root):
    s = json.load(open(os.path.join(root, "cells", "summary.json")))["resume_cost"]
    return {"source": "E23 results/cells/summary.json (SPEC §4)",
            "trace": {a: round(v["resume_cost_ms"], 3) for a, v in s["shell_read"].items()},
            "py_import_277": round(s["py_import"]["277"]["resume_cost_ms"], 3),
            "part3_py_import": PART3_PY_IMPORT}


if __name__ == "__main__":
    json.dump(build(sys.argv[1]), sys.stdout, indent=1)
