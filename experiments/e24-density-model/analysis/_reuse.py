"""The parent experiments' analysis code that results.py reuses, loaded by path (not copied). Stdlib only.

- vm_age: E16's analysis/vm_age.py (VM identity from worker.log restore/destroy events, VM memory against age);
- vm_age_lease: E17's analysis/vm_age_lease.py, E16's replay with lease cgroups retired. On main a lease VM's cgroup is
  removed at its destroy, never reissued (remote-worker/internal/vmpool/cgroup_pool.go retire), and e24-resident and
  e24-lease run in lease mode, so E16's LIFO replay alone would hand a retired name to the next VM;
- compare_slowdown: E15 metal's results/metal/compare_slowdown.py, a script: only its imports and functions are run
  (its top level reads sys.argv and prints a table).

Two layouts, as _e15.py: the repo's (experiments/<name>/...) and the rig's staged one (src/e16, src/e17, src/e15).
"""
import ast
import importlib.util
import os
import sys
import types

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")


def _find(*rels):
    for rel in rels:
        p = os.path.normpath(os.path.join(_ROOT, rel))
        if os.path.exists(p):
            return p
    raise ImportError("none of %s" % ", ".join(os.path.normpath(os.path.join(_ROOT, r)) for r in rels))


def _load(name, path):
    saved = list(sys.path)  # vm_age_lease inserts its own and E16's dirs; E16's has a results.py of its own
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path[:] = saved
    return mod


def _load_functions(name, path):
    """A script's imports and function definitions only."""
    with open(path) as f:
        tree = ast.parse(f.read(), path)
    tree.body = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom, ast.FunctionDef))]
    mod = types.ModuleType(name)
    mod.__file__ = path
    exec(compile(tree, path, "exec"), mod.__dict__)
    return mod


vm_age_lease = _load("e17_vm_age_lease", _find("e17-lease/analysis/vm_age_lease.py", "e17/analysis/vm_age_lease.py"))
vm_age = vm_age_lease.V  # the E16 module vm_age_lease itself uses: one copy
compare_slowdown = _load_functions("e15_compare_slowdown", _find(
    "e15-session-density/results/metal/compare_slowdown.py", "e15/results/metal/compare_slowdown.py"))
