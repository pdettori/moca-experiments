package main

import (
	"bytes"
	"context"
	"errors"
	"strconv"
	"strings"
	"testing"
	"time"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	pb "github.com/rossoctl/moca/gen/go/sandbox/v1"
)

// E24 --lease-end-reset (SPEC §5, "A resident VM ends with its session"): in lease mode a session's
// end sends LeaseControl reset on its workspace, at once when its trace ends, deferred to after
// end+Grace (paced, by slot) with EndSessionDefer when the run's end stopped it. Each reset is one
// resets.jsonl line.

// resetRig is one lease-mode replay with resets.jsonl attached.
type resetRig struct {
	r               *Replayer
	rec             *Recorder
	cb, sb, pb_, tb bytes.Buffer
	rb              bytes.Buffer
}

func newResetRig(t *testing.T, cfg Config, ss []Session, client pb.SandboxExecClient) *resetRig {
	t.Helper()
	g := &resetRig{}
	g.rec = NewRecorder(&g.cb, &g.sb, &g.pb_)
	g.rec.SetLeaseTail(&g.tb)
	if cfg.Lease.EndReset {
		g.rec.SetResets(&g.rb)
	}
	r, err := NewReplayer(cfg, ss, testLib(nil, "q"), client, g.rec)
	if err != nil {
		t.Fatal(err)
	}
	g.r = r
	return g
}

// rows flushes the recorder and returns resets.jsonl's lines.
func (g *resetRig) rows(t *testing.T) []resetRecord {
	t.Helper()
	if err := g.rec.Flush(); err != nil {
		t.Fatal(err)
	}
	return readLines[resetRecord](t, &g.rb)
}

// naturalCfg: one slot whose sessions end on their own, one after the other (MaxSessions), so the
// run ends on the event that the last session's calls finish. Window and Grace never fire.
func naturalCfg(maxSessions int) Config {
	cfg := leaseCfg()
	cfg.Window, cfg.Grace = time.Hour, time.Hour
	cfg.MaxSessions = maxSessions
	cfg.Lease.EndReset = true
	return cfg
}

func TestLeaseEndResetOnNaturalEnd(t *testing.T) {
	client, lr := newLeaseRelay(t)
	lr.execEvents = startsOnFirst
	g := newResetRig(t, naturalCfg(2), []Session{sess("s", "u", 0, "q", "q", "q")}, client)
	if err := g.r.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	rows := g.rows(t)

	lr.mu.Lock()
	ops := append([]string(nil), lr.ops...)
	lr.mu.Unlock()
	// exactly one reset per session, each after its own set_mode and before the slot's next
	// session's set_mode
	want := []string{"set_mode e15-t-0-0", "reset e15-t-0-0", "set_mode e15-t-0-1", "reset e15-t-0-1"}
	if strings.Join(ops, ",") != strings.Join(want, ",") {
		t.Fatalf("relay ops %v, want %v", ops, want)
	}
	if len(rows) != 2 {
		t.Fatalf("%d resets.jsonl rows, want 2: %+v", len(rows), rows)
	}
	for i, row := range rows {
		key := "e15-t-0-" + strconv.Itoa(i)
		if row.Session != key || !row.OK || row.Deferred || row.Msg != "" || row.TMs < 0 {
			t.Fatalf("row %d %+v: want session %s, ok, not deferred, no msg", i, row, key)
		}
	}
	if rows[1].TMs < rows[0].TMs {
		t.Fatalf("rows out of order: %+v", rows)
	}
}

func TestLeaseEndResetFailureRecorded(t *testing.T) {
	client, lr := newLeaseRelay(t)
	lr.execEvents = startsOnFirst
	lr.resetFail = func(string) error { return status.Error(codes.Unavailable, "worker gone away") }
	g := newResetRig(t, naturalCfg(1), []Session{sess("s", "u", 0, "q", "q", "q")}, client)
	if err := g.r.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	rows := g.rows(t)
	if len(rows) != 1 {
		t.Fatalf("%d rows, want 1: %+v", len(rows), rows)
	}
	if row := rows[0]; row.Session != "e15-t-0-0" || row.OK || row.Deferred || !strings.Contains(row.Msg, "worker gone away") {
		t.Fatalf("row %+v: want ok false and the error text in msg", row)
	}
}

