//go:build pprof

package main

// The profiler, for measurements only: built with "go build -tags pprof", served on a loopback address
// (loopbackOnly). The default binary does not contain it.

import (
	"net/http"
	"net/http/pprof"
)

func init() {
	startProfiler = func(addr string) {
		mux := http.NewServeMux()
		mux.HandleFunc("/debug/pprof/", pprof.Index)
		mux.HandleFunc("/debug/pprof/profile", pprof.Profile)
		mux.HandleFunc("/debug/pprof/symbol", pprof.Symbol)
		mux.HandleFunc("/debug/pprof/trace", pprof.Trace)
		go func() { _ = http.ListenAndServe(addr, mux) }()
	}
}
