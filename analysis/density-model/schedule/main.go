// schedule replays the E15 driver's session draw and send times without a backend, so the density model
// sees the exact population a seeded rung replays.
//
//	schedule -corpus corpus.jsonl[.gz] -n N -seed S [-warmup 1200 -window 900 -spread 60 -user-cap 0.15]
//	         [-jitter-ms J -jitter-seed K] [-durations durations.jsonl]
//	schedule -plan -corpus corpus.jsonl[.gz] -library library.json -seed S
//
// It prints one JSON line per call sent: slot, seq (the slot's session number), trace, i (the call index) and
// send_ms. Sampler is a verbatim copy of experiments/e15-session-density/driver/corpus.go's (math/rand, same
// seed, same call sequence), and the timing follows driver/replay.go: slot k starts at spread*k/(N-1), a
// session's first call is sent at once, call k+1 at max(send_k + offset_{k+1}, send_k + dur_k), the next
// session is drawn when the last call ends, and nothing is sent at or after warmup+window. Calls take their
// planned dur_ms; the real run's draws can reorder where two sessions end within the host's added latency.
// -jitter-ms J adds a uniform [-J, J] ms to every call's end (its own math/rand source, seeded by -jitter-seed,
// so the sampler's sequence is untouched): an ensemble over K shows how much the later draws move.
// -durations replaces a call's dur_ms, for its end only, by the ms a line {"trace", "i", "ms"} gives: the call's
// expected run time on the host (the plan's run time, which the fill keeps at or under dur_ms, at the zero-load
// ratio of its class). A replica on recorded durations ends sessions late and draws their successors late.
//
// -plan prints, for every call of every session with at least 3 calls, the driver's plan summed (plan.go):
// trace, i, run_ms (the invocations' library run times, plus a chain's idle tail) and cpu_ms.
package main

import (
	"bufio"
	"compress/gzip"
	"container/heap"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"math/rand"
	"os"
	"strings"
)

const minCalls = 3

type Call struct {
	I        int    `json:"i"`
	Class    string `json:"class"`
	DurMs    int64  `json:"dur_ms"`
	WorkMs   int64  `json:"work_ms"`
	OffsetMs int64  `json:"offset_ms"`
	Chain    bool   `json:"chain"`
}

type Session struct {
	ID    string `json:"session"`
	User  string `json:"user"`
	Calls []Call `json:"calls"`
}

// ---- verbatim from driver/corpus.go (Sampler) ----

var ErrCapUnsatisfiable = errors.New("sampler: no session satisfies the per-user cap")

type Sampler struct {
	sessions []Session
	rng      *rand.Rand
	userCap  float64
	pool     []int
	drawn    []int
}

func NewSampler(sessions []Session, seed int64, userCap float64) (*Sampler, error) {
	s := &Sampler{rng: rand.New(rand.NewSource(seed)), userCap: userCap}
	for _, x := range sessions {
		if len(x.Calls) >= minCalls {
			s.sessions = append(s.sessions, x)
		}
	}
	if len(s.sessions) == 0 {
		return nil, fmt.Errorf("sampler: no sessions with at least %d calls", minCalls)
	}
	for i := range s.sessions {
		s.pool = append(s.pool, i)
	}
	s.shuffle()
	return s, nil
}

func (s *Sampler) shuffle() {
	s.rng.Shuffle(len(s.pool), func(a, b int) { s.pool[a], s.pool[b] = s.pool[b], s.pool[a] })
}

func (s *Sampler) Next(live map[string]int, n int) (Session, int, error) {
	limit := int(math.Floor(s.userCap*float64(n) + 1e-9))
	if limit < 1 {
		limit = 1
	}
	pick := func() int {
		for p, idx := range s.pool {
			if live[s.sessions[idx].User] < limit {
				return p
			}
		}
		return -1
	}
	p := pick()
	if p < 0 {
		s.pool = append(s.pool, s.drawn...)
		s.drawn = s.drawn[:0]
		s.shuffle()
		if p = pick(); p < 0 {
			return Session{}, 0, ErrCapUnsatisfiable
		}
	}
	idx := s.pool[p]
	s.pool = append(s.pool[:p], s.pool[p+1:]...)
	s.drawn = append(s.drawn, idx)
	sess := s.sessions[idx]
	return sess, s.rng.Intn(len(sess.Calls) - minCalls + 1), nil
}

// ---- end of the copy ----

type event struct {
	t    float64
	slot int
}
type evHeap []event

func (h evHeap) Len() int { return len(h) }
func (h evHeap) Less(i, j int) bool {
	if h[i].t != h[j].t {
		return h[i].t < h[j].t
	}
	return h[i].slot < h[j].slot
}
func (h evHeap) Swap(i, j int) { h[i], h[j] = h[j], h[i] }
func (h *evHeap) Push(x any)   { *h = append(*h, x.(event)) }
func (h *evHeap) Pop() any {
	o := *h
	x := o[len(o)-1]
	*h = o[:len(o)-1]
	return x
}

type slotState struct {
	s   *Session
	i   int
	seq int
}

type out struct {
	Slot   int     `json:"slot"`
	Seq    int     `json:"seq"`
	Trace  string  `json:"trace"`
	I      int     `json:"i"`
	SendMs float64 `json:"send_ms"`
}