// Without --lease-end-reset nothing in lease mode changes: no reset is sent.
func TestLeaseEndResetOffSendsNone(t *testing.T) {
	client, lr := newLeaseRelay(t)
	lr.execEvents = startsOnFirst
	cfg := naturalCfg(2)
	cfg.Lease.EndReset = false
	g := newResetRig(t, cfg, []Session{sess("s", "u", 0, "q", "q", "q")}, client)
	if err := g.r.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	lr.mu.Lock()
	defer lr.mu.Unlock()
	if lr.resets != 0 {
		t.Fatalf("%d resets sent with --lease-end-reset off", lr.resets)
	}
}

// With EndSessionDefer, the sessions the run's end stopped are reset after end+Grace, in slot order,
// one start every 1/EndSessionRate s. The run ends on a cancel (the SIGINT path) once every slot's
// session has sent its first Exec; the next call is an hour away. The flush's clock is the injected
// waitUntil: the test sees each wait (its target time), releases it, and then blocks on the fake's
// reset channel for the reset that release let through.
func TestLeaseEndResetDeferredAtRunEnd(t *testing.T) {
	const n = 4
	client, lr := newLeaseRelay(t)
	lr.execEvents = startsOnFirst
	lr.execCh = make(chan string, n)
	lr.resetCh = make(chan string)
	cfg := leaseCfg()
	cfg.N, cfg.Window, cfg.Grace = n, time.Hour, time.Hour
	cfg.EndSessionDefer, cfg.EndSessionRate = true, 20
	cfg.Lease.EndReset = true
	g := newResetRig(t, cfg, []Session{sess("long", "u", int64(time.Hour/time.Millisecond), "q", "q", "q")}, client)
	waits := make(chan time.Time)
	release := make(chan struct{})
	g.r.waitUntil = func(at time.Time) { waits <- at; <-release }

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- g.r.Run(ctx) }()
	for i := 0; i < n; i++ {
		<-lr.execCh
	}
	cancel()

	resetsSoFar := func() int {
		lr.mu.Lock()
		defer lr.mu.Unlock()
		return lr.resets
	}
	// the first wait is for end+Grace, and nothing was reset before it
	if at := <-waits; !at.Equal(g.r.graceEnd) {
		t.Fatalf("first wait until %v, want graceEnd %v", at.Sub(g.r.t0), g.r.graceEnd.Sub(g.r.t0))
	}
	if k := resetsSoFar(); k != 0 {
		t.Fatalf("%d resets sent before end+Grace", k)
	}
	release <- struct{}{}
	var prev time.Time
	for k := 0; k < n; k++ {
		at := <-waits
		if k > 0 && at.Sub(prev) != 50*time.Millisecond {
			t.Fatalf("start %d waits %v after start %d, want 50 ms at 20/s", k, at.Sub(prev), k-1)
		}
		prev = at
		if got := resetsSoFar(); got != k {
			t.Fatalf("%d resets sent before start %d's wait was released, want %d", got, k, k)
		}
		release <- struct{}{}
		if key, want := <-lr.resetCh, "e15-t-"+strconv.Itoa(k)+"-0"; key != want {
			t.Fatalf("reset %d on %s, want %s (slot order)", k, key, want)
		}
	}
	if err := <-done; !errors.Is(err, context.Canceled) {
		t.Fatalf("Run: %v, want the cancel", err)
	}
	rows := g.rows(t)
	if len(rows) != n {
		t.Fatalf("%d rows, want %d: %+v", len(rows), n, rows)
	}
	seen := map[string]bool{}
	for _, row := range rows {
		if !row.Deferred || !row.OK || row.Msg != "" {
			t.Fatalf("row %+v: want deferred, ok", row)
		}
		seen[row.Session] = true
	}
	if len(seen) != n {
		t.Fatalf("rows %+v: want one per slot", rows)
	}
}

func TestLeaseEndResetRequiresLeaseMode(t *testing.T) {
	var buf bytes.Buffer
	args := []string{"--corpus", "x", "--library", "y", "--run-id", "r", "--out", t.TempDir(), "--n", "1", "--lease-end-reset"}
	if code := realMain(args, func(string) string { return "tok" }, &buf); code != 2 || !strings.Contains(buf.String(), "--lease-end-reset needs --lease-mode") {
		t.Fatalf("exit %d, want 2 refusing --lease-end-reset without --lease-mode: %s", code, buf.String())
	}
}
