"""Lets E26's analysis tests share one pytest run with E24's (`pytest experiments/e24-density-model/analysis
experiments/e26-clock-cells/analysis`, either order).

Both dirs have test_check_predictions.py and test_results.py, and modules named check_predictions and results that
their tests import by bare name. So while pytest imports a test module of this dir:
- its import mode is importlib (a module name unique to its path, so the test files do not clash);
- E26's own modules (SHARED) are the ones in sys.modules: whatever another dir loaded under those names is set
  aside, and put back once the module is collected, E26's being kept aside for this dir's next module.
E26's tests bind the modules at import, so nothing else is needed at run time. A run of this dir alone is unchanged.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHARED = ("check_predictions", "results", "test_check_predictions", "test_results")
_ours, _theirs, _mode = {}, {}, {}


def _here(collector):
    p = str(getattr(collector, "path", "") or "")
    return p.endswith(".py") and os.path.dirname(os.path.abspath(p)) == HERE


def pytest_collectstart(collector):
    if not _here(collector):
        return
    _mode.update(nodeid=collector.nodeid, config=collector.config, saved=collector.config.option.importmode)
    collector.config.option.importmode = "importlib"
    for name in SHARED:
        if name in sys.modules:
            _theirs[name] = sys.modules.pop(name)
        if name in _ours:
            sys.modules[name] = _ours[name]
    if HERE in sys.path:
        sys.path.remove(HERE)
    sys.path.insert(0, HERE)


def pytest_collectreport(report):
    if "nodeid" not in _mode or report.nodeid != _mode["nodeid"]:
        return
    for name in SHARED:
        if name in sys.modules:
            _ours[name] = sys.modules.pop(name)
        if name in _theirs:
            sys.modules[name] = _theirs.pop(name)
    _mode.pop("config").option.importmode = _mode.pop("saved")
    _mode.pop("nodeid")
