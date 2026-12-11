package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestUsage(t *testing.T) {
	for _, args := range [][]string{nil, {"lock"}, {"lock", "a", "b"}, {"nope", "x"}} {
		var out, errw bytes.Buffer
		if rc := run(args, &out, &errw); rc != 2 || !strings.Contains(errw.String(), "usage") {
			t.Errorf("run(%q) = %d, stderr %q; want 2 and usage", args, rc, errw.String())
		}
	}
}

func TestResidentAndDrop(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("linux only")
	}
	p := filepath.Join(t.TempDir(), "f")
	data := bytes.Repeat([]byte("x"), 3*os.Getpagesize()+100)
	if err := os.WriteFile(p, data, 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := os.ReadFile(p); err != nil { // populate the page cache
		t.Fatal(err)
	}
	var out, errw bytes.Buffer
	if rc := run([]string{"resident", p}, &out, &errw); rc != 0 {
		t.Fatalf("resident rc %d: %s", rc, errw.String())
	}
	var rep report
	if err := json.Unmarshal(out.Bytes(), &rep); err != nil {
		t.Fatal(err)
	}
	if rep.Size != int64(len(data)) || rep.ResidentBytes != rep.Size {
		t.Errorf("resident = %+v; want size %d all resident", rep, len(data))
	}
	out.Reset()
	if rc := run([]string{"resident", filepath.Join(t.TempDir(), "missing")}, &out, &errw); rc != 1 ||
		!strings.Contains(out.String(), `"error"`) {
		t.Errorf("missing file: rc %d out %q; want 1 and an error row", rc, out.String())
	}
}

func TestLockReportsLockedAndResident(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("linux only")
	}
	p := filepath.Join(t.TempDir(), "f")
	if err := os.WriteFile(p, bytes.Repeat([]byte("y"), 2*os.Getpagesize()), 0o644); err != nil {
		t.Fatal(err)
	}
	rep, unpin, err := lock(p)
	if err != nil {
		t.Skipf("mlock unavailable here: %v", err)
	}
	defer unpin()
	if !rep.Locked || rep.ResidentBytes != rep.Size {
		t.Errorf("lock = %+v; want locked and fully resident", rep)
	}
}
