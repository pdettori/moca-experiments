"""E24's per-rung judge (E24's analysis/judge.py, loaded by path, not copied) with E26's arm e26-host added. Stdlib only.

  python3 judge26.py RUNG_DIR ARM [--guard-only]

Exactly E24's CLI, files and exits (e24-verdict.json; exit 3 on a rig error), with ARM also allowed to be e26-host
(SPEC §5, part H). e26-host is not e24-resident, so E24's resident lease guard is recorded, not judged (as for
e24-sbx and e24-lease): the reference worker has no lease mode. verdict.py's rung reading reads the file this writes,
so every E26 rung (chain.sh) is judged here.
"""
import sys

from _e24 import judge

E26_ARMS = ("e26-host",)
judge.ARMS = tuple(judge.ARMS) + tuple(a for a in E26_ARMS if a not in judge.ARMS)

if __name__ == "__main__":
    sys.exit(judge.main())
