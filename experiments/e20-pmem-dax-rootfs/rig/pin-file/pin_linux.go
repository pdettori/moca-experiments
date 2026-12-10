//go:build linux

package main

import (
	"fmt"
	"os"
	"syscall"
	"unsafe"
)

const fadvDontneed = 4 // POSIX_FADV_DONTNEED

func openSized(path string) (*os.File, int64, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, 0, err
	}
	fi, err := f.Stat()
	if err != nil {
		f.Close()
		return nil, 0, err
	}
	if fi.Size() == 0 {
		f.Close()
		return nil, 0, fmt.Errorf("%s is empty", path)
	}
	return f, fi.Size(), nil
}

func fadviseDontneed(f *os.File) error {
	if _, _, e := syscall.Syscall6(syscall.SYS_FADVISE64, f.Fd(), 0, 0, fadvDontneed, 0, 0); e != 0 {
		return e
	}
	return nil
}

// residentOf maps f without populating it and counts the resident pages with mincore.
func residentOf(f *os.File, size int64) (int64, error) {
	b, err := syscall.Mmap(int(f.Fd()), 0, int(size), syscall.PROT_READ, syscall.MAP_SHARED)
	if err != nil {
		return 0, fmt.Errorf("mmap: %w", err)
	}
	defer syscall.Munmap(b)
	page := int64(os.Getpagesize())
	n := (size + page - 1) / page
	vec := make([]byte, n)
	if _, _, e := syscall.Syscall(syscall.SYS_MINCORE, uintptr(unsafe.Pointer(&b[0])), uintptr(size),
		uintptr(unsafe.Pointer(&vec[0]))); e != 0 {
		return 0, fmt.Errorf("mincore: %w", e)
	}
	var res int64
	for i, v := range vec {
		if v&1 == 1 {
			if int64(i) == n-1 && size%page != 0 {
				res += size % page
			} else {
				res += page
			}
		}
	}
	return res, nil
}

func resident(path string) (report, error) {
	f, size, err := openSized(path)
	if err != nil {
		return report{}, err
	}
	defer f.Close()
	r, err := residentOf(f, size)
	return report{Mode: "resident", File: path, Size: size, ResidentBytes: r}, err
}

func drop(path string) (report, error) {
	f, size, err := openSized(path)
	if err != nil {
		return report{}, err
	}
	defer f.Close()
	if err := fadviseDontneed(f); err != nil {
		return report{}, fmt.Errorf("fadvise: %w", err)
	}
	r, err := residentOf(f, size)
	return report{Mode: "drop", File: path, Size: size, ResidentBytes: r}, err
}

func lock(path string) (report, func() error, error) {
	f, size, err := openSized(path)
	if err != nil {
		return report{}, nil, err
	}
	defer f.Close()
	if err := fadviseDontneed(f); err != nil {
		return report{}, nil, fmt.Errorf("fadvise: %w", err)
	}
	b, err := syscall.Mmap(int(f.Fd()), 0, int(size), syscall.PROT_READ, syscall.MAP_SHARED)
	if err != nil {
		return report{}, nil, fmt.Errorf("mmap: %w", err)
	}
	if err := syscall.Mlock(b); err != nil {
		_ = syscall.Munmap(b)
		return report{}, nil, fmt.Errorf("mlock %d bytes: %w", size, err)
	}
	r, err := residentOf(f, size)
	if err != nil {
		_ = syscall.Munlock(b)
		_ = syscall.Munmap(b)
		return report{}, nil, err
	}
	unpin := func() error {
		_ = syscall.Munlock(b)
		return syscall.Munmap(b)
	}
	return report{Mode: "lock", File: path, Size: size, ResidentBytes: r, Locked: true}, unpin, nil
}
