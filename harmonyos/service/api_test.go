package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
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

func tone(n int) []byte {
	b := make([]byte, 44+4*n)
	copy(b, "RIFF")
	copy(b[8:], "WAVEfmt ")
	le.PutUint32(b[4:], uint32(len(b)-8))
	le.PutUint32(b[16:], 16)
	le.PutUint16(b[20:], 1)
	le.PutUint16(b[22:], 2)
	le.PutUint32(b[24:], 44100)
	le.PutUint32(b[28:], 176400)
	le.PutUint16(b[32:], 4)
	le.PutUint16(b[34:], 16)
	copy(b[36:], "data")
	le.PutUint32(b[40:], uint32(4*n))
	for i := 44; i < len(b); i += 4 {
		le.PutUint16(b[i:], uint16(i%107))
		le.PutUint16(b[i+2:], uint16(i%241))
	}
	return b
}

func save(t *testing.T, path string, b []byte) {
	t.Helper()
	if e := os.WriteFile(path, b, 0600); e != nil {
		t.Fatal(e)
	}
}
func fixture(t *testing.T) (*library, string, []byte) {
	t.Helper()
	dir := t.TempDir()
	name := "晚风 #1 & %.wav"
	src := tone(80000)
	save(t, filepath.Join(dir, name), src)
	save(t, filepath.Join(dir, "另一份.wav"), tone(1000))
	events := filepath.Join(dir, "queue.txt")
	save(t, events, []byte("AMDL_PROGRESS::{\"percent\":97}\n"+`AMDL_ARTIFACT::{"version":1,"path":"晚风 #1 & %.wav","track":{"id":"1234","attributes":{"name":"晚风","artistName":"合成音源","albumName":"夜景","trackNumber":2},"relationships":{"artists":{"data":[{"id":"44"}]}}},"album":{"id":"66"},"playlist":{"id":"pl.abcd"},"cover":"unpublished","lyrics":"private"}`))
	lib, e := loadLibrary(config{folder: dir, artifacts: events})
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(func() { lib.root.Close() })
	return lib, filepath.Join(dir, name), src
}
func TestManifestDurationRoundTrip(t *testing.T) {
	root := t.TempDir()
	data := tone(44100)
	save(t, filepath.Join(root, "song.wav"), data)
	input := filepath.Join(root, "input.json")
	record := fmt.Sprintf(`{"version":1,"items":[{"path":"song.wav","sha256":"%x","durationMs":192000,"allowExport":true}]}`, sha256.Sum256(data))
	save(t, input, []byte(record))
	lib, err := loadLibrary(config{folder: root, manifest: input})
	if err != nil {
		t.Fatal(err)
	}
	defer lib.root.Close()
	// Byte integrity does not establish song length. Keep the expected
	// duration so the client can detect the one-second file.
	for _, remote := range []bool{false, true} {
		out := filepath.Join(root, fmt.Sprintf("output-%t.json", remote))
		if err := lib.writeCatalog(out, remote); err != nil {
			t.Fatal(err)
		}
		content, err := os.ReadFile(out)
		var result manifest
		if err != nil || json.Unmarshal(content, &result) != nil || len(result.Items) != 1 ||
			result.Items[0].DurationMS != 192000 || (result.Items[0].Object != "") != remote {
			t.Fatalf("missing reference duration, remote=%t", remote)
		}
	}
}

