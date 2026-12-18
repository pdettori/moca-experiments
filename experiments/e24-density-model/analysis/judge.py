"""E24's per-rung judge (SPEC §4, §5). CLI: judge.py RUNG_DIR ARM. Stdlib only.

Writes RUNG_DIR/e24-verdict.json: holds and the rule's detail (rule.py), the what-ran-out label (label.py) only when the
rung fails, the resident lease guard, and rig_error. Exit 0 when a verdict was written, hold or fail; exit 3 on a rig
error (a tripped guard, a missing or unreadable input), with holds null and a one-line reason on stderr.

The guard (SPEC §5) applies to e24-resident only: over every sample of the rung, warm-up included, the worker's
leaseEnds for any reason but "reset" and its budgetEvictions must not move, and every resets.jsonl line must be ok.
For the other arms the same deltas are recorded with ok true and nothing judged.
"""
import argparse
import gzip
import json
import os
import sys

import label as label_mod
import rule

ARMS = ("e24-resident", "e24-sbx", "e24-lease", "control")
RESIDENT_ARM = "e24-resident"
RESET = "reset"  # the one lease end a resident rung expects: the driver's --lease-end-reset at a session's end
VERDICT = "e24-verdict.json"
EXIT_RIG_ERROR = 3


class RigError(Exception):
    pass


def _read_json(path):
    """A JSON object file; missing, unreadable or not an object is a rig error."""
    name = os.path.basename(path)
    try:
        with open(path) as f:
            obj = json.load(f)
    except OSError as e:
        raise RigError("%s: %s" % (name, e.strerror or e))
    except ValueError as e:
        raise RigError("%s: not JSON (%s)" % (name, e))
    if not isinstance(obj, dict):
        raise RigError("%s: not a JSON object" % name)
    return obj


def _read_jsonl(path):
    """Like E15's record.read_jsonl, a line that does not parse is skipped (a cut last line), but a missing or
    unreadable file is a rig error. A .gz path is read through gzip."""
    out = []
    try:
        with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except (OSError, EOFError) as e:
        raise RigError("%s: %s" % (os.path.basename(path), getattr(e, "strerror", None) or e))
    return out


def _samples_path(rung_dir):
    """samples.jsonl, or samples.jsonl.gz after pull."""
    plain = os.path.join(rung_dir, "samples.jsonl")
    gz = plain + ".gz"
    return gz if not os.path.exists(plain) and os.path.exists(gz) else plain


def _baseline_path(rung_dir, params):
    """params.json's baseline_path, as record.py reads it; a relative path is the rung dir's."""
    p = params.get("baseline_path")
    if not p:
        raise RigError("params.json has no baseline_path")
    return p if os.path.isabs(p) else os.path.join(rung_dir, p)


def _workers(samples):
    return [s["worker"] for s in samples if isinstance(s.get("worker"), dict)]


def resident_guard(samples, resets):
    """{"ok", "lease_ends": {reason: delta}, "budget_evictions_delta", "resets_failed"}, as judged for e24-resident.
    A delta is the last sample's worker counter minus the first's (a key absent counts as 0), over the samples that
    carry worker stats. ok is false on any non-zero delta for a reason other than reset, a positive budgetEvictions
    delta, a reset line not ok, or no worker stats at all (then budget_evictions_delta is None)."""
    resets_failed = sum(1 for r in resets if r.get("ok") is not True)
    workers = _workers(samples)
    if not workers:
        return {"ok": False, "lease_ends": {}, "budget_evictions_delta": None, "resets_failed": resets_failed}
    first, last = workers[0], workers[-1]
    a, b = first.get("leaseEnds") or {}, last.get("leaseEnds") or {}
    lease_ends = {k: b.get(k, 0) - a.get(k, 0) for k in sorted(set(a) | set(b))}
    evictions = last.get("budgetEvictions", 0) - first.get("budgetEvictions", 0)
    ok = (all(v == 0 for k, v in lease_ends.items() if k != RESET) and evictions <= 0 and resets_failed == 0)
    return {"ok": ok, "lease_ends": lease_ends, "budget_evictions_delta": evictions, "resets_failed": resets_failed}


def _guard_reason(guard):
    if guard["budget_evictions_delta"] is None:
        return "resident guard: no worker stats in the samples"
    parts = []
    ends = ["%s=%s" % (k, v) for k, v in guard["lease_ends"].items() if k != RESET and v != 0]
    if ends:
        parts.append("lease ends %s" % ", ".join(ends))
    if guard["budget_evictions_delta"] > 0:
        parts.append("budget evictions %s" % guard["budget_evictions_delta"])
    if guard["resets_failed"]:
        parts.append("%d failed reset(s) in resets.jsonl" % guard["resets_failed"])
    return "resident guard: " + "; ".join(parts)


def _check(record, params, baseline):
    cond = record.get("conditions")
    if not isinstance(cond, dict) or any(k not in cond for k in ("no_failures", "no_refusals", "pace")):
        raise RigError("record.json has no conditions no_failures/no_refusals/pace")
    for k in ("warmup_s", "window_s"):
        if not isinstance(params.get(k), (int, float)):
            raise RigError("params.json has no %s" % k)
    if "global_median_ms" not in baseline:
        raise RigError("baseline.json is not a class-matched baseline (no global_median_ms)")


def judge(rung_dir, arm, verdict):
    """Fill verdict in place; raise RigError on a rig error (verdict keeps what was computed before it)."""
    record = _read_json(os.path.join(rung_dir, "record.json"))
    params = _read_json(os.path.join(rung_dir, "params.json"))
    calls = _read_jsonl(os.path.join(rung_dir, "calls.jsonl"))
    samples = _read_jsonl(_samples_path(rung_dir))
    baseline = _read_json(_baseline_path(rung_dir, params))
    _check(record, params, baseline)
    resets_path = os.path.join(rung_dir, "resets.jsonl")
    if os.path.exists(resets_path) or arm == RESIDENT_ARM:
        resets = _read_jsonl(resets_path)
    else:
        resets = []

    guard = resident_guard(samples, resets)
    if arm != RESIDENT_ARM:
        guard["ok"] = True  # recorded, not judged
    verdict["guard"] = guard
    verdict["rule"] = rule.judge_rule(record, calls, baseline)
    if not guard["ok"]:
        raise RigError(_guard_reason(guard))
    verdict["holds"] = verdict["rule"]["holds"]
    if verdict["holds"] is False:
        verdict["label"] = label_mod.label(record, params, samples)


def main(argv=None):
    ap = argparse.ArgumentParser(description="E24 per-rung judge: writes RUNG_DIR/%s" % VERDICT)
    ap.add_argument("rung_dir")
    ap.add_argument("arm", choices=ARMS)
    a = ap.parse_args(argv)

    verdict = {"holds": None, "rule": None, "label": None, "guard": None, "rig_error": None}
    if not os.path.isdir(a.rung_dir):
        print("judge.py: rig error: no rung dir %s" % a.rung_dir, file=sys.stderr)
        return EXIT_RIG_ERROR
    try:
        judge(a.rung_dir, a.arm, verdict)
    except RigError as e:
        verdict.update(holds=None, label=None, rig_error=str(e))
    with open(os.path.join(a.rung_dir, VERDICT), "w") as f:
        json.dump(verdict, f, indent=2, sort_keys=True)
        f.write("\n")
    if verdict["rig_error"] is not None:
        print("judge.py: rig error: %s" % verdict["rig_error"], file=sys.stderr)
        return EXIT_RIG_ERROR
    return 0


if __name__ == "__main__":
    sys.exit(main())
