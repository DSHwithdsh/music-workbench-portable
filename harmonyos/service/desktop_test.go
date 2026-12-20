package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestDesktopSession(t *testing.T) {
	lib, _, _ := fixture(t)
	ep := testServer(t, lib, true)
	var info struct {
		Desktop bool `json:"desktop_session"`
	}
	if err := json.Unmarshal(ep.request("GET", "health", "", nil, 200), &info); err != nil || !info.Desktop {
		t.Fatal("expected desktop mode")
	}
	ep.request("POST", "disconnect", "", nil, 401)
	ep.login()
	if ep.s.renew() != "" {
		t.Fatal("paired service offered a second pairing")
	}
	ep.request("POST", "pair", fmt.Sprintf(`{"pairing_code":%q}`, ep.pin), nil, 401)
	ep.request("GET", "capabilities", "", nil, 200)
	ep.request("POST", "disconnect", "", nil, 200)
	select {
	case <-ep.s.ctx.Done():
	case <-time.After(time.Second):
		t.Fatal("service outlived owner")
	}
	if ep.s.authorize("Bearer "+ep.owner) != "" {
		t.Fatal("logout did not invalidate the token")
	}
}

func TestDesktopTimeout(t *testing.T) {
	if _, err := loadLibrary(config{desktop: true, host: "10.0.0.5"}); err == nil || !strings.Contains(err.Error(), "127.0.0.1") {
		t.Fatal("desktop must not listen on a network interface")
	}
	for _, paired := range []bool{false, true} {
		ctx, cancel := context.WithCancel(context.Background())
		now := time.Unix(1000, 0)
		s := newService(ctx, "127.0.0.1:17890", &library{})
		s.desktop, s.stop, s.waitUntil = true, cancel, now.Add(10*time.Minute)
		s.now = func() time.Time { return now }
		pin := s.renew()
		now = now.Add(9*time.Minute + 59*time.Second)
		if s.pair(pin) != "" {
			t.Fatal("old code accepted")
		}
		pin = s.renew()
		if pin == "" {
			t.Fatal("missing pairing code")
		}
		if paired && s.pair(pin) == "" {
			t.Fatal("valid code rejected")
		}
		now = now.Add(time.Second)
		if s.pair(pin) != "" || s.renew() != "" {
			t.Fatal("pairing window exceeded")
		}
		if paired {
			if ctx.Err() != nil {
				t.Fatal("stopped while paired")
			}
			now = now.Add(2 * time.Hour)
			if s.renew() != "" {
				t.Fatal("expired session reopened")
			}
		}
		stopped := ctx.Err() != nil
		cancel()
		if !stopped {
			t.Fatal("timer did not stop service")
		}
	}
}

func TestPublicText(t *testing.T) {
	if _, err := loadLibrary(config{linkText: true}); err == nil || !strings.Contains(err.Error(), "本机模式") {
		t.Fatal("text pairing allowed for a network service")
	}
	_, pub, err := certificate(time.Now(), "127.0.0.1")
	if err != nil {
		t.Fatal(err)
	}
	text, fingerprint, err := publicText(pub)
	if err != nil || !strings.HasPrefix(text, "MWB2.") || len(text) > 8192 {
		t.Fatal("bad public text")
	}
	data, err := base64.StdEncoding.DecodeString(strings.TrimPrefix(text, "MWB2."))
	if err != nil {
		t.Fatal("bad public encoding")
	}
	name := filepath.Join(t.TempDir(), "connection.json")
	fileFingerprint, err := publicFile(name, pub)
	if err != nil || fingerprint != fileFingerprint {
		t.Fatal("fingerprint mismatch")
	}
	raw, err := os.ReadFile(name)
	if err != nil || !bytes.Equal(raw, data) || bytes.Contains(data, []byte("PRIVATE")) {
		t.Fatal("public text must contain only the public file")
	}
}