func readCorpus(path string) ([]Session, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	var r io.Reader = f
	if strings.HasSuffix(path, ".gz") {
		g, err := gzip.NewReader(f)
		if err != nil {
			return nil, err
		}
		r = g
	}
	var ss []Session
	sc := bufio.NewScanner(r)
	sc.Buffer(make([]byte, 1<<20), 1<<30)
	for sc.Scan() {
		if len(strings.TrimSpace(sc.Text())) == 0 {
			continue
		}
		var s Session
		if err := json.Unmarshal(sc.Bytes(), &s); err != nil {
			return nil, err
		}
		ss = append(ss, s)
	}
	return ss, sc.Err()
}

func main() {
	corpus := flag.String("corpus", "", "corpus.jsonl[.gz]")
	n := flag.Int("n", 1, "sessions")
	seed := flag.Int64("seed", 1, "seed")
	warmup := flag.Float64("warmup", 1200, "warm-up s")
	window := flag.Float64("window", 900, "window s")
	spread := flag.Float64("spread", 60, "start spread s")
	userCap := flag.Float64("user-cap", 0.15, "per-user cap")
	jitterMs := flag.Float64("jitter-ms", 0, "uniform [-J, J] ms added to each call's end")
	jitterSeed := flag.Int64("jitter-seed", 1, "seed of the jitter source")
	durations := flag.String("durations", "", "per-call expected run time (JSONL trace, i, ms)")
	planMode := flag.Bool("plan", false, "print each call's planned run_ms and cpu_ms instead of the schedule")
	library := flag.String("library", "", "library.json (with -plan)")
	flag.Parse()
	jit := rand.New(rand.NewSource(*jitterSeed))
	ss, err := readCorpus(*corpus)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	if *planMode {
		if err := printPlans(ss, *library, *seed); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}
	dur := map[callKey]float64{}
	if *durations != "" {
		if dur, err = readDurations(*durations); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	}
	sm, err := NewSampler(ss, *seed, *userCap)
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	end := (*warmup + *window) * 1000
	live := map[string]int{}
	slots := make([]slotState, *n)
	h := &evHeap{}
	for k := 0; k < *n; k++ {
		at := 0.0
		if *n > 1 {
			at = *spread * 1000 * float64(k) / float64(*n-1)
		}
		heap.Push(h, event{at, k})
	}
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	enc := json.NewEncoder(w)
	for h.Len() > 0 {
		e := heap.Pop(h).(event)
		if e.t >= end {
			continue
		}
		sl := &slots[e.slot]
		if sl.s == nil || sl.i >= len(sl.s.Calls) {
			if sl.s != nil {
				live[sl.s.User]--
			}
			s, start, err := sm.Next(live, *n)
			if err != nil {
				fmt.Fprintln(os.Stderr, err)
				os.Exit(1)
			}
			live[s.User]++
			sl.s, sl.i, sl.seq = &s, start, sl.seq+1
		}
		c := sl.s.Calls[sl.i]
		if err := enc.Encode(out{e.slot, sl.seq - 1, sl.s.ID, c.I, e.t}); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		callEnd := e.t + float64(c.DurMs)
		if d, ok := dur[callKey{sl.s.ID, c.I}]; ok {
			callEnd = e.t + d
		}
		if *jitterMs > 0 {
			callEnd = math.Max(e.t, callEnd+(2*jit.Float64()-1)**jitterMs)
		}
		sl.i++
		next := callEnd
		if sl.i < len(sl.s.Calls) {
			next = math.Max(e.t+float64(sl.s.Calls[sl.i].OffsetMs), callEnd)
		}
		heap.Push(h, event{next, e.slot})
	}
}

type planOut struct {
	Trace string `json:"trace"`
	I     int    `json:"i"`
	RunMs int64  `json:"run_ms"`
	CPUMs int64  `json:"cpu_ms"`
}

func printPlans(ss []Session, libPath string, seed int64) error {
	l, err := loadLibrary(libPath)
	if err != nil {
		return err
	}
	w := bufio.NewWriter(os.Stdout)
	defer w.Flush()
	enc := json.NewEncoder(w)
	for _, s := range ss {
		if len(s.Calls) < minCalls {
			continue
		}
		for _, c := range s.Calls {
			run, cpu, ok := l.PlanSum(c, seed, s.ID)
			if !ok {
				return fmt.Errorf("plan: %s call %d: class %q is neither in the library nor a stand-in", s.ID, c.I, c.Class)
			}
			if err := enc.Encode(planOut{s.ID, c.I, run, cpu}); err != nil {
				return err
			}
		}
	}
	return nil
}

type callKey struct {
	trace string
	i     int
}

func readDurations(path string) (map[callKey]float64, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	out := map[callKey]float64{}
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	for sc.Scan() {
		var r struct {
			Trace string  `json:"trace"`
			I     int     `json:"i"`
			Ms    float64 `json:"ms"`
		}
		if len(strings.TrimSpace(sc.Text())) == 0 {
			continue
		}
		if err := json.Unmarshal(sc.Bytes(), &r); err != nil {
			return nil, err
		}
		out[callKey{r.Trace, r.I}] = r.Ms
	}
	return out, sc.Err()
}