func TestExpectedTrackDuration(t *testing.T) {
	lib, song, _ := fixture(t)
	root := filepath.Dir(song)
	events := filepath.Join(root, "event-duration.jsonl")
	// An old event has no independent reference length. Do not synthesize
	// one from the file a client will be asked to verify.
	before, err := json.Marshal(lib.search(requestFilter{}))
	if err != nil || bytes.Contains(before, []byte("durationMs")) {
		t.Fatal("duration should be optional")
	}
	for _, bad := range []string{"-1", "2.5", "9007199254740992"} {
		if lib.importCollection(strings.NewReader(`{"albumData":{"id":"66","type":"albums"},"tracks":[{"id":"1234","attributes":{"durationInMillis":`+bad+`}}]}`)) == nil {
			t.Fatal("invalid length accepted")
		}
	}
	record := `AMDL_ARTIFACT::{"version":1,"path":"晚风 #1 & %.wav","track":{"id":"1234","attributes":{"durationInMillis":192000}}}`
	save(t, events, []byte(record))
	withLength, err := loadLibrary(config{folder: root, artifacts: events})
	if err != nil {
		t.Fatal(err)
	}
	defer withLength.root.Close()
	for _, source := range []*library{lib, withLength} {
		value := 30000
		if source == lib {
			value = 192000
		} else if source.tracks[0].DurationMS != 192000 {
			t.Fatal("event lost reference duration")
		}
		album := fmt.Sprintf(`{"albumData":{"id":"66","type":"albums"},"tracks":[{"trackData":{"id":"1234","attributes":{"durationInMillis":%d}}}]}`, value)
		if err := source.importCollection(strings.NewReader(album)); err != nil {
			t.Fatal(err)
		}
		after, err := json.Marshal(source.search(requestFilter{}))
		if err != nil || !bytes.Contains(after, []byte(`"durationMs":192000`)) {
			t.Fatal("missing or shortened reference duration")
		}
	}
}

func TestAMDLArtifactV1(t *testing.T) {
	lib, _, _ := fixture(t)
	if len(lib.tracks) != 1 {
		t.Fatal("unrelated file published")
	}
	for _, q := range []requestFilter{{Term: "合成 晚风"}, {Term: "夜景", Kind: "album"}, {Term: "合成音源", Kind: "artist"}, {References: []ref{{"artist", "cn", "44"}}}, {References: []ref{{"album", "cn", "66"}}}, {References: []ref{{"playlist", "us", "pl.abcd"}}}, {References: []ref{{"song", "cn", "1234"}, {"song", "cn", "1234"}}}} {
		p := lib.search(q)
		if !q.valid() || p.Total != 1 || p.Items[0].Rate != 44100 || p.Items[0].Bits != 16 || p.Items[0].Track != 2 || p.Unmatched > 0 {
			t.Fatal("metadata")
		}
		data, _ := json.Marshal(p)
		for _, hidden := range []string{"unpublished", "private", ".wav", "path"} {
			if bytes.Contains(data, []byte(hidden)) {
				t.Fatal("non-public field leaked")
			}
		}
	}
	if p := lib.search(requestFilter{References: []ref{{"song", "cn", "111"}}}); p.Total > 0 || p.Unmatched != 1 {
		t.Fatal("unexpected match")
	}
	for _, q := range []requestFilter{{Kind: "run"}, {Offset: -1}, {Format: "exe"}, {References: []ref{{"song", "cn", "xxx"}}}, {References: []ref{{"artist", "cn", "1"}}, Term: "x"}} {
		if q.valid() {
			t.Fatal("invalid filter accepted")
		}
	}
}

func TestAllowlist(t *testing.T) {
	tmp := t.TempDir()
	d := filepath.Join(tmp, "shared")
	if e := os.Mkdir(d, 0700); e != nil {
		t.Fatal(e)
	}
	save(t, filepath.Join(tmp, "other.wav"), tone(1000))
	if err := os.Symlink(filepath.Join(tmp, "other.wav"), filepath.Join(d, "link.wav")); err != nil {
		t.Fatal(err)
	}
	save(t, filepath.Join(d, ".private.wav"), tone(1000))
	save(t, filepath.Join(d, "visible.wav"), tone(1000))
	lib, err := loadLibrary(config{folder: d})
	if err != nil {
		t.Fatal(err)
	}
	defer lib.root.Close()
	if len(lib.tracks) != 1 {
		t.Fatal("unexpected share")
	}
	for _, n := range []string{"../other.wav", "link.wav", ".private.wav", "sub/../../other.wav", "tag-backups/t.wav", "/etc/no-file.wav"} {
		if lib.local(n, metadata{}) == nil {
			t.Fatal("path outside selection")
		}
	}
	if e := lib.load(strings.NewReader(`{"version":1,"items":[{"path":"visible.wav","allowExport":false}]}`)); e != nil || len(lib.tracks) != 1 {
		t.Fatal("export opt-out ignored")
	}
	for _, h := range []string{"0.0.0.0", "::", "example.org", "127.0.0.1:8", "8.8.8.8"} {
		if validHost(h) {
			t.Fatal("invalid host")
		}
	}
	for _, h := range []string{"127.0.0.1", "192.168.0.10", "10.1.2.3"} {
		if !validHost(h) {
			t.Fatal("expected private host")
		}
	}
}
func TestSession(t *testing.T) {
	s := newService(context.Background(), "unused", &library{})
	now := time.Now()
	s.now = func() time.Time { return now }
	code := s.renew()
	now = now.Add(121 * time.Second)
	if s.pair(code) != "" {
		t.Fatal("expired")
	}
	code = s.renew()
	for i := 0; i < 5; i++ {
		s.pair("not-a-pin")
	}
	if s.pair(code) != "" {
		t.Fatal("attempt limit")
	}
	now = now.Add(121 * time.Second)
	code = s.renew()
	tok := s.pair(code)
	if tok == "" || s.pair(code) != "" || s.authorize("Bearer "+tok) == "" {
		t.Fatal("pair")
	}
	now = now.Add(121 * time.Minute)
	if s.authorize("Bearer "+tok) != "" {
		t.Fatal("expired token")
	}
}