func TestRetireLink(t *testing.T) {
	name := filepath.Join(t.TempDir(), "connection.json")
	info := publicInfo{Protocol: 2, Host: "127.0.0.1"}
	if _, err := publicFile(name, info); err != nil {
		t.Fatal(err)
	}
	first, err := os.Lstat(name)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Rename(name, name+".old"); err != nil {
		t.Fatal(err)
	}
	if _, err = publicFile(name, info); err != nil {
		t.Fatal(err)
	}
	retireLink(name, first, info)
	second, err := os.Lstat(name)
	if err != nil {
		t.Fatal("replaced file removed")
	}
	retireLink(name, second, info)
	if _, err = os.Lstat(name); !os.IsNotExist(err) {
		t.Fatal("generated file remains")
	}
}

func TestDesktopOnline(t *testing.T) {
	for _, bad := range []string{"http://example.com/sample", "https://example.com/../x", "https://host/%2ftrack.json", "https://host/user/", "https://host/ok?key=1", "https://me@host/hi", "https://host/f#tag", "https://host/a/%252e%252e/a"} {
		if _, err := onlineBase(bad); err == nil {
			t.Fatal("invalid catalog location accepted")
		}
	}
	for _, c := range []config{
		{folder: t.TempDir(), catalogURL: "https://host/list.json"},
		{httpsOrigin: "https://host/", catalogURL: "https://host/list.json"},
		{artifacts: "a", catalogURL: "https://host/list.json"},
		{catalogURL: "https://host/list.json", manifest: "b"},
	} {
		if _, err := loadLibrary(c); err == nil || !strings.Contains(err.Error(), "混用") {
			t.Fatal("mixed sources")
		}
	}
	sample := tone(500)
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test-only" || r.Header.Get("Accept-Encoding") != "identity" {
			w.WriteHeader(401)
			return
		}
		switch r.URL.Path {
		case "/音乐/list.json":
			fmt.Fprintf(w, `{"version":1,"items":[{"object":"歌 #1.wav","allowExport":true,"title":"合成","format":"WAV","bytes":%d,"sha256":"%x","durationMs":192000}]}`, len(sample), sha256.Sum256(sample))
		case "/音乐/歌 #1.wav":
			http.ServeContent(w, r, "sample.wav", time.Time{}, bytes.NewReader(sample))
		case "/音乐/redirect":
			http.Redirect(w, r, "/音乐/list.json", 302)
		case "/音乐/confused":
			fmt.Fprint(w, `{"version":1,"items":[{"allowExport":true,"path":"secret.wav"}]}`)
		case "/音乐/huge":
			_, _ = w.Write(make([]byte, 2<<20+1))
		case "/音乐/compressed":
			w.Header().Set("Content-Encoding", "gzip")
			fmt.Fprint(w, `{"version":1,"items":[]}`)
		default:
			w.WriteHeader(403)
		}
	}))
	defer server.Close()
	prefix := server.URL + "/音乐/"
	base, err := onlineBase(prefix + "list.json")
	if err != nil {
		t.Fatal(err)
	}
	o, err := newOrigin(base, "test-only")
	if err != nil {
		t.Fatal(err)
	}
	o.client.Transport = server.Client().Transport
	lib := library{upstream: o, index: map[string]*asset{}}
	for _, bad := range []string{"redirect", "confused", "huge", "compressed", "denied"} {
		if lib.online(prefix+bad) == nil {
			t.Fatal("accepted invalid response", bad)
		}
	}
	if err = lib.online(prefix + "list.json"); err != nil {
		t.Fatal(err)
	}
	if err = lib.probeOrigin(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(lib.tracks) != 1 || lib.tracks[0].DurationMS != 192000 {
		t.Fatal("online metadata")
	}
	data, status := o.get(context.Background(), lib.tracks[0], 0, int64(len(sample)-1))
	if status != 200 || !bytes.Equal(data, sample) {
		t.Fatal("online track mismatch")
	}
}
