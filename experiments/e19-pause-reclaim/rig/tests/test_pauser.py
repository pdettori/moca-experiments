"""Tests for rig/pauser.py (pytest). A fake clock and a fake host: no real time, no root."""
import io
import json
import os
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pauser as P  # noqa: E402


class Clock:
    def __init__(self, t=1_000_000):
        self.t = t

    def __call__(self):
        return self.t


class FakeHost:
    def __init__(self, clock, eagain=False, pause_status=204, state_after="Running", reclaim_error=None):
        self.clock, self.calls, self.eagain = clock, [], eagain
        self.pause_status, self.state_after, self.reclaim_error = pause_status, state_after, reclaim_error
        self.cg = {"memory.current": "100000000", "memory.swap.current": "0", "memory.swap.max": "0"}
        self.writes = []

    def api(self, vm, method, path, body=None):
        self.calls.append((vm, method, path, body))
        if method == "PATCH" and body == {"state": "Paused"}:
            return self.pause_status, None
        if method == "PATCH":
            return 204, None
        return 200, {"state": self.state_after}

    def cgroup_of(self, vm):
        return "/fake/cg-7"

    def cg_int(self, cg, f):
        v = self.cg[f]
        return None if v == "max" else int(v)

    def cg_read(self, cg, f):
        return self.cg[f]

    def cg_write(self, cg, f, value):
        self.writes.append((f, value, self.cg["memory.swap.max"]))
        self.cg[f] = value

    def cg_stat(self, cg, key):
        return {"anon": 70000000}.get(key)

    def cg_reclaim(self, cg, value, timeout_s):
        self.writes.append(("memory.reclaim", value, self.cg["memory.swap.max"]))
        self.timeouts = getattr(self, "timeouts", []) + [timeout_s]
        if self.reclaim_error:
            return "error: " + self.reclaim_error, 0.0
        if self.cg["memory.swap.max"] == "max":
            self.cg["memory.swap.current"] = "60000000"
            self.cg["memory.current"] = "30000000"
        return ("eagain" if self.eagain else "ok"), 0.2


def lines(key="e19a-t35-py_import-01", vm="vm-42", s1=1_000_000, d1=17_000.0):
    return [
        f'2026-12-13T10:00:00Z vmpool: lease start workspace_key="{key}" vm={vm} mode=lease',
        f'2026-12-13T10:00:01Z vmpool: exec req=1 workspace_key="{key}" kind=shell vm={vm} cold="" exit=0 err=<nil> '
        f'start_ms={s1 - 900} dur_ms=800.0 guest_peak_kb=1',
        f'2026-12-13T10:00:18Z vmpool: exec req=2 workspace_key="{key}" kind=shell vm={vm} cold="" exit=0 err=<nil> '
        f'start_ms={s1} dur_ms={d1} guest_peak_kb=1',
    ]


def f_line(start, key="e19a-t35-py_import-01", vm="vm-42"):
    return (f'2026-12-13T10:01:10Z vmpool: exec req=3 workspace_key="{key}" kind=shell vm={vm} cold="" exit=0 '
            f'err=<nil> start_ms={start} dur_ms=480.5 guest_peak_kb=1')


def rows(out):
    return [json.loads(l) for l in out.getvalue().splitlines()]


def run(arm, t_s=35, f_off=70_000, **kw):
    clk = Clock()
    host = FakeHost(clk, **kw)
    out = io.StringIO()
    p = P.Pauser(arm, t_s, f_off, host, out, lead_ms=3000, clock=clk)
    for l in lines():
        p.feed(l)
    return p, clk, host, out


def test_schedule_from_call_1():
    p, clk, host, out = run("lease-zram")
    (sch,) = [r for r in rows(out) if r["event"] == "schedule"]
    assert sch["vm"] == "vm-42"
    assert sch["act_due_ms"] == 1_000_000 + 17_000 + 35_000
    assert sch["resume_due_ms"] == 1_000_000 + 70_000 - 3000


def test_zram_cycle_raises_swap_only_during_the_write():
    p, clk, host, out = run("lease-zram-full")
    clk.t = 1_051_999
    p.due()
    assert host.calls == []  # not yet due
    clk.t = 1_052_000
    p.due()
    assert host.calls[0] == ("vm-42", "PATCH", "/vm", {"state": "Paused"})
    # memory.swap.max = max, then the reclaim write while it is max, then back to 0
    assert host.writes == [("memory.swap.max", "max", "0"), ("memory.reclaim", "100000000", "max"),
                           ("memory.swap.max", "0", "max")]
    act = [r for r in rows(out) if r["event"] == "act"][0]
    assert act["before"] == {"current": 100000000, "swap": 0}
    assert act["after"] == {"current": 30000000, "swap": 60000000}
    assert act["swap_max_after"] == "0" and act["reclaim_result"] == "ok" and "error" not in act
    clk.t = 1_067_000
    p.due()
    assert host.calls[1:] == [("vm-42", "PATCH", "/vm", {"state": "Resumed"}), ("vm-42", "GET", "/", None)]
    p.feed(f_line(1_070_010))
    f = [r for r in rows(out) if r["event"] == "F"][0]
    assert f["fault"] is None and f["idle_ms"] == 70_010 - 17_000 and f["dur_ms"] == 480.5


