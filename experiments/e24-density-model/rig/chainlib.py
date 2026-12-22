"""chainlib.py -- the JSON reads and decisions of experiments/e24-density-model/rig/chain.sh (PLAN Task 10).

  python3 chainlib.py start PRED CELL ARM RUNG...
      -> the start rung (SPEC §7): two rungs of the cell's ladder (RUNG...) below the low end of
         PRED's cells[CELL][ARM].range, clamped to the first rung. Exit 2 when the range is missing or off the ladder.
  python3 chainlib.py sealed PRED KEY
      -> exit 0 when PRED's KEY ("sealed" or "capped_sealed", ruling R1; "ap_sealed", cell A′) is true, else 1
  python3 chainlib.py row LADDER_JSON ROW N SEED [WS_DELTA_MB]
      -> one ladder.sh call's e24 row for N (the counted record's verdict) into ROW; prints "holds label".
         A rung re-run by rung-grace.sh carries its grace-rerun.json (grace_rerun, first_dir); WS_DELTA_MB, the
         E15_WS_DELTA_MB the call ran with (finding F1), is ws_delta_mb (null without it). Exit 1 without a row.
  python3 chainlib.py next DIR START RUNG...
      -> the next ladder call for this cell x arm as "N SEED", or "done" (see plan()); RUNG... is the cell's whole
         ladder, START the start rung
  python3 chainlib.py assemble DIR OUT STAGE POINT ARM START RUNG...
      -> writes OUT (the cell x arm's seeds.json) from DIR's rows; prints its summary
  python3 chainlib.py top DIR...
      -> the highest N with a row in any DIR (the control rung's N, A2)
  python3 chainlib.py sha-write FILE PATH... / sha-check FILE
      -> "sha256  path" lines; sha-check prints each mismatch and exits 1 on any
  python3 chainlib.py cal-dirs BASELINE_JSON ARM_DIR
      -> every run directory baseline.sh's baseline.json lists (its runs and evaluable seeds, the skipped seeds by tag,
         the class probes), one per line, under ARM_DIR (the rig path's last part kept, so a moved tree resolves).
         Exit 1 when it lists no seed run or no probe: chain.sh guard-checks each one (judge.py --guard-only).
  python3 chainlib.py pin-prev MANIFEST
      -> "MIN MAX KHZ" from MANIFEST's last "e24 turbo.sh pin:" line (turbo.sh's format): policy0's scaling_min_freq and
         scaling_max_freq before the pin (its UNDO writes them back, the min then the max) and the pinned kHz. Exit 1
         without such a line or without policy0 in its UNDO.

DIR holds one row per ladder call, N<n>-s<seed>.json. Seeds (v0.1's D4 (b), SPEC §4.1): the last hold and the first
failure each also run seed 2, a third seed runs where the two disagree, and the majority decides. A start rung that
fails steps down the ladder one rung at a time, seed 1, until a rung holds (E16's step-down rule; ruling R9): that rung
is the last hold, the seeds rule applies as usual, and when even the ladder's first rung fails N_max is null
(below_ladder).
"""
import collections
import glob
import hashlib
import json
import os
import re
import sys


def load(p):
    with open(p) as f:
        return json.load(f)


def dump(obj, p):
    with open(p, "w") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def rows(d):
    """{n: [row, ...] sorted by seed} from DIR's N<n>-s<seed>.json files."""
    out = collections.defaultdict(list)
    for p in glob.glob(os.path.join(d, "N*-s*.json")):
        if re.search(r"/N\d+-s\d+\.json$", p):
            r = load(p)
            out[r["n"]].append(r)
    for rs in out.values():
        rs.sort(key=lambda r: r["seed"])
    return out


def verdict(rs):
    """The majority over a rung's seeds: True, False, or None while two seeds disagree (a third decides)."""
    hs = [r["holds"] is True for r in rs[:3]]
    if len(hs) == 2 and hs[0] != hs[1]:
        return None
    return sum(hs) * 2 > len(hs)


