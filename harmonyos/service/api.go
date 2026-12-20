package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
)

const prefix = "/api/v1/"
const serviceName = "musicworkbench-amdl"

var rangePattern = regexp.MustCompile("^bytes=([0-9]{1,11})-([0-9]{1,11})$")
var keyPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{16,64}$")

func reply(w http.ResponseWriter, code int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(data)
}
func problem(w http.ResponseWriter, code int) { reply(w, code, map[string]int{"error": code}) }
func decode(w http.ResponseWriter, r *http.Request, v any) bool {
	if len(r.Header.Values("Content-Type")) != 1 || r.Header.Get("Content-Type") != "application/json" || r.ContentLength < 1 || r.ContentLength > 32768 {
		problem(w, 400)
		return false
	}
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 32768))
	d.DisallowUnknownFields()
	if d.Decode(v) != nil || d.Decode(new(any)) != io.EOF {
		problem(w, 400)
		return false
	}
	return true
}
func (s *service) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if r.TLS == nil || r.Host != s.host || len(r.Header.Values("Origin")) != 0 ||
		r.URL.RawQuery != "" || r.URL.ForceQuery || r.URL.RawPath != "" || r.URL.IsAbs() {
		problem(w, 403)
		return
	}
	if !strings.HasPrefix(r.URL.Path, prefix) {
		problem(w, 404)
		return
	}
	path := strings.TrimPrefix(r.URL.Path, prefix)
	get, post := r.Method == "GET", r.Method == "POST"
	if get && r.ContentLength != 0 {
		problem(w, 400)
		return
	}
	if path == "health" && get {
		body := map[string]any{"service": serviceName, "protocol": 2, "block": chunk}
		if s.desktop {
			body["desktop_session"] = true
		}
		reply(w, 200, body)
		return
	}
	if path == "pair" && post {
		var request struct {
			Code string `json:"pairing_code"`
		}
		if !decode(w, r, &request) {
			return
		}
		token := s.pair(request.Code)
		if token == "" {
			problem(w, 401)
			return
		}
		reply(w, 200, map[string]any{"token": token, "expires_in": 7200})
		return
	}
	if len(r.Header.Values("Authorization")) != 1 {
		problem(w, 401)
		return
	}
	owner := s.authorize(r.Header.Get("Authorization"))
	if owner == "" {
		problem(w, 401)
		return
	}
	if path == "capabilities" && get {
		reply(w, 200, map[string]any{"service": serviceName, "protocol": 2, "block": chunk, "assets": len(s.lib.tracks),
			"authorized_exports": true, "subscription_export": false, "page_size": pageLimit,
			"operations": []string{"search", "metadata", "availability", "tasks", "progress", "pause", "resume", "cancel", "retry", "artifacts", "verify"}})
		return
	}
	if path == "disconnect" && post && r.ContentLength == 0 {
		s.Lock()
		s.logout(owner)
		s.Unlock()
		reply(w, 200, map[string]bool{"closed": true})
		if s.desktop {
			s.stop()
		}
		return
	}
	if path == "availability" && post {
		var sel selection
		if !decode(w, r, &sel) {
			return
		}
		q := requestFilter{References: sel.Links}
		if len(sel.Links) == 0 || !q.valid() {
			problem(w, 400)
			return
		}
		reply(w, 200, s.lib.availability(sel.Links))
		return
	}
	if (path == "search" || path == "metadata") && post {
		var q requestFilter
		if !decode(w, r, &q) {
			return
		}
		if !q.valid() || (path == "metadata") != (len(q.References) > 0) {
			problem(w, 400)
			return
		}
		reply(w, 200, s.lib.search(q))
		return
	}
	if path == "tasks" && post {
		var data struct {
			Asset string `json:"asset_id"`
		}
		if !decode(w, r, &data) {
			return
		}
		key := r.Header.Get("Idempotency-Key")
		if len(r.Header.Values("Idempotency-Key")) != 1 || !keyPattern.MatchString(key) || !idPattern.MatchString(data.Asset) {
			problem(w, 400)
			return
		}
		t, status := s.create(owner, key, data.Asset)
		if status > 299 {
			problem(w, status)
			return
		}
		reply(w, status, t)
		return
	}
	parts := strings.Split(path, "/")
	if len(parts) < 2 || len(parts) > 3 || parts[0] != "tasks" || !idPattern.MatchString(parts[1]) {
		problem(w, 404)
		return
	}
	id := parts[1]
	action := "progress"
	if len(parts) == 3 {
		action = parts[2]
	}
	if get && action == "artifacts" {
		s.download(w, r, owner, id)
		return
	}
	var proof receipt
	if get && action == "progress" {
	} else if post && action == "verify" {
		if !decode(w, r, &proof) {
			return
		}
	} else if !post || r.ContentLength != 0 || action != "cancel" && action != "retry" && action != "pause" && action != "resume" {
		problem(w, 404)
		return
	}
	t, status := s.command(owner, id, action, proof)
	if status > 299 {
		problem(w, status)
		return
	}
	reply(w, status, t)
}

func (s *service) download(w http.ResponseWriter, r *http.Request, owner, id string) {
	s.Lock()
	j := s.jobs[id]
	if j == nil || j.owner != owner {
		s.Unlock()
		problem(w, 404)
		return
	}
	if j.busy || j.State != "ready" {
		s.Unlock()
		problem(w, 409)
		return
	}
	t := j.task
	j.busy = true
	s.Unlock()
	var next int64
	failure := ""
	defer func() {
		s.Lock()
		defer s.Unlock()
		j.busy = false
		if j.State != "ready" && j.State != "paused" {
			return
		}
		if failure != "" {
			j.State = "failed"
			j.Problem = failure
			return
		}
		if next > j.Sent {
			j.Sent = next
		}
	}()
	etag := "\"" + t.SHA + "\""
	if len(r.Header.Values("If-Match")) != 1 || r.Header.Get("If-Match") != etag {
		problem(w, 412)
		return
	}
	m := rangePattern.FindStringSubmatch(r.Header.Get("Range"))
	if len(m) != 3 || len(r.Header.Values("Range")) != 1 {
		problem(w, 416)
		return
	}
	lo, _ := strconv.ParseInt(m[1], 10, 64)
	hi, _ := strconv.ParseInt(m[2], 10, 64)
	if hi < lo || hi >= t.Size || hi-lo >= chunk || lo > t.Sent {
		w.Header().Set("Content-Range", fmt.Sprintf("bytes */%d", t.Size))
		problem(w, 416)
		return
	}
	var data []byte
	if j.source.remote != "" {
		var status int
		data, status = s.lib.upstream.get(r.Context(), j.source, lo, hi)
		if status != 200 {
			failure = "origin_error"
			if status == 403 {
				failure = "not_authorized"
			}
			problem(w, status)
			return
		}
	} else {
		f, ok := s.open(j.source)
		if !ok {
			failure = "source_changed"
			problem(w, 409)
			return
		}
		data = make([]byte, hi-lo+1)
		_, err := f.ReadAt(data, lo)
		st, se := f.Stat()
		f.Close()
		if err != nil || se != nil || !sameFile(j.source.info, st) {
			failure = "source_changed"
			problem(w, 409)
			return
		}
	}
	s.Lock()
	allowed := s.jobs[id] == j && j.State == "ready"
	s.Unlock()
	if !allowed {
		problem(w, 409)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	w.Header().Set("ETag", etag)
	w.Header().Set("Accept-Ranges", "bytes")
	w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", lo, hi, t.Size))
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	w.WriteHeader(206)
	if n, e := w.Write(data); e == nil && n == len(data) {
		next = hi + 1
	}
}