def test_eagain_is_a_partial_reclaim_not_an_error():
    p, clk, host, out = run("lease-zram", eagain=True)
    clk.t = 1_052_000
    p.due()
    act = [r for r in rows(out) if r["event"] == "act"][0]
    assert act["reclaim_result"] == "eagain" and "error" not in act
    assert host.cg["memory.swap.max"] == "0"


def test_reclaim_error_restores_swap_max_and_resumes():
    p, clk, host, out = run("lease-zram", reclaim_error="OSError: [Errno 16] Device or resource busy")
    clk.t = 1_052_000
    p.due()
    assert host.cg["memory.swap.max"] == "0"
    act = [r for r in rows(out) if r["event"] == "act"][0]
    assert "busy" in act["error"]
    assert ("vm-42", "PATCH", "/vm", {"state": "Resumed"}) in host.calls
    assert p.paused == {} and p.raised == {}
    p.feed(f_line(1_070_000))
    assert [r for r in rows(out) if r["event"] == "F"][0]["fault"] == "act_failed"


def test_noswap_never_touches_swap_max():
    p, clk, host, out = run("lease-reclaim-noswap")
    clk.t = 1_052_000
    p.due()
    assert [w[0] for w in host.writes] == ["memory.reclaim"]
    assert host.cg["memory.swap.current"] == "0"


def test_pause_only_and_lease_arms():
    p, clk, host, out = run("lease-pause")
    clk.t = 1_052_000
    p.due()
    assert host.writes == [] and host.calls == [("vm-42", "PATCH", "/vm", {"state": "Paused"})]
    p2, clk2, host2, out2 = run("lease")
    clk2.t = 1_100_000
    p2.due()
    assert host2.calls == [] and host2.writes == []
    p2.feed(f_line(1_070_000))
    assert [r for r in rows(out2) if r["event"] == "F"][0]["fault"] is None


def test_f_before_resume_is_a_fault():
    p, clk, host, out = run("lease-zram")
    clk.t = 1_052_000
    p.due()
    clk.t = 1_067_000
    p.due()
    p.feed(f_line(1_066_500))  # the worker started F before the pauser's resume finished
    assert [r for r in rows(out) if r["event"] == "F"][0]["fault"] == "f_before_resume"


def test_f_while_paused_and_not_acted():
    p, clk, host, out = run("lease-zram")
    clk.t = 1_052_000
    p.due()
    p.feed(f_line(1_060_000))
    assert [r for r in rows(out) if r["event"] == "F"][0]["fault"] == "f_while_paused"
    p2, clk2, host2, out2 = run("lease-pause")
    p2.feed(f_line(1_040_000))
    assert [r for r in rows(out2) if r["event"] == "F"][0]["fault"] == "not_acted"


def test_no_window_when_t_is_too_long():
    p, clk, host, out = run("lease-zram", t_s=60, f_off=70_000)
    assert [r for r in rows(out) if r["event"] == "schedule"][0]["state"] == "no_window"
    clk.t = 2_000_000
    p.due()
    assert host.calls == []


def test_resume_must_report_running():
    p, clk, host, out = run("lease-pause", state_after="Paused")
    clk.t = 1_052_000
    p.due()
    clk.t = 1_067_000
    p.due()
    res = [r for r in rows(out) if r["event"] == "resume"][0]
    assert "error" in res


def test_cleanup_resumes_paused_vms():
    p, clk, host, out = run("lease-zram")
    clk.t = 1_052_000
    p.due()
    assert p.paused == {"vm-42": "e19a-t35-py_import-01"}
    p.cleanup()
    assert host.calls[-2:] == [("vm-42", "PATCH", "/vm", {"state": "Resumed"}), ("vm-42", "GET", "/", None)]
    assert p.paused == {}
    assert [r for r in rows(out) if r["event"] == "resume"][0]["reason"] == "cleanup"


def test_failed_pause_is_recorded():
    p, clk, host, out = run("lease-zram", pause_status=400)
    clk.t = 1_052_000
    p.due()
    act = [r for r in rows(out) if r["event"] == "act"][0]
    assert "HTTP 400" in act["error"] and host.writes == []


def test_unknown_arm_refused():
    with pytest.raises(ValueError):
        P.Pauser("lease-disk", 35, 70_000, None, io.StringIO())