func waitReady(t *testing.T, s *service, owner, id string) task {
	t.Helper()
	for i := 0; i < 400; i++ {
		current, code := s.command(owner, id, "progress", receipt{})
		if code != 200 {
			t.Fatal(code)
		}
		if current.State != "preparing" {
			return current
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("preparation timeout")
	return task{}
}

func TestSimultaneousSubmitAndSourceSwap(t *testing.T) {
	lib, path, src := fixture(t)
	s := newService(context.Background(), "local", lib)
	owner := s.pair(s.renew())
	second := s.pair(s.renew())
	keys := make(chan string, 32)
	var wg sync.WaitGroup
	for i := 0; i < 32; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			j, status := s.create(owner, "fixed", lib.tracks[0].Key)
			if status != 200 && status != 201 {
				t.Error(status)
			}
			keys <- j.ID
		}()
	}
	wg.Wait()
	close(keys)
	id := <-keys
	for k := range keys {
		if k != id {
			t.Fatal("duplicate task")
		}
	}
	if j := waitReady(t, s, owner, id); j.State != "ready" {
		t.Fatal(j.State)
	}
	if _, code := s.command(second, id, "cancel", receipt{}); code != 404 {
		t.Fatal("other session")
	}
	if e := os.Rename(path, path+"-original"); e != nil {
		t.Fatal(e)
	}
	save(t, path, src)
	j, _ := s.create(owner, "changed", lib.tracks[0].Key)
	current := waitReady(t, s, owner, j.ID)
	if current.State != "failed" || current.Problem != "source_changed" {
		t.Fatal("replaced source accepted")
	}
	if e := os.Rename(path+"-original", path); e != nil {
		t.Fatal(e)
	}
	if _, status := s.command(owner, j.ID, "retry", receipt{}); status != 200 || waitReady(t, s, owner, j.ID).State != "ready" {
		t.Fatal("retry")
	}
	if c, status := s.command(owner, j.ID, "cancel", receipt{}); status != 200 || c.State != "canceled" {
		t.Fatal("cancel")
	}
	if _, status := s.command(owner, j.ID, "resume", receipt{}); status != 409 {
		t.Fatal("canceled")
	}
}

type endpoint struct {
	t                *testing.T
	s                *service
	pin, owner, base string
	client           *http.Client
}

func startTest(t *testing.T, lib *library) endpoint {
	t.Helper()
	return testServer(t, lib, false)
}

