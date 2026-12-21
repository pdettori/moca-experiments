package main

import (
	"bytes"
	"context"
	"strings"
	"sync"
	"testing"
	"time"

	"google.golang.org/grpc"

	pb "github.com/rossoctl/moca/gen/go/sandbox/v1"
)

// E24 (--lease-end-reset or --first-cut-unjudged): a session whose first call that ran an Exec was cut at the grace
// deadline before its End carried no lease events, because the lease start event reaches the driver in that End. It is
// first_cut, not judged for not_lease (as E17B-R42's first_refused is not). With both off (every E17 run) it is judged
// as before.

// graceCtx is the run's execCtx with its grace deadline fired by the test, not the clock: Err is
// context.DeadlineExceeded once fire is called, as WithDeadline's is at end+Grace.
type graceCtx struct {
	context.Context
	done chan struct{}
	once sync.Once
}

func newGraceCtx() *graceCtx {
	return &graceCtx{Context: context.Background(), done: make(chan struct{})}
}

func (c *graceCtx) Done() <-chan struct{} { return c.done }
func (c *graceCtx) Err() error {
	select {
	case <-c.done:
		return context.DeadlineExceeded
	default:
		return nil
	}
}
func (c *graceCtx) fire() { c.once.Do(func() { close(c.done) }) }

// recvTap passes every ExecEvent the driver's stream receives to got, so the test fires the deadline
// only once the driver has read the events it is meant to have (not when the fake has sent them).
type recvTap struct {
	pb.SandboxExecClient
	got chan *pb.ExecEvent
}

func (c recvTap) Exec(ctx context.Context, in *pb.ExecRequest, opts ...grpc.CallOption) (grpc.ServerStreamingClient[pb.ExecEvent], error) {
	s, err := c.SandboxExecClient.Exec(ctx, in, opts...)
	if err != nil {
		return nil, err
	}
	return tapStream{s, c.got}, nil
}

type tapStream struct {
	grpc.ServerStreamingClient[pb.ExecEvent]
	got chan *pb.ExecEvent
}

func (s tapStream) Recv() (*pb.ExecEvent, error) {
	ev, err := s.ServerStreamingClient.Recv()
	if err == nil {
		s.got <- ev
	}
	return ev, err
}

// cutFirstCall runs one session whose only call is still in flight at the grace deadline: the fake
// holds its Exec (after the given events, once the driver has read them) until the test fires the
// deadline, so the call never gets an End. It returns the session's calls.jsonl rows and the Replayer.
func cutFirstCall(t *testing.T, endReset bool, events []*pb.LeaseEvent) ([]callRecord, *Replayer) {
	t.Helper()
	return cutFirstCallWith(t, endReset, false, events)
}

// cutFirstCallWith is cutFirstCall with Config.Lease.FirstCutUnjudged (--first-cut-unjudged) set to unjudged.
func cutFirstCallWith(t *testing.T, endReset, unjudged bool, events []*pb.LeaseEvent) ([]callRecord, *Replayer) {
	t.Helper()
	client, lr := newLeaseRelay(t)
	hold := make(chan struct{})
	t.Cleanup(func() { close(hold) }) // runs before the relay's srv.Stop (LIFO)
	lr.execCh = make(chan string)
	lr.execEvents = func(string, int) []*pb.LeaseEvent { return events }
	lr.execFail = func(string, int) error { <-hold; return nil }
	cfg := naturalCfg(1) // Window and Grace never fire: the test fires the deadline
	cfg.Lease.EndReset, cfg.Lease.FirstCutUnjudged = endReset, unjudged
	tap := recvTap{client, make(chan *pb.ExecEvent)}
	g := newResetRig(t, cfg, []Session{sess("s", "u", 0, "q", "q", "q")}, tap)
	r := g.r
	r.t0 = time.Now()
	r.warmEnd, r.end, r.graceEnd = r.t0, r.t0.Add(time.Hour), r.t0.Add(time.Hour)
	// planned to complete two hours after its send, after the grace end: a cut, not a deadline failure
	s := Session{ID: "s", User: "u", Provider: "claude", Calls: []Call{{I: 0, Class: "q", DurMs: 2 * 3600 * 1000, WorkMs: 1}}}
	ctx := newGraceCtx()
	done := make(chan error, 1)
	go func() { done <- r.runSession(ctx, "e15-t-0-0", s, 0) }()
	<-lr.execCh // the Exec reached the worker
	for range events {
		<-tap.got // the driver has read the event
	}
	ctx.fire()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	if err := g.rec.Flush(); err != nil {
		t.Fatal(err)
	}
	calls := readLines[callRecord](t, &g.cb)
	if len(calls) != 1 || calls[0].Cause != causeCutAtEnd || calls[0].Execs != 1 {
		t.Fatalf("calls %+v, want the one call recorded cut_at_end with execs 1", calls)
	}
	return calls, r
}

func TestCutFirstCallIsFirstCutWithEndReset(t *testing.T) {
	calls, r := cutFirstCall(t, true, nil)
	c := calls[0]
	if !c.FirstCut || c.NotLease || c.LeaseEvents != nil {
		t.Fatalf("cut first call %+v: want first_cut, not not_lease, no lease events", c)
	}
	if n := r.NotLeaseSessions(); n != 0 {
		t.Fatalf("NotLeaseSessions %d, want 0", n)
	}
	if err := leaseRunVerdict(r); err != nil {
		t.Fatalf("leaseRunVerdict %v, want nil (the driver exits 0)", err)
	}
}

