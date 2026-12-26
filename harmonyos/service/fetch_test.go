package main

import (
	"bytes"
	"context"
	"crypto/sha256"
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

func remoteSong(id string, audio []byte) *asset {
	return &asset{
		listing: listing{Key: id, metadata: metadata{Title: "合成 #1 & 100%", Album: "整曲测试", SongID: id, Country: "cn", AlbumID: "301", Disc: 1, Track: 1,
			DurationMS: 2000, Format: "WAV", Size: int64(len(audio))}},
		digest: fmt.Sprintf("%x", sha256.Sum256(audio)), remote: "合成 #1 & 100%.wav",
	}
}

func TestFetchSelection(t *testing.T) {
	const album = "https://music.apple.com/cn/album/合成/301"
	const song = album + "?i=999"
	const list = "https://music.apple.com/cn/playlist/测试/pl.mwb-test"
	a, b := remoteSong("999", nil), remoteSong("998", nil)
	b.Track = 2
	lib := library{tracks: []*asset{b, a}, collections: map[string]catalogCollection{"playlist/pl.mwb-test": {positions: map[string]int{"998": 0, "999": 1}}}}
	for _, q := range []struct {
		link string
		want string
	}{
		{album, "999 998"}, {song, "999"}, {list, "998 999"}, {list + "?i=999", "999"},
		{"https://music.apple.com/cn/song/合成/999", "999"},
	} {
		rows, err := lib.fetchSelection(q.link, "", nil)
		if err != nil {
			t.Fatal(err)
		}
		var ids []string
		for _, row := range rows {
			ids = append(ids, row.SongID)
			if strings.HasPrefix(q.link, list) && row.Playlist != "pl.mwb-test" {
				t.Fatal("lost playlist")
			}
		}
		if strings.Join(ids, " ") != q.want || a.Playlist != "" {
			t.Fatal("selection", ids)
		}
	}
	for _, link := range []string{"", album + "?i=111", string([]byte{0}), strings.Replace(song, "301", "302", 1), strings.Replace(song, "/cn/", "/us/", 1)} {
		if _, e := lib.fetchSelection(link, "", nil); e == nil {
			t.Fatalf("accepted %q", link)
		}
	}
	public := map[string]metadata{"999": {Country: "cn", AlbumID: "301", SongID: "999", DurationMS: 192000, Artist: "合成音源"}}
	if _, err := lib.fetchSelection(song, "", public); err == nil {
		t.Fatal("trusted a short file over public metadata")
	}
	a.DurationMS = 0
	if _, err := lib.fetchSelection(song, "", nil); err == nil {
		t.Fatal("missing duration")
	}
	found, err := lib.fetchSelection(song, "", public)
	if err != nil || len(found) != 1 || found[0].Artist != "合成音源" || found[0].DurationMS != 192000 || a.DurationMS != 0 {
		t.Fatal("lookup merge", err)
	}
	a.DurationMS = 192000
	alternate := *a
	alternate.Key = "different"
	alternate.Format = "ALAC"
	lib.tracks = append(lib.tracks, &alternate)
	if _, err := lib.fetchSelection(song, "", nil); err == nil {
		t.Fatal("ambiguous offer")
	}
	found, err = lib.fetchSelection(song, "ALAC", nil)
	if err != nil || len(found) != 1 || found[0].Format != "ALAC" {
		t.Fatal(err)
	}
	for _, c := range []config{{}, {appleLink: song}, {fetchTo: "out", catalogURL: "source", check: true}, {fetchTo: "out", manifest: "manifest"}, {fetchTo: "out", catalogURL: "source", folder: "music"}} {
		if checkFetch(c) == nil {
			t.Fatal("accepted mixed mode")
		}
	}
}

type eventRecorder struct {
	events   int
	received int64
	saved    []manifestItem
	end      func()
}

func (r *eventRecorder) begin(_, _ int, _ int64) func(int64) {
	return func(n int64) {
		r.received = n
		r.events++
		if r.end != nil {
			r.end()
		}
	}
}
func (r *eventRecorder) published(items []manifestItem) error { r.saved = items; return nil }

func TestFetchBatch(t *testing.T) {
	audio := tone(88200)
	var starts, requests atomic.Int32
	var retry atomic.Bool
	h := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if r.Header.Get("Authorization") != "Bearer fixture" || r.URL.Path != "/files/合成 #1 & 100%.wav" {
			w.WriteHeader(403)
			return
		}
		switch r.Header.Get("Range") {
		case "bytes=0-262143":
			starts.Add(1)
		case "bytes=262144-352843":
			if !retry.Swap(true) {
				w.WriteHeader(503)
				return
			}
		default:
			w.WriteHeader(400)
			return
		}
		http.ServeContent(w, r, "audio.wav", time.Time{}, bytes.NewReader(audio))
	}))
	defer h.Close()
	o, _ := newOrigin(h.URL+"/files/", "fixture")
	o.client = h.Client()
	lib := library{upstream: o}
	a := remoteSong("999", audio)
	rows := []*asset{a}
	base := t.TempDir()
	dest := filepath.Join(base, "已核验 #1")
	ctx := context.Background()
	obs := new(eventRecorder)
	if err := lib.fetch(ctx, rows, dest, obs); err != nil {
		t.Fatal(err)
	}
	if starts.Load() != 1 || requests.Load() != 3 || len(obs.saved) != 1 || obs.events != 2 || obs.received != a.Size {
		t.Fatal("incorrect resume or completion")
	}
	if err := lib.fetch(ctx, rows, dest, obs); err == nil || requests.Load() != 3 {
		t.Fatal("overwrote completed directory")
	}
	local, err := loadLibrary(config{folder: dest, manifest: filepath.Join(dest, "catalog.json")})
	if err != nil {
		t.Fatal(err)
	}
	defer local.root.Close()
	if len(local.tracks) != 1 || local.tracks[0].SongID != "999" || local.tracks[0].DurationMS != 2000 || local.tracks[0].digest != a.digest {
		t.Fatal("incomplete manifest")
	}
	bad := filepath.Join(base, "错误")
	reject := func(test string, ctx context.Context, tracks []*asset, obs *eventRecorder) {
		t.Helper()
		if e := lib.fetch(ctx, tracks, bad, obs); e == nil || len(obs.saved) > 0 {
			t.Fatal(test, "erroneous success")
		}
		if _, e := os.Lstat(bad); !os.IsNotExist(e) {
			t.Fatal(test, "published partial output")
		}
		if names, e := os.ReadDir(base); e != nil || len(names) != 1 {
			t.Fatal(test, "left staging files")
		}
	}
	b := remoteSong("998", audio)
	b.digest = strings.Repeat("0", 64)
	reject("corrupt second item", ctx, []*asset{a, b}, new(eventRecorder))
	b.digest = a.digest
	b.DurationMS = 192000
	reject("correct SHA, short audio", ctx, []*asset{b}, new(eventRecorder))
	b.DurationMS = a.DurationMS
	b.Format = "AAC"
	reject("wrong codec", ctx, []*asset{b}, new(eventRecorder))
	sub, cancel := context.WithCancel(ctx)
	defer cancel()
	reject("cancel after first chunk", sub, rows, &eventRecorder{end: cancel})
	o.token = "invalid"
	n := requests.Load()
	reject("refused", ctx, rows, new(eventRecorder))
	if requests.Load() != n+1 {
		t.Fatal("retried a refusal")
	}
}