func testServer(t *testing.T, lib *library, desktop bool) endpoint {
	t.Helper()
	cert, pub, e := certificate(time.Now(), "127.0.0.1")
	if e != nil {
		t.Fatal(e)
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM([]byte(pub.CA)) {
		t.Fatal("CA")
	}
	if err := cert.Leaf.VerifyHostname("127.0.0.1"); err != nil {
		t.Fatal(err)
	}
	ln, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	ctx, stop := context.WithCancel(context.Background())
	s := newService(ctx, ln.Addr().String(), lib)
	if desktop {
		s.desktop, s.stop, s.waitUntil = true, stop, s.now().Add(10*time.Minute)
	}
	pin := s.renew()
	done := make(chan error, 1)
	go func() { done <- serve(ctx, ln, cert, s) }()
	c := &http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: pool}}, Timeout: 8 * time.Second}
	t.Cleanup(func() {
		c.CloseIdleConnections()
		stop()
		if e := <-done; e != nil {
			t.Error(e)
		}
	})
	return endpoint{t, s, pin, "", "https://" + ln.Addr().String() + prefix, c}
}
func (ep *endpoint) request(method, path, data string, headers map[string]string, want int) []byte {
	ep.t.Helper()
	r, e := http.NewRequest(method, ep.base+path, strings.NewReader(data))
	if e != nil {
		ep.t.Fatal(e)
	}
	if data != "" {
		r.Header.Set("Content-Type", "application/json")
	}
	if ep.owner != "" {
		r.Header.Set("Authorization", "Bearer "+ep.owner)
	}
	for k, v := range headers {
		r.Header.Set(k, v)
	}
	resp, e := ep.client.Do(r)
	if e != nil {
		ep.t.Fatal(e)
	}
	defer resp.Body.Close()
	b, e := io.ReadAll(resp.Body)
	if resp.StatusCode != want || e != nil {
		ep.t.Fatalf("want %d got %d on %s", want, resp.StatusCode, path)
	}
	return b
}
func (ep *endpoint) login() {
	var auth struct {
		Token string `json:"token"`
	}
	b := ep.request("POST", "pair", fmt.Sprintf(`{"pairing_code":%q}`, ep.pin), nil, 200)
	if json.Unmarshal(b, &auth) != nil || auth.Token == "" {
		ep.t.Fatal("missing session")
	}
	ep.owner = auth.Token
}
func TestHTTPSFlow(t *testing.T) {
	lib, _, src := fixture(t)
	ep := startTest(t, lib)
	ep.request("GET", "health", "", nil, 200)
	ep.request("GET", "health", "", map[string]string{"Origin": "null"}, 403)
	ep.request("GET", "capabilities", "", nil, 401)
	ep.login()
	ep.request("GET", "capabilities", "", nil, 200)
	ep.request("POST", "search", `{"term":"晚风"}`, nil, 200)
	ep.request("POST", "search", `{"path":"/not-public"}`, nil, 400)
	ep.request("POST", "tasks", `{"url":"https://example.invalid/"}`, nil, 400)
	ep.request("POST", "availability", `{"links":[]}`, nil, 400)
	fields := ep.request("POST", "availability", `{"links":[{"kind":"song","country":"cn","id":"1234"},{"kind":"album","country":"us","id":"444"}]}`, nil, 200)
	if string(bytes.TrimSpace(fields)) != `{"counts":[1,0]}` {
		t.Fatal("availability")
	}
	var rows page
	meta := ep.request("POST", "metadata", `{"links":[{"kind":"song","country":"cn","id":"1234"}]}`, nil, 200)
	if json.Unmarshal(meta, &rows) != nil || len(rows.Items) != 1 {
		t.Fatal("metadata")
	}
	req := fmt.Sprintf(`{"asset_id":%q}`, rows.Items[0].Key)
	key := map[string]string{"Idempotency-Key": randomHex(16)}
	var result task
	data := ep.request("POST", "tasks", req, key, 201)
	ep.request("POST", "tasks", req, key, 200)
	if json.Unmarshal(data, &result) != nil {
		t.Fatal("task")
	}
	result = waitReady(t, ep.s, ep.owner, result.ID)
	path := "tasks/" + result.ID + "/"
	ep.request("GET", path+"progress", "", nil, 200)
	headers := map[string]string{"If-Match": "\"" + result.SHA + "\"", "Range": "bytes=0-4095"}
	ep.request("GET", path+"artifacts", "", nil, 412)
	ep.request("POST", path+"pause", "", nil, 200)
	ep.request("GET", path+"artifacts", "", headers, 409)
	ep.request("POST", path+"resume", "", nil, 200)
	proof := fmt.Sprintf(`{"received_bytes":%d,"verified_sha256":%q}`, len(src), result.SHA)
	ep.request("POST", path+"verify", proof, nil, 409)
	headers["Range"] = "bytes=200-600"
	ep.request("GET", path+"artifacts", "", headers, 416)
	for p := 0; p < len(src); p += chunk {
		last := min(len(src), p+chunk) - 1
		headers["Range"] = fmt.Sprintf("bytes=%d-%d", p, last)
		if !bytes.Equal(ep.request("GET", path+"artifacts", "", headers, 206), src[p:last+1]) {
			t.Fatal("bytes")
		}
	}
	if fmt.Sprintf("%x", sha256.Sum256(src)) != result.SHA {
		t.Fatal("digest")
	}
	ep.request("POST", path+"verify", "{}", nil, 409)
	ep.request("POST", path+"verify", proof, nil, 200)
	ep.request("POST", path+"verify", proof, nil, 200)
	ep.request("POST", "disconnect", "", nil, 200)
	ep.request("GET", "capabilities", "", nil, 401)
}
func TestRemoteRightsAndRanges(t *testing.T) {
	src := tone(500)
	redirect := false
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer temporary" {
			w.WriteHeader(403)
			return
		}
		if r.URL.Path != "/rights/合成 #1.wav" {
			w.WriteHeader(404)
			return
		}
		if redirect {
			w.Header().Set("Location", "/other")
			w.WriteHeader(302)
			return
		}
		http.ServeContent(w, r, "music.wav", time.Time{}, bytes.NewReader(src))
	}))
	defer srv.Close()
	orig, e := newOrigin(srv.URL+"/rights/", "")
	if e != nil {
		t.Fatal(e)
	}
	orig.client.Transport = srv.Client().Transport
	lib := &library{index: map[string]*asset{}, upstream: orig}
	row := fmt.Sprintf(`{"version":1,"items":[{"object":"合成 1.wav","allowExport":true,"title":"测试","format":"WAV","bytes":%d,"sha256":"%x"}]}`, len(src), sha256.Sum256(src))
	if e := lib.load(strings.NewReader(row)); e != nil {
		t.Fatal(e)
	}
	a := lib.tracks[0]
	if _, code := orig.get(context.Background(), a, 0, 100); code != 403 {
		t.Fatal("missing origin permission")
	}
	orig.token = "temporary"
	if _, code := orig.get(context.Background(), a, 0, 100); code != 404 {
		t.Fatal("missing source")
	}
	a.remote = "合成 #1.wav"
	data, code := orig.get(context.Background(), a, 0, 100)
	if code != 200 || !bytes.Equal(data, src[:101]) {
		t.Fatal("authorized transfer", code)
	}
	redirect = true
	if _, code := orig.get(context.Background(), a, 0, 100); code != 502 {
		t.Fatal("redirect")
	}
}

