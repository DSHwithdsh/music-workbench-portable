package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// Independent reference: Python wave module, int16 stereo, 44100 Hz.
const sha40 = "181cbd13fd9b81a812549fd49105952664c51432681294fda18a1590c6fdaed1"
const sha180 = "a455807ccf8c5cac5ab6a45b218b38bdd2b15c39406afaa460945635c69d4c24"
const key = "mock-request-000001"

func TestSynthetic(t *testing.T) {
	for secs, expected := range map[int]string{40: sha40, 180: sha180} {
		w := newWave(secs)
		if w.digest() != expected {
			t.Fatal("wave mismatch", secs)
		}
		buf := make([]byte, 180)
		if n, err := w.ReadAt(buf, w.size-7); n != 7 || err != io.EOF {
			t.Fatal("tail overrun")
		}
		ref := make([]byte, 180)
		_, _ = w.ReadAt(ref, 0)
		for _, start := range []int64{0, 1, 23, 40, 43, 44, 45, 56, 110} {
			if n, e := w.ReadAt(buf[:70], start); e != nil || n != 70 || !bytes.Equal(buf[:n], ref[start:start+70]) {
				t.Fatal("bad seek", start)
			}
		}
	}
}

func TestPublicLink(t *testing.T) {
	leaf, info, err := certificate(time.Now())
	if err != nil {
		t.Fatal(err)
	}
	f := filepath.Join(t.TempDir(), "pin.json")
	digest, err := publicFile(f, info)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = publicFile(f, info); err == nil {
		t.Fatal("reused file")
	}
	b, err := os.ReadFile(f)
	h := sha256.Sum256(b)
	if err != nil || strings.Contains(string(b), "PRIVATE") || digest != hex.EncodeToString(h[:10]) {
		t.Fatal("bad public file")
	}
	c, err := x509.ParseCertificate(leaf.Certificate[0])
	if err != nil {
		t.Fatal(err)
	}
	spki := sha256.Sum256(c.RawSubjectPublicKeyInfo)
	if info.Pin != base64.StdEncoding.EncodeToString(spki[:]) {
		t.Fatal("leaf pin")
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM([]byte(info.CA)) {
		t.Fatal("bad root")
	}
	if _, e := c.Verify(x509.VerifyOptions{DNSName: "127.0.0.1", Roots: pool}); e != nil {
		t.Fatal(e)
	}
	if _, e := c.Verify(x509.VerifyOptions{DNSName: "localhost", Roots: pool}); e == nil {
		t.Fatal("unexpected name")
	}
}

func TestPairing(t *testing.T) {
	svc := newLab(address)
	now := time.Unix(123, 0)
	svc.now = func() time.Time { return now }
	stale := svc.renew()
	now = now.Add(codeLifetime)
	if svc.pair(stale) != "" {
		t.Fatal("expired code accepted")
	}
	pin := svc.renew()
	for i := 0; i < maxAttempts; i++ {
		if svc.pair("invalid") != "" {
			t.Fatal("invalid code")
		}
	}
	if svc.pair(pin) != "" {
		t.Fatal("throttle")
	}
	now = now.Add(codeLifetime)
	pin = svc.renew()
	var group sync.WaitGroup
	accepted := make(chan string, 20)
	for i := 0; i < 20; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
			if token := svc.pair(pin); token != "" {
				accepted <- token
			}
		}()
	}
	group.Wait()
	if len(accepted) != 1 || svc.renew() != "" || !svc.authorized("Bearer "+<-accepted) {
		t.Fatal("pair once")
	}
}

func request(svc *lab, path, body string, fields ...string) *httptest.ResponseRecorder {
	method := "GET"
	if body != "" {
		method = "POST"
	}
	if body == "-" {
		body = ""
	}
	r := httptest.NewRequest(method, "https://"+svc.host+prefix+path, strings.NewReader(body))
	r.URL.Scheme = ""
	r.URL.Host = ""
	r.Header.Set("Content-Type", "application/json")
	for i := 0; i < len(fields); i += 2 {
		if fields[i] == "Host" {
			r.Host = fields[i+1]
		} else {
			r.Header.Add(fields[i], fields[i+1])
		}
	}
	w := httptest.NewRecorder()
	svc.ServeHTTP(w, r)
	return w
}