func TestFetchMetadataChecks(t *testing.T) {
	for _, pair := range [][2]int64{{0, 0}, {0, 192000}, {30000, 192000}, {189999, 192000}, {194001, 192000}, {100, 300}, {22001, 20000}} {
		if lengthMatches(pair[0], pair[1]) {
			t.Fatal("accepted", pair)
		}
	}
	if !lengthMatches(30000, 30000) || !lengthMatches(190000, 192000) || !lengthMatches(194000, 192000) {
		t.Fatal("rejected valid duration")
	}
	for _, edit := range []func([]byte){
		func(b []byte) { b[4] = 0 }, func(b []byte) { b[20] = 3 }, func(b []byte) { b[28] = 1 }, func(b []byte) { b[32] = 0 }, func(b []byte) { b[40] = 1 },
	} {
		b := tone(88200)
		edit(b)
		if waveMillis(bytes.NewReader(b), int64(len(b))) != 0 {
			t.Fatal("bad PCM")
		}
	}
	if v := millis(^uint64(0), 44100); v != 0 {
		t.Fatal("time overflow")
	}
}

// Optional real containers in an isolated synthetic suite, never personal media.
func TestFetchMusicContainers(t *testing.T) {
	root := os.Getenv("MWB_TRACK_FIXTURES")
	if root == "" {
		t.Skip("synthetic fixture directory not supplied")
	}
	for _, c := range []struct {
		name, format string
		ms           int64
		accept       bool
	}{
		{"original.m4a", "ALAC", 192000, true}, {"aac.m4a", "AAC", 192000, true},
		{"rondo.flac", "FLAC", 192000, true}, {"clip.m4a", "ALAC", 30000, true},
		{"clip.m4a", "ALAC", 192000, false}, {"original.m4a", "AAC", 192000, false},
		{"rondo.flac", "FLAC", 30000, false}, {"aac.m4a", "AAC", 30000, false},
	} {
		f, err := os.Open(filepath.Join(root, c.name))
		if err != nil {
			t.Fatal(err)
		}
		st, err := f.Stat()
		if err != nil {
			t.Fatal(err)
		}
		a := &asset{listing: listing{metadata: metadata{Format: c.format, DurationMS: c.ms, Size: st.Size()}}}
		err = verifyTrack(f, c.name, a)
		f.Close()
		if (err == nil) != c.accept {
			t.Fatal(c, err)
		}
	}
}
