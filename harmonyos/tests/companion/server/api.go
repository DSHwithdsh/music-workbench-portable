package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strconv"
	"strings"
)

const prefix = "/api/v1/"
const ready = "ready_for_transfer"

type task struct {
	ID       string `json:"task_id"`
	State    string `json:"state"`
	Seconds  int    `json:"duration_sec"`
	Size     int64  `json:"size_bytes"`
	SHA      string `json:"sha256"`
	Prepared int64  `json:"prepared"`
	Sent     int64  `json:"sent"`
}

type createBody struct {
	Type    string `json:"task_type"`
	Format  string `json:"format"`
	Seconds int    `json:"duration_sec"`
}

type ackBody struct {
	Bytes int64  `json:"received_bytes"`
	SHA   string `json:"verified_sha256"`
}

func reply(w http.ResponseWriter, status int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(data)
}

func problem(w http.ResponseWriter, status int) {
	reply(w, status, map[string]int{"error": status})
}

func decode(w http.ResponseWriter, r *http.Request, body any) bool {
	if r.Header.Get("Content-Type") != "application/json" || r.ContentLength < 1 || r.ContentLength > 1024 {
		problem(w, 400)
		return false
	}
	d := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1024))
	d.DisallowUnknownFields()
	if d.Decode(body) != nil || d.Decode(new(any)) != io.EOF {
		problem(w, 400)
		return false
	}
	return true
}

func (s *lab) ServeHTTP(w http.ResponseWriter, r *http.Request) {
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
	if path == "health" && r.Method == "GET" {
		reply(w, 200, map[string]any{"service": "mwb-synthetic", "protocol": 1, "block": blockSize})
		return
	}
	if path == "pair" && r.Method == "POST" {
		var data struct {
			Code string `json:"pairing_code"`
		}
		if !decode(w, r, &data) {
			return
		}
		token := s.pair(data.Code)
		if token == "" {
			problem(w, 401)
			return
		}
		reply(w, 200, map[string]string{"token": token})
		return
	}
	if len(r.Header.Values("Authorization")) != 1 || !s.authorized(r.Header.Get("Authorization")) {
		problem(w, 401)
		return
	}
	if path == "tasks" && r.Method == "POST" {
		var body createBody
		if !decode(w, r, &body) {
			return
		}
		key := r.Header.Get("Idempotency-Key")
		if len(r.Header.Values("Idempotency-Key")) != 1 || !keyPattern.MatchString(key) ||
			body.Type != "synthetic" || body.Format != "wav" || (body.Seconds != 40 && body.Seconds != 180) {
			problem(w, 400)
			return
		}
		result, status := s.create(key, body.Seconds)
		if status >= 400 {
			problem(w, status)
			return
		}
		reply(w, status, result)
		return
	}
	parts := strings.Split(path, "/")
	if len(parts) < 2 || parts[0] != "tasks" || !idPattern.MatchString(parts[1]) {
		problem(w, 404)
		return
	}
	id := parts[1]
	action := strings.Join(parts[2:], "/")
	if action == "artifact/download" && r.Method == "GET" {
		s.download(w, r, id)
		return
	}
	var ack ackBody
	if r.Method == "GET" && len(parts) == 2 {
		action = "status"
	} else if r.Method == "POST" {
		if action == "artifact/ack" {
			if !decode(w, r, &ack) {
				return
			}
		} else if (action != "pause" && action != "resume" && action != "cancel") || r.ContentLength != 0 {
			problem(w, 400)
			return
		}
	} else {
		problem(w, 404)
		return
	}
	t, status := s.control(id, action, ack)
	if status >= 400 {
		problem(w, status)
		return
	}
	reply(w, status, t)
}

var idPattern = regexp.MustCompile("^[0-9a-f]{32}$")
var keyPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{16,64}$")
var rangePattern = regexp.MustCompile("^bytes=([0-9]{1,10})-([0-9]{1,10})$")

