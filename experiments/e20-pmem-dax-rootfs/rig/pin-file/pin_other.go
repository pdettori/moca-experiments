//go:build !linux

package main

import "errors"

var errLinux = errors.New("pin-file works on Linux only")

func resident(string) (report, error)           { return report{}, errLinux }
func drop(string) (report, error)               { return report{}, errLinux }
func lock(string) (report, func() error, error) { return report{}, nil, errLinux }