def lowest(rs, ladder, start):
    """The index in ladder of the lowest rung run (the start rung, or below it after a step-down)."""
    return min([ladder.index(n) for n in rs if n in ladder] + [ladder.index(start)])


def plan(rs, ladder, start):
    """(N, SEED) of the next ladder call, or None when the cell x arm is decided.

    Walk the run rungs up from the lowest one run: a rung whose seeds disagree gets its third seed; at the first
    failure (by majority) with no hold below it, the ladder steps down one rung (seed 1), unless that failure is on the
    ladder's first rung; otherwise the last hold, then that failure, get seed 2. With no failure yet the climb goes on
    with seed 1, and at the top the last hold gets seed 2. A failure that the seeds overturn lets the climb go on above
    it."""
    lo = lowest(rs, ladder, start)
    last = None
    for n in ladder[lo:]:
        got = rs.get(n)
        if not got:
            return n, 1
        v = verdict(got)
        if v is None:
            return n, len(got) + 1
        if v is False:
            if last is None and lo > 0:
                return ladder[lo - 1], 1
            if last is not None and len(rs[last]) == 1:
                return last, 2
            if len(got) == 1:
                return n, 2
            return None
        last = n
    if last is not None and len(rs[last]) == 1:
        return last, 2
    return None


def cmd_start(pred, cell, arm, *ladder):
    lad = [int(x) for x in ladder]
    try:
        lo = int(load(pred)["cells"][cell][arm]["range"][0])
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        sys.exit("chainlib: no cells.%s.%s.range[0] in %s (%s)" % (cell, arm, pred, e))
    if lo not in lad:
        print("chainlib: cells.%s.%s.range[0] = %d is not on the ladder %s" % (cell, arm, lo, lad), file=sys.stderr)
        sys.exit(2)
    print(lad[max(0, lad.index(lo) - 2)])


def cmd_sealed(pred, key):
    try:
        ok = load(pred).get(key) is True
    except (OSError, ValueError):
        ok = False
    sys.exit(0 if ok else 1)


def cmd_row(inv, out, n, seed, ws_delta_mb=None):
    n, seed = int(n), int(seed)
    got = [r for r in (load(inv).get("e24") or {}).get("rungs") or [] if r.get("n") == n]
    if not got or not isinstance(got[-1].get("holds"), bool):
        sys.exit("chainlib: no e24 row for N=%d in %s" % (n, inv))
    r = got[-1]
    g = os.path.join(r.get("dir") or "", "grace-rerun.json")
    grace = load(g) if os.path.isfile(g) else None
    dump({"n": n, "seed": seed, "holds": r["holds"], "label": None if r["holds"] else r.get("label"),
          "worst_tail_p95": r.get("worst_tail_p95"), "dir": r.get("dir"),
          "grace_rerun": grace is not None, "first_dir": grace["first_dir"] if grace else None,
          "ws_delta_mb": int(ws_delta_mb) if ws_delta_mb else None, "ladder_json": inv}, out)
    print(json.dumps(r["holds"]), (None if r["holds"] else r.get("label")) or "-")


def cmd_next(d, start, *ladder):
    nx = plan(rows(d), [int(x) for x in ladder], int(start))
    print("done" if nx is None else "%d %d" % nx)


def fail_label(rs):
    """The most common label among a rung's failing seeds (the first seed's on a tie)."""
    labs = [r.get("label") for r in rs[:3] if r["holds"] is not True]
    if not labs:
        return None
    c = collections.Counter(labs)
    return max(labs, key=lambda x: (c[x], -labs.index(x)))