func TestEndpointChecks(t *testing.T) {
	s := newLab(address)
	if request(s, "health", "").Code != 200 || request(s, "health", "", "Origin", "https://example.invalid").Code != 403 ||
		request(s, "health", "", "Host", "bad.invalid").Code != 403 || request(s, "health?v=a", "").Code != 403 ||
		request(s, "tasks", "{}").Code != 401 {
		t.Fatal("origin or auth")
	}
	code := s.renew()
	pairing := fmt.Sprintf(`{"pairing_code":%q}`, code)
	if request(s, "pair", pairing).Code != 200 || request(s, "pair", pairing).Code != 401 {
		t.Fatal("pairing")
	}
	header := "Bearer " + s.token
	for _, input := range []string{"{}", `{"url":"https://example.invalid"}`, strings.Repeat("x", 1100), `{"task_type":"synthetic","duration_sec":401,"format":"wav"}`, `{} {}`} {
		if request(s, "tasks", input, "Authorization", header, "Idempotency-Key", key).Code != 400 {
			t.Fatal("invalid input")
		}
	}
	if w := request(s, "tasks", "{}", "Authorization", header, "Authorization", header); w.Code != 401 {
		t.Fatal("multiple credentials")
	}
	if len(s.jobs) != 0 {
		t.Fatal("unexpected job")
	}
}

func TestIdempotentSubmit(t *testing.T) {
	s := newLab(address)
	var group sync.WaitGroup
	created := make(chan int, 10)
	for i := 0; i < 10; i++ {
		group.Add(1)
		go func() { defer group.Done(); _, status := s.create(key, 40); created <- status }()
	}
	group.Wait()
	close(created)
	count := 0
	for status := range created {
		if status == 201 {
			count++
		} else if status != 200 {
			t.Fatal("submit status")
		}
	}
	if count != 1 || len(s.jobs) != 1 {
		t.Fatal("duplicate")
	}
	if _, status := s.create(key, 180); status != 409 {
		t.Fatal("changed key data")
	}
	if _, status := s.create(key+"b", 40); status != 409 {
		t.Fatal("unbounded queue")
	}
	id := s.keys[key]
	if item, code := s.control(id, "cancel", ackBody{}); code != 200 || item.State != "canceled" {
		t.Fatal("cancel")
	}
	if _, code := s.control(id, "resume", ackBody{}); code != 409 {
		t.Fatal("resume canceled")
	}
	if _, code := s.create(key+"b", 40); code != 201 {
		t.Fatal("next job")
	}
}

func waitReady(t *testing.T, s *lab, id string) task {
	deadline := time.Now().Add(12 * time.Second)
	for time.Now().Before(deadline) {
		a, code := s.control(id, "status", ackBody{})
		if code != 200 {
			t.Fatal("missing job")
		}
		if a.State == ready {
			return a
		}
		time.Sleep(time.Millisecond * 5)
	}
	t.Fatal("timed out waiting for preparation")
	return task{}
}

func TestRangeLimits(t *testing.T) {
	s := newLab(address)
	auth := "Bearer " + s.pair(s.renew())
	created, _ := s.create(key, 40)
	item := waitReady(t, s, created.ID)
	path := "tasks/" + item.ID + "/artifact/download"
	get := func(r, tag string) int {
		return request(s, path, "", "Authorization", auth, "Range", r, "If-Match", tag).Code
	}
	etag := `"` + item.SHA + `"`
	if get("bytes=0-7", "wrong") != 412 {
		t.Fatal("wrong entity")
	}
	for _, spec := range []string{"", "bytes=0-", "bytes=-2", "bytes=1-3", "bytes=0-262144", "bytes=5-1", "bytes=0-1,2-4", "bytes=abc-2"} {
		if get(spec, etag) != 416 {
			t.Fatal("range accepted:", spec)
		}
	}
	if _, code := s.control(item.ID, "artifact/ack", ackBody{item.Size, item.SHA}); code != 409 {
		t.Fatal("premature ack")
	}
	if get("bytes=0-11", etag) != 206 {
		t.Fatal("first range")
	}
	if _, code := s.control(item.ID, "pause", ackBody{}); code != 200 || get("bytes=12-15", etag) != 409 {
		t.Fatal("pause")
	}
	if _, code := s.control(item.ID, "resume", ackBody{}); code != 200 || get("bytes=12-15", etag) != 206 {
		t.Fatal("resume")
	}
	if _, code := s.control(item.ID, "cancel", ackBody{}); code != 200 || get("bytes=16-17", etag) != 409 {
		t.Fatal("cancel")
	}
}

