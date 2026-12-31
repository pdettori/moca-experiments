"""E24's analysis code that cluster.py reuses, loaded by path (not copied). Stdlib only.

- rule: E24's analysis/rule.py (group_slowdowns, slowdown, long_calls_of, TAIL_MAX);
- results_tables: E24's analysis/results_tables.py (robust_verdict, bootstrap_worst, robust_reading: the call-level
  bootstrap, reported as information);
- holds: E15's analysis/holds.py, the copy E24 itself loads (E24's _e15.py);
- judge: E24's analysis/judge.py (RigError, its file readers, the verdict file name), the copy results_tables uses.

results_tables imports its siblings (judge, label, rule, _e15, _reuse) by name, so E24's analysis dir is on sys.path
while it loads; rule and holds are then the copies results_tables uses: one of each.

Two layouts, as E24's _reuse.py: the repo's (experiments/e24-density-model beside experiments/e26-clock-cells) and the
rig's staged one (src/e24 beside src/e26).
"""
import importlib.util
import os
import sys

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def _find(*rels):
    for rel in rels:
        p = os.path.normpath(os.path.join(_ROOT, rel))
        if os.path.exists(p):
            return p
    raise ImportError("none of %s" % ", ".join(os.path.normpath(os.path.join(_ROOT, r)) for r in rels))


def _load(name, path):
    saved = list(sys.path)
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = saved
    return mod


results_tables = _load("e24_results_tables", _find("e24-density-model/analysis/results_tables.py",
                                                   "e24/analysis/results_tables.py"))
rule = results_tables.rule
holds = results_tables.holds
judge = results_tables.judge