def cmd_assemble(d, out, stage, point, arm, start, *ladder):
    lad, start = [int(x) for x in ladder], int(start)
    rs = rows(d)
    lo = lowest(rs, lad, start)
    rungs, n_max, stop = [], None, None
    for n in lad[lo:]:
        if n not in rs:
            break
        v = verdict(rs[n])
        rungs.append({"n": n, "holds": v, "label": None if v else fail_label(rs[n]),
                      "seeds": [{k: r.get(k) for k in ("seed", "holds", "label", "dir", "grace_rerun", "first_dir",
                                                    "ws_delta_mb")}
                                for r in rs[n]]})
        if v is False and stop is None:
            stop = n
        elif stop is None:
            n_max = n
    lab = fail_label(rs[stop]) if stop is not None else None
    res = {"stage": stage, "point": point, "arm": arm, "ladder": lad, "start_n": lad[lo], "sealed_start_n": start,
           "stepped_down": lad[lo] < start,
           "rule": "SPEC §4.1, v0.1 D4 (b): the last hold and the first failure each also run seed 2, a third seed "
                   "where they disagree, the majority decides; N_max is the largest rung holding with every rung "
                   "run below it holding; a start rung that fails steps down one rung at a time until a rung holds "
                   "(E16's step-down, ruling R9)",
           "n_max": n_max, "stopped_at": stop, "stopped_by": "fail" if stop is not None else "top_of_ladder",
           "censored": stop is None, "below_ladder": n_max is None, "label": lab, "rungs": rungs}
    dump(res, out)
    print("n_max=%s stopped_at=%s stopped_by=%s label=%s%s" % (n_max, stop, res["stopped_by"], lab,
                                                                " (censored)" if stop is None else ""))


def cmd_top(*dirs):
    ns = [n for d in dirs for n in rows(d)]
    if not ns:
        sys.exit("chainlib: no rows in %s" % " ".join(dirs))
    print(max(ns))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cmd_sha_write(out, *paths):
    with open(out, "w") as f:
        for p in paths:
            f.write("%s  %s\n" % (sha(p), p))


def cmd_sha_check(path):
    bad = 0
    for line in open(path):
        if not line.strip():
            continue
        want, p = line.rstrip("\n").split("  ", 1)
        got = sha(p) if os.path.isfile(p) else "missing"
        if got != want:
            print("%s: sha256 %s, binaries.sha256 has %s" % (p, got[:16], want[:16]))
            bad += 1
    sys.exit(1 if bad else 0)


def cmd_cal_dirs(base, arm_dir):
    b = load(base)
    seeds = [r["dir"] for r in (b.get("runs") or []) + (b.get("evaluable") or []) if isinstance(r, dict) and r.get("dir")]
    seeds += ["N1-%s" % s["tag"] for s in b.get("skipped") or [] if isinstance(s, dict) and s.get("tag")]
    probes = [r["dir"] for r in b.get("probe_runs") or [] if isinstance(r, dict) and r.get("dir")]
    if not seeds or not probes:
        sys.exit("chainlib: %s lists no %s: nothing to guard-check" % (base, "seed run" if not seeds else "class probe"))
    out = []
    for d in seeds + probes:
        p = os.path.join(arm_dir, os.path.basename(d.rstrip("/")))
        if p not in out:
            out.append(p)
    print("\n".join(out))


PIN_LINE = re.compile(r" e24 turbo\.sh pin: .* -> (\d+) kHz .*\| UNDO: (.*)$")
PIN_P0 = re.compile(r"echo (\d+) \| (?:sudo -n )?tee (\S*/policy0)/scaling_min_freq >/dev/null && "
                    r"echo (\d+) \| (?:sudo -n )?tee \2/scaling_max_freq >/dev/null")


def cmd_pin_prev(manifest):
    got = None
    try:
        for line in open(manifest):
            m = PIN_LINE.search(line.rstrip("\n"))
            if m:
                got = m
    except OSError:
        pass
    p0 = PIN_P0.search(got.group(2)) if got else None
    if not p0:
        sys.exit("chainlib: no e24 turbo.sh pin line with policy0 in %s" % manifest)
    print(p0.group(1), p0.group(3), got.group(1))


CMDS = {"start": cmd_start, "sealed": cmd_sealed, "row": cmd_row, "next": cmd_next, "assemble": cmd_assemble,
        "top": cmd_top, "sha-write": cmd_sha_write, "sha-check": cmd_sha_check, "cal-dirs": cmd_cal_dirs,
        "pin-prev": cmd_pin_prev}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        sys.exit("usage: chainlib.py %s ..." % "|".join(CMDS))
    CMDS[sys.argv[1]](*sys.argv[2:])