func TestHTTPS(t *testing.T) {
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	cert, public, err := certificate(time.Now())
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	s := newLab(ln.Addr().String())
	joined := make(chan error, 1)
	go func() { joined <- serve(ctx, ln, cert, s) }()
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM([]byte(public.CA))
	cli := &http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: pool, MinVersion: tls.VersionTLS12}}, Timeout: 5 * time.Second}
	defer cli.CloseIdleConnections()
	bearer := ""
	call := func(path, body string, status int, headers ...string) []byte {
		method := "GET"
		if body != "" {
			method = "POST"
		}
		if body == "-" {
			body = ""
		}
		r, err := http.NewRequest(method, "https://"+s.host+prefix+path, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		if bearer != "" {
			r.Header.Set("Authorization", "Bearer "+bearer)
		}
		r.Header.Set("Content-Type", "application/json")
		for i := 0; i < len(headers); i += 2 {
			r.Header.Set(headers[i], headers[i+1])
		}
		resp, err := cli.Do(r)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		b, err := io.ReadAll(resp.Body)
		if err != nil || resp.StatusCode != status {
			t.Fatal(path, resp.StatusCode, status, err)
		}
		if status == 206 && resp.Header.Get("Content-Range") == "" {
			t.Fatal("missing Content-Range")
		}
		return b
	}
	call("health", "", 200)
	var pair struct{ Token string }
	if json.Unmarshal(call("pair", fmt.Sprintf(`{"pairing_code":%q}`, s.renew()), 200), &pair) != nil || len(pair.Token) != 64 {
		t.Fatal("pair")
	}
	bearer = pair.Token
	for i, secs := range []int{40, 180} {
		idkey := fmt.Sprintf("%s-%d", key, i)
		payload := fmt.Sprintf(`{"task_type":"synthetic","duration_sec":%d,"format":"wav"}`, secs)
		var response task
		if json.Unmarshal(call("tasks", payload, 201, "Idempotency-Key", idkey), &response) != nil {
			t.Fatal("reply")
		}
		call("tasks", payload, 200, "Idempotency-Key", idkey)
		item := waitReady(t, s, response.ID)
		base := "tasks/" + item.ID
		end := base + "/artifact/"
		sum := sha256.New()
		for off := int64(0); off < item.Size; off += blockSize {
			if off == blockSize {
				call(base+"/pause", "-", 200)
				call(base+"/resume", "-", 200)
			}
			last := min(off+blockSize, item.Size) - 1
			b := call(end+"download", "", 206, "Range", fmt.Sprintf("bytes=%d-%d", off, last), "If-Match", `"`+item.SHA+`"`)
			if len(b) != int(last-off+1) {
				t.Fatal("short range")
			}
			sum.Write(b)
		}
		if hex.EncodeToString(sum.Sum(nil)) != item.SHA {
			t.Fatal("bad digest")
		}
		ack, _ := json.Marshal(ackBody{item.Size, item.SHA})
		bad, _ := json.Marshal(ackBody{item.Size - 1, item.SHA})
		call(end+"ack", string(bad), 409)
		call(end+"ack", string(ack), 200)
		call(end+"ack", string(ack), 200)
		call(end+"download", "", 409)
	}
	cancel()
	if err := <-joined; err != nil {
		t.Fatal(err)
	}
}
