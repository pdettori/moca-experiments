package main

import (
	"testing"
	"time"
)

func TestCallTimeoutS(t *testing.T) {
	for _, tc := range []struct {
		durMs  int64
		factor float64
		want   uint32
	}{
		{0, 0, 120},
		{1, 0, 121},
		{240000, 0, 360},
		{1064000, 0, 1184},
		{240000, 1.5, 360},
		{1064000, 1.5, 1596},
		{1416000, 1.5, 2124},
		{999, 1.5, 121},
	} {
		if got := callTimeoutS(tc.durMs, tc.factor); got != tc.want {
			t.Errorf("callTimeoutS(%d, %v) = %d, want %d", tc.durMs, tc.factor, got, tc.want)
		}
	}
}

// sentTimeoutS replays a session whose first call is durMs long and returns the timeout_s of that
// call's Exec. The call's idle tail is held until the run's grace deadline cancels the Exec, so the
// test does not wait out the planned duration. The later calls are never sent: the run ends first.
// The session has three calls because the sampler draws only sessions of at least minCalls.
func sentTimeoutS(t *testing.T, durMs int64, factor float64) uint32 {
	t.Helper()
	client, f := newFake(t)
	cfg := baseCfg()
	// The window only has to outlast the first send, which is then held until the grace deadline.
	cfg.Window, cfg.Grace = 500*time.Millisecond, 50*time.Millisecond
	cfg.TimeoutFactor = factor
	s := Session{ID: "s", User: "u", Calls: []Call{
		{I: 0, Class: "q", DurMs: durMs, WorkMs: 1, Chain: true},
		{I: 1, Class: "q", DurMs: 10, WorkMs: 1},
		{I: 2, Class: "q", DurMs: 10, WorkMs: 1},
	}}
	res := run(t, cfg, []Session{s}, testLib(nil, "q"), client)
	if res.err != nil {
		t.Fatal(res.err)
	}
	ex := f.byKey()["e15-t-0-0"]
	if len(ex) == 0 {
		t.Fatalf("no Exec for the session's first call")
	}
	return ex[0].timeoutS
}

func TestDefaultTimeoutUnchanged(t *testing.T) {
	if got := sentTimeoutS(t, 90000, 0); got != 210 {
		t.Fatalf("a 90 s call with TimeoutFactor 0 sent timeout_s %d, want 210 (planned + 120 s)", got)
	}
}

func TestTimeoutFactorReachesExec(t *testing.T) {
	if got := sentTimeoutS(t, 1064000, 1.5); got != 1596 {
		t.Fatalf("a 1064 s call with TimeoutFactor 1.5 sent timeout_s %d, want 1596 (1.5 x planned)", got)
	}
}
