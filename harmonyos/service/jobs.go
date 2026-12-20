package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"sync"
	"time"
)

type task struct {
	ID       string `json:"task_id"`
	AssetID  string `json:"asset_id"`
	State    string `json:"state"`
	Size     int64  `json:"size_bytes"`
	Prepared int64  `json:"prepared"`
	Sent     int64  `json:"sent"`
	SHA      string `json:"sha256"`
	Problem  string `json:"problem"`
}
type receipt struct {
	Bytes int64  `json:"received_bytes"`
	SHA   string `json:"verified_sha256"`
}
type work struct {
	task
	source *asset
	owner  string
	busy   bool
}
type account struct {
	expires  time.Time
	requests map[string]string
}
type service struct {
	sync.Mutex
	ctx       context.Context
	host      string
	lib       *library
	now       func() time.Time
	code      string
	deadline  time.Time
	failed    int
	sessions  map[string]*account
	jobs      map[string]*work
	desktop   bool
	paired    bool
	waitUntil time.Time
	stop      context.CancelFunc
}

func newService(ctx context.Context, host string, lib *library) *service {
	return &service{ctx: ctx, host: host, lib: lib, now: time.Now, sessions: make(map[string]*account), jobs: make(map[string]*work)}
}
func (s *service) logout(owner string) {
	delete(s.sessions, owner)
	for id, w := range s.jobs {
		if w.owner == owner {
			delete(s.jobs, id)
		}
	}
}
func (s *service) renew() string {
	s.Lock()
	defer s.Unlock()
	for token, a := range s.sessions {
		if !s.now().Before(a.expires) {
			s.logout(token)
		}
	}
	if s.desktop {
		if len(s.sessions) != 0 {
			return ""
		}
		if s.paired || !s.now().Before(s.waitUntil) {
			s.stop()
			return ""
		}
	}
	if s.now().Before(s.deadline) || len(s.sessions) >= 4 {
		return ""
	}
	s.code = pairingCode()
	s.deadline = s.now().Add(codeLifetime)
	s.failed = 0
	return s.code
}
func (s *service) pair(pin string) string {
	s.Lock()
	defer s.Unlock()
	if s.desktop && (s.paired || !s.now().Before(s.waitUntil)) {
		return ""
	}
	if s.code == "" || s.failed >= 5 || len(s.sessions) >= 4 || !s.now().Before(s.deadline) {
		return ""
	}
	if !equal(pin, s.code) {
		s.failed++
		return ""
	}
	s.code = ""
	s.paired = true
	s.deadline = time.Time{}
	token := randomHex(32)
	s.sessions[token] = &account{expires: s.now().Add(2 * time.Hour), requests: make(map[string]string)}
	return token
}
func (s *service) authorize(header string) string {
	s.Lock()
	defer s.Unlock()
	for token, a := range s.sessions {
		if s.now().Before(a.expires) && equal(header, "Bearer "+token) {
			return token
		}
	}
	return ""
}

// Called while holding the service mutex. Retries consume the same slots
// as new work. A disconnected or canceled task cannot reserve a slot.
func (s *service) atCapacity(owner string) bool {
	active := 0
	for _, w := range s.jobs {
		if w.owner == owner && w.State != "completed" && w.State != "canceled" && w.State != "failed" {
			active++
		}
	}
	return active >= 4
}

func (s *service) create(owner, key, assetID string) (task, int) {
	s.Lock()
	defer s.Unlock()
	session := s.sessions[owner]
	if session == nil {
		return task{}, 401
	}
	if id, ok := session.requests[key]; ok {
		t := s.jobs[id]
		if t.AssetID != assetID {
			return task{}, 409
		}
		return t.task, 200
	}
	asset := s.lib.index[assetID]
	if asset == nil {
		return task{}, 404
	}
	if len(session.requests) >= 1000 {
		return task{}, 429
	}
	if s.atCapacity(owner) {
		return task{}, 429
	}
	w := &work{task: task{ID: randomHex(16), AssetID: assetID, Size: asset.Size}, source: asset, owner: owner}
	s.jobs[w.ID] = w
	session.requests[key] = w.ID
	s.prepare(w)
	return w.task, 201
}
func (s *service) prepare(w *work) {
	w.Problem = ""
	w.State = "preparing"
	w.Prepared = 0
	if w.source.remote != "" {
		w.Prepared = w.Size
		w.State = "ready"
		w.SHA = w.source.digest
		return
	}
	go s.hash(w)
}
func (s *service) open(a *asset) (*os.File, bool) {
	f, st, e := s.lib.file(a.relative)
	if e != nil {
		return nil, false
	}
	if !sameFile(a.info, st) {
		f.Close()
		return nil, false
	}
	return f, true
}
func (s *service) hash(w *work) {
	valid := false
	defer func() {
		if valid {
			return
		}
		s.Lock()
		defer s.Unlock()
		if s.jobs[w.ID] == w && w.State == "preparing" {
			w.State = "failed"
			w.Problem = "source_changed"
		}
	}()
	f, ok := s.open(w.source)
	if !ok {
		return
	}
	defer f.Close()
	hash := sha256.New()
	buf := make([]byte, chunk)
	size := w.Size
	for off := int64(0); off < size; {
		if s.ctx.Err() != nil {
			return
		}
		want := min(size-off, int64(len(buf)))
		n, e := io.ReadFull(f, buf[:want])
		if e != nil {
			return
		}
		hash.Write(buf[:n])
		off += int64(n)
		s.Lock()
		if s.jobs[w.ID] != w || w.State != "preparing" {
			s.Unlock()
			return
		}
		w.Prepared = off
		s.Unlock()
	}
	st, e := f.Stat()
	if e != nil || !sameFile(st, w.source.info) {
		return
	}
	sum := hex.EncodeToString(hash.Sum(nil))
	s.Lock()
	defer s.Unlock()
	if s.jobs[w.ID] != w || w.State != "preparing" || w.SHA != "" && w.SHA != sum || w.source.digest != "" && w.source.digest != sum {
		return
	}
	w.SHA = sum
	w.State = "ready"
	valid = true
}
func (s *service) command(owner, id, op string, proof receipt) (task, int) {
	s.Lock()
	defer s.Unlock()
	w := s.jobs[id]
	if w == nil || w.owner != owner {
		return task{}, 404
	}
	switch op {
	case "progress":
	case "cancel":
		if w.State == "completed" {
			return task{}, 409
		}
		w.State = "canceled"
	case "pause":
		if w.State != "ready" && w.State != "paused" {
			return task{}, 409
		}
		w.State = "paused"
	case "resume":
		if w.State != "ready" && w.State != "paused" {
			return task{}, 409
		}
		w.State = "ready"
	case "retry":
		if w.State == "failed" && !w.busy {
			if s.atCapacity(owner) {
				return task{}, 429
			}
			s.prepare(w)
		} else if w.State != "preparing" && w.State != "ready" {
			return task{}, 409
		}
	case "verify":
		if w.State != "ready" && w.State != "completed" || w.Sent != w.Size || proof.Bytes != w.Size || !equal(proof.SHA, w.SHA) {
			return task{}, 409
		}
		w.State = "completed"
	default:
		return task{}, 404
	}
	return w.task, 200
}