// E17 behaviour unchanged: without --lease-end-reset a cut first call with no start is not_lease.
func TestCutFirstCallIsNotLeaseWithoutEndReset(t *testing.T) {
	calls, r := cutFirstCall(t, false, nil)
	if c := calls[0]; c.FirstCut || !c.NotLease || !c.FirstLease {
		t.Fatalf("cut first call %+v: want not_lease and first_lease, not first_cut", c)
	}
	if r.NotLeaseSessions() != 1 || leaseRunVerdict(r) == nil {
		t.Fatalf("NotLeaseSessions %d, verdict %v: want 1 and a not_lease error", r.NotLeaseSessions(), leaseRunVerdict(r))
	}
}

// E24's lease arm (--first-cut-unjudged, without --lease-end-reset: its leases end by the idle timeout): the same rule,
// so a cut first call with no lease events is first_cut, not not_lease, and the driver exits 0.
func TestCutFirstCallIsFirstCutWithFirstCutUnjudged(t *testing.T) {
	calls, r := cutFirstCallWith(t, false, true, nil)
	c := calls[0]
	if !c.FirstCut || c.NotLease || !c.FirstLease || c.LeaseEvents != nil {
		t.Fatalf("cut first call %+v: want first_cut and first_lease, not not_lease, no lease events", c)
	}
	if n := r.NotLeaseSessions(); n != 0 {
		t.Fatalf("NotLeaseSessions %d, want 0", n)
	}
	if err := leaseRunVerdict(r); err != nil {
		t.Fatalf("leaseRunVerdict %v, want nil (the driver exits 0)", err)
	}
}

// With both flags on the rule is the same one (resident's branch; the flags are not cumulative).
func TestCutFirstCallIsFirstCutWithBoth(t *testing.T) {
	calls, r := cutFirstCallWith(t, true, true, nil)
	if c := calls[0]; !c.FirstCut || c.NotLease || !c.FirstLease {
		t.Fatalf("cut first call %+v: want first_cut and first_lease, not not_lease", c)
	}
	if err := leaseRunVerdict(r); err != nil {
		t.Fatal(err)
	}
}

// --first-cut-unjudged leaves the other verdicts alone: a cut first call with a lease event other than a start is
// still not_lease.
func TestCutFirstCallWithOtherEventsIsNotLeaseWithFirstCutUnjudged(t *testing.T) {
	calls, r := cutFirstCallWith(t, false, true, []*pb.LeaseEvent{{State: "end", Reason: "idle", AtUnixMs: 900, Mode: pb.SandboxMode_SANDBOX_MODE_LEASE}})
	if c := calls[0]; c.FirstCut || !c.NotLease {
		t.Fatalf("cut first call %+v: want not_lease, not first_cut", c)
	}
	if r.NotLeaseSessions() != 1 {
		t.Fatalf("NotLeaseSessions %d, want 1", r.NotLeaseSessions())
	}
}

// --first-cut-unjudged changes the lease verdict only: it is refused without --lease-mode.
func TestFirstCutUnjudgedRequiresLeaseMode(t *testing.T) {
	var buf bytes.Buffer
	args := []string{"--corpus", "x", "--library", "y", "--run-id", "r", "--out", t.TempDir(), "--n", "1", "--first-cut-unjudged"}
	if code := realMain(args, func(string) string { return "tok" }, &buf); code != 2 || !strings.Contains(buf.String(), "--first-cut-unjudged needs --lease-mode") {
		t.Fatalf("exit %d, want 2 refusing --first-cut-unjudged without --lease-mode: %s", code, buf.String())
	}
}

// A cut first call that did carry its start event is judged as any other: a lease, not first_cut.
func TestCutFirstCallWithStartIsALease(t *testing.T) {
	calls, r := cutFirstCall(t, true, []*pb.LeaseEvent{startEvent(1000)})
	if c := calls[0]; c.FirstCut || c.NotLease || !c.FirstLease || len(c.LeaseEvents) != 1 {
		t.Fatalf("cut first call %+v: want first_lease with its start, not first_cut", c)
	}
	if err := leaseRunVerdict(r); err != nil {
		t.Fatal(err)
	}
}

// A cut first call that carried a lease event other than a start is not exempt: not_lease.
func TestCutFirstCallWithOtherEventsIsNotLease(t *testing.T) {
	calls, r := cutFirstCall(t, true, []*pb.LeaseEvent{{State: "end", Reason: "idle", AtUnixMs: 900, Mode: pb.SandboxMode_SANDBOX_MODE_LEASE}})
	if c := calls[0]; c.FirstCut || !c.NotLease {
		t.Fatalf("cut first call %+v: want not_lease, not first_cut", c)
	}
	if r.NotLeaseSessions() != 1 {
		t.Fatalf("NotLeaseSessions %d, want 1", r.NotLeaseSessions())
	}
}

// With EndReset on, a first call that completed (it got its End) with no start is still not_lease.
func TestCompletedFirstCallWithoutStartIsNotLeaseWithEndReset(t *testing.T) {
	client, _ := newLeaseRelay(t) // no events at all
	g := newResetRig(t, naturalCfg(1), []Session{sess("s", "u", 0, "q", "q", "q")}, client)
	if err := g.r.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := g.rec.Flush(); err != nil {
		t.Fatal(err)
	}
	calls := readLines[callRecord](t, &g.cb)
	if len(calls) != 3 {
		t.Fatalf("%d calls, want 3", len(calls))
	}
	for i, c := range calls {
		if c.FirstCut || !c.NotLease || c.Status != "ok" {
			t.Fatalf("call %d %+v: want ok and not_lease, not first_cut", i, c)
		}
	}
	if g.r.NotLeaseSessions() != 1 || leaseRunVerdict(g.r) == nil {
		t.Fatalf("NotLeaseSessions %d, verdict %v: want 1 and a not_lease error", g.r.NotLeaseSessions(), leaseRunVerdict(g.r))
	}
}
