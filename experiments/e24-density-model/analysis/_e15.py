"""E15's analysis/holds.py, loaded by path for rule.py and label.py. Stdlib only.

Two layouts: the repo's (experiments/e15-session-density beside experiments/e24-density-model) and the rig's staged
one ($E15_ROOT/src/e15 beside src/e24).
"""
import importlib.util
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [os.path.join(_HERE, "..", "..", d, "analysis", "holds.py") for d in ("e15-session-density", "e15")]


def _load():
    for path in _CANDIDATES:
        if os.path.exists(path):
            spec = importlib.util.spec_from_file_location("e15_holds", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise ImportError("no E15 holds.py at %s" % " or ".join(os.path.normpath(p) for p in _CANDIDATES))


holds = _load()
