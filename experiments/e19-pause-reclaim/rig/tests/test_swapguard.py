"""Tests for rig/swapguard.py (pytest), on a fake cgroup tree."""
import io
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import swapguard as G  # noqa: E402


def mk(root, rel, val="max"):
    d = os.path.join(root, rel) if rel else root
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "memory.swap.max"), "w") as f:
        f.write(val + "\n")
    return d


def val(root, rel):
    return open(os.path.join(root, rel, "memory.swap.max")).read().strip()


def tree(tmp):
    root = str(tmp / "e15.slice")
    mk(root, "")
    mk(root, "e15-vms.slice")
    mk(root, "e15-vms.slice/cg-1")
    mk(root, "e15-vms.slice/cg-2")
    mk(root, "e15-worker.service")
    return root


def test_writes_every_cgroup_but_root_and_open_slices(tmp_path):
    root = tree(tmp_path)
    out = io.StringIO()
    g = G.Guard(root, ["e15-vms.slice"], out, clock=lambda: 5.0)
    assert g.scan() == 3
    assert val(root, "") == "max" and val(root, "e15-vms.slice") == "max"
    for rel in ("e15-vms.slice/cg-1", "e15-vms.slice/cg-2", "e15-worker.service"):
        assert val(root, rel) == "0"
    rows = [json.loads(l) for l in out.getvalue().splitlines()]
    assert sorted(r["cg"] for r in rows) == ["e15-vms.slice/cg-1", "e15-vms.slice/cg-2", "e15-worker.service"]
    assert all(r["was"] == "max" and r["wrote"] == "0" for r in rows)


def test_never_rewrites_a_seen_cgroup(tmp_path):
    root = tree(tmp_path)
    g = G.Guard(root, ["e15-vms.slice"], io.StringIO())
    g.scan()
    # the pauser raises cg-1 for its reclaim write: the guard must leave it
    mk(root, "e15-vms.slice/cg-1", "max")
    assert g.scan() == 0
    assert val(root, "e15-vms.slice/cg-1") == "max"


def test_a_recreated_cgroup_is_written_again(tmp_path):
    root = tree(tmp_path)
    g = G.Guard(root, ["e15-vms.slice"], io.StringIO())
    g.scan()
    shutil.rmtree(os.path.join(root, "e15-vms.slice/cg-2"))
    keep = mk(str(tmp_path / "pad"), "")  # take the freed inode number elsewhere, so cg-2's new one differs
    mk(root, "e15-vms.slice/cg-2", "max")
    if os.stat(os.path.join(root, "e15-vms.slice/cg-2")).st_ino in {k[1] for k in g.seen if k[0].endswith("cg-2")}:
        return  # the filesystem reused the inode: nothing to test here
    assert g.scan() == 1
    assert val(root, "e15-vms.slice/cg-2") == "0"
    assert keep


def test_a_failed_write_is_retried_on_the_next_scan(tmp_path):
    if os.geteuid() == 0:
        import pytest

        pytest.skip("root may write through the mode bits")
    root = tree(tmp_path)
    swap = os.path.join(root, "e15-vms.slice/cg-1", "memory.swap.max")
    os.chmod(swap, 0o444)
    out = io.StringIO()
    g = G.Guard(root, ["e15-vms.slice"], out)
    g.scan()
    rows = [json.loads(l) for l in out.getvalue().splitlines()]
    assert [r["cg"] for r in rows if "error" in r] == ["e15-vms.slice/cg-1"]
    assert val(root, "e15-vms.slice/cg-1") == "max"
    os.chmod(swap, 0o644)
    assert g.scan() == 1
    assert val(root, "e15-vms.slice/cg-1") == "0"


def test_new_cgroups_between_scans(tmp_path):
    root = tree(tmp_path)
    g = G.Guard(root, ["e15-vms.slice"], io.StringIO())
    g.scan()
    mk(root, "e15-vms.slice/cg-3")
    assert g.scan() == 1 and val(root, "e15-vms.slice/cg-3") == "0"


def test_main_once(tmp_path):
    root = tree(tmp_path)
    out = str(tmp_path / "g.jsonl")
    assert G.main(["--root", root, "--open", "e15-vms.slice", "--out", out, "--once"]) == 0
    assert len(open(out).read().splitlines()) == 3