func TestRetrySharesQueueLimit(t *testing.T) {
	item := &asset{remote: "test", digest: strings.Repeat("b", 64)}
	item.Size = 100
	lib := &library{index: map[string]*asset{"one": item}}
	s := newService(context.Background(), "", lib)
	user := s.pair(s.renew())
	failed, status := s.create(user, "original", "one")
	if status != 201 {
		t.Fatal(status)
	}
	s.jobs[failed.ID].State = "failed"
	var next task
	for i := 0; i < 4; i++ {
		next, status = s.create(user, fmt.Sprint("item", i), "one")
		if status != 201 {
			t.Fatal(status)
		}
	}
	if _, code := s.command(user, failed.ID, "retry", receipt{}); code != 429 {
		t.Fatal(code)
	}
	if again, code := s.create(user, "original", "one"); code != 200 || again.ID != failed.ID {
		t.Fatal("lost idempotent retry")
	}
	if _, code := s.command(user, next.ID, "cancel", receipt{}); code != 200 {
		t.Fatal(code)
	}
	if state, code := s.command(user, failed.ID, "retry", receipt{}); code != 200 || state.State != "ready" {
		t.Fatal(code, state.State)
	}
	if _, code := s.create(user, "another", "one"); code != 429 {
		t.Fatal(code)
	}
	second := s.pair(s.renew())
	if _, code := s.create(second, "another", "one"); code != 201 {
		t.Fatal(code)
	}
}
