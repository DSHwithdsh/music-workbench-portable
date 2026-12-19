// Command mwb-companion-lab is an isolated HarmonyOS PC transport fixture.
// It never reads a library, accepts paths over HTTP, or opens an external interface.
package main

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"runtime"
	"syscall"
	"time"
)

const address = "127.0.0.1:17890"

func publicFile(path string, info publicInfo) (string, error) {
	data, err := json.Marshal(info)
	if err != nil {
		return "", err
	}
	data = append(data, '\n')
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0644)
	if err != nil {
		return "", fmt.Errorf("choose a new public file: %w", err)
	}
	_, err = f.Write(data)
	closeErr := f.Close()
	if err != nil {
		return "", err
	}
	if closeErr != nil {
		return "", closeErr
	}
	sum := sha256.Sum256(data)
	return fmt.Sprintf("%x", sum[:10]), nil
}

func serve(ctx context.Context, listener net.Listener, cert tls.Certificate, s *lab) error {
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 5 * time.Second,
		IdleTimeout: 12 * time.Second, WriteTimeout: 8 * time.Second, MaxHeaderBytes: 8192,
		ErrorLog: log.New(io.Discard, "", 0),
		TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{cert},
			NextProtos: []string{"http/1.1"}},
	}
	done := make(chan struct{})
	defer close(done)
	go func() {
		select {
		case <-done:
		case <-ctx.Done():
			_ = srv.Close()
		}
	}()
	err := srv.Serve(tls.NewListener(listener, srv.TLSConfig))
	if err == http.ErrServerClosed {
		return nil
	}
	return err
}

func start(public string) error {
	cert, info, err := certificate(time.Now())
	if err != nil {
		return err
	}
	ln, err := net.Listen("tcp4", address)
	if err != nil {
		return err
	}
	defer ln.Close()
	fingerprint, err := publicFile(public, info)
	if err != nil {
		return err
	}
	s := newLab(address)
	interrupt, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(interrupt, 20*time.Minute)
	defer cancel()
	// Only the 120-second pairing code is shown in the foreground terminal.
	// The session bearer and TLS private keys never leave memory.
	fmt.Printf("MWB synthetic lab · %s/%s · https://%s · 20 min · Ctrl+C\n", runtime.GOOS, runtime.GOARCH, address)
	fmt.Printf("Public file fingerprint: %s\n", fingerprint)
	refresh := func() {
		if code := s.renew(); code != "" {
			fmt.Printf("Pair (120 s): %s\n", code)
		}
	}
	refresh()
	go func() {
		ticker := time.NewTicker(time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				refresh()
			}
		}
	}()
	return serve(ctx, ln, cert, s)
}

func main() {
	name := flag.String("public", "mwb-pair-"+randomHex(4)+".json", "new public JSON path (never overwritten)")
	flag.Parse()
	if flag.NArg() != 0 {
		flag.Usage()
		os.Exit(2)
	}
	fmt.Println("Public file:", *name)
	if err := start(*name); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
