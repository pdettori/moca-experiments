// Command pin-file is E20's page-cache helper (experiments/e20-pmem-dax-rootfs, PLAN Task 3).
//
//	pin-file lock FILE       drop FILE's clean page cache, map it MAP_SHARED read-only, mlock it (which
//	                         faults every page in, so this process's cgroup is charged for them), print
//	                         one JSON line, then hold the pin until SIGTERM or SIGINT. The same calls as
//	                         moca's vmpool.PinMemoryFile, plus the drop, so the charge is ours and not a
//	                         previous reader's.
//	pin-file resident FILE.. print one JSON line per file: its size and the bytes resident in the page
//	                         cache (mincore), the rig's missing fincore.
//	pin-file drop FILE..     POSIX_FADV_DONTNEED each file: drop its clean, unmapped page cache, then
//	                         print what stayed resident (pages a running process maps cannot go).
package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/signal"
	"syscall"
)

type report struct {
	Mode          string `json:"mode"`
	File          string `json:"file"`
	Size          int64  `json:"size"`
	ResidentBytes int64  `json:"resident_bytes"`
	Locked        bool   `json:"locked,omitempty"`
	Error         string `json:"error,omitempty"`
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func usage(w io.Writer) int {
	fmt.Fprintln(w, "usage: pin-file lock FILE | pin-file resident FILE... | pin-file drop FILE...")
	return 2
}

func run(args []string, out, errw io.Writer) int {
	if len(args) < 2 {
		return usage(errw)
	}
	enc := json.NewEncoder(out)
	switch args[0] {
	case "lock":
		if len(args) != 2 {
			return usage(errw)
		}
		rep, unpin, err := lock(args[1])
		if err != nil {
			fmt.Fprintf(errw, "pin-file: %v\n", err)
			return 1
		}
		_ = enc.Encode(rep)
		sig := make(chan os.Signal, 1)
		signal.Notify(sig, syscall.SIGTERM, syscall.SIGINT)
		<-sig
		if err := unpin(); err != nil {
			fmt.Fprintf(errw, "pin-file: unpin: %v\n", err)
			return 1
		}
		return 0
	case "resident", "drop":
		rc := 0
		for _, f := range args[1:] {
			var rep report
			var err error
			if args[0] == "drop" {
				rep, err = drop(f)
			} else {
				rep, err = resident(f)
			}
			if err != nil {
				rep = report{Mode: args[0], File: f, Error: err.Error()}
				rc = 1
			}
			_ = enc.Encode(rep)
		}
		return rc
	default:
		return usage(errw)
	}
}
