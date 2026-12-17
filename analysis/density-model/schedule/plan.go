package main

// The driver's per-call plan (experiments/e15-session-density/driver/corpus.go: callSeed, fill, Plan), copied
// verbatim except that a step keeps only its library run_ms and cpu_ms (the command text is not needed). The plan
// depends on (seed, trace id, call index) only, so a trace's calls replay the same invocations in every arm and
// at every N of a seed.

import (
	"encoding/binary"
	"encoding/json"
	"hash/fnv"
	"math"
	"math/rand"
	"os"
)

type Invocation struct {
	ID        string `json:"id"`
	NominalMs int64  `json:"nominal_ms"`
	RunMs     *int64 `json:"run_ms"`
	CPUMs     *int64 `json:"cpu_ms"`
}

func (v Invocation) Ms() int64 {
	if v.RunMs != nil {
		return *v.RunMs
	}
	return v.NominalMs
}

// cpu is the invocation's measured CPU; an unmeasured one counts its run time as CPU.
func (v Invocation) cpu() int64 {
	if v.CPUMs != nil {
		return *v.CPUMs
	}
	return v.Ms()
}

type Library struct {
	Classes map[string][]Invocation `json:"classes"`
	Standin struct {
		InterpreterClass string  `json:"interpreter_class"`
		InfraSleepFrac   float64 `json:"infra_sleep_frac"`
	} `json:"standin"`
}

func loadLibrary(path string) (*Library, error) {
	b, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	var l Library
	return &l, json.Unmarshal(b, &l)
}

func callSeed(seed int64, sessionID string, i int) int64 {
	h := fnv.New64a()
	var b [8]byte
	binary.BigEndian.PutUint64(b[:], uint64(seed))
	h.Write(b[:])
	h.Write([]byte(sessionID))
	h.Write([]byte{0})
	binary.BigEndian.PutUint64(b[:], uint64(i))
	h.Write(b[:])
	return int64(h.Sum64())
}

type step struct {
	runMs, cpuMs int64
}

func fill(invs []Invocation, work int64, rng *rand.Rand) []step {
	var out []step
	rem := work
	for len(out) == 0 || rem >= 50 {
		best := int64(-1)
		var cands []Invocation
		for _, v := range invs {
			m := v.Ms()
			if m > rem {
				continue
			}
			if m > best {
				best, cands = m, nil
			}
			if m == best {
				cands = append(cands, v)
			}
		}
		if len(cands) == 0 {
			if len(out) > 0 {
				break
			}
			short := invs[0]
			for _, v := range invs {
				if v.Ms() < short.Ms() {
					short = v
				}
			}
			out = append(out, step{short.Ms(), short.cpu()})
			break
		}
		v := cands[rng.Intn(len(cands))]
		out = append(out, step{v.Ms(), v.cpu()})
		if best <= 0 {
			break
		}
		rem -= best
	}
	return out
}

var interpStandinClasses = map[string]bool{"opaque": true, "build": true}

// PlanSum is Plan's steps summed: the planned run time (the chain's idle tail included) and CPU of one call.
// ok is false for a class the driver would refuse.
func (l *Library) PlanSum(c Call, seed int64, sessionID string) (runMs, cpuMs int64, ok bool) {
	rng := rand.New(rand.NewSource(callSeed(seed, sessionID, c.I)))
	interp := l.Classes[l.Standin.InterpreterClass]
	var steps []step
	switch {
	case c.Class == "host_infra":
		sleepMs := int64(math.Round(float64(c.WorkMs)*l.Standin.InfraSleepFrac/100)) * 100
		if sleepMs > 0 {
			steps = append(steps, step{sleepMs, 0})
		}
		if rem := c.WorkMs - sleepMs; rem >= 50 || len(steps) == 0 {
			steps = append(steps, fill(interp, rem, rng)...)
		}
	case len(l.Classes[c.Class]) > 0:
		steps = fill(l.Classes[c.Class], c.WorkMs, rng)
	case interpStandinClasses[c.Class]:
		steps = fill(interp, c.WorkMs, rng)
	default:
		return 0, 0, false
	}
	for _, st := range steps {
		runMs += st.runMs
		cpuMs += st.cpuMs
	}
	if c.Chain && len(steps) > 0 {
		if tail := c.DurMs - runMs; tail > 0 {
			runMs += tail
		}
	}
	return runMs, cpuMs, true
}
