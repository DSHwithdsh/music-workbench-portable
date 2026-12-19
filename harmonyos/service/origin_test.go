package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestOriginCatalog(t *testing.T) {
	for _, name := range []string{"a/%2f.flac", "%5C.wav", "%2e%2e/a", ".secret.wav", "bad/../key", "a\x1bb", "\\other", "x/%250a"} {
		if safeObject(name) {
			t.Fatalf("accepted %q", name)
		}
	}
	if !safeObject("中文 /晨光 #1 & 100%.wav") {
		t.Fatal("literal percent")
	}
	root := t.TempDir()
	file := filepath.Join(root, "中文 #1 & 100%.wav")
	src := tone(2000)
	save(t, file, src)
	report := filepath.Join(root, "report.json")
	sum := fmt.Sprintf("%x", sha256.Sum256(src))
	save(t, report, []byte(fmt.Sprintf(`{"downloads":[{"status":"完成","url":"https://music.apple.com/us/album/301?i=999&x=omit","verified":[{"path":%q,"sha256":%q}]}]}`, file, sum)))
	lib, err := loadLibrary(config{folder: root, reports: []string{report}})
	if err != nil {
		t.Fatal(err)
	}
	defer lib.root.Close()
	dest := filepath.Join(root, "hosted.json")
	if err := lib.writeCatalog(dest, true); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(dest)
	if err != nil || bytes.Contains(data, []byte(root)) || bytes.Contains(data, []byte("omit")) {
		t.Fatal("private information")
	}
	remote := &library{index: map[string]*asset{}, upstream: &origin{}}
	if err := remote.load(bytes.NewReader(data)); err != nil {
		t.Fatal(err)
	}
	if len(remote.tracks) != 1 {
		t.Fatal("wrong number of files")
	}
	a := remote.tracks[0]
	if a.SongID != "999" || a.AlbumID != "301" || a.Format != "WAV" || a.Size != int64(len(src)) || a.digest != sum || a.remote != filepath.Base(file) || a.relative != "" {
		t.Fatal("bad hosted metadata")
	}
	if _, err := loadLibrary(config{folder: root, probeOrigin: true}); err == nil {
		t.Fatal("unconfigured probe")
	}
	if _, err := loadLibrary(config{folder: root, writeOrigin: dest}); err == nil {
		t.Fatal("never export a whole folder as a side effect")
	}
}

func TestOriginPreflight(t *testing.T) {
	var broken atomic.Bool
	broken.Store(true)
	var hits atomic.Int32
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if r.Header.Get("Range") != "bytes=0-0" || r.Header.Get("Authorization") != "Bearer unit" || r.Header.Get("Accept-Encoding") != "identity" {
			w.WriteHeader(400)
			return
		}
		switch r.URL.Path {
		case "/files/正常 #1 & 100%.wav":
			if broken.Load() {
				w.WriteHeader(503)
				return
			}
			w.Header().Set("Content-Range", "bytes 0-0/444")
			w.WriteHeader(206)
			w.Write([]byte{0x52})
		case "/files/private.wav":
			w.WriteHeader(403)
		case "/files/gone.wav":
			w.WriteHeader(410)
		default:
			w.WriteHeader(404)
		}
	}))
	defer srv.Close()
	src, err := newOrigin(srv.URL+"/files", "unit")
	if err != nil {
		t.Fatal(err)
	}
	src.client.Transport = srv.Client().Transport
	lib := &library{index: map[string]*asset{}, upstream: src}
	for i, name := range []string{"private.wav", "gone.wav", "missing.wav", "正常 #1 & 100%.wav"} {
		m := metadata{Title: "合成", Size: 444, Format: "WAV", SongID: fmt.Sprint(i + 1)}
		if e := lib.add(&asset{listing: listing{metadata: m}, remote: name, digest: strings.Repeat("7", 64)}); e != nil {
			t.Fatal(e)
		}
	}
	if hits.Load() != 0 {
		t.Fatal("no automatic upstream requests")
	}
	if err := lib.probeOrigin(context.Background()); err == nil || len(lib.tracks) != 4 || len(lib.index) != 4 || lib.ignored != 0 {
		t.Fatal("network failure became an empty or partial index")
	}
	broken.Store(false)
	if err := lib.probeOrigin(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(lib.tracks) != 1 || len(lib.index) != 1 || lib.unavailable != 3 || lib.ignored != 3 || lib.tracks[0].SongID != "4" || hits.Load() != 8 {
		t.Fatal("incorrect availability")
	}
	if got := lib.availability([]ref{{"song", "us", "1"}, {"song", "us", "4"}}); fmt.Sprint(got.Counts) != "[0 1]" {
		t.Fatal("incorrect search results")
	}
}

func TestOriginInterruptAndResume(t *testing.T) {
	audio := tone(2*chunk/4 + 128)
	var once atomic.Bool
	var starts atomic.Int32
	provider := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer unit" || r.URL.Path != "/audio/潮汐.wav" {
			w.WriteHeader(403)
			return
		}
		if strings.HasPrefix(r.Header.Get("Range"), "bytes=0-") {
			starts.Add(1)
		}
		if strings.HasPrefix(r.Header.Get("Range"), fmt.Sprintf("bytes=%d-", chunk)) && !once.Swap(true) {
			w.WriteHeader(503)
			return
		}
		http.ServeContent(w, r, "潮汐.wav", time.Time{}, bytes.NewReader(audio))
	}))
	defer provider.Close()
	o, e := newOrigin(provider.URL+"/audio", "unit")
	if e != nil {
		t.Fatal(e)
	}
	o.client.Transport = provider.Client().Transport
	lib := &library{index: map[string]*asset{}, upstream: o}
	sum := fmt.Sprintf("%x", sha256.Sum256(audio))
	a := &asset{listing: listing{metadata: metadata{Title: "潮汐", Size: int64(len(audio)), Format: "WAV"}}, remote: "潮汐.wav", digest: sum}
	if err := lib.add(a); err != nil {
		t.Fatal(err)
	}
	ep := startTest(t, lib)
	ep.login()
	data := ep.request("POST", "tasks", fmt.Sprintf(`{"asset_id":%q}`, a.Key), map[string]string{"Idempotency-Key": randomHex(16)}, 201)
	var task task
	if json.Unmarshal(data, &task) != nil || task.SHA != sum || task.State != "ready" {
		t.Fatal("create")
	}
	prefix := "tasks/" + task.ID + "/"
	var all []byte
	for off := 0; off < len(audio); off += chunk {
		rangeHeader := fmt.Sprintf("bytes=%d-%d", off, min(len(audio), off+chunk)-1)
		headers := map[string]string{"If-Match": `"` + sum + `"`, "Range": rangeHeader}
		if off == chunk {
			ep.request("GET", prefix+"artifacts", "", headers, 502)
			result := ep.request("GET", prefix+"progress", "", nil, 200)
			if json.Unmarshal(result, &task) != nil || task.State != "failed" || task.Sent != chunk {
				t.Fatal("lost resume position")
			}
			ep.request("POST", prefix+"retry", "", nil, 200)
		}
		all = append(all, ep.request("GET", prefix+"artifacts", "", headers, 206)...)
	}
	if starts.Load() != 1 || !bytes.Equal(all, audio) {
		t.Fatal("wrong resume range")
	}
	ep.request("POST", prefix+"verify", fmt.Sprintf(`{"received_bytes":%d,"verified_sha256":%q}`, len(all), sum), nil, 200)
}