def test_follower_handles_absence_and_truncation(tmp_path):
    path = str(tmp_path / "worker.log")
    fol = P.Follower(path)
    assert fol.lines() == []
    with open(path, "w") as f:
        f.write("a\nb")
    assert fol.lines() == ["a"]
    with open(path, "a") as f:
        f.write("c\n")
    assert fol.lines() == ["bc"]
    with open(path, "w") as f:  # truncated, as the worker's start does
        f.write("x\n")
    assert fol.lines() == ["x"]


def test_host_finds_cgroup_and_socket(tmp_path):
    vmcg = tmp_path / "vms"
    proc = tmp_path / "proc"
    for name, pid, vid in (("cg-1", "11", "vm-1"), ("cg-2", "22", "vm-42")):
        (vmcg / name).mkdir(parents=True)
        (vmcg / name / "cgroup.procs").write_text(pid + "\n")
        (proc / pid).mkdir(parents=True)
        (proc / pid / "comm").write_text("firecracker\n")
        (proc / pid / "cmdline").write_bytes(b"/usr/bin/firecracker\0--id\0" + vid.encode() + b"\0")
    jail = tmp_path / "jail"
    (jail / "firecracker" / "vm-42" / "root" / "run").mkdir(parents=True)
    (jail / "firecracker" / "vm-42" / "root" / "run" / "firecracker.socket").write_text("")
    h = P.Host(str(vmcg), str(jail), proc=str(proc))
    assert h.cgroup_of("vm-42") == str(vmcg / "cg-2")
    assert h.cgroup_of("vm-9") is None
    assert h.socket_of("vm-42").endswith("vm-42/root/run/firecracker.socket")
    assert h.socket_of("vm-1") is None


def test_fc_api_over_a_unix_socket(tmp_path):
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_PATCH(self):
            n = int(self.headers.get("Content-Length", 0))
            seen.append(("PATCH", self.path, json.loads(self.rfile.read(n))))
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            seen.append(("GET", self.path, None))
            body = json.dumps({"state": "Running"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    class S(socketserver.UnixStreamServer):
        def get_request(self):
            req, _ = super().get_request()
            return req, ("local", 0)

    import tempfile
    short = tempfile.mkdtemp(prefix="p", dir="/tmp")  # AF_UNIX paths are short (104 bytes on macOS)
    sock = os.path.join(short, "s")
    srv = S(sock, H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        assert P.fc_api(sock, "PATCH", "/vm", {"state": "Paused"}) == (204, None)
        assert P.fc_api(sock, "GET", "/") == (200, {"state": "Running"})
    finally:
        srv.shutdown()
        srv.server_close()
        os.unlink(sock)
        os.rmdir(short)
    assert seen == [("PATCH", "/vm", {"state": "Paused"}), ("GET", "/", None)]


def test_a_rewritten_log_is_not_fed_twice():
    p, clk, host, out = run("lease-zram")
    for l in lines():  # rung.sh rewrites worker.log (timestamps) at its end: the Follower reads it all again
        p.feed(l)
    assert len([r for r in rows(out) if r["event"] == "schedule"]) == 1
    assert len([r for r in rows(out) if r["event"] == "lease"]) == 1
    assert p.n == {"e19a-t35-py_import-01": 2}


def test_reclaim_deadline_is_before_the_resume():
    p, clk, host, out = run("lease-zram")
    clk.t = 1_052_000
    p.due()
    # resume due at 1_067_000; the write is killed 1 s before it
    assert host.timeouts == [(1_067_000 - 1000 - 1_052_000) / 1000.0]


def test_anon_only_diagnostic_requests_anon_bytes():
    for arm in ("lease-zram", "lease-zram-dax", "lease-zram-anon"):
        p, clk, host, out = run(arm)
        clk.t = 1_052_000
        p.due()
        assert ("memory.reclaim", "70000000 swappiness=max", "max") in host.writes, arm
    act = [r for r in rows(out) if r["event"] == "act"][0]
    assert act["anon_before"] == 70000000 and host.cg["memory.swap.max"] == "0"


def test_cg_reclaim_child_writer(tmp_path):
    h = P.Host(str(tmp_path), str(tmp_path))
    cg = tmp_path / "cg"
    cg.mkdir()
    res, st = h.cg_reclaim(str(cg), "4096", 10)
    assert res == "ok" and (cg / "memory.reclaim").read_text() == "4096" and st >= 0
    res, _ = h.cg_reclaim(str(tmp_path / "missing"), "1", 10)
    assert res.startswith("error")


def test_cg_reclaim_kills_a_stuck_writer(tmp_path, monkeypatch):
    # a FIFO with no reader blocks open() for writing: the stand-in for a spinning reclaim write
    fifo = tmp_path / "cg" / "memory.reclaim"
    fifo.parent.mkdir()
    os.mkfifo(fifo)
    h = P.Host(str(tmp_path), str(tmp_path))
    res, _ = h.cg_reclaim(str(fifo.parent), "1", 0)  # timeout 0 (clamped to 0.1 s): already due
    assert res == "deadline"