func (s *lab) create(key string, seconds int) (task, int) {
	s.Lock()
	defer s.Unlock()
	if id, ok := s.keys[key]; ok {
		t := s.jobs[id]
		if t.Seconds != seconds {
			return task{}, 409
		}
		return *t, 200
	}
	if len(s.keys) >= maxTasks {
		return task{}, 429
	}
	for _, t := range s.jobs {
		if t.State != "completed" && t.State != "canceled" {
			return task{}, 409
		}
	}
	data := newWave(seconds)
	t := &task{ID: randomHex(16), State: "preparing", Seconds: seconds, Size: data.size}
	s.keys[key] = t.ID
	s.jobs[t.ID] = t
	go s.prepare(t, data)
	return *t, 201
}

func (s *lab) prepare(t *task, w wave) {
	h := sha256.New()
	buf := make([]byte, blockSize)
	for off := int64(0); off < w.size; {
		n, _ := w.ReadAt(buf, off)
		_, _ = h.Write(buf[:n])
		off += int64(n)
		s.Lock()
		if t.State == "canceled" {
			s.Unlock()
			return
		}
		t.Prepared = off
		if off == w.size {
			t.SHA = hex.EncodeToString(h.Sum(nil))
			t.State = ready
		}
		s.Unlock()
	}
}

func (s *lab) control(id, action string, ack ackBody) (task, int) {
	s.Lock()
	defer s.Unlock()
	t := s.jobs[id]
	if t == nil {
		return task{}, 404
	}
	switch action {
	case "status":
	case "cancel":
		if t.State == "completed" {
			return task{}, 409
		}
		t.State = "canceled"
	case "pause":
		if t.State != ready && t.State != "paused" {
			return task{}, 409
		}
		t.State = "paused"
	case "resume":
		if t.State != "paused" && t.State != ready {
			return task{}, 409
		}
		t.State = ready
	case "artifact/ack":
		if (t.State != ready && t.State != "completed") || t.Sent != t.Size || ack.Bytes != t.Size || t.SHA != ack.SHA {
			return task{}, 409
		}
		t.State = "completed"
	default:
		return task{}, 404
	}
	return *t, 200
}

func (s *lab) download(w http.ResponseWriter, r *http.Request, id string) {
	t, status := s.control(id, "status", ackBody{})
	if status != 200 {
		problem(w, status)
		return
	}
	if t.State != ready {
		problem(w, 409)
		return
	}
	etag := `"` + t.SHA + `"`
	if len(r.Header.Values("If-Match")) != 1 || r.Header.Get("If-Match") != etag {
		problem(w, 412)
		return
	}
	parts := rangePattern.FindStringSubmatch(r.Header.Get("Range"))
	if len(parts) != 3 || len(r.Header.Values("Range")) != 1 {
		w.Header().Set("Content-Range", fmt.Sprintf("bytes */%d", t.Size))
		problem(w, 416)
		return
	}
	start, _ := strconv.ParseInt(parts[1], 10, 64)
	end, _ := strconv.ParseInt(parts[2], 10, 64)
	if start > end || end >= t.Size || end-start >= blockSize || start > t.Sent {
		w.Header().Set("Content-Range", fmt.Sprintf("bytes */%d", t.Size))
		problem(w, 416)
		return
	}
	data := make([]byte, end-start+1)
	if n, err := newWave(t.Seconds).ReadAt(data, start); err != nil || n != len(data) {
		problem(w, 500)
		return
	}
	w.Header().Set("Content-Type", "audio/wav")
	w.Header().Set("ETag", etag)
	w.Header().Set("Accept-Ranges", "bytes")
	w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", start, end, t.Size))
	w.Header().Set("Content-Length", strconv.Itoa(len(data)))
	w.WriteHeader(206)
	if n, err := w.Write(data); err == nil && n == len(data) {
		s.Lock()
		if current := s.jobs[id]; current.State == ready && current.Sent < end+1 {
			current.Sent = end + 1
		}
		s.Unlock()
	}
}
