package main

import (
	"math/rand"
	"testing"
)

func ms(v int64) *int64 { return &v }

func TestFillStopsUnderFiftyAndRunsTheShortestOnce(t *testing.T) {
	invs := []Invocation{{ID: "a", RunMs: ms(300), CPUMs: ms(290)}, {ID: "b", RunMs: ms(100), CPUMs: ms(90)}}
	rng := rand.New(rand.NewSource(1))
	var run int64
	for _, s := range fill(invs, 1040, rng) {
		run += s.runMs
	}
	if run != 1000 {
		t.Fatalf("fill(1040) ran %d ms, want 1000 (remainder 40 < 50)", run)
	}
	if got := fill(invs, 10, rng); len(got) != 1 || got[0].runMs != 100 {
		t.Fatalf("fill(10) = %+v, want the shortest once", got)
	}
}

func TestPlanSumAddsTheChainTail(t *testing.T) {
	l := &Library{Classes: map[string][]Invocation{"interpreter": {{ID: "a", RunMs: ms(100), CPUMs: ms(80)}}}}
	l.Standin.InterpreterClass = "interpreter"
	run, cpu, ok := l.PlanSum(Call{I: 0, Class: "opaque", DurMs: 5000, WorkMs: 200, Chain: true}, 1, "s")
	if !ok || run != 5000 || cpu != 160 {
		t.Fatalf("PlanSum = %d, %d, %v; want 5000, 160, true", run, cpu, ok)
	}
}
